#!/usr/bin/env bash
# Tries Pinax on a copy of the brain store before adopting the real one (docs/pinax.md, "Trying Pinax on a copy").
#
#   scripts/pinax-trial.sh [--keep]
#
# Clones ~/brain into ~/tmp/pinax-trial-run with a key file exported from ~/brain (no GPG prompt; the file is deleted
# on exit), removes the copy's remote, warms brain's activity cache on the copy and saves brain's views of it, adopts it
# with `pinax sync`, saves Pinax's views, compares them with the differences the switch expects taken out, and prints
# each view's time in both. Then it writes a capture through Pinax's gate,
# and rehearses going back to brain on a second clone. It writes nothing to ~/brain or its remote, and never runs the
# machine moves `pinax sync` prints. Without --keep it deletes the copies at the end: they hold the store decrypted.
#
# Needs the switched system (pinax on PATH) and an unlocked, clean ~/brain. Exit 0: the trial passed; 1: a step failed
# or a difference is left (printed); 2: the prerequisites are missing.
set -uo pipefail

keep=false
[[ ${1:-} == --keep ]] && keep=true
repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
store=$HOME/brain
work=$HOME/tmp/pinax-trial-run
trial=$work/store
rollback=$work/rollback
out=$work/compare
failed=0

say() { printf '\n== %s\n' "$*"; }
fail() { printf 'FAIL: %s\n' "$*"; failed=1; }

command -v pinax >/dev/null || { echo "pinax is not on PATH: rebuild on the switch first"; exit 2; }
command -v jq >/dev/null || { echo "jq is not on PATH"; exit 2; }
# brain's CLI, built once: `nix run` on every call would add Nix's own start-up to brain's timings.
brain_bin=$(nix build --no-link --print-out-paths "$repo#brain")/bin/brain || { echo "building brain failed"; exit 2; }
brain() { "$brain_bin" "$@"; }
[[ -d $store/.git ]] || { echo "no store at $store"; exit 2; }
[[ -z $(git -C "$store" status --porcelain) ]] || { echo "$store has uncommitted changes: commit them first"; exit 2; }
[[ -e $work ]] && { echo "$work exists: remove it first"; exit 2; }
mkdir -p "$work" "$out"
chmod 700 "$work"

key=$(mktemp "$work/key.XXXXXX")
cleanup() {
    rm -f "$key"
    if ! $keep; then rm -rf "$work"; else echo "kept: $work (it holds the store decrypted: delete it when done)"; fi
}
trap cleanup EXIT

say "copy"
git -C "$store" crypt export-key "$key" || { echo "export-key failed: is $store unlocked?"; exit 2; }
pinax clone "$store" "$trial" --key-file "$key" >"$out/clone.log" 2>&1 || { cat "$out/clone.log"; exit 1; }
git -C "$trial" remote remove origin
echo "cloned $(git -C "$trial" rev-parse --short HEAD), remote removed"

run() { # <tool> <store> <args>...: one view, its wall time in ms appended to $out/timings as "<tool> <view> <ms>"
    local tool=$1 at=$2 start view
    shift 2
    view=$*
    start=$EPOCHREALTIME
    if [[ $tool == brain ]]; then brain --store "$at" "$@"; else pinax --store "$at" "$@"; fi
    printf '%s\t%s\t%d\n' "$tool" "${view// /_}" $(( (${EPOCHREALTIME/./} - ${start/./}) / 1000 )) >>"$out/timings"
}
views() { # <tool> <store>: each view's text and JSON into $out/<tool>-<view>
    local tool=$1 at=$2 v
    for v in day check q health review activity; do
        run "$tool" "$at" "$v" >"$out/$tool-$v.txt" 2>&1
    done
    for v in day q health; do
        run "$tool" "$at" "$v" --json >"$out/$tool-$v.json" 2>&1
    done
}

say "brain's views of the copy"
# A fresh clone has no activity cache, and brain gives its activity clock 2 s per read before it reports it degraded
# and drops what it feeds (day's "deep on" line, health's quiet count): build the cache in full first, as the real
# ~/brain's post-commit hook keeps it. It lives in the copy's .git/brain.
start=$EPOCHREALTIME
brain --store "$trial" activity --warm >"$out/brain-warm.txt" 2>&1 || fail "brain activity --warm"
echo "brain's activity cache built in $(( (${EPOCHREALTIME/./} - ${start/./}) / 1000 )) ms"
views brain "$trial"

say "adopt the copy"
pinax --store "$trial" sync --dry-run >"$out/sync-dry-run.txt" 2>&1 || fail "sync --dry-run"
pinax --store "$trial" sync >"$out/sync.txt" 2>&1 || fail "sync"
tail -n 4 "$out/sync.txt"
[[ $(git -C "$trial" log -1 --format=%s) == "pinax sync: adopt brain v22"* ]] || fail "no adoption commit"
[[ -z $(git -C "$trial" status --porcelain) ]] || fail "the copy is not clean after sync"

