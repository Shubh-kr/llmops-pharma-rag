"""Fetch the pinned FDA labels from openFDA, verify them, and save a trimmed snapshot.

Run with `make fetch` (or `python -m llmops_pharma_rag.ingest.openfda`).

Flow: load data/drugs.toml -> fetch each label by set_id -> verify the owner and brand ->
keep only the fields we index -> write data/labels/labels.jsonl.gz (one label per line).
"""

from __future__ import annotations

import argparse
import gzip
import json
import os
import re
import sys
import time
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

API_URL = "https://api.fda.gov/drug/label.json"
DRUGS_FILE = Path("data/drugs.toml")
SNAPSHOT_FILE = Path("data/labels/labels.jsonl.gz")

# Top-level label sections we index, in label order. Subsection fields such as `pregnancy` or
# `mechanism_of_action` are skipped because their parent section already contains the same text.
# Left out on purpose: 11 Description, 13 Nonclinical Toxicology, 14 Clinical Studies (very long,
# trial tables), 16 How Supplied, 17 Patient Counseling, and the Medication Guide.
SECTIONS = (
    "boxed_warning",
    "indications_and_usage",
    "dosage_and_administration",
    "dosage_forms_and_strengths",
    "contraindications",
    "warnings_and_cautions",
    "adverse_reactions",
    "drug_interactions",
    "use_in_specific_populations",
    "overdosage",
    "clinical_pharmacology",
)
# Fields searched for NDC codes when checking who published the label.
NDC_FIELDS = ("package_label_principal_display_panel", "how_supplied", "spl_unclassified_section")


class FetchError(Exception):
    """A label could not be fetched or failed verification."""


# --- 1. Loading the pinned list -------------------------------------------------------------


@dataclass(frozen=True)
class LabelSpec:
    """One reviewed entry from data/drugs.toml."""

    brand: str
    generic: str
    form: str
    set_id: str
    labeler: str
    owner: str
    reviewed_version: int
    reviewed_date: str
    note: str = ""


UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


def load_specs(path: Path = DRUGS_FILE) -> list[LabelSpec]:
    """Read drugs.toml into LabelSpec objects; fail early on typos or duplicates."""
    with path.open("rb") as f:
        entries = tomllib.load(f).get("label", [])
    specs = []
    for i, entry in enumerate(entries, start=1):
        try:
            spec = LabelSpec(**entry)
        except TypeError as e:  # unknown or missing field
            raise FetchError(f"{path} entry {i}: {e}") from e
        if not UUID_RE.match(spec.set_id):
            raise FetchError(f"{path} entry {i} ({spec.brand}): bad set_id {spec.set_id!r}")
        if not spec.labeler.isdigit():
            raise FetchError(f"{path} entry {i} ({spec.brand}): labeler must be digits")
        specs.append(spec)
    set_ids = [s.set_id for s in specs]
    if len(set(set_ids)) != len(set_ids):
        raise FetchError(f"{path}: duplicate set_id")
    return specs


# --- 2. Fetching one label ------------------------------------------------------------------


def fetch_label(client: httpx.Client, set_id: str, retries: int = 3) -> dict[str, Any]:
    """Return the current version of one label, retrying on rate limits and server errors."""
    params = {"search": f'set_id:"{set_id}"', "limit": "2"}
    if api_key := os.getenv("OPENFDA_API_KEY"):
        params["api_key"] = api_key
    for attempt in range(1, retries + 1):
        try:
            resp = client.get(API_URL, params=params)
        except httpx.TransportError as e:
            error = f"network error: {e}"
        else:
            if resp.status_code == 404:  # openFDA answers 404 when nothing matches
                raise FetchError(f"set_id {set_id}: no label found")
            if resp.status_code == 200:
                results = resp.json().get("results", [])
                if len(results) != 1:
                    raise FetchError(f"set_id {set_id}: expected 1 label, got {len(results)}")
                return results[0]
            if resp.status_code not in (429, 500, 502, 503, 504):
                raise FetchError(f"set_id {set_id}: HTTP {resp.status_code}")
            error = f"HTTP {resp.status_code}"
        if attempt < retries:
            time.sleep(2**attempt)  # 2 s, then 4 s
    raise FetchError(f"set_id {set_id}: gave up after {retries} attempts ({error})")


# --- 3. Verifying it is the label we reviewed -----------------------------------------------


def label_text(raw: dict[str, Any], field: str) -> str:
    """openFDA stores each text field as a list of strings; join them."""
    return "\n\n".join(raw.get(field, []))


