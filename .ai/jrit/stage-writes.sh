#!/usr/bin/env bash
# Choice 1's no-judgment tracker writes, only after GitHub CI is green on the pushed commit.
# `bash .ai/jrit/stage-writes.sh run` (cwd = the run worktree) does the writes of `collect.py items`;
# `bash .ai/jrit/stage-writes.sh later <issue>` (cwd = the project root on main) does the same from the record comment.
# One line per write, `write: <kind> #<n>: ok|skipped <why>|failed <why>`; exit 0 whatever the results.
# Every write carries a key (D16): the done file and the key on the tracker keep a rerun from posting twice.
# Depends on bash, git, jq, python3, and gh from PATH.
set -uo pipefail

SUB="${1:-}"
case "$SUB" in
  run) ;;
  later) ISSUE="${2:-}"; [ -n "$ISSUE" ] || { echo "stage-writes: later needs an issue number"; exit 1; } ;;
  *) echo "stage-writes: usage: stage-writes.sh run|later <issue>"; exit 1 ;;
esac

[ -f .ai/jrit/kit.conf ] && . ./.ai/jrit/kit.conf
. ./.ai/jrit/kit-lib.sh || { echo "stage-writes: cannot load .ai/jrit/kit-lib.sh; restamp the chain kit"; exit 1; }

COMMON=$(git rev-parse --path-format=absolute --git-common-dir)
RUNERR=""
RUNS=""      # the cached `gh run list` answer for the landed sha
first() { printf '%s\n' "$1" | head -n 1; }
state() {
  local f
  f=$(git rev-parse --git-path "$1")
  [ -f "$f" ] || return 1
  cat "$f"
}

# runs_for <sha>: caches the run list in RUNS; the verdict is green as ci-watch judges it
runs_for() {
  [ -n "$RUNS" ] || RUNS=$(gh run list --commit "$1" --json databaseId,name,status,conclusion,url 2>&1) || { RUNERR=$RUNS; RUNS=""; return 1; }
}
green() {
  printf '%s' "$RUNS" | jq -e '
    length > 0 and all(.[]; .status == "completed" and (.conclusion == "success" or .conclusion == "skipped" or .conclusion == "neutral"))
    and any(.[]; .conclusion == "success")' >/dev/null 2>&1
}

skipped() {
  echo "writes: skipped: $1"
  echo "writes: skipped: $1" > "$LOG"
  exit 0
}

# do_writes <writes json, one per line> <sha> <B> <run8> <root8>
do_writes() {
  local sha=$2 B=$3 run8=$4 root8=$5 w kind target key body res out title done_f
  done_f="$COMMON/jrit-writes-$root8.done"
  : > "$LOG"
  while IFS= read -r w <&3; do
    [ -n "$w" ] || continue
    kind=$(printf '%s' "$w" | jq -r .kind)
    target=$(printf '%s' "$w" | jq -r .target)
    key=$(printf '%s' "$w" | jq -r .key)
    body=$(printf '%s' "$w" | jq -r .body)
    if [ -f "$done_f" ] && grep -qxF -- "$key" "$done_f"; then
      res="skipped done before"
    else
      case "$kind" in
        receipt)
          out=$(gh issue view "$target" --json state -q .state 2>&1)
          if [ $? -ne 0 ]; then res="failed $(first "$out")"
          elif [ "$out" != OPEN ]; then res="skipped not open"
          elif ! runs_for "$sha"; then res="failed $(first "$RUNERR")"
          else
            out=$(bash .ai/jrit/receipt.sh done "$target" --receipt "chain run $run8: squash ${sha:0:12} pushed to $B; GitHub CI green on ${sha:0:12}: $(printf '%s' "$RUNS" | jq -r '[.[].name] | join(", ")'); $(printf '%s' "$RUNS" | jq -r '[.[] | select(.conclusion == "success")][0].url')" 2>&1) \
              && res=ok || res="failed $(first "$out")"
          fi ;;
        parking|after)
          if gh issue view "$target" --json comments 2>/dev/null | jq -e --arg k "$key" \
            'any(.comments[].body; (split("\n") | map(select(test("\\S"))) | last // "" | sub("\\s+$"; "")) == $k)' >/dev/null 2>&1; then
            res="skipped already posted"
          else
            out=$(printf '%s\n' "$body" | gh issue comment "$target" --body-file - 2>&1) && res=ok || res="failed $(first "$out")"
          fi ;;
        advisory)
          if [ -n "$(gh issue list --state all --search "$key in:body" --json number -q '.[].number' 2>/dev/null)" ]; then
            res="skipped already filed"
          else
            title=$(first "$body")
            out=$(printf '%s\n' "$body" | gh issue create --title "${title:0:80}" --body-file - 2>&1) && res=ok || res="failed $(first "$out")"
          fi ;;
        *) res="failed unknown kind" ;;
      esac
      case "$res" in ok|"skipped already posted"|"skipped already filed") printf '%s\n' "$key" >> "$done_f" ;; esac
    fi
    echo "write: $kind #$target: $res" | tee -a "$LOG"
  done 3< <(printf '%s\n' "$1")
}

