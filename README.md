# llmops-pharma-rag

[![ci](https://github.com/Shubh-kr/llmops-pharma-rag/actions/workflows/ci.yml/badge.svg)](https://github.com/Shubh-kr/llmops-pharma-rag/actions/workflows/ci.yml)

Ask questions about FDA labels for GLP-1 drugs and get cited answers, with every change scored
against a 30-question eval set before it can merge.

> **Informational only, not medical advice.** Answers come from public FDA drug labels and can be
> incomplete or out of date. Ask a clinician or pharmacist about your own treatment.

**Status:** Phase 0 of 6. The repository is being reset and scaffolded; nothing answers questions yet.

## What it will do

- **Data:** public FDA drug labels from [openFDA](https://open.fda.gov) (CC0) for semaglutide
  (Ozempic, Wegovy, Rybelsus), tirzepatide (Mounjaro, Zepbound), liraglutide and dulaglutide.
  No client or employer data, ever.
- **Retrieval:** local `bge-small` embeddings and hybrid (keyword + vector) search in Postgres
  with pgvector: Supabase in production, a Docker container in CI.
- **Generation:** Claude Haiku via the Claude API, with answers that cite the label and section,
  and refusals for personal dosing or treatment questions.
- **Quality gate:** DeepEval tests (deterministic metrics plus Claude as judge) that fail a pull
  request when quality drops.
- **Operations:** Langfuse traces with per-query cost and latency; FastAPI on AWS Lambda behind
  API Gateway, built with Terraform; GitHub Actions for CI/CD.

## Roadmap

| Phase | Ships |
| --- | --- |
| 0. Reset and skeleton | Slimmed repo, tooling, green CI |
| 1. Data and retrieval | Ingest + search CLI, retrieval scores (hit rate, MRR) |
| 2. Generation and API | Docker API with cited answers |
| 3. Evaluation harness | Eval report and CI quality gate |
| 4. Tracking and observability | Traces, prompt versions, config comparison |
| 5. AWS deployment | Live endpoint via Terraform, one-command teardown |
| 6. CI/CD and polish | Full pipeline, ADRs, final docs |

## Development

Needs [uv](https://docs.astral.sh/uv/).

```bash
make install   # dependencies + pre-commit hooks (ruff, gitleaks)
make check     # lint + unit tests
cp .env.example .env   # then fill in keys locally; .env is git-ignored
make smoke     # live check: one tiny Claude call + Supabase connection
```

Secrets live in GitHub Actions secrets (CI) and AWS SSM Parameter Store (Lambda), never in the repo.

## History

This repo began in December 2022 as a BERT + PyTorch Lightning MLOps course project
(data loading, training, Weights & Biases monitoring). That code is kept at the
[`v0-2022-lightning`](https://github.com/Shubh-kr/llmops-pharma-rag/tree/v0-2022-lightning) tag
and the `legacy/2022-lightning` branch. In 2026 the history was cleaned of model checkpoints and
run logs, and the project was rebuilt as an LLMOps system.