def ndc_labelers(raw: dict[str, Any]) -> set[str]:
    """Company codes (first NDC segment) found in the label's package and supply text."""
    text = " ".join(label_text(raw, f) for f in NDC_FIELDS)
    found = set(re.findall(r"(?<![\d-])(\d{4,5})-\d{3,4}-\d{1,2}(?!\d)", text))
    found.update(ndc.split("-")[0] for ndc in raw.get("openfda", {}).get("product_ndc", []))
    return found


def verify(raw: dict[str, Any], spec: LabelSpec) -> None:
    """Stop if the fetched label is not the owner's label for this brand."""
    if raw.get("set_id") != spec.set_id:
        raise FetchError(f"{spec.brand}: openFDA returned set_id {raw.get('set_id')}")
    labelers = ndc_labelers(raw)
    if spec.labeler not in labelers:
        raise FetchError(
            f"{spec.brand}: owner code {spec.labeler} ({spec.owner}) not in label NDCs "
            f"{sorted(labelers) or 'none found'}"
        )
    where = label_text(raw, "spl_product_data_elements") + label_text(raw, "indications_and_usage")
    if spec.brand.lower() not in where.lower():
        raise FetchError(f"{spec.brand}: brand name not found in the label")
    missing = [s for s in ("indications_and_usage", "dosage_and_administration") if s not in raw]
    if missing:
        raise FetchError(f"{spec.brand}: required sections missing: {missing}")


# --- 4. Trimming and saving -----------------------------------------------------------------


def trim(raw: dict[str, Any], spec: LabelSpec) -> dict[str, Any]:
    """Keep the ids, our reviewed metadata, and the sections (plus their tables) we index."""
    eff = raw.get("effective_time", "")
    return {
        "set_id": raw["set_id"],
        "spl_id": raw.get("id"),
        "version": int(raw.get("version", 0)),
        "effective_date": f"{eff[:4]}-{eff[4:6]}-{eff[6:8]}" if len(eff) == 8 else None,
        "brand": spec.brand,
        "generic": spec.generic,
        "form": spec.form,
        "owner": spec.owner,
        "labeler": spec.labeler,
        "application_number": (raw.get("openfda", {}).get("application_number") or [None])[0],
        "sections": {s: label_text(raw, s) for s in SECTIONS if s in raw},
        "tables": {s: raw[f"{s}_table"] for s in SECTIONS if f"{s}_table" in raw},
    }


def save_snapshot(records: list[dict[str, Any]], path: Path = SNAPSHOT_FILE) -> None:
    """Write one JSON object per line, gzipped. Sorted keys, no timestamp and no file name in the
    gzip header, so the same records always produce the same bytes."""
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps(r, sort_keys=True, ensure_ascii=False) for r in records]
    with (
        path.open("wb") as raw_file,
        gzip.GzipFile(filename="", fileobj=raw_file, mode="wb", mtime=0) as gz,
    ):
        gz.write(("\n".join(lines) + "\n").encode("utf-8"))


def load_snapshot(path: Path = SNAPSHOT_FILE) -> list[dict[str, Any]]:
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch and verify the pinned FDA labels.")
    parser.add_argument("--drugs", type=Path, default=DRUGS_FILE)
    parser.add_argument("--out", type=Path, default=SNAPSHOT_FILE)
    args = parser.parse_args()

    specs = load_specs(args.drugs)
    records = []
    with httpx.Client(timeout=30.0, headers={"User-Agent": "llmops-pharma-rag"}) as client:
        for spec in specs:
            raw = fetch_label(client, spec.set_id)
            verify(raw, spec)
            records.append(trim(raw, spec))
    records.sort(key=lambda r: (r["generic"], r["brand"]))
    save_snapshot(records, args.out)

    by_set_id = {s.set_id: s for s in specs}
    print(f"{'brand':12} {'owner':13} {'version':>12} {'date':10} {'sections':>8} {'chars':>8}")
    for r in sorted(records, key=lambda r: r["brand"]):
        reviewed = by_set_id[r["set_id"]].reviewed_version
        ver = str(r["version"]) if r["version"] == reviewed else f"{r['version']} (was {reviewed})"
        chars = sum(len(t) for t in r["sections"].values())
        print(
            f"{r['brand']:12} {r['owner']:13} {ver:>12} {r['effective_date']:10} "
            f"{len(r['sections']):>8} {chars:>8,}"
        )
    print(f"\nWrote {len(records)} labels to {args.out} ({args.out.stat().st_size:,} bytes)")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except FetchError as e:
        print(f"fetch failed: {e}", file=sys.stderr)
        sys.exit(1)
