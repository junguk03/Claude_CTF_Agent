#!/usr/bin/env python3
"""풀이 스크립트.

사용법: python3 solve.py http://대상 [--delay 0.5] [--proxy http://127.0.0.1:8080]

- 대상 주소는 인자로 받는다. scope.md의 대상 주소와 같은 호스트이거나 로컬(재현용)이어야 한다.
  로컬이 아니면 scope.md 필수 칸도 검사한다 (CLAUDE.md 2번).
- 요청 하나는 같은 폴더의 ./curl이 편하다. 세션을 이름으로 저장하거나 값을 바꿔 비교할 때 이것을 쓴다:
  python3 solve.py 대상주소 --req GET /경로 --as A
  python3 solve.py 대상주소 --req POST /login --data username=a --data password=b --as test --store
  응답 내용도 바로 보여 준다(따로 cat 하지 않는다). 특정 줄만 보려면 --show '정규식', 안 보려면 --show none
- 값만 바꿔 여러 번 볼 때는 @@ 자리에 --try 값을 차례로 넣는다. 첫 응답과 다른 것만 표시한다(for로 돌리지 않는다):
  python3 solve.py 대상주소 --req GET /items/@@ --try 1 --try 2 --try "1'"      (파일이면 --try-file 목록.txt)
- 끝날 때마다 지금 시각과 남은 시간을 알려 준다(scope.md "끝나는 시각"이 있을 때).
- 사이트가 자기 주소를 다른 포트나 이름으로 알고 있으면 recon.py가 out/host_header에 적어 두고, 여기서 그 Host 헤더를 쓴다.
- 요청마다 --delay 초 쉰다. 요청은 하나씩 순서대로 보낸다.
- 요청과 응답 원문은 out/NNN_메서드_경로.txt 로 저장한다. 번호는 이어서 붙고 덮어쓰지 않는다.
- 플래그 형식은 scope.md "플래그 형식"에서 읽어 응답마다 자동으로 찾는다.
- 세션은 Burp 값을 쓰지 말고 login()처럼 흐름을 따라 새로 받는다.
- tools/recon.py map을 돌렸으면 c.load("A") 한 줄로 그 계정 세션을 이어 쓴다(매번 다시 로그인하지 않는다).
- 동시 요청은 c.race()(같은 요청 여러 개)와 c.overlap()(서로 다른 두 요청)만 쓴다. 한 번에 최대 20개.
"""
import argparse
import json
import re
import sys
import threading
import time
from pathlib import Path
from urllib.parse import quote, urljoin, urlsplit

try:
    import requests
except ImportError:
    requests = None  # ./curl은 requests 없이 이 파일을 쓴다. 정말 보낼 때 알린다

HERE = Path(__file__).resolve().parent
OUT = HERE / "out"
SCOPE = HERE / "scope.md"
RACE_MAX = 20
_lock = threading.Lock()  # 동시 요청에서 파일 번호가 겹치지 않게 한다
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "0.0.0.0", "host.docker.internal"}

REQUIRED = ["종류", "대회 또는 플랫폼 이름", "문제 페이지 캡처 경로", "대상 주소",
            "대상 주소 확인", "플래그 형식", "AI 사용", "스캐너·퍼징", "다중 계정", "공유 인프라"]
REQUIRED_CONTEST = ["공식 페이지 주소"]
REQUIRED_WARGAME = ["문제 페이지 주소"]


# ---------- scope.md ----------
def read_scope():
    fields = {}
    if SCOPE.exists():
        for line in SCOPE.read_text(encoding="utf-8").splitlines():
            m = re.match(r"^-\s*([^:]+?)\s*:\s*(.*)$", line)
            if m:
                fields.setdefault(m.group(1).strip(), m.group(2).strip().strip("`").strip())
    return fields


