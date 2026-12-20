#!/usr/bin/env bash
# Tries Pinax on a copy of the brain store before adopting the real one (docs/pinax.md, "Trying Pinax on a copy").
#
#   scripts/pinax-trial.sh [--keep]
#
# Clones ~/brain into ~/tmp/pinax-trial with a key file exported from ~/brain (no GPG prompt; the file is deleted on
# exit), removes the copy's remote, saves brain's views of the copy, adopts it with `pinax sync`, saves Pinax's views,
# and compares them with the differences the switch expects taken out. Then it writes a capture through Pinax's gate,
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
brain() { nix run "$repo#brain" -- "$@"; }

command -v pinax >/dev/null || { echo "pinax is not on PATH: rebuild on the switch first"; exit 2; }
command -v jq >/dev/null || { echo "jq is not on PATH"; exit 2; }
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

views() { # <tool> <store>: each view's text and JSON into $out/<tool>-<view>
    local tool=$1 at=$2 v
    for v in day check q health review activity; do
        if [[ $tool == brain ]]; then brain --store "$at" "$v"; else pinax --store "$at" "$v"; fi >"$out/$tool-$v.txt" 2>&1
    done
    for v in day q health; do
        if [[ $tool == brain ]]; then brain --store "$at" "$v" --json; else pinax --store "$at" "$v" --json; fi >"$out/$tool-$v.json" 2>&1
    done
}

say "brain's views of the copy"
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
# in Pinax: they fed brain's herdr space). Everything else must match. Also taken out, as a known Pinax defect: when
# PERSONAL.md is brain's untouched template, Pinax's health still points a session at it ("owner's instructions").
text() {
    sed -E -e 's/[Bb]rain/X/g; s/[Pp]inax/X/g; s/v2[23]/vN/g' -e '/commit gate not installed/d' -e "/owner's instructions: /d" \
        -e '/X sync: adopt X vN/d' "$1"
}
json() {
    jq -S 'del(.generated_at?) | walk(if type=="object" then del(.actions) else . end)
        | walk(if type=="string" then gsub("[Bb]rain";"X") | gsub("[Pp]inax";"X") | gsub("v2[23]";"vN")
               else . end)
        | walk(if type=="object" and has("version") then .version="N" else . end)
        | walk(if type=="object" and has("cli_version") then .cli_version="N" else . end)
        | walk(if type=="object" and (.detail? // "" | test("commit gate not installed")) then empty else . end)
        | walk(if type=="string" then split("\n") | map(select(test("commit gate not installed|owner.s instructions: ") | not)) | join("\n")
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

grep -q "owner's instructions: " "$out/pinax-health.json" && ! grep -q "owner's instructions: " "$out/brain-health.json" \
    && echo "known: Pinax points sessions at PERSONAL.md though it is brain's untouched template (a Pinax fix is due)"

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
