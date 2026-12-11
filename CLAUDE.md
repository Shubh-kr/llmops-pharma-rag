# CLAUDE.md

Standing instructions for any Claude session working in this repository.

## Project

llmops-pharma-rag: a cited RAG service over public FDA labels for GLP-1 drugs (semaglutide,
tirzepatide, liraglutide, dulaglutide), with a CI eval gate, Langfuse tracing, and FastAPI on AWS
Lambda built with Terraform. Approved plan: "MLOps rebirth: LLMOps build plan"
(https://claude.ai/artifact/2zZGkSrWC6gZyAtnAXToco). Progress lives in `STATUS.md`.

## How we work (the owner's rules, in order of priority)

1. **Plan first.** For every new task or phase, post a plan (objective, assumptions and risks,
   steps, validation) and wait for the owner to reply `APPROVED`. If execution hits something
   unexpected, stop and come back with a revised plan.
2. **Teach as you go.** The owner is learning, so work one step at a time: before a step, say what
   and why; after it, show the code or output that matters and explain it; then pause for a
   go-ahead. Show real data before writing code that depends on it.
3. **Ask before anything irreversible or outward-facing**: force-pushes, history rewrites, renames,
   deletions, changes to GitHub or cloud settings, anything that spends money.
4. **Keep `STATUS.md` current** after every step, then update the roadmap page from it
   (artifact `5da225eb-b8b5-462f-a6c3-4e054e0c918b`,
   https://claude.ai/artifact/CZcQnThAcJGmFxd825uHM4). `STATUS.md` is the source of truth;
   the page mirrors it and names the commit it reflects.

## Git and GitHub

- Work on the session's `claude/*` branch. Never push to `main`; the owner reviews and merges
  pull requests (Rebase or Squash). Cloud sessions can push only to their working branch and
  cannot change repository settings.
- Conventional, descriptive commit messages. Run `make check` and pre-commit before committing.

## Hard rules

- **Data:** public openFDA labels only (CC0). No client, employer or patient data, ever.
- **Medical safety:** answers are informational, never medical advice. Refuse personal dosing,
  diagnosis, compounded or off-label questions.
- **Secrets:** never in the repo, chat, logs or Terraform state. Local `.env` (git-ignored),
  GitHub Actions secrets for CI, SSM Parameter Store (ap-south-1) for Lambda. `.env.example`
  holds names only. gitleaks runs in pre-commit and CI.
- **Database roles:** API and smoke test use read-only `rag_reader`; ingest uses `rag_writer`
  (no DDL); migrations run only from the owner's laptop with the owner role.
- **Cost:** Claude calls only in the manual smoke workflow and the PR eval job (Phase 3+).
  Haiku for answers and judging; budget is ~$5 of credits. AWS budget alarm: $15/month.

## Stack and pins

- Python >= 3.12, uv, ruff (line length 100), pytest, pre-commit.
- Models pinned in `src/llmops_pharma_rag/config.py`: answer and judge `claude-haiku-5-5`.
- Embeddings: BAAI bge-small-en-v1.5 via fastembed (384 dimensions), run locally.
- Postgres + pgvector: Supabase (Mumbai) in production, `pgvector/pgvector:0.8.2-pg17` in CI.
- AWS region ap-south-1. AWS auth: IAM Identity Center locally, GitHub OIDC in CI. No access keys.

## Commands

```bash
make install   # uv sync + pre-commit hooks
make check     # ruff lint/format check + pytest
make fmt       # auto-fix
make smoke     # live Claude + Supabase check (needs .env)
```

## Layout

```
src/llmops_pharma_rag/   package (config.py; ingest/, index/, rag/, api/ arrive by phase)
tests/                   offline unit tests; database tests are marked and need DATABASE_URL
scripts/                 one-off and operational scripts
docs/                    runbooks and ADRs
.github/workflows/       ci.yml (every push/PR), smoke.yml (manual)
```
