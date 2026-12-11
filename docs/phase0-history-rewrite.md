# Phase 0: history rewrite runbook

**Status: done on Dec 11, 2026.** main was force-pushed from `21ed6f9` to the cleaned history
(`19cb195`), the `v0-2022-lightning` tag and `legacy/2022-lightning` branch point at the cleaned
2022 commit `5d92495`, and the repo was renamed from `MLOps` to `llmops-pharma-rag`. A fresh clone
is 256 KB and GitHub reports 63 KB. The scripts stay for the record; `publish-rewrite.sh` now
refuses to run because main is no longer the 2022 tip.

The 2022 history carries two PyTorch Lightning checkpoints (about 52 MB each), W&B run
directories, TensorBoard event files and `__pycache__` bytecode. GitHub reports the repo at
about 36 MB packed. `scripts/rewrite-history.sh` removes those paths from every commit with
`git filter-repo` and tags the cleaned 2022 code.

## What is removed

| Pattern | What it was |
| --- | --- |
| `*.ckpt` | `Step0-Basics/models/epoch=3-step=1072.ckpt`, `Step1-.../models/epoch=1-step=268.ckpt` |
| `*/wandb/*` | 10 Weights & Biases runs (logs, configs, `.wandb` files) |
| `*/logs/*`, `*tfevents*` | TensorBoard event files and `hparams.yaml` |
| `*__pycache__*`, `*.pyc` | Python bytecode |

All `.py`, `README.md` and `requirements.txt` files are kept byte for byte.
A gitleaks scan of the full original history found no secrets, so this is a size cleanup,
not a leak response.

## Rehearsal result (scratch mirror, Dec 11, 2026)

| | Before | After |
| --- | --- | --- |
| Packed size | 36.32 MiB | under 50 KiB |
| Commits on the 2022 line | 16 | 16 (messages, authors and dates unchanged) |
| Largest blob | 52.7 MB checkpoint | under 5 KB (`model.py`) |

## Steps (each push needs an explicit yes from the repo owner)

1. Fresh mirror: `git clone --mirror https://github.com/Shubh-kr/llmops-pharma-rag.git /tmp/llmops-rewrite.git`
2. Rewrite: `scripts/rewrite-history.sh /tmp/llmops-rewrite.git`
3. Check: size under 5 MB; `git -C /tmp/llmops-rewrite.git ls-tree -r v0-2022-lightning` shows
   the Step0/Step1 code; `gitleaks git` over the mirror is clean.
4. Push the legacy tag and branch: `v0-2022-lightning`, `legacy/2022-lightning`.
5. Force-push `main` (rewritten 2022 history plus the LLMOps skeleton), with
   `--force-with-lease=main:<old main sha>`.
6. Rename the repo to `llmops-pharma-rag`; GitHub redirects the old URL.
7. Anyone with an old clone should re-clone: the commit ids have changed.

Old commits stay fetchable by SHA on GitHub until its garbage collection runs. They hold no
secrets, so no support ticket is needed.
