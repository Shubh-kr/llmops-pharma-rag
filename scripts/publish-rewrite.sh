#!/usr/bin/env bash
# Phase 0: publish the cleaned history to GitHub. Run on your own machine, with your own
# GitHub login; it does not touch any existing clone.
#
#   pip install git-filter-repo
#   curl -fsSL https://raw.githubusercontent.com/Shubh-kr/llmops-pharma-rag/claude/nice-planck-m2j1jh/scripts/publish-rewrite.sh -o publish-rewrite.sh
#   bash publish-rewrite.sh
#
# What it does:
#   1. Mirror-clones the repo into a temp folder.
#   2. Checks main is still the 2022 tip and the skeleton branch is built on it.
#   3. Runs scripts/rewrite-history.sh (taken from the branch itself): drops checkpoints,
#      W&B runs, TensorBoard logs and bytecode, and tags the cleaned 2022 code.
#   4. Points main at the rewritten skeleton tip and verifies size, files and trees.
#   5. Asks you to type PUSH, then pushes the tag and legacy branch, and force-pushes main
#      and the skeleton branch with --force-with-lease on the exact commits it cloned.
set -euo pipefail

REPO_URL=${REPO_URL:-https://github.com/Shubh-kr/llmops-pharma-rag.git}
BRANCH=${BRANCH:-claude/nice-planck-m2j1jh}
LEGACY_SOURCE=21ed6f9967d5736048528ad08684595710c32673

die() { echo "error: $*" >&2; exit 1; }
git filter-repo --version >/dev/null 2>&1 || die "git-filter-repo not found (pip install git-filter-repo)"

WORK=$(mktemp -d)
MIRROR="$WORK/repo.git"
echo "== cloning $REPO_URL into $MIRROR"
git clone --quiet --mirror "$REPO_URL" "$MIRROR"
cd "$MIRROR"

OLD_MAIN=$(git rev-parse refs/heads/main)
OLD_BRANCH=$(git rev-parse "refs/heads/$BRANCH") || die "branch $BRANCH not found"
[[ "$OLD_MAIN" == "$LEGACY_SOURCE" ]] || die "main is $OLD_MAIN, expected $LEGACY_SOURCE: someone changed it, stop and check"
git merge-base --is-ancestor "$OLD_MAIN" "$OLD_BRANCH" || die "$BRANCH is not built on main"
OLD_TREE=$(git rev-parse "$OLD_BRANCH^{tree}")
for t in v0-2022-lightning; do
  git rev-parse -q --verify "refs/tags/$t" >/dev/null && die "tag $t already exists on the remote"
done
git show "$OLD_BRANCH:scripts/rewrite-history.sh" > "$WORK/rewrite-history.sh"

echo "== rewriting"
LEGACY_SOURCE=$LEGACY_SOURCE bash "$WORK/rewrite-history.sh" "$MIRROR"

NEW_BRANCH=$(git rev-parse "refs/heads/$BRANCH")
git update-ref refs/heads/main "$NEW_BRANCH"

echo "== checks"
[[ "$(git rev-parse "main^{tree}")" == "$OLD_TREE" ]] || die "rewritten main's files differ from $BRANCH"
if git rev-list --objects --all | grep -Eq '\.ckpt|/wandb/|tfevents|\.pyc'; then
  die "removed paths are still present"
fi
git ls-tree -r --name-only v0-2022-lightning | grep -q '^Step0-Basics/training.py$' \
  || die "legacy tag is missing the 2022 code"
PACK=$(git count-objects -vH | awk '/size-pack/ {print $2, $3}')
echo "packed size:           $PACK"
echo "main / $BRANCH: $OLD_BRANCH -> $NEW_BRANCH (main was $OLD_MAIN)"
echo "legacy/2022-lightning: $(git rev-parse refs/heads/legacy/2022-lightning)"
echo "v0-2022-lightning:     $(git rev-parse 'refs/tags/v0-2022-lightning^{commit}')"
echo
echo "This force-pushes main and $BRANCH to $REPO_URL. Every commit id changes;"
echo "anyone with an old clone must re-clone. It cannot be undone from GitHub."
read -r -p "Type PUSH to continue: " answer
[[ "$answer" == "PUSH" ]] || die "aborted, nothing pushed (work folder: $WORK)"

git remote remove origin 2>/dev/null || true
git remote add origin "$REPO_URL"
git push origin refs/tags/v0-2022-lightning refs/heads/legacy/2022-lightning
git push \
  --force-with-lease="main:$OLD_MAIN" \
  --force-with-lease="$BRANCH:$OLD_BRANCH" \
  origin refs/heads/main "refs/heads/$BRANCH"

echo "== remote now"
git ls-remote "$REPO_URL"
echo "done. Re-clone any old copies. Work folder: $WORK"
