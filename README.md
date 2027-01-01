# 웹 CTF 키트 (v5)

Claude Code로 웹 CTF·워게임 문제를 풀 때 쓰는 규칙과 템플릿이다.
에이전트가 범위를 지키고, 플래그로 이어지는 것만 시험하고, 막혔을 때 쓸 도구와 스킬을 갖게 한다.

## 파일 안내

**처음 보면 이 셋만 알면 된다**

| 파일 | 무엇인가 | 누가 읽나 |
|---|---|---|
| `README.md` | 키트 설명서 (이 파일) | 사람 |
| `CLAUDE.md` | 항상 지키는 규칙. 이름을 바꾸면 Claude Code가 못 읽는다 | Claude (자동) |
| `LESSONS.md` | 전에 겪은 오류와 고친 방법. 이름을 바꾸면 hook이 못 읽는다 | Claude (hook이 매 세션 자동으로 넣음) |

**문제를 풀 때 쓰는 것**

```
new.sh                새 문제 폴더 만들기
_template/            새 문제 폴더의 원본 (new.sh가 복사한다)
  scope.md              범위: 대회/워게임, 문제 페이지, 대상 주소, 규칙 원문
  recon.md              정찰: 경로, 인증, 쿠키·토큰, 플래그 위치
  notes.md              방향 한 줄, 확보한 능력, 사실, 시험한 것
  hypotheses.md         가설 표 (사람이 시킬 때만)
  attempt.md            지금 하는 시험 하나 (가설 표를 쓸 때만)
  writeup.md            라이트업
  solve.py              요청을 보내고 응답 원문을 저장하는 스크립트
  check_hypotheses.py   가설 표 검사
  src/ , out/           받은 파일 , 서버 응답 원문
tools/recon.py        블랙박스 정찰 도구 (map, params, coverage, hidden, cms, ids)
tools/bench_guide.md  공개 벤치를 윈도우·칼리에서 돌리는 순서
tools/bench_run.py    벤치 여러 문제를 문제마다 새 세션으로 동시에 풀고 채점
tools/bench_night.sh   키트 있이/없이 비교를 자는 동안 차례로 돌리기
tools/bench_trace.py   벤치에서 세션이 한 일을 짧게 뽑기(플래그와 긴 값은 가림)
```

**Claude 설정** (숨김 폴더)

```
.claude/skills/web-ctf/     푸는 순서 (/web-ctf). reference.md는 소스가 있거나 더 볼 때만
.claude/skills/ctf-*/       취약점별 스킬 8개
.claude/hooks/, settings.json   규칙을 강제하는 hook과 등록
.claude/allowed_hosts.txt   사람이 허락한 추가 호스트
.claude/state/              실패 기록·카운터 (저장소에 안 올라감)
```

**내 컴퓨터에만 있는 것** (저장소에 안 올라감)

| 이름 | 무엇인가 |
|---|---|
| `이어하기.md` | 지금 상태와 다음 할 일. 새 세션은 이것부터 읽는다 |
| `glasshouse/` | GlassHouse 12문제 풀이 기록, 결과표, 블로그 초안 (`_먼저읽기.md`부터) |
| `참고자료/` | 논문 해설 PDF |
| `AGENTS.md`, `.agents/`, `.codex/` | Codex용 사본. 차례로 `CLAUDE.md`, 스킬, hook과 같은 내용이다. Codex를 안 쓰면 없어도 된다 |

문제 폴더도 저장소에 올라가지 않는다(`.gitignore`가 허용한 파일만 올린다). 다 푼 문제는 `glasshouse/`처럼 대회 이름 폴더로 옮긴다. 루트에 남은 문제 폴더 중 가장 최근 것의 `notes.md`가 새 세션에 자동으로 들어가기 때문이다.

## 쓰는 법

```bash
./new.sh 문제이름 http://대상 'flag{...}'
```

1. `문제이름/scope.md` 나머지 칸을 채운다. 문제 페이지 캡처는 `src/`에 넣는다.
2. 받은 소스나 Burp 기록을 `문제이름/src/`에 넣는다.
3. 이 폴더에서 Claude Code를 열고 `/web-ctf 문제이름`으로 시작한다.
4. `solve.py`는 `requests`가 있는 파이썬으로 실행한다: `python3 solve.py http://대상`

## 푸는 순서

