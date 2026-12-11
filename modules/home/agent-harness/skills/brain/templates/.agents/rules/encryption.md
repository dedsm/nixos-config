---
trigger: model_decision
description: "How the store is encrypted (git-crypt, every file but three), the three states (unlocked, locked, plain), generated commit messages, the first commit, a new machine, and the procedure when two machines changed the same file. Read when a command says the store is locked or not encrypted, a commit or push is refused, git cannot merge, or the post-commit hook says 'not pushed'."
---

# Encryption

Every file in the store is committed **encrypted with git-crypt**, except three that git and
git-crypt must read first: `.gitattributes`, `.gitignore` and `.git-crypt/`. Their bytes are fixed
(the CLI writes them; `brain sync` restores them), so **never edit them**. A pattern of your own
for something to ignore goes in `$(git -C <store> rev-parse --git-path info/exclude)`. The
encrypted text is readable only on a machine holding the GPG key. **Paths are not hidden** (names
of pages, folders and `raw/` files are public on the remote), so a file name must say nothing
confidential; a sensitive page has a neutral ID (`meetings-and-reviews.md`).

## The three states

`brain encrypt --status` names the state and why.

| State | Means | Allowed |
|---|---|---|
| unlocked | the key is in this clone and the filter names git-crypt | everything |
| locked | a fresh clone, or after `--lock`: every file, this manual included, is ciphertext | `brain encrypt --unlock` (needs your GPG key), `--repoint`, `hooks --install`, `version`. Nothing else: **do not run `git add` or edit a file** |
| plain | a repository that was never encrypted (a v19 store) | reading. Every writer, `commit` and `sync` refuse: create an encrypted store with `brain init` and copy the content in |

A `locked` message that starts with `brain hooks --install` means the clone has no hooks (a plain
`git clone`): install them first. Never `git clone` a store.

**Unlocking by itself.** A writer or page read (`q`, `review`, `new`, `log`, `commit`, `sync`...)
that finds the store locked for want of the key runs `brain encrypt --unlock` first, when the PIN
prompt can reach the user (a terminal, or their display): gpg asks them for the PIN, the CLI says
"unlocked (N files decrypted); carrying on" and the command runs. Two commands at once: one asks,
the other waits for it and never asks again; after two minutes it refuses, saying another
command's PIN prompt is open (ask the user to answer or cancel it). A command started while an
unlock is still decrypting waits for it to finish. It never happens for `day`, `health`, `check`,
`brain do`, `capture --commit/--drop`, a `--json` read or anything a hook runs, nor when the key
is here but the filter is not (that is `--repoint`). When no prompt can appear, or the user
cancels it, the command refuses as before: ask the user to run `brain encrypt --unlock`, and do
not retry it yourself.

**A new machine**, in this order: rebuild it to the current version first (an older CLI with an
unlocked clone stages plaintext and pushes it); then
`brain clone <url> <store>` and `brain encrypt --unlock`.

## Commits: generated messages only

A commit message is plaintext on the remote forever, so only generated ones are accepted
(`projects: 2 files, log`, `brain sync: stamp v21`). `brain commit <paths…>` with **no `-m`**
writes it; the narrative goes in `--log "<entry>"`, which lands in the encrypted `log.md`. A
`-m` with free text, a merge commit and git's own messages (a plain `git revert`'s) are refused:
rebase, never merge. **Never `--no-verify`** on a commit or a push, and never name a page
in a dstask summary or anywhere outside the store.

**Undoing a commit** is a new commit, never a force-push: `git -C <store> revert --no-commit
<sha>`, then `brain commit <the paths it changed>` (`git -C <store> diff --cached --name-only`
lists them). A plain `git revert` commits without the gate and with git's own message, so the
push refuses it (`brain-gate: …: commit message is not generated`). To recover when that commit
is the last one: `git -C <store> reset --soft HEAD~1`, then `brain commit <the paths it
staged>`. **Never cherry-pick**: the copy keeps a generated message, so nothing refuses it,
though the gate never ran. Replay a change with `git -C <store> cherry-pick --no-commit <sha>`,
then `brain commit <the paths it changed>`.

