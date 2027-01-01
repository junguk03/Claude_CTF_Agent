# 필요할 때만 여는 자료

`SKILL.md`가 가리킬 때 그 부분만 읽는다. `recon.md` 표는 길어서 `notes.md`에 안 들어갈 때만 쓴다(`_template/recon.md`를 문제 폴더로 복사한다). 명령은 문제 폴더 안에서 실행한다.
- A: 소스가 있을 때  /  B: 블랙박스에서 정찰 도구가 못 보는 것(문서의 뜻, Burp 기록, 쿠키 구조, 신뢰 관계)

## A. 소스 있음

### A1. 구조 파악
- Dockerfile, docker-compose.yml, 진입점, 라우트 정의, 의존성 파일(package.json, requirements.txt, composer.json, pom.xml, go.mod)과 버전.
- 프록시(nginx 등)와 앱이 나뉘어 있으면 둘 다 본다.
- `recon.md` "구성 요소와 경로"에 적는다.

### A2. 플래그 역추적
플래그를 읽는 코드부터 거꾸로 간다.
```bash
grep -rniE 'flag' src/ > out/grep_flag.txt
find src -iname 'Dockerfile*' -o -iname 'docker-compose*' -o -iname '*.sh' | xargs grep -niE 'flag|COPY|ENV|RUN|chmod|chown|USER|ENTRYPOINT|CMD'
```
- 플래그가 어디 있나: 파일(경로, 권한, 소유자), 환경 변수, DB 시드, 관리자 봇 쿠키, `/readflag` 같은 실행 파일(→ 명령 실행이 필요).
- 그 값을 읽거나 돌려주는 코드(`파일:줄`) → 그 코드에 닿는 경로 → 필요한 조건(권한, 세션 값, 내부 요청) → 그 조건을 만드는 입력.
- `notes.md` 방향 한 줄에 옮긴다.

### A3. 입력 지점 표
`recon.md` "구성 요소와 경로" 표를 채운다: 경로 | 메서드 | 입력 위치(쿼리·본문·쿠키·헤더·파일·경로) | 파라미터 | 인증 | 처리 위치(`파일:줄`).

