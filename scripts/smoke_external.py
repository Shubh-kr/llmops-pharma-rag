"""Connectivity smoke test for the real external services.

Checks, each skipped when its secret is not set:
  1. Claude API: one tiny call to the pinned answer model.
  2. Supabase Postgres: connects and confirms the pgvector extension is enabled.

Usage:
  uv run --group smoke python scripts/smoke_external.py            # skip what isn't configured
  uv run --group smoke python scripts/smoke_external.py --require  # fail if anything is skipped
"""

from __future__ import annotations

import argparse
import sys

from llmops_pharma_rag.config import Settings


def check_claude(settings: Settings) -> str:
    import anthropic

    client = anthropic.Anthropic(api_key=settings.anthropic_api_key, max_retries=2, timeout=60.0)
    try:
        response = client.messages.create(
            model=settings.answer_model,
            max_tokens=256,
            output_config={"effort": "low"},
            messages=[{"role": "user", "content": "Reply with the single word: ok"}],
        )
    except anthropic.AuthenticationError as e:
        raise RuntimeError("Claude API rejected the key (check ANTHROPIC_API_KEY)") from e
    except anthropic.APIStatusError as e:
        raise RuntimeError(f"Claude API error {e.status_code}: {e.message}") from e
    except anthropic.APIConnectionError as e:
        raise RuntimeError("Could not reach the Claude API") from e

    if response.stop_reason == "refusal":
        raise RuntimeError("Claude API returned a refusal for the smoke prompt")
    text = "".join(b.text for b in response.content if b.type == "text").strip()
    u = response.usage
    return f"{response.model} replied {text!r} ({u.input_tokens} in / {u.output_tokens} out tokens)"


def check_supabase(settings: Settings) -> str:
    import psycopg

    with (
        psycopg.connect(settings.supabase_db_url, connect_timeout=15) as conn,
        conn.cursor() as cur,
    ):
        cur.execute("select extversion from pg_extension where extname = 'vector'")
        row = cur.fetchone()
    if row is None:
        raise RuntimeError("Connected, but the pgvector extension is not enabled")
    return f"connected, pgvector {row[0]}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--require", action="store_true", help="fail if a check is skipped")
    args = parser.parse_args()

    settings = Settings.from_env()
    checks = [
        ("claude", settings.anthropic_api_key, check_claude),
        ("supabase", settings.supabase_db_url, check_supabase),
    ]
    failed = skipped = 0
    for name, secret, fn in checks:
        if not secret:
            skipped += 1
            print(f"[skip] {name}: secret not set")
            continue
        try:
            print(f"[ok]   {name}: {fn(settings)}")
        except Exception as e:  # report every check, then fail once at the end
            failed += 1
            print(f"[fail] {name}: {e}")

    if failed or (args.require and skipped):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
