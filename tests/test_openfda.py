"""Unit tests for the openFDA fetcher. All offline: no network, no API key."""

import gzip
import json
from dataclasses import replace

import httpx
import pytest

from llmops_pharma_rag.ingest import openfda
from llmops_pharma_rag.ingest.openfda import (
    FetchError,
    LabelSpec,
    fetch_label,
    load_snapshot,
    load_specs,
    ndc_labelers,
    save_snapshot,
    trim,
    verify,
)

WEGOVY = LabelSpec(
    brand="Wegovy",
    generic="semaglutide",
    form="injection",
    set_id="ee06186f-2aa3-4990-a760-757579d8f77b",
    labeler="0169",
    owner="Novo Nordisk",
    reviewed_version=19,
    reviewed_date="2026-06-18",
)


def make_raw(**overrides):
    """A small fake openFDA label with the fields our code reads."""
    raw = {
        "set_id": WEGOVY.set_id,
        "id": "f38985f6-b16a-426b-9c0d-6d4815acebfe",
        "version": "19",
        "effective_time": "20260618",
        "spl_product_data_elements": ["WEGOVY semaglutide injection"],
        "indications_and_usage": ["1 INDICATIONS AND USAGE WEGOVY is indicated ..."],
        "dosage_and_administration": ["2 DOSAGE AND ADMINISTRATION Start at 0.25 mg ..."],
        "dosage_and_administration_table": ["<table><tr><td>0.25 mg</td></tr></table>"],
        "pregnancy": ["8.1 Pregnancy ..."],  # a subsection field: must not be kept
        "package_label_principal_display_panel": ["NDC 0169-4525-14 WEGOVY 0.25 mg"],
    }
    raw.update(overrides)
    return raw


# --- 1. Loading the pinned list -------------------------------------------------------------


def test_real_drugs_file_loads_nine_unique_labels():
    specs = load_specs()
    assert len(specs) == 9
    assert len({s.set_id for s in specs}) == 9
    assert {s.labeler for s in specs} == {"0169", "0002", "0480"}


def write_toml(tmp_path, body):
    path = tmp_path / "drugs.toml"
    path.write_text(body)
    return path


ENTRY = """
[[label]]
brand = "Wegovy"
generic = "semaglutide"
form = "injection"
set_id = "ee06186f-2aa3-4990-a760-757579d8f77b"
labeler = "0169"
owner = "Novo Nordisk"
reviewed_version = 19
reviewed_date = "2026-06-18"
"""


def test_load_specs_rejects_misspelled_field(tmp_path):
    path = write_toml(tmp_path, ENTRY.replace("labeler", "labler"))
    with pytest.raises(FetchError, match="entry 1"):
        load_specs(path)


def test_load_specs_rejects_bad_set_id(tmp_path):
    path = write_toml(tmp_path, ENTRY.replace("ee06186f-", "not-a-uuid-"))
    with pytest.raises(FetchError, match="bad set_id"):
        load_specs(path)


def test_load_specs_rejects_duplicates(tmp_path):
    path = write_toml(tmp_path, ENTRY + ENTRY)
    with pytest.raises(FetchError, match="duplicate"):
        load_specs(path)


# --- 2. Fetching, with a fake HTTP server ---------------------------------------------------


def fake_client(responses):
    """An httpx client whose 'server' replies with the given (status, body) pairs in order."""
    calls = []

    def handler(request):
        calls.append(request)
        status, body = responses[len(calls) - 1]
        return httpx.Response(status, json=body)

    return httpx.Client(transport=httpx.MockTransport(handler)), calls


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(openfda.time, "sleep", lambda s: None)


def test_fetch_returns_the_label_and_searches_by_set_id():
    client, calls = fake_client([(200, {"results": [make_raw()]})])
    assert fetch_label(client, WEGOVY.set_id)["version"] == "19"
    assert calls[0].url.params["search"] == f'set_id:"{WEGOVY.set_id}"'


def test_fetch_retries_rate_limit_then_succeeds():
    client, calls = fake_client([(429, {}), (503, {}), (200, {"results": [make_raw()]})])
    assert fetch_label(client, WEGOVY.set_id)["set_id"] == WEGOVY.set_id
    assert len(calls) == 3


def test_fetch_gives_up_after_three_server_errors():
    client, calls = fake_client([(503, {})] * 3)
    with pytest.raises(FetchError, match="gave up after 3"):
        fetch_label(client, WEGOVY.set_id)
    assert len(calls) == 3


