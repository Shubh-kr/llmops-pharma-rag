"""Turn label records from the snapshot into search chunks.

Each section of a label becomes three kinds of chunk (the `part` field):
  - "highlights": the summary bullets that open sections 2, 5, 6, 7 and 8 (Highlights of
    Prescribing Information); kept separate so they serve overview questions
  - "text": the full text, split at numbered subsections (5.1, 5.2, ...) and then into
    windows of about MAX_WORDS words that overlap by OVERLAP_WORDS
  - "table": each table rendered as rows of text, merged cells filled in, long tables split
    by rows with the header row repeated

Run `python -m llmops_pharma_rag.ingest.chunk` to print chunk statistics and examples.
"""

from __future__ import annotations

import hashlib
import itertools
import re
import sys
from collections import Counter
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Any

from llmops_pharma_rag.ingest.openfda import load_snapshot

# Words, not model tokens: bge-small reads at most 512 tokens and medical text runs about 1.3-1.5
# tokens per word, so 250 words stays well under the limit. Step 6 checks real token counts.
MAX_WORDS = 250
OVERLAP_WORDS = 40

# Section field -> (label section number, title). The boxed warning has no number.
SECTION_TITLES = {
    "boxed_warning": ("", "Boxed Warning"),
    "indications_and_usage": ("1", "Indications and Usage"),
    "dosage_and_administration": ("2", "Dosage and Administration"),
    "dosage_forms_and_strengths": ("3", "Dosage Forms and Strengths"),
    "contraindications": ("4", "Contraindications"),
    "warnings_and_cautions": ("5", "Warnings and Precautions"),
    "adverse_reactions": ("6", "Adverse Reactions"),
    "drug_interactions": ("7", "Drug Interactions"),
    "use_in_specific_populations": ("8", "Use in Specific Populations"),
    "overdosage": ("10", "Overdosage"),
    "clinical_pharmacology": ("12", "Clinical Pharmacology"),
}


@dataclass(frozen=True)
class Chunk:
    chunk_id: str  # stable: same label version + position -> same id on every run
    set_id: str
    version: int
    brand: str
    generic: str
    form: str
    owner: str
    effective_date: str | None
    section: str  # openFDA field name, e.g. "dosage_and_administration"
    section_title: str  # e.g. "2 Dosage and Administration"
    part: str  # "highlights" | "text" | "table"
    subsection: str  # "5.2" for text, "table 1" for tables, "" otherwise
    index: int  # position of this window within its subsection or table
    text: str

    @property
    def heading(self) -> str:
        """Context line placed before the text when embedding and when showing results."""
        where = f", {self.subsection}" if self.subsection else ""
        kind = " (summary)" if self.part == "highlights" else ""
        return f"{self.brand} ({self.generic}), {self.section_title}{where}{kind}"


def make_id(*parts: Any) -> str:
    return hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()[:16]


# --- 1. Splitting a section: heading, Highlights summary, numbered subsections --------------


def strip_section_heading(text: str, number: str, title: str) -> str:
    """Drop the leading '5 WARNINGS AND PRECAUTIONS' that openFDA puts at the start."""
    pattern = rf"^\s*{re.escape(number)}\s+{re.escape(title)}\s*" if number else r"^\s*"
    return re.sub(pattern, "", text, count=1, flags=re.IGNORECASE)


def split_subsections(text: str, number: str) -> tuple[str, list[tuple[str, str]]]:
    """Return (text before 5.1, [("5.1", text), ("5.2", text), ...]).

    A heading is the section number, a dot, the next expected subsection number, then a capital
    letter, as in '5.2 Acute Pancreatitis'. Cross-references like '( 5.2 )' are followed by ')'
    and never match, and requiring 5.1, 5.2, 5.3 in order skips stray mentions out of sequence.
    """
    if not number:
        return text, []
    starts: list[tuple[int, str]] = []
    expected = 1
    for m in re.finditer(rf"(?<![\d.])\b{re.escape(number)}\.(\d{{1,2}}) (?=[A-Z])", text):
        if int(m.group(1)) == expected:
            starts.append((m.start(), f"{number}.{expected}"))
            expected += 1
    if not starts:
        return text, []
    head = text[: starts[0][0]]
    bounds = [*starts, (len(text), "")]
    subs = [(sub, text[pos:end].strip()) for (pos, sub), (end, _) in itertools.pairwise(bounds)]
    return head, subs


def is_highlights(head: str, number: str) -> bool:
    """The text before x.1 is a Highlights summary when it points to its own subsections."""
    return bool(re.search(rf"\(\s*{re.escape(number)}\.\d+\s*\)", head))


# --- 2. Windows: about MAX_WORDS words, cut at sentence ends, overlapping --------------------

SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z(•\[])")