say "Pinax's views of the copy"
views pinax "$trial"

say "compare"
# What the switch changes on purpose: the name, the version, brain's "commit gate not installed" (brain runs after the
# clone installed Pinax's hooks), the adoption's own log entry, JSON's generation time, and day's action lists (empty
# in Pinax: they fed brain's herdr space). Everything else must match.
text() {
    sed -E -e 's/[Bb]rain/X/g; s/[Pp]inax/X/g; s/v2[23]/vN/g' -e '/commit gate not installed/d' \
        -e '/X sync: adopt X vN/d' "$1"
}
json() {
    jq -S 'del(.generated_at?) | walk(if type=="object" then del(.actions) else . end)
        | walk(if type=="string" then gsub("[Bb]rain";"X") | gsub("[Pp]inax";"X") | gsub("v2[23]";"vN")
               else . end)
        | walk(if type=="object" and has("version") then .version="N" else . end)
        | walk(if type=="object" and has("cli_version") then .cli_version="N" else . end)
        | walk(if type=="object" and (.detail? // "" | test("commit gate not installed")) then empty else . end)
        | walk(if type=="string" then split("\n") | map(select(test("commit gate not installed") | not)) | join("\n")
               else . end)' "$1"
}
for v in day check q health review activity; do
    # review lists the latest log entries: the adoption's entry pushes the oldest one out.
    if [[ $v == review ]]; then
        n=$(diff <(text "$out/brain-$v.txt") <(text "$out/pinax-$v.txt") | grep -c '^[<>]')
        (( n <= 1 )) && echo "$v: same" || { fail "$v differs:"; diff <(text "$out/brain-$v.txt") <(text "$out/pinax-$v.txt"); }
    elif diff -q <(text "$out/brain-$v.txt") <(text "$out/pinax-$v.txt") >/dev/null; then
        echo "$v: same"
    else
        fail "$v differs:"; diff <(text "$out/brain-$v.txt") <(text "$out/pinax-$v.txt")
    fi
done
for v in day q health; do
    if diff -q <(json "$out/brain-$v.json") <(json "$out/pinax-$v.json") >/dev/null; then
        echo "$v --json: same"
    else
        fail "$v --json differs:"; diff <(json "$out/brain-$v.json") <(json "$out/pinax-$v.json")
    fi
done

say "timings (ms, wall clock, each view run once)"
# Information, not a check: brain's are with its activity cache warm, Pinax's as the adopted copy leaves them.
join -t $'\t' <(awk -F'\t' '$1=="brain"{print $2"\t"$3}' "$out/timings" | sort) \
    <(awk -F'\t' '$1=="pinax"{print $2"\t"$3}' "$out/timings" | sort) \
    | awk -F'\t' 'BEGIN{printf "%-14s %7s %7s\n","view","brain","pinax"} {printf "%-14s %7d %7d\n",$1,$2,$3; b+=$2; p+=$3}
                  END{printf "%-14s %7d %7d\n","total",b,p}'

say "a write through Pinax's gate"
pinax --store "$trial" capture "pinax trial: a capture written on the adopted copy" >"$out/capture.txt" 2>&1 || fail "capture"
captured=$(git -C "$trial" status --porcelain --untracked-files=all | awk '{print $2}' | head -n 1)
if [[ -n $captured ]] && pinax --store "$trial" commit "$captured" >"$out/commit.txt" 2>&1; then
    header=$(git -C "$trial" show "HEAD:$captured" | head -c 10 | od -An -c | tr -d ' ')
    [[ $header == '\0GITCRYPT\0' ]] && echo "committed $captured, stored encrypted" || fail "$captured is not stored encrypted"
else
    fail "commit of the capture"; cat "$out/commit.txt" 2>/dev/null
fi

say "going back to brain, on a second clone"
git -C "$trial" crypt export-key "$key"
pinax clone "$trial" "$rollback" --key-file "$key" >"$out/rollback-clone.log" 2>&1 || fail "second clone"
git -C "$rollback" remote remove origin
adoption=$(git -C "$rollback" log --format=%h --grep='^pinax sync: adopt' -1)
brain --store "$rollback" hooks --install >"$out/rollback.txt" 2>&1 || fail "brain hooks --install"
git -C "$rollback" revert --no-commit "$adoption" >>"$out/rollback.txt" 2>&1 || fail "revert of $adoption"
# shellcheck disable=SC2046 # one argument per staged path
brain --store "$rollback" commit $(git -C "$rollback" diff --cached --name-only) >>"$out/rollback.txt" 2>&1 \
    || fail "brain commit of the revert"
brain --store "$rollback" check >>"$out/rollback.txt" 2>&1 || fail "brain check after the revert"
version=$(brain --store "$rollback" version 2>&1 | tail -n 1)
[[ $version == *"store v22"* ]] && echo "reverted and committed with brain: $version" || fail "after the revert: $version"

say "result"
if (( failed )); then echo "the trial found the failures above"; else echo "the trial passed"; fi
exit "$failed"
