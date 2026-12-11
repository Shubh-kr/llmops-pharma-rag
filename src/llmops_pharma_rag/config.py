"""Runtime settings, read from environment variables.

Model ids are pinned here so a model change is always an explicit, reviewable diff.
Secrets are never defaulted: they come from .env locally, GitHub Actions secrets in CI
and SSM Parameter Store on Lambda.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

ANSWER_MODEL_DEFAULT = "claude-haiku-5-5"
JUDGE_MODEL_DEFAULT = "claude-haiku-5-5"
AWS_REGION_DEFAULT = "ap-south-1"


@dataclass(frozen=True)
class Settings:
    answer_model: str
    judge_model: str
    aws_region: str
    anthropic_api_key: str | None
    supabase_db_url: str | None

    @classmethod
    def from_env(cls) -> Settings:
        return cls(
            answer_model=os.getenv("ANSWER_MODEL", ANSWER_MODEL_DEFAULT),
            judge_model=os.getenv("JUDGE_MODEL", JUDGE_MODEL_DEFAULT),
            aws_region=os.getenv("AWS_REGION", AWS_REGION_DEFAULT),
            anthropic_api_key=os.getenv("ANTHROPIC_API_KEY") or None,
            supabase_db_url=os.getenv("SUPABASE_DB_URL") or None,
        )