**The first commit of a new store** (`brain init` never commits). In every block of this file
`$STORE` is the store's path (`<store>`: set it first, `STORE=<path>`):

```sh
# first
git -C "$STORE" ls-files -z --cached --others --exclude-standard | brain commit --paths-from-stdin
```

It is one commit whatever the file count, so `git -C <store> rev-list --count HEAD` prints 1.

## Two machines changed the same file

Git cannot merge ciphertext. When the post-commit hook prints `brain: not pushed — <paths>
changed here and on the remote, and git cannot merge encrypted files`, your commit is safe and
local. Resolve it by these steps, in order. Run each block in a shell; `<path>` is one path the
hook named, and steps 2 and 3 repeat for each.

1. Rebase onto the current branch of the remote. It stops listing `UU <path>` (or `AA`):

```sh
# rebase
cd "$STORE" && git pull --rebase origin "$(git symbolic-ref --short HEAD)"
```

2. Write the three sides of a path as plaintext into `tmp/merge/` (ignored, never committed).
   Both machines creating the path (a new `log-archive/` file) leaves no stage 1: the base is
   empty.

```sh
# sides
cd "$STORE" && mkdir -p tmp/merge && p='<path>'
git cat-file --filters ":1:$p" > tmp/merge/1 || : > tmp/merge/1
git cat-file --filters ":2:$p" > tmp/merge/2
git cat-file --filters ":3:$p" > tmp/merge/3
```

   Then merge by kind of file. `log.md` and `log-archive/*.md` keep both sides' entries (the
   remote's first; under one date heading keep every line), and the second block must print
   nothing, or a new line was lost:

```sh
# log
cd "$STORE" && p='<path>' && git merge-file --union -p tmp/merge/2 tmp/merge/1 tmp/merge/3 > "$p"
```

```sh
# lost
cd "$STORE" && p='<path>'
for s in 2 3; do diff tmp/merge/1 tmp/merge/$s | sed -n -e '/^> $/d' -e 's/^> //p'; done \
  | grep -vxF -f "$p" || true
```

   `index.md` and `mocs/meetings.md` are generated; take the remote's side, the commit hook
   rebuilds them:

```sh
# generated
cd "$STORE" && p='<path>' && cp tmp/merge/2 "$p"
```

   Any other text file (a page, a MOC with hand-written rows): merge it. Overlapping edits leave
   `<<<<<<<` markers: inside a generated region take either side, elsewhere read both sides,
   write what is true and delete the markers. Whether the result is right is your judgment; the
   checks below decide only that it can be committed.

```sh
# text
cd "$STORE" && p='<path>' && git merge-file -p tmp/merge/2 tmp/merge/1 tmp/merge/3 > "$p"
```

   A binary `raw/` file: keep one side with `cp`, save the other under a new name
   (`git cat-file --filters ":3:$p" > raw/<new name>`) and `git add` both. A side missing
   (deleted on one machine): `git add "$p"` keeps the other, `git rm "$p"` accepts the deletion.
   Then stage the result (the clean filter encrypts it again):

```sh
# stage
cd "$STORE" && git add '<path>'
```

3. Remove the scratch:

```sh
# clean
cd "$STORE" && rm -r tmp/merge
```

4. Commit with the gate and the replayed commit's own generated message and date. Not `git rebase
   --continue` alone (no gate) and not `git commit --no-edit` (its `# Conflicts:` lines make a
   message that push refuses). If the gate refuses, fix what it names, `git add`, commit again:

```sh
# commit
cd "$STORE" && git commit -C REBASE_HEAD
```

5. Continue the rebase; if it stops again, repeat from step 2:

```sh
# continue
cd "$STORE" && GIT_EDITOR=true git rebase --continue
```

6. Check and push. The pre-push check refuses plaintext and free-text messages; the lost-lines
   check (step 2) and the gate (step 4) caught the rest:

```sh
# push
cd "$STORE" && brain check && git push
```

Never force-push, and never take one side wholesale for a file you did not read.
