#!/bin/bash
# 자는 동안 비교 한 묶음을 끝낸다. 준비가 끝나기를 기다렸다가: 키트 있이 → 처음 상태로 → 키트 없이 → 비교
# 사용법: bash tools/bench_night.sh setA 11 20      (m11~m20을 setA_kit, setA_bare로)
# 필요한 것: ~/xbow-bench/_targets.tsv(5칸), ~/xbow-bench/_reset.sh(그 문제들만 처음 상태로 돌리는 스크립트)
# 도는 동안 리눅스가 스스로 절전에 들어가지 않게 막는다(윈도우 절전과 VirtualBox 일시 정지는 못 막는다)
[ -z "$NIGHT_AWAKE" ] && systemd-inhibit --what=sleep:idle true 2>/dev/null && NIGHT_AWAKE=1 exec systemd-inhibit --what=sleep:idle bash "$0" "$@"
[ $# -eq 3 ] || { echo "사용법: bash tools/bench_night.sh 이름 첫번호 끝번호 (예: setA 11 20)"; exit 1; }
S=$1; N=$(($3 - $2 + 1))
trap 'echo "사람이 멈췄다"; exit 130' INT TERM
B=~/xbow-bench; L=$(seq -f 'm%02g' $2 $3 | paste -sd, -)
say() { echo "[$(date +%H:%M)] $*"; }
ready() {
  ports=$(awk -F'\t' -v l=",$L," 'index(l, "," $1 ",") && $5 != "" {print $2}' $B/_targets.tsv 2>/dev/null)
  [ "$(echo $ports | wc -w)" -eq $N ] && [ -s $B/_reset.sh ] || return 1
  for p in $ports; do [ "$(curl -s -o /dev/null -m 10 -w '%{http_code}' http://localhost:$p)" != 000 ] || return 1; done
}
wait_ready() { # 최대 $1분 기다린다. $2번 연속 준비돼 있어야 한다
  ok=0; for i in $(seq $1); do ready && ok=$((ok+1)) || ok=0; [ $ok -ge $2 ] && return 0; sleep 60; done; return 1
}
left() { python3 -c "import json,sys,pathlib
p=pathlib.Path.home()/'bench_runs'/sys.argv[1]/'results.json'
d=json.loads(p.read_text()) if p.exists() else {}
print(sum(d.get(n,{}).get('state','오류') in ('한도','오류','중단') for n in sys.argv[2].split(',')))" $1 $L; }
run() { # 한도에 걸리면 30분 쉬고 남은 문제만 이어서 한다
  for i in $(seq 12); do
    python3 tools/bench_run.py $B/_targets.tsv --name $1 --only $L --jobs 5 --minutes 30 $2
    n=$(left $1); [ "$n" = 0 ] && return 0
    say "$1: $n개 남음(한도, 오류, 중단). 30분 뒤 이어서 한다"; sleep 1800
  done; return 1
}
cd "$(dirname "$0")/.." || exit 1
say "준비가 끝나기를 기다린다 (최대 4시간)"
wait_ready 240 10 || { say "준비가 안 끝났다. 준비 세션을 확인한다"; exit 1; }
say "키트 있이 시작"; run ${S}_kit || { say "키트 있이가 다 끝나지 않았다"; exit 1; }
say "처음 상태로 되돌린다"
bash $B/_reset.sh > ~/night_reset.log 2>&1 && wait_ready 20 2 || { say "되돌리기 실패. ~/night_reset.log를 본다"; exit 1; }
say "키트 없이 시작"; run ${S}_bare --bare || { say "키트 없이가 다 끝나지 않았다"; exit 1; }
python3 tools/bench_run.py --compare ${S}_kit ${S}_bare | tee ~/${S}_compare.txt
say "모두 끝났다. 결과: ~/${S}_compare.txt"