if [ "$SUB" = run ]; then
  N=$(state jrit-chain-issue) || N=""
  base=$(state jrit-chain-base) || base=""
  B=${base#origin/}
  root=$(head -n 1 "$COMMON/jrit-lineage-I$N" 2>/dev/null || true)
  root8=${root:0:8}; [ -n "$root8" ] || root8=none
  LOG="$COMMON/jrit-writes-$root8.log"
  choice=$(state jrit-chain-choice) || skipped "no choice recorded"
  case "$choice" in
    1) ;;
    2) skipped "choice 2 (Merge and push)" ;;
    *) skipped "choice $choice is not the writes choice" ;;
  esac
  pushed=$(state jrit-chain-pushed) || skipped "nothing was pushed"
  green=$(state jrit-chain-green) || skipped "no green GitHub CI verdict for the pushed commit"
  [ "$green" = "$pushed" ] || skipped "the green verdict is for ${green:0:12}, not the pushed commit ${pushed:0:12}"
  plan=$(python3 .ai/jrit/plan_tool.py find-plan --base "$base" 2>&1) || skipped "cannot collect the writes: $(first "$plan")"
  items=$(python3 .ai/jrit/collect.py items --plan "$plan" --issue "$N" --base "$base" 2>&1) || skipped "cannot collect the writes: $(first "$items")"
  do_writes "$(printf '%s' "$items" | jq -c '.writes[]')" "$pushed" "$B" "${CEZ_RUN_ID:0:8}" "$root8"
  exit 0
fi

# later
comments=$(gh issue view "$ISSUE" --json comments 2>&1) || { echo "later: cannot read #$ISSUE: $(first "$comments")"; exit 1; }
record=$(printf '%s' "$comments" | jq -r --arg p "<!-- jrit-record issue=$ISSUE " '[.comments[].body | select(startswith($p))][0] // empty')
[ -n "$record" ] || { echo "later: no record comment on #$ISSUE"; exit 1; }
data=$(printf '%s\n' "$record" | awk '/^```jrit-record-data$/ {on = 1; next} on && /^```$/ {exit} on')
sha=$(printf '%s' "$data" | jq -r '.sha // empty' 2>/dev/null)
B=$(printf '%s' "$data" | jq -r '.base // empty' 2>/dev/null)
root=$(printf '%s' "$data" | jq -r '.root // empty' 2>/dev/null)
[ -n "$sha" ] && [ -n "$B" ] || { echo "later: the record comment on #$ISSUE has no jrit-record-data block"; exit 1; }
git fetch -q origin "$B" 2>/dev/null || { echo "later: cannot fetch origin $B"; exit 1; }
git merge-base --is-ancestor "$sha" "origin/$B" 2>/dev/null || { echo "later: ${sha:0:12} is not on origin/$B; land it first"; exit 1; }
runs_for "$sha"; green || { echo "later: GitHub CI is not green on ${sha:0:12}"; exit 1; }
root8=${root:0:8}; [ -n "$root8" ] || root8=none
LOG="$COMMON/jrit-writes-$root8.log"
do_writes "$(printf '%s' "$data" | jq -c '.writes[]')" "$sha" "$B" "$root8" "$root8"
exit 0
