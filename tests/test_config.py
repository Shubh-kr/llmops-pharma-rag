import llmops_pharma_rag
from llmops_pharma_rag.config import ANSWER_MODEL_DEFAULT, Settings


def test_package_version():
    assert llmops_pharma_rag.__version__ == "0.1.0"


ENV_VARS = ("ANSWER_MODEL", "JUDGE_MODEL", "AWS_REGION", "ANTHROPIC_API_KEY", "SUPABASE_DB_URL")


def test_defaults(monkeypatch):
    for var in ENV_VARS:
        monkeypatch.delenv(var, raising=False)
    s = Settings.from_env()
    assert s.answer_model == ANSWER_MODEL_DEFAULT
    assert s.aws_region == "ap-south-1"
    assert s.anthropic_api_key is None
    assert s.supabase_db_url is None


def test_empty_secret_is_none(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    assert Settings.from_env().anthropic_api_key is None


def test_redact_hides_urls_and_passwords():
    from llmops_pharma_rag.config import redact

    url = "popostgresql://postgres.ref:Se%21cret%40123@host.example:5432/postgres?sslmode=require"
    msg = f'invalid connection option "{url}"'
    out = redact(msg, url)
    assert "Se%21cret%40123" not in out and "Se!cret@123" not in out
    assert "***" in out
    other = redact("failed: postgresql://u:p@h/db password=hunter2")
    assert "hunter2" not in other and "u:p@h" not in other
