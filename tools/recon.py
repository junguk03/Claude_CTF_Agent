#!/usr/bin/env python3
"""블랙박스 정찰 도구. 구조를 한 번에 파악하고, 아직 안 해본 것을 알려준다.

사용법 (저장소 루트에서, requests가 있는 파이썬으로):
  python3 tools/recon.py map      문제폴더   가입·로그인·탐색·접근 제어·파라미터까지 한 번에 → recon_map.md
  python3 tools/recon.py params   문제폴더 /경로 [--value 값]   한 경로의 숨은 파라미터만 다시 찾기
  python3 tools/recon.py params   문제폴더 /경로 --paths     파일을 다루는 경로: 경로 조작값을 우회 방식별로 넣는다
  python3 tools/recon.py coverage 문제폴더   저장된 요청을 읽어 입력 × 시험 종류 중 안 해본 것을 출력 (요청 없음)
  python3 tools/recon.py hidden   문제폴더   찾은 경로에서 답이 없을 때만: 흔한 경로 이름 확인
  python3 tools/recon.py cms      문제폴더   워드프레스 같은 공개 소프트웨어: 버전, 플러그인, 테마 찾기
  python3 tools/recon.py ids      문제폴더 '/x/{n}' --from 1 --to 300   번호를 차례로 열어 모양이 다른 응답만 추린다

원칙
- 0.5초 간격이면 map은 보통 2~3분 걸린다. 단계마다 recon_map.md를 다시 써서 끊겨도 그때까지의 결과가 남는다.
- 요청은 scope.md의 대상에만 간다(solve.py의 검사를 그대로 쓴다). 순서대로 하나씩, --delay 간격.
- 자동 탐색은 GET만 쓴다. logout, delete처럼 상태를 바꾸는 이름은 GET이어도 요청하지 않는다.
- POST는 가입, 로그인, 내 데이터 만들기(A 2개, B 1개)만 한다. --no-create로 끌 수 있다.
- 원문은 out/에 저장하고 화면과 recon_map.md에는 한 줄로만 적는다. 요약은 색인일 뿐이다. 판정은 out/ 원문으로 한다.
- 취약점을 단정하지 않는다. 관찰한 차이와 다음에 볼 스킬만 적는다.
"""
import argparse
import atexit
import base64
import collections
import hashlib
import importlib.util
import json
import re
import secrets
import sys
import time
import zlib
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qsl, quote, unquote, urldefrag, urljoin, urlsplit

ROOT = Path(__file__).resolve().parent.parent
MAX_PAGES = 80       # 신분 하나가 탐색에서 읽는 페이지 상한
MAX_SAME = 3         # 같은 모양 경로(/x/{n})에서 실제로 여는 개수
MAX_PROBE = 70       # 한 경로의 파라미터 탐색에 쓰는 요청 상한
GROUP = 50           # 한 요청에 묶는 파라미터 이름 수

# 단어 단위로 비교한다. saved는 통과하고 save는 걸린다.
RISKY = set("logout signout delete remove reset destroy drop erase save apply change update upload repeat cancel "
            "approve reject decide transfer pay withdraw send resend unsubscribe disable shutdown restart".split())
# GET 탐색에서만 추가로 막는 이름이 아니라, 화면에 링크로 있으면 열어야 하는 이름(신청 화면 등)
PAGE_OK = set("apply update change save upload reset send".split())
FORM_SKIP = set("logout signout delete remove destroy drop erase cancel transfer pay withdraw shutdown restart "
                "approve reject decide reset forgot verify password".split())

# 특정 문제에 맞춘 목록이 아니라 웹에서 흔한 이름을 종류별로 모은 것이다.
PARAMS = """
id ids uid gid pid cid aid bid did fid mid nid oid rid sid tid user user_id userid username account account_id
owner owner_id member member_id author customer client profile email name nick no num number idx index seq key
app app_id application application_id item item_id product product_id order order_id post post_id article board
doc doc_id document file file_id filename path dir folder attachment image img photo download report report_id
ticket ticket_id note note_id message message_id record record_id object object_id ref reference parent target
view show display preview render template tpl theme layout style page p tab section step mode type kind format
action act cmd command exec do op func method q query search keyword filter where sort order_by by dir_by asc limit
offset size count start end from to date year url uri link href src source redirect next return return_to continue
callback cb goto dest host domain site feed proxy fetch load include inc lang locale debug test admin role is_admin
level access token code hash sig secret auth session version v data json xml content text body value edit print raw
export import status state flag all full detail details
""".split()

# 경로 조작 확인값. 필터를 만나는 방식별로 하나씩: 그대로, 한 번만 지우는 필터(겹쳐 쓰기, 끼워 넣기), 디코딩 한 번 더, 절대경로.
# probe가 보낼 때 한 번 인코딩하므로 %2f는 서버에 %252f로 가서 두 번 디코딩하는 곳을 확인한다.
PATHS = [p for f in ("etc/passwd",) for p in ("../" * 8 + f, "....//" * 8 + f, "..%2f" * 8 + f, "%2e%2e%2f" * 8 + f,
                                              "..././" * 8 + f, "/" + f)]
PATHS += ["../app.py", "....//app.py", "..%2fapp.py", "../index.php", "....//index.php", "..%2findex.php"]

HIDDEN = """
admin admin/login administrator manage manager management console dashboard staff internal private secret hidden
api api/v1 api/v2 api/users api/user api/me api/admin api/docs api/flag graphql graphiql swagger swagger.json
swagger-ui openapi.json docs redoc debug test dev old new beta backup backups bak tmp temp logs log status health
healthz metrics info version server-status server-info env .env .git/HEAD .git/config .svn/entries .DS_Store
.well-known/security.txt security.txt sitemap.xml robots.txt humans.txt crossdomain.xml phpinfo.php info.php
config config.json config.php config.bak settings setup install upload uploads files file download downloads export
import static assets media images public data db database db.sqlite3 database.db dump.sql backup.sql backup.zip
source src source.zip app.py main.py index.php.bak package.json composer.json requirements.txt Dockerfile
docker-compose.yml web.config user users account accounts profile me settings/profile register signup join login
signin logout-all forgot forgot-password reset-password verify search report reports review feedback contact
notice notices board posts articles comments messages notes note orders order cart coupon coupons gift gifts
ticket tickets invite invites vault flag flag.txt readme README.md changelog CHANGELOG.md actuator actuator/env
actuator/health h2-console wp-admin wp-login.php cgi-bin
""".split()

# 화면 표시용 class(badge badge-rejected)에서 서버가 쓰는 값을 읽을 때 건너뛰는 꾸밈 이름
LOOKS = set("primary secondary info error success warning danger light dark sm md lg xl small large main default outline "
            "active disabled block inline left right center top bottom title body header footer item link icon text label".split())
REDIRECT_NAMES = {"next", "redirect", "redirect_uri", "redirect_url", "return", "return_to", "returnurl", "continue", "dest", "goto"}

# 공개 소프트웨어: (화면·헤더에 나오는 흔적, 버전을 볼 파일)
SOFTWARE = {
    "WordPress": (r"/wp-content/|/wp-includes/|/wp-json|/wp-admin/|/wp-login\.php", ["readme.html", "feed/"]),
    "Drupal": (r"Drupal\.settings|drupal-settings-json|X-Generator: Drupal|/sites/(?:default|all)/", ["CHANGELOG.txt", "core/CHANGELOG.txt"]),
    "Joomla": (r"/media/(?:jui|system)/js/|option=com_", ["administrator/manifests/files/joomla.xml", "language/en-GB/en-GB.xml"]),
}
# 이 컴퓨터에 깔린 도구의 목록을 쓴다. 특정 문제에 맞춘 이름은 키트에 적지 않는다. 앞의 것이 먼저다.
WP_LISTS = ["/usr/share/metasploit-framework/data/wordlists/wp-exploitable-plugins.txt",
            "/opt/metasploit-framework/embedded/framework/data/wordlists/wp-exploitable-plugins.txt",
            "/usr/share/nmap/nselib/data/wp-plugins.lst"]

SKILLS = {
    "알려진 취약점": "ctf-known-vuln",
    "접근 제어": "ctf-access-control", "인증·토큰": "ctf-auth-token", "SQLi": "ctf-sqli",
    "SSTI·역직렬화": "ctf-ssti-deser", "파일·SSRF": "ctf-file-ssrf", "XSS·봇": "ctf-xss-bot",
    "레이스·로직": "ctf-race-logic",
}


# ---------- 작은 도우미 ----------
def words(s):
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", s)
    return {w.lower() for w in re.split(r"[^A-Za-z0-9]+", s) if w}


def shape(path):
    """/a/51 -> /a/{n}. 같은 처리 코드로 가는 경로를 하나로 묶는다."""
    out = []
    for seg in path.split("/"):
        if re.fullmatch(r"\d+", seg):
            seg = "{n}"
        elif re.fullmatch(r"[0-9a-fA-F]{8}-[0-9a-fA-F-]{27}|[0-9a-fA-F]{16,}", seg):
            seg = "{id}"
        out.append(seg)
    return "/".join(out) or "/"


def ukey(url):
    """탐색에서 같은 화면으로 볼 기준: 모양 + 쿼리 이름."""
    u = urlsplit(url)
    q = sorted({k for k, _ in parse_qsl(u.query, keep_blank_values=True)})
    return shape(u.path or "/") + ("?" + "&".join(q) if q else "")


class Page(HTMLParser):
    def __init__(self, html):
        super().__init__(convert_charrefs=True)
        self.links, self.scripts, self.forms, self.comments = [], [], [], []
        self.title, self.inline, self.text = "", [], []
        self._in, self._sel, self.extra = None, None, []
        try:
            self.feed(html)
        except Exception:  # 깨진 HTML이면 읽은 데까지만 쓴다
            pass
        self.done()

    def handle_starttag(self, tag, attrs):
        a = {k: (v or "") for k, v in attrs}
        flags = {k for k, _ in attrs}
        if tag in ("a", "area", "iframe", "frame", "embed") or (tag == "link" and "icon" not in a.get("rel", "")
                                                                and "stylesheet" not in a.get("rel", "")):
            v = a.get("href") or a.get("src")
            if v:
                self.links.append(v)
        elif tag == "script":
            self._in = "script"
            if a.get("src"):
                self.scripts.append(a["src"])
                self._in = None
        elif tag in ("title", "style"):
            self._in = tag
        elif tag == "form":
            self.forms.append({"method": (a.get("method") or "get").upper(), "action": a.get("action", ""),
                               "enctype": a.get("enctype", ""), "fields": []})
        elif tag in ("input", "select", "textarea", "button") and self.forms and a.get("name"):
            kind = {"select": "select", "textarea": "textarea"}.get(tag, a.get("type", "text").lower() or "text")
            f = {"name": a["name"], "type": kind, "value": a.get("value", ""),
                 "required": "required" in flags, "options": []}
            self.forms[-1]["fields"].append(f)
            self._sel = f if tag == "select" else None
        elif tag == "option" and self._sel is not None:
            self._sel["options"].append(a.get("value", ""))

        if tag in ("button", "input") and a.get("formaction") and self.forms:
            self.extra.append((len(self.forms) - 1, a["formaction"], (a.get("formmethod") or "").upper()))

    def done(self):
        """버튼에 따로 붙은 주소(formaction)도 폼 하나로 본다."""
        for i, act, method in self.extra:
            f = self.forms[i]
            self.forms.append({**f, "action": act, "method": method or f["method"]})
        self.extra = []

    def handle_endtag(self, tag):
        if tag in ("script", "title", "style"):
            self._in = None
        elif tag == "select":
            self._sel = None

    def handle_data(self, d):
        if self._in == "title":
            self.title += d.strip()
        elif self._in == "script":
            self.inline.append(d)
        elif self._in is None and d.strip():
            self.text.append(" ".join(d.split()))

    def handle_comment(self, d):
        if d.strip():
            self.comments.append(" ".join(d.split())[:120])


