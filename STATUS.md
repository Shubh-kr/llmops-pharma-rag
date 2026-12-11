# Status

Source of truth for progress. The roadmap page
(https://claude.ai/artifact/CZcQnThAcJGmFxd825uHM4) is updated from this file after every step.

**Current: Phase 1 (data and retrieval), step 5 of 9 in progress.** Updated 2026-12-11.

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
- [x] 2. CLAUDE.md, STATUS.md, roadmap page synced from STATUS.md
- [x] 3. Fetch labels from openFDA
  - [x] 3a. Exploration and pinned list `data/drugs.toml` (9 labels)
  - [x] 3b. Fetch code `ingest/openfda.py` with ownership checks
  - [x] 3c. Run it, inspect snapshot `data/labels/labels.jsonl.gz`
  - [x] 3d. Unit tests (23 offline tests; mutation-checked the NDC guard)
- [x] 4. Chunk by section: 547 chunks (457 text, 45 highlights, 45 tables), 14-250 words
  - [x] 4a. Look at the data: Highlights summaries, dosage tables
  - [x] 4b. Chunking code `ingest/chunk.py`
  - [x] 4c. Run it, inspect chunks (found a window over the 250-word limit)
  - [x] 4d. Unit tests, test-first fix of the window-size bug (41 tests total)
- [ ] 5. Schema (in progress)
  - [x] 5a. Design; Supabase checked: Postgres 17.12, pgvector 0.8.2 in schema `extensions`
  - [x] 5b. Migration `supabase/migrations/0001_init.sql` and runner `scripts/migrate.py`
  - [x] 5c. Applied and tested on local Postgres 16; 9 database tests, also run in CI on
        pgvector/pgvector:0.8.2-pg17 (Supabase's versions)
  - [ ] 5d. Owner applies to Supabase (`make migrate`), gives `rag_writer` a login, adds
        `SUPABASE_DB_URL_INGEST` to .env and GitHub secrets, runs `make check-roles`
        (script written and tested on the sandbox database: 8 of 8, and catches swapped URLs)
- [ ] 6. Embed (bge-small) and load, idempotent
- [ ] 7. Search CLI: `make search q="..." mode=hybrid|vector|keyword`
- [ ] 8. Golden set (owner reviews) and retrieval eval report
- [ ] 9. Tests and CI job, Supabase ingest workflow, read-only smoke check, README, PR

## Open questions

- **Owner labels have no NDA number:** openFDA's `openfda` block is absent, so
  `application_number` is empty in the snapshot. Add NDA numbers to `drugs.toml` if citations need
  them. (Phase 2)

- **Keyword match mode:** 'all' needs every word in stemmed form, so 'dose' misses a chunk that
  says 'dosage' (shown in 5c). Compare 'all' and 'any' on the golden questions. (Step 7)
- **Real token counts:** chunks are sized in words (max 250). Confirm with the bge-small
  tokenizer that every chunk plus its heading fits in 512 tokens. (Step 6)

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
| 2026-12-11 | Labels chosen by a pinned list (`data/drugs.toml`, 9 set_ids) verified on every fetch, not by automatic selection: openFDA's `openfda` block is missing on most owners' current labels, so openfda.* searches return repackager copies |
| 2026-12-11 | Index 11 top-level sections only (1-8, 10, 12 and the boxed warning); subsection fields skipped as duplicates. Left out: Description, Nonclinical Toxicology, Clinical Studies, How Supplied, Patient Counseling, Medication Guide, Instructions for Use |
| 2026-12-11 | Highlights summaries (the bullets that open sections 2, 5, 6, 7, 8 in every label; 8% of text) become separate chunks tagged `highlights`, not dropped or mixed into the full text |
| 2026-12-11 | Tables become their own chunks: merged cells filled in, a context line first, long tables split by rows with the header repeated. Needed because dose escalation steps exist only in tables |
| 2026-12-11 | Wegovy `form` is "injection, tablet": the current label also covers once-daily WEGOVY tablets |
| 2026-12-11 | Tables live in a dedicated `rag` schema, not `public`: Supabase exposes `public` through its Data API and grants new tables there to the public `anon` role by default |
| 2026-12-11 | `hybrid_search()` merges keyword and vector rankings with reciprocal rank fusion (k = 50); keyword match mode (all words vs any word) to be chosen with data in step 7 |
| 2026-12-11 | Chunks: ~250 words max with ~40 words of overlap, cut at sentence ends; a context heading (drug, section, subsection) is stored with each chunk and prepended for embedding; ids are hashes of label version and position |
| 2026-12-11 | Snapshot gzip header carries no file name or timestamp, so bytes depend only on content (found by a failing test) |
| 2026-12-11 | Indexed: Ozempic, Wegovy, Rybelsus, Mounjaro, Zepbound, Trulicity, Victoza, Saxenda, Teva liraglutide (de-dup test). Excluded: repackager copies, other generics, Xultophy |
