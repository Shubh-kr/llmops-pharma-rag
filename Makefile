.PHONY: install lint fmt test smoke fetch migrate check-roles gitleaks check clean

install:  ## Install all dependency groups and the git hooks
	uv sync --all-groups
	uv run pre-commit install

lint:     ## Lint and check formatting
	uv run ruff check .
	uv run ruff format --check .

fmt:      ## Auto-fix lint issues and format
	uv run ruff check --fix .
	uv run ruff format .

test:     ## Unit tests (offline, no secrets needed)
	uv run pytest

smoke:    ## Live connectivity check: Claude API + Supabase (needs .env)
	uv run --group smoke --env-file .env python scripts/smoke_external.py --require

fetch:    ## Download and verify the pinned FDA labels into data/labels/
	uv run python -m llmops_pharma_rag.ingest.openfda

migrate:  ## Apply pending SQL migrations to Supabase (owner URL SUPABASE_DB_URL_ADMIN in .env)
	uv run --env-file .env python scripts/migrate.py

check-roles: ## Live check of rag_reader / rag_writer permissions on Supabase (needs .env)
	uv run --env-file .env python scripts/check_roles.py

gitleaks: ## Scan the full git history for secrets (needs the gitleaks binary)
	gitleaks git --redact --verbose

check: lint test

clean:
	rm -rf .pytest_cache .ruff_cache dist build
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