### A4. 위험 함수 grep
언어에 맞는 것만 돌린다. 결과는 `out/grep_*.txt`.
```bash
# PHP
grep -rnE --include='*.php' 'eval\(|assert\(|system\(|exec\(|shell_exec|passthru|popen|proc_open|`|include|require|file_get_contents|file_put_contents|fopen|unserialize|preg_replace|extract\(|parse_str|\$\$|move_uploaded_file|simplexml_load|loadXML|->query\(|mysqli_query|==' src/ > out/grep_php.txt
# Node
grep -rnE --include='*.js' --include='*.ts' --include='*.mjs' 'eval\(|new Function|child_process|exec\(|execSync|spawn|vm\.|res\.render|render\(|innerHTML|dangerouslySetInnerHTML|merge\(|extend\(|__proto__|constructor|\.query\(|\$where|readFile|sendFile|path\.join|res\.redirect|serialize|yaml\.load|fetch\(|axios' src/ --exclude-dir=node_modules > out/grep_node.txt
# Python
grep -rnE --include='*.py' 'eval\(|exec\(|os\.system|subprocess|popen|pickle|yaml\.load|render_template_string|Template\(|\.format\(|send_file|send_from_directory|open\(|execute\(|raw\(|redirect\(|requests\.|urllib|secret_key|SECRET' src/ > out/grep_py.txt
# Java
grep -rnE --include='*.java' --include='*.jsp' --include='*.xml' 'Runtime\.getRuntime|ProcessBuilder|ObjectInputStream|readObject|XMLDecoder|XStream|enableDefaultTyping|@JsonTypeInfo|ScriptEngine|parseExpression|SpEL|Ognl|lookup\(|createQuery|createStatement|executeQuery|DocumentBuilder|SAXParser|new File\(|getResource|Paths\.get|sendRedirect' src/ > out/grep_java.txt
```
나온 줄마다 "사용자 입력이 여기까지 오는가"를 A3 표와 맞춰 본다.

### A5. 인증·권한
- 로그인·가입·비밀번호 재설정, 세션 생성 위치, 권한 검사 미들웨어와 그것이 빠진 라우트.
- 비교 방식(`==` 타입 저글링, `strcmp`에 배열, 대소문자, 앞뒤 공백), 하드코딩된 비밀키·기본 계정.

### A6. 쿠키·토큰 분석
- 세션 서명 키의 출처(.env, 기본값, 짧은 랜덤), 세션 저장 방식(클라이언트 서명 쿠키인지 서버 저장인지).
- JWT 라이브러리 설정: 허용 알고리즘(none, HS/RS 혼동), 키 하드코딩, `kid`·`jku` 처리, 만료 검사.
- 토큰 생성 방식: 순번, 시각 기반, 시드 고정 난수, uuid1, 짧은 길이.
- CSRF 토큰과 OAuth state를 실제로 검증하는 코드가 있는지.
- `recon.md` "쿠키·토큰"에 적는다.

### A7. 해석 차이
검사하는 쪽과 쓰는 쪽이 같은 값을 다르게 읽는 곳을 찾는다.
- URL 파서 두 개(검사용 `urlparse`와 실제 요청 라이브러리), 경로 정규화(`..`, `%2e`, `//`, `;`, 역슬래시), 프록시와 앱의 경로 규칙.
- 중복 파라미터·중복 JSON 키, Content-Type에 따라 다른 본문 파서, 배열·객체가 문자열 자리에 들어오는 경우.
- 대소문자·유니코드 정규화, 정규식 앵커(`^`·`$`·여러 줄), 길이 제한 뒤 자르기, 디코딩 횟수(이중 인코딩).

### A8. 로컬 재현
대상에 보내기 전에 Docker로 로컬에서 먼저 성공시킨다.
```bash
cd src && docker compose up -d --build   # 또는 docker build / docker run
```
- 플래그 자리에 가짜 값을 넣고 로컬에서 `python3 solve.py http://localhost:포트`로 확인한다.
- 로컬 플래그는 가짜다. 성공 판정은 대상 응답으로만 한다 (CLAUDE.md 1번).

---

## B. 블랙박스에서 더 볼 것

### B1. 문서 먼저
- 문서·정책·보안·도움말·소개·API 문서 페이지 전문을 먼저 읽고 원문을 `out/`에 저장한다.
- `recon.md` "문서 요약"에 핵심 문장을 인용한다. 설계 설명에 취약점이 그대로 적혀 있는 경우가 많다(예: "관리자가 신고된 링크를 확인합니다", "캐시합니다", "내부 서비스가 ...를 믿습니다").

### B2. Burp 기록에서 기능 지도
- `src/` 안의 파일을 이름과 상관없이 찾는다. base64면 푼다.
```bash
grep -rlE '<items burpVersion|<item>' src/ ; file src/*
```
- 대상 호스트 항목만 뽑는다(다른 호스트는 무시하고 파일에 적지 않는다, CLAUDE.md 8번).
```bash
python3 - src/파일 대상호스트 <<'PY'
import base64, sys, xml.etree.ElementTree as ET
path, host = sys.argv[1], sys.argv[2]
seen, dump = set(), open("out/burp_dump.txt", "w", encoding="utf-8")
for it in ET.parse(path).getroot().iter("item"):
    if (it.findtext("host") or "") != host:
        continue
    def body(tag):
        e = it.find(tag)
        if e is None or e.text is None: return ""
        raw = base64.b64decode(e.text) if e.get("base64") == "true" else e.text.encode()
        return raw.decode("utf-8", "replace")
    m, p, s = it.findtext("method"), it.findtext("path"), it.findtext("status")
    seen.add(f"{m} {p.split('?')[0]} {s}")
    dump.write(f"===== {m} {p} -> {s}\n{body('request')}\n----- response\n{body('response')}\n\n")
open("out/burp_endpoints.txt", "w").write("\n".join(sorted(seen)) + "\n")
print(len(seen), "endpoints")
PY
```
- `out/burp_endpoints.txt`로 `recon.md` "구성 요소와 경로" 표와 "인증 흐름"을 채운다. 기록 속 쿠키·토큰 값은 구조 파악에만 쓴다.

### B3. 서버 종류 추정
- 응답 헤더: `Server`, `X-Powered-By`, `Via`, `X-Cache`, CSP.
- 쿠키 이름: `PHPSESSID`(PHP), `connect.sid`(Express), `JSESSIONID`(Java), `session`(Flask), `sessionid`·`csrftoken`(Django), `laravel_session`, `_..._session`(Rails).
- 오류 페이지: 없는 경로, 잘못된 메서드, 깨진 JSON을 각 한 번 보내 본다(Werkzeug, `Cannot GET`(Express), Whitelabel(Spring), nginx·Apache 기본 페이지).
- 근거 `out/` 파일과 함께 `recon.md`에 적는다.

### B4. 쿠키·토큰 분석
- `recon.md` "쿠키·토큰" 칸에 이름, 발급 위치, 속성(HttpOnly, SameSite, Secure), 형식을 적는다.
- JWT면 디코딩해서 알고리즘과 내용(사용자 ID, 권한, 만료)을 적는다. 서명 키가 약하거나 검증이 빠졌을 가능성은 가설로 올린다.
```bash
python3 -c 'import sys,base64,json;[print(json.loads(base64.urlsafe_b64decode(p+"="*(-len(p)%4)))) for p in sys.argv[1].split(".")[:2]]' '<JWT>'
```
- Flask 세션 쿠키는 앞부분이 base64 JSON이다(`.`으로 시작하면 zlib 압축).
- 값이 예측 가능한지(순번, 시각 기반, 짧은 길이): 인스턴스 안에서 계정이나 토큰을 두세 번 새로 받아 비교하는 가설을 만든다.
- CSRF 토큰과 OAuth state를 실제로 검증하는지(빼기, 다른 값, 다른 세션 값) 확인하는 가설을 만든다.

### B5. 플래그 위치 추정
- 문제 설명, 이름(문제·레포·계정·경로 이름), 문서 문구에서 플래그가 있을 곳을 적는다(관리자 페이지, 다른 사용자 데이터, 봇 쿠키, 서버 파일, 비공개 저장소 등).
- `recon.md` "플래그 위치 추정"에 근거와 함께 적는다.

### B6. 신뢰 경계
- 누가 무엇을 검사 없이 믿는지: 사용자 입력, 공유 자원(업로드 파일, 공용 저장소), 캐시, 다른 서비스·내부 API, 프록시 헤더(`X-Forwarded-For`, `Host`).
- `recon.md` "신뢰 경계" 표에 적는다.