def scope_problems(f):
    kind = f.get("종류", "")
    need = list(REQUIRED)
    if "대회" in kind:
        need += REQUIRED_CONTEST
    elif "워게임" in kind:
        need += REQUIRED_WARGAME
    else:
        return ["종류 칸이 '대회' 또는 '워게임'이 아니다"]
    probs = [f"'{k}' 칸이 비었다" for k in need if not f.get(k)]
    if f.get("대상 주소 확인") and f["대상 주소 확인"] != "일치":
        probs.append("대상 주소 확인이 '일치'가 아니다")
    cap = f.get("문제 페이지 캡처 경로")
    if cap and not (HERE / cap).exists():
        probs.append(f"캡처 파일이 없다: {cap}")
    return probs


def time_left(f):
    """scope.md "끝나는 시각: HH:MM"까지 남은 시간을 한 줄로 알려 준다."""
    m = re.match(r"(\d{1,2}):(\d{2})", f.get("끝나는 시각", ""))
    if not m:
        return ""
    now = time.localtime()
    left = (int(m[1]) * 60 + int(m[2]) - now.tm_hour * 60 - now.tm_min) % 1440
    return f"[{now.tm_hour:02d}:{now.tm_min:02d}, " + (f"{left}분 남음]" if left <= 720 else "시간이 지났다]")


def brief(r, show=""):
    """응답을 짧게 보여 준다. show가 정규식이면 맞는 줄만."""
    if show == "none" or not r.text.strip():
        return ""
    t = r.text
    if show:
        hit = [l.strip()[:300] for l in t.splitlines() if re.search(show, l, re.I)]
        return "\n".join(hit[:30]) or f"('{show}'에 맞는 줄이 없다)"
    if "<" in t[:2000] and "json" not in r.headers.get("Content-Type", ""):
        keep = re.findall(r"<!--.*?-->|<(?:form|input|select|textarea|button)\b[^>]*>", re.sub(r"(?is)<(script|style).*?</\1>", "", t), re.S)
        t = re.sub(r"(?is)<(script|style|svg).*?</\1>|<!--.*?-->|<[^>]+>", "\n", t)
        rows = [x for x in (" ".join(l.split()) for l in t.splitlines()) if x]
        t = "\n".join(x for i, x in enumerate(rows) if not i or x != rows[i - 1])
        t += "\n[폼·주석] " + " ".join(" ".join(k.split())[:160] for k in keep[:15]) if keep else ""
    return t if len(t) <= 1500 else f"{t[:1000]}\n... ({len(t) - 1400}자 줄임. 전체는 out/ 파일, 특정 줄은 --show '정규식') ...\n{t[-400:]}"


def host_port(url):
    u = urlsplit(url)
    return (u.hostname or "").lower(), u.port or (443 if u.scheme == "https" else 80)


def is_local(url):
    h = (urlsplit(url).hostname or "").lower()
    return h in LOCAL_HOSTS or h.endswith(".localhost")


def check_target(target, f):
    if not re.match(r"^https?://", target):
        sys.exit("대상 주소는 http:// 또는 https://로 시작해야 한다.")
    if is_local(target):
        if host_port(target) != host_port(f.get("대상 주소", "")):  # 대상이 원래 로컬이면(벤치) 진짜 플래그다
            print("[로컬 재현] 여기서 나온 플래그는 가짜다.", file=sys.stderr)
        return
    probs = scope_problems(f)
    if probs:
        sys.exit("scope.md 문제로 대상에 요청하지 않는다:\n  - " + "\n  - ".join(probs))
    if host_port(target) != host_port(f["대상 주소"]):
        sys.exit(f"대상 주소가 scope.md와 다르다: {target} != {f['대상 주소']}")


def flag_regex(fmt):
    """'flag{...}', 'gctf{.*}', 'DH\\{.*\\}' 같은 형식을 정규식으로 바꾼다."""
    fmt = fmt.strip()
    if not fmt:
        return None
    if "{" in fmt:
        prefix = fmt.split("{", 1)[0].rstrip("\\")
        return re.compile(re.escape(prefix) + r"\{[^}\r\n]{1,300}\}")
    return re.compile(fmt)


# ---------- HTTP ----------
def next_index():
    nums = [int(m.group(1)) for p in OUT.glob("[0-9]*_*") if (m := re.match(r"(\d+)_", p.name))]
    return max(nums, default=0) + 1


