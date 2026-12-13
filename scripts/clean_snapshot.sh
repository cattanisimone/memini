#!/usr/bin/env bash
# Build an independent, offline checkout. Never push or change the source refs.
set -euo pipefail
if [[ $# != 1 || -e "$1" || -L "$1" ]]; then
  echo "Pass a new directory outside the current checkout." >&2
  exit 2
fi
root=$(git rev-parse --show-toplevel)
dest=$(python3 -c 'from pathlib import Path; import sys; print(Path(sys.argv[1]).resolve())' "$1")
case "$dest/" in "$root/"*) exit 2;; esac
cd "$root"
if [[ -n $(git status --porcelain) ]]; then
  echo "Review and commit outstanding changes first." >&2
  exit 1
fi
tree=$(git rev-parse 'HEAD^{tree}')
python3 scripts/check_public.py
test "$(git write-tree)" = "$tree"
mkdir "$dest"
unset GIT_DIR GIT_INDEX_FILE GIT_WORK_TREE GIT_COMMON_DIR GIT_OBJECT_DIRECTORY GIT_ALTERNATE_OBJECT_DIRECTORIES
git init -q --initial-branch=main "$dest"
# Transfer only the selected tree and descendants. No parents, tags or remotes.
printf '%s\n' "$tree" | git pack-objects --stdout --revs | git -C "$dest" unpack-objects -q
cd "$dest"
git config --local user.name 'Memini Maintainers'
git config --local user.email 'maintainers@example.invalid'
unset GIT_AUTHOR_NAME GIT_AUTHOR_EMAIL GIT_COMMITTER_NAME GIT_COMMITTER_EMAIL
commit=$(git -c commit.gpgSign=false commit-tree "$tree" -m 'Memini developer preview')
git update-ref refs/heads/main "$commit" ""
git read-tree --reset -u HEAD
test "$(git rev-list --all --count)" = 1
test "$(git rev-parse 'HEAD^{tree}')" = "$tree"
python3 scripts/check_public.py --history
echo 'Offline snapshot ready for manual review. Nothing was pushed.'
