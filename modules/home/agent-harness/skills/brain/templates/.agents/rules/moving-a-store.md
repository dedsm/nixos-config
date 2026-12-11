---
trigger: model_decision
description: "Moving a store that is not encrypted (state plain, a v19 store or a hand-made repository) into a new encrypted one: the steps, the copy, the checks that decide, the remotes, and every other machine (rebuild first). Read when a command says the store is not encrypted, before moving any store's content."
---

# Moving a store

A v20 store is encrypted, and a `plain` store cannot be encrypted in place (its history keeps
every plaintext blob). Its content moves into a new store by this procedure. It ends in checks
that decide whether it worked; **until step 8 nothing has left the machine and the old store is
untouched**, so on any failure stop, `rm -rf <new>` and start again at step 2. `<old>` and `<new>`
are absolute paths; run the blocks in a shell with `BRAIN_DIR=<new>` set, from any directory.

1. **The old store is quiet and clean.** No session writes to it; on every other machine its last
   commits are pushed and this one has pulled them. `git -C <old> status --porcelain
   --untracked-files=all` prints nothing (an untracked file would be left behind; ignored `tmp/`
   drafts are left behind by design). Note `git -C <old> rev-parse HEAD` and `git -C <old> remote
   get-url origin` (to restore the remote if you abandon the move after step 8).
2. **A new store.** `brain init <new>` (key from `user.signingkey`, or `--gpg-key <id>`; check
   that the printed `encrypting to <fingerprint>` is the key you expect), then `brain encrypt
   --verify-key`. Write `<new>/brain.toml` now (`brain config --defaults` is the scaffold), so
   it is in the first commit.
3. **Copy the content from the old HEAD**, never its working tree:

```sh
# copy
mkdir -p <new>/tmp; : > <new>/tmp/mv.out
git -C <old> -c core.quotePath=false ls-tree --name-only HEAD \
  | grep -vxE '\.gitattributes|\.gitignore|\.git-crypt|\.brain-version|AGENTS\.md|CLAUDE\.md|\.agents|index\.md|brain\.toml' \
  > <new>/tmp/copy.list
tr '\n' '\0' < <new>/tmp/copy.list | xargs -0 git -C <old> archive HEAD -- | tar -x -C <new>
```

   The excluded names are the new store's own. Everything else arrives byte for byte. A line of
   the old `.gitignore` that the new one lacks (`diff <old>/.gitignore <new>/.gitignore`) goes
   into `$(git -C <new> rev-parse --git-path info/exclude)`.
4. **Check the copy**, before anything changes a page. Both must print nothing (remove any
   ignored file the first lists, such as a `__pycache__/`; `Only in <new>/…` lines, files the new
   store adds, are expected; an `Only in <old>/…` line is a file the copy lost):

```sh
# check
tr '\n' '\0' < <new>/tmp/copy.list \
  | xargs -0 git -C <old> status --porcelain --ignored --untracked-files=all --
while IFS= read -r e; do diff -r "<old>/$e" "<new>/$e"; done < <new>/tmp/copy.list \
  | grep -vF 'Only in <new>/'
```

5. **Normalize and name.** `brain normalize`, then `brain check`: it names every page the v20
   rules make sensitive (a series, its meetings, a person's review or evidence) that has a
   readable stem. For each, `brain mv <stem> --neutral >> <new>/tmp/mv.out`, then run the
   `dstask … modify` lines it collected in `<new>/tmp/mv.out`. Then `brain reindex`, and
   `brain check` again until it exits 0.
6. **Commit** every file as the root commit, with a generated message:

```sh
# commit
git -C <new> ls-files -z --cached --others --exclude-standard | brain commit --paths-from-stdin
```

   `git -C <new> rev-list --count HEAD` prints `1`.
7. **Check.** Every one must hold: `brain encrypt --status --deep` exits 0;
   `git -C <new> status --porcelain --untracked-files=all` prints nothing and `brain check`
   exits 0; `diff -r -x .gitkeep <old>/raw <new>/raw` prints nothing (`normalize` fills empty
   `.gitkeep` files, which a v19 store has); the old store is unchanged (the HEAD noted in step
   1, an empty `status`); and only the renamed pages are missing, which prints nothing:

```sh
# renamed
cd <new>; export LC_ALL=C
tr '\n' '\0' < tmp/copy.list \
  | xargs -0 git -C <old> -c core.quotePath=false ls-tree -r --name-only HEAD -- | sort > tmp/old.paths
git -c core.quotePath=false ls-tree -r --name-only HEAD | sort > tmp/new.paths
sed -n 's/^renamed \(.*\) → .*$/\1/p' tmp/mv.out | sort > tmp/renamed.list
comm -23 tmp/old.paths tmp/new.paths | diff - tmp/renamed.list
```

8. **Remotes.** `git -C <old> remote remove origin`. Create a new, empty repository on the server
   with a name that says nothing about its content, then `git -C <new> remote add origin <url>`
   and `git -C <new> push -u origin main` (the pre-push check runs). Once the push is confirmed,
   delete the old server repository: its history holds every page in plaintext.

9. **Every other machine** with a clone of the old store, in this order. A CLI older than v20
   with an unlocked v20 clone stages plaintext and pushes it, and nothing in v20 can stop that,
   so the rebuild comes first:
   1. Rebuild that machine to v20 (its CLI then refuses to write to the old clone).
   2. Move the old clone aside and cut it off: `mv ~/brain ~/brain-v19`, then
      `git -C ~/brain-v19 remote remove origin`.
   3. `brain clone <url> ~/brain`, then `brain encrypt --unlock` (your GPG key).

Activity dates restart at the move (every page's first commit is the root commit). The old store
and any backup of it still hold plaintext: delete them when nothing reads them. Never commit to
the old store: v20 refuses, and its old hooks would push.