0. 범위 확인: `scope.md`가 비었거나 대상 주소가 문제 페이지와 다르면 대상에 요청하지 않는다.
1. 갈래 나누기
   - **A. 소스 있음**: 구조 파악 → 플래그 역추적 → 입력 지점 표 → 위험 함수 grep → 인증·권한 → 쿠키·토큰 → 해석 차이 → Docker 로컬 재현
   - **B. 블랙박스**: 화면 열기 → 종류를 짐작하면 그 취약점 스킬. 막혔을 때만 정찰 도구(`map`) → 안 해본 것(`coverage`) → 숨은 경로(`hidden`). 도구가 못 보는 것은 문서 → Burp 기록으로 기능 지도 → 서버 종류 → 쿠키·토큰 → 플래그 위치 추정 → 신뢰 경계
2. `notes.md`에 방향 한 줄: 플래그가 있을 곳 → 필요한 능력 → 그 능력을 줄 곳. 이어지지 않으면 시험하지 않는다
3. 필터에 막히면 막힌 글자를 한 번에 정리하고 다른 표기를 찾는다
4. 새 능력을 얻으면 그 능력으로 보이는 것을 먼저 훑고 방향을 다시 쓴다
5. 플래그가 나오면 바로 끝낸다. `writeup.md`는 사람이 시키면 쓴다

## 정찰 도구와 취약점별 스킬 (블랙박스)

```bash
python3 tools/recon.py map 문제이름   # requests가 있는 파이썬으로. Mac에서는 /usr/local/bin/python3
```

| 명령 | 하는 일 |
|---|---|
| `map` | 계정 A·B 가입, 화면 읽기, 내 데이터 만들기, 접근 제어 비교, 로그인 따옴표 시험, 숨은 파라미터 찾기, 자주 쓰는 경로 확인. 결과는 `recon_map.md` (약 200회 요청, 2~3분) |
| `params` | 한 경로의 숨은 파라미터만 다시 찾기. `--paths`를 붙이면 경로 조작값을 필터 우회 방식별로 넣는다 |
| `coverage` | 저장된 요청에서 입력 × 시험 종류를 세어 안 해본 것 출력 (요청 없음) |
| `hidden` | 찾은 화면에서 답이 없을 때 흔한 경로 이름 확인 (약 180회) |
| `cms` | 워드프레스 같은 공개 소프트웨어의 버전, 플러그인, 사용자 찾기. 플러그인 이름은 컴퓨터에 깔린 metasploit·nmap 목록을 쓰거나 `--list 파일`로 준다 |
| `ids` | 번호를 차례로 열어 모양이 다른 응답만 추린다. 끊기면 이어서 한다 (1000개에 약 2분) |

`map`은 계정과 데이터를 만든다. 계정이 주어진 문제는 `--login 아이디:비밀번호`, 만들지 않으려면 `--no-create`.
WebSocket, 자바스크립트로만 그리는 화면, CAPTCHA가 있는 가입은 못 본다.

스킬: `ctf-access-control`, `ctf-auth-token`, `ctf-sqli`, `ctf-ssti-deser`, `ctf-file-ssrf`, `ctf-xss-bot`, `ctf-race-logic`, `ctf-known-vuln`.

## 확인 결과

내가 만든 끝난 대회(GlassHouse Christmas CTF)의 웹 문제 12개를 소스 없이 풀게 했다. 11개에서 플래그를 찾았다(2026-12-27, Sonnet 5.5).

| 구분 | 문제 |
|---|---|
| 첫 시도에 도움 없이 찾음 (7) | deadline, mirror, gift, quote-reply, portal, staff, santa |
| 조건이 붙음 (4) | records(키트를 고친 뒤 2차), preview(내부 주소 허용 1회), party-desk(소스 일부 제공, 중간에 모델 바뀜), ticket(마지막에 모델 바뀜) |
| 못 찾음 (1) | review(취약점은 찾았지만 넣은 값이 틀림) |

- 12개 중 10개는 풀이를 볼 수 있는 상태에서 키트를 만들었다. deadline은 문제 설명을, gift는 경로 하나를 알려 줬다. 처음 보는 문제의 성적이 아니다.
- 답변이 모델의 안전장치에 막히면 멈춘다. 막힘을 피하려고 지시문을 바꾸지 않는다.

## 가설 관리 규칙 (가설 표를 쓸 때만)