def js_paths(text):
    """따옴표 안의 '/'로 시작하는 짧은 경로. 정적 파일은 뺀다. (Claude_MCP_Agent의 방식을 가져왔다)"""
    found = {}
    for tok in re.split(r"[\"'`\n]", text):
        if 2 <= len(tok) <= 150 and tok[0] == "/" and tok[1] != "/" and re.fullmatch(r"/[A-Za-z0-9_\-./:?=&%~]+", tok):
            if not re.search(r"\.(css|map|png|jpe?g|gif|svg|ico|webp|woff2?|ttf|mp[34])$", tok.split("?")[0], re.I):
                found.setdefault(tok)
    return list(found)


def cookie_notes(name, value):
    """쿠키 형식만 알려준다. 값 전체는 적지 않는다."""
    v = value.strip('"')

    def b64(s):
        return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))
    parts = v.split(".")
    try:
        if len(parts) == 3 and v.startswith("eyJ"):
            head, body = json.loads(b64(parts[0])), json.loads(b64(parts[1]))
            if isinstance(head, dict) and "alg" in head:
                return f"{name}: JWT alg={head.get('alg')} 헤더={sorted(head)} 내용={body}"
    except Exception:
        pass
    try:  # Flask 서명 쿠키: 내용.시각.서명 (앞에 .이면 압축)
        if v.count(".") >= 2:
            raw = zlib.decompress(b64(parts[1])) if v.startswith(".") else b64(parts[0])
            d = json.loads(raw)
            d.pop("_flashes", None)
            return f"{name}: Flask 서명 쿠키 내용={json.dumps(d, ensure_ascii=False)[:160]}"
    except Exception:
        pass
    for i, part in enumerate(parts):  # 내용.서명 처럼 점으로 나뉜 자체 형식
        try:
            d = json.loads(b64(part)) if len(parts) > 1 else None
        except Exception:
            continue
        if isinstance(d, dict):
            return f"{name}: 자체 서명 토큰으로 보임 ({len(parts)}조각 중 {i + 1}번째가 JSON) 내용={json.dumps(d, ensure_ascii=False)[:160]}"
    try:
        raw = b64(re.sub(r"%3[dD]", "=", v).rstrip("=").replace("+", "-").replace("/", "_"))
        t = raw.decode("utf-8")
        if len(t) >= 4 and t.isprintable():
            return f"{name}: 서명 없는 base64로 보임 내용={t[:160]}"
    except Exception:
        pass
    if re.search(r"(user|role|admin|name|id)[=:]", v, re.I):
        return f"{name}: 평문으로 보임 내용={v[:120]}"
    return f"{name}: 형식 모름, 길이 {len(v)}"


def first_number(exists, top, limit=40, gap=3):
    """있는 번호 top에서 1, 2, 4, 8…칸씩 내려가다 없는 곳을 만나면 반씩 좁혀 첫 번호를 찾는다.
    빈 번호에 속지 않게, 연속 gap개가 모두 없을 때만 없는 곳으로 본다. 그보다 긴 빈 구간이 있으면 틀릴 수 있다.
    (첫 번호, 끝까지 확인했는지)를 돌려준다."""
    asked = set()

    def near(i):
        """i부터 아래로 gap개 중 있는 번호. 없으면 None."""
        for k in range(i, max(0, i - gap), -1):
            asked.add(k)
            if exists(k):
                return k
        return None
    for low in (1, 2):
        if low < top and exists(low):
            return low, True
    hi, lo, step = top, 0, 1          # hi는 있는 번호, lo 이하는 없다고 본다
    while hi - step > 0 and len(asked) < limit:
        k = near(hi - step)
        if k is None:
            lo = hi - step
            break
        hi, step = k, step * 2
    while hi - lo > 1 and len(asked) < limit:
        mid = (hi + lo) // 2
        k = near(mid)
        if k is None:
            lo = mid
        else:
            hi = k
    return hi, hi - lo <= 1