def windows(text: str, max_words: int = MAX_WORDS, overlap: int = OVERLAP_WORDS) -> list[str]:
    """Split text into overlapping windows, preferring to cut between sentences."""
    words_total = len(text.split())
    if words_total <= max_words:
        return [text.strip()] if text.strip() else []
    sentences: list[str] = []
    for s in SENTENCE_END.split(text):
        words = s.split()
        while len(words) > max_words:  # a single very long "sentence" (e.g. a list)
            sentences.append(" ".join(words[:max_words]))
            words = words[max_words - overlap :]
        if words:
            sentences.append(" ".join(words))
    out: list[str] = []
    current: list[str] = []
    for s in sentences:
        if current and len(" ".join([*current, s]).split()) > max_words:
            out.append(" ".join(current))
            carry: list[str] = []  # last sentences, up to `overlap` words, start the next window
            while current and len(" ".join([current[-1], *carry]).split()) <= overlap:
                carry.insert(0, current.pop())
            # Keep the overlap only if it still leaves room for the next sentence.
            current = carry if len(" ".join([*carry, s]).split()) <= max_words else []
        current.append(s)
    if current:
        out.append(" ".join(current))
    return out


# --- 3. Tables: HTML to rows, merged cells filled in -----------------------------------------


class _TableParser(HTMLParser):
    """Collect rows of (text, rowspan, colspan) cells from one <table>."""

    def __init__(self) -> None:
        super().__init__()
        self.rows: list[list[tuple[str, int, int]]] = []
        self._row: list[tuple[str, int, int]] | None = None
        self._cell: list[str] | None = None
        self._span = (1, 1)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "tr":
            self._row = []
        elif tag in ("td", "th"):
            a = dict(attrs)
            self._cell = []
            self._span = (int(a.get("rowspan") or 1), int(a.get("colspan") or 1))
        elif tag in ("br", "paragraph", "p", "item") and self._cell is not None:
            self._cell.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("td", "th") and self._row is not None and self._cell is not None:
            self._row.append((" ".join("".join(self._cell).split()), *self._span))
            self._cell = None
        elif tag == "tr" and self._row is not None:
            self.rows.append(self._row)
            self._row = None

    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            self._cell.append(data)


def table_rows(html: str) -> list[list[str]]:
    """Parse a table into a grid, copying a merged cell into every row and column it covers."""
    parser = _TableParser()
    parser.feed(html)
    grid: list[list[str]] = []
    carry: dict[int, tuple[str, int]] = {}  # column -> (text, rows still to fill)
    for row in parser.rows:
        out: list[str] = []
        cells = iter(row)
        col = 0
        while True:
            if col in carry:
                text, left = carry.pop(col)
                out.append(text)
                if left > 1:
                    carry[col] = (text, left - 1)
                col += 1
                continue
            cell = next(cells, None)
            if cell is None:
                break
            text, rowspan, colspan = cell
            for _ in range(colspan):
                out.append(text)
                if rowspan > 1:
                    carry[col] = (text, rowspan - 1)
                col += 1
        if any(out):
            grid.append(out)
    return grid


def table_chunks(html: str, max_words: int = MAX_WORDS) -> list[str]:
    """Render a table as '| a | b |' lines, split by rows with the header row repeated."""
    rows = [f"| {' | '.join(r)} |" for r in table_rows(html)]
    if not rows:
        return []
    header, body = rows[0], rows[1:]
    pieces: list[str] = []
    current: list[str] = []
    for line in body:
        if current and len(" ".join([header, *current, line]).split()) > max_words:
            pieces.append("\n".join([header, *current]))
            current = []
        current.append(line)
    pieces.append("\n".join([header, *current]))
    return pieces


# --- 4. Putting it together ------------------------------------------------------------------


def chunk_label(rec: dict[str, Any]) -> list[Chunk]:
    """All chunks for one label record from the snapshot."""
    meta = {k: rec[k] for k in ("set_id", "version", "brand", "generic", "form", "owner")}
    meta["effective_date"] = rec.get("effective_date")
    chunks: list[Chunk] = []

    def add(section: str, part: str, subsection: str, texts: list[str]) -> None:
        number, title = SECTION_TITLES[section]
        section_title = f"{number} {title}".strip()
        for i, text in enumerate(texts):
            cid = make_id(rec["set_id"], rec["version"], section, part, subsection, i)
            chunks.append(
                Chunk(cid, **meta, section=section, section_title=section_title,
                      part=part, subsection=subsection, index=i, text=text)
            )  # fmt: skip

    for section, (number, title) in SECTION_TITLES.items():
        raw = rec["sections"].get(section)
        if raw:
            body = strip_section_heading(raw, number, title)
            head, subs = split_subsections(body, number)
            if subs and is_highlights(head, number):
                add(section, "highlights", "", windows(head))
            elif head.strip():
                add(section, "text", "", windows(head))
            for sub, sub_text in subs:
                add(section, "text", sub, windows(sub_text))
        for t, html in enumerate(rec.get("tables", {}).get(section, []), start=1):
            add(section, "table", f"table {t}", table_chunks(html))
    return chunks


def chunk_all(records: list[dict[str, Any]]) -> list[Chunk]:
    chunks = [c for rec in records for c in chunk_label(rec)]
    ids = [c.chunk_id for c in chunks]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate chunk ids")
    return chunks


def main() -> int:
    chunks = chunk_all(load_snapshot())
    words = sorted(len(c.text.split()) for c in chunks)
    print(f"{len(chunks)} chunks from {len({c.set_id for c in chunks})} labels")
    print(f"words per chunk: min {words[0]}, median {words[len(words) // 2]}, max {words[-1]}")
    print("by part:", dict(Counter(c.part for c in chunks)))
    print("\nby label:")
    for brand, n in sorted(Counter(c.brand for c in chunks).items()):
        print(f"  {brand:12} {n:>4}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
