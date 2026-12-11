"""Unit tests for the chunker. Offline: they use hand-made text and the committed snapshot."""

import itertools

import pytest

from llmops_pharma_rag.ingest.chunk import (
    MAX_WORDS,
    chunk_all,
    chunk_label,
    is_highlights,
    split_subsections,
    strip_section_heading,
    table_chunks,
    table_rows,
    windows,
)
from llmops_pharma_rag.ingest.openfda import load_snapshot


@pytest.fixture(scope="module")
def snapshot():
    return load_snapshot()


@pytest.fixture(scope="module")
def chunks(snapshot):
    return chunk_all(snapshot)


# --- Windows ---------------------------------------------------------------------------------


def sentence(n, words=10):
    return " ".join([f"S{n}w{i}" for i in range(words - 1)] + [f"end{n}."])


def test_short_text_is_one_window():
    assert windows("One short sentence.", max_words=50) == ["One short sentence."]


def test_windows_never_exceed_max_words_even_with_overlap():
    # Normal sentences, then a 300-word run with no full stops (like a list of strengths).
    text = " ".join(sentence(i) for i in range(8)) + " " + " ".join(f"x{i}" for i in range(300))
    for w in windows(text, max_words=50, overlap=10):
        assert len(w.split()) <= 50, f"window has {len(w.split())} words"


def test_consecutive_windows_overlap_by_whole_sentences():
    text = " ".join(sentence(i) for i in range(12))  # 120 words
    out = windows(text, max_words=50, overlap=10)
    assert len(out) >= 3
    for a, b in itertools.pairwise(out):
        last_sentence = a.split("end")[-2].split(". ")[-1]  # words of a's last sentence
        assert last_sentence.split()[0] in b.split()[:10], "next window should start with overlap"


def test_real_chunks_respect_max_words(chunks):
    too_big = [(c.heading, len(c.text.split())) for c in chunks if len(c.text.split()) > MAX_WORDS]
    assert too_big == []


# --- Splitting sections ----------------------------------------------------------------------

SECTION_5 = (
    "5 WARNINGS AND PRECAUTIONS • Acute Pancreatitis : Discontinue if suspected. ( 5.2 ) "
    "5.1 Risk of Thyroid C-Cell Tumors Tumors in rodents. See 5.3 Gallbladder for more. "
    "5.2 Acute Pancreatitis Has been observed. "
    "5.3 Acute Gallbladder Disease Has occurred."
)


def test_strip_section_heading():
    body = strip_section_heading(SECTION_5, "5", "Warnings and Precautions")
    assert body.startswith("• Acute Pancreatitis")


def test_split_subsections_skips_references_and_out_of_order_mentions():
    head, subs = split_subsections(SECTION_5, "5")
    assert [s for s, _ in subs] == ["5.1", "5.2", "5.3"]
    assert "( 5.2 )" in head  # the cross-reference stayed in the summary
    assert "See 5.3 Gallbladder for more." in subs[0][1]  # stray mention stays inside 5.1
    assert subs[1][1] == "5.2 Acute Pancreatitis Has been observed."


def test_split_subsections_without_numbers():
    assert split_subsections("No subsections here.", "4") == ("No subsections here.", [])


def test_is_highlights():
    assert is_highlights("• Acute Pancreatitis : Discontinue. ( 5.2 ) ", "5")
    assert not is_highlights("WEGOVY delays gastric emptying.", "7")


# --- Tables ----------------------------------------------------------------------------------

MERGED = (
    "<table><tr><td>Stage</td><td>Weeks</td><td>Dose</td></tr>"
    '<tr><td rowspan="2">Escalation</td><td>5-8</td><td>0.5 mg</td></tr>'
    "<tr><td>9-12</td><td>1 mg</td></tr>"
    '<tr><td colspan="2">Maintenance</td><td>2.4 mg</td></tr></table>'
)


def test_table_rows_fill_merged_cells():
    assert table_rows(MERGED) == [
        ["Stage", "Weeks", "Dose"],
        ["Escalation", "5-8", "0.5 mg"],
        ["Escalation", "9-12", "1 mg"],  # filled down from rowspan
        ["Maintenance", "Maintenance", "2.4 mg"],  # filled across from colspan
    ]


def test_long_table_is_split_with_header_repeated():
    rows = "".join(f"<tr><td>row {i}</td><td>{i} mg</td></tr>" for i in range(30))
    pieces = table_chunks(f"<table><tr><td>Name</td><td>Dose</td></tr>{rows}</table>", 40)
    assert len(pieces) > 1
    assert all(p.startswith("| Name | Dose |") for p in pieces)
    body_rows = [line for p in pieces for line in p.splitlines()[1:]]
    assert len(body_rows) == 30  # every row kept exactly once


def test_real_wegovy_escalation_table(chunks):
    table = next(
        c.text
        for c in chunks
        if c.brand == "Wegovy" and c.section == "dosage_and_administration" and c.part == "table"
    )
    assert "| Dosage Escalation | 9 through 12 | 1 mg |" in table
    assert "| Dosage Escalation | 13 through 16 | 1.7 mg |" in table


# --- Whole labels ----------------------------------------------------------------------------


def test_wegovy_section_5_has_summary_and_all_subsections(chunks):
    sec5 = [c for c in chunks if c.brand == "Wegovy" and c.section == "warnings_and_cautions"]
    summary = [c for c in sec5 if c.part == "highlights"]
    assert summary  # present; it may span more than one window
    assert [c.index for c in summary] == list(range(len(summary)))
    subs = {c.subsection for c in sec5 if c.part == "text"}
    assert subs == {f"5.{i}" for i in range(1, 12)}


def test_chunk_ids_are_unique_and_stable(snapshot, chunks):
    assert len({c.chunk_id for c in chunks}) == len(chunks)
    assert [c.chunk_id for c in chunk_all(snapshot)] == [c.chunk_id for c in chunks]


def test_new_label_version_gets_new_ids(snapshot):
    rec = snapshot[0]
    old = {c.chunk_id for c in chunk_label(rec)}
    new = {c.chunk_id for c in chunk_label({**rec, "version": rec["version"] + 1})}
    assert old.isdisjoint(new)


def test_heading_names_drug_section_and_part(chunks):
    c = next(c for c in chunks if c.brand == "Wegovy" and c.part == "highlights")
    assert c.heading.startswith("Wegovy (semaglutide), ")
    assert c.heading.endswith("(summary)")
