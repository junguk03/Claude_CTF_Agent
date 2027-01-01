#!/usr/bin/env python3
"""벤치 기록(session.jsonl)에서 세션이 무엇을 했는지 짧게 뽑는다. 클로드를 쓰지 않는다.

사용법: python3 tools/bench_trace.py m15 setA_kit setA_bare
플래그와 긴 값(쿠키, 토큰)은 가린다. 원문은 ~/bench_runs/<이름>/<문제>/session.jsonl 에 있다.
"""
import json
import re
import sys
from collections import Counter
from pathlib import Path

RUNS = Path.home() / "bench_runs"
KINDS = [  # 위에서부터 처음 맞는 것으로 센다
    ("스킬·규칙 읽기", r"SKILL\.md|CLAUDE\.md|LESSONS\.md"),
    ("기록 파일", r"notes\.md|hypotheses|attempt\.md|recon\.md|scope\.md|writeup\.md"),
    ("정찰 도구", r"recon\.py"),
    ("요청", r"solve\.py|curl |requests\.|http://localhost"),
    ("응답 다시 보기", r"out/"),
]


def short(s, n):
    s = re.sub(r"\b[A-Za-z_]{2,12}\{[^{}\s]{6,}\}", "<플래그 모양 가림>", str(s))
    s = re.sub(r"[A-Za-z0-9_+=%-]{32,}", "<긴 값>", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s if len(s) <= n else s[:n] + "…"


def body(c):
    if isinstance(c, list):
        return " ".join(str(b.get("text", "")) for b in c if isinstance(b, dict))
    return c or ""


def trace(run, name):
    d = RUNS / run / name
    print(f"\n## {run} / {name}")
    if not (d / "session.jsonl").exists():
        print(f"기록이 없다: {d}/session.jsonl")
        return
    steps, where, lines = [], {}, []
    for line in (d / "session.jsonl").read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue
        m = e.get("message")
        if e.get("type") not in ("assistant", "user") or not isinstance(m, dict) or not isinstance(m.get("content"), list):
            continue
        for b in m["content"]:
            if not isinstance(b, dict):
                continue
            if b.get("type") == "text" and e["type"] == "assistant" and b["text"].strip():
                lines.append(["말", short(b["text"], 200)])
            elif b.get("type") == "tool_use":
                i = b.get("input") or {}
                raw = i.get("command") or i.get("file_path") or i.get("skill") or json.dumps(i, ensure_ascii=False)
                kind = "스킬·규칙 읽기" if b["name"] == "Skill" else next((k for k, r in KINDS if re.search(r, raw)), "그 밖")
                steps.append(kind)
                where[b.get("id")] = len(lines)
                lines.append([f"{len(steps)} {b['name']}", short(raw, 170)])
            elif b.get("type") == "tool_result" and b.get("tool_use_id") in where:
                lines[where[b["tool_use_id"]]].append(short(body(b.get("content")), 90))
    print(f"도구 호출 {len(steps)}번: " + ", ".join(f"{k} {v}" for k, v in Counter(steps).most_common()))
    for x in lines:
        print(f"[{x[0]}] {x[1]}" + (f"  => {x[2]}" if len(x) > 2 and x[2] else ""))
    for title, f in (("노트", "notes.md"), ("가설 표", "hypotheses.md")):
        h = d / "kit" / name / f
        rows = [r for r in h.read_text(encoding="utf-8").splitlines() if re.match(r"\|(?!-)|\s*- ?\S", r)] if h.exists() else []
        if any(r.startswith("| H") for r in rows) or (f == "notes.md" and rows):
            print(f"-- {title}")
            print("\n".join(short(r, 260) for r in rows))


if len(sys.argv) < 3:
    sys.exit(__doc__)
for r in sys.argv[2:]:
    trace(r, sys.argv[1])
