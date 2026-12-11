#!/usr/bin/env bash
# Phase 0 history rewrite: drop model checkpoints, W&B runs, TensorBoard logs and bytecode
# from every commit, then tag the cleaned 2022 code as v0-2022-lightning.
#
# Run it on a FRESH mirror clone, never on your working copy:
#   git clone --mirror https://github.com/Shubh-kr/llmops-pharma-rag.git /tmp/llmops-rewrite.git
#   scripts/rewrite-history.sh /tmp/llmops-rewrite.git
# Then inspect the result before any push (see docs/phase0-history-rewrite.md).
#
# Needs git-filter-repo (pip install git-filter-repo).
set -euo pipefail

REPO_DIR=${1:?usage: rewrite-history.sh <path-to-fresh-mirror-clone>}
# Last commit of the 2022 code (old main tip, before the LLMOps skeleton).
LEGACY_SOURCE=${LEGACY_SOURCE:-21ed6f9967d5736048528ad08684595710c32673}

cd "$REPO_DIR"
git cat-file -e "${LEGACY_SOURCE}^{commit}"

echo "== before"
git count-objects -vH | grep size-pack

git filter-repo --force --invert-paths \
  --path-glob '*.ckpt' \
  --path-glob '*/wandb/*' \
  --path-glob '*/logs/*' \
  --path-glob '*tfevents*' \
  --path-glob '*__pycache__*' \
  --path-glob '*.pyc'

NEW_LEGACY=$(awk -v old="$LEGACY_SOURCE" '$1 == old { print $2 }' \
  "$(git rev-parse --git-dir)/filter-repo/commit-map")
if [[ -z "$NEW_LEGACY" || "$NEW_LEGACY" == 0000000000000000000000000000000000000000 ]]; then
  echo "could not map $LEGACY_SOURCE to a rewritten commit" >&2
  exit 1
fi

git tag -f -a v0-2022-lightning "$NEW_LEGACY" \
  -m "2022 BERT + Lightning MLOps course code (history cleaned of checkpoints and run logs)"
git branch -f legacy/2022-lightning "$NEW_LEGACY"

git reflog expire --expire=now --all
git gc --prune=now --aggressive --quiet

echo "== after"
git count-objects -vH | grep size-pack
echo "legacy commit: $LEGACY_SOURCE -> $NEW_LEGACY"
echo "largest remaining blobs:"
git rev-list --objects --all \
  | git cat-file --batch-check='%(objecttype) %(objectsize) %(rest)' \
  | awk '$1 == "blob"' | sort -k2 -n -r | head -5