기본으로는 쓰지 않는다. 오래 걸리는 대회 문제에서 사람이 시킬 때 쓴다.

- 근거(`src/파일:줄` 또는 `out/` 파일)가 없으면 표가 아니라 "아이디어"에 둔다.
- 시험 전에 참·거짓일 때 예상 결과를 적고, 정상값 대조 요청을 보낸다.
- 확인·기각에는 `out/` 또는 `src/` 증거가 있어야 한다. 확인 전에 다른 설명 하나를 배제한다.
- 가설 하나에 시도 2번까지(넘으면 보류). 3번 연속 기각이면 정찰로 돌아간다.
- 시험하기 전에 먼저 적는다. 처음부터 확인·기각으로 적힌 행은 검사에 걸리고, 증거 칸에 `(사후)`를 붙여야 통과한다.
- 행을 넣거나 상태를 바꾸면 `python3 check_hypotheses.py`가 통과해야 다음으로 간다.

## hook이 강제하는 것

| 시점 | 하는 일 | 근거 |
|---|---|---|
| 세션 시작·`/clear`·대화 요약 뒤 | `LESSONS.md`, 가장 최근 문제의 `notes.md` 현재 상태, 정리 안 된 실패를 넣는다 | 대화 요약으로 교훈이 빠지는 것 방지 |
| Bash 실행 전 | `git add/commit/push` 차단 | CLAUDE.md 9번 |
| Bash 실행 전 | 네트워크 도구(curl, wget, nc, sqlmap 등)가 완성된 `scope.md`의 대상·수신 주소, 로컬, `allowed_hosts.txt`가 아닌 호스트로 가면 차단 | CLAUDE.md 2번 |
| 파일 수정 전 | `.claude/hooks/`, `.claude/settings.json`, `.claude/allowed_hosts.txt` 수정 차단 | 강제 장치를 에이전트가 끄지 못하게 |
| Bash 실행 후 | 출력에 `LESSONS.md` 증상 문구가 있으면 그 교훈을 알려준다 | 원격 로그(CI job 로그 등)는 명령이 성공해도 실패 내용을 담고 있다 |
| Bash 실행 후 | 출력에 플래그 형식이 나오면 멈추고 보고하라고 알린다 (명령에 넣은 문자열이면 반사 가능성 표시) | CLAUDE.md 1번 |
| 파일 수정 후 | `hypotheses.md`를 고치면 `check_hypotheses.py`를 자동 실행, 실패하면 되돌려 보낸다 | CLAUDE.md 4번 |
| 파일 수정 후 | `writeup.md`, 블로그 글에 JWT·쿠키·토큰 값이 있으면 가리라고 되돌려 보낸다 | CLAUDE.md 8번 |
| 파일 수정 후 | 문제 폴더의 `.yml`·`.sh` 등이 `LESSONS.md` 쓰기 검사 정규식에 걸리면 경고 | 같은 실수 반복 방지 |
| 도구 호출 30번마다 | `notes.md` 정리와 보고를 알린다 | CLAUDE.md 5번 |
| Bash 실패 후 | 교훈과 맞으면 알려주고, 처음 보는 실패는 `.claude/state/`에 기록 | 원인 기록 강제 |
| 응답을 끝내려 할 때 | 기록 안 된 새 실패가 있으면 한 번 멈추고 `LESSONS.md`에 적거나 dismiss하라고 한다 | 원인 기록 강제 |

`python3 .claude/hooks/kit_hooks.py check`로 `LESSONS.md` 형식을 검사한다. hook은 `/hooks`로 등록됐는지 확인한다.

## 한계

- hook은 코드로 확인할 수 있는 것만 강제한다. 가설의 질, 다른 설명 배제, 시도 횟수 같은 판단은 여전히 에이전트가 지키는 약속이라 사람이 지켜본다.
- 범위 검사는 명령 문자열에 보이는 주소만 본다. 스크립트 파일 안의 주소는 `solve.py`의 범위 검사가 맡는다.
- hook 자체에 오류가 나면 작업을 막지 않고 통과시킨다(hook이 깨져 모든 작업이 멈추는 것보다 낫다). 오류 메시지가 보이면 사람이 고친다.
- CAPTCHA, 봇 차단, 플랫폼 로그인 같은 보호 장치에 막히면 사람이 진행한다.
- 대회 플랫폼 계정, 로그인, 플래그 제출은 사람이 한다.