def test_fetch_does_not_retry_not_found():
    client, calls = fake_client([(404, {"error": {"code": "NOT_FOUND"}})])
    with pytest.raises(FetchError, match="no label found"):
        fetch_label(client, WEGOVY.set_id)
    assert len(calls) == 1


def test_fetch_rejects_two_labels_for_one_set_id():
    client, _ = fake_client([(200, {"results": [make_raw(), make_raw()]})])
    with pytest.raises(FetchError, match="expected 1 label, got 2"):
        fetch_label(client, WEGOVY.set_id)


# --- 3. Verifying ---------------------------------------------------------------------------


def test_ndc_labelers_finds_real_codes():
    raw = make_raw(
        package_label_principal_display_panel=["NDC 0169-4525-14 pen. Item 12345-0002-01."]
    )
    assert ndc_labelers(raw) == {"0169", "12345"}


@pytest.mark.parametrize(
    "text",
    [
        "Ref 99-0002-1457-80",  # part of a longer hyphenated id: no false Lilly 0002
        "code 150002-123-45",  # inside a 6-digit number: no 50002
        "lot 0002-1457-801",  # last segment too long: not an NDC
    ],
)
def test_ndc_labelers_ignores_lookalikes(text):
    raw = make_raw(package_label_principal_display_panel=[text])
    assert ndc_labelers(raw) == set()


def test_ndc_labelers_reads_openfda_block_when_present():
    raw = make_raw(package_label_principal_display_panel=[], openfda={"product_ndc": ["0002-1457"]})
    assert ndc_labelers(raw) == {"0002"}


def test_verify_accepts_the_owners_label():
    verify(make_raw(), WEGOVY)


def test_verify_rejects_wrong_owner():
    repackaged = make_raw(package_label_principal_display_panel=["NDC 50090-5824-0 WEGOVY"])
    with pytest.raises(FetchError, match=r"owner code 0169 .* not in label NDCs \['50090'\]"):
        verify(repackaged, WEGOVY)


def test_verify_rejects_missing_brand():
    with pytest.raises(FetchError, match="brand name not found"):
        verify(make_raw(), replace(WEGOVY, brand="Zepbound"))


def test_verify_rejects_a_different_set_id():
    with pytest.raises(FetchError, match="returned set_id"):
        verify(make_raw(set_id="00000000-0000-0000-0000-000000000000"), WEGOVY)


def test_verify_rejects_missing_core_section():
    raw = make_raw()
    del raw["dosage_and_administration"]
    with pytest.raises(FetchError, match="required sections missing"):
        verify(raw, WEGOVY)


# --- 4. Trimming and saving -----------------------------------------------------------------


def test_trim_keeps_top_level_sections_tables_and_our_metadata():
    rec = trim(make_raw(openfda={"brand_name": ["OZEMPIC"]}), WEGOVY)
    assert rec["effective_date"] == "2026-06-18"
    assert rec["version"] == 19
    assert rec["brand"] == "Wegovy"  # ours, not openFDA's
    assert rec["application_number"] is None
    assert set(rec["sections"]) == {"indications_and_usage", "dosage_and_administration"}
    assert "pregnancy" not in rec["sections"]  # subsection field skipped
    assert rec["tables"] == {
        "dosage_and_administration": ["<table><tr><td>0.25 mg</td></tr></table>"]
    }


def test_snapshot_round_trip_is_byte_identical(tmp_path):
    records = [trim(make_raw(), WEGOVY)]
    first, second = tmp_path / "a.jsonl.gz", tmp_path / "b.jsonl.gz"
    save_snapshot(records, first)
    save_snapshot(records, second)
    assert first.read_bytes() == second.read_bytes()
    assert load_snapshot(first) == records


# --- The committed snapshot matches the pinned list -----------------------------------------


def test_committed_snapshot_matches_drugs_toml():
    specs = {s.set_id: s for s in load_specs()}
    records = load_snapshot()
    assert {r["set_id"] for r in records} == set(specs)
    for r in records:
        assert r["brand"] == specs[r["set_id"]].brand
        assert r["sections"]["indications_and_usage"].startswith("1 INDICATIONS")
        assert r["sections"]["dosage_and_administration"].startswith("2 DOSAGE")


def test_committed_snapshot_is_valid_gzip_jsonl():
    with gzip.open(openfda.SNAPSHOT_FILE, "rt", encoding="utf-8") as f:
        lines = [line for line in f if line.strip()]
    assert len(lines) == 9
    assert all(json.loads(line)["set_id"] for line in lines)