# ---------- 정찰 본체 ----------
class Recon:
    def __init__(self, folder, delay, create=True, logins=()):
        self.dir = Path(folder).resolve()
        if not (self.dir / "scope.md").exists():
            sys.exit(f"scope.md가 없다: {self.dir}")
        spec = importlib.util.spec_from_file_location("kit_solve", ROOT / "_template" / "solve.py")
        m = self.m = importlib.util.module_from_spec(spec)
        sys.dont_write_bytecode = True
        spec.loader.exec_module(m)
        m.HERE, m.OUT, m.SCOPE = self.dir, self.dir / "out", self.dir / "scope.md"
        m.OUT.mkdir(exist_ok=True)
        self.scope = m.read_scope()
        self.base = self.scope.get("대상 주소", "")
        self.delay, self.create, self.logins = delay, create, list(logins)
        self.cl, self.pages = {}, collections.OrderedDict()   # pages[(신분, key, 상태)] = 기록
        self.objects = collections.defaultdict(dict)          # 신분 -> {url: 모양}
        self.forms = collections.OrderedDict()                # (메서드, 경로) -> 폼
        self.known = {}                                       # 모양 -> 예시 url
        self.own_words = []
        self.static, self.skipped, self.notes = set(), set(), []
        self.comments, self.js, self.cookies = set(), {}, {}
        self.values = collections.OrderedDict()               # 화면 문구 -> (서버 값, 파일)
        self.no_save = set()                                  # 폼은 있지만 POST를 받지 않는 경로
        self.signals = []                                     # (점수, 분야, 근거, 파일)
        self.matrix, self.near, self.params, self.made = [], [], {}, []
        self.soft_lines, self.alias = [], None
        self.soft = {}                                        # 공개 소프트웨어 이름 -> 근거 파일
        self.t0 = time.time()

    def connect(self):
        self.m.check_target(self.base, self.scope)
        self.fr = self.m.flag_regex(self.scope.get("플래그 형식", ""))
        self.client("익명")
        self.fix_host()

    def fix_host(self):
        """첫 화면이 다른 포트나 이름으로 넘기면, 사이트가 자기 주소를 그렇게 아는 것이다.
        대상에 그대로 보내되 Host 헤더만 그 이름으로 바꿔 본다. 나아지면 out/host_header에 적어 solve.py도 쓰게 한다."""
        f, c = self.m.OUT / "host_header", self.cl["익명"]
        if f.exists():
            self.alias = f.read_text(encoding="utf-8").strip()
            return
        try:
            r = c.get("/")
            u = urlsplit(r.headers.get("Location", ""))
            if not r.is_redirect or not u.netloc or self.m.host_port(r.headers["Location"]) == c.host:
                return
            c.s.headers["Host"] = u.netloc
            r2 = c.get(u.path or "/")
        except Exception as e:
            self.notes.append(f"첫 화면 확인 실패: {type(e).__name__}")
            c.s.headers.pop("Host", None)
            return
        if r2.status_code >= 400 or urlsplit(r2.headers.get("Location", "")).netloc not in ("", u.netloc):
            c.s.headers.pop("Host", None)
            self.notes.append(f"첫 화면이 대상 밖 {u.netloc}로 넘긴다. 따라가지 않았다")
            return
        self.alias = u.netloc
        f.write_text(u.netloc, encoding="utf-8")
        self.notes.append(f"사이트가 자기 주소를 {u.netloc}로 안다. 대상에 Host 헤더만 바꿔 보낸다(out/host_header). solve.py도 자동으로 쓴다")

    def client(self, label):
        if label not in self.cl:
            self.cl[label] = self.m.Client(self.base, self.delay, self.fr,
                                           label="" if label == "익명" else label, quiet=True)
        return self.cl[label]

    def total(self):
        return sum(c.count for c in self.cl.values())

    def signal(self, score, area, why, f=""):
        if (area, why) not in {(a, w) for _, a, w, _ in self.signals}:
            self.signals.append((score, area, why, f or ""))

    def absolute(self, cur, link):
        try:
            u = urldefrag(urljoin(cur, link.strip()))[0]
        except ValueError:
            return None
        if self.alias and urlsplit(u).netloc == self.alias:      # 사이트가 아는 자기 이름은 대상으로 되돌린다
            s = urlsplit(u)
            u = self.base.rstrip("/") + (s.path or "/") + (f"?{s.query}" if s.query else "")
        if not u.startswith(("http://", "https://")) or self.m.host_port(u) != self.cl["익명"].host:
            return None
        return u

    def fetch(self, label, url, save=True):
        c = self.client(label)
        try:
            r = c.get(url, save=save)
        except Exception as e:
            self.notes.append(f"요청 실패 {url}: {type(e).__name__}")
            return None
        for k, v in r.cookies.get_dict().items():
            self.cookies[k] = v
        r.kit_file = c.last if save else ""
        return r

    # --- 탐색 ---
    def record(self, label, r):
        u = urlsplit(r.url)
        ctype = r.headers.get("Content-Type", "")
        html = "html" in ctype or r.text.lstrip()[:1] == "<"
        p = Page(r.text) if html else None
        loc = r.headers.get("Location", "")
        key = (label, ukey(r.url), r.status_code)
        rec = {"label": label, "key": ukey(r.url), "url": r.url, "path": u.path or "/", "status": r.status_code,
               "len": len(r.content), "loc": shape(urlsplit(loc).path) if loc else "", "title": p.title if p else "",
               "ctype": ctype.split(";")[0], "file": r.kit_file, "n": 1,
               "json": sorted(self.json_keys(r)) if "json" in ctype else []}
        self.software(r)
        if key in self.pages:
            self.pages[key]["n"] += 1
        else:
            self.pages[key] = rec
        if p:
            self.comments |= {(c, r.kit_file) for c in p.comments}
            for kind, val, text in re.findall(r'class="(?:[^"]*\s)?([a-z]+)\s+\1-([^\s"]+)"[^>]*>\s*([^<>]{1,20}?)\s*<', r.text):
                if val.lower() not in LOOKS and kind not in ("btn", "button", "col", "icon") and text != val and re.search(r"\w", text):
                    self.values.setdefault(text, (val, r.kit_file))
            for f in p.forms:
                act = self.absolute(r.url, f["action"] or r.url)
                if act:
                    k = (f["method"], shape(urlsplit(act).path))
                    self.forms.setdefault(k, {**f, "url": act, "page": r.url, "label": label, "file": r.kit_file})
        return rec, p

    def software(self, r):
        """화면과 헤더에서 공개 소프트웨어의 흔적을 찾는다."""
        hay = "\n".join(f"{k}: {v}" for k, v in r.headers.items()) + "\n" + r.text
        found = [n for n, (rx, _) in SOFTWARE.items() if re.search(rx, hay)]
        gen = re.search(r"""<meta[^>]+name=["']generator["'][^>]+content=["']([^"']{2,80})""", r.text, re.I)
        if gen and not any(n.lower() in gen.group(1).lower() for n in found):
            found.append(gen.group(1))
        for n in found:
            if n not in self.soft:
                self.soft[n] = getattr(r, "kit_file", "")
                self.signal(9, "알려진 취약점", f"공개 소프트웨어 {n}{' (' + gen.group(1) + ')' if gen and n in SOFTWARE else ''}: "
                            "직접 만든 입력 칸보다 버전과 플러그인부터 본다. `recon.py cms`", self.soft[n])

    @staticmethod
    def json_keys(r):
        try:
            d = r.json()
        except ValueError:
            return []
        d = d[0] if isinstance(d, list) and d else d
        return list(d)[:20] if isinstance(d, dict) else []

    def allowed(self, url, from_link):
        w = words(urlsplit(url).path)
        bad = w & (RISKY - PAGE_OK if from_link else RISKY)
        if bad:
            self.skipped.add(shape(urlsplit(url).path))
        return not bad

    def crawl(self, label, extra=()):
        queue = collections.deque([(self.base.rstrip("/") + "/", True)] + [(u, True) for u in extra])
        seen, same, opened = set(), collections.Counter(), 0
        while queue and opened < MAX_PAGES:
            url, from_link = queue.popleft()
            key = ukey(url)
            if url in seen or same[key] >= (MAX_SAME if "{" in key else 1):
                continue
            seen.add(url)
            path = urlsplit(url).path
            if re.search(r"\.(css|png|jpe?g|gif|svg|ico|webp|woff2?|ttf|mp[34]|map)$", path, re.I):
                self.static.add(path)
                continue
            if not self.allowed(url, from_link):
                continue
            same[key] += 1
            if re.search(r"\.m?js$", path):
                if path not in self.js:
                    r = self.fetch(label, url)
                    if r is not None:
                        self.js[path] = js_paths(r.text)
                        self.hints(r.text, r.kit_file, script=True)
                        queue.extend((a, False) for x in self.js[path] if (a := self.absolute(url, x)))
                continue
            r = self.fetch(label, url)
            opened += 1
            if r is None:
                continue
            rec, p = self.record(label, r)
            if r.status_code < 400:
                self.known.setdefault(rec["key"], r.url)
            if r.headers.get("Location"):
                a = self.absolute(r.url, r.headers["Location"])
                if a:
                    queue.append((a, True))
            if p and r.status_code < 400:
                self.hints(" ".join(p.text), r.kit_file)
                for s in p.inline:
                    self.hints(s, r.kit_file, script=True)
                    queue.extend((a, False) for x in js_paths(s) if (a := self.absolute(r.url, x)))
                for x in p.links + p.scripts:
                    a = self.absolute(r.url, x)
                    if a:
                        queue.append((a, True))
                        if "{" in shape(urlsplit(a).path) or re.search(r"=\d+(&|$)", urlsplit(a).query):
                            if label != "익명":
                                self.objects[label].setdefault(a, ukey(a))
        if opened >= MAX_PAGES:
            self.notes.append(f"{label}: 페이지 상한 {MAX_PAGES}에 닿음. 안 본 링크가 있다")

    def hints(self, text, f, script=False):
        if script:
            if re.search(r"new WebSocket|socket\.io|EventSource|/graphql", text):
                self.notes.append(f"WebSocket·GraphQL 사용 흔적 ({f}). 이 도구로는 못 본다. 따로 연결해서 봐야 한다")
            if re.search(r"innerHTML|document\.write|insertAdjacentHTML|eval\(", text):
                self.signal(3, "XSS·봇", "스크립트가 값을 HTML로 넣는다", f)
            return
        for rx, area, why in (
            (r"1인 ?1|한 번만|1회만|중복 (신청|사용|참여)|선착순|잔액|포인트|재고|쿠폰|한도|once per|balance|coupon", "레이스·로직",
             "횟수·수량 제한 문구"),
            (r"신고|관리자가 (확인|검토|열람)|운영진이 (확인|검토|열람)|검토 (후|합니다)|reviewed by|admin will", "XSS·봇",
             "사람(봇)이 내용을 열어 본다는 문구"),
            (r"미리 ?보기|템플릿|서식|preview|template", "SSTI·역직렬화", "미리보기·템플릿 문구"),
        ):
            m = re.search(rx, text, re.I)
            if m:
                s = max(0, m.start() - 20)
                self.signal(2, area, f"{why}: “{text[s:m.end() + 25].strip()}”", f)

    # --- 계정 ---
    @staticmethod
    def auth_kind(form):
        names = [f["name"].lower() for f in form["fields"] if f["type"] not in ("hidden", "submit", "button")]
        pw = [f for f in form["fields"] if f["type"] == "password"]
        if form["method"] != "POST" or not pw:
            return None
        where = words(urlsplit(form["url"]).path + " " + urlsplit(form["page"]).path)
        if where & {"signup", "register", "join", "regist"}:
            return "가입"
        if where & {"login", "signin"}:
            return "로그인"
        return "가입" if len(pw) > 1 or len(names) > 2 else "로그인"

    def fill(self, form, who, mark):
        data, files = [], {}
        for f in form["fields"]:
            n, t, low = f["name"], f["type"], f["name"].lower()
            if t in ("submit", "button", "image", "reset"):
                if f["value"]:
                    data.append((n, f["value"]))
            elif t == "hidden":
                data.append((n, f["value"]))
            elif t == "password":
                data.append((n, who["password"]))
            elif t in ("select", "radio"):
                opts = [o for o in f["options"] if o] or [f["value"]]
                if n not in dict(data):
                    data.append((n, opts[0]))
            elif t == "checkbox":
                if f["required"]:
                    data.append((n, f["value"] or "on"))
            elif t == "file":
                if f["required"]:
                    png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==")
                    files[n] = ("kit.png", png, "image/png")
            elif t == "email" or "mail" in low:
                data.append((n, who["username"] + "@example.com"))
            elif t == "url":
                data.append((n, self.base if f["required"] else ""))
            elif t in ("number", "range"):
                data.append((n, f["value"] or "1"))
            elif t.startswith(("date", "month", "week", "time")):
                data.append((n, f["value"] or {"date": "2026-01-01", "time": "12:00", "month": "2026-01",
                                                "week": "2026-W01"}.get(t, "2026-01-01T12:00")))
            elif t == "tel" or "phone" in low:
                data.append((n, "010-0000-0000"))
            elif mark is None and (low in ("id", "login", "uid", "userid") or "user" in low):
                data.append((n, who["username"]))
            else:
                data.append((n, mark or who["username"]))
        return data, files

    def submit(self, label, form, who, mark=None):
        """폼을 새로 받아(CSRF 값 때문에) 채워 보낸다. (마지막 응답, 제출 응답) 을 돌려준다."""
        c = self.client(label)
        fresh = self.fetch(label, form["page"])
        if fresh is not None:
            for f in Page(fresh.text).forms:
                if [x["name"] for x in f["fields"]] == [x["name"] for x in form["fields"]]:
                    form = {**form, "fields": f["fields"]}
                    break
        data, files = self.fill(form, who, mark)
        kw = {"data": data}
        if "multipart" in form["enctype"]:
            kw = {"files": [(k, (None, v)) for k, v in data] + list(files.items())}
        first = r = c.req("POST", form["url"], **kw)
        first.kit_file = c.last
        for k, v in r.cookies.get_dict().items():
            self.cookies[k] = v
        for _ in range(4):
            a = self.absolute(r.url, r.headers.get("Location", "")) if r.is_redirect else None
            if not a or not self.allowed(a, True):
                break
            nxt = self.fetch(label, a)
            if nxt is None:
                break
            r = nxt
        return r, first

    @staticmethod
    def message(r):
        """화면에 뜬 알림 문구. 성공·거절을 구분하는 데만 쓴다."""
        m = re.search(r"<[^>]+class=\"[^\"]*(?:flash|alert|error|message|toast|notice)[^\"]*\"[^>]*>(.*?)</(?:div|p|li|span|ul)>",
                      r.text, re.S | re.I)
        return " ".join(re.sub(r"<[^>]+>", " ", m.group(1)).split())[:70] if m else ""

    def accounts(self):
        """계정 A, B의 세션을 준비한다. 저장된 세션 → --login으로 받은 계정 → 새로 가입 순."""
        signup = next((f for f in self.forms.values() if self.auth_kind(f) == "가입"), None)
        login = next((f for f in self.forms.values() if self.auth_kind(f) == "로그인"), None)
        ok = []
        f = self.m.OUT / "sessions.json"
        if f.exists():
            for label in json.loads(f.read_text(encoding="utf-8")):
                self.client(label).load(label)
                ok.append(label)
            self.notes.append(f"저장된 세션을 이어 씀: {', '.join(ok)}")
            return ok
        if not login:
            self.notes.append("로그인 폼을 찾지 못함")
            api = [k for k, v in self.js.items() if any("/api" in x for x in v)]
            if api:
                self.notes.append(f"스크립트가 화면을 그리는 앱으로 보인다. {', '.join(api)} 원문을 처음부터 끝까지 읽고, 가입·로그인 API로 "
                                  "세션을 만든 뒤 c.store('A')로 저장한다. 폼 기준 신호는 이 앱에서 거의 비어 있다")
            return ok
        for label, pair in zip("AB", self.logins):
            who = dict(zip(("username", "password"), pair.split(":", 1)))
            r, first = self.submit(label, login, who)
            if self.logged_in(r):
                self.client(label).store(label, **who)
                ok.append(label)
            else:
                self.notes.append(f"받은 계정 {who['username']} 로그인 실패: {self.message(r) or r.status_code} ({first.kit_file})")
        if self.logins:
            return ok
        if not signup:
            self.notes.append("가입 폼을 찾지 못함. 계정이 있으면 solve.py에서 로그인 후 c.store('A')로 저장하고 다시 돌린다")
            self.signal(8, "인증·토큰", "로그인은 있는데 가입이 없다. 계정을 받는 문제일 수 있다. scope.md \"문제 설명\", 화면 문구, 주석, "
                        "스크립트에서 계정을 찾아 --login으로 다시 돌린다. 없으면 사람에게 설명 원문을 묻는다", login["file"])
            return ok
        for label in ("A", "B"):
            who = {"username": "kit" + label.lower() + secrets.token_hex(3), "password": "Kit!" + secrets.token_hex(5) + "9a"}
            r, first = self.submit(label, signup, who)
            if first.status_code >= 400:
                self.notes.append(f"가입이 {first.status_code}로 막혀 있다 ({first.kit_file}). 문제 설명에 주어진 계정이 있으면 "
                                  "--login 아이디:비밀번호 로 다시 돌린다")
                break
            if not self.logged_in(r):
                r, first = self.submit(label, login, who)
            if self.logged_in(r):
                self.client(label).store(label, **who)
                self.made.append(f"계정 {who['username']} ({label})")
                ok.append(label)
            else:
                self.notes.append(f"계정 {label} 가입·로그인 실패: {self.message(r) or r.status_code} ({first.kit_file}). "
                                  "추가 인증이 있으면 직접 로그인하고 c.store()로 저장한다")
                break
        return ok

    @staticmethod
    def logged_in(r):
        return bool(re.search(r"log-?out|sign-?out|로그아웃", r.text, re.I)) or r.status_code < 400 and not Page(r.text).forms

    # --- 내 데이터 만들기 ---
    def count_objects(self, label):
        return set(self.objects[label])

    def make_data(self, labels):
        plan = [(k, f) for k, f in self.forms.items()
                if k[0] == "POST" and not self.auth_kind(f) and f["label"] != "익명"
                and not any(x["type"] == "password" for x in f["fields"])
                and not words(k[1]) & FORM_SKIP]
        self.marks = {}
        for k, form in plan:
            log = []
            for label, i in [("A", 1), ("A", 2), ("B", 1)]:
                if label not in labels:
                    continue
                who = json.loads((self.m.OUT / "sessions.json").read_text(encoding="utf-8"))[label]
                mark = f"zq{label.lower()}{i}{secrets.token_hex(3)}"
                before = self.count_objects(label)
                r, first = self.submit(label, form, who, mark)
                self.crawl_objects(label, r)
                new = self.count_objects(label) - before
                for u in new:
                    self.marks[u] = mark
                log.append((label, first.status_code, shape(urlsplit(first.headers.get("Location", "")).path)
                            if first.is_redirect else "", len(new), self.message(r), first.kit_file, mark in r.text))
                self.client(label).store(label)
                if new:
                    self.made.append(f"{k[1]} 로 {label} 데이터: " + " ".join(urlsplit(u).path for u in sorted(new)))
            a = [x for x in log if x[0] == "A"]
            if len(a) == 2 and (a[0][1:3] != a[1][1:3] or a[0][3] > a[1][3] or (a[0][4] and a[1][4] and a[0][4] != a[1][4])):
                self.signal(8, "레이스·로직", f"POST {k[1]} 첫 번째와 두 번째 제출의 결과가 다르다: "
                            f"“{a[0][4] or a[0][1]}” → “{a[1][4] or a[1][1]}” (횟수 제한으로 보임)", a[1][5])
            if any(x[6] for x in log):
                self.signal(4, "SSTI·역직렬화", f"POST {k[1]} 입력이 바로 화면에 나온다", log[0][5])
                self.signal(3, "XSS·봇", f"POST {k[1]} 입력이 바로 화면에 나온다", log[0][5])
            self.notes.append(f"POST {k[1]} 제출: " + ", ".join(f"{x[0]} {x[1]}{'→' + x[2] if x[2] else ''} 새 항목 {x[3]}"
                                                              + (f" “{x[4]}”" if x[4] else "") for x in log))

    def crawl_objects(self, label, r):
        if "html" in r.headers.get("Content-Type", ""):
            for x in Page(r.text).links:
                a = self.absolute(r.url, x)
                if a and ("{" in shape(urlsplit(a).path) or re.search(r"=\d+(&|$)", urlsplit(a).query)):
                    self.objects[label].setdefault(a, ukey(a))

    # --- 접근 제어 ---
    def own(self, label):
        other = {u for l, d in self.objects.items() if l != label for u in d}
        return [u for u in self.objects[label] if u not in other]

    def access(self, labels):
        for owner in labels:
            by_shape = {}
            for u in self.own(owner):
                by_shape.setdefault(self.objects[owner][u], u)
            for sh, u in by_shape.items():
                if words(urlsplit(u).path) & RISKY - PAGE_OK:
                    continue
                mark = self.marks.get(u)
                for who in [x for x in labels if x != owner] + ["익명"]:
                    r = self.fetch(who, u)
                    if r is None:
                        continue
                    seen = bool(mark and mark in r.text)
                    self.matrix.append(f"{owner}의 {urlsplit(u).path} 를 {who} 로 GET → {r.status_code}"
                                       + (" 내용 보임" if seen else "") + f" ({r.kit_file})")
                    if seen or (r.status_code == 200 and not Page(r.text).forms and mark is None):
                        self.signal(10 if seen else 5, "접근 제어", f"{sh}: 다른 신분({who})으로 200", r.kit_file)
        for sh, urls in self.shapes("A").items():
            ids = sorted(int(re.search(r"/(\d+)(?=/|$)", urlsplit(u).path).group(1)) for u in urls
                         if re.search(r"/(\d+)(?=/|$)", urlsplit(u).path))
            if not ids:
                continue
            if words(sh) & RISKY - PAGE_OK:
                continue
            mine = {int(m.group(1)) for d in self.objects.values() for u, s in d.items()
                    if s == sh and (m := re.search(r"/(\d+)(?=/|$)", urlsplit(u).path))}
            res = collections.defaultdict(list)
            seen = dict.fromkeys(mine, True)

            def peek(i):
                if i not in seen:
                    r = self.fetch("A", re.sub(r"/\d+(?=/|$)", f"/{i}", urls[0], count=1), save=False)
                    if r is not None:  # 남의 데이터일 수 있어 본문은 저장하지 않는다
                        res[r.status_code].append(i)
                    seen[i] = r is not None and r.status_code != 404
                return seen[i]
            for i in (1, 2, ids[0] - 1, max(mine) + 1):
                if i > 0:
                    peek(i)
            first, sure = first_number(peek, ids[0])
            if first not in mine:
                self.notes.append(f"{sh} 는 {first}번부터 시작하는 것으로 보인다. 처음 만들어진 데이터는 출제자가 넣은 것일 가능성이 높다"
                                  + ("" if sure else " (요청 상한에 닿아 확실하지 않다)"))
            self.near.append(f"{sh} 내 번호 {ids}, 주변 번호: " + ", ".join(f"{k} {sorted(v)}" for k, v in sorted(res.items())))
            if res.get(403) or res.get(401):
                self.signal(7, "접근 제어", f"{sh} 번호 {sorted(res.get(403, []) + res.get(401, []))}은 있지만 막혀 있다. "
                            "검사는 어디에 걸리고 실제 조회는 무엇으로 하는지 나눠서 본다")
            if res.get(200):
                self.signal(9, "접근 제어", f"{sh} 내 것이 아닌 번호 {res[200]}가 200")

    # --- 싼 시험 ---
    def login_quote(self):
        """로그인 칸에 따옴표를 하나씩 넣어 틀린 로그인과 비교한다(제출 3번)."""
        form = next((f for f in self.forms.values() if self.auth_kind(f) == "로그인"), None)
        if not form:
            return
        res = []
        for user, pw in (("zqnobody", "zqwrong"), ("zqnobody'", "zqwrong"), ("zqnobody", "zqwrong'")):
            r, first = self.submit("익명", form, {"username": user, "password": pw})
            res.append((first.status_code, self.message(r), first.kit_file))
        base = res[0]
        for what, got in zip(("아이디", "비밀번호"), res[1:]):
            if got[:2] != base[:2]:
                self.signal(11 if got[0] >= 500 > base[0] else 7, "SQLi",
                            f"로그인 {what} 칸에 따옴표 하나를 넣으면 달라진다: {base[0]} → {got[0]}. 대조 {base[2]}", got[2])
        if all(g[:2] == base[:2] for g in res[1:]):
            self.notes.append(f"로그인 따옴표 시험: 두 칸 모두 틀린 로그인과 같은 응답 ({res[1][2]}, {res[2][2]})")

    def quick_paths(self, labels):
        """관리자 화면과, 내 데이터에 닿는 다른 경로(수정·API)만 몇 번 확인한다. 전체 목록은 hidden."""
        who = "A" if "A" in labels else "익명"
        base = self.base.rstrip("/")
        todo = ["/admin", "/download"]
        for sh, urls in self.shapes("A").items() if who == "A" else []:
            path = urlsplit(urls[0]).path.rstrip("/")
            if not re.search(r"/\d+$", path):
                continue
            todo += [f"/api{path}", f"{path}/edit"]
            num = path.rsplit("/", 1)[-1]
            todo += [f"{p.rstrip('/')}/{num}/edit" for (m, p), f in self.forms.items()
                     if m == "POST" and "{" not in p and not self.auth_kind(f) and not words(p) & (FORM_SKIP | {"forgot", "preview"})]
        have = {p["path"] for p in self.pages.values()}
        todo = [p for p in dict.fromkeys(todo) if p not in have][:14]
        miss = self.fetch(who, f"{base}/zq{secrets.token_hex(4)}", save=False)
        if miss is None or miss.status_code != 404:
            self.notes.append("없는 경로도 404가 아니라서 자주 쓰는 경로 확인을 건너뜀. recon.py hidden을 쓴다")
            return
        for p in todo:
            r = self.fetch(who, base + p)
            if r is None or r.status_code == 404:
                continue
            rec, _ = self.record(who, r)
            self.notes.append(f"링크에 없는 경로: {p} → {r.status_code} {rec['loc']} ({r.kit_file})")
            if p.startswith("/api") and rec["json"]:
                self.signal(7, "접근 제어", f"{shape(p)} JSON 응답이 있다. 칸: {', '.join(rec['json'])}. 화면에 없는 칸이 있는지 비교한다", r.kit_file)
            elif p.endswith("/edit") and r.status_code == 200:
                o = self.client(who).req("OPTIONS", base + p, save=False)  # 저장을 받는 화면인지 바꾸지 않고 묻는다
                allow = o.headers.get("Allow", "")
                if allow and "POST" not in allow:
                    self.no_save.add(shape(p))
                    self.notes.append(f"{shape(p)} 는 보기만 된다(Allow: {allow}). 저장 시험을 하지 않는다")
                    continue
                self.signal(8, "접근 제어", f"{shape(p)} 수정 화면이 있다. 저장할 때 폼에 없는 칸(status, role 등)을 넣어 본다", r.kit_file)
            elif p == "/admin" and r.status_code in (401, 403):
                loose = [k for k, v in self.cookies.items() if (n := cookie_notes(k, v)) and ("서명 없는" in n or "평문" in n)]
                if loose:
                    self.signal(10, "인증·토큰", f"/admin이 {r.status_code}다. 서명 없는 쿠키 {', '.join(loose)}의 역할을 바꿔 "
                                "**이 화면에서** 시험한다. 일반 화면은 이 쿠키를 안 볼 수 있다", r.kit_file)

    def shapes(self, label):
        d = collections.defaultdict(list)
        for u in self.own(label):
            d[self.objects[label][u]].append(u)
        return d

    # --- 숨은 파라미터 ---
    def sig(self, r, names, val, noise=frozenset()):
        t = r.text
        for s in (val, quote(val)):
            t = re.sub(r"([?&;]|&amp;)(" + "|".join(map(re.escape, names)) + r")=" + re.escape(s), "", t) if names else t
        t = re.sub(r'(<input[^>]*type="hidden"[^>]*value=")[^"]*', r"\1", t)
        lines = tuple(x.strip() for x in t.splitlines() if x.strip() and x.strip() not in noise)
        return r.status_code, r.headers.get("Location", ""), lines

    def probe(self, label, url, value, names=None):
        """이름 여러 개를 한 요청에 묶고, 정상 응답과 달라지면 반으로 나눠 범인을 찾는다."""
        # 흔한 이름 + 이 사이트가 실제로 쓰는 이름(폼 칸, 쿼리, 경로 조각)
        own = [x["name"] for f in self.forms.values() for x in f["fields"]]
        own += [w for k in self.known for w in re.split(r"[^A-Za-z_]+", k) if len(w) > 1]
        names = [n for n in dict.fromkeys(names or PARAMS + own + self.own_words) if n not in dict(parse_qsl(urlsplit(url).query))]
        c, start = self.client(label), self.client(label).count
        a, b = self.fetch(label, url, save=False), self.fetch(label, url, save=False)
        if a is None or b is None:
            return {}, 0, "기준 요청 실패"
        la, lb = self.sig(a, [], value)[2], self.sig(b, [], value)[2]
        noise = frozenset(set(la) ^ set(lb))
        join = "&" if urlsplit(url).query else "?"

        def ask(ns, save=False):
            return self.fetch(label, url + join + "&".join(f"{n}={quote(value)}" for n in ns), save=save)
        junk = "zq" + secrets.token_hex(3)
        z = ask([junk])
        base = self.sig(a, [], value, noise)
        if z is not None and self.sig(z, [junk], value, noise) != base:
            return {}, c.count - start, "아무 쿼리에나 반응한다. 손으로 비교해야 한다"
        found, cut = {}, False

        def go(ns):
            nonlocal cut
            if c.count - start >= MAX_PROBE:
                cut = True
                return
            r = ask(ns, save=len(ns) == 1)
            if r is None:
                return
            s = self.sig(r, ns, value, noise)
            if s == base:
                return
            if len(ns) == 1:
                why = f"상태 {base[0]}→{s[0]}" if s[0] != base[0] else "이동 주소가 달라짐" if s[1] != base[1] else "본문이 달라짐"
                hit = [u for u, m in getattr(self, "marks", {}).items() if m in r.text and m not in a.text]
                if hit:
                    why += f", 다른 항목({urlsplit(hit[0]).path})의 내용이 나옴"
                elif value in r.text and value not in a.text:
                    why += ", 넣은 값이 화면에 나옴"
                found[ns[0]] = (why, r.kit_file, bool(hit))
                return
            h = len(ns) // 2
            go(ns[:h])
            go(ns[h:])
        size = max(5, min(GROUP, 3500 // (len(quote(value)) + 12)))  # 주소가 길어 서버가 거절하는 것을 막는다
        for i in range(0, len(names), size):
            go(names[i:i + size])
        return found, c.count - start, f"요청 상한 {MAX_PROBE}에 닿아 일부만 봄" if cut else ""

    def find_params(self, labels):
        who = "A" if "A" in labels else "익명"
        todo = collections.OrderedDict()
        for (label, key, st), p in self.pages.items():
            if st == 200 and label in (who, "익명") and p["ctype"] in ("text/html", "application/json", "text/plain", ""):
                if key not in todo or label == who:
                    todo[key] = (label, p["url"])
        ids = [m.group(1) for u in self.own(who) if (m := re.search(r"/(\d+)(?=/|$)", urlsplit(u).path))] if who == "A" else []
        for key, (label, url) in todo.items():
            m = re.search(r"/(\d+)(?=/|$)", urlsplit(url).path)
            num = next((i for i in ids if not m or i != m.group(1)), None)
            if num is None:  # 내 번호가 하나뿐이면 B의 번호를 쓴다
                num = next((x.group(1) for u in self.own("B") if (x := re.search(r"/(\d+)(?=/|$)", urlsplit(u).path))), "1")
            self.params[key] = {}
            for val in (num, "zqcanary"):
                found, n, note = self.probe(label, url, val)
                self.params[key][val] = {"found": {k: v[0] for k, v in found.items()}, "requests": n, "note": note}
                for name, (why, f, obj) in found.items():
                    if any(m == "GET" and p == key.partition("?")[0] and name in {x["name"] for x in f2["fields"]}
                           for (m, p), f2 in self.forms.items()):
                        continue  # 화면에 보이는 조회 칸이다. 숨은 파라미터가 아니다
                    if val == "zqcanary" and name in self.params[key][num]["found"]:
                        continue  # 번호로 이미 찾은 이름이다
                    area = "접근 제어" if obj or val == num else "SSTI·역직렬화" if "넣은 값" in why else "파일·SSRF"
                    self.signal(10 if obj else 6, area, f"{key} 에 숨은 파라미터 {name}={val}: {why}", f)

    # --- 신호 ---
    def static_signals(self):
        for k, v in self.cookies.items():
            note = cookie_notes(k, v)
            score = 7 if "서명 없는" in note or "평문" in note else 6 if "JWT" in note else 3
            self.signal(score, "인증·토큰", note)
        for (method, path), f in self.forms.items():
            if path in self.no_save:
                continue
            names = {x["name"].lower(): x["type"] for x in f["fields"]}
            kind = self.auth_kind(f)
            if kind == "로그인":
                self.signal(4, "SQLi", f"로그인 폼 {path} ({', '.join(names)})", f["file"])
            if words(path) & {"forgot", "reset", "verify", "otp", "code"}:
                self.signal(6, "인증·토큰", f"비밀번호 재설정·확인 코드 {method} {path} ({', '.join(names)})", f["file"])
            if any(t == "file" for t in names.values()):
                self.signal(4, "파일·SSRF", f"파일 업로드 {method} {path}", f["file"])
            if any(t == "url" or n in ("url", "uri", "link", "webhook", "callback") for n, t in names.items()):
                self.signal(4, "파일·SSRF", f"주소를 받는 칸 {method} {path} "
                            f"({', '.join(n for n, t in names.items() if t == 'url' or 'url' in n)})", f["file"])
            if method == "GET" and any(re.search(r"(^|_)(id|no|num|number|code|idx)$", n) for n in names):
                self.signal(6, "접근 제어", f"번호로 조회하는 폼 {path} ({', '.join(names)}): 남의 번호를 넣어 본다", f["file"])
            if method == "POST" and not kind and len(names) > 1 and not words(path) & {"forgot", "reset", "verify", "preview"}:
                self.signal(4, "접근 제어", f"POST {path} 에 폼에 없는 칸 추가 시험 (role, status, 화면에만 보이는 항목)", f["file"])
            if set(names) & {"q", "query", "search", "keyword", "sort", "order", "filter"}:
                self.signal(5, "SQLi", f"검색·정렬 입력 {method} {path}", f["file"])
            if words(path) & {"profile", "settings", "edit", "account", "me"} and method == "POST":
                self.signal(5, "접근 제어", f"내 정보 수정 폼 {path}: 화면에 없는 칸(role 등) 추가 시험", f["file"])
            if words(path) & {"preview", "render", "template", "card"}:
                self.signal(6, "SSTI·역직렬화", f"미리보기·렌더링 {method} {path}", f["file"])
            if words(path) & {"report", "review", "contact", "feedback"}:
                self.signal(5, "XSS·봇", f"누군가 읽을 수 있는 글 {method} {path}", f["file"])
        for text, (val, f) in self.values.items():
            self.notes.append(f"화면 문구와 서버 값: “{text}” = `{val}` ({f}). 값을 바꿔 저장할 때는 화면 문구가 아니라 서버 값과 같은 형식을 쓴다")
        for key in {p["key"] for p in self.pages.values()} | set(self.known):
            q = {x.lower() for x in key.partition("?")[2].split("&")} & REDIRECT_NAMES
            if q:
                self.signal(6, "파일·SSRF", f"이동할 주소를 받는 {key}: 밖으로도 이동하면, 주소를 검사하는 다른 기능에 이 경로를 넣어 우회한다")
        for path, urls in self.js.items():
            hit = [x for x in urls if words(x) & {"preview", "fetch", "proxy", "import", "crawl", "screenshot", "webhook"} and "/api" in x]
            if hit:
                self.signal(6, "파일·SSRF", f"스크립트가 부르는 {', '.join(hit)}: 주소를 넘기면 서버가 대신 여는지 본다", path)
        for key in self.known:
            q = set(key.partition("?")[2].split("&")) - {""}
            if q & {"file", "path", "name", "filename", "doc", "template", "page", "download"}:
                self.signal(6, "파일·SSRF", f"파일 이름처럼 보이는 쿼리 {key}")
            if q & {"q", "query", "search", "keyword", "sort", "order", "filter"}:
                self.signal(5, "SQLi", f"검색·정렬 쿼리 {key}")
            if words(key) & {"download", "file", "files", "attachment", "upload", "uploads"} and "?" not in key:
                self.signal(4, "파일·SSRF", f"파일을 내려주는 경로 {unquote(key)}")
        for (label, key, st), p in self.pages.items():
            if st in (401, 403) and "{" not in key:
                self.signal(3, "접근 제어", f"{key} 는 {label} 로 {st}", p["file"])

    # --- 실행 ---
    def map(self):
        self.connect()
        self.marks = {}
        desc = self.scope.get("문제 설명", "")
        self.notes.append(f"문제 설명: {desc}" if desc else "scope.md \"문제 설명\" 칸이 비었다. 계정이나 힌트가 빠졌을 수 있으니 사람에게 원문을 묻는다")
        if not desc:
            print("[경고] " + self.notes[-1])
        r = self.fetch("익명", self.base.rstrip("/") + "/robots.txt")
        robots = []
        if r is not None and r.status_code == 200 and "html" not in r.headers.get("Content-Type", ""):
            robots = [a for x in re.findall(r"(?im)^(?:dis)?allow:\s*(/\S*)", r.text)
                      if "*" not in x and (a := self.absolute(r.url, x))]
            self.notes.append(f"robots.txt 경로: {', '.join(urlsplit(x).path for x in robots) or '없음'}")
        self.stage("로그인 전 화면 읽기", lambda: self.crawl("익명", robots))
        if self.soft.keys() & SOFTWARE.keys():
            if "워게임" in self.scope.get("스캐너·퍼징", ""):
                self.stage("공개 소프트웨어 확인", lambda: self.cms([], 500, inner=True))
            else:
                self.notes.append("공개 소프트웨어다. 대회 규칙이 이름 목록 확인(약 500회)을 허용하면 recon.py cms를 돌린다")
        labels = self.stage("계정 준비", self.accounts) or []
        for label in labels:
            self.stage(f"{label}로 화면 읽기", lambda: self.crawl(label, robots + list(self.known.values())))
        if labels and self.create:
            self.stage("내 데이터 만들기", lambda: self.make_data(labels))
            for label in labels:
                self.stage(f"{label} 데이터 화면 읽기", lambda: self.crawl(label, list(self.objects[label])))
            self.stage("접근 제어 비교", lambda: self.access(labels))
        self.stage("로그인 따옴표 시험", self.login_quote)
        self.stage("숨은 파라미터 찾기", lambda: self.find_params(labels))
        self.stage("자주 쓰는 경로 확인", lambda: self.quick_paths(labels))
        self.stage("신호 정리", self.static_signals)
        for label in labels:
            self.client(label).store(label)
        self.save(show=True)

    def stage(self, name, job):
        """한 단계가 실패해도 나머지는 계속하고, 끝날 때마다 결과를 파일에 남긴다."""
        print(f"[{time.time() - self.t0:4.0f}초, 요청 {self.total()}] {name}", flush=True)
        try:
            return job()
        except Exception as e:
            self.notes.append(f"'{name}' 단계가 중간에 멈춤: {type(e).__name__}: {e}")
            print(f"  멈춤: {type(e).__name__}: {e}", flush=True)
        finally:
            self.save()

    def lines(self):
        out = []
        merged = collections.OrderedDict()
        for (label, key, st), p in self.pages.items():
            merged.setdefault((key, st, p["loc"]), []).append(p)
        for (key, st, loc), ps in sorted(merged.items(), key=lambda x: (x[0][0], x[0][1])):
            p = ps[-1]
            who = "/".join(dict.fromkeys(x["label"] for x in ps))
            s = f"GET {unquote(key)} [{who}] {st} {p['len']}B"
            s += f" →{loc}" if loc else ""
            s += f" “{p['title'].split('|')[0].strip()[:24]}”" if p["title"] and st == 200 else ""
            s += f" JSON({','.join(p['json'][:8])})" if p["json"] else ""
            out.append(s + f" {p['file']}")
        for (method, path), f in self.forms.items():
            fs = ", ".join(x["name"] + ("*" if x["required"] else "") + (f":{x['type']}" if x["type"] not in ("text", "textarea") else "")
                           for x in f["fields"] if x["type"] not in ("submit", "button"))
            out.append(f"{method} {path} 폼({fs}) {f['file']}")
        return out

    def save(self, show=False):
        self.signals.sort(key=lambda x: -x[0])
        flags = {(m, f) for c in self.cl.values() for m, f in c.found}
        sec = [f"# 정찰 결과: {self.dir.name}", "",
               "`tools/recon.py map`이 만든 파일이다. 한 줄 요약은 색인일 뿐이다. 판정은 `out/` 원문으로 한다.", ""]
        sec += [f"- 대상: {self.base}", f"- 요청 {self.total()}회, {time.time() - self.t0:.0f}초, 간격 {self.delay}초",
                f"- 만든 것(되돌릴 것): {'; '.join(self.made) or '없음'}",
                f"- 세션: out/sessions.json ({', '.join(x for x in self.cl if x != '익명') or '없음'}). solve.py에서 c.load(\"A\")", ""]
        if flags:
            sec += ["## 플래그 형식 문자열 발견", *[f"- {m} ({f})" for m, f in flags], ""]
        sec += ["## 먼저 볼 것 (신호가 강한 순)", "", "| 순위 | 분야 → 스킬 | 관찰한 것 | 근거 |", "|---|---|---|---|"]
        for i, (sc, area, why, f) in enumerate(self.signals[:18], 1):
            sec.append(f"| {i} | {area} → `{SKILLS[area]}` | {why.replace('|', '/')} | {f or '-'} |")
        if self.soft_lines:
            sec += ["", "## 공개 소프트웨어 (cms)", "", *[f"- {x}" for x in self.soft_lines]]
        sec += ["", "## 구조", "", *[f"- {x}" for x in self.lines()]]
        if self.skipped:
            sec.append(f"- 상태를 바꿀 수 있어 열지 않은 경로: {', '.join(sorted(self.skipped))}")
        if self.matrix or self.near:
            sec += ["", "## 접근 제어", "", *[f"- {x}" for x in self.matrix + self.near]]
        sec += ["", "## 숨은 파라미터 탐색", ""]
        for key, d in self.params.items():
            hit = {f"{n}={v}": w for v, r in d.items() for n, w in r["found"].items()}
            note = " / ".join(sorted({r["note"] for r in d.values() if r["note"]}))
            sec.append(f"- {key}: " + ("; ".join(f"**{k}** {w}" for k, w in hit.items()) or "반응 없음") + (f" ({note})" if note else ""))
        rest = [f"주석: {c} ({f})" for c, f in sorted(self.comments)[:15]] + [f"{k} 안의 경로: {', '.join(v[:30])}" for k, v in self.js.items() if v]
        sec += ["", "## 참고", "", *[f"- {x}" for x in dict.fromkeys(self.notes + rest)]]
        (self.dir / "recon_map.md").write_text("\n".join(sec) + "\n", encoding="utf-8")
        data = {"forms": [{"method": k[0], "path": k[1], "kind": self.auth_kind(f), "fields": f["fields"]} for k, f in self.forms.items()],
                "gets": sorted({p["key"] for (l, k, st), p in self.pages.items() if st == 200}),
                "own": sorted({urlsplit(us[0]).path.strip("/") for us in self.shapes("A").values() if us}
                              | {f"{k[1].strip('/')}/{urlsplit(u).path.rsplit('/', 1)[-1]}" for k, f in self.forms.items()
                                 if k[0] == "POST" and not self.auth_kind(f) for us in self.shapes("A").values() for u in us[:1]}),
                "params": self.params, "cookies": sorted(self.cookies)}
        (self.m.OUT / "recon.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        if not show:
            return
        print("\n".join(sec))
        print(f"\n저장: {self.dir.name}/recon_map.md. 다음: 1순위 신호의 스킬을 연다. 안 해본 것은 recon.py coverage")

    # --- 안 해본 것 (요청 없음) ---
    KINDS = {
        "번호 바꾸기": None,
        "따옴표(SQLi)": re.compile(r"['\"]|\b(or|and|union|select)\b.*(=|\bfrom\b)|--", re.I),
        "템플릿({{ }})": re.compile(r"\{\{|\$\{|<%|#\{"),
        "HTML(XSS)": re.compile(r"<\s*/?\s*[a-z!]|javascript:|onerror", re.I),
        "경로(../)": re.compile(r"\.\./|\.\.\\|%2e%2e|/etc/|/proc/|file://", re.I),
        "주소(SSRF)": re.compile(r"^(https?|gopher|file|dict)://", re.I),
    }

    @staticmethod
    def sent(path):
        """저장된 요청 하나를 (메서드, 모양, 파일, {이름: 값}, 쿠키문자열, 응답 상태)로 읽는다."""
        raw = path.read_text(encoding="utf-8", errors="replace")
        head, _, resp = raw.partition("=" * 20 + " RESPONSE " + "=" * 20)
        first, _, rest = head.partition("\n")
        hdr, _, body = rest.partition("\n\n")
        method, _, url = first.partition(" ")
        u = urlsplit(url)
        vals = [(k, v) for k, v in parse_qsl(u.query, keep_blank_values=True)]
        body = body.strip()
        if re.search(r"(?mi)^content-type:.*multipart", hdr):
            vals += re.findall(r'name="([^"]+)"(?:; filename="[^"]*")?(?:\r?\n[^\r\n]+)*\r?\n\r?\n(.*?)\r?\n--', body, re.S)
        elif body.startswith(("{", "[")):
            try:
                d = json.loads(body)
                vals += [(k, v if isinstance(v, str) else json.dumps(v)) for k, v in d.items()] if isinstance(d, dict) else []
            except ValueError:
                pass
        else:
            vals += parse_qsl(body, keep_blank_values=True)
        ck = re.search(r"(?mi)^cookie: (.*)$", hdr)
        return method, shape(u.path or "/"), path.name, vals, ck.group(1) if ck else "", u.path

    def text_of(self, name):
        f = self.dir / name
        return f.read_text(encoding="utf-8", errors="replace") if f.exists() else ""

    def confirmed(self, reqs):
        """notes.md "확보한 능력"과 상태가 '확인'인 가설에 적힌 out/ 번호를 'POST /login' 모양으로 바꾼다."""
        rows = [l for l in self.text_of("hypotheses.md").splitlines() if re.search(r"\|\s*확인\s*\|", l)]
        rows += re.findall(r"(?m)^- 확보한 능력:.*(?:\n[ \t]+.*)*", self.text_of("notes.md"))
        nums = {int(n) for l in rows for n in re.findall(r"out/(\d{3,})", l)}
        return {f"{r[0]} {r[1]}" for r in reqs if int(r[2].split("_", 1)[0]) in nums}

    def coverage(self):
        f = self.m.OUT / "recon.json"
        if not f.exists():
            sys.exit("먼저 recon.py map을 돌린다")
        d = json.loads(f.read_text(encoding="utf-8"))
        reqs = [self.sent(p) for p in sorted(self.m.OUT.glob("[0-9]*_*.txt"))]
        sess = self.m.OUT / "sessions.json"
        real = {v for s in (json.loads(sess.read_text(encoding="utf-8")).values() if sess.exists() else []) for v in s["cookies"].values()}
        issued = real | {m.group(1) for p in self.m.OUT.glob("[0-9]*_*.txt")
                         for m in re.finditer(r"(?mi)^set-cookie: [^=]+=([^;\n]*)", p.read_text(encoding="utf-8", errors="replace"))}
        done, todo, skipped = [], [], 0
        # 겹쳐 보내기는 단서가 있을 때만 권한다. 사람이 적은 단서(notes.md)면 모두, 정찰이 본 제한 문구면 로그인은 뺀다.
        noted = re.search(r"(?m)^[-\s]*경쟁 상태 단서\s*:\s*\S", self.text_of("notes.md"))
        limited = noted or "`ctf-race-logic`" in self.text_of("recon_map.md")

        def row(what, kind, hits):
            (done if hits else todo).append(f"{what} × {kind}" + (f" ({', '.join(hits[:3])})" if hits else ""))

        def tried(method, sh, name, rx):
            return [r[2] for r in reqs if r[0] == method and r[1] == sh and any(k == name and rx.search(v) for k, v in r[3])]
        for key in d["gets"]:
            sh, _, q = key.partition("?")
            if "{n}" in sh:
                row(f"GET {sh}", "번호 바꾸기", sorted({r[2] for r in reqs if r[1] == sh and r[0] == "GET"})
                    if len({r[5] for r in reqs if r[1] == sh}) > 1 else [])
            got = d["params"].get(key, {})
            row(f"GET {key}", "숨은 파라미터", [f"recon {sum(x['requests'] for x in got.values())}회"] if got else [])
            for n in set(filter(None, q.split("&"))) | {n for x in got.values() for n in x["found"]}:
                for kind, rx in self.KINDS.items():
                    if rx:
                        row(f"GET {sh} ?{n}", kind, tried("GET", sh, n, rx))
                nums = {v for r in reqs if r[1] == sh for k, v in r[3] if k == n and v.isdigit()}
                row(f"GET {sh} ?{n}", "번호 바꾸기", [f"값 {', '.join(sorted(nums)[:5])}"] if len(nums) > 1 else [])
        for fm in d["forms"]:
            what = f"{fm['method']} {fm['path']}"
            names = {x["name"] for x in fm["fields"]}
            for x in fm["fields"]:
                if x["type"] in ("submit", "button", "checkbox"):
                    continue
                if x["type"] == "file":
                    row(f"{what} {x['name']}", "파일 올리기", [r[2] for r in reqs if r[0] == fm["method"] and r[1] == fm["path"]
                                                          and any(k == x["name"] and v.strip() for k, v in r[3])])
                    continue
                kinds = ["따옴표(SQLi)"] if fm["kind"] else ["따옴표(SQLi)", "템플릿({{ }})", "HTML(XSS)"]
                if x["type"] == "url" or re.search(r"url|uri|link|host", x["name"], re.I):
                    kinds = ["주소(SSRF)"]
                elif re.search(r"file|path|template|doc", x["name"], re.I):
                    kinds.append("경로(../)")
                if x["type"] == "password":
                    kinds = ["따옴표(SQLi)"] if fm["kind"] == "로그인" else []
                for kind in kinds:
                    row(f"{what} {x['name']}", kind, tried(fm["method"], fm["path"], x["name"], self.KINDS[kind]))
            if fm["method"] == "POST":
                extra = [r[2] for r in reqs if r[0] == "POST" and r[1] == fm["path"] and {k for k, _ in r[3]} - names]
                if fm["kind"] != "로그인":
                    row(what, "없는 칸 추가(role 등)", extra)
                raced = [r[2] for r in reqs if r[1] == fm["path"] and ".race." in r[2]]
                if raced or noted or (limited and fm["kind"] != "로그인"):
                    row(what, "로그인된 세션에서 목표 화면과 겹쳐 보내기" if fm["kind"] == "로그인" else "동시 요청", raced)
                else:
                    skipped += 1
        for c in d["cookies"]:
            forged = [r[2] for r in reqs if (m := re.search(re.escape(c) + r"=([^;]*)", r[4])) and m.group(1) not in issued]
            row(f"쿠키 {c}", "값 바꾸기", forged)
        print(f"지금까지 보낸 요청 {self.m.request_count()}회 (Client로 보낸 것만)")
        print(f"안 해본 것 {len(todo)}개 (저장된 요청 {len(reqs)}개 기준. 값의 모양으로 분류했으니 '함'도 원문을 확인한다)")
        first = [x for x in todo if any(x.startswith(k + " ") for k in self.confirmed(reqs))]
        if first:
            print(f"\n먼저 할 것 {len(first)}개 (이미 얻은 능력의 근거가 나온 화면)")
            print("\n".join("- " + x for x in first))
            print("\n그다음")
        print("\n".join("- " + x for x in todo if x not in first))
        if skipped:
            print(f"\n동시에 보내기 {skipped}개는 단서가 없어 뺐다. 횟수·수량 제한이 있거나 실패한 요청이 세션·상태를 바꾸면 "
                  "notes.md에 '- 경쟁 상태 단서: 근거'를 적고 다시 돌린다.")
        print(f"\n해본 것 {len(done)}개")
        print("\n".join("- " + x for x in done))

    # --- 숨은 경로 ---
    def hidden(self):
        self.connect()
        f = self.m.OUT / "sessions.json"
        label = "A" if f.exists() and "A" in json.loads(f.read_text(encoding="utf-8")) else "익명"
        if label == "A":
            self.client("A").load("A")
        base = self.base.rstrip("/") + "/"
        misses = [self.fetch(label, base + "zq" + secrets.token_hex(4) + s, save=False) for s in ("", ".txt")]
        soft = {(r.status_code, hashlib.md5(re.sub(r"zq[0-9a-f]{8}\S*", "", r.text).encode()).hexdigest()) for r in misses if r is not None}
        known = set()
        rj = self.m.OUT / "recon.json"
        if rj.exists():
            d = json.loads(rj.read_text(encoding="utf-8"))
            known = {k.partition("?")[0].strip("/") for k in d["gets"]} | {x["path"].strip("/") for x in d["forms"]}
        mine = []
        if rj.exists():  # 내 데이터 주소 뒤에 흔한 동작 이름을 붙여 본다 (/x/3/edit)
            mine = [f"{p}/{a}" for p in d.get("own", []) for a in ("edit", "view", "pdf", "print", "download", "export", "preview", "json", "history")]
        todo = [p for p in dict.fromkeys(HIDDEN + mine) if p not in known and not words(p) & (RISKY - PAGE_OK)]
        print(f"예상 요청 {len(todo)}회, 약 {len(todo) * (self.delay + 0.1):.0f}초 ({label} 로)")
        hits = []
        for p in todo:
            r = self.fetch(label, base + p, save=False)
            if r is None or r.status_code == 404 or (r.status_code, hashlib.md5(r.text.replace(p, "").encode()).hexdigest()) in soft:
                continue
            r2 = self.fetch(label, base + p)
            if r2 is None:
                continue
            self.record(label, r2)
            hits.append(f"/{p} {r2.status_code} {len(r2.content)}B {r2.headers.get('Location', '')} {r2.kit_file}")
        if rj.exists():  # 새로 찾은 화면과 폼도 coverage가 세도록 넣는다
            d["gets"] = sorted(set(d["gets"]) | {p["key"] for p in self.pages.values() if p["status"] == 200})
            have = {(x["method"], x["path"]) for x in d["forms"]}
            d["forms"] += [{"method": k[0], "path": k[1], "kind": self.auth_kind(f), "fields": f["fields"]}
                           for k, f in self.forms.items() if k not in have]
            rj.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
        text = "\n".join("- " + h for h in hits) or "- 새로 찾은 경로 없음"
        with (self.dir / "recon_map.md").open("a", encoding="utf-8") as out:
            out.write(f"\n## 숨은 경로 확인 (흔한 이름 {len(todo)}개)\n\n{text}\n")
        print(text)

    # --- 공개 소프트웨어 (버전, 플러그인) ---
    def cms(self, lists, limit, inner=False):
        if not inner:
            self.connect()
        c = self.client("익명")
        keep, c.delay = c.delay, min(c.delay, 0.1)
        base, w = self.base.rstrip("/") + "/", "익명"
        saved = [p.read_text(encoding="utf-8", errors="replace").partition(" RESPONSE ")[2] for p in self.m.OUT.glob("[0-9]*_*.txt")]
        r = self.fetch(w, base)
        if r is None:
            sys.exit("첫 화면을 열지 못했다")
        self.software(r)
        hay = "\n".join(saved + [r.text])
        for n, (rx, _) in SOFTWARE.items():
            if re.search(rx, hay):
                self.soft.setdefault(n, "")
        out = [f"소프트웨어: {', '.join(self.soft) or '흔적 없음'}"]
        for name in [n for n in self.soft if n in SOFTWARE]:
            for p in SOFTWARE[name][1]:
                x = self.fetch(w, base + p)
                v = re.search(r"(?i)(?:version[>\s:=]*|\?v=|Drupal )(\d+\.[\d.]+)", x.text) if x is not None and x.status_code == 200 else None
                if v:
                    out.append(f"{name} 버전 {v.group(1)} ({x.kit_file})")
        if "WordPress" in self.soft:
            out += self.wordpress(base, w, hay, lists, limit)
        c.delay = keep
        text = "\n".join("- " + x for x in out)
        if inner:
            self.soft_lines = out
            return
        with (self.dir / "recon_map.md").open("a", encoding="utf-8") as f:
            f.write(f"\n## 공개 소프트웨어 (cms)\n\n{text}\n")
        print(text + f"\n요청 {self.total()}회. 다음: 이름과 버전마다 `ctf-known-vuln`의 순서로 본다")

    def wordpress(self, base, w, hay, lists, limit):
        out, seen = [], collections.OrderedDict()
        for kind, n in re.findall(r"/wp-content/(plugins|themes)/([A-Za-z0-9_.-]+)", hay):
            seen.setdefault((kind, n), "화면에 나옴")
        for p in ("wp-json/", "?rest_route=/"):
            r = self.fetch(w, base + p)
            try:
                ns = r.json()["namespaces"] if r is not None else []
            except (ValueError, KeyError, TypeError):
                continue
            out.append(f"REST 이름 공간(플러그인마다 하나씩 생긴다): {', '.join(ns)} ({r.kit_file})")
            break
        r = self.fetch(w, base + "?rest_route=/wp/v2/users")
        try:
            out.append(f"사용자: {', '.join(u['slug'] for u in r.json())} ({r.kit_file})")
        except (ValueError, KeyError, TypeError, AttributeError):
            pass
        names, used = [], []
        for f in map(Path, lists or WP_LISTS):
            if f.is_file():
                got = [x.strip() for x in f.read_text(encoding="utf-8", errors="replace").splitlines()]
                got = [x for x in got if re.fullmatch(r"[A-Za-z0-9_.-]{2,80}", x)]
                used.append(f"{f.name} {len(got)}개")
                names += got
            elif lists:
                sys.exit(f"목록 파일이 없다: {f}")
        full = [n for n in dict.fromkeys(names) if ("plugins", n) not in seen]
        names = full[:limit]
        if not names:
            out.append("플러그인 목록 파일이 없어 이름 확인을 못 했다. --list 파일 로 준다 (한 줄에 이름 하나)")
        shape_of = lambda r, n: (r.status_code, r.headers.get("Location", "").replace(n, ""), len(r.text.replace(n, "")) // 50)
        misses = []
        for _ in range(2):
            j = "zq" + secrets.token_hex(4)
            r = self.fetch(w, f"{base}wp-content/plugins/{j}/", save=False)
            if r is not None:
                misses.append(shape_of(r, j))
        print(f"플러그인 이름 {len(names)}개 확인 ({', '.join(used)}), 약 {len(names) * (self.delay + 0.05):.0f}초", flush=True)
        for i, n in enumerate(names, 1):
            r = self.fetch(w, f"{base}wp-content/plugins/{n}/", save=False)
            if r is not None and r.status_code in (200, 401, 403) and shape_of(r, n) not in misses:
                seen[("plugins", n)] = f"목록에서 찾음({r.status_code})"
                print(f"  찾음: {n}", flush=True)
            if i % 100 == 0:
                print(f"  {i}/{len(names)}", flush=True)
        if len(full) > limit:
            out.append(f"목록 {len(full)}개 중 앞 {limit}개만 봤다 (--limit)")
        for (kind, n), how in seen.items():
            r = self.fetch(w, f"{base}wp-content/{kind}/{n}/" + ("readme.txt" if kind == "plugins" else "style.css"))
            v = re.search(r"(?im)^\W*(?:stable tag|version):\s*([\w.]+)", r.text) if r is not None and r.status_code == 200 else None
            if kind == "plugins":
                self.signal(10, "알려진 취약점", f"플러그인 {n} {v.group(1) if v else '(버전 모름)'}: 이 이름과 버전의 알려진 취약점을 확인한다",
                            r.kit_file if r is not None else "")
            out.append(f"{'플러그인' if kind == 'plugins' else '테마'} **{n}** 버전 {v.group(1) if v else '모름'} · {how} ({r.kit_file if r is not None else '-'})")
        if not any(k == "plugins" for k, _ in seen):
            out.append("찾은 플러그인 없음. 목록에 없는 이름일 수 있으니 '없다'로 적지 않는다")
        return out

    # --- 번호 훑기 ---
    @staticmethod
    def form_of(r):
        """내용이 아니라 모양으로 묶는다: 상태, 이동 주소, 태그 순서나 JSON 칸 이름."""
        t = r.text
        if "json" in r.headers.get("Content-Type", ""):
            body = ",".join(re.findall(r'"([A-Za-z_]\w*)"\s*:', t))
        elif "<" in t:
            body = "".join(re.findall(r"</?([a-zA-Z][\w]*)", t))
        else:
            body = str(len(t) // 20)
        return r.status_code, shape(urlsplit(r.headers.get("Location", "")).path), hashlib.md5(body.encode()).hexdigest()[:8]

    def ids(self, who, path, lo, hi, near, data):
        self.connect()
        if who != "익명":
            self.client(who).load(who)
        c = self.client(who)
        path = "/" + path.lstrip("/")
        if "{n}" not in path + "".join(data):
            sys.exit("번호 자리에 {n}을 쓴다. 예: '/orders/{n}/receipt' 또는 --data 'order_id={n}'")
        nums = list(range(lo, hi + 1))
        if not nums or len(nums) > 2000:
            sys.exit("한 번에 1~2000개까지. --from, --to로 나눠서 한다")
        if near is not None:
            nums.sort(key=lambda n: abs(n - near))
        tag = hashlib.md5(f"{who} {path} {data}".encode()).hexdigest()[:6]
        log, done = self.m.OUT / f"ids_{self.m.slug(path)}_{tag}.tsv", {}
        if log.exists():
            for l in log.read_text(encoding="utf-8").splitlines():
                n, g, size = l.split("\t")
                done[int(n)] = (g, int(size))
        todo = [n for n in nums if n not in done]
        print(f"번호 {len(todo)}개, 약 {len(todo) * (self.delay + 0.03):.0f}초 ({who} 로). 기록: out/{log.name}", flush=True)
        kept, fails = collections.Counter(g for g, _ in done.values()), 0

        def ask(n, save):
            kw = {"data": [tuple(x.replace("{n}", str(n)).partition("=")[::2]) for x in data]} if data else {}
            return c.req("POST" if data else "GET", self.base.rstrip("/") + path.replace("{n}", str(n)), save=save, **kw)
        with log.open("a", encoding="utf-8") as f:
            for i, n in enumerate(todo, 1):
                try:
                    r = ask(n, False)
                except Exception as e:
                    fails += 1
                    print(f"  {n}: {type(e).__name__}")
                    if fails >= 5:
                        print("요청이 5번 실패해 멈춘다. 같은 명령을 다시 하면 이어서 한다")
                        break
                    continue
                g = " ".join(map(str, self.form_of(r)))
                kept[g] += 1
                done[n] = (g, len(r.content))
                f.write(f"{n}\t{g}\t{len(r.content)}\n")
                f.flush()
                if c.found or kept[g] <= 2:         # 모양마다 두 개만 원문을 남긴다
                    c.found, had = [], bool(c.found)
                    ask(n, True)
                    if had:
                        c.found = c.found or [("", c.last)]
                        print(f"플래그 형식이 나와서 멈춘다: 번호 {n} ({c.last})")
                        break
                if i % 100 == 0:
                    print(f"  {i}/{len(todo)}", flush=True)
        groups = collections.defaultdict(list)
        for n, (g, size) in sorted(done.items()):
            groups[g].append((n, size))
        print("모양별로 묶은 결과 (적은 것부터 본다)")
        for g, v in sorted(groups.items(), key=lambda x: len(x[1])):
            sizes = [s for _, s in v]
            print(f"- {len(v)}개: 상태 {g.split()[0]}, 크기 {min(sizes)}~{max(sizes)}B, 번호 {', '.join(str(n) for n, _ in v[:8])}{' ...' if len(v) > 8 else ''}")


def main():
    ap = argparse.ArgumentParser(description="CTF 블랙박스 정찰", allow_abbrev=False)
    ap.add_argument("cmd", choices=["map", "params", "coverage", "hidden", "cms", "ids"])
    ap.add_argument("folder", help="문제 폴더")
    ap.add_argument("path", nargs="?", help="params: 볼 경로 (예: /items/3). ids: 번호 자리에 {n} (예: '/items/{n}')")
    ap.add_argument("--path", dest="path_opt", help=argparse.SUPPRESS)   # 경로를 이렇게 줘도 받는다
    ap.add_argument("--value", default="1", help="params: 넣을 값 (기본 1). 내 다른 데이터의 번호가 가장 좋다")
    ap.add_argument("--paths", action="store_true", help="params: 값 대신 경로 조작 확인값(필터 우회, 이중 인코딩 포함)을 차례로 넣는다")
    ap.add_argument("--as", dest="who", default="A", help="params: 어느 세션으로 (A, B, 익명. 기본 A)")
    ap.add_argument("--delay", type=float, help="요청 간격 초 (기본 0.5, cms와 ids는 0.1)")
    ap.add_argument("--from", dest="lo", type=int, default=1, help="ids: 첫 번호 (기본 1)")
    ap.add_argument("--to", dest="hi", type=int, default=100, help="ids: 끝 번호 (기본 100)")
    ap.add_argument("--near", type=int, help="ids: 이 번호와 가까운 것부터 본다")
    ap.add_argument("--data", action="append", default=[], metavar="이름=값", help="ids: POST로 보낼 폼 값. 값에 {n}을 쓸 수 있다")
    ap.add_argument("--list", action="append", default=[], metavar="파일", help="cms: 플러그인 이름 목록 (없으면 설치된 목록을 찾는다)")
    ap.add_argument("--limit", type=int, default=500, help="cms: 목록에서 볼 개수 (기본 500)")
    ap.add_argument("--no-create", action="store_true", help="map: 내 데이터를 만들지 않는다")
    ap.add_argument("--login", action="append", default=[], metavar="아이디:비밀번호",
                    help="map: 문제 설명에 주어진 계정. 두 번 쓰면 A, B")
    a = ap.parse_args()
    a.path = a.path or a.path_opt
    if a.delay is None:
        a.delay = 0.1 if a.cmd in ("cms", "ids") else 0.5
    rc = Recon(a.folder, a.delay, not a.no_create, a.login)
    atexit.register(lambda: print(rc.m.time_left(rc.scope)))
    if a.cmd == "coverage":
        return rc.coverage()
    if a.cmd == "map":
        return rc.map()
    if a.cmd == "hidden":
        return rc.hidden()
    if a.cmd == "cms":
        return rc.cms(a.list, a.limit)
    if not a.path:
        ap.error(f"{a.cmd}에는 경로가 필요하다")
    if a.cmd == "ids":
        return rc.ids(a.who, a.path, a.lo, a.hi, a.near, a.data)
    rc.connect()
    if a.who != "익명" and not (rc.m.OUT / "sessions.json").exists():
        print("저장된 세션이 없어 익명으로 보낸다")
        a.who = "익명"
    if a.who != "익명":
        rc.client(a.who).load(a.who)
    url, rj = urljoin(rc.base, a.path), rc.m.OUT / "recon.json"
    d = json.loads(rj.read_text(encoding="utf-8")) if rj.exists() else None
    if d:
        rc.own_words = [x["name"] for f in d["forms"] for x in f["fields"]] + [
            w for k in d["gets"] for w in re.split(r"[^A-Za-z_]+", k) if len(w) > 1]
    total, any_hit = 0, False
    for value in PATHS if a.paths else [a.value]:
        found, n, note = rc.probe(a.who, url, value)
        total += n
        if d:
            d["params"].setdefault(ukey(url), {})[value] = {"found": {k: v[0] for k, v in found.items()}, "requests": n, "note": note}
            rj.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
        if note:
            print(note)
        for k, (why, f, _) in found.items():
            any_hit = True
            print(f"- {k}={value}: {why} ({f})", flush=True)
        if found and a.paths:
            break  # 통하는 방식을 찾았으면 나머지 우회는 시험하지 않는다
    print(f"요청 {total}회" + ("" if any_hit else ". 반응 없음"))


if __name__ == "__main__":
    main()