def request_count(add=0):
    """이 문제에 보낸 요청 수. out/request_count에 쌓는다."""
    f = OUT / "request_count"
    with _lock:
        n = (int(f.read_text() or 0) if f.exists() else 0) + add
        if add:
            OUT.mkdir(exist_ok=True)
            f.write_text(str(n))
    return n


def slug(s):
    s = re.sub(r"[^A-Za-z0-9._-]+", "_", s).strip("_")
    return (s or "root")[:60]


def text_of(b):
    if b is None:
        return ""
    if isinstance(b, bytes):
        return b.decode("utf-8", "replace")
    return str(b) if isinstance(b, str) else "<stream body>"


class Client:
    def __init__(self, base, delay, flag_re, proxy=None, label="", quiet=False):
        if requests is None:
            sys.exit("requests 모듈이 없다. requests가 설치된 파이썬으로 실행한다.")
        self.base = base.rstrip("/") + "/"
        self.host = host_port(self.base)
        self.delay = delay
        self.flag_re = flag_re
        self.found = []
        self.label = label  # 누구로 보낸 요청인지. 파일 이름 끝에 붙는다 (예: 012_GET_apply.A.txt)
        self.quiet = quiet
        self.count = 0
        self.last = None  # 마지막으로 저장한 파일
        self.s = requests.Session()
        self.s.headers["User-Agent"] = "Mozilla/5.0 (ctf-solve)"
        hh = OUT / "host_header"
        if hh.exists():
            self.s.headers["Host"] = hh.read_text(encoding="utf-8").strip()
        if proxy:
            self.s.proxies = {"http": proxy, "https": proxy}
            self.s.verify = False
            requests.packages.urllib3.disable_warnings()

    def req(self, method, path="", save=True, **kw):
        url = path if re.match(r"^https?://", path) else urljoin(self.base, path.lstrip("/"))
        if host_port(url) != self.host:
            raise ValueError(f"대상 밖 주소라 보내지 않는다: {url}")
        kw.setdefault("timeout", 15)
        kw.setdefault("allow_redirects", False)  # 다른 호스트로 넘어가지 않게. 필요하면 직접 따라간다.
        r = self.s.request(method, url, **kw)
        if "charset" not in r.headers.get("Content-Type", "").lower():  # 표시가 없으면 한글이 깨진다
            try:
                r.content.decode("utf-8")
                r.encoding = "utf-8"
            except UnicodeDecodeError:
                pass
        self.count += 1
        request_count(1)
        time.sleep(self.delay)
        name = self.last = self.save(r) if save else None
        if not self.quiet:
            print(f"[{method}] {urlsplit(url).path or '/'} -> {r.status_code} {len(r.content)}B {name or ''}")
        self.find_flag(r, name)
        return r

    def get(self, path="", **kw):
        return self.req("GET", path, **kw)

    def post(self, path="", **kw):
        return self.req("POST", path, **kw)

    # 세션 이어 쓰기: out/sessions.json {"A": {"cookies": {...}, "username": ..., "password": ...}}
    def store(self, label, **info):
        OUT.mkdir(exist_ok=True)
        f = OUT / "sessions.json"
        d = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
        d[label] = {**d.get(label, {}), **info, "cookies": self.s.cookies.get_dict()}
        f.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
        self.label = label

    def load(self, label):
        """저장된 계정의 쿠키를 싣고 아이디·비밀번호 등을 돌려준다. 만료됐으면 그 값으로 다시 로그인한다."""
        d = json.loads((OUT / "sessions.json").read_text(encoding="utf-8"))[label]
        self.s.cookies.clear()
        for k, v in d["cookies"].items():
            self.cookie(k, v)
        self.label = label
        return d

    def cookie(self, name, value):
        """쿠키 하나를 바꾼다. 같은 이름이 도메인만 다르게 두 개 남아 옛 값이 같이 가는 것을 막는다."""
        for c in [c for c in self.s.cookies if c.name == name]:
            self.s.cookies.clear(c.domain, c.path, c.name)
        host = self.host[0]
        self.s.cookies.set(name, value, domain=host if "." in host or ":" in host else host + ".local", path="/")

    def race(self, method, path, n=10, **kw):
        """같은 요청 n개를 동시에 보낸다(최대 20). 결과 순서대로 응답 목록을 돌려준다."""
        n = max(2, min(int(n), RACE_MAX))
        url = path if re.match(r"^https?://", path) else urljoin(self.base, path.lstrip("/"))
        if host_port(url) != self.host:
            raise ValueError(f"대상 밖 주소라 보내지 않는다: {url}")
        kw.setdefault("timeout", 30)
        kw.setdefault("allow_redirects", False)
        res, gate = [None] * n, threading.Barrier(n)
        cookies = self.s.cookies.get_dict()

        def one(i):
            s = requests.Session()  # 연결을 따로 써야 정말 동시에 간다
            s.headers.update(self.s.headers)
            s.cookies.update(cookies)
            s.proxies, s.verify = self.s.proxies, self.s.verify
            gate.wait()
            try:
                res[i] = s.request(method, url, **kw)
            except requests.RequestException as e:
                print(f"[동시 {i}] 실패: {type(e).__name__}")

        ts = [threading.Thread(target=one, args=(i,)) for i in range(n)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        for r in (r for r in res if r is not None):
            self.count += 1
            request_count(1)
            name = self.last = self.save(r, "race")
            print(f"[동시 {method}] {urlsplit(url).path} -> {r.status_code} {len(r.content)}B "
                  f"{r.headers.get('Location', '')} {name}")
            self.find_flag(r, name)
        time.sleep(self.delay)
        return [r for r in res if r is not None]

    def overlap(self, change, view, n=8, step=0.005, rounds=3, fresh=None):
        """상태를 바꾸는 요청 1개와 그 상태를 쓰는 화면 n개를 같은 세션으로 겹쳐 보낸다.

        change, view: ("POST", "/경로", {"data": {...}}) 모양. view는 step초씩 늦춰 보낸다(0, step, 2*step ...).
        fresh: 회차마다 먼저 부를 함수(다시 로그인 등). 앞 회차가 세션을 망가뜨리면 꼭 준다.
        겹치지 않고 연 view를 기준으로 삼아 상태 코드나 길이가 다른 응답만 돌려준다. 틈은 짧고 결과가 안 남으니 응답을 본다.
        """
        n, rounds = max(1, min(int(n), RACE_MAX - 1)), max(1, min(int(rounds), 5))
        full = lambda p: p if re.match(r"^https?://", p) else urljoin(self.base, p.lstrip("/"))
        jobs = [(change, 0.0)] + [(view, i * step) for i in range(n)]
        for (_, p, *_rest), _d in jobs[:2]:
            if host_port(full(p)) != self.host:
                raise ValueError(f"대상 밖 주소라 보내지 않는다: {p}")
        odd = []
        for rd in range(1, rounds + 1):
            if fresh:
                fresh()
            b = self.req(view[0], view[1], **(view[2] if len(view) > 2 else {}))
            base, cookies = (b.status_code, len(b.content)), self.s.cookies.get_dict()
            res, gate = [None] * len(jobs), threading.Barrier(len(jobs))

            def one(i):
                (method, path, *kw), wait = jobs[i]
                kw = {"timeout": 30, "allow_redirects": False, **(kw[0] if kw else {})}
                s = requests.Session()
                s.headers.update(self.s.headers)
                s.cookies.update(cookies)
                s.proxies, s.verify = self.s.proxies, self.s.verify
                gate.wait()
                time.sleep(wait)
                try:
                    res[i] = s.request(method, full(path), **kw)
                except requests.RequestException as e:
                    print(f"[겹침 {i}] 실패: {type(e).__name__}")

            ts = [threading.Thread(target=one, args=(i,)) for i in range(len(jobs))]
            [t.start() for t in ts]
            [t.join() for t in ts]
            hit = 0
            for i, r in enumerate(res):
                if r is None:
                    continue
                self.count += 1
                request_count(1)
                name = self.last = self.save(r, "race")
                self.find_flag(r, name)
                if i and (r.status_code, len(r.content)) != base:
                    hit += 1
                    odd.append(r)
                    print(f"[겹침 {rd}회차 +{jobs[i][1] * 1000:.0f}ms] {r.status_code} {len(r.content)}B (기준 {base[0]} {base[1]}B) {name}")
            print(f"[겹침 {rd}회차] 기준과 다른 응답 {hit}/{n}")
            time.sleep(self.delay)
            if self.found:
                break
        return odd

    def save(self, r, tag=""):
        OUT.mkdir(exist_ok=True)
        p = r.request
        u = urlsplit(p.url)
        tail = "".join(f".{x}" for x in (self.label, tag) if x)
        try:
            resp_headers = list(r.raw.headers.items())
        except Exception:
            resp_headers = list(r.headers.items())
        lines = [f"{p.method} {p.url}"]
        lines += [f"{k}: {v}" for k, v in p.headers.items()]
        lines += ["", text_of(p.body), "", "=" * 20 + " RESPONSE " + "=" * 20,
                  f"HTTP {r.status_code} {r.reason}"]
        lines += [f"{k}: {v}" for k, v in resp_headers]
        head = ("\n".join(lines) + "\n\n").encode("utf-8", "replace")
        with _lock:
            name = f"out/{next_index():03d}_{p.method}_{slug(u.path)}{tail}.txt"
            (HERE / name).write_bytes(head + r.content)
        return name

    def find_flag(self, r, name):
        if not self.flag_re:
            return
        hay = r.text + "\n" + "\n".join(f"{k}: {v}" for k, v in r.headers.items())
        for m in set(self.flag_re.findall(hay)):
            self.found.append((m, name))
            print(f"[플래그 후보] {m}  ({name or '저장 안 함'})")


def try_values(c, method, path, kw_of, values, show):
    """@@ 자리에 값을 차례로 넣고, 첫 응답과 비교해 한 줄씩 보여 준다."""
    base = None
    for v in values:
        p, kw = kw_of(v)
        r = c.req(method, p, **kw)
        same = lambda t: re.sub(rf"(?<![A-Za-z0-9]){re.escape(v)}(?![A-Za-z0-9])", "@@", t) if v else t   # <h1>의 1은 건드리지 않는다
        lines = [" ".join(l.split()) for l in same(r.text).splitlines() if l.strip()]
        now = (r.status_code, same(r.headers.get("Location", "")), lines)
        base = base or now
        if show:
            note = " / ".join(brief(r, show).splitlines()[:3])
        elif now == base:
            note = "첫 응답과 같음" if v != values[0] else "(기준)"
        else:
            new = [l for l in lines if l not in set(base[2])]
            note = "다름: " + (re.sub(r"<[^>]+>", " ", new[0]).strip() or new[0] if new else "줄이 빠지거나 상태·이동만 다름")[:160]
        print(f"{v[:60]!r}\t{r.status_code}\t{len(r.content)}B\t{r.headers.get('Location', '')}\t{c.last}\t{note}")


# ---------- 풀이 ----------
def login(c):
    """문제 인스턴스 안의 계정으로 새 세션을 받는다. 필요할 때 채운다.
    정찰 도구를 돌린 뒤에는 c.load("A")로 충분하다. 마지막 제출용 풀이는 가입부터 새로 하게 쓴다."""
    f = OUT / "sessions.json"
    if f.exists() and "A" in json.loads(f.read_text(encoding="utf-8")):
        c.load("A")


def solve(c):
    """여기에 풀이를 쓴다. 대조 요청(정상값)도 같이 보낸다."""
    r = c.get("/")
    print(r.headers.get("Server"), r.headers.get("X-Powered-By"), list(r.cookies.keys()))


def main():
    ap = argparse.ArgumentParser(description="CTF 풀이")
    ap.add_argument("target", help="대상 주소 (예: http://chall.example.com:1337)")
    ap.add_argument("--delay", type=float, default=0.5, help="요청 간격 초 (기본 0.5)")
    ap.add_argument("--proxy", help="Burp 등 프록시 (예: http://127.0.0.1:8080)")
    ap.add_argument("--req", nargs=2, metavar=("메서드", "경로"), help="요청 하나만 보내고 끝낸다 (solve()는 안 돈다)")
    ap.add_argument("--data", action="append", default=[], metavar="이름=값", help="--req의 폼 값. 여러 번 쓸 수 있다")
    ap.add_argument("--json", metavar="JSON", help="--req의 JSON 본문")
    ap.add_argument("--header", action="append", default=[], metavar="이름:값", help="--req의 헤더")
    ap.add_argument("--as", dest="label", default="", metavar="이름", help="out/sessions.json에 저장된 세션으로 보낸다")
    ap.add_argument("--store", action="store_true", help="--req 뒤의 쿠키를 --as 이름으로 저장한다")
    ap.add_argument("--show", default="", metavar="정규식", help="--req 응답에서 맞는 줄만 본다. none이면 안 본다")
    ap.add_argument("--try", dest="tries", action="append", default=[], metavar="값", help="--req의 @@ 자리에 넣을 값. 여러 번 쓴다")
    ap.add_argument("--try-file", metavar="파일", help="한 줄에 하나씩 @@ 자리에 넣을 값 (최대 300개)")
    args = ap.parse_args()
    if args.try_file:
        args.tries += [l for l in Path(args.try_file).read_text(encoding="utf-8").splitlines() if l][:300]
    if args.tries and (not args.req or "@@" not in json.dumps([args.req, args.data, args.json, args.header], ensure_ascii=False)):
        ap.error("--try는 --req와 같이 쓰고, 값이 들어갈 자리에 @@를 적는다")
    if args.store and not args.label:
        ap.error("--store는 --as 이름과 같이 쓴다")

    f = read_scope()
    check_target(args.target, f)
    fr = flag_regex(f.get("플래그 형식", ""))
    if not fr:
        print("[경고] scope.md에 플래그 형식이 없어 자동 감지를 하지 않는다.")
    c = Client(args.target, args.delay, fr, args.proxy)
    if args.req:
        sess = OUT / "sessions.json"
        if args.label and sess.exists() and args.label in json.loads(sess.read_text(encoding="utf-8")):
            c.load(args.label)
        elif args.label and not args.store:
            sys.exit(f"저장된 세션이 없다: {args.label} (새로 만들려면 --store)")
        c.label = args.label

        def swap(x, v):
            if isinstance(x, str):
                return x.replace("@@", v)
            return {k: swap(y, v) for k, y in x.items()} if isinstance(x, dict) else [swap(y, v) for y in x] if isinstance(x, list) else x

        def kw_of(v=None):
            put = (lambda x: x) if v is None else (lambda x: swap(x, v))
            kw = {}
            if args.data:
                kw["data"] = [(k, put(y)) for k, _, y in (x.partition("=") for x in args.data)]
            if args.json:
                kw["json"] = put(json.loads(args.json))
            if args.header:
                kw["headers"] = {k.strip(): put(y.strip()) for k, _, y in (x.partition(":") for x in args.header)}
            return args.req[1] if v is None else args.req[1].replace("@@", quote(v, safe="/%?&=")), kw
        if args.tries:
            c.quiet = True
            try_values(c, args.req[0].upper(), args.req[1], kw_of, args.tries, args.show)
        else:
            path, kw = kw_of()
            r = c.req(args.req[0].upper(), path, **kw)
            if r.headers.get("Location"):
                print("이동:", r.headers["Location"])
            if r.headers.get("Set-Cookie"):
                print("쿠키:", r.headers["Set-Cookie"][:200])
            print(brief(r, args.show))
        if args.store:
            c.store(args.label)
    else:
        login(c)
        solve(c)
    if c.found:
        print("\n플래그 후보:")
        for m, name in c.found:
            print(f"  {m}  <- {name}")
    print(time_left(f))


if __name__ == "__main__":
    main()
