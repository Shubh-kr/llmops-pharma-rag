# Status

Source of truth for progress. The roadmap page
(https://claude.ai/artifact/CZcQnThAcJGmFxd825uHM4) is updated from this file after every step.

**Current: Phase 1 (data and retrieval), step 2 of 9.** Updated 2026-12-11.

## Phases

| Phase | Status | Ships |
| --- | --- | --- |
| 0. Reset, accounts and skeleton | Done 2026-12-11 | Clean 256 KB repo, renamed, green CI, live smoke test |
| 1. Data and retrieval | In progress | Ingest + search CLI, retrieval report |
| 2. Generation and API | Not started | Docker API with cited answers |
| 3. Evaluation harness | Not started | Eval report, CI quality gate |
| 4. Tracking and observability | Not started | Traces, prompt versions, config comparison |
| 5. AWS deployment | Not started | Live endpoint via Terraform |
| 6. CI/CD and polish | Not started | Full pipeline, ADRs, final README |

## Phase 1 steps

Done when: hybrid hit rate at 5 >= 0.8 on the 20 answerable golden questions; ingest is
idempotent; the same tests pass on the local container and on Supabase.

- [x] 1. Network access: environment `llmops-pharma-rag` allows api.fda.gov and huggingface.co;
      first label fetched and inspected
- [ ] 2. CLAUDE.md, STATUS.md, roadmap page synced from STATUS.md (in progress)
- [ ] 3. Fetch labels from openFDA: label-ownership rule, snapshot `data/labels/labels.jsonl.gz`
- [ ] 4. Chunk by section: tables to text, skip duplicate subsection fields
- [ ] 5. Schema: migration, indexes, `hybrid_search()`, `rag_reader` / `rag_writer` grants
- [ ] 6. Embed (bge-small) and load, idempotent
- [ ] 7. Search CLI: `make search q="..." mode=hybrid|vector|keyword`
- [ ] 8. Golden set (owner reviews) and retrieval eval report
- [ ] 9. Tests and CI job, Supabase ingest workflow, read-only smoke check, README, PR

## Open questions

- **Wegovy owner label:** openFDA's only Wegovy match is a repackager copy (A-S Medication
  Solutions, NDA215256, effective 2024-04-23). Check search by NDA; decide the fallback. (Step 3)
- **Tables:** dose schedules live in `*_table` HTML fields; convert to text rows. (Step 4)
- **Duplicate fields:** top-level sections already contain subsection fields (e.g. section 12
  contains 12.1-12.3). Index top-level only. (Step 4)
- **Medication Guide / Instructions for Use:** probably excluded for now. (Step 4)

## Decisions

| Date | Decision |
| --- | --- |
| 2026-12-11 | Repo renamed to llmops-pharma-rag; 2022 code kept at tag `v0-2022-lightning` |
| 2026-12-11 | History rewritten with git filter-repo (36 MiB to 256 KB clone) |
| 2026-12-11 | AWS budget alarm $15/month (the plan doc says $10) |
| 2026-12-11 | Retrieval target computed on the 20 answerable golden questions |
| 2026-12-11 | One generic liraglutide label included as a de-duplication test |
| 2026-12-11 | Separate cloud environment `llmops-pharma-rag` for openFDA and Hugging Face access |
| 2026-12-11 | Teaching mode: one step at a time, explained, with a pause after each |
