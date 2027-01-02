#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 ctkolb
"""Release-panel curation gates (R1B.*): the offline consistency suite for
docs/panel-curation.md and data/targets.release.json.

Run standalone:  python -B tests/test_release_panel.py
Or as part of:   python tests/test_pipeline.py

Every gate is isolated: a missing file, a missing function, or any exception
fails only that one check (via attempt()), never the whole run. All inputs for
the self-tests are invented; no real data is read.

Three families of ids:
  R1B.syn_*   self-contained: the pure checkers run on invented fixtures and
              prove that each rule can fail.
  real-file   the same checkers run on the real document and targets file;
              each prints rows_checked=<n> so a green run on zero rows is
              never read as coverage.
  R1B.char_*  characterization of files this work must not touch.
"""
import contextlib
import html
import collections
import copy
import datetime
from decimal import Decimal
import hashlib
import importlib
import io
import itertools
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
sys.path.insert(0, os.path.join(ROOT, "tools"))

DATA = os.path.join(ROOT, "data")
DOC_REL = "docs/panel-curation.md"
TARGETS_REL = "data/targets.release.json"
DOC_PATH = os.path.join(ROOT, *DOC_REL.split("/"))
TARGETS_PATH = os.path.join(ROOT, *TARGETS_REL.split("/"))
ALIASES_PATH = os.path.join(DATA, "condition_aliases.json")

# sha256 of the files this ticket must not touch (pinned on the base commit).
PINNED_HASHES = {
    "targets.carrier.json": "e9e7453a440ce51609b350b62a2f321c12374286355178edd3a52b47698c4f10",
    "targets.traits.json": "aabf84bfc412144214fc8f4f09eac8983a4ebaec0095c9cd2c9b16f6735fa6ce",
    "targets.sample.json": "0f1ae6151508f8bafeb3c64986d5f59c4cd0704f4ee6a859d795fe97047a93ad",
    # Re-pinned by v0.3.0 S1 (r139): three alias groups added for the v0.3.0 labels
    # (owner decision Q3 on r138); was 61a09b1be59412d998698933f284e149d74e02b267bf82538ee5789f4d6cb5dd.
    "condition_aliases.json": "bc233a8d5642530ae829cfbfb1833f0136186340ad51df81c70a6964726d04ce",
}

# --- rule constants (single source of truth for the checkers) ----------------
AUTOSOMES = tuple(str(n) for n in range(1, 23))
NON_AUTOSOMAL_NAMES = ("X", "Y", "PAR", "MT")
CATEGORIES = ("carrier", "trait")
RESULT_TYPES = ("trait", "carrier_status", "risk_association")
VALID_PAIRS = (("trait", "trait"), ("carrier", "carrier_status"), ("carrier", "risk_association"),
               # v0.5.0 S2 (DP-3): the two new pairs, for T1 and the targets file.
               ("prompt", "discussion_prompt"), ("pgx", "pgx_gene"))
# Doc side (table T1): the v0.4.0 contract (docs/disease-associations.md C-3) adds one pair.
# The targets-entry checker (pair_ok / check_pairs) keeps VALID_PAIRS and rejects it until S3.
DOC_VALID_PAIRS = VALID_PAIRS + (("disease", "disease_association"),)
TARGETS_ALLOWED_KEYS = frozenset(("rsid", "gene", "condition", "category", "result_type",
                                  "effect_allele", "assayability", "strand", "route", "non_gwas_groups",
                                  # pin move r255 item 2: a merged discussion_prompt entry carries its prompt object
                                  # (checked by `check_prompt_entry` at build time)
                                  "prompt"))
DECISIONS = ("included", "excluded", "reserve", "deferred")  # r224 item 1: `deferred` (PGX-14, D-B)
# r224 item 1 (D-B, survey S-2): the pharmacogenomics and discussion-prompt exclusion reasons.
S3B8_REASON_CODES = (
    "no-guideline", "drug-not-named", "proxy-marker", "guideline-not-population",
    "guideline-withdrawn-or-superseded", "definition-needs-multiple-markers", "unresolved-strand",
    "unphased-not-supported", "allele-name-unsupported",
)
REASON_CODES = (
    "conflicting-evidence", "single-study", "palindromic", "unclear-allele", "not-assayable",
    "label-mismatch", "ancestry-informative", "owner-declined", "non-autosomal-out-of-scope",
    "allele-not-mappable", "no-allele-condition-match", "ineligible-significance",
    "insufficient-review-status", "inheritance-unresolved", "inheritance-out-of-scope",
    "no-independent-confirmation", "evidence-not-in-pack",
    # v0.4.0 S1 (owner decision O-12; R158-F7): disease-association exclusions.
    "proxy-only", "ancestry-unrecorded",
) + S3B8_REASON_CODES
RETIRED_REASON_CODES = ("x-linked-out-of-scope",)
ASSAY_STATUSES = ("verified-from-public-manifest", "unknown-provisional")
MODELS = ("AR", "AD-IP", "SUSC", "AD", "UNRESOLVED", "n/a")
MODEL_RESULT_TYPES = {"AR": "carrier_status", "AD-IP": "risk_association",
                      "SUSC": "risk_association", "n/a": "trait"}
INHERITANCE_OK = {("AR", "carrier_status", "P"), ("AD-IP", "risk_association", "P"),
                  ("AD-IP", "risk_association", "RF"), ("SUSC", "risk_association", "P"),
                  ("SUSC", "risk_association", "RF"), ("n/a", "trait", "-"),
                  # v0.4.0 S1 (contract C-31): SUSC with disease_association, no supporting group.
                  ("SUSC", "disease_association", "-")}
# The result types each model may carry on a kept T1 row (doc side; C-31 adds the disease type).
DOC_MODEL_RESULT_TYPES = {"AR": ("carrier_status",), "AD-IP": ("risk_association",),
                          "SUSC": ("risk_association", "disease_association"), "n/a": ("trait",)}
HEALTH_SOURCE_TYPES = ("genereviews", "medgen", "clingen", "pmid")
SOURCE_RANK = ("genereviews", "clingen", "pmid", "medgen")  # RC-3.2: highest rank first; MedGen is derived, so last
GROUPS = ("P", "B", "U", "RF", "AP", "CF")
DISPOSITIONS = ("match", "other-allele", "other-condition", "unmapped")
UNRESOLVED_MARKERS = ("to verify", "TBD", "TODO", "FIXME", "unverified-source")
P_THRESHOLD = Decimal("5e-8")  # RC-4.2: the rc4-grammar block of docs/rule-changes.md, compared exactly
P_EXPONENT_DIGITS_MAX = 7  # RC-4.2: X-MAX of the same block
MIN_GROUPS = 2
FN_GROUP_CAP = 1

T1_HEADER = ["rsID", "gene", "chrom (GRCh37)", "label used in report", "result type", "category",
             "effect allele (fwd, GRCh37)", "direction/meaning", "build/strand",
             "assayability_status", "assayability_source", "sources (typed ids)",
             "retrieved (UTC date)", "rationale", "limitations", "decision", "reason code"]
T2_HEADER = ["rsID", "pair allele (fwd GRCh37)", "pair condition", "matched record ids",
             "matched significance", "matched review status", "stars", "considered records",
             "resolution", "pair outcome"]
T3_HEADER = ["rsID", "model", "one-copy meaning", "two-copy meaning",
             "inheritance sources (typed ids)"]
T4_HEADER = ["rsID", "row id", "study accession", "PMID", "trait (reported)",
             "effect allele (fwd, GRCh37)", "orientation", "orientation source", "direction",
             "p-value", "sample ancestry", "sample size", "cohort id", "cohort source",
             "overlap with", "counted"]
T5_HEADER = ["rsID", "ClinVar VariationIDs in pack (all assemblies)", "pack file index id"]
TABLE_HEADERS = {"T1": T1_HEADER, "T2": T2_HEADER, "T3": T3_HEADER, "T4": T4_HEADER,
                 "T5": T5_HEADER}
GROUP_TABLE_HEADER = ["group set", "carrier_status supporting group",
                      "risk_association supporting group"]

DOC_REQUIRED_HEADINGS = (
    "Method", "Criteria", "Source hierarchy", "Exclusion rule AUTO-1", "Considered set",
    "Allele mapping", "Qualifying record", "No carry-over", "Resolution", "Supporting group",
    "Inheritance gate", "Assayability", "Replication", "Typed ids", "Reason codes", "Tables",
    "Limitations", "Provenance block",
    # v0.4.0 S1: the disease-association curation rules (contract C-1..C-54).
    "Disease associations",
)
OUTCOME_STRINGS = (
    "excluded:allele-not-mappable", "excluded:no-allele-condition-match",
    "excluded:conflicting-evidence", "excluded:ineligible-significance",
    "excluded:insufficient-review-status", "eligible",
)
RESOLUTION_CODES = ("resolution-not-typed", "resolution-wrong-type", "resolution-not-matched",
                    "resolution-not-p", "resolution-low-stars", "resolution-without-conflict",
                    "resolution-contested")
SHORT = {
    "rsid": "rsID", "gene": "gene", "chrom": "chrom (GRCh37)", "label": "label used in report",
    "rt": "result type", "cat": "category", "allele": "effect allele (fwd, GRCh37)",
    "meaning": "direction/meaning", "bs": "build/strand", "astat": "assayability_status",
    "asrc": "assayability_source", "src": "sources (typed ids)", "date": "retrieved (UTC date)",
    "why": "rationale", "lim": "limitations", "dec": "decision", "code": "reason code",
}


def _require(message, cond):
    if not cond:
        raise AssertionError(message)


def _sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        digest.update(fh.read())
    return digest.hexdigest()


def _run_characterization(attempt):
    def char_draft_files_unchanged():
        for name, want in sorted(PINNED_HASHES.items()):
            path = os.path.join(DATA, name)
            _require(f"data/{name} missing", os.path.exists(path))
            got = _sha256_file(path)
            _require(f"data/{name} changed: sha256 {got} != pinned {want}", got == want)
        return True
    attempt("R1B.char_draft_files_unchanged", char_draft_files_unchanged)

    def char_guard_allows_release_targets_name():
        import guard
        found = guard.check_allowlist(["data/targets.release.json"])
        _require(f"guard refuses data/targets.release.json: {found}", found == [])
        return True
    attempt("R1B.char_guard_allows_release_targets_name", char_guard_allows_release_targets_name)


# =============================================================================
# Checkers. Each check_<name> takes parsed tables and returns a Result: an error
# list that also carries rows_checked. Errors start with a stable code.
# =============================================================================
class Result(list):
    rows_checked = 0


def _result(errors, rows_checked):
    res = Result(errors)
    res.rows_checked = rows_checked
    return res


def _live(rows, *decisions):
    return [r for r in rows if r.get("decision") in decisions]


# --- table parser (fails closed) ---------------------------------------------
class TableError(ValueError):
    pass


_SEP_CELL = re.compile(r"^:?-{3,}:?$")


def _split_row(line):
    s = line.strip()
    if not (s.startswith("|") and s.endswith("|") and len(s) >= 2):
        raise TableError(f"not a table row: {s[:40]!r}")
    return [c.strip() for c in s[1:-1].split("|")]


def _parse_block(block):
    header = _split_row(block[0])
    if len(block) < 2:
        raise TableError("table has no separator row")
    sep = _split_row(block[1])
    if len(sep) != len(header) or not all(_SEP_CELL.match(c) for c in sep):
        raise TableError("separator row is malformed")
    if len(set(header)) != len(header):
        raise TableError("duplicate column name in header")
    rows = []
    for line in block[2:]:
        cells = _split_row(line)
        if len(cells) != len(header):
            raise TableError(f"ragged row: {len(cells)} cells for {len(header)} columns")
        if all(_SEP_CELL.match(c) for c in cells):
            raise TableError("repeated separator row")
        rows.append(dict(zip(header, cells)))
    return {"header": header, "rows": rows}


def parse_tables(text):
    """Every markdown table outside code fences; raises TableError on any defect."""
    lines = text.splitlines()
    tables, i, fenced = [], 0, False
    while i < len(lines):
        stripped = lines[i].lstrip()
        if stripped.startswith("```"):
            fenced = not fenced
            i += 1
        elif not fenced and stripped.startswith("|"):
            block = []
            while i < len(lines) and lines[i].lstrip().startswith("|"):
                block.append(lines[i])
                i += 1
            tables.append(_parse_block(block))
        else:
            i += 1
    return tables


def find_table(tables, header):
    hits = [t for t in tables if t["header"] == list(header)]
    if len(hits) != 1:
        raise TableError(f"table with header starting {header[0]!r}...{header[-1]!r}: "
                         f"found {len(hits)}, expected exactly 1")
    return hits[0]


def doc_tables(text):
    tables = parse_tables(text)
    return {name: find_table(tables, header)["rows"] for name, header in TABLE_HEADERS.items()}


def read_doc():
    _require(f"{DOC_REL} missing", os.path.exists(DOC_PATH))
    with open(DOC_PATH, encoding="utf-8") as fh:
        return fh.read()


def read_targets():
    _require(f"{TARGETS_REL} missing", os.path.exists(TARGETS_PATH))
    with open(TARGETS_PATH, encoding="utf-8") as fh:
        try:
            return json.load(fh)
        except ValueError as exc:
            raise AssertionError(f"{TARGETS_REL} is not valid JSON: {exc}")


def sections(text):
    """[(level, title, body)] for every markdown heading outside code fences; the body
    runs to the next heading of the same or a higher level."""
    lines, heads, fenced = text.splitlines(), [], False
    for i, line in enumerate(lines):
        if line.lstrip().startswith("```"):
            fenced = not fenced
        m = None if fenced else re.match(r"^(#{1,6})\s+(.+?)\s*$", line)
        if m:
            heads.append((i, len(m.group(1)), m.group(2)))
    out = []
    for idx, (i, level, title) in enumerate(heads):
        end = len(lines)
        for j, lvl, _ in heads[idx + 1:]:
            if lvl <= level:
                end = j
                break
        out.append((level, title, "\n".join(lines[i + 1:end])))
    return out


def section_body(text, title):
    for _, t, body in sections(text):
        if t == title:
            return body
    return None


def _word(text, word):
    return re.search(r"(?<![A-Za-z0-9])" + re.escape(word) + r"(?![A-Za-z0-9])", text) is not None


# --- chromosome rule AUTO-1 -------------------------------------------------
def chrom_class(token):
    if isinstance(token, str) and token in AUTOSOMES:
        return "autosomal"
    if isinstance(token, str) and token in NON_AUTOSOMAL_NAMES:
        return "non_autosomal"
    return "malformed"


# RC-2.2 (v0.5.0 S2 BUILD #5): AUTO-1 gains one exception, chromosome X only and only for these result types.
X_RESULT_TYPES = ("discussion_prompt", "pgx_gene")


def x_exception(chrom, result_type):
    return chrom == "X" and result_type in X_RESULT_TYPES


# r232 owner ruling R1: a gene-level PGx row (the rsID cell is a gene symbol equal to its gene cell, category `pgx`,
# decision `excluded` or `deferred`) may carry `-` in the chromosome cell (when the pack holds no gene record), the
# build/strand cell and the effect-allele cell. Marker rows keep every requirement.
_GENE_SYMBOL = re.compile(r"[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)*")
# r239 item 5 (review finding F7): the CPIC gene records the frozen pack evidence/v0.5.0 holds, with their chromosome
# (capture/cpic/gene-<symbol>.json; the supplement packs hold none). A gene-level row of one of these genes uses the
# record's chromosome and never takes the dash; CYP2D6 and HLA-B have no record (ruling R1).
R1_GENE_RECORDS = {"ABCG2": "4", "CYP2B6": "19", "CYP2C19": "10", "CYP2C9": "10", "CYP3A5": "7", "DPYD": "1", "G6PD": "X",
                   "NUDT15": "13", "SLCO1B1": "12", "TPMT": "6", "UGT1A1": "2", "VKORC1": "16"}


def gene_level_pgx_row(r):
    rs = r.get("rsID")
    return (isinstance(rs, str) and _GENE_SYMBOL.fullmatch(rs) is not None and rs == r.get("gene")
            and r.get("category") == "pgx" and r.get("decision") in ("excluded", "deferred"))


def check_chromosomes(t1_rows, entries):
    errors = []
    for r in t1_rows:
        rs, cls, dec = r.get("rsID"), chrom_class(r.get("chrom (GRCh37)")), r.get("decision")
        if r.get("chrom (GRCh37)") == "-" and gene_level_pgx_row(r) and r.get("gene") not in R1_GENE_RECORDS:
            continue
        if cls == "malformed":
            errors.append(f"chrom-malformed: {rs} chromosome cell {r.get('chrom (GRCh37)')!r}")
        elif cls == "non_autosomal" and x_exception(r.get("chrom (GRCh37)"), r.get("result type")):
            continue
        elif cls == "non_autosomal":
            if dec in ("included", "reserve"):
                errors.append(f"non-autosomal-kept: {rs} is {dec} on {r.get('chrom (GRCh37)')}")
            elif dec == "excluded" and r.get("reason code") != "non-autosomal-out-of-scope":
                errors.append(f"non-autosomal-code: {rs} excluded with code {r.get('reason code')!r}")
    for e in entries:
        if "chromosome" in e and chrom_class(e["chromosome"]) != "autosomal" \
                and not x_exception(e["chromosome"], e.get("result_type")):
            errors.append(f"entry-chrom-not-autosomal: {e.get('rsid')} chromosome {e['chromosome']!r}")
    return _result(errors, len(t1_rows) + len(entries))


# --- pair table (category x result type) --------------------------------------
def pair_ok(category, result_type):
    return (category, result_type) in VALID_PAIRS


def check_pairs(entries):
    errors = []
    for e in entries:
        if not pair_ok(e.get("category"), e.get("result_type")):
            errors.append(f"pair-invalid: {e.get('rsid')} ({e.get('category')!r}, {e.get('result_type')!r})")
    return _result(errors, len(entries))


def check_t1_pairs(t1_rows):
    errors = []
    for r in t1_rows:
        if (r.get("category"), r.get("result type")) not in DOC_VALID_PAIRS:
            errors.append(f"pair-invalid: {r.get('rsID')} ({r.get('category')!r}, {r.get('result type')!r})")
    return _result(errors, len(t1_rows))


# --- typed ids, provenance -----------------------------------------------------
_TYPED_RES = {
    "dbsnp": r"rs\d+", "clinvar": r"(?:vcv:\d+|rcv:RCV\d+)", "gwas": r"GCST\d+", "pmid": r"\d+",
    "genereviews": r"NBK\d+", "medgen": r"[A-Za-z0-9]+", "clingen": r"[A-Za-z0-9_.-]+",
    "manifest": r"[A-Za-z0-9._-]+",
    # v0.5.0 S2 BUILD #5 (RC-1.2): a public vendor document, the data-side source of a strand resolution.
    "doc": r"[a-z0-9][a-z0-9-]{1,60}",
    # v0.5.0 S3 FIX r240 item 1 (DP-12): a guideline record id, cited in the T1 sources cell of a staged prompt row.
    "guideline": r"[a-z][a-z0-9-]{2,60}",
    # v0.4.0 S1 (owner decision O-9; contract C-50).
    "gnomad": r"[0-9XY]+-\d+-[ACGT]+-[ACGT]+",
}


def typed_id_ok(value):
    m = re.fullmatch(r"([a-z]+):(.+)", value or "")
    return bool(m) and m.group(1) in _TYPED_RES and re.fullmatch(_TYPED_RES[m.group(1)], m.group(2)) is not None


def split_ids(cell):
    return [] if cell in ("-", "") else [p.strip() for p in cell.split(";")]


def date_ok(value):
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value or ""):
        return False
    try:
        datetime.date.fromisoformat(value)
    except ValueError:
        return False
    return True


def check_provenance(t1_rows):
    errors, rows = [], _live(t1_rows, "included", "reserve")
    for r in rows:
        rs = r["rsID"]
        if not date_ok(r["retrieved (UTC date)"]):
            errors.append(f"date-invalid: {rs} {r['retrieved (UTC date)']!r}")
        ids = split_ids(r["sources (typed ids)"])
        if not ids:
            errors.append(f"sources-missing: {rs}")
        for i in ids:
            if not typed_id_ok(i):
                errors.append(f"typed-id-invalid: {rs} {i!r}")
    return _result(errors, len(rows))


# --- decisions, reasons, duplicates, bijection -----------------------------------
def check_decisions(t1_rows):
    errors = []
    for r in t1_rows:
        dec, code, rs = r["decision"], r["reason code"], r["rsID"]
        if dec not in DECISIONS:
            errors.append(f"decision-invalid: {rs} {dec!r}")
        elif dec == "excluded":
            if code in ("-", ""):
                errors.append(f"reason-missing: {rs}")
            elif code in RETIRED_REASON_CODES:
                errors.append(f"reason-retired: {rs} {code!r}")
            elif code not in REASON_CODES:
                errors.append(f"reason-unknown: {rs} {code!r}")
        elif code != "-":
            errors.append(f"reason-on-kept-row: {rs} {dec} carries {code!r}")
    return _result(errors, len(t1_rows))


def check_unique_rsids(t1_rows, entries):
    errors = []
    for label, ids in (("t1", [r["rsID"] for r in t1_rows]), ("targets", [e.get("rsid") for e in entries])):
        seen, dups = set(), set()
        for i in ids:
            (dups if i in seen else seen).add(i)
        errors.extend(f"duplicate-rsid: {i} repeated in {label}" for i in sorted(dups, key=str))
    return _result(errors, len(t1_rows) + len(entries))


def check_bijection(t1_rows, entries):
    included = {r["rsID"] for r in _live(t1_rows, "included")}
    targets = {e.get("rsid") for e in entries}
    errors = [f"entry-without-row: {i}" for i in sorted(targets - included, key=str)]
    errors += [f"row-without-entry: {i}" for i in sorted(included - targets, key=str)]
    return _result(errors, len(included) + len(targets))


def shipped_t1_rows(t1_rows):
    """The T1 rows of the health and trait categories of the shipped panel, the rows the S2 gates count and compare. The
    pgx and prompt categories have their own gates. r255 item 4: the staged exemption (owner answer C1, option 1) is
    retired with the merge, so the rows of the entries of data/targets.release-fast-track.json (CFTR) are counted."""
    return [r for r in t1_rows if r["category"] in CATEGORIES]


def check_row_bijections(t1_rows, shipped_entries):
    """The included T1 rows are in bijection with the entries of the shipped targets, every category (r255 item 4: the
    merge makes the pgx, prompt and CFTR entries shipped entries; no row and no rsID is skipped)."""
    return check_bijection(t1_rows, shipped_entries)


def real_included_count_errors(t1_rows):
    return check_1bb_included_count_within_goal(t1_rows)


def real_bijection_errors(t1_rows, targets):
    return check_row_bijections(t1_rows, _entries(targets))


def check_reserves_not_in_targets(t1_rows, entries):
    targets = {e.get("rsid") for e in entries}
    reserves = _live(t1_rows, "reserve")
    errors = [f"reserve-in-targets: {r['rsID']}" for r in reserves if r["rsID"] in targets]
    return _result(errors, len(reserves))


# --- alleles, build, strand ----------------------------------------------------------
def allele_ok(allele, kind):
    if kind == "snp":
        return allele in ("A", "C", "G", "T")
    if kind == "indel":
        return allele in ("I", "D")
    return allele in ("A", "C", "G", "T", "I", "D")


def check_effect_alleles(t1_rows, entries):
    errors, by_id = [], {e.get("rsid"): e for e in entries}
    for e in entries:
        if e.get("assayability") not in ("snp", "indel"):
            errors.append(f"kind-invalid: {e.get('rsid')} assayability {e.get('assayability')!r}")
        elif not allele_ok(e.get("effect_allele"), e["assayability"]):
            errors.append(f"allele-invalid: {e.get('rsid')} {e.get('effect_allele')!r} for {e['assayability']}")
    for r in t1_rows:
        rs, a, dec = r["rsID"], r["effect allele (fwd, GRCh37)"], r["decision"]
        if a == "-" and (dec == "excluded" or gene_level_pgx_row(r)):
            continue
        entry = by_id.get(rs)
        kind = entry.get("assayability") if (entry and dec == "included") else None
        if not allele_ok(a, kind):
            errors.append(f"allele-invalid: {rs} T1 cell {a!r}")
        elif dec == "included" and entry is not None and a != entry.get("effect_allele"):
            errors.append(f"allele-differs: {rs} T1 {a!r} != targets {entry.get('effect_allele')!r}")
    return _result(errors, len(t1_rows) + len(entries))


# --- RC-1 strand resolution (v0.5.0 S2 BUILD #5) --------------------------------------------------------------
# A palindromic (A/T, C/G) marker may be included or kept as a reserve with the T1 cell
# `GRCh37/forward;strand-resolved` only when its row in the strand resolution table shows (A) the evidence side
# and (B) the data side (docs/rule-changes.md RC-1.2). The thresholds are read from the contract's machine-read
# `rc1-thresholds` block and compared as exact decimals. With `resolutions=None` (no table supplied) the two
# checkers behave exactly as before RC-1 and reject `strand-resolved`.
# S2 FIX r211 F2: the frequency route records the continental group of each frequency (RC-1.2 A, "in the matching
# continental group"); the one gnomAD record of the evidence sources binds the marker's chromosome and its pair.
STRAND_RES_HEADER = ["rsID", "allele pair", "route", "dbSNP alleles", "ClinVar alleles", "risk-allele frequency",
                     "gnomAD frequency", "complement frequency", "evidence sources (typed ids)", "data-side source",
                     "gwas continental group", "gnomAD continental group"]
RC_DOC_PATH = os.path.join(ROOT, "docs", "rule-changes.md")
RC1_THRESHOLD_NAMES = ("T-BAND", "T-AGREE", "T-COMPLEMENT")
RC1_GROUPS = ("AFR", "AMR", "EAS", "EUR", "SAS")
RC1_GROUP_CELLS = ("gwas continental group", "gnomAD continental group")
# One source grammar (S2 FIX r211 F2): the data side is a `manifest:` or `doc:` id in exactly the typed-id grammar.
RC1_DATA_SIDE = re.compile("|".join(f"{t}:(?:{_TYPED_RES[t]})" for t in ("manifest", "doc")))
_RC1_GNOMAD_SNV = re.compile(r"gnomad:([0-9XY]+)-(\d+)-([ACGT])-([ACGT])")
_RC1_PAIR = re.compile(r"([ACGT])/([ACGT])")
_RC1_ALLELES = re.compile(r"([ACGT])>([ACGT])")
_RC1_FREQ = re.compile(r"(?:0\.[0-9]{1,9}|1\.0{1,9}|0|1)")
_RC1_PALINDROMIC = (frozenset("AT"), frozenset("CG"))
_RC1_ROUTE_SOURCES = {"alleles": ("dbsnp", "clinvar"), "frequency": ("gwas", "gnomad")}


def rc1_thresholds_from_contract(text=None):
    if text is None:
        with open(RC_DOC_PATH, encoding="utf-8") as fh:
            text = fh.read()
    m = re.search(r"<!-- rc1-thresholds:begin -->\n(.*?)<!-- rc1-thresholds:end -->", text, re.S)
    _require("the rc1-thresholds block is in the contract", m is not None)
    out = {}
    for line in m.group(1).splitlines():
        hit = re.fullmatch(r"(T-BAND|T-AGREE|T-COMPLEMENT) (0\.[0-9]+)", line)
        if hit:
            out[hit.group(1)] = Decimal(hit.group(2))
    _require("the rc1-thresholds block holds the three thresholds", sorted(out) == sorted(RC1_THRESHOLD_NAMES))
    return out


def strand_resolution_rows(text):
    """The rows of the strand resolution table; a missing, duplicated or malformed table raises TableError."""
    return find_table(parse_tables(text), STRAND_RES_HEADER)["rows"]


def _rc1_freq(cell):
    return Decimal(cell) if _RC1_FREQ.fullmatch(cell or "") else None


def _rc1_evidence_holds(rec, effect, pair, th):
    """(A) on one resolution row: the dbSNP and ClinVar alleles agree, or the frequency rule holds."""
    route = rec.get("route")
    if route == "alleles":
        if any(rec.get(c) != "-" for c in ("risk-allele frequency", "gnomAD frequency", "complement frequency")):
            return False
        d, c = _RC1_ALLELES.fullmatch(rec.get("dbSNP alleles") or ""), _RC1_ALLELES.fullmatch(rec.get("ClinVar alleles") or "")
        return bool(d and c and d.groups() == c.groups() and frozenset(d.groups()) == pair and effect in d.groups())
    if route == "frequency":
        if rec.get("dbSNP alleles") != "-" or rec.get("ClinVar alleles") != "-":
            return False
        risk, gnomad, comp = (_rc1_freq(rec.get(c)) for c in ("risk-allele frequency", "gnomAD frequency",
                                                                "complement frequency"))
        if risk is None or gnomad is None or comp is None:
            return False
        half = Decimal("0.5")
        return (abs(risk - half) > th["T-BAND"] and abs(gnomad - half) > th["T-BAND"]
                and abs(risk - gnomad) <= th["T-AGREE"] and abs(risk - comp) > th["T-COMPLEMENT"])
    return False


def strand_resolution_errors(row, resolutions, th):
    """Errors for one T1 row whose cell carries `strand-resolved` (RC-1.2, RC-1.3)."""
    rs, errors = row["rsID"], []
    if row.get("decision") not in ("included", "reserve"):
        errors.append(f"resolved-excluded: {rs} is {row.get('decision')} and strand-resolved")
    if row.get("chrom (GRCh37)") not in AUTOSOMES:
        errors.append(f"resolved-chromosome: {rs} on {row.get('chrom (GRCh37)')!r} is never resolved")
    if row.get("result type") == "disease_association":
        errors.append(f"resolved-disease: {rs} is a disease association (C-33)")
    recs = [r for r in resolutions if r.get("rsID") == rs]
    if len(recs) != 1:
        errors.append(f"resolved-record-count: {rs} has {len(recs)} strand resolution rows, expected 1")
        return errors
    rec, effect = recs[0], row.get("effect allele (fwd, GRCh37)")
    m = _RC1_PAIR.fullmatch(rec.get("allele pair") or "")
    pair = frozenset(m.groups()) if m else None
    if pair not in _RC1_PALINDROMIC:
        errors.append(f"resolved-not-palindromic: {rs} allele pair {rec.get('allele pair')!r}")
    elif effect not in pair:
        errors.append(f"resolved-effect-not-in-pair: {rs} effect {effect!r} pair {rec.get('allele pair')!r}")
    data_side = rec.get("data-side source")
    if not (RC1_DATA_SIDE.fullmatch(data_side or "") and typed_id_ok(data_side)):
        errors.append(f"resolved-no-data-side: {rs} data-side source {data_side!r} is not one manifest: or doc: id")
    ids = split_ids(rec.get("evidence sources (typed ids)"))
    if not ids or not all(typed_id_ok(i) for i in ids):
        errors.append(f"resolved-source-invalid: {rs} evidence sources {rec.get('evidence sources (typed ids)')!r}")
    need = _RC1_ROUTE_SOURCES.get(rec.get("route"))
    if need is None:
        errors.append(f"resolved-route-invalid: {rs} route {rec.get('route')!r}")
    elif not all(any(i.startswith(t + ":") for i in ids) for t in need):
        errors.append(f"resolved-source-missing: {rs} route {rec['route']} needs {' and '.join(need)} typed ids")
    groups = [rec.get(c) for c in RC1_GROUP_CELLS]
    if rec.get("route") == "frequency":
        # (A) the same letter at the same marker in the matching continental group
        if groups[0] not in RC1_GROUPS or groups[0] != groups[1]:
            errors.append(f"resolved-group: {rs} GWAS group {groups[0]!r} and gnomAD group {groups[1]!r} are not "
                          f"one continental group of {', '.join(RC1_GROUPS)}")
        records = [i for i in ids if i.startswith("gnomad:")]
        m = _RC1_GNOMAD_SNV.fullmatch(records[0]) if len(records) == 1 else None
        if not (m and m.group(1) == row.get("chrom (GRCh37)") and frozenset(m.group(3, 4)) == pair):
            errors.append(f"resolved-gnomad-record: {rs} needs one gnomAD record on chromosome "
                          f"{row.get('chrom (GRCh37)')} with the pair {rec.get('allele pair')}, got {records!r}")
    elif any(g != "-" for g in groups):
        errors.append(f"resolved-group: {rs} route {rec.get('route')!r} has continental group cells")
    if pair in _RC1_PALINDROMIC and not _rc1_evidence_holds(rec, effect, pair, th):
        errors.append(f"resolved-evidence-fails: {rs} the evidence side (A) does not hold")
    return errors


def _rc1_resolved_ok(row, resolutions, th):
    return resolutions is not None and not strand_resolution_errors(row, resolutions, th)


def check_build(header, t1_rows, resolutions=None, thresholds=None):
    errors = []
    th = None if resolutions is None else (thresholds or rc1_thresholds_from_contract())
    if header.get("genome_build") != "GRCh37":
        errors.append(f"build-header: genome_build {header.get('genome_build')!r}")
    if header.get("strand") != "forward":
        errors.append(f"strand-header: strand {header.get('strand')!r}")
    for r in t1_rows:
        cell = r["build/strand"]
        base, _, flag = cell.partition(";")
        if cell == "-" and (r["decision"] == "excluded" or gene_level_pgx_row(r)):
            continue
        if base == "GRCh37/forward" and flag == "strand-resolved" and _rc1_resolved_ok(r, resolutions, th):
            continue
        if base != "GRCh37/forward" or flag not in ("", "strand-ambiguous"):
            errors.append(f"build-cell: {r['rsID']} {cell!r}")
    return _result(errors, len(t1_rows))


def _staged_unresolved_markers():
    """r240 item 6: gene -> the defining markers its staged PGx table lists as unresolved (the included genes)."""
    genes = _v030_read_json(STAGED_PGX_REL)["pgx"]["genes"]
    return {gene: set(table.get("unresolved_markers") or []) for gene, table in genes.items()}


def check_strand(t1_rows, entries, resolutions=None, thresholds=None, unresolved=None):
    """`unresolved` (r240 item 6, owner answer C-1) maps each included PGx gene (a staged table) to the set of its
    defining markers that table lists in `unresolved_markers`; it is the only thing that lets a strand-ambiguous
    exclusion carry the reason `unresolved-strand` instead of `palindromic`: a pgx row of a gene in the map whose
    marker is listed for that gene."""
    errors = []
    unresolved = unresolved or {}
    th = None if resolutions is None else (thresholds or rc1_thresholds_from_contract())
    for r in t1_rows:
        flagged = r["build/strand"].partition(";")[2] == "strand-ambiguous"
        if flagged and r["decision"] in ("included", "reserve"):
            errors.append(f"ambiguous-kept: {r['rsID']} is {r['decision']} and strand-ambiguous")
        elif flagged and r["decision"] == "excluded" and r["reason code"] != "palindromic" and not (
                r["reason code"] == "unresolved-strand" and r["category"] == "pgx"
                and r["rsID"] in unresolved.get(r["gene"], ())):
            errors.append(f"ambiguous-code: {r['rsID']} excluded with {r['reason code']!r}, not palindromic")
    resolved = {}
    if resolutions is not None:
        for r in t1_rows:
            if r["build/strand"].partition(";")[2] == "strand-resolved":
                errs = strand_resolution_errors(r, resolutions, th)
                errors.extend(errs)
                resolved[r["rsID"]] = not errs
        for rec in resolutions:
            if rec.get("rsID") not in resolved:
                errors.append(f"resolution-orphan: {rec.get('rsID')} has a strand resolution row but no "
                              f"strand-resolved T1 row")
    for e in entries:
        if "strand" not in e:
            continue
        rs, strand = e.get("rsid"), e["strand"]
        if resolutions is not None and strand == "resolved" and resolved.get(rs) is True:
            continue
        if resolutions is not None and strand == "forward" and rs in resolved:
            errors.append(f"entry-strand: {rs} strand 'forward' on a strand-resolved row")
        elif strand != "forward":
            errors.append(f"entry-strand: {rs} strand {strand!r}")
    return _result(errors, len(t1_rows) + len(entries))


def check_targets_shape(obj):
    errors = []
    if not isinstance(obj, dict):
        return _result(["shape: top level is not an object"], 0)
    if not isinstance(obj.get("_note"), str):
        errors.append("shape: _note missing")
    if obj.get("panel_version") != "0.7.0":
        errors.append(f"shape: panel_version {obj.get('panel_version')!r}")
    variants = obj.get("variants")
    if not isinstance(variants, list):
        return _result(errors + ["shape: variants is not a list"], 0)
    for i, v in enumerate(variants):
        if not isinstance(v, dict):
            errors.append(f"shape: variants[{i}] is not an object")
            continue
        for key in sorted(set(v) - TARGETS_ALLOWED_KEYS):
            errors.append(f"shape: variants[{i}] unknown key {key}")
        missing = [k for k in ("rsid", "category", "result_type", "effect_allele", "assayability") if k not in v]
        if missing:
            errors.append(f"shape: variants[{i}] lacks {missing}")
        if not re.fullmatch(r"rs\d+", str(v.get("rsid"))):
            errors.append(f"shape: variants[{i}] rsid {v.get('rsid')!r}")
        if "route" in v and v["route"] not in ("gwas", "non_gwas"):
            errors.append(f"shape: variants[{i}] route {v['route']!r}")
    return _result(errors, len(variants))


def _marker_re(marker):
    body = re.escape(marker).replace(r"\ ", r"\s+")
    return re.compile(r"(?<![A-Za-z0-9-])" + body + r"(?![A-Za-z0-9-])", re.I)


def _strings(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _strings(v)


def check_no_unresolved_markers(t1_rows, entries):
    errors, rows = [], _live(t1_rows, "included", "reserve")
    scans = [(f"row {r['rsID']}", s) for r in rows for s in r.values()]
    scans += [(f"entry {e.get('rsid')}", s) for e in entries for s in _strings(e)]
    for where, text in scans:
        for marker in UNRESOLVED_MARKERS:
            if _marker_re(marker).search(text):
                errors.append(f"unresolved-marker: {where} contains {marker!r}")
    return _result(errors, len(rows) + len(entries))


def check_assayability(t1_rows):
    errors = []
    for r in t1_rows:
        rs, st, src = r["rsID"], r["assayability_status"], r["assayability_source"]
        if st not in ASSAY_STATUSES:
            errors.append(f"assay-status: {rs} {st!r}")
        elif st == "verified-from-public-manifest" and not (src.startswith("manifest:") and typed_id_ok(src)):
            errors.append(f"assay-source-missing: {rs} verified without a typed manifest id ({src!r})")
        elif st == "unknown-provisional" and src != "-":
            errors.append(f"assay-source-unexpected: {rs} unknown-provisional carries {src!r}")
    return _result(errors, len(t1_rows))


# --- ClinVar pair rule (G-1, R-RES, supporting group) ------------------------------
_ITEM_RE = re.compile(r"(\d+)=([ACGTID?])/(match|other-allele|other-condition|unmapped)/(P|B|U|RF|AP|CF)/([0-4])")


def significance_group(term):
    t = (term or "").strip().lower()
    if t.startswith("conflicting"):
        return "CF"
    if t.startswith("pathogenic") or t.startswith("likely pathogenic"):
        return "P"
    if t.startswith("benign") or t.startswith("likely benign"):
        return "B"
    if t.startswith("uncertain significance"):
        return "U"
    if t.startswith("risk factor") or t.startswith("risk allele"):
        return "RF"
    return "AP"


def parse_considered(cell, pair_allele):
    """Grammar G-1. Returns (items, errors); '-' parses to an empty list."""
    if cell == "-":
        return [], []
    if pair_allele not in ("A", "C", "G", "T", "I", "D"):
        return [], [f"pair-allele-invalid: {pair_allele!r}"]
    items, errors, seen = [], [], set()
    for raw in cell.split(";"):
        m = _ITEM_RE.fullmatch(raw)
        if not m:
            errors.append(f"item-malformed: {raw!r}")
            continue
        vid, letter, disp, grp, stars = m.groups()
        if vid in seen:
            errors.append(f"duplicate-vid: {vid}")
        seen.add(vid)
        if (letter == "?") != (disp == "unmapped"):
            errors.append(f"letter-disp-mismatch: {vid}")
        if disp == "match" and letter != pair_allele:
            errors.append(f"match-letter-not-pair-allele: {vid}")
        if disp == "other-condition" and letter != pair_allele:
            errors.append(f"other-condition-letter: {vid}")
        if disp == "other-allele" and (letter == pair_allele or letter == "?"):
            errors.append(f"other-allele-letter: {vid}")
        if (letter in ("I", "D") and pair_allele not in ("I", "D")) or \
                (letter in ("A", "C", "G", "T") and pair_allele not in ("A", "C", "G", "T")):
            errors.append(f"letter-class-mismatch: {vid}")
        items.append({"vid": vid, "letter": letter, "disp": disp, "grp": grp, "stars": int(stars)})
    return items, errors


def in_conflict(matched):
    g = {i["grp"] for i in matched}
    return "CF" in g or len(g & {"P", "B", "U"}) >= 2


def check_resolution(items, resolution):
    """Rule R-RES: the error list for a resolution cell (empty when valid or '-')."""
    if resolution == "-":
        return []
    m = re.fullmatch(r"clinvar:vcv:(\d+)", resolution)
    if not m:
        return ["resolution-wrong-type" if ":" in resolution else "resolution-not-typed"]
    matched = [i for i in items if i["disp"] == "match"]
    pick = next((i for i in matched if i["vid"] == m.group(1)), None)
    if pick is None:
        return ["resolution-not-matched"]
    if pick["grp"] != "P":
        return ["resolution-not-p"]
    if pick["stars"] < 3:
        return ["resolution-low-stars"]
    if not in_conflict(matched):
        return ["resolution-without-conflict"]
    if any(o["grp"] in ("B", "U") and o["stars"] >= pick["stars"] for o in matched if o is not pick):
        return ["resolution-contested"]
    return []


def supporting_group(groups, result_type):
    if "P" in groups:
        return "P"
    if result_type == "risk_association" and "RF" in groups:
        return "RF"
    return None


def evaluate_pair(row, result_type):
    """Returns (outcome, group, stars, errors); any grammar or R-RES error returns only errors."""
    if result_type not in ("carrier_status", "risk_association"):
        return None, None, None, [f"result-type: {result_type!r} has no ClinVar pair"]
    items, errors = parse_considered(row["considered records"], row["pair allele (fwd GRCh37)"])
    errors = errors + ([] if errors else check_resolution(items, row["resolution"]))
    if errors:
        return None, None, None, errors
    resolution = row["resolution"]
    matched = [i for i in items if i["disp"] == "match"]
    if not items:
        return "excluded:no-allele-condition-match", None, None, []
    if all(i["letter"] == "?" for i in items):
        return "excluded:allele-not-mappable", None, None, []
    if not matched:
        return "excluded:no-allele-condition-match", None, None, []
    if in_conflict(matched) and resolution == "-":
        return "excluded:conflicting-evidence", None, None, []
    if resolution != "-":
        pick = next(i for i in matched if i["vid"] == resolution.rsplit(":", 1)[1])
        group, stars = "P", pick["stars"]
    else:
        group = supporting_group({i["grp"] for i in matched}, result_type)
        if group is None:
            return "excluded:ineligible-significance", None, None, []
        stars = max(i["stars"] for i in matched if i["grp"] == group)
    if stars < 2:
        return "excluded:insufficient-review-status", group, stars, []
    return "eligible", group, stars, []


def check_pair_row(row, result_type, effect_allele=None):
    outcome, group, stars, errors = evaluate_pair(row, result_type)
    errors = list(errors)
    if errors:
        return errors
    items, _ = parse_considered(row["considered records"], row["pair allele (fwd GRCh37)"])
    ids = ";".join(i["vid"] for i in items if i["disp"] == "match") or "-"
    if row["matched record ids"] != ids:
        errors.append(f"row-matched-ids: {row['rsID']} claims {row['matched record ids']!r}, computed {ids!r}")
    if row["matched significance"] != (group or "-"):
        errors.append(f"row-significance: {row['rsID']} claims {row['matched significance']!r}, computed {group or '-'!r}")
    if row["stars"] != (str(stars) if stars is not None else "-"):
        errors.append(f"row-stars: {row['rsID']} claims {row['stars']!r}, computed {stars!r}")
    if row["pair outcome"] != outcome:
        errors.append(f"row-outcome: {row['rsID']} claims {row['pair outcome']!r}, computed {outcome!r}")
    if effect_allele is not None and row["pair allele (fwd GRCh37)"] != effect_allele:
        errors.append(f"pair-allele-differs: {row['rsID']} pair {row['pair allele (fwd GRCh37)']!r} != T1 {effect_allele!r}")
    return errors


def _inventory_ids(cell):
    return set(split_ids(cell))


def check_clinvar_table(t1_rows, t2_rows, t5_rows):
    errors, t1 = [], {r["rsID"]: r for r in t1_rows}
    inv = {r["rsID"]: r for r in t5_rows}
    seen = set()
    for row in t2_rows:
        rs = row["rsID"]
        if rs in seen:
            errors.append(f"t2-duplicate-rsid: {rs}")
        seen.add(rs)
    for row in t2_rows:
        rs = row["rsID"]
        base = t1.get(rs)
        if base is None:
            errors.append(f"t2-without-t1: {rs}")
            continue
        errors += check_pair_row(row, base["result type"], base["effect allele (fwd, GRCh37)"])
        if row["pair condition"] != base["label used in report"]:
            errors.append(f"pair-condition-differs: {rs} T2 {row['pair condition']!r} != T1 {base['label used in report']!r}")
        items, _ = parse_considered(row["considered records"], row["pair allele (fwd GRCh37)"])
        if rs not in inv:
            errors.append(f"inventory-missing: {rs} has no T5 row")
        elif {i["vid"] for i in items} != _inventory_ids(inv[rs]["ClinVar VariationIDs in pack (all assemblies)"]):
            errors.append(f"inventory-mismatch: {rs} considered ids differ from the pack inventory")
    return _result(errors, len(t2_rows))


# --- inheritance gate ----------------------------------------------------------------
def inheritance_ok(model, result_type, group):
    return (model, result_type, group) in INHERITANCE_OK


# RC-3.2 (S2 BUILD #4, ruling Q-4): the sources cell may also carry `states:<typed-id>=<MODEL>` tokens (the model a
# source states for the row's condition; MIXED = the source says the forms differ by variant, so it never decides)
# and at most one `precedence:<winner>><loser>=<reason>` token that records which source type decided.
_T3_STATE = re.compile(r"states:([a-z]+:[^=;]+)=(AR|AD-IP|SUSC|AD|n/a|MIXED)")
_T3_PREC = re.compile(r"precedence:([a-z]+)>([a-z]+)=([a-z0-9][a-z0-9-]*)")


def t3_typed_ids(cell):
    """The typed source ids of a T3 sources cell, without the states and precedence tokens."""
    return [p for p in split_ids(cell) if not p.startswith(("states:", "precedence:"))]


def _t3_tokens(cell, errors, rs):
    ids, statements, tokens = [], {}, []
    for part in split_ids(cell):
        if part.startswith("states:"):
            m = _T3_STATE.fullmatch(part)
            if m is None:
                errors.append(f"statement-malformed: {rs} {part!r}")
            elif m.group(1) in statements:
                errors.append(f"statement-duplicate: {rs} {m.group(1)}")
            else:
                statements[m.group(1)] = m.group(2)
        elif part.startswith("precedence:"):
            m = _T3_PREC.fullmatch(part)
            if m is None:
                errors.append(f"precedence-malformed: {rs} {part!r}")
            else:
                tokens.append(m.groups())
        else:
            ids.append(part)
    return ids, statements, tokens


def _t3_statement_errors(rs, ids, statements):
    """(errors, unranked): a statement must come from one of the row's own sources, and only the four ranked source
    types can state a deciding model (r204-F8: a dbSNP or ClinVar id is a diagnosed error, never a lookup failure)."""
    unranked = {sid for sid in statements if sid.split(":")[0] not in SOURCE_RANK}
    errors = [f"statement-source-not-in-pack: {rs} {sid}" for sid in statements if sid not in ids]
    errors.extend(f"statement-source-unranked: {rs} {sid}" for sid in sorted(unranked))
    return errors, unranked


def _t3_precedence_errors(rs, model, ids, statements, tokens):
    """A resolved row whose sources disagree must record the decision; a decision that RC-3.2 and RC-3.3 would
    leave UNRESOLVED (silent or MIXED winner, same-rank tie, source not in the pack) is an error here."""
    rank = SOURCE_RANK.index
    types = {i.split(":")[0] for i in ids if typed_id_ok(i)}
    errors, unranked = _t3_statement_errors(rs, ids, statements)
    deciding = {sid: m for sid, m in statements.items() if m != "MIXED" and sid in ids and sid not in unranked}
    # r204-F1 (RC-3.3): MIXED never decides, and a lower source cannot resolve a row past a MIXED higher source
    mixed = [rank(sid.split(":")[0]) for sid, m in statements.items() if m == "MIXED" and sid in ids and sid not in unranked]
    top_deciding = min((rank(sid.split(":")[0]) for sid in deciding), default=None)
    if mixed and (top_deciding is None or min(mixed) < top_deciding):
        errors.append(f"precedence-mixed-higher: {rs} a {SOURCE_RANK[min(mixed)]} source says the forms differ by variant, "
                      f"so a lower source or no source cannot resolve the row")
    if len(tokens) > 1:
        errors.append(f"precedence-multiple: {rs}")
    if not tokens:
        if any(m != model for m in deciding.values()):
            errors.append(f"precedence-missing: {rs} a source states a model other than {model} and no precedence token records the decision")
        return errors
    winner, loser, _ = tokens[0]
    if winner not in SOURCE_RANK or loser not in SOURCE_RANK:
        return errors + [f"precedence-type-unknown: {rs} {winner}>{loser}"]
    if rank(winner) >= rank(loser):
        errors.append(f"precedence-order: {rs} {winner} does not outrank {loser}")
    errors.extend(f"precedence-source-not-in-pack: {rs} {name}" for name in (winner, loser) if name not in types)
    won = {sid: m for sid, m in deciding.items() if sid.split(":")[0] == winner}
    if not won:
        return errors + [f"precedence-silent-winner: {rs} {winner} states no model for the condition"]
    if len(set(won.values())) > 1:
        errors.append(f"precedence-same-rank: {rs} {winner} sources disagree")
    elif model not in won.values():
        errors.append(f"precedence-model-differs: {rs} row model {model} but {winner} states {sorted(set(won.values()))}")
    top = min(rank(sid.split(":")[0]) for sid in deciding)
    if rank(winner) != top:
        errors.append(f"precedence-not-highest: {rs} {SOURCE_RANK[top]} states a model and outranks {winner}")
    if not any(m != model for sid, m in deciding.items() if sid.split(":")[0] == loser):
        errors.append(f"precedence-no-disagreement: {rs} {loser} does not state a model other than {model}")
    return errors


def check_inheritance_table(t1_rows, t3_rows):
    errors, t1 = [], {r["rsID"]: r for r in t1_rows}
    for row in t3_rows:
        rs, model = row["rsID"], row["model"]
        base = t1.get(rs)
        if base is None:
            errors.append(f"t3-without-t1: {rs}")
            continue
        if model not in MODELS:
            errors.append(f"model-invalid: {rs} {model!r}")
            continue
        kept = base["decision"] in ("included", "reserve")
        if model in ("UNRESOLVED", "AD"):
            want = "inheritance-unresolved" if model == "UNRESOLVED" else "inheritance-out-of-scope"
            if kept:
                errors.append(f"model-not-keepable: {rs} {model} is {base['decision']}")
            elif base["reason code"] != want:
                errors.append(f"model-reason: {rs} {model} needs code {want}, has {base['reason code']!r}")
            # r204-F6: the tokens of an excluded row are as well formed and consistent as those of a kept row
            ids, statements, tokens = _t3_tokens(row["inheritance sources (typed ids)"], errors, rs)
            if model == "AD":
                errors.extend(_t3_precedence_errors(rs, model, ids, statements, tokens))
            else:
                errors.extend(_t3_statement_errors(rs, ids, statements)[0])
                if tokens:
                    errors.append(f"precedence-on-unresolved: {rs} an unresolved row cannot record a decision")
            continue
        if kept and base["result type"] not in DOC_MODEL_RESULT_TYPES[model]:
            errors.append(f"model-result-type: {rs} {model} cannot carry {base['result type']!r}")
        ids, statements, tokens = _t3_tokens(row["inheritance sources (typed ids)"], errors, rs)
        bad = [i for i in ids if not typed_id_ok(i)]
        errors.extend(f"source-untyped: {rs} {i!r}" for i in bad)
        errors.extend(_t3_precedence_errors(rs, model, ids, statements, tokens))
        if kept and model != "n/a":
            if not any(i.split(":")[0] in HEALTH_SOURCE_TYPES for i in ids if typed_id_ok(i)):
                errors.append(f"source-not-independent: {rs} has no genereviews, medgen, clingen or pmid source")
            one, two = row["one-copy meaning"], row["two-copy meaning"]
            if one in ("", "-") or two in ("", "-"):
                errors.append(f"copy-cell-empty: {rs}")
            if model == "AR" and not _word(one.lower(), "carrier"):
                errors.append(f"ar-one-copy-not-carrier: {rs}")
            if model in ("AD-IP", "SUSC") and (_word(one.lower(), "carrier") or _word(two.lower(), "carrier")):
                errors.append(f"carrier-word-on-{model}: {rs}")
    return _result(errors, len(t3_rows))


def check_health_rows(t1_rows, t2_rows, t3_rows):
    errors, t2 = [], {r["rsID"]: r for r in t2_rows}
    t3 = {r["rsID"]: r for r in t3_rows}
    rows = [r for r in _live(t1_rows, "included", "reserve") if r["category"] == "carrier"]
    for r in rows:
        rs, rt = r["rsID"], r["result type"]
        pair = t2.get(rs)
        if pair is None:
            errors.append(f"health-without-t2: {rs}")
            continue
        if pair["pair condition"] != r["label used in report"]:
            errors.append(f"health-pair-condition-differs: {rs} T2 {pair['pair condition']!r} != T1 {r['label used in report']!r}")
        if pair["pair allele (fwd GRCh37)"] != r["effect allele (fwd, GRCh37)"]:
            errors.append(f"health-pair-allele-differs: {rs} T2 {pair['pair allele (fwd GRCh37)']!r} != T1 {r['effect allele (fwd, GRCh37)']!r}")
        outcome, group, _, errs = evaluate_pair(pair, rt)
        if errs:
            errors.append(f"health-t2-invalid: {rs} {errs[0]}")
        elif outcome != "eligible":
            errors.append(f"health-not-eligible: {rs} computes {outcome}")
        else:
            model = t3.get(rs, {}).get("model")
            if rs not in t3:
                errors.append(f"health-without-t3: {rs}")
            elif not inheritance_ok(model, rt, group):
                errors.append(f"health-inheritance: {rs} ({model}, {rt}, {group}) is not allowed")
    return _result(errors, len(rows))


# --- allele mapping ------------------------------------------------------------------
def _placement_valid(p):
    if not isinstance(p, dict):
        return False
    return all(isinstance(p.get(k), str) and p.get(k) for k in ("chrom", "ref", "alt")) and \
        isinstance(p.get("pos"), int) and re.fullmatch(r"[ACGT]+", p["ref"]) is not None and \
        re.fullmatch(r"[ACGT]+", p["alt"]) is not None


def placement_kind(p):
    ref, alt = p["ref"], p["alt"]
    if len(ref) == 1 and len(alt) == 1:
        return "snv"
    if len(ref) > len(alt) >= 1 and ref.startswith(alt):
        return "deletion"
    if len(alt) > len(ref) >= 1 and alt.startswith(ref):
        return "insertion"
    return "complex"


_NO_WINDOW = object()


def map_placement(rec, dbsnp, window=_NO_WINDOW):
    """(letter, reason): the forward GRCh37 letter of a ClinVar record against the dbSNP placement.

    Called with two arguments it is the base rule: no normalization is performed (docs/panel-curation.md, Allele
    mapping). Called with `window=` (RC-5), the pack's typed reference window record
    {"id": "refseq:<accession>:<start>-<end>", "sequence": ...} or None when the pack holds none, two indel placements
    are normalized (trim, then left-align) before they are compared; the placements then carry the RefSeq `accession`
    of the window, and a missing, unusable or non-covering window gives `no-reference-window` and a canonical
    difference gives `normalization-mismatch`. A SNV is mapped exactly as in the base rule, with or without a window.
    Nothing is fetched."""
    if isinstance(rec, dict) and "chrom" not in rec and rec.get("notation"):
        return "?", "notation-only"
    if not rec or not dbsnp:
        return "?", "no-grch37-placement"
    if not (_placement_valid(rec) and _placement_valid(dbsnp)):
        return "?", "malformed"
    if window is not _NO_WINDOW and not (len(rec["ref"]) == len(rec["alt"]) == 1 or len(dbsnp["ref"]) == len(dbsnp["alt"]) == 1):
        import evidence
        if rec["chrom"] != dbsnp["chrom"]:
            return "?", "position-or-ref-mismatch"
        return evidence.map_indel(evidence.parse_window(window), rec, dbsnp)
    kind = placement_kind(rec)
    if kind == "complex":
        return "?", "complex"
    if kind != placement_kind(dbsnp):
        return "?", "kind-mismatch"
    if (rec["chrom"], rec["pos"], rec["ref"]) != (dbsnp["chrom"], dbsnp["pos"], dbsnp["ref"]):
        return "?", "position-or-ref-mismatch"
    if kind == "snv":
        return rec["alt"], None
    if rec["alt"] != dbsnp["alt"]:
        return "?", "span-mismatch"
    return ("D" if kind == "deletion" else "I"), None


# --- replication (T4) ------------------------------------------------------------------
def trait_matches(reported, label, aliases):
    import evidence
    return evidence.norm_cond(reported) in evidence._condition_variants(label, aliases)


def _parse_p(cell):
    """RC-4.2: exact decimal arithmetic, no binary float. A mantissa of ASCII digits, an optional exponent of at
    most P_EXPONENT_DIGITS_MAX ASCII digits with an optional sign, the whole cell; 0 < p <= 1."""
    if cell == "-":
        return None, "p-missing"
    if not re.fullmatch(r"(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[eE][-+]?[0-9]{1,%d})?" % P_EXPONENT_DIGITS_MAX, cell):
        return None, "p-malformed"
    value = Decimal(cell)
    return (value, None) if 0 < value <= 1 else (None, "p-malformed")


# r204-F4 (RC-0.6, disease C-16): the reserved disease evaluator keeps the float behavior of v0.4.0 (an underflowing
# value is p-malformed; the threshold is compared as a float); the exact parser above serves the existing pairs and
# the two new pairs only.
DISEASE_P_THRESHOLD = 5e-8


def _parse_disease_p(cell):
    if cell == "-":
        return None, "p-missing"
    if not re.fullmatch(r"(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", cell):
        return None, "p-malformed"
    value = float(cell)
    return (value, None) if 0 < value <= 1 else (None, "p-malformed")


def row_kind(row):
    if re.fullmatch(r"GCST\d+", row["study accession"]):
        return "gwas"
    if row["study accession"] == "-" and re.fullmatch(r"\d+", row["PMID"]):
        return "functional"
    return None


def evaluate_replication(rows, effect_allele, label, aliases, pack_ids, *, parse_p=None, threshold=None):
    """Returns (status, groups, per_row_drop_code). One implementation for fixtures and the real file."""
    parse_p = _parse_p if parse_p is None else parse_p
    threshold = P_THRESHOLD if threshold is None else threshold
    drops, info = {}, {}
    for r in rows:
        rid, kind, p, code = r["row id"], row_kind(r), None, None
        if kind is None:
            code = "malformed-row"
        elif not trait_matches(r["trait (reported)"], label, aliases):
            code = "trait-mismatch"
        elif r["effect allele (fwd, GRCh37)"] != effect_allele:
            code = "allele-mismatch"
        elif r["orientation"] != "verified":
            code = "orientation-unverified"
        elif r["orientation source"] not in pack_ids or (kind == "functional" and f"pmid:{r['PMID']}" not in pack_ids):
            code = "evidence-not-in-pack"
        elif r["direction"] not in ("up", "down"):
            code = "direction-missing"
        elif kind == "gwas":
            p, code = parse_p(r["p-value"])
        elif r["p-value"] != "-":
            code = "p-malformed"
        direction_eligible = code is None
        if code is None:
            if not re.fullmatch(r"[a-z0-9-]+", r["cohort id"]) or r["cohort id"] == "unknown":
                code = "cohort-unknown"
            elif r["cohort source"] not in pack_ids:
                code = "evidence-not-in-pack"
        drops[rid] = code
        info[rid] = {"kind": kind, "p": p, "dir": r["direction"], "row": r, "dir_ok": direction_eligible}
    eligible = [rid for rid, c in drops.items() if c is None]
    parent = {rid: rid for rid in eligible}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        parent[find(a)] = find(b)

    for a, b in itertools.combinations(eligible, 2):
        ra, rb = info[a]["row"], info[b]["row"]
        linked = (ra["PMID"] != "-" and ra["PMID"] == rb["PMID"]) or ra["cohort id"] == rb["cohort id"] \
            or b in split_ids(ra["overlap with"]) or a in split_ids(rb["overlap with"])
        if linked:
            union(a, b)
    clusters = {}
    for rid in eligible:
        clusters.setdefault(find(rid), []).append(rid)
    gwas_groups = sorted(sorted(c) for c in clusters.values() if any(info[r]["kind"] == "gwas" for r in c))
    fn_groups = sorted(sorted(c) for c in clusters.values() if all(info[r]["kind"] == "functional" for r in c))
    groups = gwas_groups + (fn_groups[:FN_GROUP_CAP] if gwas_groups else [])
    directions = {i["dir"] for i in info.values() if i["dir_ok"]}
    if {"up", "down"} <= directions:
        status = "conflicting-evidence"
    elif not groups:
        status = "no-counted-evidence"
    elif len(groups) < MIN_GROUPS:
        status = "single-study"
    elif not any(info[r]["kind"] == "gwas" and info[r]["p"] is not None and info[r]["p"] <= threshold
                 for r in eligible):
        status = "not-significant"
    else:
        status = "replicated"
    return status, groups, drops


def replication_exclusion_code(status, drops):
    if status == "replicated":
        return None
    if status in ("conflicting-evidence", "single-study"):
        return status
    if status == "not-significant":
        return "no-independent-confirmation"
    soft = ("orientation-unverified", "cohort-unknown", "evidence-not-in-pack")
    return "evidence-not-in-pack" if any(c in soft for c in drops.values()) else "no-independent-confirmation"


def check_t4_cells(rows):
    errors, ids = [], [r["row id"] for r in rows]
    for rid in sorted({i for i in ids if ids.count(i) > 1}):
        errors.append(f"row-id-duplicate: {rid}")
    for r in rows:
        rid = r["row id"]
        if r["orientation"] not in ("verified", "unverified"):
            errors.append(f"t4-orientation: {rid} {r['orientation']!r}")
        if r["direction"] not in ("up", "down", "-"):
            errors.append(f"t4-direction: {rid} {r['direction']!r}")
        for col in ("orientation source", "cohort source"):
            if r[col] != "-" and not typed_id_ok(r[col]):
                errors.append(f"t4-source: {rid} {col} {r[col]!r}")
        if not (r["cohort id"] == "unknown" or re.fullmatch(r"[a-z0-9-]+", r["cohort id"])):
            errors.append(f"t4-cohort: {rid} {r['cohort id']!r}")
        for o in split_ids(r["overlap with"]):
            if o not in ids:
                errors.append(f"t4-overlap: {rid} names unknown row {o!r}")
        if not (r["counted"] == "yes" or re.fullmatch(r"no:[a-z-]+", r["counted"])):
            errors.append(f"t4-counted: {rid} {r['counted']!r}")
    return errors


def t5_pack_index(t5_rows):
    """rsID -> the typed ids of its T5 pack file index cell (every id, whatever its kind)."""
    return {r["rsID"]: set(split_ids(r["pack file index id"])) for r in t5_rows}


def _t6_subject_pack(markers, subject, pack_ids, pack_index):
    """The pack ids a T6 row of `subject` may cite. Without an index, the global set (v0.4.0 callers); with one, only
    the T5 pack file index cells of the subject's own markers (DP-13: every typed id is in the cell of its rsID or gene)."""
    if pack_index is None:
        return pack_ids
    pack = set(pack_index.get(subject, ()))
    for m in markers:
        pack |= pack_index.get(m["rsID"], set())
    return pack


def _t6_passes(base, rows, aliases, pack_ids, pack_index=None):
    """True when the T6 rows of a T1 trait row meet the non-GWAS trait bar (RC-6.2)."""
    if not rows:
        return False
    pack_ids = _t6_subject_pack([base], base["rsID"], pack_ids, pack_index)
    return evaluate_t6("trait", rows, base["label used in report"], base["effect allele (fwd, GRCh37)"], aliases, pack_ids,
                       orientation_ok="strand-ambiguous" not in base["build/strand"])[0] == "passed"


def check_trait_table(t1_rows, t4_rows, aliases, pack_ids, t6_rows=None, pack_index=None):
    """The trait bar: GWAS replication (T4) or, as a second way and never a mix of the two, the non-GWAS bar over the
    optional T6 rows (RC-6). Without T6 rows the result is the one of v0.4.0."""
    errors, t1 = [], {r["rsID"]: r for r in t1_rows}
    t6_by = {}
    for r in t6_rows or []:
        t6_by.setdefault(r["rsID or gene"], []).append(r)
    errors += check_t4_cells(t4_rows)
    by_rs = {}
    for r in t4_rows:
        by_rs.setdefault(r["rsID"], []).append(r)
    for rs in by_rs:
        if rs not in t1:
            errors.append(f"t4-without-t1: {rs}")
    live = [r for r in _live(t1_rows, "included", "reserve") if r["result type"] == "trait"]
    for base in t1_rows:
        rows = by_rs.get(base["rsID"], [])
        if not rows or base["result type"] == "disease_association":
            continue  # disease rows: check_disease_table recomputes `counted` with the stricter rules
        status, _, drops = evaluate_replication(rows, base["effect allele (fwd, GRCh37)"],
                                                base["label used in report"], aliases, pack_ids)
        for r in rows:
            want = "yes" if drops[r["row id"]] is None else f"no:{drops[r['row id']]}"
            if r["counted"] != want:
                errors.append(f"t4-counted-claim: {r['row id']} claims {r['counted']!r}, computed {want!r}")
        if base in live and status != "replicated" and not _t6_passes(base, t6_by.get(base["rsID"]), aliases, pack_ids, pack_index):
            errors.append(f"trait-not-replicated: {base['rsID']} is {status}")
    for base in live:
        if not by_rs.get(base["rsID"]):
            if not t6_by.get(base["rsID"]):
                errors.append(f"trait-without-t4: {base['rsID']} has no evidence rows")
            elif not _t6_passes(base, t6_by[base["rsID"]], aliases, pack_ids, pack_index):
                errors.append(f"trait-not-replicated: {base['rsID']} does not meet the non-GWAS bar")
    return _result(errors, len(t4_rows) + len(t6_rows or []) + len(live))


# --- T6: typed evidence rows and the non-GWAS route (RC-6; docs/rule-changes.md; DP-13) ---------------------------
T6_HEADER = ["row id", "rsID or gene", "category", "kind", "source id", "source kind", "level", "design", "statement",
             "population scope", "retrieved", "phenotype (reported)", "effect allele (fwd, GRCh37)", "orientation",
             "orientation source", "direction", "cohort id", "overlap with"]
T6_CATEGORIES = ("prompt", "pgx", "trait")
T6_KINDS = {"prompt": ("test", "deeper"), "pgx": ("drug",), "trait": ("-",)}
T6_SOURCE_KINDS = ("clinvar", "pharmgkb", "cpic", "guideline", "functional")
_T6_ID_RES = {"clinvar": r"clinvar:(?:vcv:\d+|rcv:RCV\d+)", "pharmgkb": r"pharmgkb:[A-Za-z0-9]+",
              "cpic": r"cpic:[a-z0-9]+-[a-z][a-z-]*", "guideline": r"guideline:[a-z][a-z0-9-]{2,60}",
              "functional": r"pmid:\d+"}
T6_LEVELS = {"cpic": ("A", "B", "C", "D"), "pharmgkb": ("1A", "1B", "2A", "2B", "3", "4")}  # every other kind: `-`
T6_CPIC_BAR = ("A", "B")  # DP-9, PGX-3: the exact level strings A and B
T6_PHARMGKB_BAR = ("1A", "1B")  # RC-6.2: a PharmGKB clinical annotation of level 1A or 1B
T6_DESIGNS = ("clinical-study", "functional-readout", "candidate-gene", "ld-proxy", "eqtl", "expression-only", "-")
T6_COUNTING_DESIGNS = ("clinical-study", "functional-readout")  # RC-6.3: nothing else counts
# RC-6.3: no p-value on a non-GWAS row; matched on the NFKC form of the statement (fullwidth letters and signs)
# and with the Unicode comparison signs that NFKC keeps (r212 F5)
_T6_P_VALUE_RE = re.compile(r"(?i)p-value|\bp\s*value|\bp\s*[<>=\u2264\u2265\u2260\u2266\u2267\u226e\u226f]")


def t6_rows(text):
    return find_table(parse_tables(text), T6_HEADER)["rows"]


def _t6_typed_ok(value):
    return typed_id_ok(value) or any(re.fullmatch(rx, value or "") for rx in _T6_ID_RES.values())


def check_t6_cells(rows, pack_ids=None):
    errors, ids = [], [r["row id"] for r in rows]
    for rid in sorted({i for i in ids if ids.count(i) > 1}):
        errors.append(f"row-id-duplicate: {rid}")
    for r in rows:
        rid, skind, category = r["row id"], r["source kind"], r["category"]
        if category not in T6_CATEGORIES:
            errors.append(f"t6-category: {rid} {category!r}")
        elif r["kind"] not in T6_KINDS[category]:
            errors.append(f"t6-kind: {rid} {r['kind']!r} for {category}")
        if skind not in T6_SOURCE_KINDS:
            errors.append(f"t6-source-kind: {rid} {skind!r}")
        elif not re.fullmatch(_T6_ID_RES[skind], r["source id"]):
            errors.append(f"t6-source-id: {rid} {r['source id']!r} is not a {skind} id")
        want = T6_LEVELS.get(skind)
        if (r["level"] not in want) if want else (r["level"] != "-"):
            errors.append(f"t6-level: {rid} {r['level']!r} for {skind}")
        if r["design"] not in T6_DESIGNS:
            errors.append(f"t6-design: {rid} {r['design']!r}")
        if not r["statement"].strip() or r["statement"] == "-":
            errors.append(f"t6-statement: {rid} is empty")
        elif _T6_P_VALUE_RE.search(unicodedata.normalize("NFKC", r["statement"])):
            errors.append(f"t6-p-value: {rid} carries a p-value; a non-GWAS row has none")
        if not r["population scope"].strip() or r["population scope"] == "-":
            errors.append(f"t6-population: {rid} names no population")
        if not date_ok(r["retrieved"]):
            errors.append(f"t6-retrieved: {rid} {r['retrieved']!r}")
        if r["orientation"] not in ("verified", "unverified", "-"):
            errors.append(f"t6-orientation: {rid} {r['orientation']!r}")
        if r["orientation source"] != "-" and not _t6_typed_ok(r["orientation source"]):
            errors.append(f"t6-source: {rid} orientation source {r['orientation source']!r}")
        if r["direction"] not in ("up", "down", "-"):
            errors.append(f"t6-direction: {rid} {r['direction']!r}")
        if not (r["cohort id"] in ("-", "unknown") or re.fullmatch(r"[a-z0-9-]+", r["cohort id"])):
            errors.append(f"t6-cohort: {rid} {r['cohort id']!r}")
        if not re.fullmatch(r"rs\d+|[A-Z][A-Z0-9-]{0,19}", r["rsID or gene"]):
            errors.append(f"t6-subject: {rid} {r['rsID or gene']!r}")
        for o in split_ids(r["overlap with"]):
            if o not in ids:
                errors.append(f"t6-overlap: {rid} names unknown row {o!r}")
        if pack_ids is not None:
            for col in ("source id", "orientation source"):
                if r[col] != "-" and r[col] not in pack_ids:
                    errors.append(f"t6-not-in-pack: {rid} {col} {r[col]!r}")
    return errors


def evaluate_t6(category, rows, label, effect_allele, aliases, pack_ids, *, orientation_ok=True):
    """Returns (status, groups, per_row_drop_code) for the T6 rows of one entry (RC-6.2).

    `prompt`: a `guideline` row of kind `test` or `deeper` counts (DP-9); `pgx`: a `cpic` row of kind `drug` and level
    A or B counts (PGX-3, Q-9; the gene-drug pair is bound to the entry's gene in `check_t6_table`). Nothing else counts
    for either (a guideline never passes a pgx entry, CPIC alone never passes a prompt; `pharmgkb`, `clinvar` and
    `functional` rows are context), and a row with a proxy, eQTL or other non-counting design never counts. Status is
    `passed`, `no-guideline` or `cpic-level-below-bar`. `trait`: a `functional`
    row (a published study of the exact phenotype) or a `pharmgkb` row of level 1A or 1B counts, with a counting design,
    the entry's effect allele, verified orientation (and `orientation_ok`, false for an unresolved palindromic marker),
    its sources in the pack, a direction and a known cohort; independent groups come from the cluster rule of T4 (same
    source id, same cohort id or a declared overlap). Status is `passed` (two or more groups, at least one a published
    study), `single-study`, `no-published-study`, `conflicting-evidence` or `no-counted-evidence`. A GWAS row is never
    a T6 row, so the two routes are never added together."""
    drops = {}
    for r in rows:
        rid, skind, code = r["row id"], r["source kind"], None
        if r["category"] != category or skind not in T6_SOURCE_KINDS \
                or not re.fullmatch(_T6_ID_RES[skind], r["source id"]):
            code = "malformed-row"
        elif category in ("prompt", "pgx"):
            if r["design"] not in ("-",) + T6_COUNTING_DESIGNS:
                code = "design-not-counted"  # RC-6.3: a proxy or an eQTL design never counts
            elif category == "pgx" and r["kind"] == "drug" and skind == "cpic":
                code = None if r["level"] in T6_CPIC_BAR else "cpic-level-below-bar"  # PGX-3, Q-9: CPIC A or B alone
            elif category == "prompt" and r["kind"] in ("test", "deeper") and skind == "guideline":
                code = None  # DP-9: a test or deeper prompt rests on a named guideline
            else:
                code = "context-only"
            if code is None and r["source id"] not in pack_ids:
                code = "evidence-not-in-pack"
        elif skind not in ("functional", "pharmgkb"):
            code = "context-only"
        elif r["design"] not in T6_COUNTING_DESIGNS:
            code = "design-not-counted"
        elif skind == "pharmgkb" and r["level"] not in T6_PHARMGKB_BAR:
            code = "level-below-bar"
        elif not trait_matches(r["phenotype (reported)"], label, aliases):
            code = "trait-mismatch"
        elif r["effect allele (fwd, GRCh37)"] != effect_allele:
            code = "allele-mismatch"
        elif r["orientation"] != "verified" or not orientation_ok:
            code = "orientation-unverified"
        elif r["source id"] not in pack_ids or r["orientation source"] not in pack_ids:
            code = "evidence-not-in-pack"
        elif r["direction"] not in ("up", "down"):
            code = "direction-missing"
        elif not re.fullmatch(r"[a-z0-9-]+", r["cohort id"]) or r["cohort id"] == "unknown":
            code = "cohort-unknown"
        drops[rid] = code
    eligible = [r for r in rows if drops[r["row id"]] is None]
    if category in ("prompt", "pgx"):
        if eligible:
            return "passed", sorted(r["row id"] for r in eligible), drops
        below = "cpic-level-below-bar" in drops.values()
        return ("cpic-level-below-bar" if below else "no-guideline"), [], drops
    parent = {r["row id"]: r["row id"] for r in eligible}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for a, b in itertools.combinations(eligible, 2):
        linked = a["source id"] == b["source id"] or a["cohort id"] == b["cohort id"] \
            or b["row id"] in split_ids(a["overlap with"]) or a["row id"] in split_ids(b["overlap with"])
        if linked:
            parent[find(a["row id"])] = find(b["row id"])
    clusters = {}
    for r in eligible:
        clusters.setdefault(find(r["row id"]), []).append(r["row id"])
    groups = sorted(sorted(c) for c in clusters.values())
    kinds = {r["row id"]: r["source kind"] for r in eligible}
    if {r["direction"] for r in eligible} >= {"up", "down"}:
        status = "conflicting-evidence"
    elif not groups:
        status = "no-counted-evidence"
    elif len(groups) < MIN_GROUPS:
        status = "single-study"
    elif not any(kinds[i] == "functional" for g in groups for i in g):
        status = "no-published-study"
    else:
        status = "passed"
    return status, groups, drops


def check_t6_table(t1_rows, t6_rows, entries, aliases, pack_ids, pack_index=None):
    """The T6 table against T1 and the release entries: cells, the bar of each live entry, and the route fields
    (`route`, `non_gwas_groups`) of a trait entry agreeing with the checker's own group count. A live `prompt` or `pgx`
    entry needs T6 evidence of its own (DP-13); a trait entry needs it only when it names the non-GWAS route, since a
    trait also qualifies through T4 (`check_trait_table`). With `pack_index` (rsID -> T5 pack file index ids) every
    typed id must be in the cell of the subject's own marker; without it the global set `pack_ids` is used."""
    errors = check_t6_cells(t6_rows, pack_ids if pack_index is None else None)
    by_subject = {}
    for r in t6_rows:
        by_subject.setdefault(r["rsID or gene"], []).append(r)
    t1 = {}
    for r in t1_rows:
        t1.setdefault(r["rsID"], r)
        t1.setdefault(r["gene"], r)
    entry_of = {e.get("rsid") or e.get("gene"): e for e in entries}
    for subject, rows in sorted(by_subject.items()):
        base = t1.get(subject)
        if base is None:
            errors.append(f"t6-without-t1: {subject}")
            continue
        category = base["category"]
        if category not in T6_CATEGORIES or {r["category"] for r in rows} != {category}:
            errors.append(f"t6-category-mismatch: {subject} T1 category {category!r}")
            continue
        subject_pack = _t6_subject_pack([m for m in t1_rows if subject in (m["rsID"], m["gene"])], subject, pack_ids,
                                        pack_index)
        if pack_index is not None:
            for r in rows:
                for col in ("source id", "orientation source"):
                    if r[col] != "-" and r[col] not in subject_pack:
                        errors.append(f"t6-not-in-pack: {r['row id']} {col} {r[col]!r} is not in the pack index of {subject}")
        if category == "pgx":  # PGX-3: the CPIC pair names the entry's own gene; a pair of another gene never counts
            own = []
            for r in rows:
                if r["source kind"] == "cpic" and r["source id"].partition(":")[2].partition("-")[0] != base["gene"].lower():
                    errors.append(f"t6-pair-gene: {r['row id']} {r['source id']!r} is not a pair of the gene {base['gene']}")
                else:
                    own.append(r)
            rows = own
        status, groups, _ = evaluate_t6(category, rows, base["label used in report"], base["effect allele (fwd, GRCh37)"],
                                        aliases, subject_pack, orientation_ok="strand-ambiguous" not in base["build/strand"])
        entry = entry_of.get(subject)
        requires_t6 = category != "trait" or (entry is not None and entry.get("route") == "non_gwas")
        if base["decision"] in ("included", "reserve") and requires_t6 and status != "passed":
            errors.append(f"{category}-not-passed: {subject} is {status}")
        if category == "trait" and entry is not None and status == "passed":
            if entry.get("route") is None:
                errors.append(f"route-missing: {subject} has passing T6 rows but its entry names no route")
            elif entry["route"] == "non_gwas" and entry.get("non_gwas_groups") != len(groups):
                errors.append(f"groups-mismatch: {subject} entry {entry.get('non_gwas_groups')!r}, checker {len(groups)}")
    for base in _live(t1_rows, "included", "reserve"):
        if base["category"] in ("prompt", "pgx") and not (by_subject.get(base["rsID"]) or by_subject.get(base["gene"])):
            errors.append(f"t6-missing: {base['rsID']} ({base['category']}) has no T6 evidence row of its own")
    return errors


# --- document-level checks ------------------------------------------------------------------
def check_header_exact(tables, header):
    try:
        find_table(tables, header)
    except TableError as exc:
        return [f"header: {exc}"]
    return []


def check_status_line(text, n_rows):
    lines = [ln for ln in text.splitlines() if ln.startswith("Status:")]
    if len(lines) != 1:
        return [f"status: expected exactly one Status line, found {len(lines)}"]
    line = lines[0]
    if n_rows == 0:
        return [] if line == "Status: method-only" else [f"status: zero rows but {line!r}"]
    m = re.fullmatch(r"Status: curated, (\d+) rows", line)
    if not m:
        return [f"status: {n_rows} rows but {line!r}"]
    return [] if int(m.group(1)) == n_rows else [f"status: line says {m.group(1)} rows, table has {n_rows}"]


def check_rule_paragraph(text, title, words):
    body = section_body(text, title)
    if body is None:
        return [f"rule: heading {title!r} missing"]
    return [f"rule: {title!r} lacks the word {w!r}" for w in words if not _word(body, w)]


def check_reason_code_list(text):
    body = section_body(text, "Reason codes")
    if body is None:
        return ["reason-codes: heading 'Reason codes' missing"]
    listed = set(re.findall(r"`([a-z0-9-]+)`", body)) - set(RETIRED_REASON_CODES)
    errors = [f"reason-codes: doc lacks {c!r}" for c in REASON_CODES if c not in listed]
    errors += [f"reason-codes: doc lists unknown {c!r}" for c in sorted(listed - set(REASON_CODES))]
    for line in body.splitlines():
        for old in RETIRED_REASON_CODES:
            if old in line and "retired" not in line.lower():
                errors.append(f"reason-codes: retired code {old!r} is not marked retired")
    return errors


def check_unknown_provisional_disclosed(t1_rows, text):
    if not any(r["assayability_status"] == "unknown-provisional" for r in t1_rows):
        return []
    body = section_body(text, "Limitations")
    if body is None:
        return ["disclosure: Limitations section missing"]
    return [f"disclosure: Limitations lacks {p!r}" for p in ("array presence", "not verified", "aggregate coverage")
            if p not in body]


def check_provenance_block(text, n_rows):
    if n_rows == 0:
        return []
    body = section_body(text, "Provenance block")
    if body is None:
        return ["provenance-block: section missing"]
    errors = []
    if "PLACEHOLDER" in body:
        errors.append("provenance-block: placeholders remain")
    if not re.search(r"\b[0-9a-f]{64}\b", body):
        errors.append("provenance-block: no sha256 value")
    if not re.search(r"\b\d{4}-\d{2}-\d{2}\b", body):
        errors.append("provenance-block: no ISO date")
    return errors


_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def check_wording_generic(text):
    import guard
    errors = [f"wording: line {line} looks like {name}" for line, name in guard.scan_text_for_secrets(text)]
    if _EMAIL_RE.search(text):
        errors.append("wording: contains an email address")
    plain, hashed = guard.load_denylist(ROOT)
    errors += [f"wording: line {line} has an owner-specific term"
               for line, _ in guard.scan_text_for_denylist(text, plain, hashed)]
    return errors


# Independent literal oracle for the supporting-group table (15 non-conflicting group sets).
# Each key is a group set; the value is (carrier_status S, risk_association S); None = undefined.
ORACLE_NONCONFLICT = {
    frozenset({"P"}): ("P", "P"), frozenset({"P", "RF"}): ("P", "P"),
    frozenset({"P", "AP"}): ("P", "P"), frozenset({"P", "RF", "AP"}): ("P", "P"),
    frozenset({"RF"}): (None, "RF"), frozenset({"RF", "AP"}): (None, "RF"),
    frozenset({"AP"}): (None, None),
    frozenset({"B"}): (None, None), frozenset({"B", "AP"}): (None, None),
    frozenset({"U"}): (None, None), frozenset({"U", "AP"}): (None, None),
    frozenset({"B", "RF"}): (None, "RF"), frozenset({"B", "RF", "AP"}): (None, "RF"),
    frozenset({"U", "RF"}): (None, "RF"), frozenset({"U", "RF", "AP"}): (None, "RF"),
}


def check_required_headings(text):
    titles = {t for _, t, _ in sections(text)}
    return [f"headings: {h!r} missing" for h in DOC_REQUIRED_HEADINGS if h not in titles]


# Full-clause pins for rules whose polarity matters. Phrases are compared after
# collapsing whitespace (the document wraps lines) and ignoring case.
REPORT_SAFETY_PRESENT = (
    "the entry can be reported without implying a diagnosis or an absolute risk, "
    "and its only honest wording is not a recommendation",
)
REPORT_SAFETY_ABSENT = ("cannot be reported", "can not be reported", "wording is a recommendation")
FUNCTIONAL_RULE_PRESENT = ("only when at least one gwas group is present",)
PAIR_CONDITION_RULE_PRESENT = (
    "the t2 `pair condition` cell must equal the t1 `label used in report` exactly",
)
EVIDENCE_NOT_IN_PACK_PRESENT = (
    "the code `evidence-not-in-pack` applies only when the status is `no-counted-evidence`",
)
TARGETS_KEYS_RULE_PRESENT = (
    "an entry has exactly these keys",
    "the evidence tier is derived by the build and never written in the targets file",
    "placement fields come from the dbsnp map supplied at build time",
)
CURATOR_JUDGMENTS_PRESENT = (
    "are curator judgments that no checker derives",
    "the t1 `rationale` cell states the basis for each",
    "the data review reassesses all three independently for every row",
    "an ancestry exception cites an owner decision id in the `limitations` cell",
)


def _flat(text):
    return " ".join(text.split()).lower()


def check_doc_clause(text, title, present, absent=()):
    """Errors unless section `title` holds every phrase in `present`; a phrase in `absent`
    is an error anywhere in the whole document (title None checks only `absent`)."""
    errors = []
    if title is not None:
        body = section_body(text, title)
        if body is None:
            return [f"clause: heading {title!r} missing"]
        flat = _flat(body)
        errors += [f"clause: {title!r} lacks {p!r}" for p in present if p.lower() not in flat]
    whole = _flat(text)
    errors += [f"clause: document contains {a!r}" for a in absent if a.lower() in whole]
    return errors


def check_row_matches_entries(t1_rows, entries):
    by_id, errors = {e.get("rsid"): e for e in entries}, []
    rows = _live(t1_rows, "included")
    for r in rows:
        e = by_id.get(r["rsID"])
        if e is None:
            continue
        for cell, key in (
                ("result type", "result_type"),
                ("category", "category"),
                ("effect allele (fwd, GRCh37)", "effect_allele"),
                ("label used in report", "condition"),
                ("gene", "gene"),
        ):
            if r[cell] != e.get(key):
                errors.append(f"row-field-differs: {r['rsID']} {cell} {r[cell]!r} != targets {e.get(key)!r}")
    return _result(errors, len(rows))


# =============================================================================
# Invented fixtures (rsIDs rs9000001.., VariationIDs 9001001..; nothing real).
# =============================================================================
def _t1(**kw):
    base = {
        "rsID": "rs9000001", "gene": "GENEA", "chrom (GRCh37)": "1",
        "label used in report": "Example trait", "result type": "trait", "category": "trait",
        "effect allele (fwd, GRCh37)": "A",
        "direction/meaning": "more copies of the effect allele, higher level",
        "build/strand": "GRCh37/forward", "assayability_status": "unknown-provisional",
        "assayability_source": "-", "sources (typed ids)": "dbsnp:rs9000001;gwas:GCST9003001",
        "retrieved (UTC date)": "2026-01-31", "rationale": "invented rationale",
        "limitations": "invented limitation", "decision": "included", "reason code": "-",
    }
    for k, v in kw.items():
        base[SHORT[k]] = v
    return base


def _t2(rs, allele, considered, ids, sig, stars, outcome, resolution="-", cond="Example condition one"):
    return {"rsID": rs, "pair allele (fwd GRCh37)": allele, "pair condition": cond,
            "matched record ids": ids, "matched significance": sig,
            "matched review status": "free text", "stars": stars, "considered records": considered,
            "resolution": resolution, "pair outcome": outcome}


def _t3(rs, model, one, two, sources):
    return {"rsID": rs, "model": model, "one-copy meaning": one, "two-copy meaning": two,
            "inheritance sources (typed ids)": sources}


def _t4(rid, acc, pmid, allele, orient, osrc, direction, p, cohort, csrc, overlap="-",
        counted="yes", rs="rs9000001", trait="Example trait"):
    return {"rsID": rs, "row id": rid, "study accession": acc, "PMID": pmid, "trait (reported)": trait,
            "effect allele (fwd, GRCh37)": allele, "orientation": orient, "orientation source": osrc,
            "direction": direction, "p-value": p, "sample ancestry": "invented", "sample size": "1000",
            "cohort id": cohort, "cohort source": csrc, "overlap with": overlap, "counted": counted}


def _t5(rs, ids, index):
    return {"rsID": rs, "ClinVar VariationIDs in pack (all assemblies)": ids, "pack file index id": index}


def _gwas(rid, n, cohort, p, allele="A", direction="up", rs="rs9000001", trait="Example trait", **kw):
    return _t4(rid, f"GCST{n}", n, allele, kw.pop("orient", "verified"), kw.pop("osrc", f"pmid:{n}"),
               direction, p, cohort, kw.pop("csrc", f"gwas:GCST{n}"), rs=rs, trait=trait, **kw)


def _pack_ids(t4_rows):
    ids = set()
    for r in t4_rows:
        ids.update(i for i in (r["orientation source"], r["cohort source"], f"pmid:{r['PMID']}") if i != "-")
    return ids


def good_world():
    t4 = [_gwas("r1a", "9003001", "cohort-a", "3e-9"), _gwas("r1b", "9003002", "cohort-b", "1e-6"),
          _gwas("r4a", "9003011", "cohort-c", "2e-9", allele="C", rs="rs9000004", trait="Example trait two"),
          _gwas("r4b", "9003012", "cohort-d", "1e-7", allele="C", rs="rs9000004", trait="Example trait two")]
    return {
        "header": {"genome_build": "GRCh37", "strand": "forward"},
        "t1": [
            _t1(),
            _t1(rsid="rs9000002", gene="GENEB", chrom="7", label="Example condition one", rt="carrier_status",
                cat="carrier", allele="G", src="dbsnp:rs9000002;clinvar:vcv:9001001;genereviews:NBK900001"),
            _t1(rsid="rs9000003", gene="GENEC", chrom="22", label="Example condition two", rt="risk_association",
                cat="carrier", allele="D", src="dbsnp:rs9000003;clinvar:vcv:9001101;pmid:9004001"),
            _t1(rsid="rs9000004", chrom="5", label="Example trait two", allele="C", dec="reserve",
                src="dbsnp:rs9000004;gwas:GCST9003011"),
            _t1(rsid="rs9000005", chrom="X", label="Example condition three", rt="carrier_status", cat="carrier",
                allele="-", bs="-", src="-", date="-", dec="excluded", code="non-autosomal-out-of-scope"),
        ],
        "entries": [
            {"rsid": "rs9000001", "gene": "GENEA", "condition": "Example trait",
             "assayability": "snp", "effect_allele": "A", "category": "trait", "result_type": "trait"},
            {"rsid": "rs9000002", "gene": "GENEB", "condition": "Example condition one",
             "assayability": "snp", "effect_allele": "G", "category": "carrier", "result_type": "carrier_status"},
            {"rsid": "rs9000003", "gene": "GENEC", "condition": "Example condition two",
             "assayability": "indel", "effect_allele": "D", "category": "carrier", "result_type": "risk_association"},
        ],
        "t2": [
            _t2("rs9000002", "G", "9001001=G/match/P/2;9001002=A/other-allele/B/1", "9001001", "P", "2", "eligible"),
            _t2("rs9000003", "D", "9001101=D/match/RF/2", "9001101", "RF", "2", "eligible",
                cond="Example condition two"),
        ],
        "t3": [
            _t3("rs9000002", "AR", "one copy: carrier of the invented condition", "two copies: invented wording",
                "genereviews:NBK900001"),
            _t3("rs9000003", "AD-IP", "one copy: increased association", "two copies: further increased association",
                "pmid:9004001"),
        ],
        "t4": t4,
        "t5": [_t5("rs9000002", "9001001;9001002", "manifest:idx-1"), _t5("rs9000003", "9001101", "manifest:idx-1")],
        "aliases": {},
        "pack_ids": _pack_ids(t4),
    }


def _row(w, rs):
    return next(r for r in w["t1"] if r["rsID"] == rs)


def _clean(res, label):
    _require(f"{label}: unexpected errors {list(res)}", not res)


def _has(res, code, label):
    _require(f"{label}: expected an error containing {code!r}, got {list(res)}", any(code in e for e in res))


def _syn(attempt, name, check, rejects):
    """Register R1B.syn_<name>_accepts and one R1B.syn_<name>_rejects_<defect> per defect."""
    def accepts():
        res = check(good_world())
        _clean(res, name)
        _require(f"{name}: accepting fixture checked {res.rows_checked} rows", res.rows_checked >= 1)
        return True
    attempt(f"R1B.syn_{name}_accepts", accepts)
    for defect, mutate, code in rejects:
        def rejecting(mutate=mutate, code=code, defect=defect):
            w = good_world()
            mutate(w)
            _has(check(w), code, f"{name}/{defect}")
            return True
        attempt(f"R1B.syn_{name}_rejects_{defect}", rejecting)


def _set_row(rs, **kw):
    def mutate(w):
        _row(w, rs).update({SHORT[k]: v for k, v in kw.items()})
    return mutate


def _set_entry(rs, **kw):
    def mutate(w):
        next(e for e in w["entries"] if e["rsid"] == rs).update(kw)
    return mutate


def _both(*mutators):
    def mutate(w):
        for m in mutators:
            m(w)
    return mutate


# =============================================================================
# Invariant checkers on invented fixtures (r41 section 4.2).
# =============================================================================
def _run_invariants(attempt):
    _syn(attempt, "bijection", lambda w: check_bijection(w["t1"], w["entries"]), [
        ("entry_without_row", lambda w: w["t1"].remove(_row(w, "rs9000001")), "entry-without-row"),
        ("row_without_entry", lambda w: w["entries"].pop(0), "row-without-entry"),
        ("same_count_different_ids", _set_entry("rs9000001", rsid="rs9000099"), "entry-without-row"),
    ])
    _syn(attempt, "unique_rsids", lambda w: check_unique_rsids(w["t1"], w["entries"]), [
        ("duplicate_in_t1", lambda w: w["t1"].append(dict(_row(w, "rs9000004"))), "duplicate-rsid"),
        ("duplicate_in_targets", lambda w: w["entries"].append(dict(w["entries"][0])), "duplicate-rsid"),
        ("included_and_excluded", lambda w: w["t1"].append(_t1(dec="excluded", code="single-study")),
         "duplicate-rsid"),
    ])
    _syn(attempt, "decisions", lambda w: check_decisions(w["t1"]), [
        ("excluded_without_reason", _set_row("rs9000005", code="-"), "reason-missing"),
        ("excluded_unknown_code", _set_row("rs9000005", code="made-up-code"), "reason-unknown"),
        ("included_with_code", _set_row("rs9000001", code="single-study"), "reason-on-kept-row"),
        ("decision_outside_vocabulary", _set_row("rs9000001", dec="maybe"), "decision-invalid"),
        ("retired_x_linked_code", _set_row("rs9000005", code="x-linked-out-of-scope"), "reason-retired"),
    ])
    _syn(attempt, "provenance", lambda w: check_provenance(w["t1"]), [
        ("date_month_13", _set_row("rs9000001", date="2026-13-01"), "date-invalid"),
        ("date_slashes", _set_row("rs9000001", date="31/01/2026"), "date-invalid"),
        ("date_empty", _set_row("rs9000001", date=""), "date-invalid"),
        ("id_without_type", _set_row("rs9000001", src="rs9000001"), "typed-id-invalid"),
        ("id_unknown_type", _set_row("rs9000001", src="foo:123"), "typed-id-invalid"),
        ("no_id", _set_row("rs9000001", src="-"), "sources-missing"),
        ("reserve_undated", _set_row("rs9000004", date="-"), "date-invalid"),
    ])
    _syn(attempt, "reserves_not_in_targets", lambda w: check_reserves_not_in_targets(w["t1"], w["entries"]), [
        ("reserve_in_targets", lambda w: w["entries"].append(
            {"rsid": "rs9000004", "assayability": "snp", "effect_allele": "C", "category": "trait",
             "result_type": "trait"}), "reserve-in-targets"),
    ])
    _syn(attempt, "effect_alleles", lambda w: check_effect_alleles(w["t1"], w["entries"]), [
        ("snp_with_indel_letter", _both(_set_entry("rs9000001", effect_allele="D"), _set_row("rs9000001", allele="D")),
         "allele-invalid"),
        ("indel_with_snp_letter", _both(_set_entry("rs9000003", effect_allele="A"), _set_row("rs9000003", allele="A")),
         "allele-invalid"),
        ("letter_n", _both(_set_entry("rs9000001", effect_allele="N"), _set_row("rs9000001", allele="N")),
         "allele-invalid"),
        ("two_letters", _both(_set_entry("rs9000001", effect_allele="AG"), _set_row("rs9000001", allele="AG")),
         "allele-invalid"),
        ("empty", _both(_set_entry("rs9000001", effect_allele=""), _set_row("rs9000001", allele="")),
         "allele-invalid"),
        ("t1_differs_from_targets", _set_row("rs9000002", allele="C"), "allele-differs"),
        ("reserve_bad_letter", _set_row("rs9000004", allele="N"), "allele-invalid"),
    ])
    _syn(attempt, "build", lambda w: check_build(w["header"], w["t1"]), [
        ("header_grch38", lambda w: w["header"].update(genome_build="GRCh38"), "build-header"),
        ("header_reverse_strand", lambda w: w["header"].update(strand="reverse"), "strand-header"),
        ("row_grch38", _set_row("rs9000001", bs="GRCh38/forward"), "build-cell"),
        ("header_key_missing", lambda w: w["header"].pop("genome_build"), "build-header"),
        ("strand_key_missing", lambda w: w["header"].pop("strand"), "strand-header"),
    ])
    _syn(attempt, "strand", lambda w: check_strand(w["t1"], w["entries"]), [
        ("included_flagged", _set_row("rs9000001", bs="GRCh37/forward;strand-ambiguous"), "ambiguous-kept"),
        ("reserve_flagged", _set_row("rs9000004", bs="GRCh37/forward;strand-ambiguous"), "ambiguous-kept"),
        ("excluded_flag_without_palindromic", _set_row("rs9000005", bs="GRCh37/forward;strand-ambiguous"),
         "ambiguous-code"),
        ("entry_strand_ambiguous", _set_entry("rs9000001", strand="ambiguous"), "entry-strand"),
    ])

    def strand_excluded_palindromic_ok():
        w = good_world()
        _set_row("rs9000005", bs="GRCh37/forward;strand-ambiguous", code="palindromic")(w)
        _clean(check_strand(w["t1"], w["entries"]), "strand/excluded-palindromic")
        return True
    attempt("R1B.syn_strand_accepts_excluded_palindromic_flag", strand_excluded_palindromic_ok)

    _syn(attempt, "chromosomes", lambda w: check_chromosomes(w["t1"], w["entries"]), [
        ("reserve_on_mt", _set_row("rs9000004", chrom="MT"), "non-autosomal-kept"),
        ("malformed_token", _set_row("rs9000001", chrom="chr1"), "chrom-malformed"),
        ("entry_on_x", _set_entry("rs9000001", chromosome="X"), "entry-chrom-not-autosomal"),
    ])
    _syn(attempt, "pairs", lambda w: check_pairs(w["entries"]), [
        ("trait_with_carrier_status", _set_entry("rs9000001", result_type="carrier_status"), "pair-invalid"),
        ("carrier_with_trait", _set_entry("rs9000002", result_type="trait"), "pair-invalid"),
    ])
    _syn(attempt, "unresolved_markers", lambda w: check_no_unresolved_markers(w["t1"], w["entries"]), [
        ("marker_in_entry", _set_entry("rs9000002", condition="Example condition TBD"), "unresolved-marker"),
        ("marker_in_included_row", _set_row("rs9000001", why="to verify later"), "unresolved-marker"),
        ("marker_in_reserve_row", _set_row("rs9000004", lim="TODO"), "unresolved-marker"),
        ("marker_unverified_source", _set_row("rs9000001", src="unverified-source"), "unresolved-marker"),
        ("marker_case_insensitive", _set_row("rs9000001", why="Fixme soon"), "unresolved-marker"),
    ])

    def unresolved_whole_token_only():
        w = good_world()
        _set_row("rs9000001", why="tbdx and to verified and unverified-sources and FIXMEs")(w)
        _set_row("rs9000005", why="to verify")(w)
        _clean(check_no_unresolved_markers(w["t1"], w["entries"]), "markers/whole-token")
        return True
    attempt("R1B.syn_unresolved_markers_whole_token_and_excluded_allowed", unresolved_whole_token_only)

    _syn(attempt, "health_rows", lambda w: check_health_rows(w["t1"], w["t2"], w["t3"]), [
        ("included_without_t2", lambda w: w["t2"].pop(0), "health-without-t2"),
        ("t2_excluded", lambda w: w["t2"][0].update(
            {"considered records": "9001001=G/match/P/2;9001002=G/match/B/1"}), "health-not-eligible"),
        ("t2_group_model_mismatch", lambda w: w["t3"][0].update({"model": "AD-IP"}), "health-inheritance"),
        ("reserve_without_t2", lambda w: w["t1"].append(
            _t1(rsid="rs9000006", dec="reserve", rt="carrier_status", cat="carrier", allele="G")), "health-without-t2"),
        ("included_without_t3", lambda w: w["t3"].pop(0), "health-without-t3"),
    ])

    def health_rows_require_eligible_pair():
        for defect, mutate, code in (
                ("no T2 row", lambda w: w["t2"].pop(0), "health-without-t2"),
                ("excluded T2", lambda w: w["t2"][0].update(
                    {"considered records": "9001001=G/match/B/2"}), "health-not-eligible"),
                ("model mismatch", lambda w: w["t3"][1].update({"model": "AR"}), "health-inheritance")):
            w = good_world()
            mutate(w)
            _has(check_health_rows(w["t1"], w["t2"], w["t3"]), code, f"health/{defect}")
        return True
    attempt("R1B.syn_health_rows_require_eligible_pair", health_rows_require_eligible_pair)

    _syn(attempt, "row_matches_targets", lambda w: check_row_matches_entries(w["t1"], w["entries"]), [
        ("result_type_differs", _set_row("rs9000002", rt="risk_association"), "row-field-differs"),
        ("category_differs", _set_row("rs9000001", cat="carrier"), "row-field-differs"),
        ("allele_differs", _set_row("rs9000003", allele="I"), "row-field-differs"),
    ])
    _syn(attempt, "targets_shape", lambda w: check_targets_shape(
        {"_note": "x", "panel_version": "0.7.0", "genome_build": "GRCh37", "strand": "forward",
         "variants": w["entries"]}), [
        ("entry_missing_field", lambda w: w["entries"][0].pop("effect_allele"), "shape"),
        ("entry_bad_rsid", _set_entry("rs9000001", rsid="9000001"), "shape"),
    ])

    def targets_shape_top_level():
        base = {"_note": "x", "panel_version": "0.7.0", "variants": []}
        _clean(check_targets_shape(base), "shape/empty")
        for defect, obj in (("not an object", []), ("wrong version", dict(base, panel_version="0.1.0")),
                            ("variants not a list", dict(base, variants={})), ("no note", {"panel_version": "0.7.0", "variants": []})):
            _has(check_targets_shape(obj), "shape", f"shape/{defect}")
        return True
    attempt("R1B.syn_targets_shape_top_level", targets_shape_top_level)

    # --- AUTO-1 (r39 1.5) -----------------------------------------------------
    def chrom_token_truth_table():
        for n in range(1, 23):
            _require(f"{n} must be autosomal", chrom_class(str(n)) == "autosomal")
        for tok in ("X", "Y", "PAR", "MT"):
            _require(f"{tok} must be non_autosomal", chrom_class(tok) == "non_autosomal")
        for tok in ("23", "24", "25", "26", "0", "01", "M", "XY", "chr1", "x", " 1", "1 ", None, "", 1, "MT "):
            _require(f"{tok!r} must be malformed", chrom_class(tok) == "malformed")
        return True
    attempt("R1B.chrom_token_truth_table", chrom_token_truth_table)

    def autosomal_only_included_and_reserve():
        for tok in ("X", "Y", "PAR", "MT"):
            for dec in ("included", "reserve"):
                res = check_chromosomes([_t1(chrom=tok, dec=dec)], [])
                _has(res, "non-autosomal-kept", f"{tok}/{dec}")
        res = check_chromosomes([_t1(chrom="7")], [])
        _clean(res, "chrom 7")
        _require("chrom 7 checked no rows", res.rows_checked >= 1)
        return True
    attempt("R1B.autosomal_only_included_and_reserve", autosomal_only_included_and_reserve)

    def non_autosomal_rows_excluded_with_code():
        ok = check_chromosomes([_t1(chrom="X", dec="excluded", code="non-autosomal-out-of-scope")], [])
        _clean(ok, "X excluded with code")
        for code in ("single-study", "-", "x-linked-out-of-scope"):
            _has(check_chromosomes([_t1(chrom="Y", dec="excluded", code=code)], []), "non-autosomal-code",
                 f"code {code!r}")
        return True
    attempt("R1B.non_autosomal_rows_excluded_with_code", non_autosomal_rows_excluded_with_code)

    def malformed_chrom_is_error():
        for tok in ("23", "0", "01", "M", "XY", "chr1", "x", " 1", "", None):
            for dec, code in (("included", "-"), ("excluded", "non-autosomal-out-of-scope")):
                res = check_chromosomes([_t1(rsid="rs9000042", chrom=tok, dec=dec, code=code)], [])
                _has(res, "chrom-malformed", f"{tok!r}/{dec}")
                _has(res, "rs9000042", f"{tok!r}/{dec} names the row")
        return True
    attempt("R1B.malformed_chrom_is_error", malformed_chrom_is_error)

    # --- pair table (r31 2.5) ----------------------------------------------------------
    def pair_table_accepts_exactly_three():
        values_c = ["carrier", "trait", None, "", "Carrier", "CARRIER", "other"]
        values_r = ["trait", "carrier_status", "risk_association", None, "", "Trait", "carrier", "other"]
        accepted = {(c, r) for c in values_c for r in values_r if pair_ok(c, r)}
        want = {("trait", "trait"), ("carrier", "carrier_status"), ("carrier", "risk_association")}
        _require(f"accepted pairs {sorted(accepted, key=str)}", accepted == want)
        _require("expected exactly three accepted pairs", len(accepted) == 3)
        return True
    attempt("R1B.pair_table_accepts_exactly_three", pair_table_accepts_exactly_three)

    def pair_table_rejects_every_other_pair():
        rejects = [("trait", "carrier_status"), ("trait", "risk_association"), ("carrier", "trait"),
                   (None, "trait"), ("", "trait"), ("trait", None), ("carrier", ""), ("Trait", "trait"),
                   ("carrier", "Carrier_Status"), ("other", "trait"), ("trait", "other")]
        entries = [{"rsid": f"rs90001{i:02d}", "category": c, "result_type": r} for i, (c, r) in enumerate(rejects)]
        res = check_pairs(entries)
        for e in entries:
            _has(res, e["rsid"], f"pair {e['category']!r}/{e['result_type']!r}")
        _require("one error per rejected pair", len(res) == len(rejects))
        return True
    attempt("R1B.pair_table_rejects_every_other_pair", pair_table_rejects_every_other_pair)

    # --- table parser --------------------------------------------------------------------
    def table_parser_fails_closed():
        good = "| a | b |\n|---|---|\n| 1 | 2 |\n"
        tables = parse_tables(good)
        _require("well-formed table not parsed", tables == [{"header": ["a", "b"], "rows": [{"a": "1", "b": "2"}]}])
        zero = parse_tables("| a | b |\n|---|---|\n")
        _require("zero-row table must parse with no rows", zero[0]["rows"] == [])
        bad = {
            "wrong separator": "| a | b |\n| x | y |\n| 1 | 2 |\n",
            "separator width": "| a | b |\n|---|\n| 1 | 2 |\n",
            "duplicate header": "| a | a |\n|---|---|\n| 1 | 2 |\n",
            "ragged row": "| a | b |\n|---|---|\n| 1 |\n",
            "no separator": "| a | b |\n",
            "repeated separator": "| a | b |\n|---|---|\n| 1 | 2 |\n|---|---|\n",
        }
        for name, text in bad.items():
            try:
                got = parse_tables(text)
            except TableError:
                continue
            raise AssertionError(f"{name}: returned {got!r} instead of raising")
        try:
            find_table(parse_tables(good), ["a", "c"])
        except TableError:
            pass
        else:
            raise AssertionError("a missing table must raise, not return an empty row list")
        try:
            find_table(parse_tables(good + "\n" + good), ["a", "b"])
        except TableError:
            pass
        else:
            raise AssertionError("a duplicated table must raise")
        fenced = parse_tables("```\n| a | b |\n| junk\n```\n" + good)
        _require("tables inside code fences must be ignored", len(fenced) == 1)
        return True
    attempt("R1B.table_parser_fails_closed", table_parser_fails_closed)

    # --- assayability (alternative A) ---------------------------------------------------------
    _syn(attempt, "assayability", lambda w: check_assayability(w["t1"]), [
        ("status_outside_vocabulary", _set_row("rs9000001", astat="verified"), "assay-status"),
        ("verified_without_source", _set_row("rs9000001", astat="verified-from-public-manifest"),
         "assay-source-missing"),
        ("verified_with_untyped_source", _set_row("rs9000001", astat="verified-from-public-manifest", asrc="m-1"),
         "assay-source-missing"),
        ("provisional_with_source", _set_row("rs9000001", asrc="manifest:m-1"), "assay-source-unexpected"),
    ])

    def assayability_status_valid():
        w = good_world()
        _set_row("rs9000001", astat="verified-from-public-manifest", asrc="manifest:m-1")(w)
        _clean(check_assayability(w["t1"]), "verified with a manifest id")
        for st in ASSAY_STATUSES:
            _require(f"{st} must be in the vocabulary", st in ASSAY_STATUSES)
        _has(check_assayability([_t1(astat="")]), "assay-status", "empty status")
        return True
    attempt("R1B.assayability_status_valid", assayability_status_valid)

    def verified_assayability_requires_manifest_source():
        for src in ("-", "", "pmid:1", "manifest:"):
            _has(check_assayability([_t1(astat="verified-from-public-manifest", asrc=src)]),
                 "assay-source-missing", f"verified/{src!r}")
        _has(check_assayability([_t1(astat="unknown-provisional", asrc="manifest:m-1")]),
             "assay-source-unexpected", "provisional with source")
        return True
    attempt("R1B.verified_assayability_requires_manifest_source", verified_assayability_requires_manifest_source)

    def unknown_provisional_disclosed_in_doc():
        full = "# Limitations\n\narray presence is not verified; adequacy is the owner's aggregate coverage decision.\n"
        rows = [_t1()]
        _clean(check_unknown_provisional_disclosed(rows, full), "disclosed")
        for missing in ("array presence", "not verified", "aggregate coverage"):
            _has(check_unknown_provisional_disclosed(rows, full.replace(missing, "x")), "disclosure", missing)
        _has(check_unknown_provisional_disclosed(rows, "# Other\n\ntext\n"), "disclosure", "no section")
        verified = [_t1(astat="verified-from-public-manifest", asrc="manifest:m-1")]
        _clean(check_unknown_provisional_disclosed(verified, "# Other\n"), "all verified needs no disclosure")
        return True
    attempt("R1B.unknown_provisional_disclosed_in_doc", unknown_provisional_disclosed_in_doc)


# =============================================================================
# ClinVar pair rule: grammar G-1, rule R-RES, supporting group (r41 sections 1-2).
# =============================================================================
def _pair(considered, resolution="-", allele="A"):
    return {"rsID": "rs9000001", "pair allele (fwd GRCh37)": allele, "considered records": considered,
            "resolution": resolution}


def _cell(*specs, base=9002001, letter="A"):
    return ";".join(f"{base + i}={letter}/match/{s}" for i, s in enumerate(specs))


def _expect(considered, rt, outcome, group=None, stars=None, resolution="-", allele="A"):
    got = evaluate_pair(_pair(considered, resolution, allele), rt)
    _require(f"{considered!r} {rt} res={resolution!r}: expected {(outcome, group, stars)}, "
             f"got {got[:3]} errors {got[3]}", got == (outcome, group, stars, []))


def _errors_of(considered, resolution="-", allele="A", rt="carrier_status"):
    return evaluate_pair(_pair(considered, resolution, allele), rt)[3]


def _claim(considered, outcome, ids="-", sig="-", stars="-", resolution="-", allele="A", rs="rs9000001"):
    return _t2(rs, allele, considered, ids, sig, stars, outcome, resolution)


def _run_clinvar(attempt):
    def grammar_accepts():
        items, errs = parse_considered("9001001=A/match/P/2;9001002=C/other-allele/B/1;9001003=?/unmapped/AP/0", "A")
        _require(f"valid cell reported {errs}", not errs)
        _require("expected three items", [i["vid"] for i in items] == ["9001001", "9001002", "9001003"])
        _require("only the first item is a match", [i["vid"] for i in items if i["disp"] == "match"] == ["9001001"])
        _require("'-' must parse to no items", parse_considered("-", "A") == ([], []))
        outcome = evaluate_pair(_pair("9001001=A/match/P/2;9001002=C/other-allele/B/1;9001003=?/unmapped/AP/0"),
                                "carrier_status")
        _require(f"accepted row evaluates to {outcome}", outcome == ("eligible", "P", 2, []))
        return True
    attempt("R1B.syn_clinvar_grammar_accepts", grammar_accepts)

    def grammar_rejects():
        cases = [
            ("9001001=A/bogus/P/2", "A", "item-malformed"), ("9001001=N/match/P/2", "A", "item-malformed"),
            ("9001001=A/match/P/5", "A", "item-malformed"), ("9001001=A/match/P", "A", "item-malformed"),
            ("x=A/match/P/2", "A", "item-malformed"),
            ("9001001=A/match/P/2;9001001=A/match/B/1", "A", "duplicate-vid"),
            ("9001001=A/match/P/2; 9001002=A/match/B/1", "A", "item-malformed"),
            ("9001001=?/match/P/2", "A", "letter-disp-mismatch"),
            ("9001001=A/unmapped/P/2", "A", "letter-disp-mismatch"),
            ("9001001=C/match/P/2", "A", "match-letter-not-pair-allele"),
            ("9001001=C/other-condition/P/2", "A", "other-condition-letter"),
            ("9001001=A/other-allele/P/2", "A", "other-allele-letter"),
            ("9001001=D/other-allele/P/2", "A", "letter-class-mismatch"),
            ("9001001=A/other-allele/P/2", "D", "letter-class-mismatch"),
        ]
        for cell, allele, code in cases:
            _has(parse_considered(cell, allele)[1], code, f"{cell!r} (pair allele {allele})")
            _has(_errors_of(cell, allele=allele), code, f"evaluate_pair on {cell!r}")
        return True
    attempt("R1B.syn_clinvar_grammar_rejects", grammar_rejects)

    def p3_beats_b1():
        cell = "9001011=A/match/P/3;9001012=A/match/B/1;9001013=A/match/P/2"
        _expect(cell, "carrier_status", "eligible", "P", 3, resolution="clinvar:vcv:9001011")
        res = check_pair_row(_claim(cell, "eligible", "9001011;9001012;9001013", "P", "2", "clinvar:vcv:9001011"),
                             "carrier_status")
        _has(res, "row-stars", "claimed stars 2")
        res = check_pair_row(_claim(cell, "eligible", "9001011;9001012;9001013", "P", "3", "clinvar:vcv:9001011"),
                             "carrier_status")
        _clean(res, "resolver stars 3")
        return True
    attempt("R1B.syn_clinvar_resolver_p3_beats_b1", p3_beats_b1)

    def b4_vs_p3_unresolvable():
        cell = "9001021=A/match/P/3;9001022=A/match/B/4"
        _expect(cell, "carrier_status", "excluded:conflicting-evidence")
        _has(check_pair_row(_claim(cell, "eligible", "9001021;9001022", "P", "3"), "carrier_status"),
             "row-outcome", "claimed eligible")
        return True
    attempt("R1B.syn_clinvar_b4_vs_p3_unresolvable", b4_vs_p3_unresolvable)

    def b4_vs_p3_contested():
        _has(_errors_of("9001021=A/match/P/3;9001022=A/match/B/4", "clinvar:vcv:9001021"),
             "resolution-contested", "B/4 contests P/3")
        return True
    attempt("R1B.syn_clinvar_b4_vs_p3_resolver_contested", b4_vs_p3_contested)

    def p4_beats_b3():
        _expect("9001031=A/match/P/4;9001032=A/match/B/3", "carrier_status", "eligible", "P", 4,
                resolution="clinvar:vcv:9001031")
        return True
    attempt("R1B.syn_clinvar_p4_beats_b3", p4_beats_b3)

    def unresolved_conflict():
        cell = "9001041=A/match/P/2;9001042=A/match/B/1"
        _expect(cell, "carrier_status", "excluded:conflicting-evidence")
        _has(_errors_of(cell, "clinvar:vcv:9001041"), "resolution-low-stars", "P/2 resolver")
        return True
    attempt("R1B.syn_clinvar_unresolved_conflict", unresolved_conflict)

    def cf_alone_and_resolved():
        _expect("9001051=A/match/CF/2", "carrier_status", "excluded:conflicting-evidence")
        _expect("9001051=A/match/CF/2;9001052=A/match/P/3", "carrier_status", "eligible", "P", 3,
                resolution="clinvar:vcv:9001052")
        return True
    attempt("R1B.syn_clinvar_cf_alone_and_resolved", cf_alone_and_resolved)

    def resolution_invalid_forms():
        cell = "9001061=A/match/P/3;9001062=A/match/B/1"
        cell_other = cell + ";9001063=C/other-allele/P/4"
        forms = [("9001061", cell, "resolution-not-typed"), ("pmid:9001099", cell, "resolution-wrong-type"),
                 ("genereviews:NBK000000", cell, "resolution-wrong-type"),
                 ("clinvar:vcv:9001099", cell, "resolution-not-matched"),
                 ("clinvar:vcv:9001062", cell, "resolution-not-p"),
                 ("clinvar:vcv:9001063", cell_other, "resolution-not-matched"),
                 ("clinvar:rcv:9001061", cell, "resolution-wrong-type")]
        for resolution, considered, code in forms:
            _has(_errors_of(considered, resolution), code, f"resolution {resolution!r}")
        _expect(cell, "carrier_status", "eligible", "P", 3, resolution="clinvar:vcv:9001061")
        return True
    attempt("R1B.syn_clinvar_resolution_invalid_forms", resolution_invalid_forms)

    def resolution_without_conflict():
        _has(_errors_of("9001071=A/match/P/3", "clinvar:vcv:9001071"), "resolution-without-conflict", "single record")
        return True
    attempt("R1B.syn_clinvar_resolution_without_conflict", resolution_without_conflict)

    def stars_not_carried():
        cases = [("9001081=C/other-allele/P/3", "excluded:no-allele-condition-match"),
                 ("9001082=A/other-condition/P/3", "excluded:no-allele-condition-match"),
                 ("9001083=?/unmapped/P/3", "excluded:allele-not-mappable"),
                 ("-", "excluded:no-allele-condition-match")]
        for cell, outcome in cases:
            _expect(cell, "carrier_status", outcome)
            _has(check_pair_row(_claim(cell, "eligible", "-", "P", "3"), "carrier_status"), "row-outcome",
                 f"claimed eligible for {cell!r}")
        return True
    attempt("R1B.syn_clinvar_stars_not_carried", stars_not_carried)

    def row_consistency():
        cell = "9001091=A/match/P/2;9001092=C/other-allele/B/1"
        good = _claim(cell, "eligible", "9001091", "P", "2")
        _clean(check_pair_row(good, "carrier_status", "A"), "consistent row")
        for col, bad, code in (("matched record ids", "9001091;9001092", "row-matched-ids"),
                               ("matched significance", "RF", "row-significance"),
                               ("stars", "3", "row-stars"), ("pair outcome", "excluded:conflicting-evidence", "row-outcome")):
            row = dict(good)
            row[col] = bad
            _has(check_pair_row(row, "carrier_status", "A"), code, f"{col} differs")
        _has(check_pair_row(good, "carrier_status", "G"), "pair-allele-differs", "pair allele differs from T1")
        return True
    attempt("R1B.syn_clinvar_row_consistency", row_consistency)

    named = [
        ("p1_ap3_cs", "carrier_status", ("P/1", "AP/3"), ("excluded:insufficient-review-status", "P", 1)),
        ("p2_ap3_cs", "carrier_status", ("P/2", "AP/3"), ("eligible", "P", 2)),
        ("rf1_ap3_cs", "carrier_status", ("RF/1", "AP/3"), ("excluded:ineligible-significance", None, None)),
        ("p2_rf3_cs", "carrier_status", ("P/2", "RF/3"), ("eligible", "P", 2)),
        ("p1_ap3_ra", "risk_association", ("P/1", "AP/3"), ("excluded:insufficient-review-status", "P", 1)),
        ("p2_ap3_ra", "risk_association", ("P/2", "AP/3"), ("eligible", "P", 2)),
        ("rf1_ap3_ra", "risk_association", ("RF/1", "AP/3"), ("excluded:insufficient-review-status", "RF", 1)),
        ("rf2_ap3_ra", "risk_association", ("RF/2", "AP/3"), ("eligible", "RF", 2)),
        ("p1_rf3_ra", "risk_association", ("P/1", "RF/3"), ("excluded:insufficient-review-status", "P", 1)),
        ("p2_rf1_ra", "risk_association", ("P/2", "RF/1"), ("eligible", "P", 2)),
    ]
    for name, rt, specs, want in named:
        def named_row(rt=rt, specs=specs, want=want):
            _expect(_cell(*specs), rt, *want)
            return True
        attempt(f"R1B.syn_clinvar_{name}", named_row)

    def p2_p3_same_group():
        for rt in ("carrier_status", "risk_association"):
            _expect(_cell("P/2", "P/3"), rt, "eligible", "P", 3)
        return True
    attempt("R1B.syn_clinvar_p2_p3_same_group", p2_p3_same_group)

    def b_u_only():
        for spec in ("B/3", "U/3", "AP/4"):
            for rt in ("carrier_status", "risk_association"):
                _expect(_cell(spec), rt, "excluded:ineligible-significance")
        return True
    attempt("R1B.syn_clinvar_b_u_only", b_u_only)

    def empty_inventory():
        t1 = [_t1(rsid="rs9000002", label="Example condition one", rt="carrier_status", cat="carrier", allele="A")]
        row = _claim("-", "excluded:no-allele-condition-match", rs="rs9000002")
        _clean(check_clinvar_table(t1, [row], [_t5("rs9000002", "-", "manifest:idx-1")]), "empty inventory")
        for rt in ("carrier_status", "risk_association"):
            _expect("-", rt, "excluded:no-allele-condition-match")
        _has(check_clinvar_table(t1, [row], [_t5("rs9000002", "9001099", "manifest:idx-1")]),
             "inventory-mismatch", "'-' against a non-empty inventory")
        return True
    attempt("R1B.syn_clinvar_empty_inventory", empty_inventory)

    def group_matrix():
        subsets = [frozenset(c) for n in range(1, 7) for c in itertools.combinations(GROUPS, n)]
        _require(f"expected 63 non-empty subsets, got {len(subsets)}", len(subsets) == 63)
        conflicts = [s for s in subsets if s not in ORACLE_NONCONFLICT]
        _require(f"expected 15 non-conflicting and 48 conflicting sets, got {len(conflicts)} conflicts",
                 len(ORACLE_NONCONFLICT) == 15 and len(conflicts) == 48)
        count = 0
        for groups in subsets:
            for idx, rt in enumerate(("carrier_status", "risk_association")):
                for stars in range(4):
                    supporting = ORACLE_NONCONFLICT.get(groups, (None, None))[idx]
                    specs = [f"{g}/{stars if (supporting is None or g == supporting) else 4}" for g in sorted(groups)]
                    got = evaluate_pair(_pair(_cell(*specs, base=9002100)), rt)
                    if groups not in ORACLE_NONCONFLICT:
                        want = ("excluded:conflicting-evidence", None, None, [])
                    elif supporting is None:
                        want = ("excluded:ineligible-significance", None, None, [])
                    elif stars < 2:
                        want = ("excluded:insufficient-review-status", supporting, stars, [])
                    else:
                        want = ("eligible", supporting, stars, [])
                    _require(f"matrix {sorted(groups)} {rt} stars {stars}: expected {want}, got {got}", got == want)
                    count += 1
        _require(f"matrix ran {count} assertions, expected 504", count == 504)
        print(f"  group_matrix assertions={count}")
        return True
    attempt("R1B.syn_clinvar_group_matrix", group_matrix)

    # --- r39 ids that stand --------------------------------------------------------------
    def same_rsid_other_allele():
        _expect("9000011=A/match/P/2;9000012=C/other-allele/B/1", "carrier_status", "eligible", "P", 2)
        return True
    attempt("R1B.clinvar_pair_same_rsid_other_allele", same_rsid_other_allele)

    def not_carried_across_alleles():
        _expect("9000021=C/other-allele/P/3", "carrier_status", "excluded:no-allele-condition-match")
        _has(check_pair_row(_claim("9000021=C/other-allele/P/3", "eligible", "-", "P", "3"), "carrier_status"),
             "row-outcome", "eligible with stars 3")
        return True
    attempt("R1B.clinvar_stars_not_carried_across_alleles", not_carried_across_alleles)

    def not_carried_across_conditions():
        _expect("9000031=A/other-condition/P/3", "carrier_status", "excluded:no-allele-condition-match")
        _has(check_pair_row(_claim("9000031=A/other-condition/P/3", "eligible", "-", "P", "3"), "carrier_status"),
             "row-outcome", "eligible with stars 3")
        return True
    attempt("R1B.clinvar_stars_not_carried_across_conditions", not_carried_across_conditions)

    def pair_conflict_excluded():
        cell = "9000041=A/match/P/2;9000042=A/match/B/1"
        _expect(cell, "carrier_status", "excluded:conflicting-evidence")
        _has(check_pair_row(_claim(cell, "eligible", "9000041;9000042", "P", "2"), "carrier_status"),
             "row-outcome", "claimed eligible")
        return True
    attempt("R1B.clinvar_pair_conflict_excluded", pair_conflict_excluded)

    def class_groups_truth_table():
        terms = ["pathogenic", "Likely pathogenic", "Pathogenic/Likely pathogenic", "Benign", "Likely benign",
                 "Uncertain significance", "risk factor", "association", "protective", "drug response",
                 "Conflicting classifications of pathogenicity", "an unknown term"]
        want = ["P", "P", "P", "B", "B", "U", "RF", "AP", "AP", "AP", "CF", "AP"]
        got = [significance_group(t) for t in terms]
        _require(f"groups {got} != {want}", got == want)
        return True
    attempt("R1B.clinvar_class_groups_truth_table", class_groups_truth_table)

    def considered_equals_inventory():
        t1 = [_t1(rsid="rs9000002", label="Example condition one", rt="carrier_status", cat="carrier", allele="A")]
        row = _claim("9000051=A/match/P/2;9000052=C/other-allele/B/1", "eligible", "9000051", "P", "2", rs="rs9000002")
        _clean(check_clinvar_table(t1, [row], [_t5("rs9000002", "9000051;9000052", "manifest:idx-1")]), "equal")
        _has(check_clinvar_table(t1, [row], [_t5("rs9000002", "9000051;9000052;9000053", "manifest:idx-1")]),
             "inventory-mismatch", "inventory has an extra id")
        _has(check_clinvar_table(t1, [row], [_t5("rs9000002", "9000051", "manifest:idx-1")]),
             "inventory-mismatch", "considered has an extra id")
        _has(check_clinvar_table(t1, [row], []), "inventory-missing", "no T5 row")
        return True
    attempt("R1B.clinvar_considered_equals_pack_inventory", considered_equals_inventory)

    def pair_allele_equals_effect_allele():
        t1 = [_t1(rsid="rs9000002", rt="carrier_status", cat="carrier", allele="G")]
        row = _claim("9000051=A/match/P/2", "eligible", "9000051", "P", "2", rs="rs9000002")
        _has(check_clinvar_table(t1, [row], [_t5("rs9000002", "9000051", "manifest:idx-1")]),
             "pair-allele-differs", "T2 allele A vs T1 allele G")
        _has(check_clinvar_table([_t1(rsid="rs9000002")], [row], [_t5("rs9000002", "9000051", "x")]),
             "result-type", "a trait row has no ClinVar pair")
        return True
    attempt("R1B.clinvar_pair_allele_equals_effect_allele", pair_allele_equals_effect_allele)

    # --- allele mapping (r41 2.4) ---------------------------------------------------------------
    def allele_mapping_truth_table():
        snv = {"chrom": "1", "pos": 100, "ref": "G", "alt": "A"}
        dele = {"chrom": "7", "pos": 200, "ref": "TCTT", "alt": "T"}
        ins = {"chrom": "3", "pos": 300, "ref": "G", "alt": "GAC"}
        cases = [
            ("snv match", dict(snv), snv, ("A", None)),
            ("snv other alt letter", dict(snv, alt="C"), snv, ("C", None)),
            ("snv pos mismatch", dict(snv, pos=101), snv, ("?", "position-or-ref-mismatch")),
            ("snv ref mismatch", dict(snv, ref="C"), snv, ("?", "position-or-ref-mismatch")),
            ("snv chrom mismatch", dict(snv, chrom="2"), snv, ("?", "position-or-ref-mismatch")),
            ("deletion match", dict(dele), dele, ("D", None)),
            ("deletion span differs", dict(dele, alt="TC"), dele, ("?", "span-mismatch")),
            ("deletion ref differs", dict(dele, ref="TCTTAA"), dele, ("?", "position-or-ref-mismatch")),
            ("insertion vs deletion", {"chrom": "7", "pos": 200, "ref": "T", "alt": "TA"}, dele, ("?", "kind-mismatch")),
            ("snv vs deletion", dict(snv), dele, ("?", "kind-mismatch")),
            ("insertion match", dict(ins), ins, ("I", None)),
            ("insertion other sequence", dict(ins, alt="GTT"), ins, ("?", "span-mismatch")),
            ("mnv", {"chrom": "1", "pos": 100, "ref": "AC", "alt": "GT"}, snv, ("?", "complex")),
            ("non-anchored deletion", {"chrom": "7", "pos": 200, "ref": "TCT", "alt": "CT"}, dele, ("?", "complex")),
            ("comma alt", dict(snv, alt="A,G"), snv, ("?", "malformed")),
            ("empty alt", dict(snv, alt=""), snv, ("?", "malformed")),
            ("lower case alt", dict(snv, alt="a"), snv, ("?", "malformed")),
            ("non-ACGT letter", dict(snv, alt="N"), snv, ("?", "malformed")),
            ("dbsnp malformed", dict(snv), dict(snv, ref=""), ("?", "malformed")),
            ("no record placement", None, snv, ("?", "no-grch37-placement")),
            ("no dbsnp placement", dict(snv), None, ("?", "no-grch37-placement")),
            ("notation only", {"notation": "c.100G>A"}, snv, ("?", "notation-only")),
        ]
        for name, rec, db, want in cases:
            got = map_placement(rec, db)
            _require(f"{name}: expected {want}, got {got}", got == want)
        return True
    attempt("R1B.syn_allele_mapping_truth_table", allele_mapping_truth_table)


# =============================================================================
# Inheritance gate (r39 3.3).
# =============================================================================
def _run_inheritance(attempt):
    def gate_truth_table():
        want = {("AR", "carrier_status", "P"), ("AD-IP", "risk_association", "P"), ("AD-IP", "risk_association", "RF"),
                ("SUSC", "risk_association", "P"), ("SUSC", "risk_association", "RF"), ("n/a", "trait", "-")}
        models = ["AR", "AD-IP", "SUSC", "AD", "UNRESOLVED", "n/a"]
        got = {(m, r, g) for m in models for r in ("trait", "carrier_status", "risk_association")
               for g in ("P", "B", "U", "RF", "AP", "CF", "-") if inheritance_ok(m, r, g)}
        _require(f"passing cells {sorted(got)} != {sorted(want)}", got == want)
        return True
    attempt("R1B.inheritance_gate_truth_table", gate_truth_table)

    def carrier_status_requires_ar_and_p_pair():
        w = good_world()
        w["t3"][0]["model"] = "AD-IP"
        _has(check_health_rows(w["t1"], w["t2"], w["t3"]), "health-inheritance", "AD-IP on carrier_status")
        for considered in ("9001001=G/match/RF/2", "9001001=G/match/AP/3"):
            w = good_world()
            w["t2"][0]["considered records"] = considered
            _has(check_health_rows(w["t1"], w["t2"], w["t3"]), "health-not-eligible", considered)
        return True
    attempt("R1B.carrier_status_requires_ar_and_p_pair", carrier_status_requires_ar_and_p_pair)

    def risk_association_never_says_carrier():
        for model in ("AD-IP", "SUSC"):
            for cell in ("one-copy meaning", "two-copy meaning"):
                w = good_world()
                w["t3"][1].update({"model": model, cell: "this makes you a Carrier"})
                _has(check_inheritance_table(w["t1"], w["t3"]), f"carrier-word-on-{model}", f"{model}/{cell}")
        w = good_world()
        w["t3"][1].update({"one-copy meaning": "noncarriers and subcarrier are different words",
                           "two-copy meaning": "carriers"})
        _clean(check_inheritance_table(w["t1"], w["t3"]), "carrier inside another word")
        w = good_world()
        w["t3"][0]["one-copy meaning"] = "one copy: not named"
        _has(check_inheritance_table(w["t1"], w["t3"]), "ar-one-copy-not-carrier", "AR without the word")
        return True
    attempt("R1B.risk_association_never_says_carrier", risk_association_never_says_carrier)

    def unresolved_or_out_of_scope_model_excluded():
        for model, code in (("UNRESOLVED", "inheritance-unresolved"), ("AD", "inheritance-out-of-scope")):
            w = good_world()
            w["t3"][0]["model"] = model
            _has(check_inheritance_table(w["t1"], w["t3"]), "model-not-keepable", f"{model} included")
            _set_row("rs9000002", dec="excluded", code=code)(w)
            _clean(check_inheritance_table(w["t1"], w["t3"]), f"{model} excluded with {code}")
            _set_row("rs9000002", dec="reserve", code="-")(w)
            _has(check_inheritance_table(w["t1"], w["t3"]), "model-not-keepable", f"{model} reserve")
            _set_row("rs9000002", dec="excluded", code="single-study")(w)
            _has(check_inheritance_table(w["t1"], w["t3"]), "model-reason", f"{model} wrong code")
        return True
    attempt("R1B.unresolved_or_out_of_scope_model_excluded", unresolved_or_out_of_scope_model_excluded)

    def sources_typed_and_nonclinvar():
        for src, code in (("clinvar:vcv:9001001", "source-not-independent"), ("clinvar:rcv:RCV900001", "source-not-independent"),
                          ("foo:123", "source-untyped"), ("NBK900001", "source-untyped"), ("-", "source-not-independent")):
            w = good_world()
            w["t3"][0]["inheritance sources (typed ids)"] = src
            _has(check_inheritance_table(w["t1"], w["t3"]), code, f"sources {src!r}")
        w = good_world()
        w["t3"][0]["inheritance sources (typed ids)"] = "clinvar:vcv:9001001;medgen:C9000001"
        _clean(check_inheritance_table(w["t1"], w["t3"]), "clinvar plus an independent source")
        return True
    attempt("R1B.inheritance_sources_typed_and_nonclinvar", sources_typed_and_nonclinvar)

    def copy_meaning_cells_present():
        for cell in ("one-copy meaning", "two-copy meaning"):
            for empty in ("", "-"):
                w = good_world()
                w["t3"][0][cell] = empty
                _has(check_inheritance_table(w["t1"], w["t3"]), "copy-cell-empty", f"{cell}={empty!r}")
        return True
    attempt("R1B.copy_meaning_cells_present", copy_meaning_cells_present)

    def t3_rows_match_t1_result_type():
        w = good_world()
        _set_row("rs9000002", rt="risk_association")(w)
        _has(check_inheritance_table(w["t1"], w["t3"]), "model-result-type", "AR on risk_association")
        w = good_world()
        _set_row("rs9000003", rt="carrier_status")(w)
        _has(check_inheritance_table(w["t1"], w["t3"]), "model-result-type", "AD-IP on carrier_status")
        w = good_world()
        w["t3"][0]["model"] = "bogus"
        _has(check_inheritance_table(w["t1"], w["t3"]), "model-invalid", "unknown model")
        w = good_world()
        w["t3"].append(_t3("rs9000077", "AR", "carrier", "x", "pmid:1"))
        _has(check_inheritance_table(w["t1"], w["t3"]), "t3-without-t1", "T3 row without a decision row")
        return True
    attempt("R1B.t3_rows_match_t1_result_type", t3_rows_match_t1_result_type)


# =============================================================================
# Replication evaluator (r41 3.3). One implementation serves fixtures and the real file.
# =============================================================================
def _rep(rows, allele="A", label="Example trait", aliases=None, pack=None):
    return evaluate_replication(rows, allele, label, aliases or {}, _pack_ids(rows) if pack is None else pack)


def _base_rows(pa="9003101", pb="9003102", ca="cohort-a", cb="cohort-b", p1="3e-9", p2="1e-6"):
    return [_gwas("a", pa, ca, p1), _gwas("b", pb, cb, p2)]


def _functional(rid="f", pmid="9003199", cohort="cohort-f", direction="up"):
    return _t4(rid, "-", pmid, "A", "verified", f"pmid:{pmid}", direction, "-", cohort, f"pmid:{pmid}")


def _run_replication(attempt):
    def case(name, fn):
        attempt(f"R1B.syn_replication_{name}", fn)

    def baseline():
        status, groups, drops = _rep(_base_rows())
        _require(f"baseline {status} {groups} {drops}", status == "replicated" and len(groups) == 2
                 and all(c is None for c in drops.values()))
        return True
    case("baseline_replicated", baseline)

    def p_boundary():
        for p1, p2, want in (("5e-8", "1e-6", "replicated"), ("5.1e-8", "1e-6", "not-significant"),
                             ("1e-7", "1e-6", "not-significant"), ("4.9e-8", "0.5", "replicated")):
            got = _rep(_base_rows(p1=p1, p2=p2))[0]
            _require(f"p {p1}/{p2}: expected {want}, got {got}", got == want)
        return True
    case("p_boundary", p_boundary)

    def all_p_above():
        rows = _base_rows(p1="1e-6", p2="1e-5")
        _require("expected not-significant", _rep(rows)[0] == "not-significant")
        res = check_trait_table([_t1()], rows, {}, _pack_ids(rows))
        _has(res, "trait-not-replicated", "included claim")
        return True
    case("two_groups_all_p_above", all_p_above)

    def drop_case(mutate, code, status="single-study"):
        rows = _base_rows()
        mutate(rows[1])
        got_status, _, drops = _rep(rows)
        _require(f"expected row b dropped as {code} and {status}, got {drops} {got_status}",
                 drops["b"] == code and got_status == status)
        return True
    case("wrong_allele", lambda: drop_case(lambda r: r.update({"effect allele (fwd, GRCh37)": "G"}), "allele-mismatch"))
    case("missing_p", lambda: drop_case(lambda r: r.update({"p-value": "-"}), "p-missing"))
    case("missing_direction", lambda: drop_case(lambda r: r.update({"direction": "-"}), "direction-missing"))
    case("orientation_unverified", lambda: drop_case(lambda r: r.update({"orientation": "unverified"}),
                                                     "orientation-unverified"))
    case("trait_mismatch", lambda: drop_case(lambda r: r.update({"trait (reported)": "Other thing"}), "trait-mismatch"))
    case("p_malformed", lambda: drop_case(lambda r: r.update({"p-value": "<1e-9"}), "p-malformed"))

    def source_not_in_pack():
        rows = _base_rows()
        pack = _pack_ids(rows) - {"gwas:GCST9003102"}
        status, _, drops = _rep(rows, pack=pack)
        _require(f"expected evidence-not-in-pack, got {drops} {status}", drops["b"] == "evidence-not-in-pack"
                 and status == "single-study")
        status, _, drops = _rep(rows, pack=_pack_ids(rows) - {"pmid:9003102"})
        _require(f"orientation source outside the pack: {drops}", drops["b"] == "evidence-not-in-pack")
        return True
    case("source_not_in_pack", source_not_in_pack)

    def clustered(rows):
        status, groups, _ = _rep(rows)
        _require(f"expected one cluster and single-study, got {status} {groups}", status == "single-study"
                 and len(groups) == 1 and groups[0] == ["a", "b"])
        return True
    case("shared_cohort", lambda: clustered(_base_rows(cb="cohort-a")))
    case("declared_overlap", lambda: clustered([_base_rows()[0], dict(_base_rows()[1], **{"overlap with": "a"})]))
    case("declared_overlap_reverse", lambda: clustered([dict(_base_rows()[0], **{"overlap with": "b"}), _base_rows()[1]]))

    def same_pmid():
        rows = _base_rows()
        rows[1]["PMID"] = "9003101"
        return clustered(rows)
    case("same_pmid", same_pmid)

    def opposing():
        rows = _base_rows()
        rows[1]["direction"] = "down"
        _require("expected conflicting-evidence", _rep(rows)[0] == "conflicting-evidence")
        return True
    case("opposing_direction", opposing)

    def unknown_cohort():
        rows = _base_rows(ca="unknown", cb="unknown")
        status, groups, drops = _rep(rows)
        _require(f"unknown cohorts must not form a group: {status} {groups}",
                 status == "no-counted-evidence" and groups == [] and set(drops.values()) == {"cohort-unknown"})
        code = replication_exclusion_code(status, drops)
        _require(f"exclusion code {code!r}", code == "evidence-not-in-pack")
        _require("no soft drop must give no-independent-confirmation",
                 replication_exclusion_code("no-counted-evidence", {"a": "trait-mismatch"}) == "no-independent-confirmation")
        return True
    case("unknown_cohort", unknown_cohort)

    def exclusion_codes():
        want = {"single-study": "single-study", "conflicting-evidence": "conflicting-evidence",
                "not-significant": "no-independent-confirmation", "replicated": None}
        for status, code in want.items():
            _require(f"{status}: {replication_exclusion_code(status, {})!r} != {code!r}",
                     replication_exclusion_code(status, {}) == code)
        return True
    case("exclusion_codes", exclusion_codes)

    def alias_match():
        rows = _base_rows()
        rows[1]["trait (reported)"] = "Example phenotype"
        aliases = {"example trait": ["example phenotype"]}
        _require("alias must match", _rep(rows, aliases=aliases)[0] == "replicated")
        _require("without the alias file it must not match", _rep(rows)[0] == "single-study")
        rows[1]["trait (reported)"] = "Example trait measurement"
        _require("a longer reported trait is not an exact match", _rep(rows, aliases=aliases)[2]["b"] == "trait-mismatch")
        return True
    case("alias_match", alias_match)

    def functional_ok():
        rows = [_gwas("a", "9003101", "cohort-a", "2e-9"), _functional()]
        status, groups, drops = _rep(rows)
        _require(f"expected replicated, got {status} {groups} {drops}", status == "replicated" and len(groups) == 2)
        return True
    case("functional_ok", functional_ok)

    def functional_needs_gwas_p():
        rows = [_gwas("a", "9003101", "cohort-a", "1e-6"), _functional()]
        _require("expected not-significant", _rep(rows)[0] == "not-significant")
        status, groups, drops = _rep([_functional()])
        _require(f"functional alone must be zero groups and no-counted-evidence, got {status} {groups}",
                 status == "no-counted-evidence" and groups == [])
        bad = dict(_functional(), **{"p-value": "3e-9"})
        _require("a functional row may not carry a p-value", _rep([_gwas("a", "9003101", "cohort-a", "1e-6"), bad])[2]["f"] == "p-malformed")
        return True
    case("functional_needs_gwas_p", functional_needs_gwas_p)

    def functional_same_pmid():
        rows = [_gwas("a", "9003101", "cohort-a", "2e-9"), _functional(pmid="9003101")]
        status, groups, _ = _rep(rows)
        _require(f"same PMID must be one cluster: {status} {groups}", status == "single-study" and len(groups) == 1)
        return True
    case("functional_same_pmid", functional_same_pmid)

    def functional_conditions():
        a = _gwas("a", "9003101", "cohort-a", "2e-9")
        _require("functional pmid outside the pack must be dropped",
                 _rep([a, _functional()], pack=_pack_ids([a]))[2]["f"] == "evidence-not-in-pack")
        _require("functional cohort equal to the GWAS cohort is one cluster",
                 _rep([a, _functional(cohort="cohort-a")])[0] == "single-study")
        _require("functional direction against the GWAS rows is a conflict",
                 _rep([a, _functional(direction="down")])[0] == "conflicting-evidence")
        _require("two functional papers count as one group (cap)",
                 len(_rep([a, _functional(), _functional("g", "9003198", "cohort-g")])[1]) == 2)
        return True
    case("functional_conditions", functional_conditions)

    def counted_claim_checked():
        rows = _base_rows()
        rows[1]["effect allele (fwd, GRCh37)"] = "G"
        rows[0]["counted"] = "yes"
        rows[1]["counted"] = "yes"
        _has(check_trait_table([_t1()], rows, {}, _pack_ids(rows)), "t4-counted-claim", "yes for a dropped row")
        ok = _base_rows()
        _clean(check_trait_table([_t1()], ok, {}, _pack_ids(ok)), "honest claims")
        ok[1]["counted"] = "no:allele-mismatch"
        _has(check_trait_table([_t1()], ok, {}, _pack_ids(ok)), "t4-counted-claim", "no for a counted row")
        return True
    case("counted_claim_checked", counted_claim_checked)

    def table_cases():
        _has(check_trait_table([_t1()], [], {}, set()), "trait-without-t4", "no rows")
        rows = [_base_rows()[0]]
        _has(check_trait_table([_t1()], rows, {}, _pack_ids(rows)), "trait-not-replicated", "single study")
        ok = _base_rows()
        res = check_trait_table([_t1()], ok, {}, _pack_ids(ok))
        _clean(res, "replicated trait")
        _require("rows_checked must count the rows", res.rows_checked >= 1)
        _has(check_trait_table([_t1()], ok + [_gwas("z", "9003299", "cohort-z", "1e-9", rs="rs9000099")], {},
                               _pack_ids(ok)), "t4-without-t1", "orphan T4 row")
        bad = _base_rows()
        bad[0]["orientation"] = "maybe"
        _has(check_trait_table([_t1()], bad, {}, _pack_ids(bad)), "t4-orientation", "orientation vocabulary")
        return True
    case("table_cases", table_cases)


# =============================================================================
# Document-level checkers on invented text, then on the real document.
# =============================================================================
def check_group_table(tables):
    try:
        rows = find_table(tables, GROUP_TABLE_HEADER)["rows"]
    except TableError as exc:
        return [f"group-table: {exc}"]
    got, errors = {}, []

    def cell(value):
        return None if value == "-" else value

    for r in rows:
        key = frozenset(g.strip() for g in r["group set"].split(","))
        if key in got:
            errors.append(f"group-table: duplicate row {sorted(key)}")
        got[key] = (cell(r["carrier_status supporting group"]), cell(r["risk_association supporting group"]))
    errors += [f"group-table: row {sorted(k)} missing" for k in ORACLE_NONCONFLICT if k not in got]
    errors += [f"group-table: unexpected row {sorted(k)}" for k in got if k not in ORACLE_NONCONFLICT]
    errors += [f"group-table: row {sorted(k)} says {got[k]}, rule says {v}"
               for k, v in ORACLE_NONCONFLICT.items() if k in got and got[k] != v]
    return errors


def _table_md(header, rows=()):
    lines = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    lines += ["| " + " | ".join(r) + " |" for r in rows]
    return "\n".join(lines) + "\n"


def _group_table_md(oracle=None):
    oracle = ORACLE_NONCONFLICT if oracle is None else oracle
    rows = [(", ".join(sorted(k)), v[0] or "-", v[1] or "-") for k, v in oracle.items()]
    return _table_md(GROUP_TABLE_HEADER, rows)


def _run_doc_helpers(attempt):
    def header_exact_rejects_variants():
        header = T1_HEADER
        _clean(check_header_exact(parse_tables(_table_md(header)), header), "exact header")
        variants = {
            "one character": [h.replace("rsID", "rsId") for h in header],
            "prefix only": header[:-1],
            "extra column": header + ["extra"],
            "reordered": [header[1], header[0]] + header[2:],
            "whitespace": [h + " " if i == 3 else h for i, h in enumerate(header)],
        }
        for name, bad in variants.items():
            if name == "whitespace":
                continue  # cells are stripped by the parser; equal headers are equal
            _has(check_header_exact(parse_tables(_table_md(bad)), header), "header", name)
        _has(check_header_exact([], header), "header", "no tables")
        _has(check_header_exact(parse_tables(_table_md(header) + "\n" + _table_md(header)), header), "header",
             "duplicated table")
        for name, hdr in TABLE_HEADERS.items():
            _require(f"{name} header has duplicate columns", len(set(hdr)) == len(hdr))
        return True
    attempt("R1B.syn_header_exact_rejects_variants", header_exact_rejects_variants)

    def required_headings():
        text = "\n".join(f"## {h}\n\nbody\n" for h in DOC_REQUIRED_HEADINGS)
        _clean(check_required_headings(text), "all headings")
        for h in DOC_REQUIRED_HEADINGS:
            _has(check_required_headings(text.replace(f"## {h}\n", f"## {h} extra\n")), h, f"renamed {h}")
        _has(check_required_headings("```\n## Method\n```\n"), "Method", "heading inside a code fence")
        return True
    attempt("R1B.syn_required_headings", required_headings)

    def status_line():
        _clean(check_status_line("Status: method-only\n", 0), "method-only, zero rows")
        _clean(check_status_line("Status: curated, 3 rows\n", 3), "curated, three rows")
        for text, n, why in (("Status: method-only\n", 2, "method-only with rows"),
                             ("Status: curated, 3 rows\n", 0, "curated with no rows"),
                             ("Status: curated, 3 rows\n", 4, "count differs"),
                             ("", 0, "no status line"),
                             ("Status: method-only\nStatus: method-only\n", 0, "two status lines"),
                             ("Status: draft\n", 0, "unknown status")):
            _has(check_status_line(text, n), "status", why)
        return True
    attempt("R1B.syn_status_line_matches_row_count", status_line)

    def rule_paragraph():
        words = ["autosomal", "X", "Y", "PAR", "MT", "hemizygous"]
        body = "## Exclusion rule AUTO-1\n\nautosomal only; X, Y, PAR and MT are out; hemizygous handling is not used.\n\n## Next\n\nother\n"
        _clean(check_rule_paragraph(body, "Exclusion rule AUTO-1", words), "complete paragraph")
        for w in words:
            _has(check_rule_paragraph(body.replace(w, "zz"), "Exclusion rule AUTO-1", words), w, f"missing {w}")
        _has(check_rule_paragraph("## Other\n", "Exclusion rule AUTO-1", words), "missing", "no heading")
        _has(check_rule_paragraph(body.replace("hemizygous", "zz") + "\nhemizygous\n", "Exclusion rule AUTO-1", words),
             "hemizygous", "the word lies outside the paragraph")
        return True
    attempt("R1B.syn_rule_paragraph_words", rule_paragraph)

    def reason_codes():
        good = "## Reason codes\n\n" + "\n".join(f"- `{c}`" for c in REASON_CODES) + \
               "\n- `x-linked-out-of-scope` (retired)\n"
        _clean(check_reason_code_list(good), "complete list")
        _has(check_reason_code_list(good.replace("- `single-study`\n", "")), "single-study", "code missing")
        _has(check_reason_code_list(good + "- `made-up-code`\n"), "made-up-code", "extra code")
        _has(check_reason_code_list(good.replace(" (retired)", "")), "retired", "retired code unmarked")
        _has(check_reason_code_list("## Other\n"), "Reason codes", "no section")
        return True
    attempt("R1B.syn_reason_code_list_matches_checker", reason_codes)

    def wording_generic():
        _clean(check_wording_generic("Plain text about rs9000001 and a curation method.\n"), "clean text")
        home = "/Us" + "ers/" + "someone/notes"
        mail = "someone" + "@" + "example" + ".org"
        _has(check_wording_generic(f"see {home}\n"), "wording", "home path")
        _has(check_wording_generic(f"write to {mail}\n"), "email", "email address")
        return True
    attempt("R1B.syn_wording_generic", wording_generic)

    def provenance_block():
        sha = "0123456789abcdef" * 4
        good = f"## Provenance block\n\npack manifest sha256 {sha} retrieved 2026-01-31\n"
        _clean(check_provenance_block(good, 3), "complete block")
        _clean(check_provenance_block("## Provenance block\n\nPLACEHOLDER\n", 0), "placeholders are fine with no rows")
        _has(check_provenance_block("## Other\n", 3), "section missing", "no section")
        _has(check_provenance_block(good + "PLACEHOLDER\n", 3), "placeholders", "placeholder left")
        _has(check_provenance_block(good.replace(sha, "abc"), 3), "sha256", "no hash")
        _has(check_provenance_block(good.replace("2026-01-31", "soon"), 3), "ISO date", "no date")
        return True
    attempt("R1B.syn_provenance_block_required_when_rows_present", provenance_block)

    def group_table():
        _clean(check_group_table(parse_tables(_group_table_md())), "table equal to the rule")
        _require("the rule table must have 15 rows", len(ORACLE_NONCONFLICT) == 15)
        short = dict(ORACLE_NONCONFLICT)
        short.pop(frozenset({"P"}))
        _has(check_group_table(parse_tables(_group_table_md(short))), "missing", "row removed")
        wrong = dict(ORACLE_NONCONFLICT)
        wrong[frozenset({"RF"})] = ("RF", "RF")
        _has(check_group_table(parse_tables(_group_table_md(wrong))), "rule says", "cell changed")
        extra = dict(ORACLE_NONCONFLICT)
        extra[frozenset({"P", "B"})] = ("P", "P")
        _has(check_group_table(parse_tables(_group_table_md(extra))), "unexpected", "conflict set listed")
        _has(check_group_table([]), "group-table", "no table")
        return True
    attempt("R1B.syn_group_table_matches_rule", group_table)


# =============================================================================
# Doc-content gates (FAILING until docs/panel-curation.md exists).
# =============================================================================
def _doc_and_tables():
    text = read_doc()
    try:
        return text, parse_tables(text)
    except TableError as exc:
        raise AssertionError(f"{DOC_REL}: {exc}")


def _run_doc(attempt):
    def no_errors(errors):
        _require("; ".join(errors), not errors)
        return True

    def doc_has_required_sections():
        return no_errors(check_required_headings(read_doc()))
    attempt("R1B.doc_has_required_sections", doc_has_required_sections)

    for rid, table in (("decision", "T1"), ("clinvar", "T2"), ("inheritance", "T3"), ("trait", "T4"),
                       ("inventory", "T5")):
        def header_exact(table=table):
            _, tables = _doc_and_tables()
            return no_errors(check_header_exact(tables, TABLE_HEADERS[table]))
        attempt(f"R1B.{rid}_table_header_exact", header_exact)

    def autosome_rule_recorded():
        words = ["autosomal", "X", "Y", "PAR", "MT", "hemizygous", "non-autosomal-out-of-scope"]
        return no_errors(check_rule_paragraph(read_doc(), "Exclusion rule AUTO-1", words))
    attempt("R1B.autosome_rule_recorded", autosome_rule_recorded)

    def clinvar_rule_recorded():
        text, tables = _doc_and_tables()
        errors = [f"heading {h!r} missing" for h in ("Considered set", "Allele mapping", "Qualifying record",
                                                      "No carry-over", "Resolution", "Supporting group")
                  if section_body(text, h) is None]
        errors += [f"{DOC_REL} does not mention {s!r}" for s in ("G-1", "R-RES") + OUTCOME_STRINGS + RESOLUTION_CODES
                   if s not in text]
        return no_errors(errors + check_group_table(tables))
    attempt("R1B.clinvar_rule_recorded", clinvar_rule_recorded)

    def inheritance_rule_recorded():
        return no_errors(check_rule_paragraph(read_doc(), "Inheritance gate", ["Criterion 12"] + list(MODELS)))
    attempt("R1B.inheritance_rule_recorded", inheritance_rule_recorded)

    def replication_rule_recorded():
        words = ["5e-8", "independent", "orientation", "direction", "cohort", "functional", "replicated",
                 "single-study", "conflicting-evidence", "not-significant", "no-counted-evidence"]
        return no_errors(check_rule_paragraph(read_doc(), "Replication", words))
    attempt("R1B.replication_rule_recorded", replication_rule_recorded)

    def assayability_rule_recorded():
        words = list(ASSAY_STATUSES) + ["array", "verified"]
        return no_errors(check_rule_paragraph(read_doc(), "Assayability", words))
    attempt("R1B.assayability_rule_recorded", assayability_rule_recorded)

    def limitations_section_present():
        text = read_doc()
        body = section_body(text, "Limitations")
        errors = [] if body and body.strip() else ["Limitations section missing or empty"]
        errors += [f"Limitations lacks {p!r}" for p in ("array presence", "not verified", "aggregate coverage")
                   if body is not None and p not in body]
        return no_errors(errors)
    attempt("R1B.limitations_section_present", limitations_section_present)

    def status_line_matches_row_count():
        text, tables = _doc_and_tables()
        return no_errors(check_status_line(text, len(find_table(tables, T1_HEADER)["rows"])))
    attempt("R1B.status_line_matches_row_count", status_line_matches_row_count)

    def wording_generic():
        errors = check_wording_generic(read_doc())
        if os.path.exists(TARGETS_PATH):
            with open(TARGETS_PATH, encoding="utf-8") as fh:
                errors += check_wording_generic(fh.read())
        return no_errors(errors)
    attempt("R1B.wording_generic", wording_generic)

    def reason_code_list_matches_checker():
        return no_errors(check_reason_code_list(read_doc()))
    attempt("R1B.reason_code_list_matches_checker", reason_code_list_matches_checker)


# =============================================================================
# Real-file gates: the same checkers on the real document and targets file. Each
# prints rows_checked; zero is expected until the data ticket and means vacuous.
# =============================================================================
def _real_world():
    missing = [f"{rel} missing" for rel, path in ((DOC_REL, DOC_PATH), (TARGETS_REL, TARGETS_PATH))
               if not os.path.exists(path)]
    _require("; ".join(missing), not missing)
    text = read_doc()
    try:
        tables = doc_tables(text)
    except TableError as exc:
        raise AssertionError(f"{DOC_REL}: {exc}")
    return text, tables, read_targets()


def _entries(targets):
    variants = targets.get("variants") if isinstance(targets, dict) else None
    return variants if isinstance(variants, list) else []


def pack_ids_from_inventory(t5_rows):
    ids = set()
    for r in t5_rows:
        ids.update(i for i in split_ids(r["pack file index id"]) if typed_id_ok(i))
    return ids


def _real(attempt, name, fn):
    def body():
        text, t, targets = _real_world()
        res = fn(text, t, targets)
        print(f"  rows_checked={res.rows_checked} {name}")
        _require(f"{name}: " + "; ".join(res), not res)
        return True
    attempt(name, body)


def _run_real(attempt):
    def aliases():
        import evidence
        return evidence.load_aliases(ALIASES_PATH)

    def assay(text, t, targets):
        res = check_assayability(t["T1"])
        return _result(list(res) + check_unknown_provisional_disclosed(t["T1"], text), res.rows_checked)

    def prov_block(text, t, targets):
        return _result(check_provenance_block(text, len(t["T1"])), len(t["T1"]))

    def t6_real(text, t, targets):
        rows = t6_rows(text)
        index = t5_pack_index(t["T5"])
        every = set().union(*index.values()) if index else set()
        return _result(check_t6_table(t["T1"], rows, _entries(targets), aliases(), every, pack_index=index),
                       len(t["T1"]) + len(rows))

    real = [
        ("R1B.real_t6_evidence_valid", t6_real),
        ("R1B.release_targets_shape_valid", lambda x, t, g: check_targets_shape(g)),
        ("R1B.targets_pairs_valid", lambda x, t, g: check_pairs(_entries(g))),
        ("R1B.category_and_result_type_valid", lambda x, t, g: check_pairs(_entries(g))),
        ("R1B.no_duplicate_rsid", lambda x, t, g: check_unique_rsids(t["T1"], _entries(g))),
        # pin move r232 item C (ruling D1): the included PGx rows are in bijection with the staged entries, the other
        # included rows with the shipped targets
        ("R1B.targets_bijection_with_included_rows",
         # pin move r233 item 2 (ruling D1): the included prompt rows are in bijection with the staged fast-track entries
         # pin move r241 item 1 (owner answer C1): so are the rows of every rsID staged in that file (a staged carrier)
         # pin move v0.7.0 S3: the staged carriers are shipped rows
         lambda x, t, g: real_bijection_errors(t["T1"], g)),
        ("R1B.doc_row_matches_targets_fields",
         lambda x, t, g: check_row_matches_entries(t["T1"], _entries(g))),
        ("R1B.reserves_not_in_targets", lambda x, t, g: check_reserves_not_in_targets(t["T1"], _entries(g))),
        ("R1B.genome_build_grch37", lambda x, t, g: check_build(g if isinstance(g, dict) else {}, t["T1"],
                                                                 resolutions=strand_resolution_rows(x))),
        ("R1B.effect_allele_valid", lambda x, t, g: check_effect_alleles(t["T1"], _entries(g))),
        ("R1B.strand_ambiguous_flagged_or_absent",
         lambda x, t, g: check_strand(t["T1"], _entries(g), resolutions=strand_resolution_rows(x),
                                      unresolved=_staged_unresolved_markers())),
        ("R1B.every_exclusion_has_reason", lambda x, t, g: check_decisions(t["T1"])),
        ("R1B.included_have_typed_ids_and_date", lambda x, t, g: check_provenance(t["T1"])),
        ("R1B.included_health_rows_have_eligible_pair", lambda x, t, g: check_health_rows(t["T1"], t["T2"], t["T3"])),
        ("R1B.provenance_block_required_when_rows_present", prov_block),
        ("R1B.real_chromosomes_autosomal", lambda x, t, g: check_chromosomes(t["T1"], _entries(g))),
        ("R1B.no_unresolved_marker_in_targets", lambda x, t, g: check_no_unresolved_markers(t["T1"], _entries(g))),
        ("R1B.included_trait_rows_have_replication",
         lambda x, t, g: check_trait_table(t["T1"], t["T4"], aliases(), pack_ids_from_inventory(t["T5"]),
                                           t6_rows=t6_rows(x), pack_index=t5_pack_index(t["T5"]))),
        ("R1B.real_clinvar_table_valid", lambda x, t, g: check_clinvar_table(t["T1"], t["T2"], t["T5"])),
        ("R1B.real_inheritance_table_valid", lambda x, t, g: check_inheritance_table(t["T1"], t["T3"])),
        ("R1B.real_assayability_valid", assay),
        ("R1B.real_t1_pairs_valid", lambda x, t, g: check_t1_pairs(t["T1"])),
    ]
    for name, fn in real:
        _real(attempt, name, fn)


# =============================================================================
# Fix round r44: cross-table joins, document clauses, evaluator rule, boundaries.
# =============================================================================
def _run_fix_round(attempt):
    # --- joins (D-43-2) ---------------------------------------------------------
    def pair_condition_cases(check, code):
        for idx in (0, 1):
            for value in ("Entirely unrelated condition", "example condition one", "Example condition one.", "", "-"):
                w = good_world()
                w["t2"][idx]["pair condition"] = value
                rs = w["t2"][idx]["rsID"]
                _has(check(w), f"{code}: {rs}", f"T2 row {idx}, {value!r}")

    def clinvar_pair_condition_equals_label():
        w = good_world()
        _clean(check_clinvar_table(w["t1"], w["t2"], w["t5"]), "good world, clinvar table")
        pair_condition_cases(lambda w: check_clinvar_table(w["t1"], w["t2"], w["t5"]), "pair-condition-differs")
        return True
    attempt("R1B.syn_t2_pair_condition_equals_t1_label", clinvar_pair_condition_equals_label)

    def health_pair_condition_equals_label():
        w = good_world()
        _clean(check_health_rows(w["t1"], w["t2"], w["t3"]), "good world, health rows")
        pair_condition_cases(lambda w: check_health_rows(w["t1"], w["t2"], w["t3"]), "health-pair-condition-differs")
        return True
    attempt("R1B.syn_health_pair_condition_equals_t1_label", health_pair_condition_equals_label)

    def health_pair_allele_equals_effect_allele():
        w = good_world()
        w["t2"][0].update({"pair allele (fwd GRCh37)": "A", "considered records": "9001001=A/match/P/2"})
        _has(check_health_rows(w["t1"], w["t2"], w["t3"]), "health-pair-allele-differs: rs9000002",
             "T2 allele A vs T1 allele G")
        return True
    attempt("R1B.syn_health_pair_allele_equals_effect_allele", health_pair_allele_equals_effect_allele)

    def t2_row_needs_t1_row():
        w = good_world()
        w["t2"].append(_t2("rs9000077", "G", "9001001=G/match/P/2", "9001001", "P", "2", "eligible"))
        _has(check_clinvar_table(w["t1"], w["t2"], w["t5"]), "t2-without-t1: rs9000077", "orphan T2 row")
        return True
    attempt("R1B.syn_t2_row_needs_t1_row", t2_row_needs_t1_row)

    # --- document clauses (D-43-1, D-43-3) ----------------------------------------
    def doc_clause_checker():
        good = ("## Criteria\n\n7. Report safety: the entry can be reported without implying a diagnosis or\n"
                "   an absolute risk, and its only honest wording is not a\n   recommendation.\n\n## Next\n\nother\n")
        _clean(check_doc_clause(good, "Criteria", REPORT_SAFETY_PRESENT, REPORT_SAFETY_ABSENT), "wrapped clause")
        _clean(check_doc_clause(good.replace("can be", "CAN BE"), "Criteria", REPORT_SAFETY_PRESENT,
                                REPORT_SAFETY_ABSENT), "case is ignored")
        for why, text in (
                ("inverted can/cannot", good.replace("entry can be", "entry cannot be")),
                ("spaced inversion", good.replace("entry can be", "entry can not be")),
                ("second half inverted", good.replace("is not a\n   recommendation", "is a\n   recommendation")),
                ("second half dropped", good.replace(", and its only honest wording is not a\n   recommendation", "")),
                ("clause absent", good.replace("7. Report safety", "7. Report safety (see below)").replace(
                    "can be reported", "is reported")),
                ("clause in another section", good.replace("## Criteria", "## Elsewhere")),
        ):
            _has(check_doc_clause(text, "Criteria", REPORT_SAFETY_PRESENT, REPORT_SAFETY_ABSENT), "clause", why)
        _has(check_doc_clause(good + "\n## Other\n\nit cannot be reported so\n", "Criteria", REPORT_SAFETY_PRESENT,
                              REPORT_SAFETY_ABSENT), "document contains", "inverted phrase in another section")
        _has(check_doc_clause(good.replace("## Criteria", "## Criteria extra"), "Criteria", REPORT_SAFETY_PRESENT),
             "heading", "missing heading")
        return True
    attempt("R1B.syn_doc_clause_checker", doc_clause_checker)

    def doc_report_safety_clause():
        errors = check_doc_clause(read_doc(), "Criteria", REPORT_SAFETY_PRESENT, REPORT_SAFETY_ABSENT)
        _require("; ".join(errors), not errors)
        return True
    attempt("R1B.doc_report_safety_clause", doc_report_safety_clause)

    def doc_functional_group_rule():
        errors = check_doc_clause(read_doc(), "Replication", FUNCTIONAL_RULE_PRESENT)
        _require("; ".join(errors), not errors)
        return True
    attempt("R1B.doc_functional_group_rule", doc_functional_group_rule)

    def doc_pair_condition_rule():
        errors = check_doc_clause(read_doc(), "ClinVar pair rule", PAIR_CONDITION_RULE_PRESENT)
        _require("; ".join(errors), not errors)
        return True
    attempt("R1B.doc_pair_condition_rule", doc_pair_condition_rule)

    # --- evaluator rule (D-43-3) ---------------------------------------------------
    def functional_only_is_zero_groups():
        for rows in ([_functional()], [_functional(), _functional("g", "9003198", "cohort-g")]):
            status, groups, drops = _rep(rows)
            _require(f"functional-only evidence must be zero groups, got {status} {groups}",
                     status == "no-counted-evidence" and groups == [])
            _require("functional-only evidence must have no other exclusion reason than no-independent-confirmation",
                     replication_exclusion_code(status, drops) == "no-independent-confirmation")
        status, _, _ = _rep([_functional(), _functional("g", "9003198", "cohort-g", direction="down")])
        _require(f"opposing functional rows are a conflict, got {status}", status == "conflicting-evidence")
        a = _gwas("a", "9003101", "cohort-a", "2e-9")
        status, groups, _ = _rep([a, _functional()])
        _require(f"one gwas group plus a functional group is replicated, got {status} {groups}",
                 status == "replicated" and len(groups) == 2)
        return True
    attempt("R1B.syn_replication_functional_only_is_zero_groups", functional_only_is_zero_groups)

    # --- boundaries (D-43-4) -------------------------------------------------------
    def alleles_accept_t():
        for letter in "ACGT":
            _require(f"{letter} must be a valid SNP allele", allele_ok(letter, "snp"))
            _require(f"{letter} must be valid with no kind", allele_ok(letter, None))
            _require(f"{letter} must not be a valid indel allele", not allele_ok(letter, "indel"))
            items, errors = parse_considered(f"9001001={letter}/match/P/2", letter)
            _require(f"considered item {letter}: {errors}", not errors and items[0]["letter"] == letter)
            rec = {"chrom": "1", "pos": 100, "ref": "C" if letter != "C" else "G", "alt": letter}
            _require(f"placement alt {letter}", map_placement(rec, dict(rec)) == (letter, None))
        w = good_world()
        _both(_set_entry("rs9000001", effect_allele="T"), _set_row("rs9000001", allele="T"))(w)
        _clean(check_effect_alleles(w["t1"], w["entries"]), "effect allele T")
        w = good_world()
        _set_row("rs9000001", allele="T")(w)
        _has(check_effect_alleles(w["t1"], w["entries"]), "allele-differs", "T1 T against targets A")
        return True
    attempt("R1B.syn_alleles_accept_t", alleles_accept_t)

    def p_value_bounds():
        # r41 3.2: p-value is a decimal in (0,1] or '-'; <= 0, > 1 and non-numeric are p-malformed.
        # RC-4 (S2 BUILD #4, Q-2): values are exact Decimals; 1e-400 underflows a float but parses exactly.
        for cell, want in (("1", Decimal(1)), ("1.0", Decimal(1)), ("0.5", Decimal("0.5")), ("5e-8", Decimal("5e-8")),
                           ("1e-300", Decimal("1e-300")),
                           ("1.000000000000000000000000000000e-300", Decimal("1e-300")),
                           ("0." + "0" * 40 + "1", Decimal("1e-41")), (".5", Decimal("0.5")),
                           ("1e-400", Decimal("1e-400"))):
            got = _parse_p(cell)
            _require(f"p {cell!r}: expected {(want, None)}, got {got}", got == (want, None))
        for cell in ("0", "0.0", "1.0000001", "2", "1e1", "-0.5", "-1e-5", "NA", "<1e-8", "", "1e-5x", "e-5"):
            got = _parse_p(cell)
            _require(f"p {cell!r}: expected p-malformed, got {got}", got == (None, "p-malformed"))
        _require("a dash is p-missing", _parse_p("-") == (None, "p-missing"))
        _require("p exactly 1 is an eligible, non-significant row",
                 _rep(_base_rows(p1="1", p2="1e-6"))[0] == "not-significant")
        _require("a very small p counts", _rep(_base_rows(p1="1e-300", p2="1"))[0] == "replicated")
        return True
    attempt("R1B.syn_p_value_bounds", p_value_bounds)

    def source_dates_calendar():
        for good in ("2024-02-29", "2000-02-29", "2023-12-31", "2024-01-15", "2025-06-30", "2024-12-31"):
            _require(f"{good} must be a valid date", date_ok(good))
            w = good_world()
            _set_row("rs9000001", date=good)(w)
            _clean(check_provenance(w["t1"]), f"retrieved {good}")
        for bad in ("2023-02-29", "2100-02-29", "2023-04-31", "2024-13-01", "2024-00-10", "2024-1-5", "24-01-01",
                    "2024-02-30", ""):
            _require(f"{bad!r} must be an invalid date", not date_ok(bad))
            w = good_world()
            _set_row("rs9000001", date=bad)(w)
            _has(check_provenance(w["t1"]), "date-invalid", f"retrieved {bad!r}")
        return True
    attempt("R1B.syn_source_dates_calendar", source_dates_calendar)

    # --- r45 fix round (D-44-1..D-44-4) -----------------------------------------
    _syn(attempt, "t1_pairs", lambda w: check_t1_pairs(w["t1"]), [
        ("excluded_bad_pair", _set_row("rs9000005", cat="trait", rt="carrier_status"), "pair-invalid"),
        ("reserve_bad_pair", _set_row("rs9000004", cat="carrier", rt="trait"), "pair-invalid"),
    ])

    def t1_pairs_all_decisions():
        for dec in DECISIONS:
            code = "-" if dec != "excluded" else "single-study"
            for cat, rt in VALID_PAIRS:
                row = _t1(rsid="rs9000041", cat=cat, rt=rt, dec=dec, code=code)
                _clean(check_t1_pairs([row]), f"{dec} {cat}/{rt}")
            for cat, rt in (("trait", "carrier_status"), ("carrier", "trait"),
                            # v0.5.0 S2 (DP-3): crossed and wrong pairs of the new types.
                            ("prompt", "pgx_gene"), ("pgx", "discussion_prompt"), ("prompt", "trait"),
                            ("carrier", "discussion_prompt"), ("trait", "pgx_gene")):
                row = _t1(rsid="rs9000042", cat=cat, rt=rt, dec=dec, code=code)
                _has(check_t1_pairs([row]), "pair-invalid: rs9000042", f"{dec} {cat}/{rt}")
        return True
    attempt("R1B.syn_t1_pairs_all_decisions", t1_pairs_all_decisions)

    _syn(attempt, "t2_unique_rsid", lambda w: check_clinvar_table(w["t1"], w["t2"], w["t5"]), [
        ("duplicate_t2_rsid", lambda w: w["t2"].append(dict(w["t2"][0])), "t2-duplicate-rsid"),
    ])

    def doc_evidence_not_in_pack_clause():
        errors = check_doc_clause(read_doc(), "Replication", EVIDENCE_NOT_IN_PACK_PRESENT)
        _require("; ".join(errors), not errors)
        return True
    attempt("R1B.doc_evidence_not_in_pack_clause", doc_evidence_not_in_pack_clause)


# =============================================================================
# Fix round r47 (D-46-1..D-46-3): the targets condition/gene join, the wording
# checker's denylist root, and three cross-table survivor gaps.
# =============================================================================
def _entry_of(w, rs):
    return next(e for e in w["entries"] if e["rsid"] == rs)


def _set_entry_value(rs, key, value):
    def mutate(w):
        _entry_of(w, rs)[key] = value
    return mutate


def _del_entry_key(rs, key):
    def mutate(w):
        del _entry_of(w, rs)[key]
    return mutate


def _populated_t1_text():
    """The real document with its empty T1 table filled from the invented world."""
    w = good_world()
    rows = [[r[c] for c in T1_HEADER] for r in w["t1"]]
    text = read_doc().replace(_table_md(T1_HEADER), _table_md(T1_HEADER, rows))
    return text, w


def _run_r47(attempt):
    # --- D-46-1: the targets condition and gene join to T1 --------------------
    rejects = []
    for kind, rs in (("carrier", "rs9000002"), ("trait", "rs9000001")):
        for key, unrelated in (("condition", "Unrelated condition value"), ("gene", "UNRELATEDGENE")):
            rejects.append((f"{kind}_{key}_mismatch", _set_entry_value(rs, key, unrelated), "row-field-differs"))
            rejects.append((f"{kind}_{key}_missing", _del_entry_key(rs, key), "row-field-differs"))
            rejects.append((f"{kind}_{key}_null", _set_entry_value(rs, key, None), "row-field-differs"))
    _syn(attempt, "row_matches_targets_label_and_gene",
         lambda w: check_row_matches_entries(w["t1"], w["entries"]), rejects)

    def populated_target_condition_mismatch():
        text, w = _populated_t1_text()
        t1 = doc_tables(text)["T1"]
        _clean(check_row_matches_entries(t1, w["entries"]), "populated good world")
        _entry_of(w, "rs9000002")["condition"] = "Unrelated invented condition"
        _has(check_row_matches_entries(t1, w["entries"]), "row-field-differs",
             "real-file gate: wrong target condition")
        return True
    attempt("R1B.syn_row_matches_targets_populated_real_file_condition",
            populated_target_condition_mismatch)

    # --- D-46-2: the wording checker reads the suite's own root ----------------
    def wording_denylist_uses_copy_root():
        import guard
        old_root, old_cwd = guard._ROOT, os.getcwd()
        outer = tempfile.mkdtemp(prefix="r47-outside-")
        inner = tempfile.mkdtemp(prefix="r47-inner-")
        try:
            for root in (outer, inner):
                with open(os.path.join(root, ".sensitive-terms"), "w", encoding="utf-8") as fh:
                    fh.write("zzqtermzz\n")
            guard._ROOT = None
            os.chdir(outer)
            errors = check_wording_generic("zzqtermzz\n")
            _require(f"a cwd denylist must not reach the suite root: {errors}",
                     not any("owner-specific" in e for e in errors))
            plain, hashed = guard.load_denylist(inner)
            _require("an explicit-root denylist must still be detected by guard",
                     any("denylist" in label for _, label in guard.scan_text_for_denylist("zzqtermzz", plain, hashed)))
        finally:
            os.chdir(old_cwd)
            guard._ROOT = old_root
            shutil.rmtree(outer, ignore_errors=True)
            shutil.rmtree(inner, ignore_errors=True)
        return True
    attempt("R1B.syn_wording_denylist_uses_copy_root", wording_denylist_uses_copy_root)

    # --- D-46-3: three non-equivalent survivors --------------------------------
    def clinvar_inventory_ids_differ_same_size():
        t1 = [_t1(rsid="rs9000002", label="Example condition one", rt="carrier_status", cat="carrier", allele="A")]
        row = _claim("9001001=A/match/P/2;9001002=C/other-allele/B/1", "eligible", "9001001", "P", "2", rs="rs9000002")
        _clean(check_clinvar_table(t1, [row], [_t5("rs9000002", "9001001;9001002", "manifest:idx-1")]),
               "inventory sets equal")
        _has(check_clinvar_table(t1, [row], [_t5("rs9000002", "9001001;9001099", "manifest:idx-1")]),
             "inventory-mismatch", "same size, different ids")
        return True
    attempt("R1B.syn_clinvar_inventory_ids_differ_same_size", clinvar_inventory_ids_differ_same_size)

    def replication_t_allele_is_mismatch():
        row = _gwas("a", "9009301", "cohort-a", "1e-9", allele="T")
        status, _, drops = _rep([row], allele="A")
        _require(f"a T allele against effect allele A must drop as allele-mismatch, got {drops} {status}",
                 drops["a"] == "allele-mismatch")
        return True
    attempt("R1B.syn_replication_t_allele_is_mismatch", replication_t_allele_is_mismatch)

    def susc_rejects_wrong_result_type():
        w = good_world()
        w["t3"][1]["model"] = "SUSC"
        _set_row("rs9000003", rt="carrier_status")(w)
        _has(check_inheritance_table(w["t1"], w["t3"]), "model-result-type", "SUSC on carrier_status")
        return True
    attempt("R1B.syn_inheritance_susc_rejects_wrong_result_type", susc_rejects_wrong_result_type)


# =============================================================================
# Fix round r50 (D-49-1, D-49-2): the targets key allowlist and the curator
# judgments sentence.
# =============================================================================
def _target_entry(**kw):
    base = {"rsid": "rs9000001", "gene": "GENEA", "condition": "Example trait",
            "category": "trait", "result_type": "trait", "effect_allele": "A",
            "assayability": "snp", "strand": "forward"}
    base.update(kw)
    return base


def _targets_obj(*entries):
    return {"_note": "invented", "panel_version": "0.7.0", "genome_build": "GRCh37",
            "strand": "forward", "variants": list(entries)}


def _run_r50(attempt):
    # --- D-49-1: the targets entry key allowlist ------------------------------
    def targets_shape_accepts_exact_eight_keys():
        res = check_targets_shape(_targets_obj(_target_entry()))
        _clean(res, "all eight allowed keys")
        _require("an accepted entry must be counted", res.rows_checked == 1)
        return True
    attempt("R1B.syn_targets_shape_accepts_exact_eight_keys", targets_shape_accepts_exact_eight_keys)

    def targets_shape_accepts_required_plus_gene_condition():
        entry = {k: v for k, v in _target_entry().items()
                 if k in ("rsid", "category", "result_type", "effect_allele", "assayability", "gene", "condition")}
        res = check_targets_shape(_targets_obj(entry))
        _clean(res, "required keys plus gene and condition")
        _require("an accepted entry must be counted", res.rows_checked == 1)
        return True
    attempt("R1B.syn_targets_shape_accepts_required_plus_gene_condition",
            targets_shape_accepts_required_plus_gene_condition)

    for forbidden in ("association", "clinvar", "snpedia", "gnomad_af", "chromosome",
                      "position", "reference_allele", "alternate_allele", "cls", "zz_extra"):
        def rejects_unknown(forbidden=forbidden):
            res = check_targets_shape(_targets_obj(_target_entry(**{forbidden: "invented"})))
            _has(res, f"unknown key {forbidden}", f"forbidden key {forbidden!r}")
            return True
        attempt(f"R1B.syn_targets_shape_rejects_unknown_{forbidden}", rejects_unknown)

    def targets_shape_sorts_unknown_keys():
        res = check_targets_shape(_targets_obj(_target_entry(zz_extra="x", association="y")))
        codes = [e for e in res if "unknown key" in e]
        _require(f"one error per unknown key: {codes}", len(codes) == 2)
        _require(f"unknown keys must be sorted: {codes}", codes == [
            "shape: variants[0] unknown key association", "shape: variants[0] unknown key zz_extra"])
        return True
    attempt("R1B.syn_targets_shape_sorts_unknown_keys", targets_shape_sorts_unknown_keys)

    def targets_shape_real_empty_targets_still_valid():
        _clean(check_targets_shape(read_targets()), "empty data/targets.release.json")
        return True
    attempt("R1B.syn_targets_shape_real_empty_targets_still_valid", targets_shape_real_empty_targets_still_valid)

    # --- D-49-2: the curator-judgment sentence --------------------------------
    def doc_targets_key_rule():
        errors = check_doc_clause(read_doc(), "Method", TARGETS_KEYS_RULE_PRESENT)
        _require("; ".join(errors), not errors)
        return True
    attempt("R1B.doc_targets_key_rule", doc_targets_key_rule)

    def doc_curator_judgments():
        errors = check_doc_clause(read_doc(), "Criteria", CURATOR_JUDGMENTS_PRESENT)
        _require("; ".join(errors), not errors)
        return True
    attempt("R1B.doc_curator_judgments", doc_curator_judgments)


# =============================================================================
# Ticket 1B-B (snp-REL-B-BUILD-r51): the release data-completeness section.
# ADD-ONLY: a new section appended after the 1B-A sections; no existing line is
# edited. The pool is the 23 DRAFT rsIDs of data/targets.carrier.json and
# data/targets.traits.json (read-only), in ticket order, followed by the 11 v0.2.0
# candidates (added by the v0.2.0 curation ticket), followed by the 10 v0.3.0
# rows (nine candidates and the rs11887534 identity record; ticket S1 r139), followed by
# the four v0.4.0 disease candidates (ticket S2 r165, all excluded, decisions S2-T1 to S2-T4).
# =============================================================================
POOL_RSIDS = (
    "rs334", "rs33930165", "rs113993960", "rs1800562", "rs1799945", "rs6025",
    "rs1799963", "rs1050828", "rs28929474", "rs12913832", "rs1805007", "rs1805008",
    "rs17822931", "rs4988235", "rs671", "rs1229984", "rs762551", "rs72921001",
    "rs1426654", "rs16891982", "rs1800407", "rs1042602", "rs6152",
    "rs61752717", "rs28940579", "rs28940578", "rs104895097", "rs28940580", "rs104895085",
    "rs1799807", "rs121908529", "rs185803104", "rs180177314", "rs11591147",
    "rs10455872", "rs3798220", "rs6544713", "rs2282679", "rs10741657",
    "rs601338", "rs6795970", "rs174537", "rs1801133", "rs11887534",
    "rs10757278", "rs2200733", "rs11209026", "rs4245791",
    # pin move r232 item C: the v0.5.0 PGx rows (thirteen defining markers of the seven included genes, two marker rows
    # and five gene-level rows of the excluded, deferred and declined genes)
    "rs4244285", "rs4986893", "rs12248560", "rs1799853", "rs1057910", "rs1800462", "rs1800460", "rs1142345",
    "rs3918290", "rs55886062", "rs4149056", "rs2231142", "rs116855232",
    "rs9923231", "rs776746", "G6PD", "UGT1A1", "CYP2B6", "CYP2D6", "HLA-B",
    # pin move r233 item 2: the v0.5.0 fast-track rows (the PiS prompt candidate rs17580, the 25-row S0 carrier batch with
    # the BRCA2 palindromic row; the other fast-track candidates are existing pool rows whose decisions moved)
    "rs17580", "rs363811", "rs1799970", "rs1801152", "rs4987049", "rs28730670", "rs28940289", "rs28942080",
    "rs60449251", "rs61622935", "rs61748478", "rs61748485", "rs62653012", "rs63749991", "rs63750894", "rs63751012",
    "rs63751415", "rs74602141", "rs77229108", "rs75354240", "rs80338737", "rs80356655", "rs80356891", "rs80356907",
    "rs80358461", "rs104893894",
)
NON_AUTOSOMAL_POOL = ("rs1050828", "rs6152")
GOAL_BOUND = 7
# r255 item 3 (owner decision D-1, 2026-12-08, "accept all"): the carrier group has its own bound of 8; GOAL_BOUND stays the
# trait bound. A deliberate gate change on the record (docs/loop-spec.md), made with the merge of the eighth carrier (CFTR).
# pin move v0.7.0 S2 (owner decision D5): the bound of 8 is raised by exactly the three approved carriers (A3, A4, A5).
CARRIER_BOUND = 11
RESERVE_BOUND = 3
# Moved by ticket S3-B (A-4): only the two intro sentences about data rows changed;
# the 1B-A value was 5d975e62ab8e4888594651735196b3d06208d2e57671289f902b621abdb4e1df.
# Re-pinned by v0.4.0 S1 (r159): the method sections gain the disease pair table, the
# SUSC/disease_association combination, the gnomad typed id, two reason codes and the
# section "Disease associations"; was a7254091734a0828d3700415d6ef6439fd25bb9cbeafa234b549822d0aa521f1.
# Re-pinned by v0.4.0 S1 FIX (r162): the "Disease associations" section gains the own-record
# binding, the counted-only conflict rule, per-row or: tokens, the inclusive frequency flag and
# the evidence-state reason rule; was 4a4b7d3825a67a60ea069a99e9d2f3ed010b8a1c12805f0f679f7cf535d58910.
# Re-pinned by v0.5.0 S2 BUILD #4 (RC-4, RC-0.4): the Replication section states the exact decimal p-value parse;
# was e503d8f03099fcd4023c930fb07e5ab39d7e103cbe74f0493b12e5761dcd853e.
# Re-pinned by v0.5.0 S2 BUILD #4 (RC-3, RC-0.4): the Inheritance gate section states the source precedence, the
# states and precedence tokens and the unresolved cases; was 163f2bbe1c2fb22c4f6b901db7cf7bff697fe5a5bef445eab056981e3aa04e7d.
# Re-pinned by v0.5.0 S2 BUILD #5 (RC-1, RC-0.4): criterion 4 of the Criteria section states the palindromic resolution
# and the Typed ids section adds `doc:`; was 72c09ee421e6144e4e47e76b9384e3ece2ce56ff9b6878c73b160b68c1a4afff.
# Re-pinned by v0.5.0 S2 BUILD #5 (RC-2, RC-0.4): the Exclusion rule AUTO-1 section states the X exception for the two
# new result types; was c924e2fe538e0582b94ca9fa88b7c47b9587616ea304d8c751872583eaa165b5.
# Re-pinned by v0.5.0 S2 BUILD #6 (RC-5, RC-0.4): the Allele mapping section states the normalization against a typed
# reference window, the two new reasons and E-MAX; was 5910cdf6ce5bc57af69f2a199eb42e24b175bc82f5db73ed7d10ac83c20a435b.
# Re-pinned again by v0.5.0 S2 BUILD #6 (RC-6, RC-0.4): the Replication section states the non-GWAS route;
# was 2d437b9fbd15488cea1ebcd6a05952629a19f17ad81406987dea817b53e5af46.
# Re-pinned by v0.5.0 S2 FIX r211 (F2, RC-1, RC-0.4): Criteria item 4 binds the frequency rule to one gnomAD record of
# the marker, the same continental group on both sides and the typed-id grammar of the data side;
# was 0eb0e4093510b191db4399054abbfbaaebb37e117bf4f62efba45812e03ebacf.
# Re-pinned by v0.5.0 S3 BUILD r224 item 1 (RC-0.4): the Reason codes section lists the nine codes of D-B
# (the T1 decision-values paragraph sits after the Tables heading and is outside the hash);
# was 70092d928afb9464d69dab5d81ea5ce16bb1d5898b1506ca79cc1bb9e53d3e17.
# Re-pinned by v0.5.0 S3 BUILD r224 item 2 (RC-0.4): the Typed ids section documents guideline:, cpic:, pharmgkb: and
# refseq: with their grammars; was cda384e1d5648d192148b60757e1b4dd1ca5e568967c9b96f02913add1333a2d.
# Re-pinned by v0.5.0 S3 BUILD r224 item 3 (RC-0.4): the Typed ids section states the record rule and the review step
# of a `doc:` source; was 740b4e841ed2ce5d896fcdba40bee7bdcac818a032a11e9dbfd9dc9a3f7fe45a.
# Re-pinned by v0.5.0 S3 FIX r228 (I, RC-0.4): the Typed ids section names which prefixes each table accepts;
# was 58e6e6e2b41774570d0a69b0c1e7ba816e98444730e5f832e7cecde23a56eac1.
# Re-pinned by v0.5.0 S3 FIX r240 (item 1, RC-0.4): the Typed ids section amends the r228-I text so a T1 sources cell may
# cite the guideline ids of a staged prompt; was afc7651d0ac075c3d0bd4f987ab280de132afdcbb4e80e1a80fd4d63f204477a.
# Re-pinned by v0.7.0 S0 BUILD r430 (RC-0.4): criterion 8 is amended (owner decision O1); was
# 57e1884729e4b6b5beb0eac27da6eba911ab2cd15b369d2d2d155b0632d81f07.
METHOD_HASH_1BA = "1b1e442a6ac77717652723b0c630925ad87680f4c45afe441c9c96b84ddfbe08"
PACK_IDS = ("N0a", "N0b", "N0c", "N0d")


def _method_sections_text(text):
    """The method sections: lines before the first exact `## Tables` heading,
    with Status: lines dropped, joined by single newlines (ticket 1B-B C0)."""
    pre = []
    for line in text.split("\n"):
        if line == "## Tables":
            break
        pre.append(line)
    return "\n".join(ln for ln in pre if not ln.startswith("Status:"))


def _pool_t1(text):
    """T1 rows restricted to the pool; a missing/extra/duplicate rsID raises a
    named error so the C1 run fails on the not-yet-filled tables."""
    t1 = doc_tables(text)["T1"]
    ids = [r["rsID"] for r in t1]
    missing = [rs for rs in POOL_RSIDS if rs not in ids]
    extra = [rs for rs in ids if rs not in POOL_RSIDS]
    dups = sorted({i for i in ids if ids.count(i) > 1})
    _require("T1 missing pool rows: " + ", ".join(missing), not missing)
    _require("T1 has non-pool rows: " + ", ".join(sorted(extra)), not extra)
    _require("T1 duplicate rows: " + ", ".join(dups), not dups)
    return t1


# --- pure checkers (r52): each returns a list of error strings, empty when the
# gate holds. They take parsed rows or document text so invented fixtures can
# exercise the logic without the real pack (ticket r52, O-6).
def check_1bb_pool_rows_complete(t1_rows):
    errors = []
    ids = [r["rsID"] for r in t1_rows]
    missing = [rs for rs in POOL_RSIDS if rs not in ids]
    extra = [rs for rs in ids if rs not in POOL_RSIDS]
    dups = sorted({i for i in ids if ids.count(i) > 1})
    if missing:
        errors.append("missing pool rows: " + ", ".join(missing))
    if extra:
        errors.append("non-pool rows: " + ", ".join(sorted(extra)))
    if dups:
        errors.append("duplicate rows: " + ", ".join(dups))
    if len(ids) != len(POOL_RSIDS):
        errors.append(f"expected one T1 row per pool rsID, got {len(ids)}")
    return errors


def check_1bb_non_autosomal_excluded(t1_rows):
    errors, by = [], {r["rsID"]: r for r in t1_rows}
    for rs in NON_AUTOSOMAL_POOL:
        if rs not in by:
            errors.append(f"missing row {rs}")
            continue
        row = by[rs]
        if row["decision"] != "excluded":
            errors.append(f"{rs} decision {row['decision']!r}, expected excluded")
        if row["reason code"] != "non-autosomal-out-of-scope":
            errors.append(f"{rs} reason code {row['reason code']!r}, expected non-autosomal-out-of-scope")
    return errors


def check_1bb_included_count_within_goal(t1_rows):
    """The included rows per group stay within the bound of the group: CARRIER_BOUND for carriers (r255, D-1) and
    GOAL_BOUND for traits. r255 item 4: no row is exempt (the staged exemption of r241 is retired with the merge)."""
    errors = []
    for group in CATEGORIES:
        bound = CARRIER_BOUND if group == "carrier" else GOAL_BOUND
        n = len([r for r in _live(t1_rows, "included") if r["category"] == group])
        if n > bound:
            errors.append(f"{group} has {n} included rows, bound is {bound}")
    return errors


def check_1bb_reserves_per_group_bound(t1_rows):
    errors = []
    for group in CATEGORIES:
        n = len([r for r in _live(t1_rows, "reserve") if r["category"] == group])
        if n > RESERVE_BOUND:
            errors.append(f"{group} has {n} reserve rows, bound is 0..{RESERVE_BOUND}")
    return errors


def check_1bb_provenance_block(text):
    body = section_body(text, "Provenance block")
    if body is None:
        return ["Provenance block section missing"]
    errors = [f"Provenance block does not name {tok}" for tok in PACK_IDS if tok not in body]
    if re.search(r"\b[0-9a-f]{64}\b", body) is None:
        errors.append("Provenance block has no 64-hex sha256")
    if re.search(r"\b\d{4}-\d{2}-\d{2}\b", body) is None:
        errors.append("Provenance block has no ISO date")
    if "PLACEHOLDER" in body:
        errors.append("Provenance block still has PLACEHOLDER")
    return errors


def check_1bb_included_has_evidence_rows(t1_rows, t2_rows, t3_rows, t4_rows, t6_rows=()):
    t2_rs = {r["rsID"] for r in t2_rows}
    t3_rs = {r["rsID"] for r in t3_rows}
    t4_rs = {r["rsID"] for r in t4_rows}
    t6_rs = {r["rsID or gene"] for r in t6_rows}
    errors = []
    for r in _live(t1_rows, "included", "reserve"):
        rs, cat = r["rsID"], r["category"]
        if cat == "carrier":
            if rs not in t2_rs:
                errors.append(f"{rs} health {r['decision']} has no T2 row")
            if rs not in t3_rs:
                errors.append(f"{rs} health {r['decision']} has no T3 row")
        elif cat == "trait":
            if rs not in t4_rs and rs not in t6_rs:
                errors.append(f"{rs} trait {r['decision']} has no T4 row and no T6 row")
    return errors


def check_1bb_evidence_index_ids(t1_rows, t2_rows, t3_rows, t4_rows, t5_rows, resolutions=()):
    pack_index = {r["rsID"]: set(split_ids(r["pack file index id"])) for r in t5_rows}
    bad = []

    def check(rs, ids):
        for i in ids:
            if not typed_id_ok(i):
                bad.append(f"{rs}: malformed typed id {i!r}")
            elif i not in pack_index.get(rs, set()):
                bad.append(f"{rs}: {i} is not in the T5 pack file index id cell")

    for r in t1_rows:
        check(r["rsID"], split_ids(r["sources (typed ids)"]))
    for r in t2_rows:
        if r["resolution"] != "-":
            check(r["rsID"], [r["resolution"]])
    for r in t3_rows:
        check(r["rsID"], t3_typed_ids(r["inheritance sources (typed ids)"]))
    for r in t4_rows:
        check(r["rsID"], [r["orientation source"], r["cohort source"]])
    for r in resolutions:  # RC-1.2: the strand resolution sources are typed sources in the pack
        check(r["rsID"], split_ids(r["evidence sources (typed ids)"]) + split_ids(r["data-side source"]))
    return bad


def check_1bb_method_sections_hash(text):
    digest = hashlib.sha256(_method_sections_text(text).encode("utf-8")).hexdigest()
    if digest == METHOD_HASH_1BA:
        return []
    return [f"method sections changed: sha256 {digest} != {METHOD_HASH_1BA}"]


def _run_1b_b_char(attempt):
    def method_sections_unchanged_since_1ba():
        errors = check_1bb_method_sections_hash(read_doc())
        _require("; ".join(errors), not errors)
        return True
    attempt("R1B.char_method_sections_unchanged_since_1BA", method_sections_unchanged_since_1ba)


def _run_1b_b(attempt):
    """Ticket 1B-B data-completeness gates on the real document; each runs the
    same pure checker the invented fixtures below exercise (ticket r52, O-6)."""
    def gate(name, fn):
        def body():
            text = read_doc()
            tables = doc_tables(text)
            errors = fn(text, tables)
            _require(name + ": " + "; ".join(errors), not errors)
            return True
        attempt(name, body)

    gate("R1B.pool_rows_complete", lambda x, t: check_1bb_pool_rows_complete(t["T1"]))
    gate("R1B.draft_non_autosomal_candidates_excluded",
         lambda x, t: check_1bb_non_autosomal_excluded(t["T1"]))
    # pin move r241 item 1 (owner answer C1): the T1 rows of the entries staged in the fast-track file are not counted
    gate("R1B.included_count_within_goal", lambda x, t: real_included_count_errors(t["T1"]))
    gate("R1B.reserves_per_group_bound", lambda x, t: check_1bb_reserves_per_group_bound(t["T1"]))
    gate("R1B.provenance_block_complete", lambda x, t: check_1bb_provenance_block(x))
    gate("R1B.every_included_has_t2_t3_or_t4_row",
         lambda x, t: check_1bb_included_has_evidence_rows(t["T1"], t["T2"], t["T3"], t["T4"], t6_rows(x)))
    gate("R1B.evidence_index_ids_resolvable",
         lambda x, t: check_1bb_evidence_index_ids(t["T1"], t["T2"], t["T3"], t["T4"], t["T5"],
                                                   strand_resolution_rows(x)))


# --- invented fixtures for the 1B-B gates (ticket r52, O-6). Each family proves
# the pure checker accepts a valid invented document and rejects a named bad
# state; no pack data is read (the method-hash positive is the real document).
def _1bb_syn_t1(rs, **kw):
    base = {"rsID": rs, "gene": "GENEZ", "chrom (GRCh37)": "1",
            "label used in report": "Invented label", "result type": "trait", "category": "trait",
            "effect allele (fwd, GRCh37)": "-", "direction/meaning": "not applicable",
            "build/strand": "-", "assayability_status": "unknown-provisional",
            "assayability_source": "-", "sources (typed ids)": f"dbsnp:{rs}",
            "retrieved (UTC date)": "2026-11-09", "rationale": "invented",
            "limitations": "invented", "decision": "excluded",
            "reason code": "no-independent-confirmation"}
    base.update(kw)
    return base


def _1bb_syn_pool_t1():
    rows = []
    for rs in POOL_RSIDS:
        if rs in NON_AUTOSOMAL_POOL:
            rows.append(_1bb_syn_t1(rs, **{"chrom (GRCh37)": "X", "sources (typed ids)": "-",
                                           "decision": "excluded",
                                           "reason code": "non-autosomal-out-of-scope"}))
        else:
            rows.append(_1bb_syn_t1(rs))
    return rows


def _1bb_syn_doc(t1=(), t2=(), t3=(), t4=(), t5=(), prov=None,
                 method=("## Method", "", "invented method text", "")):
    def tbl(header, rows):
        return _table_md(header, [[r[c] for c in header] for r in rows])
    parts = list(method) + ["## Tables", "",
                            tbl(T1_HEADER, t1), tbl(T2_HEADER, t2), tbl(T3_HEADER, t3),
                            tbl(T4_HEADER, t4), tbl(T5_HEADER, t5),
                            "## Provenance block", ""]
    if prov is None:
        prov = ["- Evidence pack ids: " + " ".join(PACK_IDS),
                "- Pack manifest sha256: " + "a" * 64,
                "- Retrieval dates (UTC, ISO): 2026-11-09"]
    parts += list(prov)
    return "\n".join(parts) + "\n"


def _run_1b_b_syn(attempt):
    def run(name, fn):
        attempt(f"R1B.syn_1bb_{name}", fn)

    def pool_accepts():
        _require("pool positive fixture must pass",
                 not check_1bb_pool_rows_complete(_1bb_syn_pool_t1()))
        return True
    run("pool_rows_complete_accepts", pool_accepts)

    def pool_rejects_missing():
        _has(check_1bb_pool_rows_complete(_1bb_syn_pool_t1()[:-1]), "missing pool rows", "pool")
        return True
    run("pool_rows_complete_rejects_missing", pool_rejects_missing)

    def pool_rejects_extra():
        _has(check_1bb_pool_rows_complete(_1bb_syn_pool_t1() + [_1bb_syn_t1("rs9009999")]),
             "non-pool rows", "pool")
        return True
    run("pool_rows_complete_rejects_extra", pool_rejects_extra)

    def pool_rejects_duplicate():
        _has(check_1bb_pool_rows_complete(_1bb_syn_pool_t1() + [_1bb_syn_t1(POOL_RSIDS[0])]),
             "duplicate rows", "pool")
        return True
    run("pool_rows_complete_rejects_duplicate", pool_rejects_duplicate)

    def nonaut_accepts():
        _require("non-autosomal positive fixture",
                 not check_1bb_non_autosomal_excluded(_1bb_syn_pool_t1()))
        return True
    run("non_autosomal_accepts", nonaut_accepts)

    def nonaut_rejects_kept():
        rows = _1bb_syn_pool_t1()
        next(r for r in rows if r["rsID"] == NON_AUTOSOMAL_POOL[0]).update(
            {"decision": "included", "reason code": "-"})
        _has(check_1bb_non_autosomal_excluded(rows), "expected excluded", "non-autosomal")
        return True
    run("non_autosomal_rejects_kept", nonaut_rejects_kept)

    def nonaut_rejects_wrong_code():
        rows = _1bb_syn_pool_t1()
        next(r for r in rows if r["rsID"] == NON_AUTOSOMAL_POOL[0])["reason code"] = "ancestry-informative"
        _has(check_1bb_non_autosomal_excluded(rows), "expected non-autosomal-out-of-scope",
             "non-autosomal")
        return True
    run("non_autosomal_rejects_wrong_code", nonaut_rejects_wrong_code)

    def _included_rows(n):
        return [_1bb_syn_t1(f"rs90000{i:02d}", category="carrier", result_type="carrier_status",
                            decision="included", **{"reason code": "-"}) for i in range(n)]

    def _reserve_rows(n):
        return [_1bb_syn_t1(f"rs90001{i:02d}", category="carrier", result_type="carrier_status",
                            decision="reserve", **{"reason code": "-"}) for i in range(n)]

    def goal_accepts():
        # pin move r255 item 3 (D-1): the synthetic rows are carriers, whose bound is CARRIER_BOUND (was GOAL_BOUND)
        _require("goal positive fixture",
                 not check_1bb_included_count_within_goal(_included_rows(CARRIER_BOUND)))
        return True
    run("included_count_accepts_bound", goal_accepts)

    def goal_rejects_over():
        _has(check_1bb_included_count_within_goal(_included_rows(CARRIER_BOUND + 1)),
             f"bound is {CARRIER_BOUND}", "goal")
        return True
    run("included_count_rejects_over_bound", goal_rejects_over)

    def reserves_accepts():
        _require("reserve positive fixture",
                 not check_1bb_reserves_per_group_bound(_reserve_rows(RESERVE_BOUND)))
        return True
    run("reserves_accepts_bound", reserves_accepts)

    def reserves_rejects_over():
        _has(check_1bb_reserves_per_group_bound(_reserve_rows(RESERVE_BOUND + 1)),
             f"0..{RESERVE_BOUND}", "reserve")
        return True
    run("reserves_rejects_over_bound", reserves_rejects_over)

    def prov_accepts():
        _require("provenance positive fixture", not check_1bb_provenance_block(_1bb_syn_doc()))
        return True
    run("provenance_accepts", prov_accepts)

    def prov_rejects_missing_pack():
        prov = ["- Evidence pack ids: " + " ".join(PACK_IDS[:-1]),
                "- sha256 " + "a" * 64, "- date 2026-11-09"]
        _has(check_1bb_provenance_block(_1bb_syn_doc(prov=prov)), "does not name", "provenance")
        return True
    run("provenance_rejects_missing_pack", prov_rejects_missing_pack)

    def prov_rejects_no_sha():
        prov = ["- Evidence pack ids: " + " ".join(PACK_IDS), "- date 2026-11-09"]
        _has(check_1bb_provenance_block(_1bb_syn_doc(prov=prov)), "no 64-hex sha256", "provenance")
        return True
    run("provenance_rejects_no_sha", prov_rejects_no_sha)

    def prov_rejects_no_date():
        prov = ["- Evidence pack ids: " + " ".join(PACK_IDS), "- sha256 " + "a" * 64]
        _has(check_1bb_provenance_block(_1bb_syn_doc(prov=prov)), "no ISO date", "provenance")
        return True
    run("provenance_rejects_no_date", prov_rejects_no_date)

    def prov_rejects_placeholder():
        prov = ["- Evidence pack ids: " + " ".join(PACK_IDS), "PLACEHOLDER"]
        _has(check_1bb_provenance_block(_1bb_syn_doc(prov=prov)), "PLACEHOLDER", "provenance")
        return True
    run("provenance_rejects_placeholder", prov_rejects_placeholder)

    def evidence_accepts():
        t1 = [_1bb_syn_t1("rs9000001", category="carrier", result_type="carrier_status",
                          decision="included", **{"reason code": "-"})]
        t2 = [_t2("rs9000001", "A", "9001001=A/match/P/2", "9001001", "P", "2", "eligible")]
        t3 = [_t3("rs9000001", "AR", "one copy: carrier", "two copies: invented",
                  "genereviews:NBK900001")]
        _require("evidence positive fixture",
                 not check_1bb_included_has_evidence_rows(t1, t2, t3, []))
        return True
    run("included_has_evidence_accepts", evidence_accepts)

    def evidence_rejects_no_t2():
        t1 = [_1bb_syn_t1("rs9000001", category="carrier", result_type="carrier_status",
                          decision="included", **{"reason code": "-"})]
        t3 = [_t3("rs9000001", "AR", "one copy: carrier", "two copies: invented",
                  "genereviews:NBK900001")]
        _has(check_1bb_included_has_evidence_rows(t1, [], t3, []), "has no T2 row", "evidence")
        return True
    run("included_has_evidence_rejects_no_t2", evidence_rejects_no_t2)

    def evidence_rejects_no_t3():
        t1 = [_1bb_syn_t1("rs9000001", category="carrier", result_type="carrier_status",
                          decision="included", **{"reason code": "-"})]
        t2 = [_t2("rs9000001", "A", "9001001=A/match/P/2", "9001001", "P", "2", "eligible")]
        _has(check_1bb_included_has_evidence_rows(t1, t2, [], []), "has no T3 row", "evidence")
        return True
    run("included_has_evidence_rejects_no_t3", evidence_rejects_no_t3)

    def evidence_rejects_no_t4():
        t1 = [_1bb_syn_t1("rs9000001", category="trait", decision="included",
                          **{"reason code": "-"})]
        _has(check_1bb_included_has_evidence_rows(t1, [], [], []), "has no T4 row", "evidence")
        return True
    run("included_has_evidence_rejects_no_t4", evidence_rejects_no_t4)

    def ids_accept():
        t1 = [_1bb_syn_t1("rs9000001", **{"sources (typed ids)": "dbsnp:rs9000001"})]
        t5 = [_t5("rs9000001", "-", "dbsnp:rs9000001")]
        _require("ids positive fixture", not check_1bb_evidence_index_ids(t1, [], [], [], t5))
        return True
    run("evidence_ids_accepts", ids_accept)

    def ids_reject_absent():
        t1 = [_1bb_syn_t1("rs9000001", **{"sources (typed ids)": "dbsnp:rs9000001"})]
        t5 = [_t5("rs9000001", "-", "dbsnp:rs9009999")]
        _has(check_1bb_evidence_index_ids(t1, [], [], [], t5),
             "is not in the T5 pack file index id cell", "ids")
        return True
    run("evidence_ids_rejects_absent", ids_reject_absent)

    def ids_reject_malformed():
        t1 = [_1bb_syn_t1("rs9000001", **{"sources (typed ids)": "notatypedid"})]
        t5 = [_t5("rs9000001", "-", "dbsnp:rs9000001")]
        _has(check_1bb_evidence_index_ids(t1, [], [], [], t5), "malformed typed id", "ids")
        return True
    run("evidence_ids_rejects_malformed", ids_reject_malformed)

    def method_accepts_real():
        _require("method positive fixture (the real document)",
                 not check_1bb_method_sections_hash(read_doc()))
        return True
    run("method_sections_hash_accepts_real", method_accepts_real)

    def method_rejects_changed():
        text = _1bb_syn_doc(method=("## Method", "", "an invented rewritten method", ""))
        _has(check_1bb_method_sections_hash(text), "method sections changed", "method")
        return True
    run("method_sections_hash_rejects_changed", method_rejects_changed)


def _run_1b_b_r55(attempt):
    """Ticket r55 (D-54-1..4): the attributing-RCV stars rule and the alias-file
    synonyms. The considered-records grammar is VCV-scoped and carries no
    RCV-stars column, so the checker cannot see RCV-level stars independently;
    the T2 `stars` cell is checked against the stars recorded for the attributing
    item (the only place the checker can see them)."""

    def t2_stars_must_not_exceed_attributing_record():
        cell = "9001001=A/match/P/2"
        good = _claim(cell, "eligible", "9001001", "P", "2")
        _clean(check_pair_row(good, "carrier_status", "A"), "stars equal the attributing record")
        over = _claim(cell, "eligible", "9001001", "P", "3")
        _has(check_pair_row(over, "carrier_status", "A"), "row-stars",
             "T2 stars exceed the attributing record")
        return True
    attempt("R1B.syn_1bb_r55_t2_stars_must_not_exceed_attributing_record",
            t2_stars_must_not_exceed_attributing_record)

    def attributing_record_below_two_stars():
        _expect("9001001=A/match/P/1", "carrier_status", "excluded:insufficient-review-status", "P", 1)
        _expect("9001001=A/match/P/0", "carrier_status", "excluded:insufficient-review-status", "P", 0)
        _expect("9001001=A/match/P/2", "carrier_status", "eligible", "P", 2)
        return True
    attempt("R1B.syn_1bb_r55_attributing_record_below_two_stars",
            attributing_record_below_two_stars)

    def alias_matcher_new_synonyms():
        import evidence
        aliases = evidence.load_aliases(ALIASES_PATH)
        for text, label in (("Hb SS disease", "sickle cell disease"),
                            ("Hemochromatosis type 1", "hereditary hemochromatosis"),
                            ("Thrombophilia due to thrombin defect", "prothrombin thrombophilia")):
            _require(f"{text!r} must match {label!r}",
                     evidence.condition_matches(text, label, aliases))
        for text in ("Congenital prothrombin deficiency", "prothrombin deficiency",
                     "factor ii deficiency"):
            _require(f"{text!r} must not match 'prothrombin thrombophilia'",
                     not evidence.condition_matches(text, "prothrombin thrombophilia", aliases))
        return True
    attempt("R1B.syn_1bb_r55_alias_matcher_synonyms", alias_matcher_new_synonyms)

    def real_health_rows_cite_attributing_rcv():
        text = read_doc()
        by = {r["rsID"]: r for r in doc_tables(text)["T1"]}
        want = {"rs334": "clinvar:rcv:RCV000016574",
                "rs1800562": "clinvar:rcv:RCV000000019",
                "rs1799963": "clinvar:rcv:RCV005419865"}
        absent = ("clinvar:rcv:RCV000205022", "clinvar:rcv:RCV000308358")
        for rs, rid in want.items():
            ids = split_ids(by[rs]["sources (typed ids)"])
            _require(f"{rs} must cite {rid}, has {ids}", rid in ids)
        for rs in ("rs1799963", "rs1800562"):
            ids = split_ids(by[rs]["sources (typed ids)"])
            _require(f"{rs} must not cite a wrong-attribution RCV, has {ids}",
                     not any(a in ids for a in absent))
        return True
    attempt("R1B.r55_health_rows_cite_attributing_rcv", real_health_rows_cite_attributing_rcv)


# =============================================================================
# Ticket 2C (snp-REL-B-BUILD-r58): curated evidence file, fail-closed release
# build, disease-only tier rule, complete dbSNP alleles. ADD-ONLY.
# =============================================================================
EVIDENCE_ALLOWED_KEYS = frozenset(("rsid", "condition", "clinvar_record",
                                   "significance", "review_status", "review_stars"))
KNOWN_AP_TERMS = ("drug response", "protective", "association", "affects", "other", "not provided")
STAR_TIER = {4: "established", 3: "established", 2: "replicated", 1: "single_study"}


def known_significance_group(term):
    """G-1 group for a recognised term; None for a term outside the vocabulary.

    Unlike `significance_group`, an unknown term is not the default AP.
    """
    t = (term or "").strip().lower()
    if t.startswith("conflicting"):
        return "CF"
    if t.startswith("pathogenic") or t.startswith("likely pathogenic"):
        return "P"
    if t.startswith("benign") or t.startswith("likely benign"):
        return "B"
    if t.startswith("uncertain significance"):
        return "U"
    if t.startswith("risk factor") or t.startswith("risk allele"):
        return "RF"
    if t in KNOWN_AP_TERMS:
        return "AP"
    return None


def check_evidence_file(evidence, targets, t1, t2, t5):
    """Check data/targets.release-evidence.json against the curation record.

    t1/t2/t5 are {rsid: row} maps; targets is the parsed targets object. One
    entry per included carrier target, no others (A-1).
    """
    import evidence as ev
    errors = []
    if not isinstance(evidence, dict):
        return _result(["shape: evidence file is not an object"], 0)
    # pin move r255 item 2: the merged evidence file carries the `pgx` tables block (checked by `check_pgx_tables`)
    for key in sorted(set(evidence) - {"_note", "panel_version", "entries", "pgx"}):
        errors.append(f"top_level_unknown_key: {key}")
    if not isinstance(evidence.get("_note"), str):
        errors.append("shape: _note missing")
    if evidence.get("panel_version") != "0.7.0":
        errors.append(f"shape: panel_version {evidence.get('panel_version')!r}")
    entries = evidence.get("entries")
    if not isinstance(entries, list):
        return _result(errors + ["shape: entries is not a list"], 0)
    carrier = {e.get("rsid"): e for e in targets.get("variants", []) if e.get("category") == "carrier"}
    non_carrier = {e.get("rsid"): e for e in targets.get("variants", []) if e.get("category") != "carrier"}
    by_rsid = {}
    for i, entry in enumerate(entries):
        if not isinstance(entry, dict):
            errors.append(f"shape: entries[{i}] is not an object")
            continue
        for key in sorted(set(entry) - EVIDENCE_ALLOWED_KEYS):
            errors.append(f"unknown_key: entries[{i}] has {key}")
        rs = entry.get("rsid")
        record = entry.get("clinvar_record")
        if not isinstance(record, str) or not re.fullmatch(r"clinvar:rcv:RCV\d+", record):
            errors.append(f"record_type: {rs} must identify an RCV")
        if rs in by_rsid:
            errors.append(f"duplicate_entry: {rs}")
        by_rsid[rs] = entry
    for rs in by_rsid:
        if rs in carrier:
            continue
        errors.append(f"trait_entry: {rs} is not a carrier target" if rs in non_carrier
                      else f"extra_entry: {rs} is not a target")
    for rs in carrier:
        if rs not in by_rsid:
            errors.append(f"missing_entry: {rs} has no evidence entry")
    for rs, entry in by_rsid.items():
        row, pair = t1.get(rs), t2.get(rs)
        if row is None:
            continue
        if entry.get("condition") != row["label used in report"]:
            errors.append(f"wrong_condition: {rs} {entry.get('condition')!r} != "
                          f"{row['label used in report']!r}")
        rec = entry.get("clinvar_record")
        inv = t5.get(rs)
        srcs = set(split_ids(row["sources (typed ids)"]))
        inv_ids = set(split_ids(inv["pack file index id"])) if inv else set()
        if rec not in srcs or rec not in inv_ids:
            errors.append(f"uncited_record: {rs} {rec!r} is not in the T1 sources and the T5 index")
        if pair is None:
            continue
        if str(entry.get("review_stars")) != pair["stars"]:
            errors.append(f"stars_mismatch: {rs} {entry.get('review_stars')!r} != T2 {pair['stars']!r}")
        if entry.get("review_status") != pair["matched review status"]:
            errors.append(f"status_mismatch: {rs} {entry.get('review_status')!r} != "
                          f"T2 {pair['matched review status']!r}")
        status_stars = ev.review_stars(entry.get("review_status"))
        if status_stars != entry.get("review_stars"):
            errors.append(f"stars_status_inconsistent: {rs} status -> {status_stars}, "
                          f"entry {entry.get('review_stars')!r}")
        group = known_significance_group(entry.get("significance"))
        if group is None:
            errors.append(f"unknown_significance: {rs} {entry.get('significance')!r}")
        elif group != pair["matched significance"]:
            errors.append(f"group_mismatch: {rs} {group} != T2 {pair['matched significance']!r}")
    return _result(errors, len(by_rsid))


def _evidence_world():
    target = {"rsid": "rs9000002", "gene": "GENEB", "condition": "Example condition one",
              "category": "carrier", "result_type": "carrier_status",
              "effect_allele": "G", "assayability": "snp", "strand": "forward"}
    targets = {"_note": "invented", "panel_version": "0.7.0", "genome_build": "GRCh37",
               "strand": "forward", "variants": [target]}
    t1 = {"rs9000002": {"rsID": "rs9000002", "label used in report": "Example condition one",
                        "sources (typed ids)":
                            "dbsnp:rs9000002;clinvar:vcv:9001001;clinvar:rcv:RCV900000001"}}
    t2 = {"rs9000002": {"matched significance": "P", "stars": "2",
                        "matched review status": "criteria provided, multiple submitters, no conflicts"}}
    t5 = {"rs9000002": {"pack file index id":
                        "dbsnp:rs9000002;clinvar:vcv:9001001;clinvar:rcv:RCV900000001"}}
    evidence = {"_note": "invented", "panel_version": "0.7.0", "entries": [
        {"rsid": "rs9000002", "condition": "Example condition one",
         "clinvar_record": "clinvar:rcv:RCV900000001", "significance": "Pathogenic",
         "review_status": "criteria provided, multiple submitters, no conflicts", "review_stars": 2}]}
    return {"evidence": evidence, "targets": targets, "t1": t1, "t2": t2, "t5": t5}


def _check_evidence(w):
    return check_evidence_file(w["evidence"], w["targets"], w["t1"], w["t2"], w["t5"])


def _assoc_for(sig, stars, result_type, category="carrier"):
    # Ticket 2D: build_panel now rejects the off-table (carrier, trait) pair that
    # this tier matrix exercises, so derive through evidence.derive_association
    # directly. The tier depends only on result_type; every matrix assertion is
    # unchanged.
    import evidence
    cv = {"significance": sig, "review_stars": stars}
    return evidence.derive_association(category, cv, None, True, result_type)


def _run_r58(attempt):
    def evidence_accepts():
        res = _check_evidence(_evidence_world())
        _clean(res, "evidence file positive fixture")
        _require("an accepted file must count its entries", res.rows_checked == 1)
        return True
    attempt("R2C.syn_evidence_accepts", evidence_accepts)

    def evidence_rejects(mutate, code, name):
        w = _evidence_world()
        mutate(w)
        _has(_check_evidence(w), code, name)
        return True

    def record_cited_but_not_in_t5(w):
        record = "clinvar:rcv:RCV900000009"
        w["evidence"]["entries"][0]["clinvar_record"] = record
        w["t1"]["rs9000002"]["sources (typed ids)"] += ";" + record
    for defect, mutate, code in (
            ("missing_entry", lambda w: w["evidence"].update(entries=[]), "missing_entry"),
            ("extra_entry", lambda w: w["evidence"]["entries"].append(
                dict(w["evidence"]["entries"][0], rsid="rs9000099")), "extra_entry"),
            ("trait_entry", lambda w: (w["targets"]["variants"].append(
                {"rsid": "rs9000001", "category": "trait", "result_type": "trait"}),
                w["evidence"]["entries"].append(
                    dict(w["evidence"]["entries"][0], rsid="rs9000001"))), "trait_entry"),
            ("wrong_condition", lambda w: w["evidence"]["entries"][0].update(
                condition="Unrelated condition"), "wrong_condition"),
            ("uncited_record", lambda w: w["evidence"]["entries"][0].update(
                clinvar_record="clinvar:rcv:RCV900000002"), "uncited_record"),
            ("stars_mismatch", lambda w: w["evidence"]["entries"][0].update(
                review_stars=3, review_status="reviewed by expert panel"), "stars_mismatch"),
            ("group_mismatch", lambda w: w["evidence"]["entries"][0].update(
                significance="Benign"), "group_mismatch"),
            ("stars_status_inconsistent", lambda w: w["evidence"]["entries"][0].update(
                review_stars=3), "stars_status_inconsistent"),
            ("status_mismatch", lambda w: w["evidence"]["entries"][0].update(
                review_status="reviewed by expert panel"), "status_mismatch"),
            ("unknown_key", lambda w: w["evidence"]["entries"][0].update(extra="x"), "unknown_key"),
            ("unknown_significance", lambda w: w["evidence"]["entries"][0].update(
                significance="banana"), "unknown_significance"),
            ("wrong_record_type", lambda w: w["evidence"]["entries"][0].update(
                clinvar_record="clinvar:vcv:9001001"), "record_type"),
            ("top_level_unknown_key", lambda w: w["evidence"].update(extra="x"),
             "top_level_unknown_key"),
            ("duplicate_entry", lambda w: w["evidence"]["entries"].append(
                dict(w["evidence"]["entries"][0])), "duplicate_entry"),
            ("record_not_in_t5", record_cited_but_not_in_t5, "uncited_record")):
        attempt(f"R2C.syn_evidence_rejects_{defect}", lambda m=mutate, c=code, n=defect:
                evidence_rejects(m, c, n))

    def evidence_file_matches_curation():
        text = read_doc()
        tables = doc_tables(text)
        t1 = {r["rsID"]: r for r in tables["T1"]}
        t2 = {r["rsID"]: r for r in tables["T2"]}
        t5 = {r["rsID"]: r for r in tables["T5"]}
        path = os.path.join(DATA, "targets.release-evidence.json")
        _require(f"{path} missing", os.path.exists(path))
        with open(path, encoding="utf-8") as fh:
            evidence = json.load(fh)
        res = check_evidence_file(evidence, read_targets(), t1, t2, t5)
        print(f"  rows_checked={res.rows_checked} R2C.evidence_file_matches_curation")
        _require("; ".join(res), not res)
        _require("the evidence gate must check at least one entry", res.rows_checked > 0)
        return True
    attempt("R2C.evidence_file_matches_curation", evidence_file_matches_curation)

    def build_uses_curated_evidence():
        import build_panel
        targets = {"variants": [{"rsid": "rs9000002", "gene": "GENEB", "condition": "Example condition one",
                                 "category": "carrier", "result_type": "carrier_status",
                                 "effect_allele": "G", "assayability": "snp"}]}
        agg = {"rs9000002": {"significance": "drug response", "review_stars": 3,
                             "review_status_text": "reviewed by expert panel",
                             "source_version": "ClinVar test", "phenotype": "Warfarin response"}}
        curated = {"rs9000002": {"rsid": "rs9000002", "condition": "Example condition one",
                                 "clinvar_record": "clinvar:rcv:RCV900000001",
                                 "significance": "Pathogenic",
                                 "review_status": "criteria provided, multiple submitters, no conflicts",
                                 "review_stars": 2}}
        v = build_panel.build(targets, sources=[], clinvar=agg, curated=curated)["variants"][0]
        return (v["clinvar"] == {"significance": "Pathogenic", "review_stars": 2,
                                 "review_status_text": "criteria provided, multiple submitters, no conflicts",
                                 "source_version": "curated clinvar:rcv:RCV900000001"}
                and v["association"] == "replicated")
    attempt("R2C.build_uses_curated_evidence", build_uses_curated_evidence)

    def build_fails_carrier_without_entry():
        import build_panel
        targets = {"variants": [{"rsid": "rs9000002", "gene": "G", "condition": "C",
                                 "category": "carrier", "result_type": "carrier_status",
                                 "effect_allele": "A", "assayability": "snp"}]}
        try:
            build_panel.build(targets, sources=[], clinvar={}, curated={})
        except ValueError as exc:
            return "rs9000002" in str(exc)
        except Exception:  # noqa: BLE001
            return False
        return False
    attempt("R2C.build_fails_carrier_without_entry", build_fails_carrier_without_entry)

    def build_fails_mismatched_entry():
        import build_panel
        targets = {"variants": [{"rsid": "rs9000002", "gene": "G", "condition": "C",
                                 "category": "carrier", "result_type": "carrier_status",
                                 "effect_allele": "A", "assayability": "snp"}]}
        curated = {"rs9000002": {"rsid": "rs9000002", "condition": "A different condition",
                                 "clinvar_record": "clinvar:rcv:RCV900000001",
                                 "significance": "Pathogenic", "review_status": "x", "review_stars": 2}}
        try:
            build_panel.build(targets, sources=[], clinvar={}, curated=curated)
        except ValueError as exc:
            return "rs9000002" in str(exc)
        except Exception:  # noqa: BLE001
            return False
        return False
    attempt("R2C.build_fails_mismatched_entry", build_fails_mismatched_entry)

    def release_build_without_evidence_refuses():
        d = tempfile.mkdtemp()
        tp = os.path.join(d, "targets.json")
        op = os.path.join(d, "out.json")
        with open(tp, "w") as fh:
            json.dump({"variants": [{"rsid": "rs9000002", "gene": "G", "condition": "C",
                                     "category": "carrier", "result_type": "carrier_status",
                                     "effect_allele": "A", "assayability": "snp"}]}, fh)
        proc = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "build_panel.py"),
                               "--targets", tp, "-o", op], cwd=ROOT, capture_output=True, text=True)
        return (proc.returncode != 0 and not os.path.exists(op)
                and "--curated-evidence" in proc.stderr)
    attempt("R2C.release_build_without_evidence_refuses", release_build_without_evidence_refuses)

    def release_build_mixed_targets_refuses():
        d = tempfile.mkdtemp()
        tp, op = os.path.join(d, "targets.json"), os.path.join(d, "out.json")
        variants = [
            {"rsid": "rs9000002", "gene": "G", "condition": "C", "category": "carrier",
             "effect_allele": "A", "assayability": "snp"},
            {"rsid": "rs9000003", "gene": "G", "condition": "Trait", "category": "trait",
             "result_type": "trait", "effect_allele": "G", "assayability": "snp"},
        ]
        with open(tp, "w") as fh:
            json.dump({"variants": variants}, fh)
        proc = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "build_panel.py"),
                               "--targets", tp, "-o", op], cwd=ROOT, capture_output=True, text=True)
        return proc.returncode != 0 and not os.path.exists(op) and "--curated-evidence" in proc.stderr
    attempt("R2C.release_build_mixed_targets_refuses", release_build_mixed_targets_refuses)

    def build_without_flag_unchanged():
        out = os.path.join(tempfile.mkdtemp(), "panel.check.json")
        cmd = [sys.executable, os.path.join(ROOT, "tools", "build_panel.py"),
               "--targets", os.path.join(DATA, "targets.sample.json"),
               "--clinvar", os.path.join(ROOT, "fixtures", "sources", "clinvar.sample.tsv"),
               "--gnomad", os.path.join(ROOT, "fixtures", "sources", "gnomad.sample.vcf"),
               "-o", out]
        proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
        if proc.returncode != 0:
            return False
        with open(out) as fh:
            got = fh.read()
        with open(os.path.join(DATA, "panel.sample.json")) as fh:
            return got == fh.read()
    attempt("R2C.build_without_flag_unchanged", build_without_flag_unchanged)

    def tier_requires_disease_significance():
        for sig in ("drug response", "protective", "association", "other"):
            for stars in (3, 4):
                if _assoc_for(sig, stars, "carrier_status") != "unknown":
                    return False
        if _assoc_for("Pathogenic", 3, "carrier_status") != "established":
            return False
        if _assoc_for("risk factor", 3, "carrier_status") != "unknown":
            return False
        if _assoc_for("risk factor", 3, "risk_association") != "established":
            return False
        if _assoc_for("risk factor", 3, None) != "established":
            return False
        return True
    attempt("R2C.tier_requires_disease_significance", tier_requires_disease_significance)

    def tier_matrix():
        groups = {"P": "Pathogenic", "B": "Benign", "U": "Uncertain significance",
                  "RF": "risk factor", "AP": "drug response",
                  "CF": "Conflicting classifications of pathogenicity"}
        count = 0
        for g, term in groups.items():
            for rt in (None, "carrier_status", "risk_association", "trait"):
                for stars in range(5):
                    got = _assoc_for(term, stars, rt)
                    if g == "CF":
                        want = "conflicting"
                    elif g == "P":
                        want = STAR_TIER.get(stars) or "unknown"
                    elif g == "RF" and rt in (None, "risk_association"):
                        want = STAR_TIER.get(stars) or "unknown"
                    else:
                        want = "unknown"
                    _require(f"tier matrix {g}/{rt}/stars={stars}: got {got}, want {want}", got == want)
                    count += 1
        _require(f"tier matrix ran {count} cells, expected 120", count == 120)
        return True
    attempt("R2C.tier_matrix", tier_matrix)

    def _release_trait_panel(result_type_present):
        import build_panel
        entry = {"rsid": "rs9000088", "gene": "G", "condition": "Trait condition x",
                 "category": "trait", "effect_allele": "A", "assayability": "snp"}
        if result_type_present:
            entry["result_type"] = "trait"
        cv = {"rs9000088": {"significance": "Pathogenic", "review_stars": 3,
                            "review_status_text": "reviewed by expert panel",
                            "source_version": "aggregate ClinVar test",
                            "phenotype": "Trait condition x"}}
        return build_panel.build({"variants": [entry]}, sources=[], clinvar=cv)["variants"][0]

    def release_trait_clinvar_not_matched():
        v = _release_trait_panel(True)
        _require(f"release-format trait must stay unknown, got {v['association']!r}",
                 v["association"] == "unknown")
        return True
    attempt("R2C.release_trait_clinvar_not_matched", release_trait_clinvar_not_matched)

    def draft_trait_clinvar_matched_unchanged():
        v = _release_trait_panel(False)
        _require(f"DRAFT trait keeps today's matched ClinVar tier, got {v['association']!r}",
                 v["association"] == "established")
        return True
    attempt("R2C.draft_trait_clinvar_matched_unchanged", draft_trait_clinvar_matched_unchanged)

    def dbsnp_small_keeps_all_alternates():
        import fetch_reference
        data = {"primary_snapshot_data": {"placements_with_allele": [
            {"seq_id": "NC_000001.10", "alleles": [
                {"allele": {"spdi": {"deleted_sequence": "T", "inserted_sequence": "C", "position": 100}}},
                {"allele": {"spdi": {"deleted_sequence": "T", "inserted_sequence": "A", "position": 100}}},
                {"allele": {"spdi": {"deleted_sequence": "T", "inserted_sequence": "G", "position": 100}}},
                {"allele": {"spdi": {"deleted_sequence": "T", "inserted_sequence": "T", "position": 100}}}]}]}}
        orig = fetch_reference.http_get_json
        fetch_reference.http_get_json = lambda url, email=None, timeout=60: data
        try:
            got = fetch_reference.fetch_dbsnp_small(["rs9000001"], None)
        finally:
            fetch_reference.http_get_json = orig
        return got.get("rs9000001") == ("1", 101, "T", ["C", "A", "G"])
    attempt("R2C.dbsnp_small_keeps_all_alternates", dbsnp_small_keeps_all_alternates)

    def load_dbsnp_tsv_reads_alternate_alleles():
        import build_panel
        p = os.path.join(tempfile.mkdtemp(), "dbsnp.tsv")
        with open(p, "w") as fh:
            fh.write("rsid\tchromosome\tposition\treference_allele\talternate_allele\talternate_alleles\n")
            fh.write("rs9000001\t1\t100\tT\tC\tC,A,G\n")
            fh.write("rs9000002\t1\t200\tG\tA\t\n")
        got = build_panel.load_dbsnp(p, {"rs9000001", "rs9000002"})
        return (got["rs9000001"].get("alternate_alleles") == ["C", "A", "G"]
                and got["rs9000001"]["alternate_allele"] == "C"
                and got["rs9000002"].get("alternate_alleles") == ["A"])
    attempt("R2C.load_dbsnp_tsv_reads_alternate_alleles", load_dbsnp_tsv_reads_alternate_alleles)

    def load_dbsnp_tsv_legacy_header():
        import build_panel
        p = os.path.join(tempfile.mkdtemp(), "dbsnp-legacy.tsv")
        with open(p, "w") as fh:
            fh.write("rsid\tchromosome\tposition\treference_allele\talternate_allele\n")
            fh.write("rs9000003\t1\t300\tT\tG\n")
        rec = build_panel.load_dbsnp(p, {"rs9000003"})["rs9000003"]
        _require(f"legacy TSV must keep the singular alternate, got {rec.get('alternate_alleles')!r}",
                 rec["alternate_allele"] == "G" and rec.get("alternate_alleles") == ["G"])
        return True
    attempt("R2C.load_dbsnp_tsv_legacy_header", load_dbsnp_tsv_legacy_header)

    def load_dbsnp_vcf_keeps_all_alts():
        import build_panel
        p = os.path.join(tempfile.mkdtemp(), "dbsnp.vcf")
        with open(p, "w") as fh:
            fh.write("##fileformat=VCFv4.2\n")
            fh.write("#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\n")
            fh.write("1\t100\trs9000001\tT\tC,A,G\t.\tPASS\t.\n")
        rec = build_panel.load_dbsnp(p, {"rs9000001"})["rs9000001"]
        return rec.get("alternate_alleles") == ["C", "A", "G"] and rec["alternate_allele"] == "C"
    attempt("R2C.load_dbsnp_vcf_keeps_all_alts", load_dbsnp_vcf_keeps_all_alts)

    def panel_alternate_is_effect_when_alternate():
        import build_panel
        targets = {"variants": [{"rsid": "rs9000001", "gene": "G", "condition": "C",
                                 "category": "carrier",
                                 "effect_allele": "A", "assayability": "snp"}]}
        dbsnp = {"rs9000001": {"chromosome": "1", "position": 100, "reference_allele": "T",
                               "alternate_allele": "C", "alternate_alleles": ["C", "A", "G"]}}
        v = build_panel.build(targets, sources=[], dbsnp=dbsnp)["variants"][0]
        return v.get("alternate_allele") == "A" and v.get("alternate_alleles") == ["C", "A", "G"]
    attempt("R2C.panel_alternate_is_effect_when_alternate", panel_alternate_is_effect_when_alternate)

    def panel_alternate_first_when_effect_is_reference():
        import build_panel
        targets = {"variants": [{"rsid": "rs9000001", "gene": "G", "condition": "C",
                                 "category": "carrier",
                                 "effect_allele": "T", "assayability": "snp"}]}
        dbsnp = {"rs9000001": {"chromosome": "1", "position": 100, "reference_allele": "T",
                               "alternate_allele": "C", "alternate_alleles": ["C", "A", "G"]}}
        v = build_panel.build(targets, sources=[], dbsnp=dbsnp)["variants"][0]
        return v.get("alternate_allele") == "C"
    attempt("R2C.panel_alternate_first_when_effect_is_reference", panel_alternate_first_when_effect_is_reference)


def _run_r58_char(attempt):
    """Ticket 2C C0: pin behavior this work must not change."""
    def panel_sample_reproduces():
        out = os.path.join(tempfile.mkdtemp(), "panel.check.json")
        cmd = [sys.executable, os.path.join(ROOT, "tools", "build_panel.py"),
               "--targets", os.path.join(DATA, "targets.sample.json"),
               "--clinvar", os.path.join(ROOT, "fixtures", "sources", "clinvar.sample.tsv"),
               "--gnomad", os.path.join(ROOT, "fixtures", "sources", "gnomad.sample.vcf"),
               "-o", out]
        proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
        if proc.returncode != 0:
            return False
        with open(out) as fh:
            got = fh.read()
        with open(os.path.join(DATA, "panel.sample.json")) as fh:
            want = fh.read()
        return got == want
    attempt("R2C.char_panel_sample_reproduces", panel_sample_reproduces)

    def legacy_associations_unchanged():
        with open(os.path.join(DATA, "panel.sample.json")) as fh:
            panel = json.load(fh)
        got = {v["rsid"]: v["association"] for v in panel["variants"] if v.get("rsid")}
        want = {"rs4988235": "established", "rs6025": "established", "rs429358": "none",
                "rs80357906": "established", "rs1800562": "established", "rs1799945": "conflicting",
                "rs1333049": "single_study", "rs121918897": "single_study", "rs113993960": "established"}
        return got == want
    attempt("R2C.char_legacy_associations_unchanged", legacy_associations_unchanged)

    def conflicting_tier_unchanged():
        import evidence
        return (evidence.clinvar_tier("Conflicting interpretations of pathogenicity", 1) == "conflicting"
                and evidence.clinvar_tier("Conflicting classifications of pathogenicity", 3) == "conflicting")
    attempt("R2C.char_conflicting_tier_unchanged", conflicting_tier_unchanged)


def _run_r61(attempt):
    """Ticket 2D: a release-format build plus an annotation carries the curated
    result_type and effect_allele from data/targets.release.json into findings."""

    def release_path_findings_carry_target_fields():
        # pin move r255 item 2: the nine-entry targets and evidence (D-6); the merged files hold pgx entries that this
        # three-coordinate cache cannot place
        targets = r255_nine_targets()
        want = {v["rsid"]: (v["result_type"], v["effect_allele"]) for v in targets["variants"]}
        coords = {
            "rs1800562": ("6", 26093141, "G", "A"),
            "rs1799963": ("11", 46761055, "G", "A"),
            "rs6025": ("1", 169519049, "C", "T"),
        }
        d = tempfile.mkdtemp()
        targets_path, evidence_path = os.path.join(d, "targets.json"), os.path.join(d, "evidence.json")
        for path, obj in ((targets_path, targets), (evidence_path, r255_nine_evidence())):
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(obj, fh, indent=2)
        cache = os.path.join(d, "cache")
        os.makedirs(cache)
        with open(os.path.join(cache, "dbsnp.tsv"), "w", encoding="utf-8") as fh:
            fh.write("rsid\tchromosome\tposition\treference_allele\talternate_allele\talternate_alleles\n")
            for rsid, (chrom, pos, ref, alt) in coords.items():
                fh.write(f"{rsid}\t{chrom}\t{pos}\t{ref}\t{alt}\t{alt}\n")
        panel_path = os.path.join(d, "panel.json")
        # v0.6.0 S2: the pass-through of result_type in a three-placement cache; it never carried content
        code, error = _s2_build_in_process(["--targets", targets_path, "--curated-evidence", evidence_path,
                                            "--cache", cache, "-o", panel_path], S2_EMPTY_LIST)
        _require(f"release build exits 0, stderr={error!r}", code == 0)
        with open(panel_path, encoding="utf-8") as fh:
            panel = json.load(fh)
        for v in panel["variants"]:
            _require(f"panel variant {v['rsid']} carries its result_type pass-through",
                     v.get("result_type") == want[v["rsid"]][0])
        raw_path = os.path.join(d, "raw.txt")
        lines = ["#synthetic raw data for tests",
                 "#Data was collected using AncestryDNA array version: V2.0",
                 "#using human reference build 37.1 coordinates.",
                 "rsid\tchromosome\tposition\tallele1\tallele2"]
        for rsid, (chrom, pos, ref, alt) in coords.items():
            lines.append(f"{rsid}\t{chrom}\t{pos}\t{alt}\t{ref}")
        with open(raw_path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
        out_path = os.path.join(d, "findings.json")
        ann = subprocess.run(
            [sys.executable, os.path.join(ROOT, "stage2", "annotate.py"),
             raw_path, panel_path, "-o", out_path, "--aliases", os.path.join(d, "none.json")],
            cwd=ROOT, capture_output=True, text=True)
        _require(f"annotate exits 0, stderr={ann.stderr!r}", ann.returncode == 0)
        with open(out_path, encoding="utf-8") as fh:
            doc = json.load(fh)
        _require(f"release findings are 1.2.0, got {doc['schema_version']!r}",
                 doc["schema_version"] == "1.2.0")
        by = {f["rsid"]: f for f in doc["findings"]}
        for rsid, (rt, ea) in want.items():
            _require(f"{rsid} finding carries result_type {rt!r}, got {by[rsid].get('result_type')!r}",
                     by[rsid].get("result_type") == rt)
            _require(f"{rsid} finding carries effect_allele {ea!r}, got {by[rsid].get('effect_allele')!r}",
                     by[rsid].get("effect_allele") == ea)
        return True
    attempt("R2D.release_path_findings_carry_target_fields", release_path_findings_carry_target_fields)


def _run_r64(attempt):
    """Ticket 2D fix round: build validation by key presence and tier integration."""
    curated = {"rs9000002": {"rsid": "rs9000002", "condition": "Example condition one",
                             "clinvar_record": "clinvar:rcv:RCV900000001",
                             "significance": "risk factor",
                             "review_status": "criteria provided, multiple submitters, no conflicts",
                             "review_stars": 3}}

    def null_result_type_curated_carrier_rejected():
        import build_panel
        target = {"rsid": "rs9000002", "gene": "GENEB", "condition": "Example condition one",
                  "category": "carrier", "result_type": None, "effect_allele": "G",
                  "assayability": "snp"}
        try:
            build_panel.build({"variants": [target]}, sources=[], curated=curated)
        except ValueError as exc:
            return "rs9000002" in str(exc)
        except Exception:  # noqa: BLE001
            return False
        return False
    attempt("R63.null_result_type_curated_carrier_rejected", null_result_type_curated_carrier_rejected)

    def build_result_type_reaches_tier():
        import build_panel
        for rt, want in (("carrier_status", "unknown"), ("risk_association", "established")):
            target = {"rsid": "rs9000002", "gene": "GENEB", "condition": "Example condition one",
                      "category": "carrier", "result_type": rt, "effect_allele": "G",
                      "assayability": "snp"}
            got = build_panel.build({"variants": [target]}, sources=[], curated=curated)["variants"][0]
            _require(f"build tier for {rt} is {want}", got["association"] == want)
        return True
    attempt("R63.build_result_type_reaches_tier", build_result_type_reaches_tier)

    def validation_with_explicit_association():
        import build_panel
        for rt in ("unknown_type", "carrier_status"):
            target = {"rsid": "rs9000002", "gene": "GENEB", "condition": "Example condition one",
                      "category": "trait", "result_type": rt, "association": "established",
                      "assayability": "snp"}
            try:
                build_panel.build({"variants": [target]}, sources=[])
            except ValueError as exc:
                _require("invalid target named", "rs9000002" in str(exc))
            else:
                return False
        return True
    attempt("R63.validation_with_explicit_association", validation_with_explicit_association)


# =============================================================================
# R2E: the committed release panel file and the synthetic end-to-end pipeline
# (ticket 2E, R-1 amendment: the built panel is data/targets.release-panel.json).
# =============================================================================
RELEASE_PANEL_REL = "data/targets.release-panel.json"
RELEASE_PANEL_PATH = os.path.join(ROOT, *RELEASE_PANEL_REL.split("/"))
EXCLUDED_CHROMOSOMES = frozenset(NON_AUTOSOMAL_NAMES)
PANEL_SOURCE_DEFAULTS = {
    "dbSNP": "b156", "ClinVar": "2026-09", "gnomAD": "v4.0", "GWAS Catalog": "2026-10",
}
DEFAULT_RETRIEVED_AT = "2026-10-01T00:00:00Z"
R2E_FIXTURES = ("raw.release.synthetic.txt", "raw.release.synthetic.states.txt")
# The plan's state table: per fixture rsID, (state, call zygosity).
R2E_EXPECTED = {
    "raw.release.synthetic.txt": {
        "rs1800562": ("detected", "het"),
        "rs1799963": ("detected", "hom_alt"),
        "rs6025": ("covered_reference", "hom_ref"),
        "rs1799807": ("detected", "het"),
        "rs121908529": ("not_covered", None),
        "rs185803104": ("detected", "hom_alt"),
        "rs180177314": ("detected", "het"),
        "rs11591147": ("detected", "het"),
        "rs10741657": ("detected", "het"),
    },
    "raw.release.synthetic.states.txt": {
        "rs1800562": ("covered_nocall", "unknown"),
        "rs1799963": ("covered_uninterpretable", "unknown"),
        "rs6025": ("not_covered", None),
        "rs1799807": ("covered_nocall", "unknown"),
        "rs121908529": ("covered_reference", "hom_ref"),
        "rs185803104": ("covered_uninterpretable", "unknown"),
        "rs180177314": ("covered_reference", "hom_ref"),
        "rs11591147": ("detected", "hom_alt"),
        "rs10741657": ("covered_nocall", "unknown"),
    },
}


def read_panel():
    _require(f"{RELEASE_PANEL_REL} missing", os.path.exists(RELEASE_PANEL_PATH))
    with open(RELEASE_PANEL_PATH, encoding="utf-8") as fh:
        try:
            return json.load(fh)
        except ValueError as exc:
            raise AssertionError(f"{RELEASE_PANEL_REL} is not valid JSON: {exc}")


def read_nine_panel():
    """The nine-entry base of the shipped panel (r255, D-6): the panel without the rsIDs of the staged files."""
    return r255_nine_entry_panel(read_panel())


def _fixture_path(name):
    return os.path.join(ROOT, "fixtures", name)


def _annotate_fixture(name, panel):
    sys.path.insert(0, os.path.join(ROOT, "stage2"))
    import annotate
    return annotate.build_findings(_fixture_path(name), panel, {})


def _release_e2e(name, panel):
    """annotate -> deterministic template IR -> validate_report; returns
    (findings doc, report IR, errors, findings path)."""
    import validate_report
    sys.path.insert(0, os.path.join(ROOT, "stage3"))
    import run as stage3_run
    doc = _annotate_fixture(name, panel)
    directory = tempfile.mkdtemp(prefix="r2e-e2e-")
    findings_path = os.path.join(directory, "findings.json")
    with open(findings_path, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=2)
    report = stage3_run.template_ir(doc, stage3_run.sha256_file(findings_path))
    errors, _ = validate_report.check(findings_path, report, findings=doc)
    return doc, report, errors, findings_path


def _run_r65(attempt):
    def panel_matches_targets():
        panel, targets = read_panel(), read_targets()
        pv = panel.get("variants", [])
        tv = targets.get("variants", [])
        _require("panel is not in release format", all("result_type" in v for v in pv))
        _require("panel/targets rsID sets differ",
                 {v["rsid"] for v in pv} == {t["rsid"] for t in tv})
        by_t = {t["rsid"]: t for t in tv}
        for v in pv:
            rs = v["rsid"]
            for key in ("chromosome", "position", "reference_allele", "alternate_allele",
                        "effect_allele", "category", "result_type", "gene", "condition"):
                _require(f"{rs} missing {key}", v.get(key) not in (None, ""))
            _require(f"{rs} association is {v.get('association')!r}",
                     v.get("association") not in (None, "", "unknown"))
            _require(f"{rs} effect_allele differs from targets",
                     v["effect_allele"] == by_t[rs]["effect_allele"])
            _require(f"{rs} chromosome differs from targets",
                     str(v["chromosome"]) == str(by_t[rs].get("chromosome", v["chromosome"]))
                     or "chromosome" not in by_t[rs])
            _require(f"{rs} result_type differs from targets",
                     v["result_type"] == by_t[rs]["result_type"])
        return True
    attempt("R2E.panel_matches_targets", panel_matches_targets)

    def panel_sources_not_defaults():
        panel = read_panel()
        sources = {s["source"]: s for s in panel.get("sources", [])}
        _require("panel sources incomplete: " + repr(sorted(sources)),
                 set(PANEL_SOURCE_DEFAULTS) <= set(sources))
        for name, default in PANEL_SOURCE_DEFAULTS.items():
            s = sources[name]
            _require(f"{name} release is the tool default {default!r}", s["release"] != default)
            _require(f"{name} retrieved_at is the tool default {DEFAULT_RETRIEVED_AT!r}",
                     s["retrieved_at"] != DEFAULT_RETRIEVED_AT)
            _require(f"{name} retrieved_at not an ISO-8601 UTC stamp: {s['retrieved_at']!r}",
                     re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", s["retrieved_at"]) is not None)
        _require("gnomAD label does not name the GraphQL dataset",
                 "graphql" in sources["gnomAD"]["release"].lower())
        return True
    attempt("R2E.panel_sources_not_defaults", panel_sources_not_defaults)

    def panel_build_grch37():
        panel = read_panel()
        _require(f"panel genome_build {panel.get('genome_build')!r}",
                 panel.get("genome_build") == "GRCh37")
        _require(f"panel strand {panel.get('strand')!r}", panel.get("strand") == "forward")
        return True
    attempt("R2E.panel_build_grch37", panel_build_grch37)

    def panel_has_no_excluded_chromosome():
        panel = read_panel()
        entries = panel.get("variants", [])
        res = check_chromosomes([], entries)  # reuse the AUTO-1 checker (self-tested)
        _require("panel chromosome check: " + "; ".join(res), not res)
        direct = [v["rsid"] for v in entries
                  if str(v.get("chromosome")) not in AUTOSOMES
                  or str(v.get("chromosome")) in EXCLUDED_CHROMOSOMES]
        _require("excluded chromosome in panel: " + repr(direct), not direct)
        return True
    attempt("R2E.panel_has_no_excluded_chromosome", panel_has_no_excluded_chromosome)

    def panel_pairs_valid():
        panel = read_panel()
        targets = {t["rsid"]: t for t in read_targets().get("variants", [])}
        entries = panel.get("variants", [])
        res = check_pairs(entries)  # reuse the category x result-type truth table
        _require("panel pair check: " + "; ".join(res), not res)
        for v in entries:
            t = targets.get(v["rsid"])
            _require(f"{v['rsid']} not in targets", t is not None)
            _require(f"{v['rsid']} pair differs from targets entry",
                     (t["category"], t["result_type"]) == (v["category"], v["result_type"]))
        return True
    attempt("R2E.panel_pairs_valid", panel_pairs_valid)

    def panel_file_equals_n1_hash():
        _require(f"{RELEASE_PANEL_REL} missing", os.path.exists(RELEASE_PANEL_PATH))
        body = section_body(read_doc(), "Release panel build")
        _require("`## Release panel build` section missing", body is not None)
        m = re.search(r"panel file sha256[:\s]+`?([0-9a-f]{64})`?", body, re.I)
        _require("the section does not record the panel file sha256", m is not None)
        want = m.group(1)
        got = _sha256_file(RELEASE_PANEL_PATH)
        _require(f"recorded panel sha256 {want} != file sha256 {got}", want == got)
        return True
    attempt("R2E.panel_file_equals_n1_hash", panel_file_equals_n1_hash)

    def synthetic_covers_every_state():
        panel = read_panel()
        seen = set()
        for name in R2E_FIXTURES:
            for f in _annotate_fixture(name, panel)["findings"]:
                seen.add((f["state"], f["call"].get("zygosity")))
        required = {("detected", "het"), ("detected", "hom_alt"), ("covered_reference", "hom_ref"),
                    ("covered_nocall", "unknown"), ("not_covered", None),
                    ("covered_uninterpretable", "unknown")}
        _require("fixtures miss states: " + repr(sorted(required - seen)), not required - seen)
        return True
    attempt("R2E.synthetic_covers_every_state", synthetic_covers_every_state)

    def e2e_template_validates():
        panel = read_panel()
        for name in R2E_FIXTURES:
            _, _, errors, _ = _release_e2e(name, panel)
            _require(f"{name}: template IR fails validation: {errors}", not errors)
        return True
    attempt("R2E.e2e_template_validates", e2e_template_validates)

    def e2e_states_match_expected_table():
        panel = read_panel()
        for name, expected in R2E_EXPECTED.items():
            by = {f["rsid"]: f for f in _annotate_fixture(name, panel)["findings"]}
            for rs, (state, zygosity) in expected.items():
                f = by.get(rs)
                _require(f"{name}: {rs} absent from findings", f is not None)
                _require(f"{name}: {rs} state {f['state']!r} != {state!r}", f["state"] == state)
                _require(f"{name}: {rs} zygosity {f['call'].get('zygosity')!r} != {zygosity!r}",
                         f["call"].get("zygosity") == zygosity)
        return True
    attempt("R2E.e2e_states_match_expected_table", e2e_states_match_expected_table)

    def e2e_effect_het_hom_ref_nocall_notcovered_uninterpretable():
        panel = read_panel()
        seen = {}
        for name in R2E_FIXTURES:
            for f in _annotate_fixture(name, panel)["findings"]:
                seen.setdefault(f["state"], set()).add(f["call"].get("zygosity"))
        _require("no effect het", "het" in seen.get("detected", set()))
        _require("no effect hom", "hom_alt" in seen.get("detected", set()))
        _require("no reference hom", "hom_ref" in seen.get("covered_reference", set()))
        _require("no no-call", "covered_nocall" in seen)
        _require("no not-covered", "not_covered" in seen)
        _require("no uninterpretable", "covered_uninterpretable" in seen)
        return True
    attempt("R2E.e2e_effect_het_hom_ref_nocall_notcovered_uninterpretable",
            e2e_effect_het_hom_ref_nocall_notcovered_uninterpretable)

    def e2e_missing_coverage_never_absent_wording():
        import validate_report
        panel = read_panel()
        # the lint must be live: absent/negativity wording is refused for a
        # not-measured state (control), and no rendered claim trips it.
        control = {"rsid": "rs6025", "finding_id": "f_control", "state": "not_covered"}
        _require("the coverage lint is not live",
                 bool(validate_report.semantic_violations("rs6025 is absent.", [control])))
        for name in R2E_FIXTURES:
            doc, report, _, _ = _release_e2e(name, panel)
            by = {f["finding_id"]: f for f in doc["findings"]}
            for sec in report["sections"]:
                for cl in sec["claims"]:
                    cited = [by[c["finding_id"]] for c in cl["citations"] if c["finding_id"] in by]
                    bad = validate_report.semantic_violations(cl["text"], cited)
                    _require(f"{name}/{cl['claim_id']}: {bad}", not bad)
        return True
    attempt("R2E.e2e_missing_coverage_never_absent_wording", e2e_missing_coverage_never_absent_wording)

    def e2e_citations_resolve():
        import validate_report
        panel = read_panel()
        for name in R2E_FIXTURES:
            doc, report, _, _ = _release_e2e(name, panel)
            by = {f["finding_id"]: f for f in doc["findings"]}
            for sec in report["sections"]:
                for cl in sec["claims"]:
                    _require(f"{name}/{cl['claim_id']} has no citation", bool(cl["citations"]))
                    for cit in cl["citations"]:
                        fid = cit["finding_id"]
                        _require(f"{name}/{cl['claim_id']} cites unknown {fid}", fid in by)
                        try:
                            validate_report.resolve(by[fid], cit["field_path"])
                        except KeyError:
                            _require(f"{name}/{cl['claim_id']} field_path {cit['field_path']!r} unresolved",
                                     False)
        return True
    attempt("R2E.e2e_citations_resolve", e2e_citations_resolve)

    def e2e_no_real_data_markers():
        panel = read_nine_panel()
        release = {v["rsid"] for v in panel["variants"]}
        used = set()
        for name in R2E_FIXTURES:
            path = _fixture_path(name)
            _require(f"{name} missing", os.path.exists(path))
            with open(path, encoding="utf-8") as fh:
                lines = fh.read().splitlines()
            _require(f"{name}: header is not marked synthetic",
                     any("synthetic" in ln.lower() for ln in lines))
            rows = [ln.split("\t") for ln in lines
                    if ln and not ln.startswith("#") and ln.split("\t")[0] != "rsid"]
            _require(f"{name}: expected a small invented file, got {len(rows)} data rows", len(rows) <= 8)
            for cells in rows:
                _require(f"{name}: row is not five columns: {cells!r}", len(cells) == 5)
                used.add(cells[0])
        _require("fixture rows name non-panel rsIDs: " + repr(sorted(used - release)),
                 used <= release)
        _require("fixtures do not exercise every release rsID: " + repr(sorted(release - used)),
                 release <= used)
        return True
    attempt("R2E.e2e_no_real_data_markers", e2e_no_real_data_markers)

    def e2e_run_template_only_cli():
        panel_path = RELEASE_PANEL_PATH
        _require(f"{RELEASE_PANEL_REL} missing", os.path.exists(panel_path))
        name = R2E_FIXTURES[0]
        out = tempfile.mkdtemp(prefix="r2e-cli-")
        proc = subprocess.run(
            [sys.executable, "-m", "snp_insights", "run", _fixture_path(name), panel_path,
             "--out-dir", out, "--template-only"],
            cwd=ROOT, capture_output=True, text=True)
        _require(f"cli exit {proc.returncode}; stderr={proc.stderr!r}", proc.returncode == 0)
        for fn in ("findings.json", "report.md", "report.ir.json", "report.run.json"):
            path = os.path.join(out, fn)
            _require(f"cli did not write {fn}", os.path.exists(path))
            mode = os.stat(path).st_mode & 0o777
            _require(f"{fn} mode {oct(mode)}, expected 0o600", mode == 0o600)
        dmode = os.stat(out).st_mode & 0o777
        _require(f"out dir mode {oct(dmode)}, expected 0o700", dmode == 0o700)
        with open(os.path.join(out, "report.run.json"), encoding="utf-8") as fh:
            audit = json.load(fh)
        _require(f"audit used_fallback {audit.get('used_fallback')!r}", audit.get("used_fallback") is True)
        _require(f"audit endpoint {audit.get('endpoint')!r}", audit.get("endpoint") == "ollama")
        return True
    attempt("R2E.e2e_run_template_only_cli", e2e_run_template_only_cli)

    def e2e_no_hemizygous_or_homoplasmic_zygosity():
        panel = read_panel()
        bad = []
        for name in R2E_FIXTURES:
            for f in _annotate_fixture(name, panel)["findings"]:
                if f["call"].get("zygosity") in ("hemizygous", "homoplasmic"):
                    bad.append((name, f["rsid"]))
        _require("haploid zygosity present: " + repr(bad), not bad)
        return True
    attempt("R2E.e2e_no_hemizygous_or_homoplasmic_zygosity",
            e2e_no_hemizygous_or_homoplasmic_zygosity)


# =============================================================================
# R67: independent N1 oracle for the release panel (ticket r68, D-67-1) and the
# generated-report safety rule (D-67-3). The panel digest is pinned here as a
# literal, never read from the changeable document; every placement field is
# compared against literal values from the reviewed N1 dbSNP capture, and the
# curated ClinVar blocks and source labels are literals from the committed panel.
# =============================================================================
# pin move r255 item 2: the merged panel file. Was 40231a7b568ac35acd3290c1e2545bf5fad3f48e5e04e9cb3dc5dd8efad05366, the
# nine-entry panel of the owner-reviewed N1 artifact; the nine entries are byte-identical in the merged file (R255 tests).
# pin move r266 item 4: the dbSNP and gnomAD source labels of the shipped panel state what each source served (was 678880be3631c7b72f4ea38f077b79f1405da2c41e2e2981b3cd84e98d00ec40)
# pin move r292 item 2: the panel moved with its panel_version stamp only (was cdf4d15056399b0014fb778b1699ae8e94d180a0596cb6889b6b4350bbc463e3)
# pin move v0.6.0 S2a (RD-80 item 4): the panel holds the approved content fields and their source row (was 746f8d3c2f32be70febd8207acc2356d01f2f5298cbab30946e50fdfedd345ab)
# pin move v0.6.0 S2b (E6, E10): the approved explanations of the entries and gene tables (was 1ed7523423bd9c4181b0276a7c4e83996e455e79ae9bd575487db4a785027cac)
# pin move v0.6.0 S5 (release verification): the version stamp 0.6.0 (was c729f6377388c9053763df1928be9668c24cade0d197aba1ece3dd7b421fc10b)
# pin move v0.7.0 S3: the three merged carriers (was 600aa108e73d190dafc2e3e4deaec67b538eb9eb75eea5fd7d0fd7a989aaaae9)
REVIEWED_PANEL_SHA256 = "2654d9ab30f70d44feb8867fe4364a71daa55d16c4591b5bab82943f7a1dc3c7"
N1_DBSNP_ORACLE = {
    "rs1800562": {"chromosome": "6", "position": 26093141,
                  "reference_allele": "G", "alternate_alleles": ["A", "T"]},
    "rs1799963": {"chromosome": "11", "position": 46761055,
                  "reference_allele": "G", "alternate_alleles": ["A"]},
    "rs6025": {"chromosome": "1", "position": 169519049,
               "reference_allele": "T", "alternate_alleles": ["C", "A", "G"]},
    "rs1799807": {"chromosome": "3", "position": 165548529,
               "reference_allele": "T", "alternate_alleles": ["A", "C"]},
    "rs121908529": {"chromosome": "2", "position": 241810850,
               "reference_allele": "G", "alternate_alleles": ["A", "C", "T"]},
    "rs185803104": {"chromosome": "10", "position": 99359925,
               "reference_allele": "G", "alternate_alleles": ["T"]},
    "rs180177314": {"chromosome": "9", "position": 37429729,
               "reference_allele": "G", "alternate_alleles": ["A"]},
    "rs11591147": {"chromosome": "1", "position": 55505647,
               "reference_allele": "G", "alternate_alleles": ["A", "T"]},
    "rs10741657": {"chromosome": "11", "position": 14914878,
               "reference_allele": "A", "alternate_alleles": ["C", "G"]},
}
R67_PANEL_CURATED = {
    "rs1800562": {
        "effect_allele": "A", "category": "carrier", "result_type": "carrier_status",
        "clinvar": {"significance": "Pathogenic", "review_stars": 2,
                    "review_status_text": "criteria provided, multiple submitters, no conflicts",
                    "source_version": "curated clinvar:rcv:RCV000000019"}},
    "rs1799963": {
        "effect_allele": "A", "category": "carrier", "result_type": "risk_association",
        "clinvar": {"significance": "Pathogenic", "review_stars": 2,
                    "review_status_text": "criteria provided, multiple submitters, no conflicts",
                    "source_version": "curated clinvar:rcv:RCV005419865"}},
    "rs6025": {
        "effect_allele": "T", "category": "carrier", "result_type": "risk_association",
        "clinvar": {"significance": "Pathogenic/Pathogenic, low penetrance", "review_stars": 2,
                    "review_status_text": "criteria provided, multiple submitters, no conflicts",
                    "source_version": "curated clinvar:rcv:RCV000454249"}},
    "rs1799807": {
        "effect_allele": "C", "category": "carrier", "result_type": "carrier_status",
        "clinvar": {"significance": "Pathogenic/Likely pathogenic", "review_stars": 2,
                    "review_status_text": "criteria provided, multiple submitters, no conflicts",
                    "source_version": "curated clinvar:rcv:RCV000277104"}},
    "rs121908529": {
        "effect_allele": "A", "category": "carrier", "result_type": "carrier_status",
        "clinvar": {"significance": "Pathogenic/Likely pathogenic", "review_stars": 2,
                    "review_status_text": "criteria provided, multiple submitters, no conflicts",
                    "source_version": "curated clinvar:rcv:RCV000032681"}},
    "rs185803104": {
        "effect_allele": "T", "category": "carrier", "result_type": "carrier_status",
        "clinvar": {"significance": "Pathogenic", "review_stars": 2,
                    "review_status_text": "criteria provided, multiple submitters, no conflicts",
                    "source_version": "curated clinvar:rcv:RCV000186492"}},
    "rs180177314": {
        "effect_allele": "A", "category": "carrier", "result_type": "carrier_status",
        "clinvar": {"significance": "Pathogenic/Likely pathogenic", "review_stars": 2,
                    "review_status_text": "criteria provided, multiple submitters, no conflicts",
                    "source_version": "curated clinvar:rcv:RCV000186442"}},
}
R67_PANEL_SOURCES = {
    # pin move r266 item 4: the labels state the merged panel (nine curated captures, then the frozen pack of 2026-12-07 with fifteen entries)
    # pin move v0.7.0 S3: the three placements of 2026-12-30
    "dbSNP": {"release": "variation-api-2026-11-11 (3 entries), 2026-11-14 (5 entries), 2026-11-23 (1 entry), 2026-12-07 (15 entries) and 2026-12-30 (3 entries)", "retrieved_at": "2026-11-23T19:22:03Z"},
    "ClinVar": {"release": "variant_summary-2026-11-14", "retrieved_at": "2026-11-23T19:22:03Z"},
    "gnomAD": {"release": "graphql-2026-11-11 (3 entries), 2026-11-14 (5 entries), 2026-11-23 (1 entry) and 2026-12-07 (15 entries)", "retrieved_at": "2026-11-23T19:22:03Z"},
    "GWAS Catalog": {"release": "opentargets-2026-11-11 (3 entries); opentargets-2026-11-14 (4 carriers); gwas-catalog-rest-2026-11-14 (rs11591147); gwas-catalog-rest-2026-11-23 (rs10741657)", "retrieved_at": "2026-11-23T19:22:03Z"},
    # pin move r255 item 2: the merge adds the CPIC source of the staged pgx tables
    "CPIC": {"release": "cpic-api-2026-12-07 (capture pack v0.5.0; drug names and allele locations from supplement 2)", "retrieved_at": "2026-11-23T19:22:03Z"},
    # pin move v0.6.0 S2a: the source row of the approved content list (RD-80 items 3 and 4)
    "gnomAD population groups": {"release": "gnomad_r2_1 graphql-2026-12-24 (8 variants)", "retrieved_at": "2026-12-24T04:19:41Z"},
}


def _run_r67_identity(attempt):
    """D-67-1: pin the reviewed panel digest independently of the document and
    check every reviewed field against a literal N1 oracle."""
    def panel_equals_reviewed_n1_artifact():
        expected = REVIEWED_PANEL_SHA256
        _require("release panel differs from the owner-reviewed N1 artifact",
                 _sha256_file(RELEASE_PANEL_PATH) == expected)
        return True
    attempt("R67.panel_equals_reviewed_n1_artifact", panel_equals_reviewed_n1_artifact)

    def panel_fields_match_n1_oracle():
        panel = read_nine_panel()
        by = {v["rsid"]: v for v in panel.get("variants", [])}
        _require("panel entries differ from the reviewed N1 set: " + repr(sorted(by)),
                 set(by) == set(N1_DBSNP_ORACLE))
        for rs, oracle in N1_DBSNP_ORACLE.items():
            v = by[rs]
            _require(f"{rs} chromosome {v.get('chromosome')!r} != N1 {oracle['chromosome']!r}",
                     str(v.get("chromosome")) == oracle["chromosome"])
            _require(f"{rs} position {v.get('position')!r} != N1 {oracle['position']!r}",
                     v.get("position") == oracle["position"])
            _require(f"{rs} reference {v.get('reference_allele')!r} != N1 {oracle['reference_allele']!r}",
                     v.get("reference_allele") == oracle["reference_allele"])
            _require(f"{rs} alternate list {v.get('alternate_alleles')!r} != N1 {oracle['alternate_alleles']!r}",
                     v.get("alternate_alleles") == oracle["alternate_alleles"])
        return True
    attempt("R67.panel_fields_match_n1_oracle", panel_fields_match_n1_oracle)

    def panel_curated_fields_match():
        panel = read_panel()
        by = {v["rsid"]: v for v in panel.get("variants", [])}
        for rs, want in R67_PANEL_CURATED.items():
            v = by[rs]
            for key in ("effect_allele", "category", "result_type"):
                _require(f"{rs} {key} {v.get(key)!r} != curated {want[key]!r}",
                         v.get(key) == want[key])
            _require(f"{rs} ClinVar block {v.get('clinvar')!r} != {want['clinvar']!r}",
                     v.get("clinvar") == want["clinvar"])
        return True
    attempt("R67.panel_curated_fields_match", panel_curated_fields_match)

    def panel_source_labels_match():
        panel = read_panel()
        sources = {s.get("source"): s for s in panel.get("sources", [])}
        _require("panel sources differ from reviewed set: " + repr(sorted(sources)),
                 set(sources) == set(R67_PANEL_SOURCES))
        for name, want in R67_PANEL_SOURCES.items():
            s = sources[name]
            _require(f"{name} release {s.get('release')!r} != {want['release']!r}",
                     s.get("release") == want["release"])
            _require(f"{name} retrieved_at {s.get('retrieved_at')!r} != {want['retrieved_at']!r}",
                     s.get("retrieved_at") == want["retrieved_at"])
        return True
    attempt("R67.panel_source_labels_match", panel_source_labels_match)


def _run_r211_f3(attempt):
    """S2 FIX r211 F3 (RC-1.2, RC-1.3, Q-8): the release builder refuses a palindromic dbSNP placement unless the entry
    is `resolved`. CHARACTERIZATION first: the nine shipped release targets, built on their reviewed N1 placements,
    are not palindromic, build `forward` and keep every placement field of the committed release panel."""
    def shipped_release_targets_build_unchanged():
        import build_panel
        targets = r255_nine_targets()  # pin move r255 item 2: the nine curated targets (D-6)
        dbsnp = {rs: dict(o, alternate_allele=o["alternate_alleles"][0]) for rs, o in N1_DBSNP_ORACLE.items()}
        curated = {e["rsid"]: e for e in r255_nine_evidence().get("entries", [])}
        built = {v["rsid"]: v for v in build_panel.build(targets, sources=[], dbsnp=dbsnp, curated=curated)["variants"]}
        shipped = {v["rsid"]: v for v in read_nine_panel()["variants"]}
        _require("the nine shipped targets build: %r" % sorted(built), sorted(built) == sorted(shipped)
                 and len(built) == 9)
        for rs, v in built.items():
            pair = frozenset((v["reference_allele"], v["alternate_allele"]))
            _require(f"{rs} is not palindromic: {sorted(pair)}", pair not in (frozenset("AT"), frozenset("CG")))
            _require(f"{rs} builds forward", v["strand"] == "forward" and shipped[rs].get("strand", "forward") == "forward")
            for key in ("chromosome", "position", "reference_allele", "alternate_allele", "alternate_alleles",
                        "effect_allele", "result_type", "category"):
                _require(f"{rs} {key} {v.get(key)!r} != shipped {shipped[rs].get(key)!r}",
                         str(v.get(key)) == str(shipped[rs].get(key)))
        return True
    attempt("R211.shipped_release_targets_build_unchanged", shipped_release_targets_build_unchanged)


def _run_r67_report_safety(attempt):
    """D-67-3: the generated template report never calls a risk_association
    claim a carrier result (contract r31 2.2 / docs/panel-curation.md)."""
    def risk_association_report_never_says_carrier():
        for name in R2E_FIXTURES:
            doc, report, errors, _ = _release_e2e(name, read_panel())
            _require(f"{name}: invalid template IR", not errors)
            by = {f["finding_id"]: f for f in doc["findings"]}
            for section in report["sections"]:
                for claim in section["claims"]:
                    cited = [by[c["finding_id"]] for c in claim["citations"]
                             if c["finding_id"] in by]
                    if any(f.get("result_type") == "risk_association" for f in cited):
                        _require(f"{name}: carrier wording on a risk association",
                                 re.search(r"\bcarrier\b", claim["text"], re.I) is None)
        return True
    attempt("R67.risk_association_report_never_says_carrier",
            risk_association_report_never_says_carrier)


# =============================================================================
# v0.3.0 S1 curation records (ticket snp-v030-S1-B-BUILD-r139). Pins each v0.3.0
# row against the owner's triage (T-1..T-6), the staged inclusion of rs10741657
# (recorded `reserve` until S2 adds its targets entry; orchestrator Option A on
# r137) and the r138 decisions (Q2 evidence effect alleles, Q3 alias groups).
# The D-3 value is the gnomAD v2.1.1 continental effect-allele spread recorded
# in the rationale; 0.20 or more is flagged (D-3). Status, groups and the rows
# meeting the significance requirement are recomputed with evaluate_replication.
# =============================================================================
V030_S1_RETRIEVED = "2026-11-23"
V030_S1_FLAG_AT = 0.20
V030_S1_ROWS = {
    # rsID: (gene, chrom, label, effect allele, decision, reason code, D-3 spread,
    #        T4 rows, computed status, exclusion code, groups, significant rows)
    # pin move r233 item 2 (RC-4.3: "S3 deletes" RC4_S3_PENDING): the S3 decisions are the rows' claims, and the
    # computed outcome of the exact parser is the pinned one; rs10455872 is the LPA prompt row, rs3798220 stays a trait
    "rs10455872": ("LPA", "6", "Lipoprotein(a) levels", "G", "included", "-", "0.070", 4,
                   "replicated", None, [["a19037"], ["a64204762"]], ["a19037", "a64204762"]),
    "rs3798220": ("LPA", "6", "Lipoprotein(a) levels", "C", "excluded", "single-study",
                  "0.275", 1, "single-study", "single-study", [["a87278698"]], ["a87278698"]),
    "rs6544713": ("ABCG8", "2", "LDL cholesterol levels", "T", "excluded", "evidence-not-in-pack", "0.314", 4,
                  "no-counted-evidence", "evidence-not-in-pack", [], []),
    "rs2282679": ("GC", "4", "25-hydroxyvitamin D levels", "T", "excluded", "single-study", "0.202", 9,
                  "single-study", "single-study", [["a30522242", "a30522310"]], ["a30522242"]),
    "rs10741657": ("CYP2R1", "11", "25-hydroxyvitamin D levels", "A", "included", "-", "0.162", 5,
                   "replicated", None, [["a27362261"], ["a64666345"]], ["a27362261", "a64666345"]),
    "rs601338": ("FUT2", "19", "Total vitamin B12 levels", "-", "excluded", "no-independent-confirmation",
                 "0.495", 1, "no-counted-evidence", "no-independent-confirmation", [], []),
    "rs6795970": ("SCN10A", "3", "ECG PR interval", "A", "excluded", "no-independent-confirmation", "0.366", 3,
                  "no-counted-evidence", "no-independent-confirmation", [], []),
    "rs174537": ("MYRF", "11", "Arachidonic acid levels", "T", "excluded", "no-independent-confirmation",
                 "0.523", 2, "no-counted-evidence", "no-independent-confirmation", [], []),
    "rs1801133": ("MTHFR", "1", "Plasma total homocysteine", "A", "excluded", "ancestry-informative", "0.393", 7,
                  "replicated", None, [["a129422187"], ["a134087602"], ["a14036"]],
                  ["a129422187", "a134087602", "a14036"]),
    "rs11887534": ("ABCG8", "2", "LDL cholesterol levels", "-", "excluded", "palindromic", "0.085", 0,
                   None, None, [], []),
}
# The rationale states the computed group count (R141-F1): {n} is the number,
# {words} the spelled count, {cohorts} the sorted cohort ids of the groups.
V030_S1_REPLICATED_TEXT = {
    "rs10741657": "replicated under the Replication rule, {n} independent groups",
    "rs1801133": "replication: replicated by {words} groups ({cohorts}), all up",
}
V030_S1_WORDS = ("zero", "one", "two", "three", "four", "five", "six")
V030_S1_REPLICATION_CODES = ("conflicting-evidence", "single-study", "no-independent-confirmation",
                             "evidence-not-in-pack")
V030_S1_ALIAS_GROUPS = {
    "lipoprotein(a) levels": ["lp(a) levels"],
    "25-hydroxyvitamin d levels": ["serum 25-hydroxyvitamin d levels", "vitamin d levels"],
    "plasma total homocysteine": ["homocysteine levels", "plasma homocysteine levels"],
}
V030_S1_STAGED = ("included by owner decision T-1; promoted to `included` in S2 together with "
                  "the targets entry and panel rebuild")
V030_S1_RESERVES_SENTENCE = ("For v0.3.0 no `reserve` row remains: rs10741657 (CYP2R1, trait group) was a "
                             "staged inclusion (owner decision T-1) and is now `included` with its targets entry")
V030_S1_RESERVE_LIMITS = ("may not transfer", "Finnish Health 2011", "SUNLIGHT",
                          "owner decision T-1 (D-4a)")
V030_S1_PROVENANCE = (
    "a67ffeea8f69210b9e79816a5e4b357f052a62a7b82e563e88825725dd704882",
    "945768a5ffa75ea9906c895eff18d7125d0bf46bbcb409d8fccd913270719567",
    "v0.3.0 pack 2026-11-23", "the GWAS Catalog release was not recorded",
    "no public array manifest was found",
)


# pin move r233 item 2: the LPA row is a discussion prompt of the 2026-12-07 capture (DP-4 one route)
V030_S1_PROMPT_CELLS = {"rs10455872": {"result type": "discussion_prompt", "category": "prompt",
                                       "retrieved (UTC date)": "2026-12-07"}}


def _v030_rows(tables):
    errors, out = [], {}
    for rs in V030_S1_ROWS:
        hits = [r for r in tables["T1"] if r["rsID"] == rs]
        if len(hits) != 1:
            errors.append(f"{rs}: {len(hits)} T1 rows, expected 1")
        else:
            out[rs] = hits[0]
    return errors, out


def check_v030_s1_rows(tables):
    tables = v070s2_prior_tables(tables)  # pin move v0.7.0 S2: the pre-S2 rows
    errors, rows = _v030_rows(tables)
    t5 = [r["rsID"] for r in tables["T5"]]
    for rs, (gene, chrom, label, allele, dec, code, spread, *_rest) in V030_S1_ROWS.items():
        r = rows.get(rs)
        if r is None:
            continue
        want = {"gene": gene, "chrom (GRCh37)": chrom, "label used in report": label,
                "result type": "trait", "category": "trait", "effect allele (fwd, GRCh37)": allele,
                "decision": dec, "reason code": code, "assayability_status": "unknown-provisional",
                "assayability_source": "-", "retrieved (UTC date)": V030_S1_RETRIEVED}
        want.update(V030_S1_PROMPT_CELLS.get(rs, {}))
        for cell, value in want.items():
            if r[cell] != value:
                errors.append(f"{rs}: {cell} {r[cell]!r} != {value!r}")
        flagged = float(spread) >= V030_S1_FLAG_AT
        screen = ("at or above the 0.20 threshold, flagged" if flagged
                  else "below the 0.20 threshold, not flagged")
        if (f"spread {spread}" not in r["rationale"] or screen not in r["rationale"]
                or (flagged and "not flagged" in r["rationale"])):
            errors.append(f"{rs}: rationale lacks the D-3 screen {spread} ({'flagged' if flagged else 'not flagged'})")
        if t5.count(rs) != 1:
            errors.append(f"{rs}: {t5.count(rs)} T5 rows, expected 1")
    return errors


# RC-4 (S2 BUILD #4, owner ruling Q-1): the exact parser counts the two Lp(a) rows the float parser dropped (RC-4.3).
# The map RC4_S3_PENDING held their T1 claims at the recorded ones until the S3 curation decided them; S3 BUILD #10
# (r233) decides them (rs10455872 is the LPA prompt, rs3798220 stays excluded single-study) and deletes the map, as
# RC-4.3 says. The two outcomes are now the recorded claims of V030_S1_ROWS.
RC4_S3_PENDING = {}


def check_v030_s1_replication(tables, aliases):
    tables = v070s2_prior_tables(tables)  # pin move v0.7.0 S2: the pre-S2 rs1801133 T1 and T4
    errors, rows = _v030_rows(tables)
    if RC4_S3_PENDING:
        errors.append(f"RC4_S3_PENDING is deleted by S3 (RC-4.3): {sorted(RC4_S3_PENDING)}")
    pack = pack_ids_from_inventory(tables["T5"])
    for rs, (*_head, n_t4, status, code, groups, significant) in V030_S1_ROWS.items():
        base = rows.get(rs)
        t4 = [r for r in tables["T4"] if r["rsID"] == rs]
        if len(t4) != n_t4:
            errors.append(f"{rs}: {len(t4)} T4 rows, expected {n_t4}")
        if base is None or not t4:
            continue
        got, got_groups, drops = evaluate_replication(t4, base["effect allele (fwd, GRCh37)"],
                                                      base["label used in report"], aliases, pack)
        sig = sorted(rid for rid, c in drops.items() if c is None and row_kind(
            next(r for r in t4 if r["row id"] == rid)) == "gwas" and _parse_p(
            next(r for r in t4 if r["row id"] == rid)["p-value"])[0] <= P_THRESHOLD)
        got_code = replication_exclusion_code(got, drops)
        if (got, got_code, got_groups, sig) != (status, code, groups, significant):
            errors.append(f"{rs}: computed {got}/{got_code} groups {got_groups} significant {sig}, "
                          f"expected {status}/{code} groups {groups} significant {significant}")
        if got == "replicated" and rs in V030_S1_REPLICATED_TEXT:
            cohort = {r["row id"]: r["cohort id"] for r in t4}
            ids = sorted({cohort[rid] for g in got_groups for rid in g})
            phrase = V030_S1_REPLICATED_TEXT[rs].format(
                n=len(got_groups), words=V030_S1_WORDS[len(got_groups)], cohorts=", ".join(ids))
            if phrase not in base["rationale"]:
                errors.append(f"{rs}: rationale lacks the computed replication statement {phrase!r}")
        if base["reason code"] in V030_S1_REPLICATION_CODES and base["reason code"] != got_code:
            errors.append(f"{rs}: reason code {base['reason code']!r} differs from the computed {got_code!r}")
    return errors


def check_v030_s1_replication_text_gate(tables, aliases):
    """The rationale count check must reject a stale count (R141-F1)."""
    t1 = [dict(r) for r in tables["T1"]]
    stale = "replicated by two groups (korea4k, stromics), all up"
    for r in t1:
        if r["rsID"] == "rs1801133":
            r["rationale"] = r["rationale"].replace(
                "replicated by three groups (korea4k, stromics, wghs), all up", stale, 1)
    if not any(stale in r["rationale"] for r in t1):
        return ["rs1801133: rationale lacks the three-group statement to replace"]
    errors = check_v030_s1_replication(dict(tables, T1=t1), aliases)
    if not any("rs1801133: rationale lacks the computed replication statement" in e for e in errors):
        return ["the rationale count check accepts a stale two-group statement for rs1801133"]
    return []


def check_v030_s1_reserve(text, tables, entries):
    errors, rows = _v030_rows(tables)
    if V030_S1_RESERVES_SENTENCE not in " ".join((section_body(text, "Reserves and goals") or "").split()):
        errors.append("Reserves and goals lacks the staged-inclusion sentence")
    r = rows.get("rs10741657")
    if r is None:
        return errors
    if not r["rationale"].startswith(V030_S1_STAGED):
        errors.append("rs10741657: rationale does not open with the staged-inclusion statement")
    errors += [f"rs10741657: limitations lack {p!r}" for p in V030_S1_RESERVE_LIMITS if p not in r["limitations"]]
    if not any(e.get("rsid") == "rs10741657" for e in entries):
        errors.append("rs10741657: targets entry is missing")
    return errors


def check_v030_s1_alias_groups(aliases):
    return [f"alias group {k!r} is {aliases.get(k)!r}, expected {v!r}"
            for k, v in V030_S1_ALIAS_GROUPS.items() if aliases.get(k) != v]


def check_v030_s1_provenance(text):
    body = section_body(text, "Provenance block") or ""
    return [f"Provenance block lacks {p!r}" for p in V030_S1_PROVENANCE if p not in body]


def _run_v030_s1(attempt):
    def aliases():
        import evidence
        return evidence.load_aliases(ALIASES_PATH)

    def gate(name, fn):
        def body():
            text, tables, targets = _real_world()
            errors = fn(text, tables, targets)
            _require(name + ": " + "; ".join(errors), not errors)
            return True
        attempt(name, body)

    gate("R1B.v030_s1_rows_recorded", lambda x, t, g: check_v030_s1_rows(t))
    gate("R1B.v030_s1_replication_recomputed", lambda x, t, g: check_v030_s1_replication(t, aliases()))
    gate("R1B.v030_s1_replication_text_gate_rejects_stale_count",
         lambda x, t, g: check_v030_s1_replication_text_gate(t, aliases()))
    gate("R1B.v030_s1_reserve_is_staged_inclusion", lambda x, t, g: check_v030_s1_reserve(x, t, _entries(g)))
    gate("R1B.v030_s1_alias_groups", lambda x, t, g: check_v030_s1_alias_groups(aliases()))
    gate("R1B.v030_s1_provenance_names_packs", lambda x, t, g: check_v030_s1_provenance(x))


# =============================================================================
# v0.3.0 S2 panel rebuild (ticket snp-v030-S2-B-BUILD-r145). I-08: a rebuild is
# deterministic and equals the committed panel. I-09: the eight shipped v0.2.0
# entries are field-for-field unchanged. I-10: the version policy. R141-F2: the
# CYP2R1 build input comes from eligible main-effect rows only.
# =============================================================================
V030_S2_DATA_FILES = ("data/targets.release.json", "data/targets.release-evidence.json",
                      "data/targets.release-panel.json")
V030_S2_FIRST_EIGHT = ("rs1800562", "rs1799963", "rs6025", "rs1799807", "rs121908529",
                       "rs185803104", "rs180177314", "rs11591147")
# sha256 of the canonical JSON (sorted keys, compact separators) of the v0.2.0 entries.
V030_S2_DIGESTS = {
    "targets": "8d351c2c6977e9cb73b7557a2d71664f9037a3462094350bcb9c843cbeab0861",
    "evidence": "c5931ee7a46668e20ead39953b98cdd70dd8731ca14256795034511d32127dac",
    "panel": "e52ba7481e219a46d1078051f649e3438f0f8f88f68916549f5ee0185809078f",
}
CYP2R1_RSID = "rs10741657"
CYP2R1_MAIN_EFFECT = ("GCST005367", "GCST012014")
# Same publication as GCST005367 (intake interaction), a transcend row without direction,
# and a vitamin D insufficiency study: none may enter the build input.
CYP2R1_NOT_MAIN_EFFECT = ("GCST005366", "GCST005782", "GCST000697")
CYP2R1_ONE_PUBLICATION_PMID = "29343764"


# v0.6.0 S2 (RD-71, RD-84, RD-85): what the approved content list adds to the shipped panel, and how the gates of earlier
# releases read a panel that holds it. Each value is a literal of this file; none is read from the list.
S2_EMPTY_LIST = {"content_version": 1, "capture": None, "source_rows": [], "entries": [], "genes": {}}
def _s2_frequency(variant_id, effect_allele, high, *groups):
    """One approved `frequency` field: seven groups counted, the lowest share below 0.1% (sheet r340 3.2)."""
    return {"dataset": "gnomad_r2_1", "variant_id": variant_id, "effect_allele": effect_allele,
            "groups": [{"group": code, "count": count, "total": total}
                       for code, (count, total) in zip(("afr", "amr", "asj", "eas", "fin", "nfe", "sas"), groups)],
            "groups_counted": 7, "low": "less than 0.1%", "high": high}


# The content fields of each panel entry (by rsID) and gene table (by symbol), and the source rows that stand after the
# build's own.
S2_ADDED_FIELDS = {
    "rs1800562": {"frequency": _s2_frequency("6-26093141-G-A", "A", "5.8%",
                                 (260, 24962), (494, 35430), (124, 10366), (3, 19952),
                                 (879, 25108), (7435, 128950), (68, 30616))},
    "rs1799807": {"frequency": _s2_frequency("3-165548529-T-C", "C", "1.8%",
                                 (85, 24962), (324, 35328), (178, 10358), (1, 19942),
                                 (301, 25078), (2277, 128920), (99, 30606))},
    "rs121908529": {"frequency": _s2_frequency("2-241810850-G-A", "A", "0.1%",
                                 (4, 21542), (4, 31478), (2, 9550), (0, 17508),
                                 (4, 21494), (116, 108028), (3, 26078))},
    "rs185803104": {"frequency": _s2_frequency("10-99359925-G-T", "T", "0.2%",
                                 (10, 24948), (46, 35438), (0, 10368), (0, 19948),
                                 (14, 25120), (257, 129116), (0, 30616))},
    "rs11591147": {"direction": {"value": "lower", "source_ids": ["gwas:GCST000134", "gwas:GCST006612", "gwas:GCST90239659",
                                                  "gwas:GCST90827842", "pmid:18193044", "pmid:30275531",
                                                  "pmid:34887591", "pmid:39091897"]},
                   "frequency": _s2_frequency("1-55505647-G-T", "T", "4.3%",
                                 (53, 20270), (193, 30198), (44, 9332), (0, 16302),
                                 (880, 20664), (1501, 99592), (29, 25034))},
    "rs10741657": {"direction": {"value": "higher", "source_ids": ["gwas:GCST005367", "gwas:GCST012014", "pmid:29343764",
                                                   "pmid:33382404"]}},
    "rs113993960": {"frequency": _s2_frequency("7-117199644-ATCT-A", "D", "1.2%",
                                 (65, 24958), (135, 35426), (58, 10368), (0, 19948),
                                 (61, 25074), (1598, 129034), (61, 30608))},
}
S2_ADDED_SOURCE_ROWS = [{"source": "gnomAD population groups", "release": "gnomad_r2_1 graphql-2026-12-24 (8 variants)",
                         "retrieved_at": "2026-12-24T04:19:41Z", "license": "free (Broad)"}]
# The dataset that the gnomAD row of each of the eight entries with a captured record names (RD-28), and the VCF form of
# the one deletion, whose panel allele `D` is no allele of a VCF row.
S2_GNOMAD_DATASETS = {"rs1800562": "genome", "rs1799963": "genome", "rs1799807": "genome", "rs121908529": "genome",
                      "rs185803104": "genome", "rs180177314": "exome", "rs11591147": "genome", "rs113993960": "genome"}
S2_GNOMAD_VCF_FORM = {"rs113993960": (117199644, "ATCT", "A")}


def s2_without_additions(panel, fields=None, rows=None):
    """A copy of `panel` without the verified additions: a content field of an entry or gene table is removed only when
    it equals the literal one, and the source rows at the end only when they equal the literal ones."""
    fields = S2_ADDED_FIELDS if fields is None else fields
    rows = S2_ADDED_SOURCE_ROWS if rows is None else rows
    out = copy.deepcopy(panel)
    carriers = [(v.get("rsid"), v) for v in out.get("variants", [])] + list((out.get("pgx_genes") or {}).items())
    for key, carrier in carriers:
        for name, value in fields.get(key, {}).items():
            if name in carrier and _v030_digest(carrier[name]) == _v030_digest(value):
                del carrier[name]
    sources = out.get("sources", [])
    if rows and sources[-len(rows):] == list(rows):
        del sources[-len(rows):]
    return out


def s2_gnomad_row(rsid, chromosome, position, reference, alternate, frequency):
    """One row of the gnomAD input of a rebuild. A row of an entry with a captured record names its dataset, and the
    deletion stands in its VCF form. The built panel takes the number only."""
    position, reference, alternate = S2_GNOMAD_VCF_FORM.get(rsid, (position, reference, alternate))
    info = "AF=%r" % frequency
    if rsid in S2_GNOMAD_DATASETS:
        info += ";DATASET=" + S2_GNOMAD_DATASETS[rsid]
    return "\t".join([chromosome, str(position), rsid, reference, alternate, ".", "PASS", info])


def _v030_common_stamp(sources, added):
    """The one `retrieved_at` of the build's own source rows. The rows after them are exactly `added`, compared in
    full, and no source name stands twice."""
    own = sources[:len(sources) - len(added)]
    _require("the source rows after the build's own are not the literal ones", sources[len(own):] == list(added))
    _require("a source name stands twice", len({s["source"] for s in sources}) == len(sources))
    stamps = {s["retrieved_at"] for s in own}
    _require("the panel carries more than one retrieved_at", len(stamps) == 1)
    return stamps.pop()


def _v030_digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _v030_read_json(rel):
    with open(os.path.join(ROOT, *rel.split("/")), encoding="utf-8") as fh:
        return json.load(fh)


def derive_gwas_build_input(t4_rows, rsid):
    """The GWAS build input for one rsID: the (accession, reported trait) pairs of
    its T4 rows that are counted as main-effect evidence, in table order, without
    repeats. A row that is not counted (`counted` is not `yes`: a trait mismatch such
    as an intake interaction, a missing direction) is never part of it (R141-F2)."""
    pairs = []
    for r in t4_rows:
        if r["rsID"] == rsid and r["counted"] == "yes":
            pair = (r["study accession"], r["trait (reported)"])
            if pair not in pairs:
                pairs.append(pair)
    return pairs


def check_cyp2r1_build_input(t4_rows):
    errors = []
    got = [a for a, _t in derive_gwas_build_input(t4_rows, CYP2R1_RSID)]
    if got != list(CYP2R1_MAIN_EFFECT):
        errors.append(f"{CYP2R1_RSID}: build input accessions {got!r}, expected {list(CYP2R1_MAIN_EFFECT)!r}")
    errors += [f"{CYP2R1_RSID}: {a} is in the build input but is not main-effect evidence"
               for a in CYP2R1_NOT_MAIN_EFFECT if a in got]
    return errors


def _v030_trait_tier(pairs, label="25-hydroxyvitamin D levels"):
    import build_panel
    import evidence
    target = {"rsid": CYP2R1_RSID, "gene": "CYP2R1", "condition": label, "category": "trait",
              "result_type": "trait", "effect_allele": "A", "assayability": "snp", "strand": "forward"}
    out = build_panel.build({"variants": [target]}, sources=[], gwas={CYP2R1_RSID: list(pairs)},
                            aliases=evidence.load_aliases(ALIASES_PATH))
    return out["variants"][0]["association"]


def _v030_write_cache(directory, panel, t4_rows):
    """A build cache reconstructed from in-repo data only: coordinates, alleles and
    gnomAD frequencies from the committed panel, ClinVar from its ClinVar block, and
    the GWAS rows of every trait entry from the main-effect T4 rows."""
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    import fetch_reference as fr
    coords, clinvar, vcf, gwas = {}, {}, [], ["SNPS\tPUBMEDID\tDISEASE/TRAIT"]
    for v in panel["variants"]:
        coords[v["rsid"]] = (v["chromosome"], v["position"], v["reference_allele"], v["alternate_alleles"])
        if v["gnomad_af"] is not None:
            vcf.append(s2_gnomad_row(v["rsid"], v["chromosome"], v["position"], v["reference_allele"],
                                     v["alternate_allele"], v["gnomad_af"]))
        cv = v["clinvar"]
        if cv is not None and v["category"] == "trait":
            clinvar[v["rsid"]] = (cv["significance"], cv["review_status_text"], "not specified")
        if v["category"] == "trait":
            for acc, trait in derive_gwas_build_input(t4_rows, v["rsid"]):
                gwas.append(f"{v['rsid']}\t{fr._tsv_field(acc)}\t{fr._tsv_field(trait)}")
    fr.write_dbsnp_tsv(os.path.join(directory, "dbsnp.tsv"), coords)
    fr.write_clinvar_tsv(os.path.join(directory, "clinvar.tsv"), clinvar)
    with open(os.path.join(directory, "gnomad.small.vcf"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(vcf) + "\n")
    with open(os.path.join(directory, "gwas.tsv"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(gwas) + "\n")


def _v030_argv(directory, panel, out):
    """The arguments of the rebuild of the release panel from the cache in `directory`."""
    labels = {s["source"]: s for s in panel["sources"]}
    stamp = _v030_common_stamp(panel["sources"], S2_ADDED_SOURCE_ROWS)
    return ["--targets", os.path.join(ROOT, "data", "targets.release.json"),
           "--curated-evidence", os.path.join(ROOT, "data", "targets.release-evidence.json"),
           "--cache", directory, "--retrieved-at", stamp,
           "--dbsnp-release", labels["dbSNP"]["release"],
           "--clinvar-release", labels["ClinVar"]["release"],
           "--gnomad-release", labels["gnomAD"]["release"],
           "--gwas-release", labels["GWAS Catalog"]["release"], "-o", out]


def _v030_build(directory, panel, out):
    cmd = [sys.executable, "-B", os.path.join(ROOT, "tools", "build_panel.py")] + _v030_argv(directory, panel, out)
    proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    _require("rebuild failed: " + proc.stderr.strip()[-300:], proc.returncode == 0)


def _run_v030_s2(attempt):
    sys.path.insert(0, os.path.join(ROOT, "tools"))

    def rebuild_is_deterministic_and_equals_committed_panel():
        panel = read_panel()
        t4 = doc_tables(read_doc())["T4"]
        directory = tempfile.mkdtemp(prefix="s2-cache-")
        _v030_write_cache(directory, panel, t4)
        out1, out2 = os.path.join(directory, "build1.json"), os.path.join(directory, "build2.json")
        _v030_build(directory, panel, out1)
        _v030_build(directory, panel, out2)
        with open(out1, "rb") as a, open(out2, "rb") as b:
            first, second = a.read(), b.read()
        _require("two builds from the same cache differ", first == second)
        with open(RELEASE_PANEL_PATH, "rb") as fh:
            committed = fh.read()
        _require("a rebuild from the reconstructed cache differs from the committed panel", first == committed)
        return True
    attempt("V030S2.rebuild_is_deterministic_and_equals_committed_panel",
            rebuild_is_deterministic_and_equals_committed_panel)

    def first_eight_entries_unchanged():
        targets = _v030_read_json("data/targets.release.json")["variants"]
        # pin move r255 item 2: the evidence digest covers the seven curated entries (the merged CFTR entry follows them)
        evidence_entries = r255_nine_evidence()["entries"]
        # RD-85: the fields of the approved list are not part of the v0.2.0 entries that the digest pins
        panel = s2_without_additions(_v030_read_json("data/targets.release-panel.json"))["variants"]
        _require("targets: the first eight rsIDs changed or were reordered",
                 tuple(v["rsid"] for v in targets[:8]) == V030_S2_FIRST_EIGHT)
        _require("panel: the first eight rsIDs changed or were reordered",
                 tuple(v["rsid"] for v in panel[:8]) == V030_S2_FIRST_EIGHT)
        _require("targets: a v0.2.0 entry changed", _v030_digest(targets[:8]) == V030_S2_DIGESTS["targets"])
        _require("evidence: a v0.2.0 entry changed", _v030_digest(evidence_entries) == V030_S2_DIGESTS["evidence"])
        _require("panel: a v0.2.0 entry changed", _v030_digest(panel[:8]) == V030_S2_DIGESTS["panel"])
        _require("the ninth entry is not rs10741657 in targets and panel",
                 [v["rsid"] for v in targets[8:9]] == [CYP2R1_RSID] and [v["rsid"] for v in panel[8:9]] == [CYP2R1_RSID])
        return True
    attempt("V030S2.first_eight_entries_unchanged", first_eight_entries_unchanged)

    def removal_of_additions_keeps_every_other_change():
        base = s2_without_additions(read_panel())
        row = {"source": "Invented source", "release": "invented-1", "retrieved_at": "2026-01-01T00:00:00Z",
               "license": "none"}
        frequency = {"groups": [{"count": 5, "total": 900}]}
        fields = {"rs1800562": {"frequency": frequency}, "CYP2C9": {"explanation": {"text_id": "invented-text"}}}
        added = copy.deepcopy(base)
        added["variants"][0]["frequency"] = copy.deepcopy(frequency)
        added["pgx_genes"]["CYP2C9"]["explanation"] = {"text_id": "invented-text"}
        added["sources"].append(dict(row))
        _require("the fixture differs from the base and holds rs1800562 first",
                 added != base and added["variants"][0]["rsid"] == "rs1800562")
        _require("the additions are removed", s2_without_additions(added, fields, [row]) == base)

        def letter(panel):
            panel["variants"][0]["condition"] = panel["variants"][0]["condition"][:-1] + "x"

        def digit(panel):
            panel["sources"][0]["retrieved_at"] = panel["sources"][0]["retrieved_at"].replace("19:22:03", "19:22:04")

        def number(panel):
            panel["variants"][0]["frequency"]["groups"][0]["count"] = 6

        def row_field(field):
            def change(panel):
                panel["sources"][-1][field] += "x"
            return change

        def moved_row(panel):
            panel["sources"].insert(0, panel["sources"].pop())

        for label, change in (("one letter of a condition", letter), ("one digit of a source row", digit),
                              ("a field with one changed number", number),
                              ("the appended row at another place", moved_row),
                              *(("the appended row with another %s" % field, row_field(field)) for field in row)):
            panel = copy.deepcopy(added)
            change(panel)
            _require("%s: the change survives the removal" % label, s2_without_additions(panel, fields, [row]) != base)
        for label, change in (("one letter of a condition", letter),):
            panel = copy.deepcopy(added)
            change(panel)
            _require("%s: the first-eight pin fails" % label, _v030_digest(
                s2_without_additions(panel, fields, [row])["variants"][:8]) != V030_S2_DIGESTS["panel"])
        return True
    attempt("V060S2.a4.removal_of_additions_keeps_every_other_change", removal_of_additions_keeps_every_other_change)

    def common_stamp_checks_the_appended_row_in_full():
        sources = [{"source": "A", "retrieved_at": "t1", "license": "x"}, {"source": "B", "retrieved_at": "t1", "license": "x"}]
        row = {"source": "C", "retrieved_at": "t2", "license": "y"}
        _require("the build's rows alone", _v030_common_stamp(sources, []) == "t1")
        _require("with the appended row", _v030_common_stamp(sources + [row], [row]) == "t1")
        for label, rows, added in (
                ("an appended row that is not expected", sources + [row], []),
                ("the expected row is missing", sources, [row]),
                ("another license", sources + [dict(row, license="z")], [row]),
                ("the row is not last", [sources[0], row, sources[1]], [row]),
                ("a name that stands twice", sources + [dict(row, source="A")], [dict(row, source="A")]),
                ("two times of the build's own", [sources[0], dict(sources[1], retrieved_at="t3"), row], [row])):
            try:
                _v030_common_stamp(rows, added)
            except AssertionError:
                continue
            _require("%s is accepted" % label, False)
        return True
    attempt("V060S2.a4.common_stamp_checks_the_appended_row_in_full", common_stamp_checks_the_appended_row_in_full)

    def version_literals():
        for rel in V030_S2_DATA_FILES:
            got = _v030_read_json(rel).get("panel_version")
            _require(f"{rel}: panel_version {got!r}, expected '0.7.0'", got == "0.7.0")
        # v0.4.0 (owner decision O-8): the package version moves with the panel version.
        with open(os.path.join(ROOT, "pyproject.toml"), encoding="utf-8") as fh:
            pyproject = re.search(r'^version\s*=\s*"([^"]+)"', fh.read(), re.M).group(1)
        with open(os.path.join(ROOT, "snp_insights", "__init__.py"), encoding="utf-8") as fh:
            package = re.search(r'^__version__\s*=\s*"([^"]+)"', fh.read(), re.M).group(1)
        _require(f"package versions {pyproject!r} and {package!r} are not both '0.7.0'",
                 pyproject == package == "0.7.0")
        return True
    attempt("V030S2.version_literals", version_literals)

    def cyp2r1_build_input_is_main_effect_only():
        t4 = doc_tables(read_doc())["T4"]
        errors = check_cyp2r1_build_input(t4)
        _require("; ".join(errors), not errors)
        _require("the main-effect input does not build a replicated tier",
                 _v030_trait_tier(derive_gwas_build_input(t4, CYP2R1_RSID)) == "replicated")
        return True
    attempt("V030S2.cyp2r1_build_input_is_main_effect_only", cyp2r1_build_input_is_main_effect_only)

    def cyp2r1_one_publication_case():
        t4 = [r for r in doc_tables(read_doc())["T4"]
              if r["rsID"] == CYP2R1_RSID and r["PMID"] == CYP2R1_ONE_PUBLICATION_PMID]
        accessions = sorted(r["study accession"] for r in t4)
        _require("the one-publication rows changed: %r" % accessions,
                 accessions == ["GCST005366", "GCST005367"])
        pairs = derive_gwas_build_input(t4, CYP2R1_RSID)
        _require("one publication: build input %r, expected only GCST005367" % [a for a, _t in pairs],
                 [a for a, _t in pairs] == ["GCST005367"])
        _require("one publication must build as single_study", _v030_trait_tier(pairs) == "single_study")
        # What the rule prevents: with the interaction accession the count is two and the tier
        # would read replicated although one publication stands behind both rows.
        naive = [(r["study accession"], r["trait (reported)"]) for r in t4]
        _require("the naive input no longer shows the false replication this test guards",
                 _v030_trait_tier(naive) == "replicated")
        return True
    attempt("V030S2.cyp2r1_one_publication_case", cyp2r1_one_publication_case)

    def cyp2r1_input_check_rejects_other_accessions():
        t4 = doc_tables(read_doc())["T4"]
        for accession in CYP2R1_NOT_MAIN_EFFECT:
            changed = [dict(r, counted="yes") if r["study accession"] == accession else r for r in t4]
            _require(f"the build-input check accepts {accession}", check_cyp2r1_build_input(changed))
        dropped = [r for r in t4 if r["study accession"] != "GCST012014"]
        _require("the build-input check accepts a missing main-effect accession", check_cyp2r1_build_input(dropped))
        return True
    attempt("V030S2.cyp2r1_input_check_rejects_other_accessions", cyp2r1_input_check_rejects_other_accessions)


# =============================================================================
# V030S3: v0.3.0 S3 release verification of the nine-entry panel (I-11, I-12,
# I-13; owner decisions W-1 to W-3 on r146). Offline, invented data only.
# =============================================================================
S3_LABEL = "25-hydroxyvitamin D levels"
S3_GENE = "CYP2R1"
S3_NUMBER_WORDS = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine")
S3_TRAIT_TAIL = ("Evidence tier: replicated, from the GWAS Catalog association count. "
                 "This is a statistical association with {label} in published studies; "
                 "it is not a measurement of {label} and not a diagnosis.")
# One synthetic genotype per coverage state for the new marker (W-3): the committed fixtures give
# detected het (A) and no-call (B); the rest run through the same path from in-test raw files.
S3_STATE_CASES = (
    ("detected_het", ("A", "C"), "detected", "het",
     "one copy of the effect allele A was detected. " + S3_TRAIT_TAIL),
    ("detected_hom_alt", ("A", "A"), "detected", "hom_alt",
     "two copies of the effect allele A were detected. " + S3_TRAIT_TAIL),
    ("covered_reference", ("C", "C"), "covered_reference", "hom_ref",
     "no copy of the effect allele was found in the genotype at this position."),
    ("covered_nocall", ("0", "0"), "covered_nocall", "unknown",
     "this position is on the array, but the array returned no call, so no genotype is available."),
    ("covered_uninterpretable", ("T", "T"), "covered_uninterpretable", "unknown",
     "this position was measured, but the call could not be interpreted, so no genotype is given."),
    ("not_covered", None, "not_covered", None,
     "this marker was not measured by this array. That gives no information about whether "
     "the effect allele is present."),
)
# The nine-entry findings count claim for each committed fixture (eight + one; three + one + five).
S3_TOTAL_LITERALS = {
    "raw.release.synthetic.txt": (
        "nine curated markers were examined: eight were measured, one was not measured, "
        "and zero returned no call or an uninterpretable result."),
    "raw.release.synthetic.states.txt": (
        "nine curated markers were examined: three were measured, one was not measured, "
        "and five returned no call or an uninterpretable result."),
}
S3_REQUIRED_STATES = frozenset((
    ("detected", "het"), ("detected", "hom_alt"), ("covered_reference", "hom_ref"),
    ("covered_nocall", "unknown"), ("covered_uninterpretable", "unknown"), ("not_covered", None)))
S3_FORBIDDEN_STEMS = (
    "diagnos", "deficien", "normal", "high risk", "low risk", "higher risk", "lower risk",
    "increased risk", "absolute risk", "lifetime risk", "risk score", "risk of", "your level",
    "should", "recommend", "supplement", "treat", "chance", "probab", "%")
# Every stem above is pinned: dropping or renaming one must fail, not silently weaken the scan.
S3_REQUIRED_STEMS = frozenset((
    "diagnos", "deficien", "normal", "high risk", "low risk", "higher risk", "lower risk",
    "increased risk", "absolute risk", "lifetime risk", "risk score", "risk of", "your level",
    "should", "recommend", "supplement", "treat", "chance", "probab", "%"))
# W-1 allowlist (exact): the shipped label that is a condition name, not a claim.
S3_ALLOWED_LABEL = "Deficiency of butyrylcholinesterase"


def _s3_allowed_sentences(condition):
    """The three fixed negated 'diagnos' templates, whole, with the condition substituted."""
    return (
        "(carrier status refers to one copy; this report does not diagnose " + condition + ")",
        "This is an association with " + condition + "; this report does not diagnose the condition.",
        "This is a statistical association with " + condition + " in published studies; "
        "it is not a measurement of " + condition + " and not a diagnosis.",
    )


def _s3_scan(text, condition, stems=None):
    """Forbidden stems left in text after removing only the exact allowlist (W-1).

    The label is exempt only in its structural contexts (R151-F4): the whole text is the
    label, or the text starts with the claim prefix "label (GENE):" (or "label:").
    """
    rest = text
    for sentence in _s3_allowed_sentences(condition):
        rest = rest.replace(sentence, " ")
    # the het carrier template's fixed fragment is a structural label context too
    rest = rest.replace("(carrier status for " + S3_ALLOWED_LABEL + "; one copy is not the condition itself)", " ")
    if rest == S3_ALLOWED_LABEL:
        rest = " "
    else:
        rest = re.sub(r"\A" + re.escape(S3_ALLOWED_LABEL) + r"(?: \([A-Za-z0-9-]+\))?:", " ", rest)
    low = rest.lower()
    return [s for s in (S3_FORBIDDEN_STEMS if stems is None else stems) if s in low]


def _s3_raw(directory, genotype, name="raw.s3.txt"):
    lines = ["#Invented synthetic raw data for the v0.3.0 S3 state tests; not a real person.",
             "#Data was collected using AncestryDNA array version: TESTARRAY-1",
             "#Data is formatted using AncestryDNA converter version: TESTCONVERTER-1",
             "#Genetic data is provided below as five TAB delimited columns.",
             "#using human reference build 37.1 coordinates.",
             "rsid\tchromosome\tposition\tallele1\tallele2",
             "rs6025\t1\t169519049\tC\tC"]
    if genotype is not None:
        lines.append("rs10741657\t11\t14914878\t%s\t%s" % genotype)
    path = os.path.join(directory, name)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    return path


def _s3_e2e(raw_path, panel, aliases=None):
    """annotate -> template_ir -> validate_report for any raw file; (doc, ir, errors)."""
    import validate_report
    sys.path.insert(0, os.path.join(ROOT, "stage2"))
    sys.path.insert(0, os.path.join(ROOT, "stage3"))
    import annotate
    import run as stage3_run
    doc = annotate.build_findings(raw_path, panel, aliases or {})
    directory = tempfile.mkdtemp(prefix="s3-e2e-")
    findings_path = os.path.join(directory, "findings.json")
    with open(findings_path, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=2)
    ir = stage3_run.template_ir(doc, stage3_run.sha256_file(findings_path))
    errors, _ = validate_report.check(findings_path, ir, findings=doc)
    return doc, ir, errors


def _s3_claims(doc, ir):
    """(section_id, claim_id, text, [cited rsIDs]) for every claim in the IR."""
    by = {f["finding_id"]: f for f in doc["findings"]}
    # RD-85 projection point (report structure)
    ir = importlib.import_module("test_report_content").project_structure(ir)
    rows = []
    for sec in ir["sections"]:
        for cl in sec["claims"]:
            rsids = sorted({by[c["finding_id"]]["rsid"] for c in cl["citations"]
                            if c["finding_id"] in by and by[c["finding_id"]].get("rsid")})
            rows.append((sec["section_id"], cl["claim_id"], cl["text"], rsids))
    return rows


def _s3_total_sentence(doc):
    states = [f["state"] for f in doc["findings"]]
    measured = sum(1 for s in states if s in ("detected", "covered_reference"))
    absent = sum(1 for s in states if s in ("not_covered", "not_assayable"))
    other = sum(1 for s in states if s in ("covered_nocall", "covered_uninterpretable"))
    _require("states not partitioned: %r" % sorted(set(states)), measured + absent + other == len(states))
    w = S3_NUMBER_WORDS

    def verb(n):
        return "was" if n == 1 else "were"
    return ("%s curated markers were examined: %s %s measured, %s %s not measured, and %s returned "
            "no call or an uninterpretable result."
            % (w[len(states)], w[measured], verb(measured), w[absent], verb(absent), w[other]))


def _run_v030_s3(attempt):
    sys.path.insert(0, os.path.join(ROOT, "stage2"))
    import annotate as annotate_mod

    def new_marker_every_state_sentence():
        panel = read_panel()
        directory = tempfile.mkdtemp(prefix="s3-states-")
        seen = set()
        for name, genotype, state, zygosity, tail in S3_STATE_CASES:
            doc, ir, errors = _s3_e2e(_s3_raw(directory, genotype, "raw.%s.txt" % name), panel)
            _require(f"{name}: template IR fails validation: {errors}", not errors)
            f = {x["rsid"]: x for x in doc["findings"]}["rs10741657"]
            _require(f"{name}: state {f['state']!r}, expected {state!r}", f["state"] == state)
            _require(f"{name}: zygosity {f['call'].get('zygosity')!r}, expected {zygosity!r}",
                     f["call"].get("zygosity") == zygosity)
            seen.add((f["state"], f["call"].get("zygosity")))
            mine = [c for c in _s3_claims(doc, ir)
                    if c[0] == "s_traits" and c[3] == ["rs10741657"]]
            _require(f"{name}: expected one trait claim for the marker, got {len(mine)}", len(mine) == 1)
            want = "%s (%s): %s" % (S3_LABEL, S3_GENE, tail.format(label=S3_LABEL))
            _require(f"{name}: sentence differs:\n  got  {mine[0][2]!r}\n  want {want!r}", mine[0][2] == want)
            # W-2: only the no-call template speaks of the position being on the array.
            on_array = "on the array" in mine[0][2]
            _require(f"{name}: 'on the array' wording is {on_array}", on_array == (state == "covered_nocall"))
            if state == "covered_reference":
                cited = {c["field_path"] for sec in ir["sections"] for cl in sec["claims"]
                         if cl["claim_id"] == mine[0][1] for c in cl["citations"]}
                _require("the covered_reference claim does not cite effect_allele_is_reference: %r"
                         % sorted(cited), "effect_allele_is_reference" in cited)
            if state == "not_covered":
                _require("not_covered lacks the no-information sentence",
                         "gives no information about whether the effect allele is present"
                         in mine[0][2])
            for _sec, _cid, text, _rs in _s3_claims(doc, ir):
                if state != "covered_nocall" and "rs10741657" in _rs and _sec != "s_summary":
                    _require(f"{name}: a claim for the new marker says it is on the array",
                             "on the array" not in text)
        _require("the state loop does not cover every coverage state: %r" % sorted(
            S3_REQUIRED_STATES - seen, key=str), seen == S3_REQUIRED_STATES)
        return True
    attempt("V030S3.new_marker_every_state_sentence", new_marker_every_state_sentence)

    def committed_fixtures_hold_new_marker_states():
        panel = read_panel()
        expect = {"raw.release.synthetic.txt": ("detected", "het"),
                  "raw.release.synthetic.states.txt": ("covered_nocall", "unknown")}
        for name, (state, zygosity) in expect.items():
            path = _fixture_path(name)
            doc, ir, errors = _s3_e2e(path, panel)
            _require(f"{name}: IR fails validation: {errors}", not errors)
            f = {x["rsid"]: x for x in doc["findings"]}["rs10741657"]
            _require(f"{name}: rs10741657 is {f['state']!r}, expected {state!r}", f["state"] == state)
            _require(f"{name}: rs10741657 zygosity {f['call'].get('zygosity')!r}",
                     f["call"].get("zygosity") == zygosity)
            mine = [c for c in _s3_claims(doc, ir) if c[0] == "s_traits" and c[3] == ["rs10741657"]]
            _require(f"{name}: expected one trait claim for rs10741657, got {len(mine)}", len(mine) == 1)
            wanted = [c for c in S3_STATE_CASES if c[2] == state and c[3] == zygosity][0]
            want = "%s (%s): %s" % (S3_LABEL, S3_GENE, wanted[4].format(label=S3_LABEL))
            _require(f"{name}: sentence differs: {mine[0][2]!r}", mine[0][2] == want)
            with open(path, encoding="utf-8") as fh:
                rows = [ln for ln in fh.read().splitlines()
                        if ln and not ln.startswith("#") and not ln.startswith("rsid")]
            _require(f"{name}: {len(rows)} data rows exceed the 8-row cap", len(rows) <= 8)
        return True
    attempt("V030S3.committed_fixtures_hold_new_marker_states", committed_fixtures_hold_new_marker_states)

    def count_claims_sum_with_nine_entries():
        panel = read_nine_panel()
        entries = panel["variants"]
        _require("the panel does not have nine entries", len(entries) == 9)
        per_type = {"carrier_status": "carrier status", "risk_association": "association",
                    "trait": "trait"}
        w = S3_NUMBER_WORDS
        for name in R2E_FIXTURES:
            doc, ir, errors = _s3_e2e(_fixture_path(name), panel)
            _require(f"{name}: IR fails validation: {errors}", not errors)
            _require(f"{name}: {len(doc['findings'])} findings, expected 9", len(doc["findings"]) == 9)
            claims = {c[1]: c[2] for c in _s3_claims(doc, ir)}
            want = _s3_total_sentence(doc)
            _require(f"{name}: total claim differs:\n  got  {claims.get('cl_summary_total')!r}\n"
                     f"  want {want!r}", claims.get("cl_summary_total") == want)
            _require(f"{name}: the total claim is not the pinned literal: {want!r}",
                     want == S3_TOTAL_LITERALS[name])
            counts = [sum(1 for f in doc["findings"] if f["state"] in group)
                      for group in (("detected", "covered_reference"), ("not_covered", "not_assayable"),
                                    ("covered_nocall", "covered_uninterpretable"))]
            _require(f"{name}: counts {counts} do not sum to nine", sum(counts) == 9)
            by_type = {}
            for f in doc["findings"]:
                by_type.setdefault(f["result_type"], []).append(f["state"])
            _require(f"{name}: result types {sorted(by_type)}", set(by_type) == set(per_type))
            _require(f"{name}: type sizes do not sum to nine",
                     sum(len(v) for v in by_type.values()) == 9)
            for rt, label in per_type.items():
                states = by_type[rt]
                m = sum(1 for s in states if s in ("detected", "covered_reference"))
                a = sum(1 for s in states if s in ("not_covered", "not_assayable"))
                o = len(states) - m - a
                sentence = ("%s %s markers were examined: %s %s measured, %s %s not measured, and %s "
                            "returned no call or an uninterpretable result."
                            % (w[len(states)], label, w[m], "was" if m == 1 else "were",
                               w[a], "was" if a == 1 else "were", w[o]))
                got = claims.get("cl_summary_" + rt)
                _require(f"{name}: {rt} claim differs: {got!r} != {sentence!r}", got == sentence)
        return True
    attempt("V030S3.count_claims_sum_with_nine_entries", count_claims_sum_with_nine_entries)

    def wording_scan_self_test():
        _require("a required forbidden stem is missing from the scan: %r"
                 % sorted(S3_REQUIRED_STEMS - set(S3_FORBIDDEN_STEMS)),
                 S3_REQUIRED_STEMS <= set(S3_FORBIDDEN_STEMS))
        for stem in S3_FORBIDDEN_STEMS:
            bad = "Example trait (GENEZ): this is a %s sentence." % stem
            _require(f"the scan misses the stem {stem!r}", stem in _s3_scan(bad, S3_LABEL))
        # The allowlist is exact: only the three fixed negated templates and the one label.
        good_trait = "This is a statistical association with %s in published studies; it is not a " \
                     "measurement of %s and not a diagnosis." % (S3_LABEL, S3_LABEL)
        _require("the allowed trait template is flagged", not _s3_scan(good_trait, S3_LABEL))
        _require("the allowed risk-association template is flagged",
                 not _s3_scan("This is an association with Example thrombophilia; this report does "
                              "not diagnose the condition.", "Example thrombophilia"))
        _require("the allowed carrier template is flagged",
                 not _s3_scan("one copy of the effect allele T were detected (carrier status refers to "
                              "one copy; this report does not diagnose Example disease).", "Example disease"))
        _require("the allowed label is flagged", not _s3_scan(S3_ALLOWED_LABEL + " (BCHE): ok", "x"))
        _require("the allowed label alone is flagged", not _s3_scan(S3_ALLOWED_LABEL, "x"))
        _require("the het carrier label fragment is flagged",
                 not _s3_scan(S3_ALLOWED_LABEL + " (BCHE): one copy of the effect allele C was detected "
                              "(carrier status for " + S3_ALLOWED_LABEL + "; one copy is not the "
                              "condition itself).", "x"))
        for bad, why in (
                (good_trait.replace("not a diagnosis", "not a diagnoses"), "a changed template"),
                (good_trait + " This is a diagnosis.", "an extra sentence"),
                (good_trait.replace(S3_LABEL, "LDL cholesterol levels", 1), "a substituted label"),
                ("Your diagnosis: " + good_trait, "a prefix"),
                ("This report does not diagnose anything.", "a free negation"),
                ("deficiency of butyrylcholinesterase", "a lowercase label"),
                (S3_ALLOWED_LABEL + " deficiency", "the label plus a stem"),
                ("Deficiency of vitamin D", "another deficiency label"),
                ("You have Deficiency of butyrylcholinesterase.", "an affirmative claim with the label"),
                (S3_ALLOWED_LABEL + " (BCHE): no call. You have " + S3_ALLOWED_LABEL + ".",
                 "the label repeated inside an affirmative claim after its label context"),
                ("Result: " + S3_ALLOWED_LABEL + " (BCHE): ok", "the label away from the start")):
            _require(f"the scan accepts {why}: {bad!r}", _s3_scan(bad, S3_LABEL))
        return True
    attempt("V030S3.wording_scan_self_test", wording_scan_self_test)

    def wording_scan_nine_entries():
        panel = read_nine_panel()
        entries = {v["rsid"]: v for v in panel["variants"]}
        _require("the panel does not have nine entries", len(entries) == 9)
        directory = tempfile.mkdtemp(prefix="s3-scan-")
        sources = [(name, _fixture_path(name)) for name in R2E_FIXTURES]
        sources += [(case[0], _s3_raw(directory, case[1], "raw.%s.txt" % case[0]))
                    for case in S3_STATE_CASES]
        scanned, seen_rs = 0, set()
        for name, path in sources:
            doc, ir, errors = _s3_e2e(path, panel)
            _require(f"{name}: IR fails validation: {errors}", not errors)
            for sec, cid, text, rsids in _s3_claims(doc, ir):
                cond = entries[rsids[0]]["condition"] if len(rsids) == 1 else ""
                hits = _s3_scan(text, cond)
                _require(f"{name}/{cid}: forbidden wording {hits}: {text!r}", not hits)
                scanned += 1
                seen_rs.update(rsids)
        for rsid, v in entries.items():
            hits = _s3_scan(v["condition"], v["condition"])
            _require(f"label of {rsid}: forbidden wording {hits}: {v['condition']!r}", not hits)
            scanned += 1
        _require("the scan did not reach every entry: %r" % sorted(set(entries) - seen_rs),
                 seen_rs >= set(entries))
        _require(f"only {scanned} texts scanned", scanned >= 60)
        return True
    attempt("V030S3.wording_scan_nine_entries", wording_scan_nine_entries)

    def same_label_pair_pins_behavior():
        aliases = {}

        def variant(rsid, position, association):
            return {"rsid": rsid, "chromosome": "1", "position": position, "gene": "GENEZ",
                    "condition": "Example trait one", "category": "trait", "result_type": "trait",
                    "effect_allele": "A", "assayability": "snp", "reference_allele": "G",
                    "alternate_allele": "A", "cls": "risk", "association": association,
                    "gnomad_af": 0.2, "clinvar": None, "snpedia": None, "strand": "forward"}

        def run(first, second):
            directory = tempfile.mkdtemp(prefix="s3-label-")
            lines = ["#synthetic raw data for the same-label test",
                     "#Data was collected using AncestryDNA array version: TESTARRAY-1",
                     "#using human reference build 37.1 coordinates.",
                     "rsid\tchromosome\tposition\tallele1\tallele2",
                     "rs9000101\t1\t1000\tA\tG", "rs9000102\t1\t2000\tA\tG"]
            path = os.path.join(directory, "raw.txt")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("\n".join(lines) + "\n")
            panel = {"merges": {}, "sources": [], "variants": [variant("rs9000101", 1000, first),
                                                               variant("rs9000102", 2000, second)]}
            return _s3_e2e(path, panel, aliases)

        doc, ir, errors = run("replicated", "replicated")
        _require("equal tiers: report fails validation: %s" % errors, not errors)
        _require("equal tiers: a contradiction was emitted: %r" % doc["contradictions"],
                 doc["contradictions"] == [])
        doc, ir, errors = run("replicated", "single_study")
        _require("differing tiers: report fails validation: %s" % errors, not errors)
        _require("differing tiers: expected one contradiction, got %r" % doc["contradictions"],
                 len(doc["contradictions"]) == 1)
        c = doc["contradictions"][0]
        want = ("Multiple variants are reported for the same condition (Example trait one) with "
                "differing evidence: rs9000101 has no ClinVar classification; rs9000102 has no "
                "ClinVar classification. Both are reported as-is; they are not reconciled.")
        _require("differing tiers: contradiction kind %r" % c["kind"],
                 c["kind"] == "overlapping_condition_mixed_evidence")
        _require("differing tiers: contradiction text differs: %r" % c["description"], c["description"] == want)
        by = {f["finding_id"]: f["rsid"] for f in doc["findings"]}
        _require("differing tiers: the contradiction does not name both findings",
                 sorted(by[i] for i in c["finding_ids"]) == ["rs9000101", "rs9000102"])
        reported = [i for sec in ir["sections"] for i in sec.get("contradiction_ids", [])]
        _require("differing tiers: the report does not carry the contradiction: %r" % reported,
                 reported == [c["contradiction_id"]])
        # D-5: no entry in the real panel shares a label (no real pair is changed or added). r255: the nine curated entries
        panel = read_nine_panel()
        real = annotate_mod.load_aliases(ALIASES_PATH)
        keys = [annotate_mod.normalize_condition(v["condition"], real) for v in panel["variants"]]
        _require("two release entries share a label: %r" % keys, len(set(keys)) == 9)
        for name in R2E_FIXTURES:
            real_doc, _ir, _errors = _s3_e2e(_fixture_path(name), panel, real)
            _require(f"{name}: a release fixture emits a contradiction", real_doc["contradictions"] == [])
        return True
    attempt("V030S3.same_label_pair_pins_behavior", same_label_pair_pins_behavior)


# =============================================================================
# V030S3F: F-1 fix (r149). When the effect allele equals the reference allele the
# covered_reference sentence must not say the genotype matches the reference.
# =============================================================================
S3F_SHIPPED = "{label}{gene}: both copies match the reference at this position; the effect allele was not found in the genotype."
S3F_EQUAL = "{label}{gene}: no copy of the effect allele was found in the genotype at this position."
# sha256 of each shipped covered_reference sentence, computed at the base commit (21636ee) with
# the first non-effect declared allele as a homozygous genotype; rs6025 is the one entry whose
# effect allele equals the reference allele, so it is pinned by its new exact sentence instead.
S3F_SHIPPED_DIGESTS = {
    "rs1800562": "e33d6d73a9e3fbf9aa932013199f9cefca5fa6d8b0407cb6c9c1bbd87e22ac7b",
    "rs1799963": "d3eb5fb22a75d8acc994615b1c059f2184472860acfe115d12dc631af275317d",
    "rs1799807": "630740ae35f1a791ae2d99c4984f97fe55d0d6e79dc5180f92c4f2b131cd6988",
    "rs121908529": "df20e9dd220752269eebb5a2d7bb08218df263eaccfacf2909df7bfc21f41cbb",
    "rs185803104": "bf1c10abf33f2effa2716b8664625a4e01dc8611b80f29838d511d38c44d5532",
    "rs180177314": "aae20f74e61bf1c90fd350cb03096b02f04e7bc6e21017f55e824ad6c2962f7e",
    "rs11591147": "0872305fb367e95b7b6912017de48cf660d9e6c14403c15b0ff3769a25912eff",
}
S3F_SHIPPED_EIGHT = ("rs1800562", "rs1799963", "rs6025", "rs1799807", "rs121908529",
                     "rs185803104", "rs180177314", "rs11591147")
S3F_EQUAL_ENTRIES = ("rs6025", "rs10741657")
# Base digests of the findings schema (canonical JSON, without the one new property) and of the
# report IR schema file: the flag is the only schema change.
S3F_FINDINGS_SCHEMA_DIGEST = "f56ac7f119394f58e8c284cca90216d00a34267b668a15ad47c0146756fba69d"
S3F_REPORT_IR_SCHEMA_SHA256 = "23d9d820d556dba804e3950a5e252e5dfa5b4d8fd402fff4c452fe9de36ec406"


def _s3f_genotype(v):
    eff, ref = v["effect_allele"], v["reference_allele"]
    other = ref if ref != eff else [a for a in v["alternate_alleles"] if a != eff][0]
    return other


def _s3f_raw(directory, v, genotype, name="raw.s3f.txt"):
    lines = ["#Invented synthetic raw data for the F-1 tests; not a real person.",
             "#Data was collected using AncestryDNA array version: TESTARRAY-1",
             "#Data is formatted using AncestryDNA converter version: TESTCONVERTER-1",
             "#Genetic data is provided below as five TAB delimited columns.",
             "#using human reference build 37.1 coordinates.",
             "rsid\tchromosome\tposition\tallele1\tallele2",
             "%s\t%s\t%s\t%s\t%s" % (v["rsid"], v["chromosome"], v["position"], genotype[0], genotype[1])]
    path = os.path.join(directory, name)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    return path


def _run_v030_s3_fix(attempt):
    sys.path.insert(0, os.path.join(ROOT, "stage2"))
    sys.path.insert(0, os.path.join(ROOT, "stage3"))
    import annotate as annotate_mod
    import run as stage3_run

    def finding(flag="absent", effect="A"):
        # r152 (G-1): the call is two reference alleles and the finding's own gnomAD link names
        # that reference, so the shipped sentence is provable unless the flag is boolean true.
        f = {"finding_id": "f_000000000001", "rsid": "rs9000200", "gene": "GENEZ",
             "condition": "Example trait one", "state": "covered_reference", "effect_allele": effect,
             "chromosome": "1", "position": 1000,
             "call": {"state": "called", "allele1": "G", "allele2": "G", "zygosity": "hom_ref"},
             "references": [{"source": "gnomAD",
                             "url": "https://gnomad.broadinstitute.org/variant/1-1000-G-A?dataset=gnomad_r2_1"}]}
        if flag != "absent":
            f["effect_allele_is_reference"] = flag
        return f

    def coverage_sentence_reference_equality():
        label = {"label": "Example trait one", "gene": " (GENEZ)"}
        _require("flag true: wrong sentence: %r" % stage3_run.coverage_sentence(finding(True)),
                 stage3_run.coverage_sentence(finding(True)) == S3F_EQUAL.format(**label))
        # The effect allele differs from the reference, or the reference is unknown: the flag is
        # absent and the sentence stays the shipped text (the documented safe default). An
        # explicit false is treated like an absent flag.
        for flag in ("absent", False):
            got = stage3_run.coverage_sentence(finding(flag))
            _require("flag %r: sentence changed: %r" % (flag, got), got == S3F_SHIPPED.format(**label))
        for bad in ("true", 1, None):
            got = stage3_run.coverage_sentence(finding(bad))
            _require("flag %r (not a boolean true): sentence changed: %r" % (bad, got),
                     got == S3F_SHIPPED.format(**label))
        # the other four missing-call states are untouched by the flag
        for state in ("covered_nocall", "covered_uninterpretable", "not_covered", "not_assayable"):
            f = dict(finding(True), state=state)
            g = {k: v for k, v in f.items() if k != "effect_allele_is_reference"}
            _require("%s: the flag changed its sentence" % state,
                     stage3_run.coverage_sentence(f) == stage3_run.coverage_sentence(g))
        return True
    attempt("V030S3F.coverage_sentence_reference_equality", coverage_sentence_reference_equality)

    def annotate_emits_flag_only_when_equal():
        panel = read_nine_panel()
        directory = tempfile.mkdtemp(prefix="s3f-flag-")
        for v in panel["variants"]:
            equal = v["effect_allele"] == v["reference_allele"]
            _require("%s: unexpected equality %r" % (v["rsid"], equal), equal == (v["rsid"] in S3F_EQUAL_ENTRIES))
            for geno in ((v["effect_allele"],) * 2, (_s3f_genotype(v),) * 2, ("0", "0")):
                doc = annotate_mod.build_findings(_s3f_raw(directory, v, geno), panel, {})
                f = [x for x in doc["findings"] if x["rsid"] == v["rsid"]][0]
                if equal:
                    _require("%s %s: flag %r, expected True" % (v["rsid"], geno, f.get("effect_allele_is_reference")),
                             f.get("effect_allele_is_reference") is True)
                else:
                    _require("%s %s: the flag is present (%r)" % (v["rsid"], geno, f.get("effect_allele_is_reference")),
                             "effect_allele_is_reference" not in f)
        # synthetic variants: equal, different, unknown reference, legacy format
        def variant(rsid, ref, effect, result_type="trait"):
            v = {"rsid": rsid, "chromosome": "1", "position": 1000, "gene": "GENEZ",
                 "condition": "Example trait one", "category": "trait", "effect_allele": effect,
                 "assayability": "snp", "reference_allele": ref, "alternate_allele": "C",
                 "cls": "risk", "association": "replicated", "gnomad_af": 0.2, "clinvar": None,
                 "snpedia": None, "strand": "forward"}
            if result_type:
                v["result_type"] = result_type
            return v
        for name, v, expect in (("equal", variant("rs9000201", "A", "A"), True),
                                ("different", variant("rs9000202", "G", "A"), None),
                                ("unknown reference", variant("rs9000203", None, "A"), None),
                                ("both alleles unknown", variant("rs9000205", None, None), None),
                                ("legacy panel", variant("rs9000204", "A", "A", None), None)):
            raw = _s3f_raw(directory, dict(v, chromosome="1", position=1000), ("C", "C"), "raw.%s.txt" % name.replace(" ", "_"))
            doc = annotate_mod.build_findings(raw, {"merges": {}, "sources": [], "variants": [v]}, {})
            f = doc["findings"][0]
            _require("%s: flag %r, expected %r" % (name, f.get("effect_allele_is_reference"), expect),
                     f.get("effect_allele_is_reference") is expect and (expect is True or "effect_allele_is_reference" not in f))
        return True
    attempt("V030S3F.annotate_emits_flag_only_when_equal", annotate_emits_flag_only_when_equal)

    def schema_flag_is_the_only_schema_change():
        with open(os.path.join(ROOT, "schema", "findings.schema.json"), encoding="utf-8") as fh:
            schema = json.load(fh)
        # v0.6.0 S1 (sheet 4.2): the 1.4.0 parts are taken out first and pinned on their own (V060S1.T-SCHEMA)
        schema = importlib.import_module("test_report_content").strip_1_4_0(schema)
        finding_def = schema["$defs"]["finding"]
        prop = finding_def["properties"].get("effect_allele_is_reference")
        _require("the schema does not declare effect_allele_is_reference", prop is not None)
        _require("the flag is not a boolean: %r" % prop, prop.get("type") == "boolean")
        _require("the flag is required", "effect_allele_is_reference" not in finding_def["required"])
        _require("the finding allows additional properties", finding_def.get("additionalProperties") is False)
        del finding_def["properties"]["effect_allele_is_reference"]
        # Owner ruling B-1 (2026-11-30, option A): strip exactly the enumerated S2 additions of
        # schema 1.3.0 (pinned on their own by DP.schema_1_3_0_structure_and_grammars in
        # tests/test_contracts.py); the 1.2.0 content stays pinned by the unchanged digest.
        schema["properties"]["schema_version"]["enum"].remove("1.3.0")
        schema["allOf"][0]["if"]["properties"]["schema_version"]["enum"].remove("1.3.0")
        _require("exactly two document conditionals were added", len(schema["allOf"]) == 3)
        del schema["allOf"][1:]
        for key in ("carries_new_type", "gene_symbol", "rsid", "star_allele", "typed_source_id", "prompt", "pgx"):
            del schema["$defs"][key]
        for key in ("prompt", "pgx"):
            del finding_def["properties"][key]
        del schema["$defs"]["evidence"]["properties"]["route"]  # RC-6 (S2 BUILD #6): the optional evidence route
        for key in ("discussion_prompt", "pgx_gene"):
            finding_def["properties"]["result_type"]["enum"].remove(key)
        del finding_def["allOf"]
        digest = hashlib.sha256(json.dumps(schema, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        _require("the findings schema changed beyond the flag: %s" % digest, digest == S3F_FINDINGS_SCHEMA_DIGEST)
        got = _sha256_file(os.path.join(ROOT, "schema", "report_ir.schema.json"))
        _require("report_ir.schema.json changed: %s" % got, got == S3F_REPORT_IR_SCHEMA_SHA256)
        try:
            import jsonschema
        except ImportError:
            return True
        panel = read_panel()
        directory = tempfile.mkdtemp(prefix="s3f-schema-")
        v = [x for x in panel["variants"] if x["rsid"] == "rs6025"][0]
        doc = annotate_mod.build_findings(_s3f_raw(directory, v, ("C", "C")), panel, {})
        with open(os.path.join(ROOT, "schema", "findings.schema.json"), encoding="utf-8") as fh:
            jsonschema.Draft202012Validator(json.load(fh)).validate(doc)
        flagged = [f for f in doc["findings"] if f["rsid"] == "rs6025"][0]
        _require("the schema-validated document lacks the flag", flagged.get("effect_allele_is_reference") is True)
        return True
    attempt("V030S3F.schema_flag_is_the_only_schema_change", schema_flag_is_the_only_schema_change)

    def covered_reference_sentences_first_eight():
        panel = read_panel()
        entries = {v["rsid"]: v for v in panel["variants"]}
        directory = tempfile.mkdtemp(prefix="s3f-eight-")
        for rsid in S3F_SHIPPED_EIGHT:
            v = entries[rsid]
            g = _s3f_genotype(v)
            doc, ir, errors = _s3_e2e(_s3f_raw(directory, v, (g, g)), panel)
            _require("%s: IR fails validation: %s" % (rsid, errors), not errors)
            claim = [c for c in _s3_claims(doc, ir) if c[3] == [rsid] and c[0] != "s_summary"][0][2]
            if rsid == "rs6025":
                want = S3F_EQUAL.format(label="Factor V Leiden thrombophilia", gene=" (F5)")
                _require("rs6025: sentence differs: %r" % claim, claim == want)
                continue
            digest = hashlib.sha256(claim.encode()).hexdigest()
            _require("%s: the shipped covered_reference sentence changed: %r" % (rsid, claim),
                     digest == S3F_SHIPPED_DIGESTS[rsid])
            _require("%s: the sentence is not the shipped template" % rsid, claim.endswith(
                S3F_SHIPPED.format(label="", gene="").split(": ", 1)[1]))
        _require("the digest table does not name the seven unchanged entries",
                 sorted(S3F_SHIPPED_DIGESTS) == sorted(set(S3F_SHIPPED_EIGHT) - {"rs6025"}))
        # rs10741657 (ninth entry): the new sentence too
        v = entries["rs10741657"]
        doc, ir, errors = _s3_e2e(_s3f_raw(directory, v, ("C", "C"), "raw.ninth.txt"), panel)
        claim = [c for c in _s3_claims(doc, ir) if c[3] == ["rs10741657"] and c[0] != "s_summary"][0][2]
        _require("rs10741657: sentence differs: %r" % claim,
                 claim == S3F_EQUAL.format(label="25-hydroxyvitamin D levels", gene=" (CYP2R1)"))
        return True
    attempt("V030S3F.covered_reference_sentences_first_eight", covered_reference_sentences_first_eight)

    def new_sentence_is_traceable_and_scan_clean():
        panel = read_panel()
        entries = {v["rsid"]: v for v in panel["variants"]}
        directory = tempfile.mkdtemp(prefix="s3f-trace-")
        for rsid in ("rs6025", "rs10741657", "rs1800562"):
            v = entries[rsid]
            g = _s3f_genotype(v)
            doc, ir, errors = _s3_e2e(_s3f_raw(directory, v, (g, g), "raw.%s.txt" % rsid), panel)
            _require("%s: IR fails validation: %s" % (rsid, errors), not errors)
            row = [c for c in _s3_claims(doc, ir) if c[3] == [rsid] and c[0] != "s_summary"][0]
            cited = {c["field_path"] for sec in ir["sections"] for cl in sec["claims"]
                     if cl["claim_id"] == row[1] for c in cl["citations"]}
            if rsid in S3F_EQUAL_ENTRIES:
                _require("%s: the claim does not cite the flag: %r" % (rsid, sorted(cited)),
                         "effect_allele_is_reference" in cited)
                for bad in ("match the reference", "reference genotype"):
                    _require("%s: the sentence still says %r: %r" % (rsid, bad, row[2]), bad not in row[2])
                _require("%s: the sentence has no 'no copy' statement" % rsid, "no copy of the effect allele" in row[2])
            else:
                _require("%s: a claim cites a flag the finding does not carry: %r" % (rsid, sorted(cited)),
                         "effect_allele_is_reference" not in cited)
            hits = _s3_scan(row[2], entries[rsid]["condition"])
            _require("%s: the wording scan flags %s: %r" % (rsid, hits, row[2]), not hits)
        return True
    attempt("V030S3F.new_sentence_is_traceable_and_scan_clean", new_sentence_is_traceable_and_scan_clean)


# =============================================================================
# V030S3G: FIX round 2 (r152) of the paired review r150/r151. Offline, invented data only.
# G-1 (R151-F1): "both copies match the reference" only when both called alleles are the
#   reference allele; any other zero-copy genotype (a declared non-effect alternate) gets the
#   zero-copy sentence. G-2 (R151-F2): the CYP2R1 gnomAD link names the A-G record that
#   supplied gnomad_af. G-3 (R151-F3): model output cannot assert a reference genotype for a
#   release covered_reference claim. G-6 (R151-F6): an uninterpretable call gets cause-neutral
#   prose. G-9: the not-assayable sentence is pinned exactly.
# =============================================================================
S3G_UNINTERPRETABLE = ("{label}{gene}: this position was measured, but the call could not be "
                       "interpreted, so no genotype is given.")
S3G_NOT_ASSAYABLE = "{label}{gene}: this locus cannot be assessed from array data."
S3G_FREQUENCY_LINK = "https://gnomad.broadinstitute.org/variant/11-14914878-A-G?dataset=gnomad_r2_1"
S3G_REFERENCE_LIE = "this position is on the array and the reference genotype was observed."


def _s3g_non_effect_pairs(v):
    """Every unordered genotype of declared non-effect alleles (zero effect copies)."""
    declared = [v["reference_allele"]] + [a for a in v["alternate_alleles"] if a != v["reference_allele"]]
    non_effect = [a for a in declared if a != v["effect_allele"]]
    return [(a, b) for i, a in enumerate(non_effect) for b in non_effect[i:]]


def _s3g_claim(doc, ir, rsid):
    return [c for c in _s3_claims(doc, ir) if c[3] == [rsid] and c[0] != "s_summary"][0]


def _run_v030_s3_fix2(attempt):
    sys.path.insert(0, os.path.join(ROOT, "stage2"))
    sys.path.insert(0, os.path.join(ROOT, "stage3"))
    import run as stage3_run

    def covered_reference_true_for_every_genotype():
        panel = read_nine_panel()
        directory = tempfile.mkdtemp(prefix="s3g-geno-")
        checked = alternates = 0
        for v in panel["variants"]:
            label = {"label": v["condition"], "gene": " (%s)" % v["gene"]}
            for pair in _s3g_non_effect_pairs(v):
                raw = _s3f_raw(directory, v, pair, "raw.%s.%s%s.txt" % ((v["rsid"],) + pair))
                doc, ir, errors = _s3_e2e(raw, panel)
                _require("%s %s: IR fails validation: %s" % (v["rsid"], pair, errors), not errors)
                f = [x for x in doc["findings"] if x["rsid"] == v["rsid"]][0]
                _require("%s %s: state %r" % (v["rsid"], pair, f["state"]), f["state"] == "covered_reference")
                text = _s3g_claim(doc, ir, v["rsid"])[2]
                reference = pair == (v["reference_allele"],) * 2
                want = (S3F_SHIPPED if reference else S3F_EQUAL).format(**label)
                _require("%s %s: sentence %r, want %r" % (v["rsid"], pair, text, want), text == want)
                if not reference:
                    alternates += 1
                    for bad in ("match the reference", "reference genotype"):
                        _require("%s %s: says %r" % (v["rsid"], pair, bad), bad not in text)
                checked += 1
        _require("only %d genotypes, %d with a non-effect alternate" % (checked, alternates),
                 checked >= 20 and alternates >= 12)
        return True
    attempt("V030S3G.covered_reference_true_for_every_genotype", covered_reference_true_for_every_genotype)

    def shipped_digests_pin_reference_genotypes_only():
        # Re-scope of the S3F digest pin (G-1): it pins the seven entries' sentence for the
        # genotype of two reference alleles, which is the only genotype that keeps it.
        entries = {v["rsid"]: v for v in read_panel()["variants"]}
        for rsid in S3F_SHIPPED_DIGESTS:
            v = entries[rsid]
            _require("%s: the digest genotype is not two reference alleles" % rsid,
                     _s3f_genotype(v) == v["reference_allele"] != v["effect_allele"])
        return True
    attempt("V030S3G.shipped_digests_pin_reference_genotypes_only", shipped_digests_pin_reference_genotypes_only)

    def unprovable_reference_gets_zero_copy_sentence():
        # A release finding whose reference allele cannot be read from its own record never
        # claims the reference; a legacy finding (no effect allele) keeps its sentence.
        base = {"finding_id": "f_000000000001", "rsid": "rs9000200", "gene": "GENEZ",
                "condition": "Example trait one", "state": "covered_reference", "effect_allele": "A",
                "chromosome": "1", "position": 1000,
                "call": {"state": "called", "allele1": "G", "allele2": "G", "zygosity": "hom_ref"}}
        label = {"label": "Example trait one", "gene": " (GENEZ)"}
        link = "https://gnomad.broadinstitute.org/variant/1-1000-G-A?dataset=gnomad_r2_1"
        cases = (("no references", dict(base), S3F_EQUAL),
                 ("reference genotype", dict(base, references=[{"source": "gnomAD", "url": link}]), S3F_SHIPPED),
                 ("other locus link", dict(base, references=[{"source": "gnomAD", "url": link.replace("1-1000-", "1-1001-")}]), S3F_EQUAL),
                 ("alternate genotype", dict(base, references=[{"source": "gnomAD", "url": link}],
                                             call=dict(base["call"], allele2="T")), S3F_EQUAL),
                 ("flag true", dict(base, references=[{"source": "gnomAD", "url": link}],
                                    effect_allele_is_reference=True), S3F_EQUAL))
        for name, f, want in cases:
            got = stage3_run.coverage_sentence(f)
            _require("%s: %r" % (name, got), got == want.format(**label))
        legacy = {k: v for k, v in base.items() if k != "effect_allele"}
        _require("legacy sentence changed", stage3_run.coverage_sentence(legacy) == S3F_SHIPPED.format(**label))
        return True
    attempt("V030S3G.unprovable_reference_gets_zero_copy_sentence", unprovable_reference_gets_zero_copy_sentence)

    def cyp2r1_gnomad_link_uses_frequency_allele():
        panel = read_nine_panel()
        directory = tempfile.mkdtemp(prefix="s3g-link-")
        for v in panel["variants"]:
            doc, ir, errors = _s3_e2e(_s3f_raw(directory, v, (v["effect_allele"],) * 2,
                                               "raw.link.%s.txt" % v["rsid"]), panel)
            _require("%s: IR fails validation: %s" % (v["rsid"], errors), not errors)
            f = [x for x in doc["findings"] if x["rsid"] == v["rsid"]][0]
            links = [r["url"] for r in f["references"] if r["source"] == "gnomAD"]
            if v["rsid"] == "rs10741657":
                want = S3G_FREQUENCY_LINK
                _require("C-2: rs10741657 rarity changed: %r" % f["confidence"]["array_reliability"]["rarity_class"],
                         f["confidence"]["array_reliability"]["rarity_class"] == "common")
                from render_report import render
                _require("the frequency link is not in the rendered report", want in render(doc, ir))
            else:
                want = "https://gnomad.broadinstitute.org/variant/%s-%s-%s-%s?dataset=gnomad_r2_1" % (
                    v["chromosome"], v["position"], v["reference_allele"], v["alternate_allele"])
            _require("%s: gnomAD links %r, want %r" % (v["rsid"], links, want), links == [want])
        return True
    attempt("V030S3G.cyp2r1_gnomad_link_uses_frequency_allele", cyp2r1_gnomad_link_uses_frequency_allele)

    def _model_case(directory):
        panel = read_panel()
        entries = {v["rsid"]: v for v in panel["variants"]}
        lines = ["#Invented synthetic raw data for the G-3 tests; not a real person.",
                 "#Data was collected using AncestryDNA array version: TESTARRAY-1",
                 "#Data is formatted using AncestryDNA converter version: TESTCONVERTER-1",
                 "#Genetic data is provided below as five TAB delimited columns.",
                 "#using human reference build 37.1 coordinates.",
                 "rsid\tchromosome\tposition\tallele1\tallele2"]
        for rsid, geno in (("rs6025", "CC"), ("rs10741657", "GG"), ("rs1800562", "GT"), ("rs1799963", "GG")):
            v = entries[rsid]
            lines.append("%s\t%s\t%s\t%s\t%s" % (rsid, v["chromosome"], v["position"], geno[0], geno[1]))
        raw = os.path.join(directory, "raw.model.txt")
        with open(raw, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
        sys.path.insert(0, os.path.join(ROOT, "stage2"))
        import annotate
        doc = annotate.build_findings(raw, panel, {})
        path = os.path.join(directory, "findings.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, indent=2)
        return doc, path, stage3_run.sha256_file(path)

    def _with_chat(reply, fn):
        orig = stage3_run.llm.chat
        stage3_run.llm.chat = lambda **kw: reply(kw)
        try:
            return fn()
        finally:
            stage3_run.llm.chat = orig

    def skeleton_model_cannot_claim_reference():
        import types
        directory = tempfile.mkdtemp(prefix="s3g-skel-")
        doc, path, digest = _model_case(directory)
        template = stage3_run.template_ir(doc, digest)
        by = {f["finding_id"]: f for f in doc["findings"]}
        # v0.6.0 RD-3, RD-40: left out are only the list of detected results and the cx_ claims of these findings
        reserved = {"cx_%s_%s" % (kind, fid[2:]) for fid, f in by.items() if f.get("state") == "covered_reference"
                    for kind in ("about", "direction", "frequency")}

        def collect(report):
            return {cl["claim_id"]: cl["text"] for sec in report["sections"] for cl in sec["claims"]
                    if cl["citations"]
                    and by.get(cl["citations"][0]["finding_id"], {}).get("state") == "covered_reference"
                    and sec["section_id"] not in ("s_summary", "s_detected_first") and cl["claim_id"] not in reserved}
        ref_claims = collect(template)
        _require("the case lacks four covered_reference claims: %r" % sorted(ref_claims), len(ref_claims) == 4)
        more = json.loads(json.dumps(template))
        section = next(s for s in more["sections"] if any(c["claim_id"] in ref_claims for c in s["claims"]))
        section["claims"].append(dict(next(c for c in section["claims"] if c["claim_id"] in ref_claims),
                                      claim_id="xx_extra"))
        _require("another claim that cites such a finding is counted", len(collect(more)) == 5)
        system = " ".join(stage3_run.SKELETON_SYSTEM.split())
        _require("the skeleton prompt still asks for a reference genotype",
                 "reference genotype was observed" not in system
                 and "do NOT say the genotype is the reference genotype" in system)
        sent = []

        def reply(kw):
            payload = json.loads(kw["messages"][1]["content"].split("\n")[-1])
            sent.extend(c["claim_id"] for c in payload["claims"])
            return json.dumps({c["claim_id"]: "%s (%s): %s" % (c["condition"], c["gene"], S3G_REFERENCE_LIE)
                               for c in payload["claims"]})
        args = types.SimpleNamespace(attempts=2)
        ir, _, _, _, _, _ = _with_chat(reply, lambda: stage3_run.run_skeleton(doc, path, digest, args, {}))
        _require("a release covered_reference claim was sent to the model: %r" % sorted(set(sent) & set(ref_claims)),
                 not set(sent) & set(ref_claims))
        got = {cl["claim_id"]: cl["text"] for sec in ir["sections"] for cl in sec["claims"] if cl["claim_id"] in ref_claims}
        _require("covered_reference text is not code-owned: %r" % got, got == ref_claims)
        for cid, text in got.items():
            _require("%s claims a reference genotype: %r" % (cid, text), "reference genotype" not in text)
        return True
    attempt("V030S3G.skeleton_model_cannot_claim_reference", skeleton_model_cannot_claim_reference)

    def full_model_reference_claim_is_rejected():
        import types
        directory = tempfile.mkdtemp(prefix="s3g-full-")
        doc, path, digest = _model_case(directory)
        by = {f["finding_id"]: f for f in doc["findings"]}
        for rsid, lie in (("rs6025", "Factor V Leiden thrombophilia (F5): both copies match the reference at "
                                     "this position; the effect allele was not found in the genotype."),
                          ("rs1800562", "rs1800562 is on the array and shows the reference genotype.")):
            fid = [f["finding_id"] for f in doc["findings"] if f["rsid"] == rsid][0]
            # v0.6.0 RD-79: a model reply holds none of the reserved content that only code writes
            report = importlib.import_module("test_report_content").strip_reserved(
                stage3_run.template_ir(doc, digest))
            for sec in report["sections"]:
                for cl in sec["claims"]:
                    if sec["section_id"] != "s_summary" and cl["citations"] and cl["citations"][0]["finding_id"] == fid:
                        cl["text"] = lie
            report.pop("generated_by", None)
            reply = json.dumps(report)
            args = types.SimpleNamespace(attempts=2)
            out, used, violations, fallback = _with_chat(
                lambda kw: reply, lambda: stage3_run.run_full(doc, path, digest, args, [], {}))
            _require("%s: a false reference claim was accepted (violations %r)" % (rsid, violations), fallback)
            _require("%s: no attempt names the reference-claim guard: %r" % (rsid, violations),
                     all("G3" in v for v in violations))
        # a covered_reference claim on two reference alleles keeps its true sentence
        report = importlib.import_module("test_report_content").strip_reserved(stage3_run.template_ir(doc, digest))
        report.pop("generated_by", None)
        out, used, violations, fallback = _with_chat(
            lambda kw: json.dumps(report), lambda: stage3_run.run_full(doc, path, digest, types.SimpleNamespace(attempts=1), [], {}))
        _require("the true template report was rejected: %r" % violations, not fallback)
        _require("the rs1799963 reference claim is missing",
                 any("both copies match the reference" in cl["text"] for sec in out["sections"] for cl in sec["claims"]
                     if cl["citations"] and by[cl["citations"][0]["finding_id"]]["rsid"] == "rs1799963"))
        return True
    attempt("V030S3G.full_model_reference_claim_is_rejected", full_model_reference_claim_is_rejected)

    def duplicate_conflict_is_cause_neutral():
        panel = read_panel()
        entries = {v["rsid"]: v for v in panel["variants"]}
        directory = tempfile.mkdtemp(prefix="s3g-dup-")
        for rsid, rows in (("rs6025", ("CC", "TT")), ("rs10741657", ("AA", "GG"))):
            v = entries[rsid]
            lines = ["#Invented synthetic raw data for the G-6 tests; not a real person.",
                     "#Data was collected using AncestryDNA array version: TESTARRAY-1",
                     "#Data is formatted using AncestryDNA converter version: TESTCONVERTER-1",
                     "#Genetic data is provided below as five TAB delimited columns.",
                     "#using human reference build 37.1 coordinates.",
                     "rsid\tchromosome\tposition\tallele1\tallele2"]
            lines += ["%s\t%s\t%s\t%s\t%s" % (rsid, v["chromosome"], v["position"], g[0], g[1]) for g in rows]
            raw = os.path.join(directory, "raw.dup.%s.txt" % rsid)
            with open(raw, "w", encoding="utf-8") as fh:
                fh.write("\n".join(lines) + "\n")
            doc, ir, errors = _s3_e2e(raw, panel)
            _require("%s: IR fails validation: %s" % (rsid, errors), not errors)
            f = [x for x in doc["findings"] if x["rsid"] == rsid][0]
            _require("%s: duplicate conflict not recorded: %r" % (rsid, f["state"]),
                     f["state"] == "covered_uninterpretable"
                     and "conflicting duplicate rows for this rsID in the file" in f["confidence"]["annotation_mapping"]["basis"])
            text = _s3g_claim(doc, ir, rsid)[2]
            want = S3G_UNINTERPRETABLE.format(label=v["condition"], gene=" (%s)" % v["gene"])
            _require("%s: sentence %r, want %r" % (rsid, text, want), text == want)
            _require("%s: the sentence names a cause" % rsid, "did not match" not in text)
        return True
    attempt("V030S3G.duplicate_conflict_is_cause_neutral", duplicate_conflict_is_cause_neutral)

    def not_assayable_sentence_is_exact():
        panel = read_panel()
        directory = tempfile.mkdtemp(prefix="s3g-na-")
        for v in panel["variants"][:1] + [x for x in panel["variants"] if x["rsid"] == "rs10741657"]:
            override = dict(panel, variants=[dict(x, assayability="not_assayable") if x is v else x
                                             for x in panel["variants"]])
            for geno in ((v["effect_allele"],) * 2, None):
                if geno is None:
                    raw = _s3_raw(directory, None, "raw.na.%s.txt" % v["rsid"])
                else:
                    raw = _s3f_raw(directory, v, geno, "raw.na.%s.eff.txt" % v["rsid"])
                doc, ir, errors = _s3_e2e(raw, override)
                _require("%s: IR fails validation: %s" % (v["rsid"], errors), not errors)
                f = [x for x in doc["findings"] if x["rsid"] == v["rsid"]][0]
                _require("%s: state %r" % (v["rsid"], f["state"]), f["state"] == "not_assayable")
                text = _s3g_claim(doc, ir, v["rsid"])[2]
                want = S3G_NOT_ASSAYABLE.format(label=v["condition"], gene=" (%s)" % v["gene"])
                _require("%s %s: sentence %r" % (v["rsid"], geno, text), text == want)
        return True
    attempt("V030S3G.not_assayable_sentence_is_exact", not_assayable_sentence_is_exact)


# =============================================================================
# v0.4.0 S1: disease-association curation rules (docs/disease-associations.md).
# Pure checkers on T1/T3/T4 rows; every fixture below is invented.
# =============================================================================
CONTRACT_REL = "docs/disease-associations.md"
CONTRACT_PATH = os.path.join(ROOT, *CONTRACT_REL.split("/"))
DISEASE_RT = "disease_association"
ANCESTRY_CODES = ("european", "east-asian", "south-asian", "african", "hispanic-latino",
                  "middle-eastern", "oceanian", "mixed", "other")
AF_GROUPS = ("afr", "amr", "asj", "eas", "fin", "nfe", "sas")
DISEASE_STAGES = ("discovery", "replication", "combined")
COHORT_KINDS = ("meta", "consortium", "biobank", "study")
META_DEFAULT_KINDS = ("meta", "consortium", "biobank")
DISEASE_DERIVED_CODES = ("single-study", "no-independent-confirmation", "conflicting-evidence",
                         "evidence-not-in-pack", "ancestry-unrecorded")
AF_FLAG = 0.20  # O-5 / D-3: a spread at or above this needs an owner decision (R161-03)
OWNER_DECISION_RE = re.compile(r"owner-decision:([A-Z][A-Za-z0-9]*(?:-[A-Za-z0-9]+)+)")
# Reason codes that describe the evidence state of a disease row (R160-F2, R161-05).
DISEASE_STATE_CODES = ("proxy-only", "label-mismatch") + DISEASE_DERIVED_CODES
DISEASE_SCOPE_CANDIDATES = ("rs10757278", "rs2200733", "rs11209026", "rs4245791")
DISEASE_SCOPE_CONTEXT = ("rs11887534",)
DISEASE_DIRECTION_FRAMES = {
    "susceptibility": ("susceptibility: each copy of the {X} allele is associated with higher odds of "
                       "{label} in studies; association wording only"),
    "protective": ("protective: each copy of the {X} allele is associated with lower odds of "
                   "{label} in studies; association wording only"),
}
DISEASE_T3_MEANINGS = {
    "susceptibility": ("one copy: higher association with {label}",
                       "two copies: further higher association with {label}"),
    "protective": ("one copy: lower association with {label}",
                   "two copies: further lower association with {label}"),
}
_SCAN_ID_RE = re.compile(r"\b(?:rs\d+|f_[0-9a-f]+|c_[0-9a-f]+|cl_[0-9a-f]+|s_[0-9a-z_]+)\b", re.I)
_SCAN_GENE_RE = re.compile(r"\b[A-Z][A-Za-z]*\d[A-Za-z0-9]*\b(?!\.\d)")


def read_contract():
    """The contract text, or "" when the file is missing (every pin then fails by assertion)."""
    try:
        with open(CONTRACT_PATH, encoding="utf-8") as fh:
            return fh.read()
    except FileNotFoundError:
        return ""


def contract_patterns(text):
    """[(id, group, regex)] from the r11 forbidden-pattern block of the contract."""
    m = re.search(r"<!-- r11-forbidden-patterns:begin -->(.*?)<!-- r11-forbidden-patterns:end -->", text, re.S)
    if not m:
        return []
    out = []
    for line in m.group(1).splitlines():
        hit = re.fullmatch(r"(FP-\d{2}) ([a-z-]+) (\S.*)", line)
        if hit:
            out.append(hit.groups())
    return out


def label_violations(label, patterns):
    """C-44: a disease label may contain a forbidden word only through the word "disease"."""
    t = re.sub(r"\bdisease\b", " ", label, flags=re.I)
    t = _SCAN_GENE_RE.sub(" ", _SCAN_ID_RE.sub(" ", t))
    return [pid for pid, _, rx in patterns if re.search(rx, t, re.I)]


def check_disease_labels(t1_rows, patterns):
    errors = []
    if not patterns:
        errors.append("disease-label-patterns-missing: the contract pattern block is absent")
    rows = [r for r in t1_rows if r["result type"] == DISEASE_RT]
    for r in rows:
        hits = label_violations(r["label used in report"], patterns)
        if hits:
            errors.append(f"disease-label-forbidden: {r['rsID']} {r['label used in report']!r} {hits}")
    return _result(errors, len(rows))


def disease_phenotype_matches(reported, label, aliases):
    """C-7: equality of the normalized strings with the label or an alias; never containment."""
    import evidence
    return evidence.norm_cond(reported) in evidence._condition_variants(label, aliases)


def disease_stage(row):
    """C-22 (R158-F5): (stage, codes, None) or (None, None, reason); reason is
    missing, grammar or stage-mismatch."""
    anc, size = row["sample ancestry"], row["sample size"]
    if anc in ("-", "") or size in ("-", ""):
        return None, None, "missing"
    ma = re.fullmatch(r"([a-z]+):([a-z-]+(?:\+[a-z-]+)*)", anc)
    ms = re.fullmatch(r"([a-z]+):(?:\d+/\d+|n=\d+)", size)
    if not ma or not ms or ma.group(1) not in DISEASE_STAGES or ms.group(1) not in DISEASE_STAGES:
        return None, None, "grammar"
    codes = ma.group(2).split("+")
    if any(c not in ANCESTRY_CODES for c in codes) or len(set(codes)) != len(codes):
        return None, None, "grammar"
    if ma.group(1) != ms.group(1):
        return None, None, "stage-mismatch"
    return ma.group(1), codes, None


def _cohort_kind(cohort):
    head = cohort.split("-", 1)[0]
    return head if "-" in cohort and head in COHORT_KINDS else None


def _items(cell):
    return [i.strip() for i in (cell or "").split("; ")]


_INDEP_RE = re.compile(r"independence:([a-z0-9-]+)\|([a-z0-9-]+)=([^ ;]+) \(([^;()]+)\)")
_OR_RE = re.compile(r"or:([A-Za-z0-9_-]+)=(\d+(?:\.\d+)?) \((\d+(?:\.\d+)?)-(\d+(?:\.\d+)?)\)")
_AF_RE = re.compile(r"af-spread:(\d+(?:\.\d+)?) over ([a-z]+(?:,[a-z]+)+)")


def independence_tokens(cell, pack_ids):
    """(valid {frozenset(cohort-a, cohort-b)}, malformed items). A token separates a pair
    only when every typed id it cites is well formed and in the evidence pack (R158-F3)."""
    valid, bad = set(), []
    for item in _items(cell):
        if not item.startswith("independence:"):
            continue
        m = _INDEP_RE.fullmatch(item)
        ids = m.group(3).split(",") if m else []
        if not m or m.group(1) == m.group(2) or not ids or \
                any(not typed_id_ok(i) or i not in pack_ids for i in ids):
            bad.append(item)
            continue
        valid.add(frozenset((m.group(1), m.group(2))))
    return valid, bad


def evaluate_disease(rows, effect_allele, label, aliases, pack_ids, separated=frozenset()):
    """Returns (status, groups, drops). Equality phenotype match (C-7), the Replication
    row rules, functional rows never count, stage ancestry and size (C-22), the
    meta-analysis default clustering (C-15 item 3) and two significant groups (C-15)."""
    drops, matched = {}, []
    for r in rows:
        if disease_phenotype_matches(r["trait (reported)"], label, aliases):
            matched.append(dict(r, **{"trait (reported)": label}))
        else:
            drops[r["row id"]] = "trait-mismatch"
    base_status, _, base = evaluate_replication(matched, effect_allele, label, aliases, pack_ids,
                                               parse_p=_parse_disease_p, threshold=DISEASE_P_THRESHOLD) \
        if matched else ("no-counted-evidence", [], {})
    info = {}
    for r in matched:
        rid, code = r["row id"], base[r["row id"]]
        if code is None and row_kind(r) != "gwas":
            code = "functional-not-counted"
        # R161-02: a counted row is bound to its own pack records.
        if code is None and r["orientation source"] != f"dbsnp:{r['rsID']}":
            code = "evidence-not-in-pack"
        if code is None and (f"gwas:{r['study accession']}" not in pack_ids or f"pmid:{r['PMID']}" not in pack_ids):
            code = "evidence-not-in-pack"
        if code is None and disease_stage(r)[0] is None:
            code = "ancestry-unrecorded"
        drops[rid] = code
        info[rid] = r
    eligible = sorted(rid for rid in info if drops[rid] is None)
    parent = {rid: rid for rid in eligible}

    def find(x):
        while parent[x] != x:
            x = parent[x]
        return x

    for a, b in itertools.combinations(eligible, 2):
        ra, rb = info[a], info[b]
        ca, cb = ra["cohort id"], rb["cohort id"]
        ka, kb = _cohort_kind(ca), _cohort_kind(cb)
        linked = (ra["PMID"] != "-" and ra["PMID"] == rb["PMID"]) or ca == cb \
            or b in split_ids(ra["overlap with"]) or a in split_ids(rb["overlap with"])
        meta_default = ("meta" in (ka, kb) and ka in META_DEFAULT_KINDS and kb in META_DEFAULT_KINDS
                        and frozenset((ca, cb)) not in separated)
        if linked or meta_default:
            parent[find(a)] = find(b)
    clusters = {}
    for rid in eligible:
        clusters.setdefault(find(rid), []).append(rid)
    groups = sorted(sorted(c) for c in clusters.values())
    significant = [g for g in groups
                   if any(value is not None and value <= DISEASE_P_THRESHOLD
                          for value, _ in (_parse_disease_p(info[r]["p-value"]) for r in g))]
    counted_dirs = {info[rid]["direction"] for rid in eligible}  # R161-06: counted rows only
    if {"up", "down"} <= counted_dirs:
        status = "conflicting-evidence"
    elif not groups:
        status = "no-counted-evidence"
    elif len(groups) < MIN_GROUPS:
        status = "single-study"
    elif len(significant) < MIN_GROUPS:
        status = "not-significant"
    else:
        status = "replicated"
    return status, groups, drops


def disease_exclusion_code(status, drops):
    if status == "replicated":
        return None
    if status == "conflicting-evidence":
        return status
    if "ancestry-unrecorded" in drops.values():
        return "ancestry-unrecorded"
    if status == "single-study":
        return status
    if status == "not-significant":
        return "no-independent-confirmation"
    soft = ("orientation-unverified", "cohort-unknown", "evidence-not-in-pack")
    return "evidence-not-in-pack" if any(c in soft for c in drops.values()) else "no-independent-confirmation"


def _derived_word(rows, drops):
    dirs = {r["direction"] for r in rows if drops.get(r["row id"]) is None}
    return {frozenset(("up",)): "susceptibility", frozenset(("down",)): "protective"}.get(frozenset(dirs))


def _check_disease_tokens(base, rows, groups, drops, word, aliases, pack_ids, af_exceptions):
    errors, rs = [], base["rsID"]
    rationale, limits = base["rationale"], base["limitations"]
    by_id = {r["row id"]: r for r in rows}
    valid, bad = independence_tokens(rationale, pack_ids)
    errors += [f"disease-token-malformed: {rs} {b!r}" for b in bad]
    for ga, gb in itertools.combinations(groups, 2):
        pairs = {frozenset((by_id[a]["cohort id"], by_id[b]["cohort id"])) for a in ga for b in gb}
        if not pairs & valid:
            errors.append(f"disease-independence-missing: {rs} groups {ga} and {gb}")
    ors = {}
    for item in _items(rationale):
        if item.startswith("or:"):
            m = _OR_RE.fullmatch(item)
            if not m:
                errors.append(f"disease-token-malformed: {rs} {item!r}")
            else:
                ors[m.group(1)] = tuple(float(x) for x in m.group(2, 3, 4))
    # R161-08: every counted row has its published per-copy ratio and interval; the token of the
    # strongest counted row of each group is that group's summary.
    recorded = sorted(rid for g in groups for rid in g)
    for strongest in recorded:
        if strongest not in ors:
            errors.append(f"disease-or-missing: {rs} {strongest}")
            continue
        value, low, high = ors[strongest]
        if (by_id[strongest]["direction"] == "up") != (value > 1) or value == 1:
            errors.append(f"disease-or-side: {rs} {strongest} {value} for {by_id[strongest]['direction']}")
        if not (0 < low <= value <= high):
            errors.append(f"disease-or-interval: {rs} {strongest} {value} ({low}-{high})")
    afs = [i for i in _items(rationale) if i.startswith("af-spread:")]
    m = _AF_RE.fullmatch(afs[0]) if len(afs) == 1 else None
    if not m or not 0 <= float(m.group(1)) <= 1 or any(g not in AF_GROUPS for g in m.group(2).split(",")) \
            or len(set(m.group(2).split(","))) != len(m.group(2).split(",")):
        errors.append(f"disease-af-spread: {rs} needs one parseable af-spread token")
    elif float(m.group(1)) >= AF_FLAG:  # R161-03: inclusive threshold (O-5)
        cited = [d.group(1) for d in map(OWNER_DECISION_RE.fullmatch, _items(limits)) if d]
        approved = af_exceptions.get(rs)
        if base["decision"] != "included" or not approved or cited != [approved]:
            errors.append(f"disease-af-flagged: {rs} spread {m.group(1)} needs an approved owner decision "
                          f"cited as owner-decision:<id> on an included row")
    import evidence
    reviewed = {evidence.norm_cond(i[len("alias-review:"):].split("=", 1)[0])
                for i in _items(rationale) if i.startswith("alias-review:") and "=" in i[len("alias-review:"):]}
    label_norm = evidence.norm_cond(base["label used in report"])
    for rid, r in by_id.items():
        alias = evidence.norm_cond(r["trait (reported)"])
        if drops.get(rid) is None and alias != label_norm and alias not in reviewed:
            errors.append(f"disease-alias-review-missing: {rs} {rid} uses {r['trait (reported)']!r}")
    derived = set()
    for rid, r in by_id.items():
        p = _parse_disease_p(r["p-value"])[0]
        if drops.get(rid) is None and p is not None and p <= DISEASE_P_THRESHOLD:
            derived.update(disease_stage(r)[1] or ())
    want = "ancestry-scope:" + ",".join(c for c in ANCESTRY_CODES if c in derived)
    scopes = [i for i in _items(limits) if i.startswith("ancestry-scope:")]
    if scopes != [want]:
        errors.append(f"disease-ancestry-scope: {rs} has {scopes}, derived {want!r}")
    return errors


def _check_disease_t3(base, t3_row, word):
    rs, label, errors = base["rsID"], base["label used in report"], []
    if t3_row is None:
        return [f"disease-t3-missing: {rs}"]
    if not inheritance_ok(t3_row["model"], DISEASE_RT, "-"):
        errors.append(f"disease-t3-model: {rs} {t3_row['model']!r} is not an allowed combination")
    if word in DISEASE_T3_MEANINGS:
        one, two = (m.format(label=label) for m in DISEASE_T3_MEANINGS[word])
        if (t3_row["one-copy meaning"], t3_row["two-copy meaning"]) != (one, two):
            errors.append(f"disease-t3-meaning: {rs}")
    ids = split_ids(t3_row["inheritance sources (typed ids)"])
    if not any(typed_id_ok(i) and i.split(":")[0] in HEALTH_SOURCE_TYPES for i in ids):
        errors.append(f"disease-t3-source: {rs}")
    return errors


def disease_evidence_state(base, rows, by_rs, aliases, pack_ids):
    """R160-F2 / R161-05: the one reason code an evidence state allows, or None when own
    matching rows exist (the replication status then decides)."""
    label, rs = base["label used in report"], base["rsID"]
    if rows:
        if all(not disease_phenotype_matches(r["trait (reported)"], label, aliases) for r in rows):
            return "label-mismatch"
        return None
    proxies = [i[len("proxy:"):] for i in _items(base["rationale"]) if re.fullmatch(r"proxy:rs\d+", i)]
    for p in proxies:
        if p != rs and f"dbsnp:{p}" in pack_ids and any(
                disease_phenotype_matches(r["trait (reported)"], label, aliases) for r in by_rs.get(p, [])):
            return "proxy-only"
    return "no-independent-confirmation"


def check_disease_table(t1_rows, t2_rows, t3_rows, t4_rows, aliases, pack_ids, af_exceptions=None):
    """af_exceptions: {rsID: owner decision id} approving a flagged frequency spread (O-5)."""
    af_exceptions = {} if af_exceptions is None else af_exceptions
    errors = []
    disease = [r for r in t1_rows if r["result type"] == DISEASE_RT]
    t2 = {r["rsID"] for r in t2_rows}
    t3 = {r["rsID"]: r for r in t3_rows}
    by_rs = {}
    for r in t4_rows:
        by_rs.setdefault(r["rsID"], []).append(r)
    for base in disease:
        rs, dec, code = base["rsID"], base["decision"], base["reason code"]
        rows = by_rs.get(rs, [])
        if rs in t2:
            errors.append(f"disease-has-t2: {rs}")
        separated = independence_tokens(base["rationale"], pack_ids)[0]
        status, groups, drops = evaluate_disease(rows, base["effect allele (fwd, GRCh37)"],
                                                 base["label used in report"], aliases, pack_ids, separated)
        cited = set(split_ids(base["sources (typed ids)"]))
        for r in rows:  # R161-02 / C-50: every GWAS study and publication of the row is cited
            if row_kind(r) == "gwas":
                for need in (f"gwas:{r['study accession']}", f"pmid:{r['PMID']}"):
                    if need not in cited:
                        errors.append(f"disease-t1-source-missing: {rs} {need}")
        for r in rows:
            rid = r["row id"]
            want = "yes" if drops[rid] is None else f"no:{drops[rid]}"
            if r["counted"] != want:
                errors.append(f"disease-t4-counted-claim: {rid} claims {r['counted']!r}, computed {want!r}")
            if drops[rid] is None and _cohort_kind(r["cohort id"]) is None:
                errors.append(f"disease-cohort-kind: {rid} {r['cohort id']!r}")
            if (r["sample ancestry"], r["sample size"]) != ("-", "-"):
                reason = disease_stage(r)[2]
                if reason in ("grammar", "stage-mismatch"):
                    errors.append(f"disease-t4-stage-{reason}: {rid}")
        word = _derived_word(rows, drops)
        if dec in ("included", "reserve"):
            if status != "replicated":
                errors.append(f"disease-not-replicated: {rs} is {status}")
            allele, label = base["effect allele (fwd, GRCh37)"], base["label used in report"]
            frames = {w: f.format(X=allele, label=label) for w, f in DISEASE_DIRECTION_FRAMES.items()}
            cell = base["direction/meaning"]
            if cell not in frames.values():
                errors.append(f"disease-direction-grammar: {rs} {cell!r}")
            elif word is None or cell != frames[word]:
                errors.append(f"disease-direction-word: {rs} cell does not match derived {word!r}")
            errors += _check_disease_tokens(base, rows, groups, drops, word, aliases, pack_ids, af_exceptions)
            errors += _check_disease_t3(base, t3.get(rs), word)
        elif dec == "excluded":
            if base["direction/meaning"] != "not applicable":
                errors.append(f"disease-direction-excluded: {rs} {base['direction/meaning']!r}")
            if code == "proxy-only" and rows:
                errors.append(f"disease-proxy-only-has-own-rows: {rs} has {len(rows)} T4 rows; "
                              f"use label-mismatch or a derived code")
            if code == "label-mismatch" and (not rows or any(drops[r["row id"]] != "trait-mismatch" for r in rows)):
                errors.append(f"disease-label-mismatch-invalid: {rs} needs own-rsID rows, all trait-mismatch")
            if code in DISEASE_DERIVED_CODES:
                derived = disease_exclusion_code(status, drops)
                if derived != code:
                    errors.append(f"disease-reason-derived: {rs} carries {code!r}, derived {derived!r}")
            state = disease_evidence_state(base, rows, by_rs, aliases, pack_ids)
            if code == "proxy-only" and not rows and state != "proxy-only":
                errors.append(f"disease-proxy-only-unsubstantiated: {rs} needs a proxy:rs<digits> token naming a "
                              f"linked rsID with an exact-label T4 row and its dbSNP record in the pack")
            if code in DISEASE_STATE_CODES and state is not None and code != state:
                errors.append(f"disease-reason-state: {rs} carries {code!r}, the evidence state allows only {state!r}")
    return _result(errors, len(disease) + sum(len(by_rs.get(b["rsID"], [])) for b in disease))


def check_disease_scope(t1_rows, entries):
    """C-52: the four candidates and the rs11887534 record each have a T1 row with a
    decision; included disease rows and disease target entries are the same set."""
    errors = []
    for rs in DISEASE_SCOPE_CANDIDATES:
        rows = [r for r in t1_rows if r["rsID"] == rs]
        if len(rows) != 1 or (rows[0]["category"], rows[0]["result type"]) != ("disease", DISEASE_RT) \
                or rows[0]["decision"] not in DECISIONS:
            errors.append(f"disease-scope-missing: {rs}")
            continue
        r = rows[0]
        if r["decision"] == "excluded":
            ids = split_ids(r["sources (typed ids)"])
            if r["reason code"] in ("-", "") or not ids or not all(typed_id_ok(i) for i in ids):
                errors.append(f"disease-scope-excluded-incomplete: {rs}")
    for rs in DISEASE_SCOPE_CONTEXT:
        if not any(r["rsID"] == rs and r["decision"] in DECISIONS for r in t1_rows):
            errors.append(f"disease-scope-context-missing: {rs}")
    kept = {r["rsID"] for r in t1_rows if r["result type"] == DISEASE_RT and r["decision"] == "included"}
    targets = {e.get("rsid") for e in entries if e.get("result_type") == DISEASE_RT}
    for rs in sorted(kept ^ targets):
        errors.append(f"disease-scope-bijection: {rs}")
    return _result(errors, len(DISEASE_SCOPE_CANDIDATES) + len(DISEASE_SCOPE_CONTEXT))


# --- disease fixtures ------------------------------------------------------------------
_D_LABEL = "Example disease"
_D_SUSC = DISEASE_DIRECTION_FRAMES["susceptibility"].format(X="A", label=_D_LABEL)
_D_PROT = DISEASE_DIRECTION_FRAMES["protective"].format(X="A", label=_D_LABEL)


def _d4(rid, n, cohort, p, direction="up", stage="discovery", anc="european", size="1200/3400",
        trait=_D_LABEL, rs="rs9100001", allele="A", counted="yes", overlap="-", pmid=None, size_stage=None):
    pmid = pmid or str(n)
    return {"rsID": rs, "row id": rid, "study accession": f"GCST{n}", "PMID": pmid,
            "trait (reported)": trait, "effect allele (fwd, GRCh37)": allele, "orientation": "verified",
            "orientation source": f"dbsnp:{rs}", "direction": direction, "p-value": p,
            "sample ancestry": "-" if anc == "-" else f"{stage}:{anc}",
            "sample size": "-" if size == "-" else f"{size_stage or stage}:{size}",
            "cohort id": cohort, "cohort source": f"pmid:{pmid}", "overlap with": overlap, "counted": counted}


def _d1(rs="rs9100001", **kw):
    row = _t1(rsid=rs, label=_D_LABEL, rt=DISEASE_RT, cat="disease", allele="A", meaning=_D_SUSC,
              src=f"dbsnp:{rs};gwas:GCST9100001;gwas:GCST9100002;pmid:9100001;pmid:9100002;gnomad:1-1000-G-A",
              why=("replication: replicated; strand: non-palindromic G/A; report-safety: association wording; "
                         "independence:study-alpha|biobank-beta=pmid:9100001,pmid:9100002 "
                         "(separate recruitment named in both papers); or:d1=1.20 (1.10-1.31); "
                         "or:d2=1.15 (1.08-1.23); af-spread:0.05 over afr,eas,nfe"),
              lim="array presence not verified; ancestry-scope:european,east-asian")
    row.update({SHORT[k]: v for k, v in kw.items()})
    return row


def disease_world():
    rows = [_d4("d1", 9100001, "study-alpha", "2e-9"),
            _d4("d2", 9100002, "biobank-beta", "4e-8", anc="east-asian", size="n=5000")]
    t3 = [_t3("rs9100001", "SUSC", f"one copy: higher association with {_D_LABEL}",
              f"two copies: further higher association with {_D_LABEL}", "pmid:9100003")]
    return {"t1": [_d1()], "t2": [], "t3": t3, "t4": rows, "aliases": {}, "entries": []}


def _dpack(w):
    """The fixture evidence pack: T4 provenance plus the typed sources of the disease T1
    rows (standing in for the candidate's T5 inventory)."""
    ids = set(_pack_ids(w["t4"]))
    for r in w["t1"]:
        if r["result type"] == DISEASE_RT:
            ids.update(i for i in split_ids(r["sources (typed ids)"]) if typed_id_ok(i))
    return ids


def disease_c16_legacy_p_value_semantics():
    """r204-F4 (RC-0.6, disease C-16): the reserved disease evaluator keeps the float behavior of v0.4.0 (an underflowing
    value is p-malformed and the status stays single-study; a value one unit above 5e-8 in the 17th digit rounds onto the
    boundary). It passes on the pre-RC-4 base; the exact parser serves the existing pairs and the two new pairs only."""
    for cell, expected in (("1e-400", ("single-study", "p-malformed")),
                           ("6e-22136", ("single-study", "p-malformed")),
                           ("5.00000000000000001e-8", ("replicated", None)),
                           ("4e-8", ("replicated", None)), ("6e-8", ("not-significant", None))):
        w = disease_world()
        w["t4"][1]["p-value"] = cell
        status, _, drops = evaluate_disease(w["t4"], "A", _D_LABEL, {}, _dpack(w))
        _require(f"C-16 {cell}: {status}, {drops['d2']}", (status, drops["d2"]) == expected)
    _require("the exact parser still serves the existing pairs: 1e-400 parses",
             _parse_p("1e-400") == (Decimal("1e-400"), None))
    return True


def disease_c16_legacy_ancestry_scope_semantics():
    """r204-F4 (disease C-16): the ancestry scope derived for a disease row uses the same float significance as the
    replication status, so a row at the 17-digit boundary still counts for its ancestry (v0.4.0 behavior)."""
    w = disease_world()
    w["t4"][1]["p-value"] = "5.00000000000000001e-8"
    errors = _dcheck(w)
    _require(f"the float boundary row is significant for status and for the ancestry scope: {list(errors)}", not errors)
    return True


def _dcheck(w, pack=None):
    pack = _dpack(w) if pack is None else pack
    return check_disease_table(w["t1"], w["t2"], w["t3"], w["t4"], w["aliases"], pack)


def _dstatus(w, separated=frozenset()):
    b = w["t1"][0]
    return evaluate_disease(w["t4"], b["effect allele (fwd, GRCh37)"], b["label used in report"],
                            w["aliases"], _dpack(w), separated)


def _scope_t1(decision="excluded"):
    rows = [_t1(rsid=rs, label=f"Example disease {w}", rt=DISEASE_RT, cat="disease", allele="-",
                meaning="not applicable", src=f"dbsnp:{rs}", dec=decision,
                code="no-independent-confirmation" if decision == "excluded" else "-")
            for rs, w in zip(DISEASE_SCOPE_CANDIDATES, ("one", "two", "three", "four"))]
    rows.append(_t1(rsid="rs11887534", dec="excluded", code="palindromic"))
    return rows


def _run_disease(attempt):
    def no_errors(res, label):
        _clean(res, label)
        return True

    # --- pairs: the T1 checker accepts the new pair; the targets-entry checker still rejects it.
    def t1_accepts_disease_pair():
        for dec in DECISIONS:
            code = "-" if dec != "excluded" else "label-mismatch"
            _clean(check_t1_pairs([_t1(rsid="rs9100041", cat="disease", rt=DISEASE_RT, dec=dec, code=code)]),
                   f"T1 disease pair {dec}")
        return True
    attempt("DA.syn_t1_pairs_accept_disease_pair", t1_accepts_disease_pair)

    def entries_still_reject_disease_pair():
        _has(check_pairs([{"rsid": "rs9100041", "category": "disease", "result_type": DISEASE_RT}]),
             "pair-invalid: rs9100041", "targets entry with the disease pair before S3")
        return True
    attempt("DA.syn_target_entries_reject_disease_pair_until_s3", entries_still_reject_disease_pair)

    def t1_rejects_wrong_disease_pairs():
        for cat, rt in (("disease", "risk_association"), ("disease", "trait"), ("carrier", DISEASE_RT),
                        ("trait", DISEASE_RT), ("Disease", DISEASE_RT), ("disease", "Disease_association"),
                        ("disease", "disease_associations"), ("disease", "carrier_status")):
            _has(check_t1_pairs([_t1(rsid="rs9100042", cat=cat, rt=rt)]), "pair-invalid: rs9100042", f"{cat}/{rt}")
        return True
    attempt("DA.syn_t1_pairs_reject_other_disease_pairs", t1_rejects_wrong_disease_pairs)

    # --- reason codes (O-12, R158-F7) and the doc list.
    def new_reason_codes_accepted():
        for code in ("proxy-only", "ancestry-unrecorded"):
            _clean(check_decisions([_t1(rsid="rs9100043", dec="excluded", code=code)]), code)
            good = "## Reason codes\n\n" + "\n".join(f"- `{c}`" for c in REASON_CODES) + "\n"
            _has(check_reason_code_list(good.replace(f"- `{code}`\n", "")), code, f"doc list lacks {code}")
        _has(check_decisions([_t1(rsid="rs9100043", dec="excluded", code="proxy-onlyy")]), "reason-unknown", "typo")
        return True
    attempt("DA.syn_reason_codes_proxy_only_and_ancestry_unrecorded", new_reason_codes_accepted)

    # --- gnomad typed id (O-9).
    def gnomad_typed_id():
        for good in ("gnomad:1-1000-G-A", "gnomad:22-123456-AT-A", "gnomad:X-5-C-T"):
            _require(f"{good} accepted", typed_id_ok(good))
        for bad in ("gnomad:1-1000-G", "gnomad:chr1-1000-G-A", "gnomad:1-1000-g-a", "gnomad:1-x-G-A", "gnomad:"):
            _require(f"{bad} rejected", not typed_id_ok(bad))
        _clean(check_provenance([_d1()]), "disease row with a gnomad source")
        return True
    attempt("DA.syn_gnomad_typed_id", gnomad_typed_id)

    # --- the accepting world.
    def world_accepts():
        res = _dcheck(disease_world())
        _clean(res, "disease world")
        _require("rows checked", res.rows_checked >= 3)
        _require("status replicated", _dstatus(disease_world())[0] == "replicated")
        return True
    attempt("DA.syn_disease_world_accepts", world_accepts)

    def rejects(name, mutate, code, pack=None):
        def fn():
            w = disease_world()
            mutate(w)
            _has(_dcheck(w, pack), code, name)
            return True
        attempt(f"DA.syn_disease_rejects_{name}", fn)

    # C-7 / C-8: equality, never containment.
    def composite(w):
        w["t4"][1]["trait (reported)"] = "Example disease or other disease"
        w["t4"][1]["counted"] = "no:trait-mismatch"
    rejects("composite_trait_not_counted", composite, "disease-not-replicated: rs9100001 is single-study")

    def composite_status():
        w = disease_world()
        composite(w)
        status, _, drops = _dstatus(w)
        _require(f"composite drop {drops}", drops["d2"] == "trait-mismatch" and status == "single-study")
        w = disease_world()
        w["t4"][1]["trait (reported)"] = "Example disease (early onset)"
        _require("subtype dropped", _dstatus(w)[2]["d2"] == "trait-mismatch")
        w = disease_world()
        w["t4"][1]["trait (reported)"] = "example  DISEASE"
        _require("normalized equality counts", _dstatus(w)[2]["d2"] is None)
        return True
    attempt("DA.syn_disease_equality_not_containment", composite_status)

    def alias_counts_with_review():
        w = disease_world()
        w["aliases"] = {"example group": [_D_LABEL, "Example sickness"]}
        w["t4"][1]["trait (reported)"] = "Example sickness"
        _has(_dcheck(w), "disease-alias-review-missing", "alias used without review token")
        w["t1"][0]["rationale"] += "; alias-review:Example sickness=registry synonym of the same disease"
        _clean(_dcheck(w), "alias with review token")
        return True
    attempt("DA.syn_disease_alias_review_token", alias_counts_with_review)

    # C-15 / O-6: two groups each with a significant row.
    def second_group_not_significant(w):
        w["t4"][1]["p-value"] = "1e-6"
        w["t1"][0]["limitations"] = "array presence not verified; ancestry-scope:european"
    rejects("second_group_not_significant", second_group_not_significant,
            "disease-not-replicated: rs9100001 is not-significant")

    def second_group_rule_maps_code():
        w = disease_world()
        second_group_not_significant(w)
        status, _, drops = _dstatus(w)
        _require(f"status {status}", status == "not-significant")
        _require("code", disease_exclusion_code(status, drops) == "no-independent-confirmation")
        w["t1"][0].update({SHORT["dec"]: "excluded", SHORT["code"]: "no-independent-confirmation",
                           SHORT["meaning"]: "not applicable"})
        _clean(_dcheck(w), "excluded with the derived code")
        w["t1"][0][SHORT["code"]] = "single-study"
        _has(_dcheck(w), "disease-reason-derived", "wrong derived code")
        return True
    attempt("DA.syn_disease_second_significant_group_code", second_group_rule_maps_code)

    def same_pmid_one_group(w):
        w["t4"][1]["PMID"] = "9100001"
        w["t4"][1]["cohort source"] = "pmid:9100001"
    rejects("same_publication_one_group", same_pmid_one_group, "disease-not-replicated: rs9100001 is single-study")

    def functional_never_counts():
        w = disease_world()
        fn = _d4("f1", 9100009, "study-gamma", "-")
        fn.update({"study accession": "-", "counted": "no:functional-not-counted"})
        w["t4"] = [w["t4"][0], fn]
        status, _, drops = _dstatus(w)
        _require(f"functional {drops} {status}", drops["f1"] == "functional-not-counted" and status == "single-study")
        return True
    attempt("DA.syn_disease_functional_never_counts", functional_never_counts)
    attempt("DA.c16_legacy_p_value_semantics", disease_c16_legacy_p_value_semantics)
    attempt("DA.c16_legacy_ancestry_scope_semantics", disease_c16_legacy_ancestry_scope_semantics)

    # C-15 item 3 (R158-F3): unlisted meta-analyses cluster by default.
    def two_metas(w):
        w["t4"][0]["cohort id"] = "meta-one"
        w["t4"][1]["cohort id"] = "meta-two"
        w["t1"][0]["rationale"] = w["t1"][0]["rationale"].replace(
            "independence:study-alpha|biobank-beta=pmid:9100001,pmid:9100002 (separate recruitment named in both papers); ", "")
    rejects("two_meta_analyses_cluster_by_default", two_metas, "disease-not-replicated: rs9100001 is single-study")

    def meta_defaults():
        w = disease_world()
        two_metas(w)
        _require("two metas one group", _dstatus(w)[0] == "single-study")
        w = disease_world()
        w["t4"][0]["cohort id"] = "meta-one"
        _require("meta with biobank one group", _dstatus(w)[0] == "single-study")
        w = disease_world()
        w["t4"][0]["cohort id"] = "meta-one"
        w["t4"][1]["cohort id"] = "study-beta"
        _require("meta with a study cohort stays separate", _dstatus(w)[0] == "replicated")
        w = disease_world()
        two_metas(w)
        token = "independence:meta-one|meta-two=pmid:9100001,pmid:9100002 (component lists are disjoint)"
        w["t1"][0]["rationale"] += "; " + token
        _clean(_dcheck(w), "metas separated by a token citing pack evidence")
        w["t1"][0]["rationale"] = w["t1"][0]["rationale"].replace("pmid:9100001,pmid:9100002 (component",
                                                                  "pmid:9199999 (component")
        _has(_dcheck(w), "disease-token-malformed", "token citing evidence outside the pack")
        _has(_dcheck(w), "disease-not-replicated", "token outside the pack does not separate")
        return True
    attempt("DA.syn_disease_meta_analysis_default_overlap", meta_defaults)

    def independence_missing(w):
        w["t1"][0]["rationale"] = w["t1"][0]["rationale"].replace(
            "independence:study-alpha|biobank-beta=pmid:9100001,pmid:9100002 (separate recruitment named in both papers); ", "")
    rejects("independence_token_missing", independence_missing, "disease-independence-missing")

    def independence_without_evidence(w):
        w["t1"][0]["rationale"] = w["t1"][0]["rationale"].replace(
            "=pmid:9100001,pmid:9100002 (separate", "=study-alpha (separate")
    rejects("independence_token_without_typed_source", independence_without_evidence, "disease-token-malformed")

    def cohort_kind(w):
        w["t4"][0]["cohort id"] = "alpha"
    rejects("cohort_without_kind_prefix", cohort_kind, "disease-cohort-kind")

    # C-22 / C-23 (R158-F5): stage ancestry and size per row; scope parity.
    def stage_mismatch(w):
        w["t4"][1] = _d4("d2", 9100002, "biobank-beta", "4e-8", anc="east-asian", size="n=5000",
                         size_stage="replication")
    rejects("stage_mismatch_between_cells", stage_mismatch, "disease-t4-stage-stage-mismatch")

    def stage_grammar(w):
        w["t4"][1]["sample ancestry"] = "discovery:East Asian"
    rejects("ancestry_cell_outside_vocabulary", stage_grammar, "disease-t4-stage-grammar")

    def ancestry_missing(w):
        w["t4"][1]["sample ancestry"] = "-"
        w["t4"][1]["counted"] = "no:ancestry-unrecorded"
    rejects("ancestry_unrecorded_row_not_counted", ancestry_missing, "disease-not-replicated: rs9100001 is single-study")

    def ancestry_code():
        w = disease_world()
        ancestry_missing(w)
        w["t1"][0].update({SHORT["dec"]: "excluded", SHORT["code"]: "ancestry-unrecorded",
                           SHORT["meaning"]: "not applicable"})
        _clean(_dcheck(w), "excluded ancestry-unrecorded")
        w["t1"][0][SHORT["code"]] = "single-study"
        _has(_dcheck(w), "disease-reason-derived", "single-study where ancestry-unrecorded is derived")
        return True
    attempt("DA.syn_disease_ancestry_unrecorded_code", ancestry_code)

    def scope_wrong(w):
        w["t1"][0]["limitations"] = "array presence not verified; ancestry-scope:european"
    rejects("ancestry_scope_narrower_than_rows", scope_wrong, "disease-ancestry-scope")

    def scope_wide(w):
        w["t1"][0]["limitations"] = "array presence not verified; ancestry-scope:european,east-asian,african"
    rejects("ancestry_scope_wider_than_rows", scope_wide, "disease-ancestry-scope")

    def scope_order(w):
        w["t1"][0]["limitations"] = "array presence not verified; ancestry-scope:east-asian,european"
    rejects("ancestry_scope_out_of_order", scope_order, "disease-ancestry-scope")

    def scope_uses_replication_stage_only_when_row_is():
        w = disease_world()
        w["t4"][1] = _d4("d2", 9100002, "biobank-beta", "4e-8", stage="replication", anc="african",
                         size="n=5000")
        w["t1"][0]["limitations"] = "array presence not verified; ancestry-scope:european,african"
        _clean(_dcheck(w), "replication-stage row brings its own ancestry")
        return True
    attempt("DA.syn_disease_scope_from_row_stage", scope_uses_replication_stage_only_when_row_is)

    # C-20: or: token side and interval.
    def or_wrong_side(w):
        w["t1"][0]["rationale"] = w["t1"][0]["rationale"].replace("or:d2=1.15 (1.08-1.23)", "or:d2=0.87 (0.81-0.93)")
    rejects("or_on_wrong_side_of_one", or_wrong_side, "disease-or-side")

    def or_interval(w):
        w["t1"][0]["rationale"] = w["t1"][0]["rationale"].replace("or:d2=1.15 (1.08-1.23)", "or:d2=1.15 (1.18-1.23)")
    rejects("or_outside_interval", or_interval, "disease-or-interval")

    def or_missing(w):
        w["t1"][0]["rationale"] = w["t1"][0]["rationale"].replace("; or:d2=1.15 (1.08-1.23)", "")
    rejects("or_token_missing", or_missing, "disease-or-missing")

    def protective_world():
        w = disease_world()
        for r in w["t4"]:
            r["direction"] = "down"
        b = w["t1"][0]
        b[SHORT["meaning"]] = _D_PROT
        b["rationale"] = b["rationale"].replace("or:d1=1.20 (1.10-1.31)", "or:d1=0.80 (0.74-0.87)") \
            .replace("or:d2=1.15 (1.08-1.23)", "or:d2=0.85 (0.79-0.92)")
        w["t3"][0]["one-copy meaning"] = f"one copy: lower association with {_D_LABEL}"
        w["t3"][0]["two-copy meaning"] = f"two copies: further lower association with {_D_LABEL}"
        _clean(_dcheck(w), "protective world")
        b["rationale"] = b["rationale"].replace("or:d2=0.85 (0.79-0.92)", "or:d2=1.15 (1.08-1.23)")
        _has(_dcheck(w), "disease-or-side", "protective row with a ratio above one")
        return True
    attempt("DA.syn_disease_protective_world", protective_world)

    # C-13 / C-14: direction grammar and word.
    for name, cell in (("trailing_space", _D_SUSC + " "), ("wrong_label_case", _D_SUSC.replace(_D_LABEL, "example disease")),
                       ("other_allele", _D_SUSC.replace("the A allele", "the G allele")),
                       ("trait_grammar", "each copy of the A allele is associated with higher Example disease in studies; "
                                         "no more than association wording"),
                       ("no_prefix", _D_SUSC.split(": ", 1)[1])):
        rejects(f"direction_grammar_{name}", lambda w, cell=cell: w["t1"][0].update({SHORT["meaning"]: cell}),
                "disease-direction-grammar")
    rejects("direction_word_disagrees_with_rows", lambda w: w["t1"][0].update({SHORT["meaning"]: _D_PROT}),
            "disease-direction-word")

    def mixed_directions(w):
        w["t4"][1]["direction"] = "down"
    rejects("mixed_directions", mixed_directions, "disease-not-replicated: rs9100001 is conflicting-evidence")

    def af_missing(w):
        w["t1"][0]["rationale"] = w["t1"][0]["rationale"].replace("; af-spread:0.05 over afr,eas,nfe", "")
    rejects("af_spread_missing", af_missing, "disease-af-spread")
    rejects("af_spread_bad_group", lambda w: w["t1"][0].update(
        {"rationale": w["t1"][0]["rationale"].replace("afr,eas,nfe", "afr,xyz")}), "disease-af-spread")
    rejects("af_spread_out_of_range", lambda w: w["t1"][0].update(
        {"rationale": w["t1"][0]["rationale"].replace("af-spread:0.05", "af-spread:1.5")}), "disease-af-spread")

    # C-31: T3 SUSC combination; no T2 row.
    rejects("t3_missing", lambda w: w.update({"t3": []}), "disease-t3-missing")
    rejects("t3_model_not_susc", lambda w: w["t3"][0].update({"model": "AD-IP"}), "disease-t3-model")
    rejects("t3_carrier_meaning", lambda w: w["t3"][0].update({"one-copy meaning": "one copy: carrier"}),
            "disease-t3-meaning")
    rejects("t3_clinvar_only_source", lambda w: w["t3"][0].update(
        {"inheritance sources (typed ids)": "clinvar:vcv:9100001"}), "disease-t3-source")
    rejects("t2_row_present", lambda w: w["t2"].append(_t2("rs9100001", "A", "-", "-", "-", "-", "-")),
            "disease-has-t2")

    def susc_combination():
        _require("SUSC with disease_association and no group", inheritance_ok("SUSC", DISEASE_RT, "-"))
        for m, g in (("SUSC", "P"), ("AD-IP", "-"), ("AR", "-"), ("n/a", "-")):
            _require(f"{m}/{g} not allowed for disease", not inheritance_ok(m, DISEASE_RT, g))
        w = disease_world()
        _clean(check_inheritance_table(w["t1"], w["t3"]), "inheritance table accepts SUSC on a disease row")
        w["t3"][0]["model"] = "AR"
        _has(check_inheritance_table(w["t1"], w["t3"]), "model-result-type", "AR on a disease row")
        return True
    attempt("DA.syn_disease_t3_susc_combination", susc_combination)

    # C-12 / C-49 (R158-F7): proxy-only and label-mismatch are exclusive.
    def excluded(w, code):
        w["t1"][0].update({SHORT["dec"]: "excluded", SHORT["code"]: code, SHORT["meaning"]: "not applicable"})

    def proxy_with_own_rows(w):
        excluded(w, "proxy-only")
    rejects("proxy_only_with_own_rsid_rows", proxy_with_own_rows, "disease-proxy-only-has-own-rows")

    def label_mismatch_with_counted(w):
        excluded(w, "label-mismatch")
    rejects("label_mismatch_with_matching_rows", label_mismatch_with_counted, "disease-label-mismatch-invalid")

    def f7_positive():
        w = disease_world()
        w["t4"] = []
        excluded(w, "proxy-only")
        # r162 (R160-F2, R161-05): replaces `_clean(..., "proxy-only without own rows")`; an empty T4
        # with no linked evidence is no-independent-confirmation, never proxy-only.
        _has(_dcheck(w), "disease-proxy-only-unsubstantiated", "proxy-only without own rows or linked evidence")
        excluded(w, "label-mismatch")
        _has(_dcheck(w), "disease-label-mismatch-invalid", "label-mismatch without own rows")
        excluded(w, "no-independent-confirmation")
        _clean(_dcheck(w), "no own rows and no proxies")
        w = disease_world()
        for r in w["t4"]:
            r["trait (reported)"] = "LDL cholesterol levels"
            r["counted"] = "no:trait-mismatch"
        excluded(w, "label-mismatch")
        _clean(_dcheck(w), "label-mismatch with own rows, all mismatched")
        excluded(w, "proxy-only")
        _has(_dcheck(w), "disease-proxy-only-has-own-rows", "proxy-only with mismatched own rows")
        return True
    attempt("DA.syn_disease_proxy_only_label_mismatch_exclusive", f7_positive)

    rejects("excluded_row_with_direction", lambda w: excluded(w, "owner-declined") or w["t1"][0].update(
        {SHORT["meaning"]: _D_SUSC}), "disease-direction-excluded")
    rejects("counted_claim_wrong", lambda w: w["t4"][1].update({"counted": "no:trait-mismatch"}),
            "disease-t4-counted-claim")

    # C-44: labels cannot carry forbidden words.
    def labels():
        pats = contract_patterns(read_contract())
        # r162: 31 -> 33 (FP-32 reassurance, FP-33 absent follow-up; R160-F1, R161-09)
        _require(f"contract pattern block parsed ({len(pats)} patterns)", len(pats) == 33)
        _clean(check_disease_labels([_d1()], pats), "plain disease label")
        for label in ("Coronary artery disease", "Crohn's disease", "Atrial fibrillation", "Gallstone disease"):
            _require(f"{label} allowed", not label_violations(label, pats))
        for label in ("Hereditary example disease", "Example disease risk gene", "Example 2 disease",
                      "Protection from example disease"):
            _has(check_disease_labels([_d1(label=label)], pats), "disease-label-forbidden", label)
        return True
    attempt("DA.syn_disease_label_scanned_against_contract_patterns", labels)

    # C-52: scope pin and the all-excluded outcome.
    def scope_all_excluded():
        _clean(check_disease_scope(_scope_t1(), []), "all-excluded outcome")
        t1 = _scope_t1()
        _has(check_disease_scope(t1[1:], []), "disease-scope-missing: rs10757278", "candidate row missing")
        _has(check_disease_scope(t1[:4], []), "disease-scope-context-missing: rs11887534", "context row missing")
        t1 = _scope_t1()
        t1[2][SHORT["code"]] = "-"
        _has(check_disease_scope(t1, []), "disease-scope-excluded-incomplete: rs11209026", "no reason code")
        t1 = _scope_t1()
        t1[3][SHORT["src"]] = "rs4245791"
        _has(check_disease_scope(t1, []), "disease-scope-excluded-incomplete: rs4245791", "untyped source")
        t1 = _scope_t1()
        t1[0].update({SHORT["dec"]: "included", SHORT["code"]: "-"})
        _has(check_disease_scope(t1, []), "disease-scope-bijection: rs10757278", "included without entry")
        _clean(check_disease_scope(t1, [{"rsid": "rs10757278", "result_type": DISEASE_RT}]), "included with entry")
        _has(check_disease_scope(_scope_t1(), [{"rsid": "rs2200733", "result_type": DISEASE_RT}]),
             "disease-scope-bijection: rs2200733", "entry for an excluded row")
        t1 = _scope_t1()
        t1[1][SHORT["rt"]] = "risk_association"
        _has(check_disease_scope(t1, []), "disease-scope-missing: rs2200733", "candidate with a non-disease pair")
        return True
    attempt("DA.syn_disease_scope_pin_and_all_excluded", scope_all_excluded)

    def scope_constants():
        _require("four candidates", DISEASE_SCOPE_CANDIDATES == ("rs10757278", "rs2200733", "rs11209026", "rs4245791"))
        _require("context record", DISEASE_SCOPE_CONTEXT == ("rs11887534",))
        text = read_doc()
        body = section_body(text, "Disease associations") or ""
        for rs in DISEASE_SCOPE_CANDIDATES + DISEASE_SCOPE_CONTEXT:
            _require(f"doc scope names {rs}", rs in body)
        return True
    attempt("DA.disease_scope_constants_match_doc", scope_constants)

    def real_doc_disease_rules():
        tables = doc_tables(read_doc())
        res = check_disease_table(tables["T1"], tables["T2"], tables["T3"], tables["T4"],
                                  __import__("evidence").load_aliases(ALIASES_PATH),
                                  pack_ids_from_inventory(tables["T5"]))
        _require("; ".join(res), not res)
        pats = contract_patterns(read_contract())
        lab = check_disease_labels(tables["T1"], pats)
        _require("; ".join(lab), not lab)
        print(f"  detail DA.real_doc_disease_rules: rows_checked={res.rows_checked}")
        return True
    attempt("DA.real_doc_disease_rules", real_doc_disease_rules)


# =============================================================================
# v0.4.0 S1 FIX r162: regressions for the r160/r161 code-review findings.
# =============================================================================
def _run_disease_fix(attempt):
    # S-02 / R161-02: a counted row is bound to its own rsID's dbSNP record and its own GCST.
    def wrong_rsid_dbsnp():
        w = disease_world()
        w["t4"][1]["orientation source"] = "dbsnp:rs9100099"
        drops = _dstatus(w)[2]
        _require(f"row oriented by another marker's dbSNP record is dropped, got {drops}",
                 drops["d2"] == "evidence-not-in-pack")
        _has(_dcheck(w), "disease-not-replicated: rs9100001 is single-study", "wrong-rsID dbSNP record")
        return True
    attempt("DA.fix_s02_wrong_rsid_dbsnp_drops_row", wrong_rsid_dbsnp)

    def missing_gcst():
        w = disease_world()
        b = w["t1"][0]
        b[SHORT["src"]] = b[SHORT["src"]].replace("gwas:GCST9100002;", "")
        drops = _dstatus(w)[2]
        _require(f"row whose GCST is not in the pack is dropped, got {drops}", drops["d2"] == "evidence-not-in-pack")
        res = _dcheck(w)
        _has(res, "disease-not-replicated: rs9100001 is single-study", "GCST missing from T1 and the pack")
        _has(res, "disease-t1-source-missing: rs9100001 gwas:GCST9100002", "GCST missing from T1 sources")
        return True
    attempt("DA.fix_s02_missing_gcst_drops_row", missing_gcst)

    # S-03 / R161-03: a spread at or above 0.20 needs an owner decision (O-5).
    def af_flag():
        for spread in ("0.20", "0.200", "0.45"):
            w = disease_world()
            w["t1"][0]["rationale"] = w["t1"][0]["rationale"].replace("af-spread:0.05", f"af-spread:{spread}")
            _has(_dcheck(w), "disease-af-flagged: rs9100001", f"spread {spread} without an owner decision")
        w = disease_world()
        w["t1"][0]["rationale"] = w["t1"][0]["rationale"].replace("af-spread:0.05", "af-spread:0.199")
        _clean(_dcheck(w), "spread 0.199 needs no decision")
        return True
    attempt("DA.fix_s03_af_flag_inclusive_needs_owner_decision", af_flag)

    # L-F2 = S-05 / R160-F2, R161-05: one reason code per evidence state.
    def reason_state():
        w = disease_world()
        w["t4"] = []
        w["t1"][0].update({SHORT["dec"]: "excluded", SHORT["code"]: "proxy-only", SHORT["meaning"]: "not applicable"})
        _has(_dcheck(w), "disease-proxy-only-unsubstantiated: rs9100001", "proxy-only with no linked evidence")
        w = disease_world()
        for r in w["t4"]:
            r["trait (reported)"] = "LDL cholesterol levels"
            r["counted"] = "no:trait-mismatch"
        w["t1"][0].update({SHORT["dec"]: "excluded", SHORT["code"]: "no-independent-confirmation",
                           SHORT["meaning"]: "not applicable"})
        _has(_dcheck(w), "disease-reason-state: rs9100001", "own rows all mismatched need label-mismatch")
        return True
    attempt("DA.fix_s05_one_reason_code_per_evidence_state", reason_state)

    # S-06 / R161-06: only counted rows decide conflicting-evidence.
    def dropped_rows_do_not_conflict():
        w = disease_world()
        fn = _d4("f1", 9100009, "study-gamma", "-", direction="down", counted="no:functional-not-counted")
        fn["study accession"] = "-"
        w["t4"].append(fn)
        status = _dstatus(w)[0]
        _require(f"a contrary functional row does not veto two groups, got {status}", status == "replicated")
        w = disease_world()
        w["t4"].append(_d4("d9", 9100002, "biobank-beta", "1e-9", direction="down", anc="-",
                           counted="no:ancestry-unrecorded"))
        status = _dstatus(w)[0]
        _require(f"a contrary ancestry-unrecorded row does not veto two groups, got {status}", status == "replicated")
        w = disease_world()
        w["t4"][1]["direction"] = "down"
        _require("a counted contrary row still conflicts", _dstatus(w)[0] == "conflicting-evidence")
        return True
    attempt("DA.fix_s06_dropped_rows_do_not_decide_conflict", dropped_rows_do_not_conflict)

    # S-08 / R161-08: the odds ratio and interval are recorded for every counted row.
    def or_every_counted_row():
        w = disease_world()
        w["t4"].append(_d4("d3", 9100003, "study-alpha", "3e-8"))
        b = w["t1"][0]
        b[SHORT["src"]] += ";gwas:GCST9100003;pmid:9100003"
        _has(_dcheck(w), "disease-or-missing: rs9100001 d3", "second counted row of a group without or:")
        return True
    attempt("DA.fix_s08_or_token_for_every_counted_row", or_every_counted_row)

    def or_every_counted_row_positive():
        w = disease_world()
        w["t4"].append(_d4("d3", 9100003, "study-alpha", "3e-8"))
        b = w["t1"][0]
        b[SHORT["src"]] += ";gwas:GCST9100003;pmid:9100003"
        b["rationale"] += "; or:d3=1.18 (1.06-1.31)"
        _clean(_dcheck(w), "every counted row recorded")
        b["rationale"] = b["rationale"].replace("or:d3=1.18 (1.06-1.31)", "or:d3=0.90 (0.85-0.95)")
        _has(_dcheck(w), "disease-or-side: rs9100001 d3", "non-strongest row on the wrong side")
        return True
    attempt("DA.fix_s08_or_tokens_checked_per_row", or_every_counted_row_positive)

    def af_exception_paths():
        def flagged(dec="included", lim_extra="", exceptions=None):
            w = disease_world()
            b = w["t1"][0]
            b["rationale"] = b["rationale"].replace("af-spread:0.05", "af-spread:0.31")
            b[SHORT["dec"]] = dec
            b["limitations"] += lim_extra
            return check_disease_table(w["t1"], w["t2"], w["t3"], w["t4"], w["aliases"], _dpack(w),
                                       af_exceptions=exceptions)
        _clean(flagged(lim_extra="; owner-decision:D-91", exceptions={"rs9100001": "D-91"}), "approved inclusion")
        _has(flagged(lim_extra="; owner-decision:D-92", exceptions={"rs9100001": "D-91"}), "disease-af-flagged",
             "a decision id that approves another exception")
        _has(flagged(lim_extra="; owner-decision:D-91", exceptions={"rs9100002": "D-91"}), "disease-af-flagged",
             "a decision for another marker")
        _has(flagged(exceptions={"rs9100001": "D-91"}), "disease-af-flagged", "approved but not cited")
        _has(flagged(dec="reserve", lim_extra="; owner-decision:D-91", exceptions={"rs9100001": "D-91"}),
             "disease-af-flagged", "a flagged reserve row")
        return True
    attempt("DA.fix_s03_af_exception_paths", af_exception_paths)

    def reason_state_positive():
        w = disease_world()
        w["t4"] = [_d4("p1", 9100102, "study-proxy", "4e-8", rs="rs9100102")]
        b = w["t1"][0]
        b.update({SHORT["dec"]: "excluded", SHORT["code"]: "proxy-only", SHORT["meaning"]: "not applicable"})
        b["rationale"] += "; proxy:rs9100102"
        _clean(_dcheck(w), "proxy-only with a linked exact-label row")
        b[SHORT["code"]] = "no-independent-confirmation"
        _has(_dcheck(w), "disease-reason-state", "linked evidence makes the state proxy-only")
        b[SHORT["code"]] = "proxy-only"
        b["rationale"] = b["rationale"].replace("proxy:rs9100102", "proxy:rs9100001")
        _has(_dcheck(w), "disease-proxy-only-unsubstantiated", "a proxy token naming the candidate itself")
        w["t4"][0]["trait (reported)"] = "LDL cholesterol levels"
        b["rationale"] = b["rationale"].replace("proxy:rs9100001", "proxy:rs9100102")
        _has(_dcheck(w), "disease-proxy-only-unsubstantiated", "linked rows of another phenotype")
        w = disease_world()
        w["t4"] = []
        w["t1"][0].update({SHORT["dec"]: "excluded", SHORT["code"]: "label-mismatch", SHORT["meaning"]: "not applicable"})
        _has(_dcheck(w), "disease-reason-state", "label-mismatch with no rows at all")
        w["t1"][0][SHORT["code"]] = "no-independent-confirmation"
        _clean(_dcheck(w), "no rows and no linked evidence")
        return True
    attempt("DA.fix_s05_reason_state_positive_paths", reason_state_positive)

    def binding_positive():
        w = disease_world()
        _require("pack holds the GCST", "gwas:GCST9100002" in _dpack(w))
        w["t4"][1]["PMID"] = "9100077"
        w["t4"][1]["cohort source"] = "pmid:9100077"
        _has(_dcheck(w), "disease-t1-source-missing: rs9100001 pmid:9100077", "uncited publication")
        return True
    attempt("DA.fix_s02_publication_bound", binding_positive)


# =============================================================================
# v0.4.0 S2 BUILD r165: the disease checkers applied to the real tables (S1 FIX r162
# adjacent finding A1). Outcome S2-V6: all four candidates are excluded, so the real
# tables hold excluded disease rows only and the targets file has no disease entry.
# =============================================================================
LOOP_SPEC_PATH = os.path.join(ROOT, "docs", "loop-spec.md")
S2_LOG_TITLE = "v0.4.0 run: S2 evidence and curation (decisions log)"
# The approved frequency-spread exceptions that C-25 item 5 reads, keyed by rsID, value = the
# owner decision id recorded in the S2 decisions log of docs/loop-spec.md. Empty on purpose:
# S2-V6 (all-excluded) leaves no included disease row, so no flagged spread needs approval.
REAL_AF_EXCEPTIONS = {}
S2_DISPOSITION = {  # rsID: (decision record id, reason code); owner triage S2-T1 to S2-T4
    "rs10757278": ("S2-T1", "no-independent-confirmation"),
    "rs2200733": ("S2-T2", "no-independent-confirmation"),
    "rs11209026": ("S2-T3", "single-study"),
    "rs4245791": ("S2-T4", "single-study"),
}
S2_LABELS = {"rs10757278": "Coronary artery disease", "rs2200733": "Atrial fibrillation",
             "rs11209026": "Crohn's disease", "rs4245791": "Gallstone disease"}
S2_Q6_GENES = {"rs10757278": "CDKN2B-AS1", "rs2200733": "PITX2"}  # S2-Q6: the request-list symbols, not the Catalog-mapped ones
# The decided content of S2-Q1 and S2-V6, pinned word for word (S2-R167-F1): a record that reverses the
# grouping, drops the owner attribution or lets S3 run must fail, not only a record that loses an id.
S2_Q1_DECISION = ("for rs11209026, rows a23836 (`gwas:GCST000879`), a11989582 (`gwas:GCST001438`) and "
                  "a24661 (`gwas:GCST001652`) are one evidence group (the conservative reading); the "
                  "overlap is recorded as this owner decision in the T4 `overlap with` cells and the T1 "
                  "rationale, not as pack text.")
S2_Q1_ATTRIBUTION = ("overlap: declared on a23836, a11989582 and a24661 in both directions, "
                     "recorded as an owner decision and not as pack text")
S2_V6_DECISION = ("the outcome is all-excluded (V6, amended C-52); S3 is not run; "
                  "whether to release is the owner's later decision under O-8.")
S2_T4_ROWS = {"rs10757278": 4, "rs2200733": 6, "rs11209026": 26, "rs4245791": 114}  # own-rsID Catalog rows in the pack
S2_DECISION_IDS = tuple([f"S2-T{i}" for i in range(1, 6)] + [f"S2-Q{i}" for i in range(1, 10)] + ["S2-V6"])
S2_CONTEXT_ROW_SHA256 = "bd7d0e67cf64b66f27ed45c60096d374c9f1d85dd74adab6a0c04c8c323334ca"  # S2-T5 / S2-Q7: the v0.3.0 rs11887534 row, unchanged
# S2 FIX r169 (S2-R168-F4): content digests of the S2 disease trace rows, so that any later edit to a
# recorded value (coordinate, frequency spread, p-value, odds ratio or interval, sample size, source id,
# note) fails here. Byte basis: for each table (T1, T4, T5) take the parsed rows whose rsID is one of the
# four S2 candidates, in document order; each row is its cells in the table's header order, as stripped
# by the table parser, joined by U+001F; the rows are joined by U+000A; the digest is the SHA-256 of that
# text encoded as UTF-8 (the same cell basis as _row_digest). The digests pin the recorded content only:
# whether a value is correct against the frozen evidence pack is a review duty, because the pack lives
# outside the repository and is not available to this offline suite.
S2_TRACE_SHA256 = {
    "T1": "e1acc2f78ba252fb37b8b27234d53c6c64b68695e74ce77589cf53dfbcd00a68",
    "T4": "0fc00a56580c7cc831443ba6e4681ca55b83414c9e9997c0bdcefa2262e371ae",
    "T5": "0cb4984d937f1a1b7d4147573a992869613cc7151d9714538e07c865b0ae8f13",
}
S2_TRACE_HEADERS = (("T1", T1_HEADER), ("T4", T4_HEADER), ("T5", T5_HEADER))
S2_AF_BASIS_SENTENCE = ("For the four v0.4.0 disease rows, the `af-spread` basis is gnomAD v2.1.1 genome and exome "
                        "allele counts combined per group (afr, amr, asj, eas, fin, nfe, sas), with groups of "
                        "fewer than 500 combined alleles omitted.")
S2_DELIVERED_IDS = ("S2-A1", "S2-A2", "S2-A3", "S2-A4", "S2-A5", "S2-R167-F1", "S2-R167-F2", "S2-R167-F3",
                    "S2-R168-F1", "S2-R168-F2", "S2-R168-F3", "S2-R168-F4", "S2-R172-F1")  # logged lines, not decision-record ids
# SHA-256 of each delivered S2 log line in the decisions log of docs/loop-spec.md (S2-R170-F1): the
# UTF-8 text of the whole line, from "- **ID** " to its last character, with no line ending. A line
# that carries added, changed or contradictory text no longer matches.
S2_DELIVERED_LINE_SHA256 = {
    "S2-A1": "09d04388506c18f1b75a85e720f03da1f1b3b5eeca048dabae57e35bb19f4741",
    "S2-A2": "9f99e6c581105763208f7bdcd21b54775a83bccbb7c16b13e0abd66bac12a84d",
    "S2-A3": "14256904bff0b3015828aa3138a685a3a83e0598939b3addc05d1ea6e39c6ad4",
    "S2-A4": "c06f176cd87ad25472e11e9f6f6d462f5575764de99f979ed38c54b72b4ec208",
    "S2-A5": "956f57894f3c20a5028e40e8889f2389c49f9e19d5537873fff1d74b6d30de05",
    "S2-R167-F1": "e7667bf5536efdb41da083017499e1fadc5f20229297495e5c2fbb87c093ba99",
    "S2-R167-F2": "e79d55bcaf2e6024b7a2cbeb3363773f145f25fd967e69a641e3bf7ed9ed31d7",
    "S2-R167-F3": "763e1d55a1887bb78ce056f971c0ff54128b8e4141d7ba02059ebd8839ff2576",
    "S2-R168-F1": "76d5da689b4fe600b407c2a5674cc2c0c6cd8e7e0e5951d22d800e6343ee71e3",
    "S2-R168-F2": "4ce62a819a0f5eea94c13d4b47a4463179ee5b02f40e0f076e89a5f4154a0087",
    "S2-R168-F3": "966e6e275ae655e2f5de5763c4ab7523d168423ed6cfd8f7200916cfd1994b7f",
    "S2-R168-F4": "4a11f07061797bb1731a19604527e670ba604fde989cf6d53b8a93c2add76e9b",
    "S2-R172-F1": "1e4cd9c5ca986894482234533439688d6e24fe4a69b33462110505257992fb2b",
}
# v0.4.0 S4 release-close (ticket r173): the decisions log section and its three lines, pinned whole.
S4_LOG_TITLE = "v0.4.0 run: S4 release-close (decisions log)"
S4_LOG_LINES = (
    "- **S4-O8** (owner, O-8): the version policy is applied: panel_version and package version are 0.4.0, and the nine panel entries are byte-identical to v0.3.0 apart from the panel_version field.",
    "- **S4-C52** (owner, S-07): the C-52 all-excluded outcome is recorded: no disease association met the contract, no production code, schema or template change ships, and S3 is not run.",
    "- **S4-R162-A2** (owner, r162 adjacent finding A2): the S3 production tests named in C-5, C-6, C-34 and DA.mixed_result_type_report_validates are not built in this outcome; they are deferred to the release that includes a disease row.",
)
S2_AF_BASIS_MARKER = "`af-spread` basis"  # any paragraph that names the basis must be the pinned sentence
S2_AF_BASIS_NEXT_PARAGRAPH = ("The `decision` is `included`, `excluded` or `reserve`. The `build/strand` cell "
                              "is `GRCh37/forward`, optionally followed by `;strand-ambiguous` on an excluded "
                              "palindromic row; an excluded row may carry `-`.")
S2_AGENTS_GRCH_GOTCHA = ("gnomAD, Open Targets and GWAS Catalog v2 use GRCh38 internally; "
                         "dbSNP small-set uses GRCh37 coordinates for the panel.")
S2_C52_SENTENCE = ("No disease association met the disease-association contract, "
                   "so the release panel has no disease entry.")


def s2_decision_record():
    """{decision id: log line} from the S2 decisions log of docs/loop-spec.md; the section must
    exist exactly once (this is the owner decision record that af_exceptions is wired to)."""
    _require(f"{LOOP_SPEC_PATH} missing", os.path.exists(LOOP_SPEC_PATH))
    with open(LOOP_SPEC_PATH, encoding="utf-8") as fh:
        text = fh.read()
    hits = [body for _, title, body in sections(text) if title == S2_LOG_TITLE]
    _require(f"loop-spec holds {len(hits)} sections titled {S2_LOG_TITLE!r}, expected 1", len(hits) == 1)
    record = {}
    for line in hits[0].splitlines():
        for m in re.finditer(r"\*\*(S2-[TQV]\d+)\*\*", line):
            _require(f"decision {m.group(1)} recorded twice", m.group(1) not in record)
            record[m.group(1)] = line
    return record


def s2_real():
    t = doc_tables(read_doc())
    return t, read_targets()


def _s2_trace_digest(rows, header):
    text = "\n".join("\x1f".join(r[h] for h in header) for r in rows)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _row_digest(row):
    return hashlib.sha256("\x1f".join(row[h] for h in T1_HEADER).encode("utf-8")).hexdigest()


def _run_disease_s2(attempt):
    def real_tables_checked():
        t, _ = s2_real()
        res = check_disease_table(t["T1"], t["T2"], t["T3"], t["T4"],
                                  __import__("evidence").load_aliases(ALIASES_PATH),
                                  pack_ids_from_inventory(t["T5"]), af_exceptions=REAL_AF_EXCEPTIONS)
        _require("; ".join(res), not res)
        want = len(S2_DISPOSITION) + sum(S2_T4_ROWS.values())
        _require(f"checked {res.rows_checked} disease rows and T4 rows, expected {want}", res.rows_checked == want)
        print(f"  detail DA.s2_real_disease_table_checked: rows_checked={res.rows_checked}")
        return True
    attempt("DA.s2_real_disease_table_checked", real_tables_checked)

    def real_scope_pin():
        t, targets = s2_real()
        res = check_disease_scope(t["T1"], _entries(targets))
        _require("; ".join(res), not res)
        _require("scope pin counted the five rows", res.rows_checked == 5)
        _require("the release targets file has a disease entry",
                 not [e for e in _entries(targets) if e.get("result_type") == DISEASE_RT or e.get("category") == "disease"])
        kept = [r["rsID"] for r in t["T1"] if r["result type"] == DISEASE_RT and r["decision"] != "excluded"]
        _require(f"disease rows kept in the all-excluded outcome: {kept}", not kept)
        return True
    attempt("DA.s2_real_scope_pin_and_bijection", real_scope_pin)

    def real_dispositions():
        t, _ = s2_real()
        record = s2_decision_record()
        by_rs = {r["rsID"]: r for r in t["T1"]}
        for rs, (did, code) in S2_DISPOSITION.items():
            _require(f"{rs} has no T1 row", rs in by_rs)
            r = by_rs[rs]
            got = (r["result type"], r["category"], r["label used in report"], r["decision"], r["reason code"],
                   r["direction/meaning"], r["build/strand"], r["assayability_status"], r["assayability_source"],
                   r["retrieved (UTC date)"])
            want = (DISEASE_RT, "disease", S2_LABELS[rs], "excluded", code, "not applicable", "GRCh37/forward",
                    "unknown-provisional", "-", "2026-11-25")
            _require(f"{rs} row {got} != {want}", got == want)
            items = _items(r["rationale"])
            _require(f"{rs} rationale does not cite owner-decision:{did}", f"owner-decision:{did}" in items)
            if rs in S2_Q6_GENES:
                gene = S2_Q6_GENES[rs]
                _require(f"{rs} S2-Q6 requires the request-list gene {gene}", r["gene"] == gene)
                _require(f"{rs} rationale lacks S2-Q6 request-list provenance",
                         "owner-decision:S2-Q6" in items
                         and any(item.startswith(f"gene: {gene} from the request list, ") for item in items))
            line = record.get(did, "")
            _require(f"decision record {did} does not name {rs} and `{code}`", rs in line and f"`{code}`" in line)
        return True
    attempt("DA.s2_real_dispositions_match_decision_record", real_dispositions)

    def decision_record_complete():
        record = s2_decision_record()
        _require(f"decision record ids {sorted(record)} != {sorted(S2_DECISION_IDS)}",
                 sorted(record) == sorted(S2_DECISION_IDS))
        _require("S2-V6 decision must preserve the all-excluded outcome and skip S3",
                 record["S2-V6"].partition(": ")[2] == S2_V6_DECISION)
        return True
    attempt("DA.s2_decision_record_complete", decision_record_complete)

    def overlap_backed_by_decision():
        t, _ = s2_real()
        record = s2_decision_record()
        by_rs = {r["rsID"]: r for r in t["T1"]}
        _require("S2-Q1 decision must authorize the one-group overlap for rs11209026",
                 record.get("S2-Q1", "").partition(": ")[2] == S2_Q1_DECISION)
        _require("S2-Q1 overlap must be attributed to the owner decision",
                 S2_Q1_ATTRIBUTION in _items(by_rs["rs11209026"]["rationale"]))
        declared = {(r["rsID"], r["row id"]): r["overlap with"] for r in t["T4"]
                    if r["overlap with"] != "-" and r["rsID"] in S2_DISPOSITION}
        _require(f"declared overlaps {declared}", declared == {
            ("rs11209026", "a23836"): "a11989582;a24661",
            ("rs11209026", "a11989582"): "a23836",
            ("rs11209026", "a24661"): "a23836"})
        for r in t["T4"]:
            if r["overlap with"] != "-" and r["rsID"] in S2_DISPOSITION:
                items = _items(by_rs[r["rsID"]]["rationale"])
                ids = [d.group(1) for d in map(OWNER_DECISION_RE.fullmatch, items) if d]
                _require(f"{r['row id']} overlap has no owner decision id in the {r['rsID']} rationale", "S2-Q1" in ids)
                _require("S2-Q1 is not in the decision record", "S2-Q1" in record)
        # without the declared overlap the same rows would form two groups and the entry would
        # be replicated, so the declaration (and its decision) is what keeps the row excluded
        rows = [dict(r, **{"overlap with": "-"}) for r in t["T4"] if r["rsID"] == "rs11209026"]
        base = by_rs["rs11209026"]
        status = evaluate_disease(rows, base["effect allele (fwd, GRCh37)"], base["label used in report"],
                                  __import__("evidence").load_aliases(ALIASES_PATH),
                                  pack_ids_from_inventory(t["T5"]), frozenset())[0]
        _require(f"rs11209026 without the overlap declaration is {status}", status == "replicated")
        return True
    attempt("DA.s2_real_overlap_backed_by_owner_decision", overlap_backed_by_decision)

    def owner_decision_rows():
        t, _ = s2_real()
        by = {r["row id"]: r for r in t["T4"]}
        for need in ("a24661", "a11989582", "a23836", "a17524500"):
            _require(f"T4 row {need} is missing", need in by)
        got = (by["a24661"]["counted"], by["a24661"]["direction"])
        _require(f"a24661 (S2-Q3) {got}", got == ("no:direction-missing", "-"))
        _require("a11989582 ancestry (S2-Q4)", by["a11989582"]["sample ancestry"] == "discovery:other")
        for rid in ("a23836", "a11989582", "a17524500"):
            _require(f"{rid} counted", by[rid]["counted"] == "yes" and by[rid]["sample ancestry"].startswith("discovery:"))
        counted = sorted(r["row id"] for r in t["T4"] if r["counted"] == "yes" and r["rsID"] in S2_DISPOSITION)
        _require(f"counted rows {counted}", counted == ["a11989582", "a17524500", "a23836"])
        text = {r["rsID"]: r["rationale"] for r in t["T1"]}["rs11209026"]
        for token in ("owner-decision:S2-Q2", "owner-decision:S2-Q3", "owner-decision:S2-Q4", "owner-decision:S2-Q5",
                      "owner-decision:S2-Q9"):
            _require(f"rs11209026 rationale lacks {token}", token in _items(text))
        return True
    attempt("DA.s2_real_owner_decision_cells", owner_decision_rows)

    def t5_matches_t1():
        t, _ = s2_real()
        t5 = {r["rsID"]: r for r in t["T5"]}
        disease = [r for r in t["T1"] if r["result type"] == DISEASE_RT]
        _require(f"{len(disease)} disease T1 rows, expected {len(S2_DISPOSITION)}", len(disease) == len(S2_DISPOSITION))
        for base in disease:
            rs = base["rsID"]
            _require(f"{rs} has no T5 row", rs in t5)
            inv = split_ids(t5[rs]["pack file index id"])
            src = split_ids(base["sources (typed ids)"])
            _require(f"{rs} T5 ids differ from T1 sources", sorted(inv) == sorted(src) and len(set(inv)) == len(inv))
            _require(f"{rs} T5 lists ClinVar records", t5[rs]["ClinVar VariationIDs in pack (all assemblies)"] == "-")
            own = [r for r in t["T4"] if r["rsID"] == rs]
            _require(f"{rs} has {len(own)} T4 rows", len(own) == S2_T4_ROWS[rs])
            for r in own:
                for need in (f"gwas:{r['study accession']}", f"pmid:{r['PMID']}", r["orientation source"], r["cohort source"]):
                    _require(f"{rs} T5 lacks {need} (row {r['row id']})", need in inv)
            _require(f"{rs} T5 lacks its gnomAD id", any(i.startswith("gnomad:") for i in inv))
        return True
    attempt("DA.s2_real_t5_inventory_matches_t1_and_t4", t5_matches_t1)

    def limitations_c52():
        t, _ = s2_real()
        text = read_doc()
        body = section_body(text, "Limitations") or ""
        _require("Limitations lacks the C-52 sentence", " ".join(body.split()).count(S2_C52_SENTENCE) == 1)
        kept = [r for r in t["T1"] if r["result type"] == DISEASE_RT and r["decision"] != "excluded"]
        _require("the C-52 sentence is false: a disease row is kept", not kept)
        return True
    attempt("DA.s2_real_limitations_state_no_disease_met_contract", limitations_c52)

    def context_row_unchanged():
        t, _ = s2_real()
        row = [r for r in t["T1"] if r["rsID"] == "rs11887534"]
        _require("rs11887534 rows: %d" % len(row), len(row) == 1)
        got = _row_digest(row[0])
        _require(f"rs11887534 T1 row changed (S2-Q7): digest {got}", got == S2_CONTEXT_ROW_SHA256)
        return True
    attempt("DA.s2_real_context_row_unchanged", context_row_unchanged)

    def af_exceptions_wired():
        t, _ = s2_real()
        record = s2_decision_record()
        kept = {r["rsID"] for r in t["T1"] if r["result type"] == DISEASE_RT and r["decision"] in ("included", "reserve")}
        for rs, did in REAL_AF_EXCEPTIONS.items():
            _require(f"af exception {rs} is not an included disease row", rs in kept)
            _require(f"af exception {rs}: {did!r} is not an id of the decision record", did in record)
            _require(f"af exception {rs}: {did!r} is not an owner-decision id form",
                     OWNER_DECISION_RE.fullmatch(f"owner-decision:{did}") is not None)
        _require("S2-V6 (all-excluded) leaves no flagged exception to approve", not kept and not REAL_AF_EXCEPTIONS)
        return True
    attempt("DA.s2_af_exceptions_wired_to_decision_record", af_exceptions_wired)

    def provenance_names_v040_pack():
        digest = "8895f896ccba13e1f9dfbd7bd1d23b38357cda1aa3386608003dffb0b8870802"
        flat = " ".join((section_body(read_doc(), "Provenance block") or "").split())
        _require("provenance block lacks the v0.4.0 pack record",
                 "v0.4.0 evidence pack: evidence/v0.4.0 (outside the repository)" in flat
                 and f"MANIFEST.sha256 sha256 {digest}" in flat and "captured 2026-11-25 (UTC)" in flat)
        _require("Retrieval dates lack the v0.4.0 pack date", "; v0.4.0 pack 2026-11-25" in flat)
        with open(LOOP_SPEC_PATH, encoding="utf-8") as fh:
            log = [body for _, title, body in sections(fh.read()) if title == S2_LOG_TITLE]
        _require("the decision record does not carry the pack digest", len(log) == 1 and digest in log[0])
        return True
    attempt("DA.s2_provenance_names_v040_pack", provenance_names_v040_pack)

    def trace_rows_pinned():
        t, _ = s2_real()
        for name, header in S2_TRACE_HEADERS:
            rows = [r for r in t[name] if r["rsID"] in S2_DISPOSITION]
            want = len(S2_DISPOSITION) if name != "T4" else sum(S2_T4_ROWS.values())
            _require(f"S2 {name} trace rows: {len(rows)}, expected {want}", len(rows) == want)
            got = _s2_trace_digest(rows, header)
            _require(f"S2 {name} trace rows changed (S2-R168-F4): digest {got}", got == S2_TRACE_SHA256[name])
        return True
    attempt("DA.s2_real_trace_rows_pinned", trace_rows_pinned)

    def afspread_basis_sentence():
        flat = " ".join(read_doc().split())
        _require("panel-curation lacks the af-spread basis sentence (S2-R167-F2, S2-R168-F1)",
                 flat.count(S2_AF_BASIS_SENTENCE) == 1)
        # S2-R170-F1: the sentence must be the whole paragraph, so appended wording fails, and the
        # paragraph that follows must be the one that is there now, so a new paragraph cannot slip in.
        raw_paragraphs = read_doc().split("\n\n")  # kept before whitespace normalization (S2-R172-F1)
        paragraphs = [" ".join(p.split()) for p in raw_paragraphs]
        basis_at = [i for i, p in enumerate(paragraphs) if S2_AF_BASIS_MARKER in p]
        _require("panel-curation must have exactly one paragraph that names the af-spread basis, and it "
                 f"must be the pinned sentence alone (S2-R170-F1): {[paragraphs[i] for i in basis_at]}",
                 [paragraphs[i] for i in basis_at] == [S2_AF_BASIS_SENTENCE])
        at = basis_at[0]
        _require("the paragraph after the af-spread basis sentence changed or a paragraph was inserted "
                 f"(S2-R170-F1): {paragraphs[at + 1] if at + 1 < len(paragraphs) else None!r}",
                 at + 1 < len(paragraphs) and paragraphs[at + 1] == S2_AF_BASIS_NEXT_PARAGRAPH)
        _require("the af-spread basis sentence must follow the T1 table directly (S2-R170-F1)",
                 at > 0 and paragraphs[at - 1].startswith("| rs"))
        # S2-R172-F1: the whole previous paragraph is table lines. A prose line joined to the table by a
        # single newline would keep the paragraph starting with "| rs" and pass the check above.
        _require("every line of the paragraph before the af-spread basis sentence must start with a table "
                 "pipe (S2-R172-F1): " + repr([ln for ln in raw_paragraphs[at - 1].splitlines()
                                              if not ln.startswith("|")]),
                 all(ln.startswith("|") for ln in raw_paragraphs[at - 1].splitlines()))
        by_rs = {r["rsID"]: r for r in s2_real()[0]["T1"]}
        for rs, allele, row in (("rs10757278", "G", "a6123"), ("rs2200733", "T", "a6065")):
            _require(f"{rs} lacks the screened-allele note (S2-R168-F2): {allele} from {row}",
                     f"screened allele: {allele}, taken from the uncounted" in by_rs[rs]["rationale"]
                     and f"({row}, " in by_rs[rs]["rationale"]
                     and "is not an effect-allele frequency under C-26" in by_rs[rs]["rationale"])
        return True
    attempt("DA.s2_real_afspread_basis_and_screened_allele", afspread_basis_sentence)

    def log_lines_and_gotcha():
        with open(LOOP_SPEC_PATH, encoding="utf-8") as fh:
            log = [body for _, title, body in sections(fh.read()) if title == S2_LOG_TITLE]
        _require("S2 decisions log section missing", len(log) == 1)
        for did in S2_DELIVERED_IDS:
            _require(f"S2 log lacks one line for {did}",
                     sum(1 for ln in log[0].splitlines() if ln.startswith(f"- **{did}** ")) == 1)
        # S2-R170-F1: each delivered line is pinned whole, and none may carry a continuation line.
        log_lines = log[0].splitlines()
        for did in S2_DELIVERED_IDS:
            at = next(i for i, ln in enumerate(log_lines) if ln.startswith(f"- **{did}** "))
            got = hashlib.sha256(log_lines[at].encode("utf-8")).hexdigest()
            _require(f"S2 log line {did} changed (S2-R170-F1): digest {got}", got == S2_DELIVERED_LINE_SHA256[did])
            nxt = log_lines[at + 1] if at + 1 < len(log_lines) else ""
            _require(f"S2 log line {did} is followed by added text (S2-R170-F1): {nxt!r}",
                     nxt == "" or nxt.startswith("- **"))
        _require("the S2 log must end with the S2-R172-F1 line",
                 [ln for ln in log_lines if ln.strip()][-1].startswith("- **S2-R172-F1** "))
        with open(os.path.join(ROOT, "AGENTS.md"), encoding="utf-8") as fh:
            agents_text = fh.read()
        gotcha = " ".join(agents_text.split())
        _require("AGENTS.md GRCh38 gotcha must name the GWAS Catalog v2 (S2-A4)",
                 "gnomAD, Open Targets and GWAS Catalog v2 use GRCh38 internally" in gotcha)
        # S2-R170-F1: the gotcha bullet equals the expected sentence, once, and no other text in the file
        # names a genome build or a second GWAS Catalog v2 claim.
        bullets, cur = [], None
        for ln in agents_text.splitlines():
            if ln.startswith("- "):
                cur = [ln[2:]]
                bullets.append(cur)
            elif cur is not None and ln.startswith(" ") and ln.strip():
                cur.append(ln)
            else:
                cur = None
        bullets = [" ".join(" ".join(b).split()) for b in bullets]
        _require("AGENTS.md must have exactly one bullet that names a genome build, equal to the pinned "
                 f"GRCh38 gotcha (S2-R170-F1): {[b for b in bullets if 'GRCh' in b]}",
                 [b for b in bullets if "GRCh" in b] == [S2_AGENTS_GRCH_GOTCHA])
        _require("AGENTS.md names a genome build or GWAS Catalog v2 outside the pinned gotcha (S2-R170-F1)",
                 gotcha.count("GRCh") == 2 and gotcha.count("GWAS Catalog v2") == 1
                 and gotcha.count(S2_AGENTS_GRCH_GOTCHA) == 1)
        return True
    attempt("DA.s2_log_lines_and_agents_gotcha", log_lines_and_gotcha)

    def s4_log_lines():
        with open(LOOP_SPEC_PATH, encoding="utf-8") as fh:
            hits = [body for _, title, body in sections(fh.read()) if title == S4_LOG_TITLE]
        _require(f"loop-spec holds {len(hits)} sections titled {S4_LOG_TITLE!r}, expected 1", len(hits) == 1)
        got = [ln for ln in hits[0].splitlines() if ln.strip()]
        # Whole-line equality, in order: a missing line, an added line, a continuation line or a line with
        # appended text all fail here (no-continuation rule).
        _require(f"S4 decisions log lines differ from the pinned lines: {got!r}", tuple(got) == S4_LOG_LINES)
        _require("S4 decisions log has text that is not one of the pinned lines",
                 all(ln == "" or ln in S4_LOG_LINES for ln in hits[0].splitlines()))
        return True
    attempt("DA.s4_release_close_log_lines", s4_log_lines)

    def owner_decision_justifications():
        from unittest.mock import patch

        def rejected(check, expected, **overrides):
            with patch.multiple(sys.modules[__name__], **overrides):
                try:
                    check()
                except AssertionError as exc:
                    _require(f"expected {expected!r}, got {exc!r}", expected in str(exc))
                else:
                    raise AssertionError(f"accepted a contradiction of {expected}")

        record = s2_decision_record()
        reversed_overlap = dict(record, **{"S2-Q1": record["S2-Q1"].replace(
            "are one evidence group (the conservative reading)", "are three independent groups")})
        rejected(overlap_backed_by_decision, "S2-Q1", s2_decision_record=lambda: reversed_overlap)
        reversed_s3 = dict(record, **{"S2-V6": record["S2-V6"].replace(
            "S3 is not run", "S3 will run")})
        rejected(decision_record_complete, "S2-V6", s2_decision_record=lambda: reversed_s3)

        tables, targets = s2_real()
        for rsid, cell, content, gate, decision in (
                ("rs11209026", "rationale", "established by the captured studies",
                 overlap_backed_by_decision, "S2-Q1"),
                ("rs2200733", "gene", "LINC01438", real_dispositions, "S2-Q6")):
            selected = next(row for row in tables["T1"] if row["rsID"] == rsid)
            if cell == "rationale":
                content = selected[cell].replace("recorded as an owner decision and not as pack text", content)
            altered = [dict(row, **{cell: content}) if row is selected else row for row in tables["T1"]]
            changed = dict(tables, T1=altered)
            rejected(gate, decision, s2_real=lambda: (changed, targets))
        return True
    attempt("DA.s2_real_owner_decision_justifications", owner_decision_justifications)


# =============================================================================
# v0.5.0 S2 foundation (build r198): DP-3, the two new pairs and no other (IV-2).
# =============================================================================
DP3_PAIRS = (("trait", "trait"), ("carrier", "carrier_status"), ("carrier", "risk_association"),
             ("prompt", "discussion_prompt"), ("pgx", "pgx_gene"))
DP3_NEW_PAIRS = DP3_PAIRS[3:]
DP3_CATEGORIES = ("carrier", "trait", "prompt", "pgx", "disease", None, "", "Prompt", "PGX", "pgx_gene", "other")
DP3_TYPES = ("trait", "carrier_status", "risk_association", "discussion_prompt", "pgx_gene",
             "disease_association", None, "", "Discussion_prompt", "pgx", "prompt", "other")


def _run_s2_pairs(attempt):
    import build_panel

    def pair_table_is_dp3():
        _require("VALID_PAIRS is the DP-3 table: %r" % (VALID_PAIRS,), VALID_PAIRS == DP3_PAIRS)
        _require("DOC_VALID_PAIRS adds only the reserved disease pair",
                 DOC_VALID_PAIRS == DP3_PAIRS + (("disease", "disease_association"),))
        _require("build_panel.VALID_RESULT_PAIRS equals the checker table: %r" % (build_panel.VALID_RESULT_PAIRS,),
                 tuple(build_panel.VALID_RESULT_PAIRS) == DP3_PAIRS)
        _require("build_panel.RESULT_TYPES are the pair table's types",
                 tuple(build_panel.RESULT_TYPES) == ("trait", "carrier_status", "risk_association",
                                                     "discussion_prompt", "pgx_gene"))
        return True
    attempt("S2F.pair_table_is_dp3", pair_table_is_dp3)

    def new_pairs_accepted():
        for i, (cat, rt) in enumerate(DP3_NEW_PAIRS):
            _clean(check_pairs([{"rsid": "rs92000%02d" % i, "category": cat, "result_type": rt}]), f"entry {cat}/{rt}")
            for dec in DECISIONS:
                code = "-" if dec != "excluded" else "single-study"
                _clean(check_t1_pairs([_t1(rsid="rs92000%02d" % i, cat=cat, rt=rt, dec=dec, code=code)]),
                       f"T1 {dec} {cat}/{rt}")
        return True
    attempt("S2F.new_pairs_accepted_by_both_checkers", new_pairs_accepted)

    def every_other_pair_rejected():
        wrong = [(c, r) for c in DP3_CATEGORIES for r in DP3_TYPES if (c, r) not in DP3_PAIRS]
        entries = [{"rsid": "rs93%05d" % i, "category": c, "result_type": r} for i, (c, r) in enumerate(wrong)]
        res = check_pairs(entries)
        for e in entries:
            _has(res, "pair-invalid: %s " % e["rsid"], f"entry {e['category']!r}/{e['result_type']!r}")
        _require("one error per invented wrong row", len(res) == len(entries))
        for e in entries:
            row = _t1(rsid=e["rsid"], cat=e["category"], rt=e["result_type"])
            res = check_t1_pairs([row])
            if (e["category"], e["result_type"]) == ("disease", "disease_association"):
                _clean(res, "T1 reserved disease pair")
            else:
                _has(res, "pair-invalid: %s " % e["rsid"], f"T1 {e['category']!r}/{e['result_type']!r}")
        refused = []
        for e in entries:
            target = {"variants": [dict(e, gene="CYP2C19", condition="Example condition", effect_allele="A")]}
            try:
                build_panel.build(target, sources=[])
            except ValueError:
                refused.append(e["rsid"])
        _require("build_panel refuses every wrong pair: accepted %r" %
                 [(e["category"], e["result_type"]) for e in entries if e["rsid"] not in refused],
                 len(refused) == len(entries))
        return True
    attempt("S2F.every_other_pair_rejected_one_invented_row_each", every_other_pair_rejected)

    def pgx_pair_builds_without_a_tier():
        target = {"variants": [{"gene": "CYP2C19", "category": "pgx", "result_type": "pgx_gene"}]}
        v = build_panel.build(target, sources=[])["variants"][0]
        _require("a pgx_gene entry builds with association none (DP-5 item 4): %r" % v.get("association"),
                 v["association"] == "none" and v["result_type"] == "pgx_gene")
        for tier in ("established", "moderate", "unknown"):
            target["variants"][0]["association"] = tier
            try:
                build_panel.build(target, sources=[])
            except ValueError as exc:
                _require("the refusal names the tier rule: %s" % exc, "association tier" in str(exc))
            else:
                raise AssertionError("a pgx_gene entry with association %r built" % tier)
        return True
    attempt("S2F.new_type_entry_has_no_association_tier", pgx_pair_builds_without_a_tier)

    # r203-F3 (S2-R202-F3, DP-3/AL-056). Characterization first: the legacy missing-key path
    # of the three historical categories (and of no category) is unchanged.
    def legacy_missing_result_type_unchanged():
        rows = [{"rsid": "rs9000101", "gene": "TESTG1"},
                {"rsid": "rs9000102", "gene": "TESTG2", "category": "carrier"},
                {"rsid": "rs9000103", "gene": "TESTG3", "category": "trait"},
                {"rsid": "rs9000104", "gene": "TESTG4", "category": "trait", "association": "replicated"}]
        out = build_panel.build({"variants": rows}, sources=[], gwas={"rs9000103": 3})
        got = [(v["rsid"], v.get("category"), v.get("association"), "result_type" in v) for v in out["variants"]]
        _require("legacy rows build as before: %r" % got, got == [
            ("rs9000101", None, "unknown", False), ("rs9000102", "carrier", "unknown", False),
            ("rs9000103", "trait", "replicated", False), ("rs9000104", "trait", "replicated", False)])
        for category in ("disease", "Prompt", "PGX", "", "pgx_gene"):
            try:
                build_panel.build({"variants": [{"rsid": "rs9000105", "gene": "TESTG1", "category": category}]}, sources=[])
            except ValueError as exc:
                _require("an unknown category is still refused as before: %s" % exc, "invalid category" in str(exc))
            else:
                raise AssertionError("category %r built" % category)
        return True
    attempt("S2F.r203_legacy_missing_result_type_unchanged", legacy_missing_result_type_unchanged)

    def new_categories_require_result_type():
        """A pgx or prompt entry without result_type is an error; the missing-key branch never
        bypasses the pair and gene-registry checks (a registered gene does not help)."""
        for category in ("pgx", "prompt"):
            for gene in ("TESTG1", "CYP2C19"):
                for sibling in ([], [{"rsid": "rs9000107", "gene": "TESTG7", "category": "trait", "result_type": "trait"}]):
                    targets = {"variants": [{"rsid": "rs9000106", "gene": gene, "category": category}] + sibling}
                    before = json.dumps(targets, sort_keys=True)
                    try:
                        build_panel.build(targets, sources=[])
                    except ValueError as exc:
                        _require("the refusal names the category and result_type: %s" % exc,
                                 repr(category) in str(exc) and "result_type" in str(exc))
                    else:
                        raise AssertionError("%s entry (gene %s, %d siblings) without result_type built"
                                             % (category, gene, len(sibling)))
                    _require("the refusal leaves the targets unchanged", json.dumps(targets, sort_keys=True) == before)
        _require("the categories that need a result_type are the new pairs' categories: %r"
                 % (build_panel.NEW_CATEGORIES,), tuple(build_panel.NEW_CATEGORIES) == ("prompt", "pgx"))
        return True
    attempt("S2F.r203_new_categories_require_result_type", new_categories_require_result_type)


# =============================================================================
# v0.6.0 S2a: the data of the approved content list against T4, T11, the frequency-record table and the capture. None of
# these reads the list as its own source: the expected values are literals of this file and the curation record.
# =============================================================================
S2_LIST_REL = "data/targets.release-content.json"
# pin move v0.7.0 S3: the list names the successor capture; the v0.6.0 manifest stays in its curation bullet
S2_PRIOR_MANIFEST_SHA256 = "931cddbb0f5ebaeefb4c63cb7b59444ec8013b4a3bb5276c486f513ccaf214c8"
S2_CAPTURE = {"dataset": "gnomad_r2_1",
              "manifest_sha256": "6f9bea7a8de509a2a447728a770e12131f2e2285d52dce812d8a19b324a5adc1",
              "disjoint_samples": {"path": "gnomad-v2-1-news.html",
                                   "sha256": "bc4626df221eafb340bc49abcf2d5c76a293190e21327194033dda46ac664a79"}}
S2_ENTRY_ORDER = ("rs1800562", "rs1799963", "rs6025", "rs1799807", "rs121908529", "rs185803104", "rs180177314",
                  "rs11591147", "rs10741657", "rs10455872", "rs28929474", "rs113993960",
                  "rs1801152", "rs80338737", "rs62653012")  # pin move v0.7.0 S3: the three merged carriers
# sha256 of the canonical JSON of each frequency record, derived from the frozen capture by an offline check outside the
# repository (sheet r340 6.4, C-SIDE), never from the list.
S2_RECORD_DIGESTS = {
    "rs1800562": "b639fe7bb8b9f76940ed7735d3b33ddd25ba0d9850b68dba1e579a4834e15140",
    "rs1799963": "b388b2baec29fb0d81d960024832bb7b60ca2c7f35e755b18dc7344af4e8a7c7",
    "rs1799807": "360e88dee8bdd129f7a6b2cfb82ae000b97d5f0b3a7192e68a711664d79e8214",
    "rs121908529": "a81238fa169789bd2705950769a6e63fe67419ac3dad4bb21f948cd0308df7ca",
    "rs185803104": "8b5a731e22ecde8913ae9096d56f0c3d0922504f597580511ec3514c2f7eecc7",
    "rs180177314": "3764475b15aca0ba23897f7da4e23be0a5455e3c9e9c37ca2aed1f707c565fda",
    "rs11591147": "1050eb54b27114522f57f92184a8dbbaa9783c751bd3ef5c4a8257083ddd6077",
    "rs113993960": "a29e0929fa0151771f60b58694764734519c4532e247e9d09cb9786ff6961b76",
}
S2_T11_HEADER = ["rsID", "effect allele (fwd, GRCh37)", "label", "value", "counted T4 rows", "source ids",
                 "owner decision"]
S2_T11_OWNER = "E5, 2026-12-24"
# v0.6.0 S2a (RD-85): fixture -> (sha256 of the findings document as written, sha256 of the Markdown report as
# printed) on the shipped panel, generated_at fixed. The projected control of each stands in R256_RELEASE_PINS.
# pin move v0.6.0 S2b (E6): the findings as written hold the explanations; each Markdown digest is that of S2a
# pin move v0.6.0 S3a (RD-80): the Markdown as printed holds the list of detected results and the cx_ claims; each
# findings digest stands, and the earlier Markdown digest is kept in the comment beside the new one
# pin move v0.6.0 S3b (RD-51, RD-52): the Markdown as printed has a reference list per section; both earlier digests
# stay in comments
# pin move v0.7.0 S3: the three merged carriers and the invented carrier fixture (comparison 2 pins every other difference)
S2_ACTUAL_PINS = {
    'raw.fast-track.cftr.synthetic.txt':
        ('4a7d40989779ce5ac980d0ed8995f209978b4ce30e17b11fa027e22db332308f',
         # was '8935a5bc7abe358693bf49885a9cb9459cafa5e4184d29a998fb96fca32109cc'
         # was (S3a) 'ea6062eae1ce2ca738705058b8853897a2c84bcd5ccf7e2fce90762a31ebdd6d'
         'f92f36f0a153550be75eb308e9c4eb9914ef5e49fc852186ed1ba11fd5754780'),
    'raw.fast-track.states.synthetic.txt':
        ('a374ebd37122096d622b542fbf2f0698f28e49b33905cc6efffb12dbfa2256e2',
         # was 'eb90630f5c8ec43aad25ff662f4655f7830269adece28641ed95ea835587d767'
         # was (S3a) 'edbd514cada55e1c8fccbb1a0a4357a472b55dfeb6948789be675d2508df1ecb'
         '85d2f55e3c5b8754fc5d487c0e0076d8ace6f1413e8cd58c123507aad2ba3bd4'),
    'raw.fast-track.synthetic.txt':
        ('59cc751c2d715be868bfaaf68ff65e9cd743b70b2c91dfa9d2b102e2081865af',
         # was 'ea06a87348ba583daf15cafe9926e26962800d6a4929454322deda1f526d97d9'
         # was (S3a) 'db39e172e16534e43bf774a0d919616c4d4d9c70d1f0b9eacfe78dacba3ca070'
         '242db0acd065ed96fecba854d2783306db9197fa08c57fc476e89c8d85cb822c'),
    'raw.pgx-staged.synthetic.txt':
        ('34da880c4c0e13ee2e3708147187384171e66e5b77884a4adb477c27e32b17d0',
         # was '8ea7cdf673897a7a449ed15d31ac8df97cdb7e11c4fec15078acabea825956b5'
         # was (S3a) '043691740120ebed8e2fe6ebc7782e18edc1b8c35e51326d16c876440d67f074'
         'b26f04506b486de9cfde67873c5710573d0dcb9c7cf78959c6a6322ab4da8d69'),
    'raw.pgx.synthetic.txt':
        ('e327b1ddda057443f362219f0814e6afe8af03ec8218091a0604e67d6ffa9143',
         # was '0163583294e67f25d872355f048968526999f675d6186424ae2cd36a96a7ebdd'
         # was (S3a) '9ee4143ea84e698f17833af0ce161bd8d8f68545e3d6f44cdb760264e668b0d7'
         '417fb41006bf19a00aad98a3a1c7a6ae5a72081e9607e47b2d80ff48f4d17e95'),
    'raw.release.synthetic.states.txt':
        ('01d042b04008e2949fbb00fc8e577104b3bb141fe0d840680eb930f91e2ae3ca',
         # was 'de88bf0b2ddbb5b8c30ddd25fed66c48f8368504267a36f6f88820f909f9ecd8'
         # was (S3a) '0a56f3a235f466b3bdef51a0e4daa68124ee4adc0b80aa4be991ef868d2266c4'
         '86145bad46296b5b3909517529c8ada97aaf764c4f5e2bb3d1002d250f6a60e9'),
    'raw.release.synthetic.txt':
        ('dc016c40c240b5c26fc4f3377e1602f6361cce3d967a035b44609514865e4494',
         # was '398515a2e34f314bb1dbef971b3120fbfe5ff4f6a3ebd4a47cbedeeef8ac1686'
         # was (S3a) 'c6e9a5cc95cf8dbd5073a8351870bfe41ff90400585fd00cfd6332c1c12c3b0d'
         '40b44bd5945c42907dc2577db9933927e8a5ab283373e2359ad1da3773fdb25e'),
    'raw.sample.txt':
        ('5b42922779076839a7aa02144e5d26fcde8f014b2771e4fc249779a951a94e7f',
         # was '039bf1c9d939b279e922cf6856ca422f1a9ed3af64ace65e994bd68a22f28f86'
         # was (S3a) 'e0e848ef7785e5a433a0708f7624eb3b675bf4ca0542db49bf94c698fe4c9dc4'
         'a59bee35bcf3fddf24b7bdbc52fc146ed81592147101c41fccc1a4b526eeb32b'),
    'raw.sex.txt':
        ('82e32c0617c3d9e099d30fd0a6d7c097d252103cde8d2ff01a754a506b4ccc1e',
         # was 'ac4f388fa41898794bf8508c4518d4fa6a0a14e58b67777cb92831590cf73dcf'
         # was (S3a) 'eea153a097a66b92e8887ffc72d43b7f53fb32c36bc5b32f9a59eee11993659a'
         'a8253f0bd5c30d97102aaba50f6617521852081203811652d262af3154964689'),
    'raw.v050.frames-female.synthetic.txt':
        ('2f0a79e3e5a72e7955c7514156a8faa2797e77f51863e20e955bb8021bd9ddd9',
         # was '20e08b8f8873768aeb8eb67c9dc6c54726211771a1142b209efce6b503e5daf1'
         # was (S3a) '59301da449ab446cc5be4024ac21831a28af3877bb0d4a1fb97b863215c19615'
         'e0fa825142c840f9dd21299f945055e65a795ce68865e0942dc9fa88acade437'),
    'raw.v050.frames-male.synthetic.txt':
        ('559338f6b7911e8d239a364b45c31de4aafe230b6b4e6e68d4025bbb446c193a',
         # was '19791a303955c8044acc6fef91cf1090ef05753275516ddab08749cc53fbc9f3'
         # was (S3a) 'f76987b6103b92b559952aff32d0a6518bccca9f7d886855d5c111d7cfa457c5'
         '4bce6117bf837334a13c6c3829f9c86ed35ed4dac8aa45d9e7c5a4efb00e4811'),
    'raw.v050.frames.synthetic.txt':
        ('bf983c54a873bc718e69d230ea37c68c3b0a2fbc5dd4ecd57765887e6a308d5f',
         # was '30da1a1bed4ebd5133cf2825a613614dc85e9ff230ac77dd243985725e20fe02'
         # was (S3a) '98b421ed977e7c168f97701f1bbf2049c418c6040020cc30fedfcbd6f52d7696'
         '6bdb4fcb0f81f285586550d89a1747c399439ca87ebd82d4e2cb3d939c50e657'),
    'raw.v050.release-hom.synthetic.txt':
        ('0129ed13474f31e99ad2ef75342275d5be75f5135f50aa46be2000e3afa0ed43',
         # was '7328d13c06c9650dd64579608c5d79731449d933f4cb064990149d8607500d28'
         # was (S3a) 'f95d4e2746848373779218eed50c2d55e997c15b1befdb75d43eb13129e58f91'
         'd2cba33d7b6433cbd855cc97de42ccc6739948d93826d95fde79de07ddc3d3f6'),
    'raw.v050.release-missing.synthetic.txt':
        ('49fa5af83aa42f65de6d651817ba544fbfc19d0057b34a179eae93394c18ddf7',
         # was '2b86dd8584a0a30c7f4351695518b9f989b88592561ada0f4cc32684e8f6d7b0'
         # was (S3a) 'e973f261c070d13d6cb4394efe84d32a4fa500af24c632b634de3261b1647eab'
         'ad43320c212a9088e0100582533e4b24e04fde6edf78325a3d4d40497a302754'),
    'raw.v050.release-named.synthetic.txt':
        ('ec604823457179a362afed60a939049ad40d718b185b1013ce1c8a67797a3204',
         # was 'd175ac8ff446b6d5cca5c883494e149b2327c71679d77f9c1aef3fe287d94246'
         # was (S3a) '94f7eb0a5aaadd67b0544f954e6eb0382d20ae10080410d8e4b3e3e4f50f86b5'
         '273ce6672897eee323d57103e6e6126b93402b3dcd857cb487895e0930fab0a7'),
    "raw.v070.carrier.synthetic.txt":
        ("1ef8ca3253cea36855eb3390d9a2e85e4d7340dbe3c3f7ab3949339245917a26",
        "b48efdd960be4727992e4104eeee1023f0ea140039d5b41998c3ce71c1d298f4"),
}
# v0.6.0 S5 (RD-81, RD-85, correction F3): the findings as written and the Markdown as printed with the version stamp of
# this release. The pins above stand, compared with the stamp of v0.5.1 put back.
# pin move v0.7.0 S3: the three merged carriers and the invented carrier fixture (comparison 2 pins every other difference)
S2_ACTUAL_PINS_060 = {
    'raw.fast-track.cftr.synthetic.txt':
        ('739f6e963006e93451602789273bf03da15d02e7d06ac0efed84a014f852c8e4',
         'b16f186da25be0dea38d1e29bd09eca7fcf5031d68fd4c9d60fcf9f8646b7d42'),
    'raw.fast-track.states.synthetic.txt':
        ('f04bda0f4a43361b77665173328faf4bf1ad474dbf511aa8e579ee9d58248f72',
         '77cfed2bc0d0c6ceda0b4270def7ece063a5fb2395dd40c7960cca24c295dfa1'),
    'raw.fast-track.synthetic.txt':
        ('3de7b9bd0597a0ec5fe92d669a9a529e45d974bdbcb187e184622cb3ac4cc1a6',
         '59cfb7cb130bc42dd9f0e91ba9da553b670baadee19f532b74469f451b23c8f7'),
    'raw.pgx-staged.synthetic.txt':
        ('acca62de4ee4fc85f988b1535f97cbe33c7f7247bc74d7012fa965de527a970d',
         'b0d6bf0827a6d34504221d3d401cd431f5d0307c40b76dca8dba7c3a03e0c770'),
    'raw.pgx.synthetic.txt':
        ('7ed70d98afdcfd0720945f9f3bf8657b57e3c222e2c3fab8d57ee5fb885d7fa3',
         'dcfab9f15f9bf06c1c5c23a86114fd46ed88668b15a2bea4b5335b78f260912e'),
    'raw.release.synthetic.states.txt':
        ('a2c1453de4928ebafae13d07927266ba89389d0d6eae45fabf6d62194bdd3a33',
         '970d10c997486aa31f0df1aa8671a0f534cead6d44d2ba4d8de38f9f34967f6f'),
    'raw.release.synthetic.txt':
        ('9708a9438bfb8b1163dbd0f10128ab6c1505562267dc6d93db9f309a11f65c63',
         'f77fcf48f472958cd8afb44adc644952cd2a974c18fbb377163616daa6180ddb'),
    'raw.sample.txt':
        ('9b7806c115e3a7321fb4e54bea64698c30cdb8a65b109816fa52b4fe2de544d3',
         '91861653497836a3c247dc62f78350aab3bfb4faa4d059896c0a8cb9370164cf'),
    'raw.sex.txt':
        ('cc96fc9c0383f6bb4b59a8825e490e1c381594b6bdfb3d2c00ead47cfd242303',
         '5f19783481dbccb226324b84928dd8293c452085b4e44655639085bf6d0789b0'),
    'raw.v050.frames-female.synthetic.txt':
        ('5fe794d307ee1f7cb8553ad32e9ab9d91aefe3acd5b6c264c5e2c1846ca2bc45',
         '63cde07404d5ef40a9e922479c4477e6d1a0aea7015b05e8dd3051aeb473bb87'),
    'raw.v050.frames-male.synthetic.txt':
        ('db92ea3eb5ff3321dff17a1a5db5b188558201bbd0d944cc85e007a59d47960a',
         'ba2deadd1de9108087aea226041fc9d4ae02e943fbdffd8cf08d7cf3f5640c53'),
    'raw.v050.frames.synthetic.txt':
        ('70a3af96ff8d9d1c0a7459a026936992dbdc91eb817098df75dc2f2a9b247217',
         '844906604f6601b5aeb696acd177f28f332df842e64a5883131b004e0755cda0'),
    'raw.v050.release-hom.synthetic.txt':
        ('69b3a5b3d9cc1148bc3de74262bed660b969ec7d5dabed11055d4bcd39b3fed2',
         'd5f1bcbac1cef95c2666eb49c509e1a520c63f225f650c2b448afbd2db992355'),
    'raw.v050.release-missing.synthetic.txt':
        ('94c226a2666c7255f461779aeec0d74afd488236565c5b692de0d26c6f8ecf85',
         'de3e911d72412e3fde60d7c9d14bb5103fe2571fa5121e48762331e4591f4ef8'),
    'raw.v050.release-named.synthetic.txt':
        ('be6d57b8b85694ca2325d6ce76fee83c25917f3905d9c2d0ec6cbe573d5935a7',
         '2aa9e90aa5fcd18969c99e7424baa619c0234efaccc4517058ee2413f7cd3d25'),
    "raw.v070.carrier.synthetic.txt":
        ("cfa7a670fd8058c25669cc73c3997da676fb31a353c27ec2909a44cb2a117f6f",
        "dd1994e10d4402528c6d3aaea944da99d3d97e79574b424ee0881d680599e74d"),
}
S2_RECORD_GROUPS = ("afr", "amr", "asj", "eas", "fin", "nfe", "sas")
S2_RECORD_HEADER = ["rsID", "variant id", "gnomad_af dataset", "dataset", "found", "filters", "ac", "an", "af"] \
    + list(S2_RECORD_GROUPS)


def s2_derive_direction(t4_rows, t1_sources, rsid, effect_allele, label, aliases, pack_ids):
    """RD-12: (value, counted row ids, source ids) of one entry, derived from the T4 rows of its rsID, or None. The
    source ids are the gwas: and pmid: ids of counted rows that the T1 sources cell names, in T1 order."""
    mine = [r for r in t4_rows if r["rsID"] == rsid]
    status, _groups, drops = evaluate_replication(mine, effect_allele, label, aliases, pack_ids)
    if status != "replicated":
        return None
    counted = [r for r in mine if drops[r["row id"]] is None]
    directions = {r["direction"] for r in counted}
    if len(directions) != 1:
        return None
    ids = {"gwas:" + r["study accession"] for r in counted} | {"pmid:" + r["PMID"] for r in counted}
    return ({"up": "higher", "down": "lower"}[directions.pop()], [r["row id"] for r in counted],
            [i for i in split_ids(t1_sources) if i in ids])


def _s2_table(header):
    return find_table(parse_tables(read_doc()), header)["rows"]


def _s2_records():
    approved = _v030_read_json(S2_LIST_REL)
    return {e["key"]["rsid"]: e["frequency_record"] for e in approved["entries"] if "frequency_record" in e}


def _s2_record_rows(records):
    """The rows that the frequency-record table holds for these records."""
    rows = []
    for rsid, record in records.items():
        for dataset in ("exome", "genome"):
            side = record[dataset]
            row = dict.fromkeys(S2_RECORD_HEADER, "-")
            row.update({"rsID": rsid, "variant id": record["variant_id"],
                        "gnomad_af dataset": record["historical_dataset"], "dataset": dataset,
                        "found": "yes" if side["found"] else "no"})
            if side["found"]:
                row.update({"filters": ";".join(side["filters"]) or "none", "ac": str(side["ac"]),
                            "an": str(side["an"]), "af": side["af"]})
                for code, group in side["groups"].items():
                    row[code] = "%d/%d" % (group["ac"], group["an"])
            rows.append(row)
    return rows


def _run_v060s2(attempt):
    def direction_rows_follow_from_t4():
        import evidence
        tables, aliases = doc_tables(read_doc()), evidence.load_aliases(ALIASES_PATH)
        packs = pack_ids_from_inventory(tables["T5"])
        t1 = {r["rsID"]: r for r in tables["T1"]}
        t11 = _s2_table(S2_T11_HEADER)
        _require("T11 has one row for each of the two entries: %r" % [r["rsID"] for r in t11],
                 sorted(r["rsID"] for r in t11) == ["rs10741657", "rs11591147"])
        listed = {e["key"]["rsid"]: e["direction"] for e in _v030_read_json(S2_LIST_REL)["entries"] if "direction" in e}
        _require("the list holds a direction exactly for the T11 rows", set(listed) == {r["rsID"] for r in t11})
        for row in t11:
            rsid, effect, label = row["rsID"], row["effect allele (fwd, GRCh37)"], row["label"]
            _require("%s: the allele and label are those of T1" % rsid, (effect, label)
                     == (t1[rsid]["effect allele (fwd, GRCh37)"], t1[rsid]["label used in report"]))
            derived = s2_derive_direction(tables["T4"], t1[rsid]["sources (typed ids)"], rsid, effect, label, aliases,
                                          packs)
            _require("%s: T4 gives a direction" % rsid, derived is not None)
            value, counted, sources = derived
            _require("%s: T11 is the derived value, rows and ids: %r" % (rsid, derived),
                     (row["value"], split_ids(row["counted T4 rows"]), split_ids(row["source ids"]))
                     == (value, counted, sources))
            _require("%s: the owner decision cell is exact: %r" % (rsid, row["owner decision"]),
                     row["owner decision"] == S2_T11_OWNER)
            _require("%s: the list's direction is the row's" % rsid,
                     listed[rsid] == {"value": value, "source_ids": sources} == S2_ADDED_FIELDS[rsid]["direction"])
        return True
    attempt("V060S2.T-DIR.direction_rows_follow_from_t4", direction_rows_follow_from_t4)

    def direction_is_refused_on_invented_rows():
        def row(rid, study, pmid, cohort):
            return {"rsID": "rs9000001", "row id": rid, "study accession": study, "PMID": pmid,
                    "trait (reported)": "Invented measure levels", "effect allele (fwd, GRCh37)": "T",
                    "orientation": "verified", "orientation source": "dbsnp:rs9000001", "direction": "down",
                    "p-value": "1e-10", "cohort id": cohort, "cohort source": "pmid:" + pmid, "overlap with": "-"}
        first, second = row("a1", "GCST1", "1", "cohort-one"), row("a2", "GCST2", "2", "cohort-two")
        packs = {"dbsnp:rs9000001", "pmid:1", "pmid:2"}
        sources = "dbsnp:rs9000001;gwas:GCST1;pmid:2"

        def derive(rows):
            return s2_derive_direction(rows, sources, "rs9000001", "T", "Invented measure levels", {}, packs)

        def both(column, value):
            return [dict(first, **{column: value}), dict(second, **{column: value})]
        _require("the accepted twin: %r" % (derive([first, second]),),
                 derive([first, second]) == ("lower", ["a1", "a2"], ["gwas:GCST1", "pmid:2"]))
        _require("both up gives higher", derive(both("direction", "up"))[0] == "higher")
        for label, rows in (
                ("no counted row", both("orientation", "unverified")),
                ("one counted group", [first, dict(second, **{"cohort id": "cohort-one"})]),
                ("mixed directions", [first, dict(second, direction="up")]),
                ("rows for the other allele only", both("effect allele (fwd, GRCh37)", "G")),
                ("a different measure", both("trait (reported)", "Other measure levels")),
                ("another rsID with the same label", both("rsID", "rs9000002"))):
            _require("%s: %r" % (label, derive(rows)), derive(rows) is None)
        return True
    attempt("V060S2.T-DIR.direction_is_refused_on_invented_rows", direction_is_refused_on_invented_rows)

    def records_equal_the_table_and_the_capture():
        import content
        records = _s2_records()
        _require("the list records the eight entries with a capture: %r" % sorted(records),
                 set(records) == set(S2_RECORD_DIGESTS) == set(S2_GNOMAD_DATASETS))
        effects = {e["key"]["rsid"]: e["key"]["effect_allele"] for e in _v030_read_json(S2_LIST_REL)["entries"]}
        for rsid, record in records.items():
            _require("%s: the record differs from the one derived from the capture" % rsid,
                     _v030_digest(record) == S2_RECORD_DIGESTS[rsid])
            if record["genome"]["found"]:
                _require("%s: the genome record leaves out sas (E1)" % rsid,
                         set(record["genome"]["groups"]) == set(S2_RECORD_GROUPS[:6]))
            _require("%s: the field calculated from the record is the literal one" % rsid,
                     content.frequency_field(record, effects[rsid], S2_CAPTURE)
                     == S2_ADDED_FIELDS.get(rsid, {}).get("frequency"))
        table = _s2_table(S2_RECORD_HEADER)

        def order(r):
            return r["rsID"], r["dataset"]
        _require("the frequency-record table has two rows for each entry: %d" % len(table), len(table) == 16)
        _require("the frequency-record table equals the list's records",
                 sorted(table, key=order) == sorted(_s2_record_rows(records), key=order))
        _require("two records give no field", sorted(r for r in records if "frequency" not in S2_ADDED_FIELDS.get(r, {}))
                 == ["rs1799963", "rs180177314"])
        return True
    attempt("V060S2.T-FREQ.records_equal_the_table_and_the_capture", records_equal_the_table_and_the_capture)

    def recorded_dataset_supplied_the_panel_frequency():
        entries = {v["rsid"]: v for v in read_panel()["variants"]}
        records = _s2_records()
        column = {r["rsID"]: r["gnomad_af dataset"] for r in _s2_table(S2_RECORD_HEADER)}
        _require("the eight entries are recorded", set(records) == set(column) == set(S2_GNOMAD_DATASETS))
        for rsid, record in records.items():
            dataset = record["historical_dataset"]
            _require("%s: table, list and test name one dataset" % rsid,
                     column[rsid] == dataset == S2_GNOMAD_DATASETS[rsid])
            _require("%s: its af text is the panel's gnomad_af" % rsid,
                     Decimal(record[dataset]["af"]) == Decimal(repr(entries[rsid]["gnomad_af"])))
        return True
    attempt("V060S2.T-RD28.recorded_dataset_supplied_the_panel_frequency", recorded_dataset_supplied_the_panel_frequency)

    def build_refuses_a_record_that_does_not_fit_its_dataset():
        import content
        panel, shipped, prior = read_panel(), content.load_list(), b"an older panel\n"
        directory = tempfile.mkdtemp(prefix="s2-rd28-")
        try:
            _v030_write_cache(directory, panel, doc_tables(read_doc())["T4"])
            out = os.path.join(directory, "panel.json")

            def build(approved):
                with open(out, "wb") as fh:
                    fh.write(prior)
                code, error = _s2_build_in_process(_v030_argv(directory, panel, out), approved)
                with open(out, "rb") as fh:
                    return code, error, fh.read()
            code, error, data = build(shipped)
            with open(RELEASE_PANEL_PATH, "rb") as fh:
                _require("the shipped list builds the shipped panel: %d %r" % (code, error[-200:]),
                         code == 0 and data == fh.read())

            def changed(rsid, fn):
                approved = copy.deepcopy(shipped)
                record = [e for e in approved["entries"] if e["key"]["rsid"] == rsid][0]["frequency_record"]
                fn(record)
                return approved

            def digit(record):
                side = record[record["historical_dataset"]]
                side["af"] = side["af"][:-1] + str((int(side["af"][-1]) + 1) % 10)

            def other(record):
                record["historical_dataset"] = "genome"

            def missing(record):
                record[record["historical_dataset"]] = {"found": False}
            for label, rsid, fn, item in (("one changed digit", "rs1800562", digit, "frequency"),
                                          ("the other dataset", "rs180177314", other, "dataset"),
                                          ("no record of the dataset", "rs1800562", missing, "historical-record")):
                code, error, data = build(changed(rsid, fn))
                _require("%s: refused, nothing written: %d %r" % (label, code, error[-200:]),
                         code == 1 and data == prior and "%s: %s" % (rsid, item) in error)
        finally:
            shutil.rmtree(directory)
        _require("the folder is removed", not os.path.exists(directory))
        return True
    attempt("V060S2.T-RD28.build_refuses_a_record_that_does_not_fit_its_dataset",
            build_refuses_a_record_that_does_not_fit_its_dataset)

    def capture_named_by_the_list_is_the_recorded_one():
        import content
        _require("the list names the capture", content.load_list()["capture"] == S2_CAPTURE)
        # pin move v0.7.0 S3: the v0.6.0 bullet keeps its manifest; the successor capture has its own bullet
        for start, manifest in (("- v0.6.0 frequency capture:", S2_PRIOR_MANIFEST_SHA256),
                                ("- v0.7.0 successor frequency capture:", S2_CAPTURE["manifest_sha256"])):
            bullet = [line for line in read_doc().splitlines() if line.startswith(start)]
            _require("one capture bullet %r" % start, len(bullet) == 1)
            for digest in (manifest, S2_CAPTURE["disjoint_samples"]["sha256"]):
                _require("the capture bullet records %s..." % digest[:12], digest in bullet[0])
        return True
    attempt("V060S2.T-CAP.capture_named_by_the_list_is_the_recorded_one", capture_named_by_the_list_is_the_recorded_one)

    def panel_holds_exactly_the_approved_data():
        import content
        panel, approved = read_panel(), content.load_list()
        carriers = [(v["rsid"], v) for v in panel["variants"]] + list(panel["pgx_genes"].items())
        got = {key: {f: c[f] for f in content.CONTENT_FIELDS if f in c} for key, c in carriers}
        got = {key: fields for key, fields in got.items() if fields}
        _require("the entries and gene tables hold exactly the approved fields: %r" % sorted(got),
                 _v030_digest(got) == _v030_digest(S2_ADDED_FIELDS))
        _require("six frequencies, two directions, fourteen and seven explanations",  # pin move v0.7.0 S3
                 [sum(name in f for f in got.values()) for name in ("frequency", "direction", "explanation")]
                 == [6, 2, 21])
        _require("no row of a gene table holds a field", content._field_inside(
            [value for table in panel["pgx_genes"].values() for value in table.values()
             if isinstance(value, list)]) is None)
        _require("the source rows end with the approved one: %d" % len(panel["sources"]),
                 len(panel["sources"]) == 6 and panel["sources"][5:] == S2_ADDED_SOURCE_ROWS)
        # pin move v0.7.0 S3: the statement is on the panel without the three later entries (V070S3.merged_rebuild pins them)
        _require("everything else is the panel before the list",
                 _v030_digest(v070_stamp_back(s2_without_additions(v070s3_pre_merge_panel()))) == S3B10_FT_DIGEST)
        _require("the list is the approved inventory in panel order",
                 tuple(e["key"]["rsid"] for e in approved["entries"]) == S2_ENTRY_ORDER
                 and sorted(approved["genes"]) == sorted(s2_gene_owners())
                 and approved["source_rows"] == S2_ADDED_SOURCE_ROWS)
        entries = {v["rsid"]: v for v in panel["variants"]}
        for record in approved["entries"]:
            rsid = record["key"]["rsid"]
            _require("%s: the locus is the panel's" % rsid,
                     record["locus"] == {part: entries[rsid][part] for part in content.LOCUS_KEYS})
        return True
    attempt("V060S2.T-PANEL.panel_holds_exactly_the_approved_data", panel_holds_exactly_the_approved_data)

    def every_fixture_gives_the_fields_of_the_panel():
        sys.path.insert(0, os.path.join(ROOT, "stage2"))
        annotate = importlib.import_module("annotate")
        import content
        panel = read_panel()
        aliases = annotate.load_aliases(ALIASES_PATH)
        fixtures = sorted(n for n in os.listdir(os.path.join(ROOT, "fixtures"))
                          if n.startswith("raw.") and n.endswith(".txt"))
        _require("the shipped raw fixtures: %d" % len(fixtures), len(fixtures) == 16)  # pin move v0.7.0 S3: was 15
        for fixture in fixtures:
            doc = annotate.build_findings(os.path.join(ROOT, "fixtures", fixture), panel, aliases)
            got = {}
            for finding in doc["findings"]:
                fields = {f: finding[f] for f in content.CONTENT_FIELDS if f in finding}
                if fields:
                    got[finding.get("rsid") or finding.get("gene")] = fields
            _require("%s: the findings hold exactly the approved fields: %r" % (fixture, sorted(map(str, got))),
                     _v030_digest(got) == _v030_digest(S2_ADDED_FIELDS))
            _require("%s: schema %r" % (fixture, doc["schema_version"]), doc["schema_version"] == "1.4.0")
        return True
    attempt("V060S2.T-PANEL.every_fixture_gives_the_fields_of_the_panel", every_fixture_gives_the_fields_of_the_panel)

    def actual_outputs_of_every_fixture_are_pinned():
        # RD-85: the findings as written and the Markdown as printed, beside the projected pins R256_RELEASE_PINS
        annotate, run_stage3, _validate_report, _caveats = r256_modules()
        panel = read_panel()
        _require("every raw fixture is pinned", set(S2_ACTUAL_PINS) == set(r256_release_fixtures())
                 == set(R256_RELEASE_PINS) == set(S2_ACTUAL_PINS_060))
        for fixture, want in S2_ACTUAL_PINS.items():
            doc = annotate.build_findings(os.path.join(ROOT, "fixtures", fixture), panel,
                                          annotate.load_aliases(ALIASES_PATH))
            doc["provenance"]["generated_at"] = R256_FIXED_AT
            doc = v070_printed_stamp_back(doc)
            directory = tempfile.mkdtemp(prefix="s2-actual-")
            try:
                path = os.path.join(directory, "findings.json")
                with open(path, "w", encoding="utf-8") as fh:
                    json.dump(doc, fh, indent=2)
                ir = run_stage3.template_ir(doc, run_stage3.sha256_file(path))
            finally:
                shutil.rmtree(directory)
            _require("%s: the folder is removed" % fixture, not os.path.exists(directory))
            # RD-81 (v0.6.0 S5, correction F3): these pins hold the stamp of v0.5.1; it is put back, nothing else
            ir = importlib.import_module("test_report_content").project_index(ir)  # RD-96: comparison 1
            back = importlib.import_module("test_report_content").restore_stamp(doc)
            got = (r256_digest(back), r256_digest(run_stage3.render(back, ir)))
            _require("%s: the actual outputs differ from their pins: %r" % (fixture, got), got == want)
            printed = (r256_digest(doc), r256_digest(run_stage3.render(doc, ir)))
            _require("%s: the outputs as printed differ from their pins: %r" % (fixture, printed),
                     printed == S2_ACTUAL_PINS_060[fixture])
            projected = r256_build(fixture, panel)
            _require("%s: the projected control differs" % fixture,
                     (r256_digest(projected[0]), r256_digest(projected[2])) == R256_RELEASE_PINS[fixture])
        return True
    attempt("V060S2.T-PANEL.actual_outputs_of_every_fixture_are_pinned", actual_outputs_of_every_fixture_are_pinned)

    def partial_builds_refuse_the_shipped_list():
        import content
        report_content = importlib.import_module("test_report_content")
        shipped, prior = content.load_list(), b"an older panel\n"

        def refused(label, result, name):
            code, error, data = result
            _require("%s: refused, the output file is unchanged: %d %r" % (label, code, error[-200:]),
                     code == 1 and data == prior and "%s: the key of a record matches no entry" % name in error)

        refused("the nine entries and the staged PGx entries",
                _staged_combined_build(_v030_read_json(STAGED_PGX_REL), approved=shipped, prior=prior), "rs10455872")
        directory = tempfile.mkdtemp(prefix="s2-partial-")
        try:
            out = os.path.join(directory, "panel.json")

            def run_build(argv):
                with open(out, "wb") as fh:
                    fh.write(prior)
                code, error = _s2_build_in_process(argv + ["-o", out], shipped)
                with open(out, "rb") as fh:
                    return code, error, fh.read()
            _v030_write_cache(directory, r255_nine_entry_panel(read_panel()), doc_tables(read_doc())["T4"])
            paths = []
            for name, obj in (("targets.json", r255_nine_targets()), ("evidence.json", r255_nine_evidence())):
                paths.append(os.path.join(directory, name))
                with open(paths[-1], "w", encoding="utf-8") as fh:
                    json.dump(obj, fh)
            refused("the nine entries", run_build(["--targets", paths[0], "--curated-evidence", paths[1],
                                                   "--cache", directory]), "rs10455872")
            invented = os.path.join(directory, "invented")
            os.mkdir(invented)
            refused("invented targets", run_build(report_content.write_build_inputs(invented)), "rs1800562")
        finally:
            shutil.rmtree(directory)
        _require("the folder is removed", not os.path.exists(directory))
        return True
    attempt("V060S2.T-PANEL.partial_builds_refuse_the_shipped_list", partial_builds_refuse_the_shipped_list)



# =============================================================================
# v0.6.0 S2b: the eleven approved explanation texts, table T10 and the explanations of the list and the panel. The
# expected values are literals of this file (RD-33 to RD-36, RD-84; owner decisions E4 and E6); none is read from the
# registry, the table or the list that they judge.
# =============================================================================
# text id -> (kind, text, sha256 of the text as E4 records it, owners)
S2_TEXTS = {
    "iron-uptake": (
        "condition",
        "<label> is an inherited condition in which the gut takes up more iron.",
        "385686f230f047d26aff26d4531eaa4bc6340acc832000f23230c508defb1d83",
        (("rs1800562", "Hereditary hemochromatosis"),)),
    "vein-clot-tendency": (
        "condition",
        "<label> is an inherited tendency to form blood clots in the veins.",
        "1c892b7d23cb6ec90998b7e0d85c87e2f9e2a54c101386d2a88bba5212e39370",
        (("rs1799963", "Prothrombin thrombophilia"),
         ("rs6025", "Factor V Leiden thrombophilia"),)),
    "oxalate-stones": (
        "condition",
        "<label> is a condition in which stones made of calcium oxalate form.",
        "6edc089966ce05ec45ede6e9a1b54438788d01e742b6b7a80a45c364796d6211",
        (("rs121908529", "Primary hyperoxaluria, type I"),
         ("rs185803104", "Primary hyperoxaluria type 3"),
         ("rs180177314", "Primary hyperoxaluria, type II"),)),
    "ldl-cholesterol": (
        "measure",
        "<label> are a measure of the cholesterol that LDL particles hold.",
        "870b3982cb621844eeb522d07a1d3476a96c429337256cd7cb523d32f63815b8",
        (("rs11591147", "LDL cholesterol levels"),)),
    "hormone-precursor-form": (
        "measure",
        "<label> are a measure of a hormone precursor in its main circulating form.",
        "780bb83c269cb6599cecbd090d3f65591e3fb2067f3387c52232285fd526c9bd",
        (("rs10741657", "25-hydroxyvitamin D levels"),)),
    "lpa-particle": (
        "measure",
        "<label> are a measure of a particle that is similar to LDL and has one added protein strand. Its "
        "amount is set mostly by the LPA gene.",
        "81590bf4809f6314ba7c009db101f4a1c45bca0df9dd7d223e503b90e4ca8c2c",
        (("rs10455872", "Lipoprotein(a) levels"),)),
    "aat-protein": (
        "measure",
        "<label> concerns alpha-one antitrypsin, a protein that circulates in the blood and blocks some "
        "enzymes.",
        "e355df0f5252ec4fdd71dd8d0b957edf1ef380eb4bff56ce8434f872ad860be3",
        (("rs28929474", "Alpha-one antitrypsin PiZ marker"),)),
    "cf-organs": (
        "condition",
        "<label> is a condition that affects several organ systems, among them the airways, the pancreas, the "
        "intestine and the sweat glands.",
        "d28a54bca252c2a91749ae4e38a5574a915ad65dbc8c48e9fa1328fe5f468bf1",
        (("rs113993960", "Cystic fibrosis"),)),
    "gene-enzyme-medicines": (
        "gene",
        "<gene> is a gene for an enzyme that helps the body process some medicines.",
        "5fb377d52e9edd634dcd9137f6ac2585536d92d400d32ea4b0832d0a74cb441c",
        ("CYP2C19",
         "CYP2C9",
         "TPMT",)),
    "gene-transport-medicines": (
        "gene",
        "<gene> is a gene for a protein that transports some medicines.",
        "84840d798ae9dde09360f0d76dea81bb54d9753b55510728ed3302eede872adc",
        ("SLCO1B1",)),
    "gene-medicine-effect": (
        "gene",
        "<gene> is a gene that influences what some medicines do in the body.",
        "7703a9a6b56001d4cfe4da005dfded6e3de645eaa3948435bb5e748042b27d02",
        ("DPYD",
         "NUDT15",
         "ABCG2",)),
}
# owner of a text (rsID or gene) -> its explanation.source_ids, in order
# v0.7.0 S3 (D-texts): the three texts of the merged carriers, their sources and second reading
S2_EXPLANATION_SOURCES = {
    "rs1801152": ["genereviews:NBK1504"],
    "rs80338737": ["genereviews:NBK3794"],
    "rs62653012": ["genereviews:NBK549574"],
    "rs1800562": ["genereviews:NBK1440", "medgen:C3469186"],
    "rs1799963": ["genereviews:NBK1148"],
    "rs6025": ["genereviews:NBK1368"],
    "rs121908529": ["medgen:C0268164"],
    "rs185803104": ["medgen:C3150878"],
    "rs180177314": ["medgen:C0268165"],
    "rs11591147": ["guideline:lpa-acc-aha-2026"],
    "rs10741657": ["pmid:29343764", "pmid:37963177"],
    "rs10455872": ["guideline:lpa-acc-aha-2026"],
    "rs28929474": ["guideline:serpina1-alpha1-foundation-2016"],
    "rs113993960": ["medgen:C0010674"],
    "CYP2C19": ["guideline:cpic-cyp2c19-alleles", "cpic:cyp2c19-lansoprazole"],
    "CYP2C9": ["guideline:cpic-cyp2c9-alleles", "cpic:cyp2c9-celecoxib"],
    "TPMT": ["guideline:cpic-tpmt-alleles", "cpic:tpmt-mercaptopurine"],
    "SLCO1B1": ["guideline:cpic-slco1b1-alleles"],
    "DPYD": ["cpic:dpyd-fluorouracil"],
    "NUDT15": ["cpic:nudt15-mercaptopurine"],
    "ABCG2": ["guideline:cpic-abcg2-alleles", "cpic:abcg2-rosuvastatin"],
}
# source file -> (sha256 of the whole file, retrieval date, tier)
S2_TEXT_SOURCE_FILES = {
    "217-genereviews-NBK1504.pdf": ("0f25ff0e2f9eb2f001cd719b661da2ef7a3916cac0896eb2632c569d6fb1f72e",
        "2026-12-30", "P2"),
    "209-genereviews-NBK3794.pdf": ("789ae1399f3e22abd38602b576d7cefdaecf77e61bfc89f22027e7844c1623d2",
        "2026-12-30", "P2"),
    "208-genereviews-NBK549574.pdf": ("049c8f1322f6ce979dedcf5c93b3dcc4fb8a6e9a7410ae7dda139b6687210ce0",
        "2026-12-30", "P2"),
    "C3469186.html": ("51ae40a746dddc85a23ef1faca52937312cfb20f4ea11f870c7c82a8add4b2c5",
        "2026-12-07", "P2"),
    "NBK1440.html": ("dc5cba555cec8077c5d663b4cf8a70fd3ac3e7fb86a31010eeb8b1d2e28605bb",
        "2026-12-07", "P2"),
    "NBK1148.html": ("02589a304c43405fb94f32365c5329633bfa2597b197fd88147e9b599cb5d78c",
        "2026-12-23", "P2"),
    "NBK1368.html": ("8bccd9441b27005b6adc30c9750895b24268db217a34c8dd42345abb86dc8145",
        "2026-12-23", "P2"),
    "medgen-esummary-r89.xml": ("b3046d9d7359d72bbc85af8c53c047fcd4baa305ae0e7b96cda90462eb4961b4",
        "2026-11-14", "P2"),
    "acc_aha_2026.html": ("e64559b60badb1d7b2d2d2c1d5c3d02196cd5e30eeb71fa37cfeb2cc778b645b",
        "2026-12-07", "P2"),
    "pubmed-pmid-batch-aa.xml": ("1ae663e09a9efe62b7bd515cd047c937c9df7ba6ab5536f73fb2e264a0e3a4ef",
        "2026-11-23", "P1"),
    "pubmed-gwas.xml": ("d7e44678c94b8016ce57d4e580c4ea58d3b22453ae7b2ccdc5dde8068ad46d0b",
        "2026-11-14", "P1"),
    "alpha1_foundation_2016.html": ("16d2755df76fde450730176c17071999d341e4a0ddd36f6bfd986d64e9d24fa8",
        "2026-12-07", "P2"),
    "C0010674.html": ("6bb6fa8d873aac2f2a352e44cc2b5b65d4c9504a34fb3ba7b3f16e38e3baca1b",
        "2026-12-07", "P2"),
    "allele-CYP2C19.json": ("86c76fe35fbb6f1f48eb9b2c22c99c2c3eda01fbe6192d271699c1f2d7dae08c",
        "2026-12-07", "P2"),
    "recommendation-CYP2C19-RxNorm_17128.json": ("9ffe420f28aaabfa0ef6f540fc172cd777183019045e633b3e3cea2947dfca65",
        "2026-12-07", "P2"),
    "allele-CYP2C9.json": ("3c9a2d260b716151b6a421c48bbfa5d421914c386fa33dac3c36c58e0a678244",
        "2026-12-07", "P2"),
    "recommendation-CYP2C9-RxNorm_140587.json": ("a265f3338b4a6efd3007dbb32dc91e62fd914455fe630ec0b0325e1305a87a09",
        "2026-12-07", "P2"),
    "allele-TPMT.json": ("45ff0d8ddf19ee123efc39ebf50a2af508ddb31049a7ff4ecf9ec9a7af543b51",
        "2026-12-07", "P2"),
    "recommendation-TPMT-RxNorm_103.json": ("d23f61483e2ba15e95b34803708badcff96278b03997aa328b789887a3843ba6",
        "2026-12-07", "P2"),
    "gene-result-TPMT.json": ("834681db6a701035d2cf990e6063c18369c7c21785ed2f994790abcd28393b9a",
        "2026-12-07", "P2"),
    "allele-SLCO1B1.json": ("3e23e9acdfca3d34411c16c6972f91018c3c0b70a9c0342798336c48a0848d06",
        "2026-12-07", "P2"),
    "recommendation-DPYD-RxNorm_4492.json": ("0d8a5a15a769bb8d43c8f539595ef512f65764f717f5b950b7da23f82c4202c8",
        "2026-12-07", "P2"),
    "recommendation-NUDT15-RxNorm_103.json": ("d23f61483e2ba15e95b34803708badcff96278b03997aa328b789887a3843ba6",
        "2026-12-07", "P2"),
    "allele-ABCG2.json": ("99d24317f2013b6b207db9782d44a16e2ce3c0e4e8effb09123ffdd180a85e52",
        "2026-12-07", "P2"),
    "recommendation-ABCG2-RxNorm_301542.json": ("5ef4853e1b6eed1ae6d316250422028a03e9f9f551c3ca025dcefb9dd29fcd87",
        "2026-12-07", "P2"),
    "gene-result-DPYD.json": ("7006a1953897c840ab4330e1aedf4f9faf80927d014ed18776be63bb956db494",
        "2026-12-07", "P2"),
    "gene-result-NUDT15.json": ("f90b938bb42e678d194f5471066e4131c54e9a84b7783463a15ea80802a6603c",
        "2026-12-07", "P2"),
}
S2_TEXTS.update({
    "phenylalanine-buildup": (
        "condition",
        "<label> is an inherited condition in which the amino acid phenylalanine builds up in the blood.",
        "5d82d968876e63fad872e2ce566c16102dcf7b55af77343f46b5a95063c62149",
        (("rs1801152", "Phenylketonuria"),)),
    "creatine-making": (
        "condition",
        "<label> is an inherited condition that disturbs how the body makes creatine.",
        "c062c5e1efa38d275a54fa7f0fb967f2dea94ba8172a74cc1346b573bc4b4317",
        (("rs80338737", "Arginine:glycine amidinotransferase deficiency"),)),
    "retina-degeneration": (
        "condition",
        "<label> is an inherited condition in which the retina of the eye degenerates over time.",
        "b9d81e651be63c39513bb93d558173486b6c67246f4db9b4765bd3ea233438a7",
        (("rs62653012", "RPE65-related recessive retinopathy"),)),
})

# T10 row by row: (text id, owner, fact, source id or "-", source file, place, passage sha256)
S2_T10_ROWS = (
    ("iron-uptake", "rs1800562",
     "the gut takes up more iron",
     "medgen:C3469186", "C3469186.html",
     "text line 77",
     "5fb1b37fa2b1f64fb9224b1dbb53170c02f832873a4799a5cdfb6c2c7809f2a6"),
    ("iron-uptake", "rs1800562",
     "inherited",
     "genereviews:NBK1440", "NBK1440.html",
     "text line 73",
     "f5f94f22fdecf7678d8c007e7e21598e9444053555227b2826e40e4709969c28"),
    ("vein-clot-tendency", "rs1799963",
     "blood clots in the veins",
     "genereviews:NBK1148", "NBK1148.html",
     "text line 58",
     "1e970267f66910317e66a938f900be31aa880e08e9c007c2418ddf067a1a5659"),
    ("vein-clot-tendency", "rs1799963",
     "a tendency, not a certainty",
     "genereviews:NBK1148", "NBK1148.html",
     "text line 58",
     "047153b0c0433b709da98721a768c597afbc6921c717c6007773e46285ee14da"),
    ("vein-clot-tendency", "rs1799963",
     "inherited",
     "genereviews:NBK1148", "NBK1148.html",
     "text line 67",
     "efa0f0fd82823246efe1defcd3e4007f67ca88056399e49a181afea3cff2d3bc"),
    ("vein-clot-tendency", "rs6025",
     "blood clots in the veins",
     "genereviews:NBK1368", "NBK1368.html",
     "text line 69",
     "ed8de60b5b1dfe50033aa2da0f87707f4a727ddff095babda3b964ab4ae85dbc"),
    ("vein-clot-tendency", "rs6025",
     "a tendency, not a certainty",
     "genereviews:NBK1368", "NBK1368.html",
     "text line 80",
     "2714fcb34d9200920657333ab5f649894918479a461d1e87737043cfdf24b030"),
    ("vein-clot-tendency", "rs6025",
     "inherited",
     "genereviews:NBK1368", "NBK1368.html",
     "text line 80",
     "e388c785f9811068c5b686f2e4097420306b031075265e9dad091baa4ec71fb2"),
    ("oxalate-stones", "rs121908529",
     "stones made of calcium oxalate form",
     "medgen:C0268164", "medgen-esummary-r89.xml",
     "C0268164 Definition",
     "c32a108fcaf9b185fb193cd6af35f9b7891765db7d9e598104f6fff3505ded9e"),
    ("oxalate-stones", "rs185803104",
     "stones made of calcium oxalate form",
     "medgen:C3150878", "medgen-esummary-r89.xml",
     "C3150878 Definition",
     "ab4d85dfef1b8252e5d0f228587929c0e2d4eeb2d555f895804fda87dda62700"),
    ("oxalate-stones", "rs180177314",
     "stones made of calcium oxalate form",
     "medgen:C0268165", "medgen-esummary-r89.xml",
     "C0268165 Definition",
     "bb6ef00f5ca280712ef852f6be97118bb5b2ba7113987498a05feb56befcfeca"),
    ("ldl-cholesterol", "rs11591147",
     "the cholesterol that LDL particles hold",
     "guideline:lpa-acc-aha-2026", "acc_aha_2026.html",
     "text line 517",
     "dc077d4c37412dd7a204dc164c55f4ad34e7f236d71713bde7ba95bd9a2e3958"),
    ("ldl-cholesterol", "rs11591147",
     "the cholesterol that LDL particles hold",
     "guideline:lpa-acc-aha-2026", "acc_aha_2026.html",
     "text line 521",
     "64f6f240d5f13e86467b6a935961b60f20a5bea66dcefe718bed4338b3ff9473"),
    ("hormone-precursor-form", "rs10741657",
     "a hormone precursor",
     "pmid:29343764", "pubmed-pmid-batch-aa.xml",
     "PMID 29343764 abstract",
     "2fa11c32d7b4789564b7db157cd3bbb3fcb998087c1ce485f9ef5c7369b760ba"),
    ("hormone-precursor-form", "rs10741657",
     "its main circulating form",
     "pmid:37963177", "pubmed-gwas.xml",
     "PMID 37963177 abstract",
     "9816e0d6c3b58d2d316fc61c37def9779a066c1a2aebe4bc579989aaf26a13be"),
    ("lpa-particle", "rs10455872",
     "a particle similar to LDL with one added protein strand",
     "guideline:lpa-acc-aha-2026", "acc_aha_2026.html",
     "text line 538",
     "afcf41b04dbc0086af4c9fad8ca07bce31ed4d46cf2a573c062778e21a94ee4c"),
    ("lpa-particle", "rs10455872",
     "its amount is set mostly by the LPA gene",
     "guideline:lpa-acc-aha-2026", "acc_aha_2026.html",
     "text line 538",
     "55482a377a76d83a2726275cfce68f26ae2b297869eb77a128c0850b1da01e28"),
    ("lpa-particle", "rs10455872",
     "the Lp(a) of the passages is the Lipoprotein(a) of the label",
     "guideline:lpa-acc-aha-2026", "acc_aha_2026.html",
     "text lines 334-335",
     "789a198d41409b0826724af447ab8a0bdd858ba1db37b116be0a139852d19ba3"),
    ("aat-protein", "rs28929474",
     "a protein that circulates in the blood and blocks some enzymes",
     "guideline:serpina1-alpha1-foundation-2016", "alpha1_foundation_2016.html",
     "text line 135",
     "74c1311bc4cddf40f26c37e79e7640406f1b2f6f01d8e7a19ebad09348fcc4ed"),
    ("cf-organs", "rs113993960",
     "several organ systems: airways, pancreas, intestine, sweat glands",
     "medgen:C0010674", "C0010674.html",
     "text line 75",
     "3ac75c2615e74cc8658028387ac3aaed334dc085e03770ccc82714eb244bb592"),
    ("gene-enzyme-medicines", "CYP2C19",
     "an enzyme",
     "guideline:cpic-cyp2c19-alleles", "allele-CYP2C19.json",
     "$[0].findings",
     "4ab6c4a66a3eabf057bae602f6ad2a29528de0f500660481c7da52a24ebb40d5"),
    ("gene-enzyme-medicines", "CYP2C19",
     "helps the body process some medicines",
     "cpic:cyp2c19-lansoprazole", "recommendation-CYP2C19-RxNorm_17128.json",
     "$[2].implications.CYP2C19",
     "25d39eba3930afc8e1bcf1c46132a296dbbb3655691975b02971c20e641198af"),
    ("gene-enzyme-medicines", "CYP2C9",
     "an enzyme",
     "guideline:cpic-cyp2c9-alleles", "allele-CYP2C9.json",
     "$[22].findings",
     "35b564593e056439977d0b0d8ecd5e64dd4889817ac10811fa4b6d4aefc6623a"),
    ("gene-enzyme-medicines", "CYP2C9",
     "helps the body process some medicines",
     "cpic:cyp2c9-celecoxib", "recommendation-CYP2C9-RxNorm_140587.json",
     "$[2].implications.CYP2C9",
     "11ca9f9fbe1200b105915f2b971522e405afe27a6d5785aeab48a1de44906cd5"),
    ("gene-enzyme-medicines", "TPMT",
     "an enzyme",
     "guideline:cpic-tpmt-alleles", "allele-TPMT.json",
     "$[0].findings",
     "6e6f9d81e160228aaa6b9030b6480d51316d765b5b153694e2bbf4817d13a64d"),
    ("gene-enzyme-medicines", "TPMT",
     "helps the body process some medicines",
     "cpic:tpmt-mercaptopurine", "recommendation-TPMT-RxNorm_103.json",
     "$[0].implications.TPMT",
     "1f19cc3289368f945513d7f850eb8829b7354f84ede9e3df06ccabb42b976147"),
    ("gene-enzyme-medicines", "TPMT",
     "helps the body process some medicines",
     "-", "gene-result-TPMT.json",
     "$[0].consultationtext",
     "cfe97ae97aa506d5b824a063a393424a1ecced57b3ed14c3dd51e4ebee9e7db1"),
    ("gene-transport-medicines", "SLCO1B1",
     "a protein that transports some medicines",
     "guideline:cpic-slco1b1-alleles", "allele-SLCO1B1.json",
     "$[1].findings",
     "35316103763b368bf07b01edd9fb05d0f26858ad2b3455afa67d7bb21daacbba"),
    ("gene-transport-medicines", "SLCO1B1",
     "a protein that transports some medicines",
     "guideline:cpic-slco1b1-alleles", "allele-SLCO1B1.json",
     "$[41].findings",
     "ab9e6f03b170ed6ac43bfe9220846dc8e9ac962218e5656b857fe720728eb971"),
    ("gene-medicine-effect", "DPYD",
     "influences what some medicines do in the body",
     "cpic:dpyd-fluorouracil", "recommendation-DPYD-RxNorm_4492.json",
     "$[3].implications.DPYD",
     "813d189d9d864dc515f1d7307c70c20cc4723d5691486eaf8254b684ef74a44e"),
    ("gene-medicine-effect", "DPYD",
     "influences what some medicines do in the body",
     "-", "gene-result-DPYD.json",
     "$[1].consultationtext",
     "55fac43c7048747abc9bcb3d6265bb4151ee024709c090f48e5888ecdb0c9137"),
    ("gene-medicine-effect", "NUDT15",
     "influences what some medicines do in the body: one contrast of the two places $[0] and $[1] of one "
     "file",
     "cpic:nudt15-mercaptopurine", "recommendation-NUDT15-RxNorm_103.json",
     "$[0]",
     "21fd6cccf6d92249086a704e7e64a51b4c49e1f42a3234a370766d1d63d702c4"),
    ("gene-medicine-effect", "NUDT15",
     "influences what some medicines do in the body: one contrast of the two places $[0] and $[1] of one "
     "file",
     "cpic:nudt15-mercaptopurine", "recommendation-NUDT15-RxNorm_103.json",
     "$[1]",
     "3d699098c0540508fac438927978e6eacbcd2afaf234511f98175b4ab477d50a"),
    ("gene-medicine-effect", "NUDT15",
     "influences what some medicines do in the body",
     "-", "gene-result-NUDT15.json",
     "$[2].consultationtext",
     "0dc19a8f669af175b613842a39c9630f391db0fe1ef66573b02e02eaacf673c3"),
    ("gene-medicine-effect", "ABCG2",
     "influences what some medicines do in the body",
     "guideline:cpic-abcg2-alleles", "allele-ABCG2.json",
     "$[1].findings",
     "de9f1a9d94badbe74ba0ec981e78e97a338c05dfd4b794eacf8fa86c5639ab88"),
    ("gene-medicine-effect", "ABCG2",
     "influences what some medicines do in the body",
     "cpic:abcg2-rosuvastatin", "recommendation-ABCG2-RxNorm_301542.json",
     "$[1].implications.ABCG2",
     "cfb45a72fdbd8f6fc4eee964cb8bb2602a997ade79bd14e04132348d6ca2ddcf"),
)
# v0.7.0 S3: the eight rows of the three texts, hashed by the trim rule of the T10 introduction (r462 F07)
V070S3_T10_ROWS = tuple(
    (text_id, owner, fact, "genereviews:" + book, name, place, passage)
    for text_id, owner, book, name, facts in (
        ("phenylalanine-buildup", "rs1801152", "NBK1504", "217-genereviews-NBK1504.pdf", (
            ("builds up in the blood", "text lines 358-359",
             "320386414a49b1ae2c6094f061bdb2f284203f5bb9a9a82fe8d9426ac15a4ba8"),
            ("inherited", "text line 72", "ffb81d3e26ad6d7fcce9bfc7db28b6c5bc09ce88e6b2c753b35a10c83dcb4f1d"),
            ("phenylalanine is an amino acid", "text line 541",
             "d62b0474bcbbfa56f716f1c19cfac95610b3675b7900f2bb2598e6fe048613b0"))),
        ("creatine-making", "rs80338737", "NBK3794", "209-genereviews-NBK3794.pdf", (
            ("a disorder of creatine synthesis", "text lines 12-13",
             "a96f095059233260b967e142960233f91d87e24ebbcfc155441e305092bed966"),
            ("inherited", "text lines 38-39", "999c8f0a74d3934345167f0aa4c402caa66fc36e95759e954fa10795330ac703"))),
        ("retina-degeneration", "rs62653012", "NBK549574", "208-genereviews-NBK549574.pdf", (
            ("degeneration of the retina", "text line 5",
             "274a74035b1ae6ed940db8f00f8cdbc820e7749844fa03680b820c3fbd3afce6"),
            ("inherited", "text lines 61-62", "484280c71218baec7542f46b45742362c3532219cacf95ff7a7563e1ec7409a3"),
            ("over time", "text lines 228-230",
             "f3cd8398af7978baa4f11540715590ef58e6eb96449cc966a927587e2e59ca12"))))
    for fact, place, passage in facts)
S2_T10_ROWS += V070S3_T10_ROWS
V070S3_T10_REVIEWER, V070S3_T10_OWNER = "snp-v070-S3-R-SPEC-r462", "D-texts, 2026-12-31"
V070S3_TEXT_IDS = ("phenylalanine-buildup", "creatine-making", "retina-degeneration")
S2_T10_HEADER = ["text id", "kind", "text (with slot)", "text sha256", "applies to", "source ids", "fact",
                 "support (source id or file, place)", "passage sha256", "source sha256", "retrieved (UTC date)",
                 "tier", "RD-32 reviewer", "owner approval"]
S2_T10_REVIEWER, S2_T10_OWNER = "snp-v060-S2-R-SPEC-r339", "E4, 2026-12-24"


def s2_entry_owners():
    """rsID -> (text id, label) of the single markers that own a text."""
    return {rsid: (text_id, label) for text_id, (kind, _t, _h, owners) in S2_TEXTS.items() if kind != "gene"
            for rsid, label in owners}


def s2_gene_owners():
    """gene -> text id."""
    return {gene: text_id for text_id, (kind, _t, _h, owners) in S2_TEXTS.items() if kind == "gene" for gene in owners}


def s2_explanation(owner):
    """The approved `explanation` field of one rsID or gene."""
    markers, genes = s2_entry_owners(), s2_gene_owners()
    return {"text_id": markers[owner][0] if owner in markers else genes[owner],
            "source_ids": list(S2_EXPLANATION_SOURCES[owner])}


def s2_expected_registry():
    return {text_id: {"kind": kind, "text": text,
                      "applies_to": [{"gene": o} if kind == "gene" else {"rsid": o[0], "label": o[1]} for o in owners]}
            for text_id, (kind, text, _hash, owners) in S2_TEXTS.items()}


def s2_expected_t10():
    """The rows of T10 as cells, in the order of the literals."""
    rows, markers = [], s2_entry_owners()
    for text_id, owner, fact, source_id, name, place, passage in S2_T10_ROWS:
        kind, text, text_hash, _owners = S2_TEXTS[text_id]
        digest, retrieved, tier = S2_TEXT_SOURCE_FILES[name]
        reviewer, approval = ((V070S3_T10_REVIEWER, V070S3_T10_OWNER) if text_id in V070S3_TEXT_IDS
                              else (S2_T10_REVIEWER, S2_T10_OWNER))
        rows.append(dict(zip(S2_T10_HEADER, (
            text_id, kind, "`%s`" % text, text_hash, owner if kind == "gene" else "%s %s" % (owner, markers[owner][1]),
            ";".join(S2_EXPLANATION_SOURCES[owner]), fact, "%s; %s; %s" % (source_id, name, place), passage, digest,
            retrieved, tier, reviewer, approval))))
    return rows


def s2_text_record_problems(registry, rows):
    """What differs between a text registry with its T10 rows (as cell mappings) and the approved literals."""
    problems = []
    if registry != s2_expected_registry():
        problems.append("registry")
    for text_id, row in registry.items():
        if text_id not in S2_TEXTS or hashlib.sha256(row["text"].encode("utf-8")).hexdigest() != S2_TEXTS[text_id][2]:
            problems.append("text hash of " + text_id)
    want = s2_expected_t10()

    def key(row):
        return tuple(row.get(column, "") for column in S2_T10_HEADER)
    if sorted(map(key, rows)) != sorted(map(key, want)):
        problems.append("rows")
    if any(not all(key(row)) for row in rows):
        problems.append("empty cell")
    shown, owned, typed, facts = set(), set(), set(), set()
    for row in rows:
        owner = row["applies to"].split(" ")[0]
        shown.add((row["text id"], owner))
        source_id = row["support (source id or file, place)"].split(";")[0]
        description = row["fact"]
        if owner == "NUDT15":
            # the two rows of the contrast say so in their fact cell; it is the fact of the gene-result row
            description = description.removesuffix(": one contrast of the two places $[0] and $[1] of one file")
        fact = (row["text id"], owner, description)
        facts.add(fact)
        if source_id != "-":
            typed.add(fact)
            if source_id not in row["source ids"].split(";"):
                problems.append("a support id outside the source ids of %s" % owner)
    for text_id, row in registry.items():
        owned.update((text_id, item.get("gene") or item.get("rsid")) for item in row["applies_to"])
    if shown != owned:
        problems.append("owners of T10 and registry")
    # a typed id stands behind every fact of every item; the extra support of a gene-result table never stands alone
    if facts - typed:
        problems.append("a fact without a typed id")
    return problems


# S2b (E6, E10): the explanation of each owner stands among the approved additions, beside the data fields of S2a
for _owner in sorted(s2_entry_owners()) + sorted(s2_gene_owners()):
    S2_ADDED_FIELDS.setdefault(_owner, {})["explanation"] = s2_explanation(_owner)


def _run_v060s2b(attempt):
    def registry_is_the_approved_one():
        import content
        # pin move v0.7.0 S3: three texts and three owners more
        _require("fourteen texts, twenty-one owners", len(S2_TEXTS) == 14
                 and len(s2_entry_owners()) == 14 and len(s2_gene_owners()) == 7)
        _require("the registry differs from the approved one: %r" % sorted(content.TEXTS),
                 content.TEXTS == s2_expected_registry())
        _require("the registry passes the form rules and bans", content.check_registry(content.TEXTS) == [])
        for text_id, (_kind, text, digest, _owners) in S2_TEXTS.items():
            _require("%s: the hash of E4" % text_id,
                     hashlib.sha256(content.TEXTS[text_id]["text"].encode("utf-8")).hexdigest() == digest
                     and hashlib.sha256(text.encode("utf-8")).hexdigest() == digest)
        return True
    attempt("V060S2.T-TEXT.registry_is_the_approved_one", registry_is_the_approved_one)

    def t10_holds_exactly_the_approved_rows():
        import content
        rows = _s2_table(S2_T10_HEADER)
        # pin move v0.7.0 S3: eight rows of the three new texts
        _require("T10 has %d rows, %d are approved" % (len(rows), len(S2_T10_ROWS)), len(rows) == len(S2_T10_ROWS) == 44)
        problems = s2_text_record_problems(content.TEXTS, rows)
        _require("T10 and the registry differ from the approved record: %r" % problems, not problems)
        _require("rs1799807 has no row", not any(r["applies to"].startswith("rs1799807") for r in rows))
        return True
    attempt("V060S2.T-TEXT.t10_holds_exactly_the_approved_rows", t10_holds_exactly_the_approved_rows)

    def record_check_refuses_each_change():
        registry, rows = s2_expected_registry(), s2_expected_t10()
        _require("the accepted twin: %r" % s2_text_record_problems(registry, rows),
                 s2_text_record_problems(registry, rows) == [])

        def extra_owner(reg, _rows):
            reg["iron-uptake"]["applies_to"].append({"rsid": "rs9000001", "label": "Invented condition"})

        def moved_owner(reg, _rows):
            reg["cf-organs"]["applies_to"], reg["iron-uptake"]["applies_to"] = \
                reg["iron-uptake"]["applies_to"], reg["cf-organs"]["applies_to"]

        def letter(reg, _rows):
            reg["cf-organs"]["text"] = reg["cf-organs"]["text"].replace("sweat", "sweet")

        def twelfth(reg, _rows):
            reg["invented-text"] = {"kind": "gene", "text": "<gene> is a gene.", "applies_to": [{"gene": "TESTG1"}]}

        def date(_reg, table):
            table[0]["retrieved (UTC date)"] = "2026-12-08"

        def tier(_reg, table):
            table[0]["tier"] = "P1"

        def blank_owner(_reg, table):
            table[0]["owner approval"] = ""

        def blank_reviewer(_reg, table):
            table[0]["RD-32 reviewer"] = ""

        def inherited_row(_reg, table):
            del table[1]

        def nudt15_row(_reg, table):
            del table[[i for i, r in enumerate(table) if r["support (source id or file, place)"].endswith("; $[1]")][0]]

        def added_row(_reg, table):
            table.append(dict(table[0], fact="an invented fact"))

        def other_id(_reg, table):
            table[0]["source ids"] = "pmid:990000001"
        for change in (extra_owner, moved_owner, letter, twelfth, date, tier, blank_owner, blank_reviewer,
                       inherited_row, nudt15_row, added_row, other_id):
            reg, table = copy.deepcopy(registry), copy.deepcopy(rows)
            change(reg, table)
            _require("%s is accepted" % change.__name__, s2_text_record_problems(reg, table) != [])
        # R350-1: a fact of its own on a row without a typed id is named as such, whatever else the item types; the
        # changed row differs from the literals too, so the problem is read by its name
        extras = [i for i, r in enumerate(rows) if r["support (source id or file, place)"].startswith("-;")]
        _require("three rows of extra support: %d" % len(extras), len(extras) == 3)
        for index in extras:
            table = copy.deepcopy(rows)
            table[index]["fact"] = "an invented separate fact"
            _require("%s: a fact with untyped support only is accepted" % table[index]["applies to"],
                     "a fact without a typed id" in s2_text_record_problems(registry, table))
        return True
    attempt("V060S2.T-TEXT.record_check_refuses_each_change", record_check_refuses_each_change)

    def the_list_names_the_approved_texts():
        import content
        approved = content.load_list()
        entries = {e["key"]["rsid"]: e for e in approved["entries"]}
        order = [v["rsid"] for v in read_panel()["variants"] if v["rsid"] in entries]
        # pin move v0.7.0 S3: fifteen entries, fourteen of them with a text
        _require("fifteen entries in panel order: %r" % list(entries),
                 [e["key"]["rsid"] for e in approved["entries"]] == order and len(order) == 15)
        _require("the seven genes", sorted(approved["genes"]) == sorted(s2_gene_owners()))
        got = {rsid: e["explanation"] for rsid, e in entries.items() if "explanation" in e}
        _require("fourteen entries hold the approved field",
                 got == {rsid: s2_explanation(rsid) for rsid in s2_entry_owners()})
        _require("rs1799807 is listed without a text", "rs1799807" in entries and "rs1799807" not in got)
        for rsid, (_text_id, label) in s2_entry_owners().items():
            _require("%s: the label is the listed one" % rsid, entries[rsid]["key"]["label"] == label)
        _require("each gene record holds its explanation only",
                 approved["genes"] == {gene: {"explanation": s2_explanation(gene)} for gene in s2_gene_owners()})
        return True
    attempt("V060S2.T-TEXT.the_list_names_the_approved_texts", the_list_names_the_approved_texts)

    def panel_holds_the_approved_explanations():
        panel = read_panel()
        got = {v["rsid"]: v["explanation"] for v in panel["variants"] if "explanation" in v}
        _require("the fourteen entry explanations: %r" % sorted(got),
                 got == {rsid: s2_explanation(rsid) for rsid in s2_entry_owners()})
        genes = {g: t["explanation"] for g, t in panel["pgx_genes"].items() if "explanation" in t}
        _require("the seven gene explanations: %r" % sorted(genes),
                 genes == {gene: s2_explanation(gene) for gene in s2_gene_owners()})
        return True
    attempt("V060S2.T-PANEL.panel_holds_the_approved_explanations", panel_holds_the_approved_explanations)


def run(check):
    def attempt(name, fn):
        try:
            result = fn()
        except Exception as exc:  # noqa: BLE001
            print(f"  detail {name}: {type(exc).__name__}: {exc}")
            check(name, False)
            return
        if not result:
            print(f"  detail {name}: gate returned false")
        check(name, bool(result))

    _run_r58_char(attempt)
    _run_r58(attempt)

    _run_characterization(attempt)
    _run_invariants(attempt)
    _run_clinvar(attempt)
    _run_inheritance(attempt)
    _run_replication(attempt)
    _run_doc_helpers(attempt)
    _run_doc(attempt)
    _run_fix_round(attempt)
    _run_r47(attempt)
    _run_r50(attempt)
    _run_real(attempt)
    _run_1b_b_char(attempt)
    _run_1b_b(attempt)
    _run_v030_s1(attempt)
    _run_v030_s2(attempt)
    _run_v030_s3(attempt)
    _run_v030_s3_fix(attempt)
    _run_v030_s3_fix2(attempt)
    _run_1b_b_syn(attempt)
    _run_1b_b_r55(attempt)
    _run_r61(attempt)
    _run_r64(attempt)
    _run_r65(attempt)
    _run_r67_identity(attempt)
    _run_r67_report_safety(attempt)
    _run_disease(attempt)
    _run_disease_fix(attempt)
    _run_disease_s2(attempt)
    _run_s2_pairs(attempt)
    _run_r211_f3(attempt)
    _run_s3b8_codes(attempt)
    _run_s3b8_typed_ids_and_tables(attempt)
    _run_s3b8_doc_records(attempt)
    _run_s3b9_build(attempt)
    _run_s3b9_staged(attempt)
    _run_s3b9_r1(attempt)
    _run_s3b9_curation(attempt)
    _run_s3b9_e2e(attempt)
    _run_s3b10_staged(attempt)
    _run_s3b10_curation(attempt)
    _run_s3b10_e2e(attempt)
    _run_r239_fix(attempt)
    _run_r240_merge(attempt)
    _run_r240_curation(attempt)
    _run_r240_records(attempt)
    _run_r240_strand(attempt)
    _run_r240_hbb(attempt)
    _run_r241_cftr(attempt)
    _run_r255_char(attempt)
    _run_r255_bound(attempt)
    _run_r255_merge(attempt)
    _run_v060s2(attempt)
    _run_v060s2b(attempt)
    _run_r255_retired(attempt)
    _run_r255_superset(attempt)
    _run_r255_adja(attempt)
    for name, fn in R256R_GATES:
        attempt(name, fn)
    for name, fn in V070S2_GATES:
        attempt(name, fn)
    for name, fn in V070S3_GATES:
        attempt(name, fn)


# r224 item 2 (survey S-6): the T7 and T8 tables of PGX-22 and the typed-id grammars outside the T1 cell.
T7_HEADER = ["gene", "rsID", "allele name", "effect allele (fwd, GRCh37)", "strand reconciliation", "function term",
             "phenotype contribution", "actionable drugs", "source id", "license confirmed", "retrieved",
             "source allele name", "source alleles"]
T8_HEADER = ["gene", "alleles", "term", "source id"]
# The documented grammar (after the prefix) of each typed id that is not a T1 sources cell id, by prefix.
S3B8_TYPED_GRAMMARS = {
    "guideline": r"[a-z][a-z0-9-]{2,60}",
    "cpic": r"[a-z0-9]+-[a-z][a-z-]*",
    "pharmgkb": r"[A-Za-z0-9]+",
    "refseq": r"[A-Z]{2}_[0-9]{6,9}\.[0-9]{1,3}:[1-9][0-9]*-[1-9][0-9]*",
    "doc": r"[a-z0-9][a-z0-9-]{1,60}",
}


def t7_rows(text):
    return find_table(parse_tables(text), T7_HEADER)["rows"]


def t8_rows(text):
    return find_table(parse_tables(text), T8_HEADER)["rows"]


def _run_s3b8_typed_ids_and_tables(attempt):
    """BUILD r224 item 2: the Typed ids section documents guideline:, cpic:, pharmgkb:, refseq: and doc: with the grammar
    of the code; the T7 and T8 sections exist with the PGX-22 columns; RC-1.2 no longer calls `doc:` new."""
    def typed_ids_documented_with_code_grammar():
        body = section_body(read_doc(), "Typed ids")
        for prefix, grammar in S3B8_TYPED_GRAMMARS.items():
            _require("the Typed ids section lists `%s:`" % prefix, ("`%s:" % prefix) in body)
            _require("the Typed ids section gives the %s grammar `%s`" % (prefix, grammar), ("`%s`" % grammar) in body)
        evidence = importlib.import_module("evidence")
        _require("the refseq grammar is the one of tools/evidence.py",
                 evidence._WINDOW_ID_RE.pattern == "refseq:([A-Z]{2}_[0-9]{6,9}\\.[0-9]{1,3}):([1-9][0-9]*)-([1-9][0-9]*)")
        _require("the T6 grammars are the documented ones",
                 _T6_ID_RES["guideline"] == "guideline:" + S3B8_TYPED_GRAMMARS["guideline"]
                 and _T6_ID_RES["cpic"] == "cpic:" + S3B8_TYPED_GRAMMARS["cpic"]
                 and _T6_ID_RES["pharmgkb"] == "pharmgkb:" + S3B8_TYPED_GRAMMARS["pharmgkb"])
        _require("the doc grammar is the code grammar", _TYPED_RES["doc"] == S3B8_TYPED_GRAMMARS["doc"])
        _require("the guideline grammar is the code grammar", _TYPED_RES["guideline"] == S3B8_TYPED_GRAMMARS["guideline"])
        for sentence in ("1-based", "inclusive", "the end is not before the start"):
            _require("the refseq entry says %r" % sentence, sentence in body)
        return True
    attempt("S3B8.typed_ids_documented_with_code_grammar", typed_ids_documented_with_code_grammar)

    def t7_t8_sections_and_columns():
        text = read_doc()
        titles = [t for _l, t, _b in sections(text)]
        for title in ("T7 Allele definition table", "T8 Diplotype table"):
            _require("heading %r under Tables" % title, title in titles and titles.index(title) > titles.index("Tables"))
        _require("T7 follows T6 and T8 follows T7", titles.index("T6 Evidence rows table")
                 < titles.index("T7 Allele definition table") < titles.index("T8 Diplotype table"))
        # pin move r232 item C: the curation fills T7 and T8 (checked against the staged file by the S3B9C gates)
        _require("the T7 table has the fixed header", len(t7_rows(text)) > 0)
        _require("the T8 table has the fixed header", len(t8_rows(text)) > 0)
        pgx22 = ("gene", "rsID", "allele name", "effect allele (fwd, GRCh37)", "strand reconciliation", "function term",
                 "phenotype contribution", "actionable drugs", "source id", "retrieved")
        _require("every PGX-22 T7 column is in the header", all(c in T7_HEADER for c in pgx22))
        _require("the T7 header gains the source columns", T7_HEADER[-2:] == ["source allele name", "source alleles"])
        t7 = section_body(text, "T7 Allele definition table")
        for word in ("source allele name", "source alleles", "marker label", "license confirmed"):
            _require("the T7 section explains %r" % word, word in t7)
        _require("the T8 section names the closed phenotype vocabulary", "PGX-10" in section_body(text, "T8 Diplotype table"))
        for bad in (T7_HEADER[:-1], T7_HEADER[::-1], T8_HEADER + ["x"]):
            _require("a changed header is not the table", len(parse_tables("| " + " | ".join(bad) + " |\n|" + "---|" * len(bad) + "\n")) == 1
                     and bad not in (T7_HEADER, T8_HEADER))
        return True
    attempt("S3B8.t7_t8_sections_have_the_pgx22_columns", t7_t8_sections_and_columns)

    def rc12_doc_is_not_new():
        with open(RC_DOC_PATH, encoding="utf-8") as fh:
            text = fh.read()
        i = text.index("**RC-1.2 New behavior.**")
        para = text[i:text.index("The thresholds are proposals", i)]
        _require("RC-1.2 no longer calls `doc:` a new type", "is a new type" not in para)
        _require("RC-1.2 says `doc:` is an existing typed id of docs/panel-curation.md",
                 "(amended: r224-C-5)" in para and "existing typed id" in para and "Typed ids" in para)
        return True
    attempt("S3B8.rc12_doc_is_an_existing_typed_id", rc12_doc_is_not_new)

    def typed_id_namespaces_match_their_validators():
        """r228-I: the text names which prefixes each table accepts, as the validators do."""
        body = " ".join(section_body(read_doc(), "Typed ids").split())
        _require("the amendment is marked", "(amended: r228-I)" in body)
        _require("T6 uses guideline:, cpic: and pharmgkb: by source kind",
                 "T6 uses guideline:, cpic: and pharmgkb: by source kind" in body)
        _require("T7 and T8 use guideline: for the gene allele-definition source",
                 "T7 and T8 use guideline: for the gene allele-definition source" in body)
        _require("the pack stores refseq: windows for RC-5", "The pack stores refseq: reference windows for RC-5" in body)
        _require("the broad acceptance claim is gone", "They are accepted in tables T6, T7 and T8 and in the pack" not in body)
        return True
    attempt("S3B8.typed_id_text_names_the_prefixes_each_table_accepts", typed_id_namespaces_match_their_validators)


# r224 item 3 (D-A, RC-1 (B)): the document records table and the checker that a `doc:` source is a recorded one.
DOC_RECORDS_HEADER = ["doc id", "title", "url", "retrieved (UTC date)", "pack file", "pack row", "pack file sha256",
                      "saved page sha256", "scope the record states", "review step"]
DOC_VENDOR_ID = "doc:vendor-raw-data-strand"
DOC_VENDOR_QUERIES_SHA256 = "ee95eb493e0140780ca9ea5620ca754c049b6c4e0d1db749b12c478fa15b4953"
DOC_VENDOR_PAGE_SHA256 = "d84047776a81615a4d23a0007f72a0191a91bd5592096920738bdc951a4203a7"
_HEX64 = re.compile(r"[0-9a-f]{64}")


def doc_record_rows(text):
    return find_table(parse_tables(text), DOC_RECORDS_HEADER)["rows"]


def check_doc_records(t1_rows, resolutions, records):
    """Every record is well formed and unique, and every `doc:` source a T1 row (any decision state, r228-E) or a strand
    resolution cites is a recorded one (RC-1.2 (B): the checker verifies presence and form; REVIEW reads the located sentences)."""
    errors, ids = [], []
    for r in records:
        did = r.get("doc id")
        ids.append(did)
        if not (isinstance(did, str) and did.startswith("doc:") and typed_id_ok(did)):
            errors.append(f"doc-record-id: {did!r}")
        if not re.fullmatch(r"https://[^\s|]+", r.get("url") or ""):
            errors.append(f"doc-record-url: {did} {r.get('url')!r}")
        if not date_ok(r.get("retrieved (UTC date)")):
            errors.append(f"doc-record-date: {did} {r.get('retrieved (UTC date)')!r}")
        pack = r.get("pack file") or ""
        if not (re.fullmatch(r"evidence/[A-Za-z0-9._/-]+", pack) and ".." not in pack):
            errors.append(f"doc-record-pack-file: {did} {pack!r}")
        for col in ("pack file sha256", "saved page sha256"):
            if not _HEX64.fullmatch(r.get(col) or ""):
                errors.append(f"doc-record-hash: {did} {col} {r.get(col)!r}")
        for col in ("title", "pack row", "scope the record states", "review step"):
            if (r.get(col) or "-") == "-":
                errors.append(f"doc-record-empty: {did} {col}")
        if "saved page hash" not in (r.get("review step") or "") or "located sentences" not in (r.get("review step") or ""):
            errors.append(f"doc-record-review-step: {did} does not name the saved page hash and the located sentences")
    errors += [f"doc-record-duplicate: {i}" for i in sorted({i for i in ids if ids.count(i) > 1}, key=str)]
    cited = [(row.get("rsID"), i) for row in resolutions for i in split_ids(row.get("data-side source"))
             if i.startswith("doc:")]
    cited += [(row.get("rsID"), i) for row in t1_rows
              for i in split_ids(row.get("sources (typed ids)")) if i.startswith("doc:")]
    errors += [f"doc-record-missing: {rs} cites {i}, which has no record" for rs, i in cited if i not in ids]
    return errors


def _run_s3b8_doc_records(attempt):
    """BUILD r224 item 3: the vendor forward-strand record and the recorded-source check."""
    good = {"doc id": DOC_VENDOR_ID, "title": "A vendor page", "url": "https://example.org/a-page",
            "retrieved (UTC date)": "2026-12-07", "pack file": "evidence/v0.5.0-supp2/queries.tsv",
            "pack row": "row of the source", "pack file sha256": "a" * 64, "saved page sha256": "b" * 64,
            "scope the record states": "forward strand, build GRCh37",
            "review step": "the reviewer compares the saved page hash and reads the located sentences"}
    cite = {"rsID": "rs9300010", "decision": "included", "sources (typed ids)": "dbsnp:rs9300010;" + DOC_VENDOR_ID}
    res = {"rsID": "rs9300010", "data-side source": DOC_VENDOR_ID}

    def real_record():
        text = read_doc()
        rows = doc_record_rows(text)
        _require("exactly one record, the vendor strand statement", [r["doc id"] for r in rows] == [DOC_VENDOR_ID])
        r = rows[0]
        _require("the queries file hash", r["pack file sha256"] == DOC_VENDOR_QUERIES_SHA256)
        _require("the saved page hash", r["saved page sha256"] == DOC_VENDOR_PAGE_SHA256)
        _require("the pack file", r["pack file"] == "evidence/v0.5.0-supp2/array-manifest-search-queries.tsv")
        _require("the pack row", "found-forward-strand-statement" in r["pack row"])
        _require("the scope names strand, build and what the page does not state",
                 all(w in r["scope the record states"] for w in ("forward strand", "GRCh37", "no chip version",
                                                                   "no date", "no exception list")))
        _clean(check_doc_records(doc_tables(text)["T1"], strand_resolution_rows(text), rows), "the real document")
        body = section_body(text, "Typed ids")
        _require("the Typed ids section says a doc: id names a record of the Document records table",
                 "must name a record in the Document records table" in body and "located sentences" in body)
        return True
    attempt("S3B8.doc_record_vendor_statement", real_record)

    def checker_synthetic():
        _clean(check_doc_records([cite], [res], [good]), "a recorded doc: source")
        _clean(check_doc_records([], [], []), "no record and no doc: citation")
        _clean(check_doc_records([dict(cite, **{"sources (typed ids)": "dbsnp:rs9300010;manifest:m"})],
                                 [dict(res, **{"data-side source": "manifest:m"})], []), "manifest: is not affected")
        _has(check_doc_records([cite], [res], []), "doc-record-missing", "a doc: source with no record")
        _has(check_doc_records([], [res], []), "doc-record-missing", "a resolution with no record")
        for decision in ("included", "reserve", "excluded", "deferred"):
            _has(check_doc_records([dict(cite, decision=decision)], [], []), "doc-record-missing",
                 f"a {decision} row with an unrecorded document")
        _has(check_doc_records([cite], [res], [dict(good, **{"doc id": "doc:other-doc"})]), "doc-record-missing", "other id")
        for col, bad, code in (("pack file sha256", "a" * 63, "doc-record-hash"), ("saved page sha256", "B" * 64, "doc-record-hash"),
                               ("url", "http://example.org/p", "doc-record-url"), ("retrieved (UTC date)", "2026-13-01", "doc-record-date"),
                               ("pack file", "evidence/../x", "doc-record-pack-file"), ("pack file", "/abs/x", "doc-record-pack-file"),
                               ("doc id", "manifest:abc", "doc-record-id"), ("doc id", "doc:A", "doc-record-id"),
                               ("title", "-", "doc-record-empty"), ("review step", "read it", "doc-record-review-step")):
            _has(check_doc_records([], [], [dict(good, **{col: bad})]), code, f"{col}={bad!r}")
        _has(check_doc_records([], [], [good, dict(good)]), "doc-record-duplicate", "a repeated id")
        return True
    attempt("S3B8.doc_record_checker", checker_synthetic)

    def t9_states_what_the_record_supports():
        """r228-H and r228-L: T9 says what the vendor record supports, leaves the every-probe judgment to review, and
        summarizes the page without quoting it."""
        text = read_doc()
        body = " ".join(section_body(text, "T9 Document records table").split())
        prose = body[:body.index("| doc id |")]
        _require("the prose no longer says the record settles condition B", "settles" not in prose)
        _require("the amendment is marked", "(amended: r228-H)" in prose)
        _require("the record supplies the vendor statement for RC-1 (B)",
                 "This record supplies the vendor statement for RC-1 (B)." in prose)
        _require("review must establish the every-probe scope",
                 "Review must establish that the statement applies to every probe in the array version used for a resolved row." in prose)
        scope = doc_record_rows(text)[0]["scope the record states"]
        _require("the scope holds no quotation: %r" % scope, '"' not in scope and "\u201c" not in scope)
        _require("the scope says the page does not establish every probe", "does not establish coverage of every probe" in scope)
        _require("the scope keeps the strand, build and the three gaps", all(
            w in scope for w in ("forward strand", "GRCh37", "no chip version", "no date", "no exception list")))
        return True
    attempt("S3B8.doc_record_scope_is_a_summary_and_review_keeps_the_judgment", t9_states_what_the_record_supports)


# =============================================================================
# v0.5.0 S3 BUILD #9 (build r230) item 1: the curated PGx tables file and its build flag (`--pgx-tables`). The release
# build reads one table per gene (topic id, copy-number flag, CPIC pairs, T7 and T8 rows, verified carrier functions),
# refuses a malformed or unmatched table, and emits the panel's `pgx_genes` map that stage2/annotate.py reads.
# =============================================================================
S3B9_SRC = "guideline:cpic-tpmt-alleles"


def _s3b9_t7(rsid, name, letter="T", drugs="zetadrug", **over):
    row = {"gene": "TPMT", "rsid": rsid, "allele_name": name, "effect_allele": letter,
           "strand_reconciliation": "orientation:same;dbsnp:%s;%s" % (rsid, S3B9_SRC), "function_term": "No function",
           "phenotype_contribution": "No function", "actionable_drugs": drugs, "source_id": S3B9_SRC,
           "license_confirmed": "yes", "retrieved": "2026-12-07", "source_allele_name": "-", "source_alleles": "-"}
    row.update(over)
    return row


def _s3b9_world():
    """Invented markers of a registered gene (TPMT) and one invented drug, registered for the block."""
    entries = [{"rsid": rs, "gene": "TPMT", "condition": "TPMT pharmacogenomics", "category": "pgx",
                "result_type": "pgx_gene", "effect_allele": "T", "assayability": "snp", "strand": "forward"}
               for rs in ("rs9300101", "rs9300102")]
    table = {"topic_id": "example-pgx-topic", "copy_number": False,
             "pairs": [{"drug": "zetadrug", "level": "A", "source_id": "cpic:tpmt-zetadrug"}],
             "t7": [_s3b9_t7("rs9300101", "*2"), _s3b9_t7("rs9300102", "*3")],
             "t8": [{"gene": "TPMT", "alleles": ["*2"], "term": "intermediate metabolizer", "source_id": S3B9_SRC}],
             # pin move r255 item 6: a haplotype gene states its superset map (the invented table had no key)
             "allele_functions": {}, "superset_alleles": {}}
    dbsnp = {rs: {"chromosome": "6", "position": int(rs[2:]), "reference_allele": "C", "alternate_alleles": ["T"],
                  "alternate_allele": "T"} for rs in ("rs9300101", "rs9300102")}
    return {"variants": entries, "panel_version": "0.4.0"}, {"genes": {"TPMT": table}}, dbsnp


class _s3b9_registry:
    def __enter__(self):
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        self.p = importlib.import_module("prompts")
        self.saved = [(r, dict(r)) for r in (self.p.TOPICS, self.p.DRUGS, self.p.CPIC_PAIRS)]
        self.p.TOPICS["example-pgx-topic"] = {"kind": "drug", "phrase": "an example medicine topic"}
        self.p.DRUGS["zetadrug"] = {"display_name": "zeta medicine"}
        self.p.CPIC_PAIRS["cpic:tpmt-zetadrug"] = {"gene": "TPMT", "drug": "zetadrug", "level": "A"}
        # r239 item 2 (F1): the invented alleles' actionable recommendation, registered like the invented pair
        # r240 item 3: and the gene its invented drug topic belongs to
        topic_genes = getattr(self.p, "DRUG_TOPIC_GENES", None)
        if topic_genes is not None:
            self.saved.append((topic_genes, dict(topic_genes)))
            topic_genes["example-pgx-topic"] = "TPMT"
        actionable = getattr(self.p, "PGX_ACTIONABLE", None)
        if actionable is not None:
            self.saved.append((actionable, dict(actionable)))
            actionable.update({("TPMT", "rs9300101", "*2"): ("zetadrug",), ("TPMT", "rs9300102", "*3"): ("zetadrug",)})
        return self

    def __exit__(self, *exc):
        for reg, saved in self.saved:
            reg.clear()
            reg.update(saved)
        return False


def _s3b9_build(targets, pgx, dbsnp, pgx_given=True):
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    build_panel = importlib.import_module("build_panel")
    with _s3b9_registry():
        if pgx_given:
            return build_panel.build(targets, sources=[], dbsnp=dbsnp, pgx=pgx)
        return build_panel.build(targets, sources=[], dbsnp=dbsnp)


def _s3b9_refused(targets, pgx, dbsnp, words, pgx_given=True):
    try:
        _s3b9_build(targets, pgx, dbsnp, pgx_given)
    except ValueError as exc:
        _require("the refusal names %r: %s" % (words, exc), words in str(exc))
        return True
    raise AssertionError("the build accepted a table it must refuse (%s)" % words)


def _run_s3b9_build(attempt):
    def accepts_and_emits_the_map():
        targets, pgx, dbsnp = _s3b9_world()
        panel = _s3b9_build(targets, pgx, dbsnp)
        _require("the panel carries the pgx_genes map of the tables file", panel.get("pgx_genes") == pgx["genes"])
        _require("a pgx_gene entry carries no ClinVar block and association none",
                 all(v["clinvar"] is None and v["association"] == "none" for v in panel["variants"]))
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        build_panel = importlib.import_module("build_panel")
        record = {"significance": "drug response", "review_stars": 0, "review_status_text": "no assertion criteria provided",
                  "source_version": "example", "phenotype": "TPMT pharmacogenomics"}
        with _s3b9_registry():
            withcv = build_panel.build(targets, sources=[], dbsnp=dbsnp, pgx=pgx, clinvar={"rs9300101": record})
        _require("a ClinVar record of a pgx_gene marker is not attached",
                 all(v["clinvar"] is None for v in withcv["variants"]))
        plain = {"variants": [], "panel_version": "0.4.0"}
        _require("a build without the flag and without a pgx entry has no pgx_genes key",
                 "pgx_genes" not in _s3b9_build(plain, None, {}, pgx_given=False))
        return True
    attempt("S3B9.build_emits_the_pgx_genes_map", accepts_and_emits_the_map)

    def refusals():
        def w():
            return _s3b9_world()
        targets, pgx, dbsnp = w()
        pgx["genes"]["NUDT15"] = dict(pgx["genes"]["TPMT"])
        _s3b9_refused(targets, pgx, dbsnp, "has no pgx_gene entry")
        targets, pgx, dbsnp = w()
        del pgx["genes"]["TPMT"]
        _s3b9_refused(targets, pgx, dbsnp, "has no table")
        targets, pgx, dbsnp = w()
        pgx["genes"]["TPMT"]["t7"][0]["license_confirmed"] = "no"
        _s3b9_refused(targets, pgx, dbsnp, "t7-license-unconfirmed")
        targets, pgx, dbsnp = w()
        pgx["genes"]["TPMT"]["t7"][0]["strand_reconciliation"] = "orientation:sideways;dbsnp:rs9300101;" + S3B9_SRC
        _s3b9_refused(targets, pgx, dbsnp, "t7-reconciliation-orientation")
        targets, pgx, dbsnp = w()
        pgx["genes"]["TPMT"]["t7"][0]["effect_allele"] = "G"
        _s3b9_refused(targets, pgx, dbsnp, "effect allele")
        targets, pgx, dbsnp = w()
        pgx["genes"]["TPMT"]["t7"][0]["actionable_drugs"] = "unlisteddrug"
        _s3b9_refused(targets, pgx, dbsnp, "not a registered drug")
        targets, pgx, dbsnp = w()
        pgx["genes"]["TPMT"]["t8"][0]["term"] = "normal metabolizer"
        _s3b9_refused(targets, pgx, dbsnp, "t8-term-vocabulary")
        targets, pgx, dbsnp = w()
        pgx["genes"]["TPMT"]["pairs"][0]["level"] = "C"
        _s3b9_refused(targets, pgx, dbsnp, "registered CPIC level A or B pair")
        targets, pgx, dbsnp = w()
        pgx["genes"]["TPMT"]["pairs"][0]["source_id"] = "cpic:tpmt-otherdrug"
        _s3b9_refused(targets, pgx, dbsnp, "registered CPIC level A or B pair")
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        p = importlib.import_module("prompts")
        for registered, table_level in (("C", "C"), ("A", "B")):
            # each of the two pair conditions refuses on its own: the CPIC bar (a registered level C pair) and the
            # registry row (a level that differs from the registered one)
            targets, pgx, dbsnp = w()
            pgx["genes"]["TPMT"]["pairs"][0]["level"] = table_level
            with _s3b9_registry():
                p.CPIC_PAIRS["cpic:tpmt-zetadrug"] = {"gene": "TPMT", "drug": "zetadrug", "level": registered}
                build_panel = importlib.import_module("build_panel")
                try:
                    build_panel.build(targets, sources=[], dbsnp=dbsnp, pgx=pgx)
                    refused = False
                except ValueError as exc:
                    refused = "registered CPIC level A or B pair" in str(exc)
            _require("a pair at table level %s registered at %s is refused" % (table_level, registered), refused)
        targets, pgx, dbsnp = w()
        pgx["genes"]["TPMT"]["copy_number"] = True
        _s3b9_refused(targets, pgx, dbsnp, "copy-number")
        targets, pgx, dbsnp = w()
        targets["variants"].pop()
        _s3b9_refused(targets, pgx, dbsnp, "T7 defining markers")
        targets, pgx, dbsnp = w()
        pgx["genes"]["TPMT"]["topic_id"] = "no-such-topic"
        _s3b9_refused(targets, pgx, dbsnp, "registered drug topic")
        return True
    attempt("S3B9.build_refuses_malformed_or_unmatched_tables", refusals)

    def single_gene_rules():
        """A single-class gene never carries a T8 row (PGX-13: never a phenotype term), and a registered shared marker
        accepts only its label (PGX-5, r228-C)."""
        targets, pgx, dbsnp = _s3b9_world()
        for e in targets["variants"]:
            e["gene"], e["condition"] = "DPYD", "DPYD pharmacogenomics"
        rows = json.loads(json.dumps(pgx["genes"].pop("TPMT")).replace("TPMT", "DPYD").replace("tpmt", "dpyd"))
        pgx["genes"]["DPYD"] = rows
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        p = importlib.import_module("prompts")
        saved = dict(p.CPIC_PAIRS)
        try:
            p.CPIC_PAIRS["cpic:dpyd-zetadrug"] = {"gene": "DPYD", "drug": "zetadrug", "level": "A"}
            _s3b9_refused(targets, pgx, dbsnp, "single-marker gene has no T8 row")
            rows["t8"] = []
            panel = _s3b9_build(targets, pgx, dbsnp)
            _require("a single gene without T8 rows builds", panel["pgx_genes"]["DPYD"]["t8"] == [])
        finally:
            p.CPIC_PAIRS.clear()
            p.CPIC_PAIRS.update(saved)
        # a label marker named by a star name
        targets, pgx, dbsnp = _s3b9_world()
        targets["variants"] = [dict(targets["variants"][0], rsid="rs4149056", gene="SLCO1B1",
                                    condition="SLCO1B1 pharmacogenomics", effect_allele="C")]
        dbsnp = {"rs4149056": {"chromosome": "12", "position": 21331549, "reference_allele": "T",
                               "alternate_alleles": ["A", "C"], "alternate_allele": "C"}}
        row = json.loads(json.dumps(_s3b9_t7("rs4149056", "*5", "C")).replace("TPMT", "SLCO1B1").replace("tpmt", "slco1b1"))
        pgx = {"genes": {"SLCO1B1": {"topic_id": "example-pgx-topic", "copy_number": False, "pairs": [], "t7": [row],
                                     "t8": [], "allele_functions": {}}}}
        _s3b9_refused(targets, pgx, dbsnp, "t7-allele-name")
        return True
    attempt("S3B9.build_single_gene_and_label_rules", single_gene_rules)

    def cli_flag():
        """The CLI reads the tables as the `pgx` block of the curated evidence file (no new flag: the build-panel flag
        table of docs/reference-data.md is unchanged)."""
        targets, pgx, dbsnp = _s3b9_world()
        directory = tempfile.mkdtemp(prefix="s3b9-build-")
        try:
            paths = {}
            for name, obj in (("targets.json", targets), ("bare.json", {"entries": []}),
                              ("with-pgx.json", {"entries": [], "pgx": dict(pgx, release="example-release")})):
                paths[name] = os.path.join(directory, name)
                with open(paths[name], "w", encoding="utf-8") as fh:
                    json.dump(obj, fh)
            with open(os.path.join(directory, "dbsnp.tsv"), "w", encoding="utf-8") as fh:
                fh.write("rsid\tchromosome\tposition\treference_allele\talternate_allele\talternate_alleles\n")
                for rs, rec in sorted(dbsnp.items()):
                    fh.write("%s\t6\t%d\tC\tT\tT\n" % (rs, rec["position"]))
            out = os.path.join(directory, "panel.json")
            base = [sys.executable, "-B", os.path.join(ROOT, "tools", "build_panel.py"), "--targets",
                    paths["targets.json"], "--cache", directory, "-o", out]
            for extra in ([], ["--curated-evidence", paths["bare.json"]]):
                proc = subprocess.run(base + extra, cwd=ROOT, capture_output=True, text=True)
                _require("without the pgx block the build refuses with exit 1 and writes nothing: %r" % proc.stderr[-200:],
                         proc.returncode == 1 and not os.path.exists(out) and "pgx block" in proc.stderr)
            proc = subprocess.run(base + ["--curated-evidence", paths["with-pgx.json"]], cwd=ROOT, capture_output=True,
                                  text=True)
            # the invented topic and pair are not registered in a fresh process, so the CLI refuses them: the block is
            # read and its tables are checked against the shipped registries
            _require("the CLI reads the block and checks it against the registries: %r" % proc.stderr[-200:],
                     proc.returncode == 1 and not os.path.exists(out) and "topic" in proc.stderr)
        finally:
            shutil.rmtree(directory)
        return True
    attempt("S3B9.build_cli_flag", cli_flag)


# =============================================================================
# v0.5.0 S3 BUILD #9 resume (build r231) item 1, owner ruling D1: the curated PGx data is STAGED in
# data/targets.release-pgx.json, which the shipped build does not read (DP-33: no new-type finding in a shipped panel
# until the S4 filter lands). `merge_staged_pgx` in tools/build_panel.py is the one S4 merge: the staged pgx_gene
# entries are appended to the release targets and the staged tables become the `pgx` block of the curated evidence file.
# =============================================================================
STAGED_PGX_REL = "data/targets.release-pgx.json"


def _s3b9_staged_world():
    targets, pgx, dbsnp = _s3b9_world()
    staged = {"note": "an example staged file", "variants": targets["variants"],
              "pgx": dict(pgx, release="example-release"), "build_inputs": {}, "provenance": {}}
    shipped = {"variants": [{"rsid": "rs9300001", "gene": "EXAMPLE1", "condition": "Example condition one",
                             "category": "trait", "result_type": "trait", "effect_allele": "A",
                             "assayability": "snp", "strand": "forward"}], "panel_version": "0.4.0"}
    return shipped, {"entries": [], "panel_version": "0.4.0"}, staged, dbsnp


def _s3b9_merge():
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    fn = getattr(importlib.import_module("build_panel"), "merge_staged_pgx", None)
    _require("tools/build_panel.py has merge_staged_pgx (the S4 merge of the staged PGx file)", fn is not None)
    return fn


def _run_s3b9_staged(attempt):
    def merges_without_changing_inputs():
        merge = _s3b9_merge()
        shipped, evidence_file, staged, dbsnp = _s3b9_staged_world()
        before = json.dumps([shipped, evidence_file, staged], sort_keys=True)
        with _s3b9_registry():
            targets, merged_evidence = merge(shipped, evidence_file, staged)
        _require("the merge leaves its inputs unchanged", json.dumps([shipped, evidence_file, staged], sort_keys=True) == before)
        _require("the shipped entries come first and unchanged, the staged entries follow in order",
                 targets["variants"] == shipped["variants"] + staged["variants"])
        _require("the other targets keys are kept", targets["panel_version"] == "0.4.0")
        _require("the staged tables become the pgx block of the evidence file",
                 merged_evidence["pgx"] == staged["pgx"] and merged_evidence["entries"] == [])
        targets["variants"] = targets["variants"][1:]
        panel = _s3b9_build(targets, merged_evidence["pgx"], dbsnp)
        _require("the merged block builds the pgx_genes map", panel["pgx_genes"] == staged["pgx"]["genes"])
        return True
    attempt("S3B9D1.merge_staged_pgx_appends_entries_and_tables", merges_without_changing_inputs)

    def refusals():
        merge = _s3b9_merge()
        cases = []
        shipped, ev, staged, _ = _s3b9_staged_world()
        staged["variants"][0] = dict(staged["variants"][0], result_type="trait", category="trait")
        cases.append(("a staged entry that is not a pgx_gene entry", shipped, ev, staged,
                      "is not a pgx_gene entry of category pgx"))
        shipped, ev, staged, _ = _s3b9_staged_world()
        staged["variants"][0] = dict(staged["variants"][0], category="trait")
        cases.append(("a staged pgx_gene entry of another category", shipped, ev, staged,
                      "is not a pgx_gene entry of category pgx"))
        shipped, ev, staged, _ = _s3b9_staged_world()
        shipped["variants"].append(dict(staged["variants"][0]))
        cases.append(("a staged rsID already in the targets", shipped, ev, staged, "already"))
        shipped, ev, staged, _ = _s3b9_staged_world()
        ev["pgx"] = staged["pgx"]
        cases.append(("an evidence file that already has a pgx block", shipped, ev, staged, "already has a pgx block"))
        shipped, ev, staged, _ = _s3b9_staged_world()
        del staged["pgx"]
        cases.append(("a staged file without tables", shipped, ev, staged, "pgx"))
        shipped, ev, staged, _ = _s3b9_staged_world()
        staged["variants"] = []
        cases.append(("a staged file without entries", shipped, ev, staged, "entries"))
        shipped, ev, staged, _ = _s3b9_staged_world()
        staged["extra"] = 1
        cases.append(("an unknown top-level key", shipped, ev, staged, "extra"))
        shipped, ev, staged, _ = _s3b9_staged_world()
        staged["pgx"]["genes"]["TPMT"]["t7"][0]["effect_allele"] = "G"
        cases.append(("a staged table that fails the build checks", shipped, ev, staged, "effect allele"))
        for why, s, e, st, words in cases:
            try:
                with _s3b9_registry():
                    merge(s, e, st)
                raise AssertionError("the merge accepted %s" % why)
            except ValueError as exc:
                _require("%s: the refusal names %r: %s" % (why, words, exc), words in str(exc))
        return True
    attempt("S3B9D1.merge_staged_pgx_refusals", refusals)

    def shipped_release_holds_the_merged_pgx():
        """r255 item 2 (was shipped_release_reads_no_pgx, owner ruling D1): the merge puts the twelve pgx_gene entries, the
        pgx tables block and the CPIC source into the shipped targets, evidence file and panel; the build CLI still has no
        flag for the staged file."""
        targets = _v030_read_json("data/targets.release.json")
        evidence_file = _v030_read_json("data/targets.release-evidence.json")
        panel = _v030_read_json("data/targets.release-panel.json")
        _require("the shipped targets hold the twelve pgx_gene entries",
                 len([v for v in targets["variants"] if v.get("result_type") == "pgx_gene"]) == 12)
        _require("the shipped evidence file has the pgx block of seven genes",
                 len((evidence_file.get("pgx") or {}).get("genes") or {}) == 7)
        _require("the shipped panel has the pgx_genes map and the CPIC source",
                 len(panel.get("pgx_genes") or {}) == 7 and any(s["source"] == "CPIC" for s in panel["sources"]))
        with open(os.path.join(ROOT, "tools", "build_panel.py"), encoding="utf-8") as fh:
            code = fh.read()
        _require("the build CLI does not read the staged file", "targets.release-pgx" not in code)
        return True
    attempt("S3B9D1.shipped_release_holds_the_merged_pgx", shipped_release_holds_the_merged_pgx)


# r232 item C (r231 item 3, ruling D1): the staged PGx file is checked on every run. Its tables pass the build checks
# through the one S4 merge; the curation records (T1, T6, T7, T8, the strand resolution table) and the registries of
# tools/prompts.py match it cell for cell; a deterministic combined build keeps the nine shipped findings.
STAGED_PGX_PACKS = (
    ("evidence/v0.5.0", "7831cd381d84bff9bf4b543eb10bf75d2338895f8cb57f7bec99183a4fb30133", 762),
    ("evidence/v0.5.0-supp1", "ee53afbf0c8f3a328400d1ab7a62c54e6ba319e24d3ae44a5cd994738db028a3", 5),
    ("evidence/v0.5.0-supp2", "3e35093618e42ce8a037a9b824fb3e53dd3cb4918609eed6d29bfbd343432fa1", 144),
)
# pin move r239 item 7 (owner ruling D1): rs1800462 has no staged entry
STAGED_PGX_COUNTS = {"entries": 12, "t7": 15, "t8": 28, "pairs": 33, "drugs": 28, "topics": 7}
STAGED_PGX_GENES = ("CYP2C19", "CYP2C9", "TPMT", "DPYD", "SLCO1B1", "ABCG2", "NUDT15")
# The PGx T1 rows without a staged entry: rsID cell -> (gene, chromosome, decision, reason code). The chromosome of a
# gene-level row is its CPIC gene record's; CYP2D6 and HLA-B have none in the packs (ruling R1).
STAGED_PGX_NOT_INCLUDED = {
    "rs9923231": ("VKORC1", "16", "excluded", "drug-not-named"),
    "rs776746": ("CYP3A5", "7", "excluded", "owner-declined"),
    "G6PD": ("G6PD", "X", "excluded", "definition-needs-multiple-markers"),
    "UGT1A1": ("UGT1A1", "2", "excluded", "proxy-marker"),
    "CYP2B6": ("CYP2B6", "19", "deferred", "-"),
    "CYP2D6": ("CYP2D6", "-", "excluded", "owner-declined"),
    "HLA-B": ("HLA-B", "-", "excluded", "owner-declined"),
    # pin move r239 item 7 (owner ruling D1): the TPMT *2 marker stays unresolved; its T1 row is a strand-ambiguous
    # exclusion while T7 keeps it as an unread defining marker
    # pin move r240 item 6 (owner answer C-1): the reason code is `unresolved-strand` (was `palindromic`, which the
    # strand gate required until it accepted the code for a listed pgx marker)
    "rs1800462": ("TPMT", "6", "excluded", "unresolved-strand"),
}
# pin move r239 item 1 (F12): each staged table records its superset map, which the panel's pgx_genes map carries
# pin move r239 item 7 (owner ruling D1): rs1800462 has no entry and TPMT lists it as unresolved
# pin move r266 item 4: the source labels of the pgx-only build count its twelve entries (was b7fd8f83...)
# pin move r292 item 2: the stamp of the nine-entry base is 0.5.1 (was d7e0f3eca25ec0710705c4e1a6eba73b941cc2750ed0bbbdb7ba5974bdaabdb3); with the stamp set back to 0.5.0 the old digest is reproduced
# pin move v0.6.0 S5 (release verification): the version stamp 0.6.0 (was 1bba9afd4dcf44b19c426ca4c1d858bcb03d106cda9e7e13f191f7718223ecc0)
STAGED_COMBINED_DIGEST = "31775b1430b03aabc704befdce70d00ead52b6552f0a90c232f2fac0eaa6557f"
_T7_KEYS = {"rsID": "rsid", "allele name": "allele_name", "effect allele (fwd, GRCh37)": "effect_allele",
            "strand reconciliation": "strand_reconciliation", "function term": "function_term",
            "phenotype contribution": "phenotype_contribution", "actionable drugs": "actionable_drugs",
            "source id": "source_id", "license confirmed": "license_confirmed", "retrieved": "retrieved",
            "source allele name": "source_allele_name", "source alleles": "source_alleles", "gene": "gene"}


def check_staged_pgx(text, staged, registries):
    """The curation records of docs/panel-curation.md and the registries against the staged PGx file. `registries` is
    {"TOPICS", "CPIC_PAIRS", "DRUGS"}. Returns the usual result list."""
    errors = []
    genes = (staged.get("pgx") or {}).get("genes") or {}
    entries = staged.get("variants") or []
    inputs = staged.get("build_inputs") or {}
    # T7 and T8, row for row in the staged order
    want7 = [{h: r.get(k) for h, k in _T7_KEYS.items()} for g in genes.values() for r in g.get("t7") or []]
    got7 = [{h: r[h] for h in _T7_KEYS} for r in t7_rows(text)]
    for i in range(max(len(want7), len(got7))):
        a, b = (got7[i] if i < len(got7) else None), (want7[i] if i < len(want7) else None)
        if a != b:
            errors.append(f"t7-differs: row {i + 1} doc {a!r} staged {b!r}")
    want8 = [{"gene": r.get("gene"), "alleles": ";".join(r.get("alleles") or []), "term": r.get("term"),
              "source id": r.get("source_id")} for g in genes.values() for r in g.get("t8") or []]
    got8 = [dict(r) for r in t8_rows(text)]
    if got8 != want8:
        errors.append(f"t8-differs: doc {len(got8)} rows, staged {len(want8)} rows, first difference "
                      f"{next(((a, b) for a, b in zip(got8, want8) if a != b), None)!r}")
    # T6 pgx rows and the registries
    pairs = {p.get("source_id"): (gene, p.get("drug"), p.get("level")) for gene, g in genes.items()
             for p in g.get("pairs") or []}
    t6 = {r["source id"]: r for r in t6_rows(text) if r["category"] == "pgx"}
    for sid in sorted(set(t6) | set(pairs)):
        r, p = t6.get(sid), pairs.get(sid)
        if r is None or p is None or (r["row id"], r["rsID or gene"], r["kind"], r["source kind"], r["level"]) \
                != ("pgx-%s-%s" % (p[0].lower(), p[1]), p[0], "drug", "cpic", p[2]):
            errors.append(f"t6-differs: {sid} doc {None if r is None else r['row id']!r} staged {p!r}")
    if registries["CPIC_PAIRS"] != {s: {"gene": g, "drug": d, "level": lv} for s, (g, d, lv) in pairs.items()}:
        errors.append("registry-pairs: CPIC_PAIRS differs from the staged pairs")
    if sorted(registries["DRUGS"]) != sorted({d for _, d, _ in pairs.values()}) or any(
            v != {"display_name": k} for k, v in registries["DRUGS"].items()):
        errors.append("registry-drugs: DRUGS differs from the staged pairs' drugs")
    # pin move r233 item 3: the registry now also holds the two discussion-prompt topics (kinds `test` and `deeper`);
    # the staged PGx file owns the drug-kind topics only
    if sorted(k for k, row in registries["TOPICS"].items() if row.get("kind") == "drug") \
            != sorted(g.get("topic_id") for g in genes.values()):
        errors.append("registry-topics: TOPICS differs from the staged topic ids")
    # T1: the included PGx rows are the staged entries; the other PGx rows are the recorded dispositions
    rows = [r for r in doc_tables(text)["T1"] if r["category"] == "pgx"]
    included = {r["rsID"]: r for r in rows if r["decision"] == "included"}
    by_rs = {e.get("rsid"): e for e in entries}
    for rs in sorted(set(included) | set(by_rs)):
        r, e = included.get(rs), by_rs.get(rs)
        if r is None or e is None:
            errors.append(f"t1-entry-bijection: {rs} row {r is not None} entry {e is not None}")
            continue
        resolved = e.get("strand") == "resolved"
        want = (e.get("gene"), (inputs.get(rs) or {}).get("chromosome"), e.get("effect_allele"), "pgx_gene",
                "GRCh37/forward;strand-resolved" if resolved else "GRCh37/forward")
        got = (r["gene"], r["chrom (GRCh37)"], r["effect allele (fwd, GRCh37)"], r["result type"], r["build/strand"])
        if got != want:
            errors.append(f"t1-cells: {rs} doc {got!r} staged {want!r}")
        if resolved:
            res = [x for x in strand_resolution_rows(text) if x["rsID"] == rs]
            doc_id = res[0]["data-side source"] if len(res) == 1 else ""
            if not doc_id.startswith("doc:") or doc_id not in split_ids(r["sources (typed ids)"]):
                errors.append(f"t1-resolved-without-doc-record: {rs}")
    others = {r["rsID"]: (r["gene"], r["chrom (GRCh37)"], r["decision"], r["reason code"]) for r in rows
              if r["decision"] != "included"}
    if others != STAGED_PGX_NOT_INCLUDED:
        errors.append(f"t1-dispositions: {others!r}")
    for rs, (gene, *_) in STAGED_PGX_NOT_INCLUDED.items():
        if rs != gene and rs in {r.get("rsid") for r in (genes.get(gene) or {}).get("t7") or []}:
            # r239 item 7: an excluded marker row of an included gene: the marker has no entry and its gene's table
            # lists it as an unresolved defining marker (PGX-7)
            if any(e.get("rsid") == rs for e in entries) or rs not in ((genes.get(gene) or {}).get("unresolved_markers")
                                                                         or []):
                errors.append(f"excluded-marker-staged: {rs}")
            continue
        if gene in genes or any(e.get("gene") == gene for e in entries):
            errors.append(f"excluded-gene-staged: {gene}")
    return _result(errors, len(want7) + len(want8) + len(pairs) + len(rows))


def _staged_registries():
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    prompts = importlib.import_module("prompts")
    return {"TOPICS": prompts.TOPICS, "CPIC_PAIRS": prompts.CPIC_PAIRS, "DRUGS": prompts.DRUGS}


def _s3b10_merge():
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    fn = getattr(importlib.import_module("build_panel"), "merge_staged_fast_track", None)
    _require("tools/build_panel.py has merge_staged_fast_track (the S4 merge of the staged fast-track file)", fn is not None)
    return fn


# r266 item 4 (owner answer Q2 of the S4 BUILD #14 adjacent findings): the dbSNP and gnomAD source labels of the merged panel
# state what each source served. The build tool takes the label of a source verbatim from its --dbsnp-release and
# --gnomad-release flags, so the rebuild derives the flags here: the label of the nine curated captures (frozen below, because
# the nine-entry base of the shipped panel carries the merged label), then one more capture, dated by the retrieval date of the
# staged provenance, with the count of the staged build inputs (the entries of the staged files that the frozen pack served).
R266_NINE_RELEASE_LABELS = {
    "dbSNP": "variation-api-2026-11-11 (3 entries), 2026-11-14 (5 entries) and 2026-11-23 (1 entry)",
    "gnomAD": "graphql-2026-11-11 (3 entries), 2026-11-14 (5 entries) and 2026-11-23 (1 entry)",
}


def _r266_add_capture(label, date, served):
    head, tail = label.rsplit(" and ", 1)
    return "%s, %s and %s (%d %s)" % (head, tail, date, served, "entry" if served == 1 else "entries")


def r266_merged_label(source, *staged_files, later=()):
    """The label of `source`: the nine captures, then the capture of `staged_files`, then one capture for each file of
    `later` that the source served. A file without a frequency serves no gnomAD entry (v0.7.0 S3, F08)."""
    dates = {f["provenance"]["retrieved"] for f in staged_files}
    _require("the staged files carry one retrieval date: %r" % sorted(dates), len(dates) == 1)
    served = {rs for f in staged_files for rs in f["build_inputs"]}
    label = _r266_add_capture(R266_NINE_RELEASE_LABELS[source], dates.pop(), len(served))
    for f in later:
        count = sum(1 for b in f["build_inputs"].values() if source == "dbSNP" or b["gnomad_af"] is not None)
        if count:
            label = _r266_add_capture(label, f["provenance"]["retrieved"], count)
    return label


def _s2_build_in_process(argv, approved):
    """`build_panel.main` in this process with the fixed loader of this module giving `approved`: (exit code, standard
    error). The loader is restored on every exit."""
    build_panel = importlib.import_module("build_panel")
    content = build_panel.report_content
    real = content.load_list
    out, err = io.StringIO(), io.StringIO()
    content.load_list = lambda path=None: copy.deepcopy(approved) if path is None else real(path)
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = build_panel.main(argv)
    finally:
        content.load_list = real
    return code, err.getvalue()


def _staged_combined_build(staged, fast_track=None, raw=False, approved=S2_EMPTY_LIST, prior=None, later=()):
    """The nine shipped entries plus the staged ones, built offline into a temporary panel from the in-repository cache
    of the shipped panel and the staged build inputs (GRCh37 placement and the gnomAD frequency of the effect allele,
    from the frozen pack). With `fast_track` (the staged fast-track file, r233) its entries follow the staged PGx
    entries, merged by `merge_staged_fast_track`. Returns the combined panel (the bytes of the built file with `raw`).
    The base is the nine-entry base (r255, D-6), so the build is the same before and after the merge. The content list of
    these historical builds is `approved`, the empty one by default (v0.6.0 S2); with None the build is the real command
    line in its own process, which reads the shipped list. With `prior` the output file holds those bytes before the
    build, and the result is (exit code, standard error, the file's bytes after it), for a build that is to be
    refused. The files of `later` (the v0.7.0 staged carrier file) follow by the fast-track merge; an entry of theirs
    with no captured frequency gets no gnomAD row."""
    merge = _s3b9_merge()
    shipped_panel = r255_nine_entry_panel(read_panel())
    directory = tempfile.mkdtemp(prefix="s3b9-combined-")
    try:
        targets, evidence_file = merge(r255_nine_targets(),
                                       r255_nine_evidence(), staged)
        build_inputs = dict(staged["build_inputs"])
        staged_entries = list(staged["variants"])
        staged_files = [staged] + ([fast_track] if fast_track is not None else [])
        if fast_track is not None:
            targets, evidence_file = _s3b10_merge()(targets, evidence_file, fast_track)
            build_inputs.update(fast_track["build_inputs"])
            staged_entries += list(fast_track["variants"])
        for extra in later:
            targets, evidence_file = _s3b10_merge()(targets, evidence_file, extra)
            build_inputs.update(extra["build_inputs"])
            staged_entries += list(extra["variants"])
        paths = {}
        for name, obj in (("targets.json", targets), ("evidence.json", evidence_file)):
            paths[name] = os.path.join(directory, name)
            with open(paths[name], "w", encoding="utf-8") as fh:
                json.dump(obj, fh, indent=2)
        _v030_write_cache(directory, shipped_panel, doc_tables(read_doc())["T4"])
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        fr = importlib.import_module("fetch_reference")
        coords = {v["rsid"]: (v["chromosome"], v["position"], v["reference_allele"], v["alternate_alleles"])
                  for v in shipped_panel["variants"]}
        effect = {e["rsid"]: e["effect_allele"] for e in staged_entries}
        lines = []
        for rs, b in build_inputs.items():
            coords[rs] = (b["chromosome"], b["position"], b["reference_allele"], b["alternate_alleles"])
            if b["gnomad_af"] is not None:
                lines.append(s2_gnomad_row(rs, b["chromosome"], b["position"], b["reference_allele"], effect[rs],
                                           b["gnomad_af"]))
        fr.write_dbsnp_tsv(os.path.join(directory, "dbsnp.tsv"), coords)
        with open(os.path.join(directory, "gnomad.small.vcf"), "a", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
        labels = {s["source"]: s for s in shipped_panel["sources"]}
        out = os.path.join(directory, "combined.json")
        argv = ["--targets", paths["targets.json"], "--curated-evidence", paths["evidence.json"], "--cache", directory,
               "--retrieved-at", shipped_panel["sources"][0]["retrieved_at"],
               "--dbsnp-release", r266_merged_label("dbSNP", *staged_files, later=later),
               "--clinvar-release", labels["ClinVar"]["release"],
               "--gnomad-release", r266_merged_label("gnomAD", *staged_files, later=later),
               "--gwas-release", labels["GWAS Catalog"]["release"],
               "-o", out]
        if prior is not None:
            with open(out, "wb") as fh:
                fh.write(prior)
        if approved is None:
            cmd = [sys.executable, "-B", os.path.join(ROOT, "tools", "build_panel.py")] + argv
            proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
            code, error = proc.returncode, proc.stderr
        else:
            code, error = _s2_build_in_process(argv, approved)
        if prior is not None:
            with open(out, "rb") as fh:
                return code, error, fh.read()
        _require("the combined build failed: " + error.strip()[-400:], code == 0)
        if raw:
            with open(out, "rb") as fh:
                return fh.read()
        with open(out, encoding="utf-8") as fh:
            return json.load(fh)
    finally:
        shutil.rmtree(directory)


def _run_s3b9_curation(attempt):
    def staged_file_records_the_packs():
        staged = _v030_read_json(STAGED_PGX_REL)
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        keys = importlib.import_module("build_panel").STAGED_PGX_KEYS
        _require("the staged file has exactly the staged keys", sorted(staged) == sorted(keys))
        prov = staged["provenance"]
        _require("the provenance names the three frozen packs by manifest digest and entry count",
                 [(p.get("pack"), p.get("manifest_sha256"), p.get("entries")) for p in prov.get("packs") or []]
                 == list(STAGED_PGX_PACKS))
        _require("the provenance records the owner rulings D1 to D6 and R1",
                 prov.get("owner_rulings") == ["D1", "D2", "D3", "D4", "D5", "D6", "R1"])
        _require("the provenance records the CC0 license decision", "OD-S3-LIC-1" in str(prov.get("license")))
        _require("the provenance records the capture times and the build command",
                 all(isinstance(prov.get(k), str) and prov[k] for k in ("captured", "build_command")))
        genes = staged["pgx"]["genes"]
        counts = {"entries": len(staged["variants"]), "t7": sum(len(g["t7"]) for g in genes.values()),
                  "t8": sum(len(g["t8"]) for g in genes.values()), "pairs": sum(len(g["pairs"]) for g in genes.values()),
                  "drugs": len({p["drug"] for g in genes.values() for p in g["pairs"]}), "topics": len(genes)}
        _require("the staged counts are %r, got %r" % (STAGED_PGX_COUNTS, counts), counts == STAGED_PGX_COUNTS)
        _require("the staged genes are the seven included genes in order", list(genes) == list(STAGED_PGX_GENES))
        _require("every entry has its build inputs", sorted(staged["build_inputs"]) == sorted(
            e["rsid"] for e in staged["variants"]))
        return True
    attempt("S3B9C.staged_file_records_the_packs", staged_file_records_the_packs)

    def staged_tables_pass_the_build_checks():
        merge = _s3b9_merge()
        staged = _v030_read_json(STAGED_PGX_REL)
        targets, evidence_file = merge(r255_nine_targets(),
                                       r255_nine_evidence(), staged)
        _require("the merged targets hold the nine shipped and the staged entries",
                 len(targets["variants"]) == 9 + STAGED_PGX_COUNTS["entries"])
        _require("the merged evidence file holds the staged tables", evidence_file["pgx"] == staged["pgx"])
        return True
    attempt("S3B9C.staged_tables_pass_the_build_checks", staged_tables_pass_the_build_checks)

    def records_match_the_staged_file():
        _clean(check_staged_pgx(read_doc(), _v030_read_json(STAGED_PGX_REL), _staged_registries()),
               "the curation records and the registries against the staged file")
        return True
    attempt("S3B9C.curation_records_match_the_staged_file", records_match_the_staged_file)

    def checker_refuses_each_defect():
        text, regs = read_doc(), _staged_registries()
        base = _v030_read_json(STAGED_PGX_REL)

        def variant(fn):
            s = json.loads(json.dumps(base))
            fn(s)
            return s
        g = lambda s, name: s["pgx"]["genes"][name]  # noqa: E731
        cases = [
            ("a T7 row dropped", lambda s: g(s, "CYP2C19")["t7"].pop(), "t7-differs"),
            ("an effect letter flipped", lambda s: g(s, "TPMT")["t7"][0].update(effect_allele="C"), "t7-differs"),
            ("an orientation token changed", lambda s: g(s, "CYP2C9")["t7"][0].update(
                strand_reconciliation=g(s, "CYP2C9")["t7"][0]["strand_reconciliation"].replace("same", "opposite")),
             "t7-differs"),
            ("a T8 term changed", lambda s: g(s, "CYP2C19")["t8"][0].update(term="normal metabolizer"), "t8-differs"),
            ("a pair level changed", lambda s: g(s, "CYP2C9")["pairs"][0].update(level="C"), "t6-differs"),
            ("a pair dropped", lambda s: g(s, "SLCO1B1")["pairs"].pop(), "registry-pairs"),
            ("an entry moved off its chromosome", lambda s: s["build_inputs"]["rs4244285"].update(chromosome="9"),
             "t1-cells"),
            ("an entry without a T1 row", lambda s: s["variants"].append(dict(s["variants"][0], rsid="rs9399999")),
             "t1-entry-bijection"),
            ("an excluded gene given a table", lambda s: s["pgx"]["genes"].update(VKORC1=g(s, "ABCG2")),
             "excluded-gene-staged"),
        ]
        for label, fn, code in cases:
            _has(check_staged_pgx(text, variant(fn), regs), code, label)
        drift = dict(regs, DRUGS=dict(regs["DRUGS"], madeupdrug={"display_name": "madeupdrug"}))
        _has(check_staged_pgx(text, base, drift), "registry-drugs", "a drug outside the staged pairs")
        drift = dict(regs, TOPICS={})
        _has(check_staged_pgx(text, base, drift), "registry-topics", "the topics missing")
        # r232 item F (mutants chk_dispositions_removed, chk_resolved_doc_removed): a disposition changed and the
        # resolved marker's doc: record dropped from its T1 sources each fail in this checker
        rows = {r["rsID"]: r for r in doc_tables(text)["T1"]}
        line = next(ln for ln in text.split("\n") if ln.startswith("| CYP2D6 | CYP2D6 | - |"))
        _has(check_staged_pgx(text.replace(line, line.replace("| CYP2D6 | CYP2D6 | - |", "| CYP2D6 | CYP2D6 | 22 |")),
                              base, regs), "t1-dispositions", "a gene-level row given an untraced chromosome")
        _require("rs1800462 cites its doc: record", "doc:vendor-raw-data-strand" in rows["rs1800462"]["sources (typed ids)"])
        # pin move r239 item 7 (owner ruling D1): no staged marker is resolved any more, so the case stages a resolved
        # rs1800462 entry with an included, strand-resolved T1 row that lacks its doc: record (and no resolution row)
        line = next(ln for ln in text.split("\n") if ln.startswith("| rs1800462 | TPMT |"))
        resolved_line = line.replace(";doc:vendor-raw-data-strand", "").replace(
            "GRCh37/forward;strand-ambiguous", "GRCh37/forward;strand-resolved").replace(
            "| excluded | unresolved-strand |", "| included | - |")  # r240 item 6: the row's code moved
        resolved = variant(lambda s: (s["variants"].append({
            "rsid": "rs1800462", "gene": "TPMT", "condition": "TPMT pharmacogenomics", "category": "pgx",
            "result_type": "pgx_gene", "effect_allele": "G", "assayability": "snp", "strand": "resolved"}),
            s["build_inputs"].update(rs1800462={"chromosome": "6"})))
        _has(check_staged_pgx(text.replace(line, resolved_line), resolved, regs),
             "t1-resolved-without-doc-record", "the resolved marker without its doc: record")
        return True
    attempt("S3B9C.staged_checker_refuses_each_defect", checker_refuses_each_defect)

    def combined_build():
        staged = _v030_read_json(STAGED_PGX_REL)
        shipped_panel = s2_without_additions(read_nine_panel())
        combined = _staged_combined_build(staged)
        digest = hashlib.sha256(json.dumps(v070_stamp_back(combined), sort_keys=True,
                                           separators=(",", ":")).encode("utf-8")).hexdigest()
        _require("the combined build digest is pinned (got %s)" % digest, digest == STAGED_COMBINED_DIGEST)
        _require("a second combined build is byte-identical", _staged_combined_build(staged) == combined)
        nine = shipped_panel["variants"]
        _require("the nine shipped entries are byte-identical in the combined panel",
                 [json.dumps(v, sort_keys=True) for v in combined["variants"][:len(nine)]]
                 == [json.dumps(v, sort_keys=True) for v in nine])
        _require("the combined panel holds the staged entries after the nine",
                 [v["rsid"] for v in combined["variants"][len(nine):]] == [e["rsid"] for e in staged["variants"]])
        sys.path.insert(0, os.path.join(ROOT, "stage2"))
        annotate = importlib.import_module("annotate")
        for raw in R2E_FIXTURES:
            path = os.path.join(ROOT, "fixtures", raw)
            base = annotate.build_findings(path, shipped_panel)
            both = annotate.build_findings(path, combined)
            old = [json.dumps(f, sort_keys=True) for f in base["findings"]]
            new = [json.dumps(f, sort_keys=True) for f in both["findings"] if f.get("result_type") != "pgx_gene"]
            _require("%s: the nine existing findings are byte-identical" % raw, old == new and len(old) == 9)
        return True
    attempt("S3B9D1.combined_build_keeps_the_nine_findings", combined_build)


# r232 item D (r231 item 4): the synthetic end-to-end of the staged tables. The invented raw file runs through a
# temporary combined panel (the nine shipped entries plus the staged ones), the annotator, the template IR and the
# report validator. Per gene: (coverage state, completeness, alleles detected, detected markers, marker states).
STAGED_E2E_FIXTURE = "raw.pgx-staged.synthetic.txt"
STAGED_E2E_EXPECT = {
    # a no-call at one defining marker
    "CYP2C19": ("covered", "partial", [], [], ["covered_nocall", "covered_reference", "covered_reference"]),
    # none detected
    "CYP2C9": ("covered", "complete", [], [], ["covered_reference", "covered_reference"]),
    # the unphased-ambiguous TPMT genotype (PGF-02u): detected markers, no named allele
    # pin move r239 item 7 (owner ruling D1): rs1800462 is never read, so TPMT is partial
    "TPMT": ("covered", "partial", [], ["rs1800460", "rs1142345"], ["not_covered", "detected", "detected"]),
    # a detected single-marker allele, detection only
    "DPYD": ("covered", "complete", ["*2A"], ["rs3918290"], ["detected", "covered_reference"]),
    # a marker-label result
    "SLCO1B1": ("covered", "complete", ["the rs4149056 variant"], ["rs4149056"], ["detected"]),
    # letters other than the reference and effect letters count as no tested allele (AL-063)
    "ABCG2": ("covered", "complete", [], [], ["covered_reference"]),
    # an uncallable marker: not measured by the array
    "NUDT15": ("not_covered", "none", [], [], ["not_covered"]),
}


def _run_s3b9_e2e(attempt):
    def staged_end_to_end():
        sys.path.insert(0, os.path.join(ROOT, "stage2"))
        sys.path.insert(0, os.path.join(ROOT, "stage3"))
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        annotate = importlib.import_module("annotate")
        stage3_run = importlib.import_module("run")
        validate_report = importlib.import_module("validate_report")
        raw = os.path.join(ROOT, "fixtures", STAGED_E2E_FIXTURE)
        _require("the invented raw file exists", os.path.exists(raw))
        with open(raw, encoding="utf-8") as fh:
            _require("the raw file says it is invented", fh.readline().startswith("#Invented synthetic raw data"))
        staged = _v030_read_json(STAGED_PGX_REL)
        combined = _staged_combined_build(staged)
        doc = annotate.build_findings(raw, combined, {})
        pgx = {f["gene"]: f for f in doc["findings"] if f.get("result_type") == "pgx_gene"}
        _require("one finding per staged gene: %r" % sorted(pgx), sorted(pgx) == sorted(STAGED_E2E_EXPECT))
        for gene, (coverage, completeness, alleles, detected, states) in STAGED_E2E_EXPECT.items():
            f, p = pgx[gene], pgx[gene]["pgx"]
            got = (f["coverage"]["state"], p["completeness"], p["alleles_detected"], p["detected_markers"],
                   [m["state"] for m in p["defining_markers"]])
            _require("%s: %r, want %r" % (gene, got, (coverage, completeness, alleles, detected, states)),
                     got == (coverage, completeness, alleles, detected, states))
            _require("%s: no source phenotype term" % gene, p["phenotype_term"] is None)
        _require("TPMT is unphased-ambiguous with the thiopurines",
                 pgx["TPMT"]["pgx"]["phasing"] == "unphased_ambiguous"
                 and pgx["TPMT"]["pgx"]["ambiguous_drugs"] == ["azathioprine", "mercaptopurine", "thioguanine"])
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        caveats = importlib.import_module("caveats")
        _require("the DPYD finding carries the dpyd_coverage caveat (AL-060)",
                 caveats.CAVEAT_REGISTRY["dpyd_coverage"] in pgx["DPYD"]["caveats"])
        directory = tempfile.mkdtemp(prefix="s3b9-e2e-")
        try:
            fp = os.path.join(directory, "findings.json")
            with open(fp, "w", encoding="utf-8") as fh:
                json.dump(doc, fh, indent=2)
            report = stage3_run.template_ir(doc, stage3_run.sha256_file(fp))
            errors, _ = validate_report.check(fp, report, findings=doc)
        finally:
            shutil.rmtree(directory)
        _require("the template report of the staged findings validates: %r" % errors, errors == [])
        texts = [c.get("text") or "" for s in report.get("sections", []) for c in s.get("claims", [])]
        for gene in STAGED_E2E_EXPECT:
            _require("the template report has a claim for %s" % gene, any(t.startswith(gene) for t in texts))
        _require("the TPMT claim is the PGF-02u frame with the three thiopurines", any(
            t.startswith("TPMT:") and "cannot be assigned to a chromosome" in t
            and "azathioprine, mercaptopurine or thioguanine" in t for t in texts))
        return True
    attempt("S3B9E.staged_end_to_end_through_the_validator", staged_end_to_end)


# =============================================================================
# v0.5.0 S3 BUILD #10 (r233) item 1: the staged fast-track file. Like data/targets.release-pgx.json it is a curated
# data file that the shipped build does not read (DP-33: a discussion prompt is a new-type finding, and the narration
# payload filter lands in S4; a carrier entry is staged too because every shipped-panel entry moves count pins in files
# this build may not touch). `merge_staged_fast_track` in tools/build_panel.py is the one S4 merge, run after
# `merge_staged_pgx`. The gates here check the file on every run: through the merge and the build, against the
# registries and the DP gates, and as the combined panel of the nine shipped entries, the staged PGx entries and the
# staged fast-track entries, whose canonical digest is pinned.
# =============================================================================
S3B10_FT_REL = "data/targets.release-fast-track.json"
# r239 item 7: the header and separator of the strand resolution table (an anchor for a row-insertion case)
S3B10_RES_HEAD = ("| rsID | allele pair | route | dbSNP alleles | ClinVar alleles | risk-allele frequency | gnomAD frequency "
                  "| complement frequency | evidence sources (typed ids) | data-side source | gwas continental group "
                  "| gnomAD continental group |\n|---|---|---|---|---|---|---|---|---|---|---|---|\n")
# pin move r241 item 2: the staged CFTR carrier entry and its evidence entry
S3B10_FT_COUNTS = {"entries": 3, "evidence": 1}
# pin move r239 item 1 (F12): the staged PGx tables in the combined panel record their superset maps
# pin move r239 item 7 (owner ruling D1): the staged PGx part of the combined panel changes as above
# pin move r241 item 2: the staged carrier entry, its evidence entry and its build input join the combined panel
# pin move r266 item 4: the source labels (was 8e95727b...)
# pin move r292 item 2: the panel_version stamp (was 58f01cc6728ff21f236366cd31f0d59c8bfc1410d00cc589f042292278af1019); with the stamp set back to 0.5.0 the old digest is reproduced
# pin move v0.6.0 S5 (release verification): the version stamp 0.6.0 (was 80b80d9a9fa1aa72230c4ba50eb10827691e489fe2b7af4550c55280ec40161f)
S3B10_FT_DIGEST = "5385a4885d05f485d17c6b720d87aff32d131403ae98e17f305e924fea295980"
# pin move r292 item 2: the three files moved with their panel_version line only (were f111193852f37397f25420bebd4656ea50e3dcdc052d9de69da0b961f265b734, cdf4d15056399b0014fb778b1699ae8e94d180a0596cb6889b6b4350bbc463e3 and 6c9f7332dfc7c8c91d13c9dc764e6ef25f1daf7ac676178dd6f23b147ba8f3ab)
# pin move v0.7.0 S3: the merge of the three approved carriers (were 8900f95c70ff9c2ea8cf8c970fa2a5bb172f20724b53c626aab2a9391a0d10c0,
# 600aa108e73d190dafc2e3e4deaec67b538eb9eb75eea5fd7d0fd7a989aaaae9 and 64369bf42ec5b36fe2c306521c5ccbad415c6923ac952bdd5c54410e38098d61)
S3B10_SHIPPED_SHA256 = {
    # pin move r255 item 2: the three files after the merge and the rebuild (were 25ea15ff..., 40231a7b... and f9ef7d59...)
    # pin move v0.6.0 S5 (release verification): the version stamp 0.6.0 (was 2dbaf05329993abd3d476f157b1cc7c0f985de011d47df3326305f6147131543)
    "data/targets.release.json": "e5f02023a72fbf781898febf6f5df2c2d29cde4a4be006c6d57d850d015e20a0",
    # pin move r266 item 4: the dbSNP and gnomAD source labels (was 678880be3631c7b72f4ea38f077b79f1405da2c41e2e2981b3cd84e98d00ec40)
    # pin move v0.6.0 S2a: the content fields and their source row (was 746f8d3c2f32be70febd8207acc2356d01f2f5298cbab30946e50fdfedd345ab)
    # pin move v0.6.0 S2b: the approved explanations (was 1ed7523423bd9c4181b0276a7c4e83996e455e79ae9bd575487db4a785027cac)
    # pin move v0.6.0 S5 (release verification): the version stamp 0.6.0 (was c729f6377388c9053763df1928be9668c24cade0d197aba1ece3dd7b421fc10b)
    "data/targets.release-panel.json": "2654d9ab30f70d44feb8867fe4364a71daa55d16c4591b5bab82943f7a1dc3c7",
    # pin move v0.6.0 S5 (release verification): the version stamp 0.6.0 (was b4bd496b921d992a2f422a77b43a238edc6832fe2e04180e7179a6f79049684c)
    "data/targets.release-evidence.json": "fb7aa5f18cb90ddfd6b48205d3d0481268ede81886e065b850a88dc40bdf990d",
}
S3B10_FT_KEYS = ("note", "variants", "evidence", "build_inputs", "provenance")


def _s3b10_world():
    """Invented shipped targets and an invented staged fast-track file (registered prompt ids, invented rsIDs)."""
    shipped = {"variants": [{"rsid": "rs9300001", "gene": "EXAMPLE1", "condition": "Example condition one",
                             "category": "trait", "result_type": "trait", "effect_allele": "A",
                             "assayability": "snp", "strand": "forward"}], "panel_version": "0.4.0"}
    evidence_file = {"entries": [], "panel_version": "0.4.0"}
    staged = {"note": "an example", "build_inputs": {}, "provenance": {}, "variants": [
        {"rsid": "rs9310001", "gene": "LPA", "condition": "Example quantity", "category": "prompt",
         "result_type": "discussion_prompt", "effect_allele": "G", "assayability": "snp", "strand": "forward",
         "prompt": {"kind": "test", "topic_id": "lpa-blood-test", "basis": "guideline",
                    "source_ids": ["guideline:lpa-acc-aha-2026"]}},
        {"rsid": "rs9310002", "gene": "SERPINA1", "condition": "Example gene marker", "category": "prompt",
         "result_type": "discussion_prompt", "effect_allele": "T", "assayability": "snp", "strand": "forward",
         "prompt": {"kind": "deeper", "topic_id": "serpina1-independent-test", "basis": "guideline",
                    "source_ids": ["guideline:serpina1-alpha1-foundation-2016"]}},
        {"rsid": "rs9310003", "gene": "EXAMPLE2", "condition": "Example recessive condition", "category": "carrier",
         "result_type": "carrier_status", "effect_allele": "A", "assayability": "snp", "strand": "forward"}],
        "evidence": [{"rsid": "rs9310003", "condition": "Example recessive condition",
                      "clinvar_record": "clinvar:rcv:RCV009000001", "significance": "Pathogenic",
                      "review_status": "criteria provided, multiple submitters, no conflicts", "review_stars": 2}]}
    return shipped, evidence_file, staged


def _run_s3b10_staged(attempt):
    def merges_without_changing_inputs():
        merge = _s3b10_merge()
        shipped, evidence_file, staged = _s3b10_world()
        before = json.dumps([shipped, evidence_file, staged], sort_keys=True)
        targets, merged = merge(shipped, evidence_file, staged)
        _require("the merge leaves its inputs unchanged", json.dumps([shipped, evidence_file, staged], sort_keys=True) == before)
        _require("the shipped entries come first and unchanged, the staged entries follow in order",
                 targets["variants"] == shipped["variants"] + staged["variants"])
        _require("the other targets keys are kept", targets["panel_version"] == "0.4.0")
        _require("the carrier's curated evidence is appended to the entries of the evidence file",
                 merged["entries"] == staged["evidence"] and merged["panel_version"] == "0.4.0")
        # it composes after the PGx merge: a pgx block already in the evidence file is kept
        pgx_first = dict(evidence_file, pgx={"release": "x", "genes": {}})
        _, both = merge(shipped, pgx_first, staged)
        _require("a pgx block of the PGx merge is kept", both["pgx"] == pgx_first["pgx"])
        return True
    attempt("S3B10A.merge_staged_fast_track_appends_entries_and_evidence", merges_without_changing_inputs)

    def refusals():
        merge = _s3b10_merge()

        def case(why, words, edit):
            shipped, ev, staged = _s3b10_world()
            edit(shipped, ev, staged)
            try:
                merge(shipped, ev, staged)
            except ValueError as exc:
                _require("%s: the refusal names %r: %s" % (why, words, exc), words in str(exc))
                return
            raise AssertionError("the merge accepted %s" % why)

        def entry(s, i=0):
            return s["variants"][i]

        case("a staged rsID already in the targets", "already in the release targets",
             lambda sh, e, s: sh["variants"].append(dict(entry(s))))
        case("a repeated staged rsID", "repeated", lambda sh, e, s: s["variants"].append(dict(entry(s))))
        case("an unknown top-level key", "extra", lambda sh, e, s: s.update(extra=1))
        case("no entries", "no entries", lambda sh, e, s: s.update(variants=[]))
        case("no evidence list", "no evidence list", lambda sh, e, s: s.pop("evidence"))
        case("a trait entry", "is not a discussion_prompt entry",
             lambda sh, e, s: entry(s).update(result_type="trait", category="trait", prompt=None) or entry(s).pop("prompt"))
        case("a pgx_gene entry", "is not a discussion_prompt entry",
             lambda sh, e, s: entry(s).update(result_type="pgx_gene", category="pgx"))
        case("a prompt entry of another category", "is not a discussion_prompt entry",
             lambda sh, e, s: entry(s).update(category="carrier"))
        case("a risk_association entry", "is not a discussion_prompt entry",
             lambda sh, e, s: entry(s, 2).update(result_type="risk_association"))
        case("an unknown entry key", "exactly the keys", lambda sh, e, s: entry(s).update(route="gwas"))
        case("an entry without its allele", "exactly the keys", lambda sh, e, s: entry(s).pop("effect_allele"))
        case("a prompt entry without its prompt object", "prompt object", lambda sh, e, s: entry(s).pop("prompt"))
        case("a prompt object with an extra key", "prompt object", lambda sh, e, s: entry(s)["prompt"].update(note="x"))
        case("a gene outside the prompt gene registry", "gene registry", lambda sh, e, s: entry(s).update(gene="TESTG1"))
        case("a pgx gene as a prompt gene", "gene registry", lambda sh, e, s: entry(s).update(gene="CYP2C19"))
        case("the drug kind on a prompt", "not a discussion_prompt kind", lambda sh, e, s: entry(s)["prompt"].update(kind="drug"))
        case("an unknown kind", "not a discussion_prompt kind", lambda sh, e, s: entry(s)["prompt"].update(kind="advice"))
        case("a kind and topic that disagree", "not 'deeper'", lambda sh, e, s: entry(s)["prompt"].update(kind="deeper"))
        case("a topic of the other prompt kind", "not 'test'",
             lambda sh, e, s: entry(s)["prompt"].update(topic_id="serpina1-independent-test"))
        case("an unregistered topic", "not a registered topic", lambda sh, e, s: entry(s)["prompt"].update(topic_id="made-up-topic"))
        case("a drug topic on a prompt", "not 'test'",
             lambda sh, e, s: entry(s)["prompt"].update(topic_id="cpic-cyp2c19-medicines"))
        case("a basis other than guideline", "basis", lambda sh, e, s: entry(s)["prompt"].update(basis="cpic"))
        case("no guideline id", "at least one", lambda sh, e, s: entry(s)["prompt"].update(source_ids=[]))
        case("a repeated guideline id", "at least one distinct",
             lambda sh, e, s: entry(s)["prompt"].update(source_ids=["guideline:lpa-acc-aha-2026"] * 2))
        case("an unregistered guideline id", "registered guideline id",
             lambda sh, e, s: entry(s)["prompt"].update(source_ids=["guideline:made-up-guideline"]))
        case("a source id that is not a guideline", "registered guideline id",
             lambda sh, e, s: entry(s)["prompt"].update(source_ids=["cpic:cyp2c19-citalopram"]))
        case("a carrier with a prompt object", "no prompt object",
             lambda sh, e, s: entry(s, 2).update(prompt=dict(entry(s)["prompt"])))
        case("a carrier without its evidence", "exactly one staged evidence entry", lambda sh, e, s: s.update(evidence=[]))
        case("evidence without its carrier", "no staged carrier_status entry",
             lambda sh, e, s: s["evidence"].append(dict(s["evidence"][0], rsid="rs9310009")))
        case("evidence whose condition differs", "condition", lambda sh, e, s: s["evidence"][0].update(condition="Other"))
        case("evidence already in the evidence file", "already has an entry",
             lambda sh, e, s: e["entries"].append(dict(s["evidence"][0])))
        case("evidence with stars out of range", "stars", lambda sh, e, s: s["evidence"][0].update(review_stars=5))
        case("evidence with an extra key", "exactly the keys", lambda sh, e, s: s["evidence"][0].update(note="x"))
        return True
    attempt("S3B10A.merge_staged_fast_track_refusals", refusals)

    def staged_file_records_the_packs():
        staged = _v030_read_json(S3B10_FT_REL)
        _require("the staged file has exactly the staged keys", sorted(staged) == sorted(S3B10_FT_KEYS))
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        keys = importlib.import_module("build_panel").STAGED_FAST_TRACK_KEYS
        _require("the module and the test name the same keys", sorted(keys) == sorted(S3B10_FT_KEYS))
        prov = staged["provenance"]
        # pin move r241 item 2: supplement 3 is the fourth pack (the per-condition ClinVar record of the staged carrier)
        _require("the provenance names the three frozen packs and supplement 3 by manifest digest and entry count",
                 [(p.get("pack"), p.get("manifest_sha256"), p.get("entries")) for p in prov.get("packs") or []]
                 == list(STAGED_PGX_PACKS) + [R241_SUPP3])
        # pin move r241 item 2: the owner ruling S-1 and the answer C1 join the decisions
        _require("the provenance records the owner decisions", prov.get("owner_decisions") == [
            "r223-answer-1", "r223-answer-5", "r223-answer-6", "r223-answer-7", "r223-answer-10", "r230-D1",
            "code2-S-1", "code2-C1"])
        _require("the provenance records the capture times and the S4 build command",
                 all(isinstance(prov.get(k), str) and prov[k] for k in ("captured", "build_command")))
        _require("the build command names both merges", "merge_staged_pgx" in prov["build_command"]
                 and "merge_staged_fast_track" in prov["build_command"])
        counts = {"entries": len(staged["variants"]), "evidence": len(staged["evidence"])}
        _require("the staged counts are %r, got %r" % (S3B10_FT_COUNTS, counts), counts == S3B10_FT_COUNTS)
        _require("every entry has its build inputs",
                 sorted(staged["build_inputs"]) == sorted(e["rsid"] for e in staged["variants"]))
        prompts = _staged_prompts_module()
        cited = sorted({s[len("guideline:"):] for e in staged["variants"] if "prompt" in e for s in e["prompt"]["source_ids"]})
        _require("the provenance holds the record hashes of exactly the cited guidelines",
                 sorted(prov["guidelines"]) == cited)
        for gid, hashes in prov["guidelines"].items():
            _require("%s: the staged hashes equal the registry's" % gid, hashes == {
                k: prompts.GUIDELINES[gid][k] for k in ("excerpt_sha256", "record_sha256")})
        return True
    attempt("S3B10A.staged_file_records_the_packs", staged_file_records_the_packs)

    def staged_entries_pass_the_merge_and_the_dp_gates():
        merge_pgx, merge = _s3b9_merge(), _s3b10_merge()
        staged = _v030_read_json(S3B10_FT_REL)
        prompts = _staged_prompts_module()
        shipped = r255_nine_targets()
        evidence_file = r255_nine_evidence()
        targets, ev = merge_pgx(shipped, evidence_file, _v030_read_json(STAGED_PGX_REL))
        targets, ev = merge(targets, ev, staged)
        _require("the merged targets hold the nine, the staged PGx and the staged fast-track entries",
                 len(targets["variants"]) == 9 + STAGED_PGX_COUNTS["entries"] + S3B10_FT_COUNTS["entries"])
        # pin move r241 item 2: the staged carrier's evidence entry follows the shipped entries
        _require("the merged evidence file keeps its entries, appends the staged evidence and keeps the pgx block",
                 ev["entries"] == evidence_file["entries"] + staged["evidence"] and "pgx" in ev)
        rsids = [v["rsid"] for v in targets["variants"]]
        _require("DP-4: every rsID of the combined targets has one entry (one marker, one route)",
                 len(rsids) == len(set(rsids)))
        patterns = [re.compile(rx, re.I) for rx in _s3b10_dpf_regexes()]
        _require("the DPF-N list is read from the contract", len(patterns) == 19)
        # pin move r241 item 2: the DP gates read the staged prompts; the staged carrier has its own gates below
        for e in [x for x in staged["variants"] if x["result_type"] == "discussion_prompt"]:
            rs, obj = e["rsid"], e["prompt"]
            topic, rec = prompts.TOPICS[obj["topic_id"]], prompts.GUIDELINES[obj["source_ids"][0].split(":", 1)[1]]
            _require("%s: DP-2 the kind %r equals the topic kind %r" % (rs, obj["kind"], topic["kind"]),
                     obj["kind"] == topic["kind"] and obj["kind"] in ("test", "deeper"))
            _require("%s: DP-9 the guideline record is complete (identifier, class excerpt hash, status)" % rs,
                     all(rec[k] for k in ("body", "title", "year", "identifier", "excerpt_sha256", "record_sha256")))
            _require("%s: DP-32 the label %r holds no forbidden pattern" % (rs, e["condition"]),
                     not [p.pattern for p in patterns if p.search(e["condition"])])
            b = staged["build_inputs"][rs]
            _require("%s: criterion 4, the pair is not palindromic" % rs,
                     frozenset((b["reference_allele"], e["effect_allele"])) not in (frozenset("AT"), frozenset("CG")))
            _require("%s: the effect allele is among the dbSNP alleles" % rs,
                     e["effect_allele"] in b["alternate_alleles"] + [b["reference_allele"]])
        carriers = [e for e in staged["variants"] if e["result_type"] == "carrier_status"]
        _require("one staged carrier_status entry: CFTR", [e["rsid"] for e in carriers] == ["rs113993960"])
        for e in carriers:
            rs = e["rsid"]
            _require("%s: a carrier entry has no prompt object" % rs, "prompt" not in e)
            _require("%s: DP-32 the label %r holds no forbidden pattern" % (rs, e["condition"]),
                     not [p.pattern for p in patterns if p.search(e["condition"])])
            _require("%s: an indel entry names its effect allele I or D and a deletion has no strand issue" % rs,
                     (e["assayability"], e["effect_allele"], e["strand"]) == ("indel", "D", "forward"))
            b = staged["build_inputs"][rs]
            _require("%s: the entry is a deletion of the reference (the dbSNP placement)" % rs,
                     len(b["reference_allele"]) > 1 and all(len(a) < len(b["reference_allele"]) for a in b["alternate_alleles"]))
            _require("%s: the staged evidence names the curated condition" % rs,
                     [(x["rsid"], x["condition"]) for x in staged["evidence"]] == [(rs, e["condition"])])
        lpa = [e for e in staged["variants"] if e["gene"] == "LPA"]
        _require("one LPA prompt with the blood-test topic only", len(lpa) == 1
                 and lpa[0]["prompt"]["topic_id"] == "lpa-blood-test" and lpa[0]["prompt"]["kind"] == "test")
        for text in (prompts.TOPICS["lpa-blood-test"]["phrase"], prompts.GUIDELINES["lpa-acc-aha-2026"]["source_phrase"],
                     lpa[0]["condition"]):
            _require("the LPA prompt text %r names no genetic test" % text,
                     not re.search(r"(?i)\b(?:genetic|genotyp\w*|dna|genome|genomic|gene test|sequenc\w*)\b", text))
        return True
    attempt("S3B10A.staged_entries_pass_the_merge_and_the_dp_gates", staged_entries_pass_the_merge_and_the_dp_gates)

    def combined_build():
        staged_pgx, staged_ft = _v030_read_json(STAGED_PGX_REL), _v030_read_json(S3B10_FT_REL)
        shipped_panel = s2_without_additions(read_nine_panel())
        combined = _staged_combined_build(staged_pgx, staged_ft)
        digest = hashlib.sha256(json.dumps(v070_stamp_back(combined), sort_keys=True,
                                           separators=(",", ":")).encode("utf-8")).hexdigest()
        _require("the combined build digest is pinned (got %s)" % digest, digest == S3B10_FT_DIGEST)
        _require("a second combined build is byte-identical", _staged_combined_build(staged_pgx, staged_ft) == combined)
        nine = shipped_panel["variants"]
        _require("the nine shipped entries are byte-identical in the combined panel",
                 [json.dumps(v, sort_keys=True) for v in combined["variants"][:len(nine)]]
                 == [json.dumps(v, sort_keys=True) for v in nine])
        tail = combined["variants"][len(nine):]
        _require("the combined panel holds the staged PGx entries, then the staged fast-track entries in order",
                 [v["rsid"] for v in tail] == [e["rsid"] for e in staged_pgx["variants"] + staged_ft["variants"]])
        for v, e in zip(tail[-len(staged_ft["variants"]):], staged_ft["variants"]):
            if e["result_type"] == "discussion_prompt":
                _require("%s: the built entry keeps its prompt object and has no tier word" % e["rsid"],
                         v["prompt"] == e["prompt"] and v["association"] == "none")
            else:
                # pin move r241 item 2: a staged carrier is built like a shipped one, from its staged evidence entry
                ev = staged_ft["evidence"][0]
                _require("%s: the built carrier has its staged evidence and no prompt object" % e["rsid"],
                         "prompt" not in v and (v["clinvar"]["significance"], v["clinvar"]["review_stars"],
                                                v["clinvar"]["review_status_text"])
                         == (ev["significance"], ev["review_stars"], ev["review_status"]))
        sys.path.insert(0, os.path.join(ROOT, "stage2"))
        annotate = importlib.import_module("annotate")
        new_types = ("pgx_gene", "discussion_prompt")
        for raw in R2E_FIXTURES:
            path = os.path.join(ROOT, "fixtures", raw)
            base = annotate.build_findings(path, shipped_panel)
            both = annotate.build_findings(path, combined)
            old = [json.dumps(f, sort_keys=True) for f in base["findings"]]
            # pin move r241 item 2: the staged carrier's finding is one of the new findings, not one of the nine
            staged_rs = {e["rsid"] for e in staged_ft["variants"]}
            new = [json.dumps(f, sort_keys=True) for f in both["findings"]
                   if f.get("result_type") not in new_types and f.get("rsid") not in staged_rs]
            _require("%s: the nine existing findings are byte-identical" % raw, old == new and len(old) == 9)
            got = [f for f in both["findings"] if f.get("result_type") == "discussion_prompt"]
            staged_prompts = [e for e in staged_ft["variants"] if e["result_type"] == "discussion_prompt"]
            _require("%s: one finding per staged prompt, each with its prompt object" % raw,
                     [f["rsid"] for f in got] == [e["rsid"] for e in staged_prompts]
                     and all(f["prompt"] == e["prompt"] for f, e in zip(got, staged_prompts)))
            carrier = [f for f in both["findings"] if f["rsid"] in staged_rs and f.get("result_type") == "carrier_status"]
            _require("%s: one finding for the staged carrier, without a prompt object" % raw,
                     [f["rsid"] for f in carrier] == ["rs113993960"] and "prompt" not in carrier[0])
        return True
    attempt("S3B10A.combined_build_keeps_the_nine_findings", combined_build)

    def shipped_files_unchanged():
        for rel, want in S3B10_SHIPPED_SHA256.items():
            with open(os.path.join(ROOT, rel), "rb") as fh:
                got = hashlib.sha256(fh.read()).hexdigest()
            _require("%s is byte-identical to the shipped file (got %s)" % (rel, got), got == want)
        _require("panel_version is 0.7.0 (release verification, v0.7.0 S4)", _v030_read_json("data/targets.release.json")["panel_version"] == "0.7.0")
        targets = _v030_read_json("data/targets.release.json")
        _require("the shipped targets hold the two merged discussion_prompt entries (r255 item 2)",
                 len([v for v in targets["variants"] if v.get("result_type") == "discussion_prompt"]) == 2)
        with open(os.path.join(ROOT, "tools", "build_panel.py"), encoding="utf-8") as fh:
            code = fh.read()
        _require("the build CLI does not read the staged fast-track file", "targets.release-fast-track" not in code)
        return True
    attempt("S3B10A.shipped_files_unchanged_and_the_build_reads_no_fast_track", shipped_files_unchanged)


def _staged_prompts_module():
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    return importlib.import_module("prompts")


def _s3b10_dpf_regexes():
    """The DPF-N-01 to DPF-N-19 regular expressions of the pinned block of docs/discussion-prompts.md."""
    with open(os.path.join(ROOT, "docs", "discussion-prompts.md"), encoding="utf-8") as fh:
        text = fh.read()
    block = re.search(r"<!-- dp-forbidden-patterns:begin -->\n(.*?)<!-- dp-forbidden-patterns:end -->", text, re.S).group(1)
    return [m.group(1) for m in re.finditer(r"^DPF-N-\d{2} [a-z-]+ (\S.*)$", block, re.M)]


# =============================================================================
# v0.5.0 S3 BUILD #10 (r233) item 2: the curation records of the fast-track and carrier-batch candidates. One T1
# decision per candidate with its reason code; the two included prompts are the staged entries; the T6 rows of the two
# prompts (a guideline row each); the T5 index rows with the guideline ids; no T2 or T3 row for a prompt; the two
# carrier candidates excluded with the inheritance rows that remain; no palindromic marker kept (the strand
# resolution table keeps its one row); the 25-row carrier batch excluded `evidence-not-in-pack`.
# =============================================================================
# rsID -> (gene, chrom, label, result type, category, effect allele, build/strand, decision, reason code)
S3B10_T1 = {
    "rs10455872": ("LPA", "6", "Lipoprotein(a) levels", "discussion_prompt", "prompt", "G", "GRCh37/forward",
                   "included", "-"),
    "rs28929474": ("SERPINA1", "14", "Alpha-one antitrypsin PiZ marker", "discussion_prompt", "prompt", "T",
                   "GRCh37/forward", "included", "-"),
    "rs3798220": ("LPA", "6", "Lipoprotein(a) levels", "trait", "trait", "C", "GRCh37/forward", "excluded",
                  "single-study"),
    "rs17580": ("SERPINA1", "14", "Alpha-one antitrypsin PiS marker", "discussion_prompt", "prompt", "A",
                "GRCh37/forward", "excluded", "guideline-not-population"),
    "rs1799945": ("HFE", "6", "Hereditary hemochromatosis iron studies", "discussion_prompt", "prompt", "G",
                  "GRCh37/forward", "excluded", "no-guideline"),
    # pin move r240 item 7: HBB rs334 is excluded `palindromic` again and flagged strand-ambiguous (supplement 3 closes the
    # missing-record gap, the strand gap of RC-1 (B) remains); was (GRCh37/forward, evidence-not-in-pack)
    "rs334": ("HBB", "11", "Sickle cell disease", "carrier_status", "carrier", "A",
              "GRCh37/forward;strand-ambiguous", "excluded", "palindromic"),
    "rs33930165": ("HBB", "11", "Hemoglobin C disease", "carrier_status", "carrier", "T", "GRCh37/forward",
                   "excluded", "inheritance-unresolved"),
    # pin move r241 item 2: supplement 3 holds the per-condition ClinVar record; CFTR is included and staged (was excluded,
    # evidence-not-in-pack)
    "rs113993960": ("CFTR", "7", "Cystic fibrosis", "carrier_status", "carrier", "D", "GRCh37/forward", "included", "-"),
    "rs61752717": ("MEFV", "16", "Familial Mediterranean fever", "risk_association", "carrier", "C",
                   "GRCh37/forward", "excluded", "inheritance-unresolved"),
    "rs28940579": ("MEFV", "16", "Familial Mediterranean fever", "risk_association", "carrier", "G",
                   "GRCh37/forward", "excluded", "inheritance-unresolved"),
    "rs28940578": ("MEFV", "16", "Familial Mediterranean fever", "risk_association", "carrier", "T",
                   "GRCh37/forward", "excluded", "inheritance-unresolved"),
    "rs104895097": ("MEFV", "16", "Familial Mediterranean fever", "risk_association", "carrier", "T",
                    "GRCh37/forward", "excluded", "inheritance-unresolved"),
    "rs28940580": ("MEFV", "16", "Familial Mediterranean fever", "risk_association", "carrier", "T",
                   "GRCh37/forward", "excluded", "inheritance-unresolved"),
    "rs104895085": ("MEFV", "16", "Familial Mediterranean fever", "risk_association", "carrier", "T",
                    "GRCh37/forward", "excluded", "inheritance-unresolved"),
    "rs671": ("ALDH2", "12", "Alcohol flush reaction", "trait", "trait", "-", "-", "excluded", "ancestry-informative"),
    "rs4988235": ("MCM6", "2", "Lactose intolerance", "trait", "trait", "-", "-", "excluded", "ancestry-informative"),
    "rs762551": ("CYP1A2", "15", "Caffeine metabolism", "trait", "trait", "-", "-", "excluded",
                 "no-independent-confirmation"),
}
# The T1 rows whose decision, result type or reason code this build changes (a named pin move each): rsID ->
# (result type, category, decision, reason code) before the change
S3B10_CHANGED_ROWS = {
    "rs10455872": ("trait", "trait", "excluded", "single-study"),
    "rs3798220": ("trait", "trait", "excluded", "no-independent-confirmation"),
    "rs28929474": ("carrier_status", "carrier", "excluded", "inheritance-unresolved"),
    "rs1799945": ("carrier_status", "carrier", "excluded", "palindromic"),
    # pin move r240 item 7: rs334 is no longer a change of this build against 4c5ec61 (it returns to excluded, palindromic)
    "rs113993960": ("carrier_status", "carrier", "excluded", "allele-not-mappable"),
    "rs671": ("trait", "trait", "excluded", "single-study"),
    "rs4988235": ("trait", "trait", "excluded", "no-independent-confirmation"),
}
# The S0 carrier batch: 25 finder rows, all excluded `evidence-not-in-pack` (the packs hold no inheritance statement
# for their genes; rs4987049 is palindromic, its (A) passes). (rsID, gene, chrom, label, effect, build/strand, VCV, gnomAD id)
S3B10_CARRIERS = (
    ('rs363811', 'FBN1', '15', 'not specified', 'T', 'GRCh37/forward', '178034', '-'),
    ('rs1799970', 'PAH', '12', 'not provided', 'G', 'GRCh37/forward', '102588', '-'),
    ('rs1801152', 'PAH', '12', 'Phenylketonuria', 'T', 'GRCh37/forward', '1810390', '-'),
    ('rs4987049', 'BRCA2', '13', 'Breast-ovarian cancer, familial, susceptibility to, 2', 'G', 'GRCh37/forward', '52916', '13-32972574-C-G'),
    ('rs28730670', 'PIK3CD', '1', 'Immunodeficiency 14', 'A', 'GRCh37/forward', '132806', '-'),
    ('rs28940289', 'ETHE1', '19', 'Ethylmalonic encephalopathy', 'A', 'GRCh37/forward', '2317', '19-44015607-G-A'),
    ('rs28942080', 'LDLR', '19', 'Hypercholesterolemia, familial, 1', 'A', 'GRCh37/forward', '3696', '19-11224419-G-A'),
    ('rs60449251', 'GFAP', '17', 'not provided', 'C', 'GRCh37/forward', '66478', '-'),
    ('rs61622935', 'GFAP', '17', 'Alexander disease', 'A', 'GRCh37/forward', '16172', '-'),
    ('rs61748478', 'VWF', '12', 'von Willebrand disease type 2N', 'C', 'GRCh37/forward', '312', '-'),
    ('rs61748485', 'VWF', '12', 'not provided', 'T', 'GRCh37/forward', '100231', '12-6143904-C-T'),
    ('rs62653012', 'RPE65', '1', 'not provided', 'C', 'GRCh37/forward', '98826', '-'),
    ('rs63749991', 'MSH2', '2', 'Lynch syndrome', 'A', 'GRCh37/forward', '91229', '-'),
    ('rs63750894', 'MSH2', '2', 'Lynch syndrome', 'G', 'GRCh37/forward', '90621', '-'),
    ('rs63751012', 'MLH1', '3', 'Lynch syndrome', 'A', 'GRCh37/forward', '89640', '-'),
    ('rs63751415', 'MLH1', '3', 'Lynch syndrome', 'G', 'GRCh37/forward', '89914', '-'),
    ('rs74602141', 'ITGA2B', '17', 'Glanzmann thrombasthenia', 'A', 'GRCh37/forward', '996196', '-'),
    ('rs77229108', 'ITGA2B', '17', 'Glanzmann thrombasthenia', 'C', 'GRCh37/forward', '996194', '-'),
    ('rs75354240', 'ITGB3', '17', 'Glanzmann thrombasthenia', 'G', 'GRCh37/forward', '996186', '-'),
    ('rs80338737', 'GATM', '15', 'Arginine:glycine amidinotransferase deficiency', 'T', 'GRCh37/forward', '7302', '-'),
    ('rs80356655', 'GCK', '7', 'Maturity-onset diabetes of the young type 2', 'A', 'GRCh37/forward', '16134', '7-44187429-G-A'),
    ('rs80356891', 'BRCA1', '17', 'Breast-ovarian cancer, familial, susceptibility to, 1', 'T', 'GRCh37/forward', '54217', '-'),
    ('rs80356907', 'BRCA1', '17', 'Breast-ovarian cancer, familial, susceptibility to, 1', 'A', 'GRCh37/forward', '54408', '-'),
    ('rs80358461', 'BRCA2', '13', 'Breast-ovarian cancer, familial, susceptibility to, 2', 'T', 'GRCh37/forward', '51194', '-'),
    ('rs104893894', 'IL7R', '5', 'Immunodeficiency 104', 'T', 'GRCh37/forward', '14843', '5-35871172-C-T')
)
S3B10_PROMPT_T6 = {
    "prompt-lpa-test": ("rs10455872", "test", "guideline:lpa-acc-aha-2026"),
    "prompt-serpina1-deeper": ("rs28929474", "deeper", "guideline:serpina1-alpha1-foundation-2016"),
}
# The pack files and hashes the carrier rows cite for the inheritance statements (supplement 2, owner-saved pages)
S3B10_PAGES = {
    "NBK1377": ("capture/owner-saved/NBK1377.html", "31d52723294a84eeb0b456c402d5d84bffccec3438ae399d66c54f314d4172c9"),
    "NBK1250": ("capture/owner-saved/NBK1250.html", "2649749ef6e998fbee004102d1e4ce61820b42a9a2aac377cfacd97e073c0fe0"),
}


def _s3b10_expected_t1():
    want = dict(S3B10_T1)
    for rs, gene, chrom, label, effect, strand, _vcv, _gn in S3B10_CARRIERS:
        want[rs] = (gene, chrom, label, "carrier_status", "carrier", effect, strand, "excluded", "evidence-not-in-pack")
    return want


def check_staged_fast_track(text, staged, registries):
    """The curation records of docs/panel-curation.md against the staged fast-track file and the registries.
    `registries` is {"TOPICS", "GUIDELINES"}. Returns the usual result list."""
    errors = []
    entries = staged.get("variants") or []
    inputs = staged.get("build_inputs") or {}
    tables = v070s2_prior_tables(doc_tables(text))  # pin move v0.7.0 S2: the pre-S2 cells
    t1 = {r["rsID"]: r for r in tables["T1"]}
    # T1: every pinned decision, cell for cell
    for rs, want in sorted(_s3b10_expected_t1().items()):
        r = t1.get(rs)
        if r is None:
            errors.append(f"t1-missing: {rs}")
            continue
        got = (r["gene"], r["chrom (GRCh37)"], r["label used in report"], r["result type"], r["category"],
               r["effect allele (fwd, GRCh37)"], r["build/strand"], r["decision"], r["reason code"])
        if got != want:
            errors.append(f"t1-differs: {rs} doc {got!r} pinned {want!r}")
    # the included prompt rows are the staged entries, and no other prompt row is included
    # pin move r241 item 2: the staged carrier's row is a staged row as well (the rows of the staged rsIDs)
    by_rs = {e.get("rsid"): e for e in entries}
    included = {rs: r for rs, r in t1.items() if (r["category"] == "prompt" or rs in by_rs) and r["decision"] == "included"}
    for rs in sorted(set(included) | set(by_rs)):
        r, e = included.get(rs), by_rs.get(rs)
        if r is None or e is None:
            errors.append(f"t1-entry-bijection: {rs} row {r is not None} entry {e is not None}")
            continue
        # r240 item 1: the result type and the strand come from the staged entry, not from constants
        want = (e.get("gene"), (inputs.get(rs) or {}).get("chromosome"), e.get("condition"), e.get("effect_allele"),
                e.get("result_type"), {"forward": "GRCh37/forward", "resolved": "GRCh37/forward;strand-resolved"}.get(e.get("strand") if isinstance(e.get("strand"), str) else None))
        got = (r["gene"], r["chrom (GRCh37)"], r["label used in report"], r["effect allele (fwd, GRCh37)"],
               r["result type"], r["build/strand"])
        if got != want:
            errors.append(f"t1-cells: {rs} doc {got!r} staged {want!r}")
        if "doc:" in r["sources (typed ids)"] or "strand-resolved" in r["build/strand"]:
            errors.append(f"t1-prompt-not-palindromic: {rs} is a non-palindromic marker and needs no strand record")
    # r240 item 1 (DP-12): the T1 sources cell of a prompt row cites the guideline ids of its staged entry, exactly; a
    # row of another kind cites none; every cited guideline is registered
    for rs, r in sorted(t1.items()):
        cited = [i for i in split_ids(r["sources (typed ids)"]) if i.startswith("guideline:")]
        for i in cited:
            if i.split(":", 1)[1] not in registries["GUIDELINES"]:
                errors.append(f"t1-guideline-unregistered: {rs} {i}")
        e = by_rs.get(rs)
        if r["category"] == "prompt" and r["decision"] == "included" and e is not None:
            want_ids = (e.get("prompt") or {}).get("source_ids") or []
            errors.extend(f"t1-guideline-missing: {rs} lacks {i}" for i in want_ids if i not in cited)
            errors.extend(f"t1-guideline-differs: {rs} cites {i}" for i in cited
                          if i not in want_ids and i.split(":", 1)[1] in registries["GUIDELINES"])
        elif cited:
            errors.append(f"t1-guideline-on-other-row: {rs} cites {', '.join(cited)}")
    # DP-4, one route: a prompt rsID has one T1 row (the table is keyed by rsID) and no health or trait evidence row
    for rs in sorted(by_rs):
        if by_rs[rs].get("result_type") == "carrier_status":
            # pin move r241 item 2: a staged carrier has its pair row (eligible, citing its staged evidence record) and its
            # autosomal recessive inheritance row; the evidence record is in its T1 sources and its T5 index
            ev = [x for x in staged.get("evidence") or [] if x.get("rsid") == rs]
            t2 = [x for x in tables["T2"] if x["rsID"] == rs]
            t3 = [x for x in tables["T3"] if x["rsID"] == rs]
            if len(ev) != 1 or len(t2) != 1 or len(t3) != 1:
                errors.append(f"carrier-rows: {rs} evidence {len(ev)}, T2 {len(t2)}, T3 {len(t3)}")
            else:
                if t2[0]["pair outcome"] != "eligible":
                    errors.append(f"carrier-pair-not-eligible: {rs} {t2[0]['pair outcome']!r}")
                if (t2[0]["matched significance"], t2[0]["stars"]) != ("P", str(ev[0].get("review_stars"))):
                    errors.append(f"carrier-pair-differs-from-evidence: {rs}")
                rid = ev[0].get("clinvar_record")
                if rid not in split_ids(t1[rs]["sources (typed ids)"]) or rid not in split_ids(
                        next((x["pack file index id"] for x in tables["T5"] if x["rsID"] == rs), "")):
                    errors.append(f"carrier-record-not-cited: {rs} {rid}")
                if t3[0]["model"] != "AR":
                    errors.append(f"carrier-not-recessive: {rs} {t3[0]['model']!r}")
            continue
        for name in ("T2", "T3"):
            if any(x["rsID"] == rs for x in tables[name]):
                errors.append(f"dp4-health-row: {rs} has a {name} row although it is a prompt")
    for rs in ("rs28929474", "rs17580", "rs1799945"):
        for name in ("T2", "T3"):
            if any(x["rsID"] == rs for x in tables[name]):
                errors.append(f"dp4-health-row: {rs} has a {name} row although it is a prompt row")
    # T6: one guideline row per included prompt, bound to the registries
    t6 = {r["row id"]: r for r in t6_rows(text) if r["category"] == "prompt"}
    if sorted(t6) != sorted(S3B10_PROMPT_T6):
        errors.append(f"t6-rows: {sorted(t6)!r}")
    for rid, (rs, kind, sid) in S3B10_PROMPT_T6.items():
        r = t6.get(rid)
        if r is None:
            continue
        if (r["rsID or gene"], r["kind"], r["source id"], r["source kind"], r["level"], r["design"]) \
                != (rs, kind, sid, "guideline", "-", "-"):
            errors.append(f"t6-cells: {rid} {r['rsID or gene']!r} {r['kind']!r} {r['source id']!r}")
        e = by_rs.get(rs)
        if e is not None and (e["prompt"]["kind"], e["prompt"]["source_ids"]) != (kind, [sid]):
            errors.append(f"t6-staged-differs: {rid}")
        if sid.split(":", 1)[1] not in registries["GUIDELINES"]:
            errors.append(f"t6-guideline-unregistered: {rid} {sid}")
    # T5: the typed id of the guideline is in the pack file index of the prompt's rsID
    t5 = {r["rsID"]: split_ids(r["pack file index id"]) for r in tables["T5"]}
    for rid, (rs, _kind, sid) in S3B10_PROMPT_T6.items():
        if sid not in t5.get(rs, []):
            errors.append(f"t5-guideline-missing: {rs} lacks {sid}")
    for rs in S3B10_T1:
        if rs not in t5 and rs in ("rs17580",):
            errors.append(f"t5-missing: {rs}")
    # the strand resolution table keeps its one row: no palindromic marker of this build is kept
    # pin move r239 item 7 (owner ruling D1): the table has no row, rs1800462 stays unresolved
    resolved = sorted(x["rsID"] for x in strand_resolution_rows(text))
    if resolved != []:
        errors.append(f"strand-rows: {resolved!r}")
    for rs, r in t1.items():
        if rs in _s3b10_expected_t1() and "strand-resolved" in r["build/strand"]:
            errors.append(f"strand-resolved-on-fast-track-row: {rs}")
    # the carrier candidates keep the inheritance rows they have, with the statement the pack holds
    t3 = {x["rsID"]: x for x in tables["T3"]}
    for rs, nbk in (("rs334", "NBK1377"), ("rs113993960", "NBK1250")):
        x = t3.get(rs)
        if x is None or x["model"] != "AR" or f"states:genereviews:{nbk}=AR" not in split_ids(x["inheritance sources (typed ids)"]):
            errors.append(f"t3-statement: {rs} lacks the AR row with the token states:genereviews:{nbk}=AR")
        page, sha = S3B10_PAGES[nbk]
        rat = t1.get(rs, {}).get("rationale", "")
        if page not in rat or sha not in rat:
            errors.append(f"t1-pack-page-not-cited: {rs} does not cite {page} and its hash")
    for rs, words in (("rs334", ("RC-1 (A)", "RCV000016574")), ("rs113993960", ("refseq:NC_000007.13:117199544-117199707", "RC-5")),
                      ("rs4987049", ("RC-1 (A)", "no inheritance")), ("rs17580", ("1g", "RC-1 (A)")),
                      ("rs1799945", ("NBK1440", "hfe-easl-2022")), ("rs10455872", ("COR 1", "blood test")),
                      ("rs28929474", ("1g", "symptomatic"))):
        rat = t1.get(rs, {}).get("rationale", "")
        for w in words:
            if w not in rat:
                errors.append(f"t1-rationale-lacks: {rs} does not say {w!r}")
    return _result(errors, len(t1))


def _s3b10_registries():
    prompts = _staged_prompts_module()
    return {"TOPICS": prompts.TOPICS, "GUIDELINES": prompts.GUIDELINES}


def _run_s3b10_curation(attempt):
    def records_match_the_staged_file():
        _clean(check_staged_fast_track(read_doc(), _v030_read_json(S3B10_FT_REL), _s3b10_registries()),
               "the fast-track curation records against the staged file")
        return True
    attempt("S3B10B.curation_records_match_the_staged_file", records_match_the_staged_file)

    def changed_rows_are_named_and_differ():
        tables = v070s2_prior_t1(doc_tables(read_doc())["T1"])  # pin move v0.7.0 S2: the pre-S2 cells
        t1 = {r["rsID"]: r for r in tables}
        for rs, old in sorted(S3B10_CHANGED_ROWS.items()):
            r = t1[rs]
            new = (r["result type"], r["category"], r["decision"], r["reason code"])
            _require("%s: the change is real (old %r, new %r)" % (rs, old, new), new != old)
        _require("every row of the carrier batch is a new row (none was in T1 at 4c5ec61)",
                 all(c[0] in t1 for c in S3B10_CARRIERS) and len(S3B10_CARRIERS) == 25)
        _require("the T1 count is the 68 rows of 4c5ec61, the prompt row of rs17580 and the 25 carrier rows: %d" % len(t1),
                 len(t1) == 68 + 1 + 25)
        return True
    attempt("S3B10B.changed_rows_are_named_and_differ", changed_rows_are_named_and_differ)

    def checker_refuses_each_defect():
        text, regs, base = read_doc(), _s3b10_registries(), _v030_read_json(S3B10_FT_REL)

        def cell(rs, col, value):
            def edit(t):
                out, hit = [], 0
                for ln in t.split("\n"):
                    c = ln.split("|")
                    if len(c) == 19 and c[1].strip() == rs and c[16].strip() in ("included", "excluded", "reserve", "deferred"):
                        c[col] = " %s " % value
                        ln, hit = "|".join(c), hit + 1
                    out.append(ln)
                assert hit == 1, (rs, hit)
                return "\n".join(out)
            return edit

        def doc_case(why, words, edit):
            errors = check_staged_fast_track(edit(text), base, regs)[0] if False else check_staged_fast_track(edit(text), base, regs)
            _require("%s: the checker reports %r in %r" % (why, words, errors), any(words in str(e) for e in errors))

        def file_case(why, words, fn):
            s = json.loads(json.dumps(base))
            fn(s)
            errors = check_staged_fast_track(text, s, regs)
            _require("%s: the checker reports %r in %r" % (why, words, errors), any(words in str(e) for e in errors))

        # pin move r240 item 7: rs334 is `palindromic` now, so the changed code is another one
        doc_case("a changed reason code (rs334)", "t1-differs: rs334", cell("rs334", 17, "evidence-not-in-pack"))
        doc_case("a changed decision (rs3798220)", "t1-differs: rs3798220", cell("rs3798220", 16, "included"))
        doc_case("an excluded prompt given the included decision (rs17580)", "t1-differs: rs17580", cell("rs17580", 16, "included"))
        doc_case("a carrier-batch row with another code (rs80356891)", "t1-differs: rs80356891", cell("rs80356891", 17, "palindromic"))
        def sub(old, new):
            def edit(text_):
                _require("the anchor %r occurs once" % old[:40], text_.count(old) == 1)
                return text_.replace(old, new, 1)
            return edit

        doc_case("a T3 row for a prompt (DP-4, one route)", "dp4-health-row: rs28929474",
                 sub("| rs33930165 | UNRESOLVED | - | - | - |", "| rs28929474 | UNRESOLVED | - | - | - |\n| rs33930165 | UNRESOLVED | - | - | - |"))
        doc_case("a T3 row for the excluded PiS prompt (DP-4, one route)", "dp4-health-row: rs17580",
                 sub("| rs33930165 | UNRESOLVED | - | - | - |", "| rs17580 | UNRESOLVED | - | - | - |\n| rs33930165 | UNRESOLVED | - | - | - |"))
        doc_case("a T6 row under another id", "t6-rows", sub("| prompt-lpa-test |", "| prompt-lpa-other |"))
        doc_case("a T6 row of another source kind", "t6-cells: prompt-lpa-test",
                 sub("| guideline:lpa-acc-aha-2026 | guideline |", "| guideline:lpa-acc-aha-2026 | clinvar |"))
        doc_case("a T5 row without the guideline id", "t5-guideline-missing: rs10455872",
                 # r240 item 1: the T1 row cites the guideline id too, so the anchor names the T5 neighbor
                 sub(";pmid:39972214;gnomad:6-161010118-A-G;guideline:lpa-acc-aha-2026 |",
                     ";pmid:39972214;gnomad:6-161010118-A-G |"))
        # pin move r239 item 7 (owner ruling D1): the table is empty, so the case adds a row instead of removing one
        doc_case("a strand resolution row added", "strand-rows",
                 sub(S3B10_RES_HEAD, S3B10_RES_HEAD + "| rs1800462 | C/G | alleles | C>G | C>G | - | - | - "
                     "| dbsnp:rs1800462;clinvar:vcv:12721 | doc:vendor-raw-data-strand | - | - |\n"))
        doc_case("a fast-track row marked strand-resolved", "strand-resolved-on-fast-track-row: rs334",
                 cell("rs334", 9, "GRCh37/forward;strand-resolved"))
        doc_case("an AR row without the pack statement token", "t3-statement: rs334", sub(";states:genereviews:NBK1377=AR", ""))
        doc_case("a rationale without the pack page hash", "t1-pack-page-not-cited: rs334",
                 sub("31d52723294a84eeb0b456c402d5d84bffccec3438ae399d66c54f314d4172c9", "-"))
        doc_case("a rationale without the CFTR page hash", "t1-pack-page-not-cited: rs113993960",
                 sub("2649749ef6e998fbee004102d1e4ce61820b42a9a2aac377cfacd97e073c0fe0", "-"))
        # r241 item 2: the checker holds the staged carrier to its own records
        doc_case("a staged carrier row that is not included (CFTR)", "t1-differs: rs113993960", cell("rs113993960", 16, "excluded"))
        doc_case("a staged carrier whose T2 pair is not eligible", "carrier-pair-not-eligible: rs113993960",
                 sub("7105=D/match/P/4 | - | eligible |", "7105=D/match/P/4 | - | excluded:insufficient-review-status |"))
        doc_case("a staged carrier whose T2 stars differ from the staged evidence", "carrier-pair-differs-from-evidence: rs113993960",
                 sub("| 7105 | P | practice guideline | 4 | 7105=D/match/P/4 |", "| 7105 | P | practice guideline | 3 | 7105=D/match/P/4 |"))
        doc_case("a staged carrier without a T2 row", "carrier-rows: rs113993960",
                 sub("| rs113993960 | D | Cystic fibrosis | 7105 |", "| rs113993961 | D | Cystic fibrosis | 7105 |"))
        doc_case("a staged carrier whose T3 model is not recessive", "carrier-not-recessive: rs113993960",
                 sub("| rs113993960 | AR | one copy: carrier |", "| rs113993960 | AD | one copy: carrier |"))
        doc_case("a staged carrier whose T1 row does not cite the evidence record", "carrier-record-not-cited: rs113993960",
                 sub("clinvar:vcv:7105;clinvar:rcv:RCV000007523;gnomad:7-117199644-ATCT-A", "clinvar:vcv:7105;gnomad:7-117199644-ATCT-A"))
        file_case("a staged carrier whose evidence names another record", "carrier-record-not-cited: rs113993960",
                  lambda s: s["evidence"][0].update(clinvar_record="clinvar:rcv:RCV009999999"))
        file_case("a staged carrier without its evidence entry", "carrier-rows: rs113993960", lambda s: s["evidence"].clear())
        doc_case("a PiZ rationale without the population judgment", "t1-rationale-lacks: rs28929474",
                 cell("rs28929474", 14, "strand: non-palindromic C/T"))
        doc_case("a prompt row that is no longer included", "t1-entry-bijection: rs10455872", cell("rs10455872", 16, "excluded"))
        doc_case("an excluded carrier given the included decision (rs334)", "t1-differs: rs334", cell("rs334", 16, "included"))
        file_case("a staged entry without its T1 row", "t1-entry-bijection", lambda s: s["variants"].append(
            dict(s["variants"][0], rsid="rs9399999")))
        file_case("a staged entry that differs from its row", "t1-cells", lambda s: s["variants"][0].update(effect_allele="A"))
        file_case("a staged prompt of another kind than its T6 row", "t6-staged-differs",
                  lambda s: s["variants"][0]["prompt"].update(kind="deeper"))
        return True
    attempt("S3B10B.checker_refuses_each_defect", checker_refuses_each_defect)

    def provenance_block_names_the_v050_packs():
        body = section_body(read_doc(), "Provenance block") or ""
        # pin move r241 item 2: supplement 3 is a pack of the staged carrier's evidence, so the block records it as well
        for pack, digest, entries in STAGED_PGX_PACKS + (R241_SUPP3,):
            _require("the Provenance block names %s" % pack, ("`%s`" % pack) in body)
            _require("the Provenance block records the manifest digest of %s" % pack, digest in body)
            _require("the Provenance block records the entry count of %s" % pack, ("(%d entries)" % entries) in body)
        for name in ("data/targets.release-pgx.json", "data/targets.release-fast-track.json"):
            _require("the Provenance block names the staged file %s" % name, ("`%s`" % name) in body)
        _require("the Provenance block records the guideline hashes, never guideline text",
                 "cfda83a04ad520191ad1705e609d64430330878cd7030d6fd65a45f1d73b45cb" in body
                 and "c01c7d2d21c2eeb1e1875ffa6286897705248fe8ede2ff45baebdc21835875e5" in body)
        return True
    attempt("S3B10B.provenance_block_names_the_v050_packs", provenance_block_names_the_v050_packs)


# =============================================================================
# v0.5.0 S3 BUILD #10 (r233) item 4: the synthetic end-to-end of the staged fast-track entries. Invented raw files run
# through a temporary combined panel (the nine shipped entries, the staged PGx entries and the staged fast-track
# entries), the annotator, the template IR and the report validator: a detected prompt marker (one and two copies), a
# not-detected marker (no prompt), a missing marker, a no-call and an uninterpretable call. The wording lists over every
# prompt sentence these findings produce are gated in tests/test_contracts.py (S3B10W).
# =============================================================================
S3B10_E2E_FIXTURES = ("raw.fast-track.synthetic.txt", "raw.fast-track.states.synthetic.txt")
# case -> (fixture, [(old, new) genotype edits], {rsID: (state, call zygosity)})
S3B10_E2E_CASES = {
    "detected-one-copy": (0, [], {"rs10455872": ("detected", "het"), "rs28929474": ("detected", "het")}),
    "detected-two-copies": (0, [("A\tG\n", "G\tG\n"), ("C\tT\n", "T\tT\n")],
                            {"rs10455872": ("detected", "hom_alt"), "rs28929474": ("detected", "hom_alt")}),
    "not-detected-and-missing": (1, [], {"rs10455872": ("covered_reference", "hom_ref"),
                                         "rs28929474": ("not_covered", None)}),
    "no-call": (0, [("A\tG\n", "0\t0\n"), ("C\tT\n", "0\t0\n")],
                {"rs10455872": ("covered_nocall", "unknown"), "rs28929474": ("covered_nocall", "unknown")}),
    "uninterpretable": (0, [("A\tG\n", "A\tQ\n"), ("C\tT\n", "C\tQ\n")],
                        {"rs10455872": ("covered_uninterpretable", "unknown"),
                         "rs28929474": ("covered_uninterpretable", "unknown")}),
}


def s3b10_e2e_docs():
    """case -> the findings document of the invented raw file of that case, built on the combined panel."""
    sys.path.insert(0, os.path.join(ROOT, "stage2"))
    annotate = importlib.import_module("annotate")
    combined = _staged_combined_build(_v030_read_json(STAGED_PGX_REL), _v030_read_json(S3B10_FT_REL))
    out = {}
    directory = tempfile.mkdtemp(prefix="s3b10-e2e-")
    try:
        for case, (fixture, edits, _expect) in S3B10_E2E_CASES.items():
            path = os.path.join(ROOT, "fixtures", S3B10_E2E_FIXTURES[fixture])
            _require("the invented raw file %s exists" % S3B10_E2E_FIXTURES[fixture], os.path.exists(path))
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
            _require("the raw file says it is invented", text.startswith("#Invented synthetic raw data"))
            for old, new in edits:
                _require("the edit %r applies once in %s" % (old, case), text.count(old) == 1)
                text = text.replace(old, new)
            raw = os.path.join(directory, case + ".txt")
            with open(raw, "w", encoding="utf-8") as fh:
                fh.write(text)
            out[case] = annotate.build_findings(raw, combined, {})
    finally:
        shutil.rmtree(directory)
    return out


def _run_s3b10_e2e(attempt):
    def staged_end_to_end():
        sys.path.insert(0, os.path.join(ROOT, "stage3"))
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        stage3_run = importlib.import_module("run")
        validate_report = importlib.import_module("validate_report")
        # pin move r241 item 2: the prompts of the staged file (its carrier entry is covered by R241.cftr_end_to_end_states)
        staged = {e["rsid"]: e for e in _v030_read_json(S3B10_FT_REL)["variants"] if e["result_type"] == "discussion_prompt"}
        docs = s3b10_e2e_docs()
        _require("every case ran: %r" % sorted(docs), sorted(docs) == sorted(S3B10_E2E_CASES))
        for case, doc in docs.items():
            prompts = {f["rsid"]: f for f in doc["findings"] if f.get("result_type") == "discussion_prompt"}
            _require("%s: one finding per staged prompt: %r" % (case, sorted(prompts)), sorted(prompts) == sorted(staged))
            _require("%s: the document declares schema 1.3.0 (a new type is present)" % case,
                     doc.get("schema_version") == "1.3.0")
            for rs, (state, zyg) in S3B10_E2E_CASES[case][2].items():
                f = prompts[rs]
                got = (f["state"], (f.get("call") or {}).get("zygosity"))
                _require("%s %s: %r, want %r" % (case, rs, got, (state, zyg)), got == (state, zyg))
                _require("%s %s: the prompt object is the staged one" % (case, rs), f["prompt"] == staged[rs]["prompt"])
                _require("%s %s: no tier word, association none" % (case, rs), f["evidence"]["association"] == "none")
                _require("%s %s: the label and gene are the staged ones" % (case, rs),
                         (f["condition"], f["gene"]) == (staged[rs]["condition"], staged[rs]["gene"]))
            directory = tempfile.mkdtemp(prefix="s3b10-e2e-doc-")
            try:
                fp = os.path.join(directory, "findings.json")
                with open(fp, "w", encoding="utf-8") as fh:
                    json.dump(doc, fh, indent=2)
                report = stage3_run.template_ir(doc, stage3_run.sha256_file(fp))
                errors, _ = validate_report.check(fp, report, findings=doc)
                try:
                    import jsonschema
                except ImportError:
                    jsonschema = None
                if jsonschema is not None:
                    with open(os.path.join(ROOT, "schema", "findings.schema.json"), encoding="utf-8") as fh:
                        jsonschema.validate(doc, json.load(fh))
            finally:
                shutil.rmtree(directory)
            _require("%s: the template report validates: %r" % (case, errors), errors == [])
            sections = {s["section_id"]: s for s in report["sections"]}
            _require("%s: the report has the discussion-prompt section" % case, "s_discussion_prompts" in sections)
            texts = [c.get("text") or "" for c in sections["s_discussion_prompts"]["claims"]]
            _require("%s: one claim per prompt finding" % case, len(texts) == len(staged))
            for rs, e in staged.items():
                f = next(x for x in doc["findings"] if x.get("rsid") == rs)
                mine = [t for t in texts if t.startswith(e["condition"])]
                _require("%s %s: one claim opens with the label" % (case, rs), len(mine) == 1)
                if f["state"] != "detected":
                    _require("%s %s: a non-detected marker carries no prompt sentence (DP-10)" % (case, rs),
                             "ask about" not in mine[0] and "question to bring" not in mine[0])
        return True
    attempt("S3B10E.staged_end_to_end_through_the_validator", staged_end_to_end)


def _run_s3b9_r1(attempt):
    """r232 owner ruling R1: a gene-level PGx T1 row (rsID cell a gene symbol equal to its gene cell, category `pgx`,
    decision `excluded` or `deferred`) may carry `-` in the chromosome, build/strand and effect-allele cells; every other
    row keeps every requirement. Gene symbols here are invented."""
    header = {"genome_build": "GRCh37", "strand": "forward"}
    cells = (("chrom", "chrom-malformed", lambda rows: check_chromosomes(rows, [])),
             ("bs", "build-cell", lambda rows: check_build(header, rows)),
             ("allele", "allele-invalid", lambda rows: check_effect_alleles(rows, [])))

    def gene_row(sym="TESTG7", dec="deferred", code="-", **kw):
        base = dict(rsid=sym, gene=sym, chrom="-", label=sym + " pharmacogenomics", rt="pgx_gene", cat="pgx",
                    allele="-", meaning="not applicable", bs="-", src="-", date="-", dec=dec, code=code)
        base.update(kw)
        return _t1(**base)

    def gene_level_rows_accept_dash_cells():
        for sym in ("TESTG7", "HLA-Z9"):
            for dec, code in (("deferred", "-"), ("excluded", "owner-declined")):
                row = gene_row(sym, dec, code)
                for name, _, check in cells:
                    _clean(check([row]), "%s %s gene-level row, %s cell `-`" % (sym, dec, name))
                _clean(check_decisions([row]), "%s %s gene-level row reason code" % (sym, dec))
        row = gene_row("TESTG7", "deferred", "-", chrom="19")
        for name, _, check in cells:
            _clean(check([row]), "a gene-level row with a chromosome from a gene record, %s cell" % name)
        return True
    attempt("S3B9R1.gene_level_rows_accept_dash_cells", gene_level_rows_accept_dash_cells)

    def marker_row_needs_every_cell():
        for dec, code in (("deferred", "-"), ("included", "-"), ("reserve", "-")):
            for name, err, check in cells:
                row = gene_row("TESTG7", dec, code, rsid="rs9300011", chrom="1", bs="GRCh37/forward", allele="A")
                row[SHORT[name]] = "-"
                _has(check([row]), err, "a %s pgx marker row with `-` in its %s cell" % (dec, name))
        row = gene_row("TESTG7", "excluded", "owner-declined", rsid="rs9300011")
        _has(check_chromosomes([row], []), "chrom-malformed", "an excluded pgx marker row with chromosome `-`")
        row = gene_row("TESTG7", "deferred", "-", rsid="TESTG8")
        for name, err, check in cells:
            _has(check([row]), err, "a row whose rsID cell is a symbol other than its gene, %s cell" % name)
        return True
    attempt("S3B9R1.marker_row_needs_every_cell", marker_row_needs_every_cell)

    def included_gene_level_row_refused():
        for dec in ("included", "reserve"):
            for name, err, check in cells:
                row = gene_row("TESTG7", dec, "-", chrom="1", bs="GRCh37/forward", allele="A")
                row[SHORT[name]] = "-"
                _has(check([row]), err, "a gene-level row with decision %s and `-` in its %s cell" % (dec, name))
        return True
    attempt("S3B9R1.included_gene_level_row_refused", included_gene_level_row_refused)

    def other_category_gene_level_row_refused():
        for cat, rt in (("carrier", "carrier_status"), ("trait", "trait"), ("disease", "disease_association")):
            for name, err, check in cells:
                row = gene_row("TESTG7", "deferred", "-", cat=cat, rt=rt, chrom="1", bs="GRCh37/forward", allele="A")
                row[SHORT[name]] = "-"
                _has(check([row]), err, "a deferred %s gene-level row with `-` in its %s cell" % (cat, name))
            row = gene_row("TESTG7", "excluded", "owner-declined", cat=cat, rt=rt)
            _has(check_chromosomes([row], []), "chrom-malformed", "an excluded %s gene-level row, chromosome `-`" % cat)
        return True
    attempt("S3B9R1.other_category_gene_level_row_refused", other_category_gene_level_row_refused)

    def gene_level_reason_codes():
        _clean(check_decisions([gene_row(dec="deferred", code="-")]), "a deferred gene-level row with a dash")
        _has(check_decisions([gene_row(dec="deferred", code="owner-declined")]), "reason-on-kept-row",
             "a deferred gene-level row carries no reason code")
        _clean(check_decisions([gene_row(dec="excluded", code="owner-declined")]), "an excluded gene-level row, closed code")
        _has(check_decisions([gene_row(dec="excluded", code="-")]), "reason-missing",
             "an excluded gene-level row needs a reason code")
        _has(check_decisions([gene_row(dec="excluded", code="made-up-code")]), "reason-unknown",
             "an excluded gene-level row needs a code from the closed list")
        return True
    attempt("S3B9R1.gene_level_reason_codes", gene_level_reason_codes)

    def t1_section_records_the_exception():
        body = (section_body(read_doc(), "T1 Decision table") or "").replace("\n", " ")
        _require("the T1 section carries the amendment marker r232-R1", "(amended: r232-R1)" in body)
        _require("the T1 section states the gene-level exception for the three cells",
                 re.search(r"gene-level[^.]*`pgx`[^.]*`excluded` or `deferred`", body) is not None
                 and all(c in body for c in ("`chrom (GRCh37)`", "`build/strand`", "`effect allele (fwd, GRCh37)`")))
        return True
    attempt("S3B9R1.t1_section_records_the_gene_level_exception", t1_section_records_the_exception)


def _run_s3b8_codes(attempt):
    """BUILD r224 item 1 (D-B, survey S-2): nine reason codes and the decision value `deferred`; the list stays closed."""
    def real_doc_lists_each_new_code_with_a_meaning():
        body = section_body(read_doc(), "Reason codes")
        for code in S3B8_REASON_CODES:
            hit = re.search(r"^- `%s` \((.{20,})\)$" % re.escape(code), body, re.M)
            _require("the Reason codes section gives %r a parenthesized meaning" % code, hit is not None)
        return True
    attempt("S3B8.reason_codes_each_new_code_listed_with_meaning", real_doc_lists_each_new_code_with_a_meaning)


    def new_codes_accepted_and_unlisted_refused():
        _require("existing codes are unchanged", REASON_CODES[:19] == (
            "conflicting-evidence", "single-study", "palindromic", "unclear-allele", "not-assayable",
            "label-mismatch", "ancestry-informative", "owner-declined", "non-autosomal-out-of-scope",
            "allele-not-mappable", "no-allele-condition-match", "ineligible-significance",
            "insufficient-review-status", "inheritance-unresolved", "inheritance-out-of-scope",
            "no-independent-confirmation", "evidence-not-in-pack", "proxy-only", "ancestry-unrecorded"))
        good = "## Reason codes\n\n" + "\n".join(f"- `{c}`" for c in REASON_CODES) + "\n"
        for code in S3B8_REASON_CODES:
            _clean(check_decisions([_t1(rsid="rs9300001", dec="excluded", code=code)]), code)
            _has(check_reason_code_list(good.replace(f"- `{code}`\n", "")), code, f"doc list lacks {code}")
            _has(check_decisions([_t1(rsid="rs9300001", dec="excluded", code=code + "x")]), "reason-unknown", "typo")
        _has(check_reason_code_list(good + "- `not-in-the-list`\n"), "not-in-the-list", "an unlisted code is refused")
        _has(check_decisions([_t1(rsid="rs9300001", dec="excluded", code="cpic-level-below-bar")]), "reason-unknown",
             "a T6 evaluation outcome is not a T1 reason code")
        return True
    attempt("S3B8.reason_codes_new_accepted_unlisted_refused", new_codes_accepted_and_unlisted_refused)

    def deferred_decision():
        _require("`deferred` is a decision value", "deferred" in DECISIONS and len(DECISIONS) == 4)
        _clean(check_decisions([_t1(rsid="rs9300002", dec="deferred", code="-")]), "deferred with a dash")
        _has(check_decisions([_t1(rsid="rs9300002", dec="deferred", code="proxy-marker")]), "reason-on-kept-row",
             "a deferred row carries no reason code")
        _has(check_decisions([_t1(rsid="rs9300002", dec="Deferred", code="-")]), "decision-invalid", "exact value")
        _has(check_decisions([_t1(rsid="rs9300002", dec="postponed", code="-")]), "decision-invalid", "closed list")
        body = section_body(read_doc(), "T1 Decision table") or ""
        _require("the T1 section states the decision values with `deferred` and a dash reason",
                 re.search(r"`deferred`[^\n]*(?:dash|`-`)", body.replace("\n", " ")) is not None)
        return True
    attempt("S3B8.decision_deferred_value", deferred_decision)


# =============================================================================
# v0.5.0 S3 FIX r239 (round 1 for BUILD #9): the paired code review r235 and r237 findings in the PGx curation.
# =============================================================================
R239_SUPERSET = {
    # AL-061: the CPIC source alleles that carry the tested letters of a T7 allele (and nothing else the array tests),
    # mapped to that T7 allele; CYP2C19 *4 by its ambiguity code (Y) at rs12248560
    "CYP2C19": {"*4": "*17", "*44": "*17", "*45": "*17"},
    "CYP2C9": {"*18": "*3", "*35": "*2", "*61": "*2", "*68": "*3", "*92": "*2"},
}


def _read_limits():
    with open(os.path.join(ROOT, "docs", "accepted-limits.md"), encoding="utf-8") as fh:
        return fh.read()


def _r239_haplotype():
    sys.path.insert(0, os.path.join(ROOT, "stage2"))
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    return importlib.import_module("haplotype")


def _r239_call(gene, calls, table=None):
    table = table or _v030_read_json(STAGED_PGX_REL)["pgx"]["genes"][gene]
    cls = "single" if gene in ("DPYD", "SLCO1B1", "ABCG2", "NUDT15") else "haplotype"
    extra = {k: table[k] for k in ("superset_alleles", "unresolved_markers") if k in table}
    return _r239_haplotype().call_gene(gene, cls, table["t7"], calls, table.get("t8") or [],
                                       allele_functions=table.get("allele_functions"), **extra)


def _r239_det(zyg):
    return {"state": "detected", "zygosity": zyg, "strand": "forward"}


_R239_REF = {"state": "covered_reference", "zygosity": "hom_ref", "strand": "forward"}


def _run_r239_fix(attempt):
    def f12_superset_map_staged():
        """F12: the staged haplotype genes carry the CPIC source alleles that share a T7 allele's tested letters."""
        genes = _v030_read_json(STAGED_PGX_REL)["pgx"]["genes"]
        got = {g: t.get("superset_alleles") for g, t in genes.items() if t.get("superset_alleles")}
        _require("the staged superset maps are %r, got %r" % (R239_SUPERSET, got), got == R239_SUPERSET)
        _require("every staged table records its superset map (empty when no source allele shares a tested letter)",
                 all(isinstance(t.get("superset_alleles"), dict) for t in genes.values()))
        row = next(ln for ln in _read_limits().split("\n") if ln.startswith("| AL-061 |"))
        for gene, alts in R239_SUPERSET.items():
            for name in alts:
                _require("AL-061 names %s %s" % (gene, name), "`%s`" % name in row)
        return True
    attempt("R239.F12_superset_map_staged", f12_superset_map_staged)

    def f12_cyp2c9_star35():
        """F12 (Sol r235): rs1799853 T/T with rs1057910 A/A fits *2/*2 (intermediate) and *35/*35 (poor): the marker
        stays detected, no allele is named and no term is given; no medicine is common to every reading."""
        calls = {"rs1799853": _r239_det("hom_alt"), "rs1057910": dict(_R239_REF)}
        r = _r239_call("CYP2C9", calls)
        p = r["pgx"]
        _require("the marker stays detected", p["detected_markers"] == ["rs1799853"] and r["state"] == "detected")
        _require("no allele is named: %r" % p["alleles_detected"], p["alleles_detected"] == [])
        _require("no term: %r" % p["phenotype_term"], p["phenotype_term"] is None)
        _require("the result is unphased-ambiguous", p["phasing"] == "unphased_ambiguous")
        _require("the readings hold *35/*35: %r" % r["consistent_diplotypes"], ("*35", "*35") in r["consistent_diplotypes"])
        table = _v030_read_json(STAGED_PGX_REL)["pgx"]["genes"]["CYP2C9"]
        _require("no medicine is actionable in every reading", _r239_haplotype().ambiguous_drugs(
            "CYP2C9", table["t7"], r["consistent_diplotypes"], table["pairs"]) == [])
        return True
    attempt("R239.F12_cyp2c9_star2_star35_withheld", f12_cyp2c9_star35)

    def f12_other_superset_cases():
        """F12: every detection of a marker shared with a source superset allele withholds the name and the term;
        markers without one keep both."""
        cases = [
            ("CYP2C9", {"rs1799853": _r239_det("het"), "rs1057910": dict(_R239_REF)}, [], None),
            ("CYP2C9", {"rs1799853": dict(_R239_REF), "rs1057910": _r239_det("het")}, [], None),
            ("CYP2C9", {"rs1799853": dict(_R239_REF), "rs1057910": _r239_det("hom_alt")}, [], None),
            ("CYP2C9", {"rs1799853": _r239_det("het"), "rs1057910": _r239_det("het")}, [], None),
            ("CYP2C19", {"rs4244285": dict(_R239_REF), "rs4986893": dict(_R239_REF), "rs12248560": _r239_det("het")},
             [], None),
            ("CYP2C19", {"rs4244285": dict(_R239_REF), "rs4986893": dict(_R239_REF),
                         "rs12248560": _r239_det("hom_alt")}, [], None),
            ("CYP2C19", {"rs4244285": _r239_det("het"), "rs4986893": dict(_R239_REF), "rs12248560": _r239_det("het")},
             ["*2"], None),
            # no superset allele shares rs4244285 or rs4986893: the name and the term stay
            ("CYP2C19", {"rs4244285": _r239_det("het"), "rs4986893": dict(_R239_REF), "rs12248560": dict(_R239_REF)},
             ["*2"], "intermediate metabolizer"),
            ("CYP2C19", {"rs4244285": _r239_det("het"), "rs4986893": _r239_det("het"), "rs12248560": dict(_R239_REF)},
             ["*2", "*3"], "poor metabolizer"),
        ]
        for gene, calls, alleles, term in cases:
            p = _r239_call(gene, calls)["pgx"]
            got = (p["alleles_detected"], p["phenotype_term"])
            _require("%s %r: %r, want %r" % (gene, calls, got, (alleles, term)), got == (alleles, term))
        return True
    attempt("R239.F12_superset_cases", f12_other_superset_cases)

    def f12_assembled_finding():
        """F12 end to end: the invented raw file with rs1799853 T/T through the combined panel and the annotator gives
        the CYP2C9 finding with the detected marker, no named allele, no term and no medicine."""
        sys.path.insert(0, os.path.join(ROOT, "stage2"))
        annotate = importlib.import_module("annotate")
        with open(os.path.join(ROOT, "fixtures", STAGED_E2E_FIXTURE), encoding="utf-8") as fh:
            text = fh.read()
        text, n = re.subn(r"^rs1799853\t10\t96702047\tC\tC$", "rs1799853\t10\t96702047\tT\tT", text, flags=re.M)
        _require("the fixture line was rewritten once", n == 1)
        combined = _staged_combined_build(_v030_read_json(STAGED_PGX_REL))
        directory = tempfile.mkdtemp(prefix="r239-f12-")
        try:
            raw = os.path.join(directory, "raw.synthetic.txt")
            with open(raw, "w", encoding="utf-8") as fh:
                fh.write(text)
            doc = annotate.build_findings(raw, combined, {})
        finally:
            shutil.rmtree(directory)
        f = next(x for x in doc["findings"] if x.get("result_type") == "pgx_gene" and x["gene"] == "CYP2C9")
        p = f["pgx"]
        got = (f["state"], p["detected_markers"], p["alleles_detected"], p["phenotype_term"], p["phasing"],
               p.get("ambiguous_drugs"))
        _require("CYP2C9 assembled: %r" % (got,),
                 got == ("detected", ["rs1799853"], [], None, "unphased_ambiguous", None))
        return True
    attempt("R239.F12_assembled_finding", f12_assembled_finding)

    def f12_superset_map_refusals():
        """F12: the caller and the build refuse a malformed superset map; an invented table shows the rule."""
        h = _r239_haplotype()
        table = _v030_read_json(STAGED_PGX_REL)["pgx"]["genes"]["CYP2C9"]
        bad = [("a list", ["*35"]), ("*1", {"*1": "*2"}), ("a T7 allele", {"*3": "*2"}), ("a padded name", {"*35 ": "*2"}),
               ("an unknown T7 allele", {"*35": "*4"}), ("a non-string target", {"*35": 2})]
        for label, value in bad:
            try:
                h.call_gene("CYP2C9", "haplotype", table["t7"], {}, table["t8"], superset_alleles=value)
            except ValueError:
                continue
            raise AssertionError("the caller accepted %s as a superset map" % label)
        single = _v030_read_json(STAGED_PGX_REL)["pgx"]["genes"]["NUDT15"]
        try:
            h.call_gene("NUDT15", "single", single["t7"], {}, [], superset_alleles={"*2": "*3"})
        except ValueError:
            pass
        else:
            raise AssertionError("a single-marker gene accepted a superset allele")
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        merge = importlib.import_module("build_panel").merge_staged_pgx
        staged = _v030_read_json(STAGED_PGX_REL)
        staged["pgx"]["genes"]["CYP2C9"]["superset_alleles"] = {"*35": "*7"}
        try:
            merge(r255_nine_targets(), r255_nine_evidence(),
                  staged)
        except ValueError as exc:
            _require("the merge names the superset map: %s" % exc, "superset" in str(exc))
        else:
            raise AssertionError("the staged merge accepted a superset allele naming no T7 allele")
        # invented two-marker table: allele X (M1), Y (M2); superset S carries M1's letter
        rows = [{"gene": "CYP2C9", "rsid": rs, "allele_name": n, "effect_allele": "T",
                 "strand_reconciliation": "orientation:same;dbsnp:%s;guideline:cpic-cyp2c9-alleles" % rs,
                 "function_term": "No function", "phenotype_contribution": "x", "actionable_drugs": "-",
                 "source_id": "guideline:cpic-cyp2c9-alleles", "license_confirmed": "yes", "retrieved": "2026-01-01"}
                for rs, n in (("rs9000001", "*2"), ("rs9000002", "*3"))]
        t8 = [{"gene": "CYP2C9", "alleles": a, "term": t, "source_id": "guideline:cpic-cyp2c9-alleles"}
              for a, t in ((["*2"], "intermediate metabolizer"), (["*3"], "intermediate metabolizer"))]
        calls = {"rs9000001": {"state": "covered_reference"}, "rs9000002": _r239_det("het")}
        plain = h.call_gene("CYP2C9", "haplotype", rows, calls, t8)["pgx"]
        _require("without a superset allele of *3 the name and the term stay",
                 (plain["alleles_detected"], plain["phenotype_term"]) == (["*3"], "intermediate metabolizer"))
        withs = h.call_gene("CYP2C9", "haplotype", rows, calls, t8, superset_alleles={"*35": "*2"})["pgx"]
        _require("a superset allele of another allele changes nothing",
                 (withs["alleles_detected"], withs["phenotype_term"]) == (["*3"], "intermediate metabolizer"))
        both = h.call_gene("CYP2C9", "haplotype", rows, calls, t8, superset_alleles={"*68": "*3"})
        _require("a superset allele of *3 withholds both: %r" % (both["pgx"],),
                 (both["pgx"]["alleles_detected"], both["pgx"]["phenotype_term"], both["pgx"]["phasing"])
                 == ([], None, "unphased_ambiguous") and both["consistent_diplotypes"] == [("*3",), ("*68",)])
        return True
    attempt("R239.F12_superset_map_refusals", f12_superset_map_refusals)

    def _merge_refuses(edit, token, label):
        staged = _v030_read_json(STAGED_PGX_REL)
        edit(staged)
        try:
            _s3b9_merge()(r255_nine_targets(),
                          r255_nine_evidence(), staged)
        except ValueError as exc:
            _require("%s: the refusal names %r: %s" % (label, token, exc), token in str(exc))
            return
        raise AssertionError("the staged merge accepted %s" % label)

    def _t7(staged, gene, allele):
        return next(r for r in staged["pgx"]["genes"][gene]["t7"] if r["allele_name"] == allele)

    def f1_actionable_needs_the_allele_key():
        """F1 (Sol r235): a medicine is actionable for a T7 row only when the curated derivation for that allele's
        result key supports it; a gene-level pair is not enough. Insertion and omission are both refused."""
        def add_clopidogrel(s):
            _t7(s, "CYP2C19", "*17")["actionable_drugs"] += ",clopidogrel"
        _merge_refuses(add_clopidogrel, "actionable recommendation", "clopidogrel for CYP2C19 *17")

        def drop_voriconazole(s):
            row = _t7(s, "CYP2C19", "*17")
            row["actionable_drugs"] = ",".join(d for d in row["actionable_drugs"].split(",") if d != "voriconazole")
        _merge_refuses(drop_voriconazole, "actionable recommendation", "voriconazole dropped from CYP2C19 *17")

        def reorder(s):
            row = _t7(s, "CYP2C9", "*2")
            row["actionable_drugs"] = "meloxicam,fluvastatin"
        _merge_refuses(reorder, "actionable recommendation", "a reordered cell")

        def dash(s):
            _t7(s, "NUDT15", "*3")["actionable_drugs"] = "-"
        _merge_refuses(dash, "actionable recommendation", "a dash for NUDT15 *3")
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        prompts = importlib.import_module("prompts")
        table = getattr(prompts, "PGX_ACTIONABLE", None)
        _require("tools/prompts.py has the PGX_ACTIONABLE registry", isinstance(table, dict))
        staged = _v030_read_json(STAGED_PGX_REL)
        want = {(g, r["rsid"], r["allele_name"]): tuple([] if r["actionable_drugs"] == "-"
                                                        else r["actionable_drugs"].split(","))
                for g, t in staged["pgx"]["genes"].items() for r in t["t7"]}
        _require("the registry is the staged T7 cells, key for key", table == want)
        _require("CYP2C19 *17 is not actionable for clopidogrel",
                 "clopidogrel" not in table[("CYP2C19", "rs12248560", "*17")])
        return True
    attempt("R239.F1_actionable_needs_the_allele_key", f1_actionable_needs_the_allele_key)

    def f6_no_function_needs_every_verified_carrier():
        """F6 (Sol r235): a labelled marker asserts No function only when its carrier list holds every verified
        carrier; dropping *40 (Uncertain function) from SLCO1B1's list while its function stays recorded is refused."""
        def drop40(s):
            row = s["pgx"]["genes"]["SLCO1B1"]["t7"][0]
            row["function_term"] = "No function"
            row["source_alleles"] = "*5;*15;*47"
        _merge_refuses(drop40, "unverified carrier list", "SLCO1B1 No function without *40")
        h = _r239_haplotype()
        row = dict(_v030_read_json(STAGED_PGX_REL)["pgx"]["genes"]["SLCO1B1"]["t7"][0],
                   function_term="No function", source_alleles="*5;*15;*47")
        funcs = {"*5": "No function", "*15": "No function", "*40": "Uncertain function", "*47": "No function"}
        _require("the label check names the omitted carrier: %r" % h.label_function_problems(row, funcs),
                 h.label_function_problems(row, funcs) == ["t7-label-function-carriers"])
        unanimous = dict(funcs, **{"*40": "No function"})
        _require("an omitted carrier is refused even when its function is No function",
                 h.label_function_problems(row, unanimous) == ["t7-label-function-carriers"])
        _require("the full verified list with every carrier No function passes",
                 h.label_function_problems(dict(row, source_alleles="*5;*15;*40;*47"), unanimous) == [])
        return True
    attempt("R239.F6_no_function_needs_every_verified_carrier", f6_no_function_needs_every_verified_carrier)

    def f7_dash_only_without_a_gene_record():
        """F7 (Sol r235): a gene-level PGx row takes a chromosome dash only when the frozen packs hold no gene record for
        it (CYP2D6 and HLA-B, ruling R1); CYP2B6, whose record gives chromosome 19, is refused with a dash."""
        rows = {r["rsID"]: r for r in doc_tables(read_doc())["T1"]}
        _has(check_chromosomes([dict(rows["CYP2B6"], **{"chrom (GRCh37)": "-"})], []), "chrom-malformed",
             "CYP2B6 with a dash although the pack holds chromosome 19")
        _has(check_chromosomes([dict(rows["G6PD"], **{"chrom (GRCh37)": "-"})], []), "chrom-malformed",
             "G6PD with a dash although the pack holds its gene record")
        for gene in ("CYP2D6", "HLA-B"):
            _clean(check_chromosomes([rows[gene]], []), "%s keeps its dash (no gene record in the packs)" % gene)
        _clean(check_chromosomes([rows["CYP2B6"]], []), "CYP2B6 with chromosome 19")
        for gene, chrom in R1_GENE_RECORDS.items():
            row = dict(rows["CYP2D6"], **{"rsID": gene, "gene": gene})
            _has(check_chromosomes([row], []), "chrom-malformed", "%s (gene record on %s) with a dash" % (gene, chrom))
        t1 = {r["rsID"]: r for r in doc_tables(read_doc())["T1"] if gene_level_pgx_row(r)}
        for gene, r in t1.items():
            _require("%s: a gene-level row's chromosome is its gene record's, or a dash without one" % gene,
                     r["chrom (GRCh37)"] == R1_GENE_RECORDS.get(gene, "-"))
        return True
    attempt("R239.F7_dash_only_without_a_gene_record", f7_dash_only_without_a_gene_record)

    def d1_rs1800462_unresolved_records():
        """D1 (owner ruling on Luna r237): TPMT rs1800462 (C/G) stays unresolved: no staged entry and no build input, a
        T1 row excluded `unresolved-strand` with the ambiguous strand cell, no strand resolution row, and the TPMT table
        keeps the *2 T7 row as a defining marker it lists as unresolved."""
        staged = _v030_read_json(STAGED_PGX_REL)
        _require("no staged entry for rs1800462", all(e["rsid"] != "rs1800462" for e in staged["variants"]))
        _require("no build input for rs1800462", "rs1800462" not in staged["build_inputs"])
        _require("no staged entry is strand-resolved", all(e.get("strand") != "resolved" for e in staged["variants"]))
        tpmt = staged["pgx"]["genes"]["TPMT"]
        _require("the TPMT table lists rs1800462 as unresolved", tpmt.get("unresolved_markers") == ["rs1800462"])
        _require("the *2 T7 row stays", any(r["rsid"] == "rs1800462" and r["allele_name"] == "*2" for r in tpmt["t7"]))
        text = read_doc()
        row = next(r for r in doc_tables(text)["T1"] if r["rsID"] == "rs1800462")
        got = (row["decision"], row["reason code"], row["build/strand"])
        # pin move r240 item 6 (owner answer C-1): the reason code is `unresolved-strand` (was `palindromic`)
        _require("the rs1800462 T1 row: %r" % (got,), got == ("excluded", "unresolved-strand",
                                                              "GRCh37/forward;strand-ambiguous"))
        _require("no strand resolution row for rs1800462",
                 all(x["rsID"] != "rs1800462" for x in strand_resolution_rows(text)))
        _require("no PGx T1 row claims a resolved strand", all(
            "strand-resolved" not in r["build/strand"] for r in doc_tables(text)["T1"] if r["category"] == "pgx"))
        return True
    attempt("R239.D1_rs1800462_unresolved_records", d1_rs1800462_unresolved_records)

    def d1_tpmt_star2_not_callable():
        """D1: the caller never reads rs1800462, so TPMT *2 is not callable, every TPMT result is partial and no term is
        given; *3A, *3B and *3C still come from the two other markers."""
        cases = [
            ({"rs1800462": _r239_det("hom_alt"), "rs1800460": dict(_R239_REF), "rs1142345": dict(_R239_REF)},
             [], [], "not_covered"),
            ({"rs1800462": _r239_det("het"), "rs1800460": _r239_det("het"), "rs1142345": dict(_R239_REF)},
             ["*3B"], ["rs1800460"], "detected"),
            ({"rs1800460": dict(_R239_REF), "rs1142345": _r239_det("het")}, ["*3C"], ["rs1142345"], "detected"),
            ({"rs1800460": _r239_det("hom_alt"), "rs1142345": _r239_det("hom_alt")}, ["*3A", "*3A"],
             ["rs1800460", "rs1142345"], "detected"),
            ({"rs1800460": _r239_det("het"), "rs1142345": _r239_det("het")}, [], ["rs1800460", "rs1142345"], "detected"),
        ]
        for calls, alleles, detected, state in cases:
            r = _r239_call("TPMT", calls)
            p = r["pgx"]
            got = (r["state"], p["alleles_detected"], p["detected_markers"], p["completeness"], p["phenotype_term"],
                   p["defining_markers"][0]["state"])
            _require("TPMT %r: %r" % (calls, got), got == (state, alleles, detected, "partial", None, "not_covered"))
        r = _r239_call("TPMT", cases[-1][0])
        _require("the het/het TPMT genotype is unphased-ambiguous with *2/*3A among its readings",
                 r["pgx"]["phasing"] == "unphased_ambiguous" and ("*2", "*3A") in r["consistent_diplotypes"])
        return True
    attempt("R239.D1_tpmt_star2_not_callable", d1_tpmt_star2_not_callable)

    def d1_assembled_tpmt():
        """D1 end to end: with rs1800462 G/G in the invented raw file the TPMT finding names no *2 and reads the marker
        as not covered; the PGF-02u thiopurines stay for the het/het genotype of the fixture."""
        sys.path.insert(0, os.path.join(ROOT, "stage2"))
        annotate = importlib.import_module("annotate")
        with open(os.path.join(ROOT, "fixtures", STAGED_E2E_FIXTURE), encoding="utf-8") as fh:
            text = fh.read()
        text, n = re.subn(r"^rs1800462\t6\t18143955\tC\tC$", "rs1800462\t6\t18143955\tG\tG", text, flags=re.M)
        _require("the fixture line was rewritten once", n == 1)
        combined = _staged_combined_build(_v030_read_json(STAGED_PGX_REL))
        directory = tempfile.mkdtemp(prefix="r239-d1-")
        try:
            raw = os.path.join(directory, "raw.synthetic.txt")
            with open(raw, "w", encoding="utf-8") as fh:
                fh.write(text)
            doc = annotate.build_findings(raw, combined, {})
        finally:
            shutil.rmtree(directory)
        f = next(x for x in doc["findings"] if x.get("result_type") == "pgx_gene" and x["gene"] == "TPMT")
        p = f["pgx"]
        got = ([m["state"] for m in p["defining_markers"]], p["alleles_detected"], p["completeness"],
               p["phenotype_term"], p.get("ambiguous_drugs"))
        _require("TPMT assembled: %r" % (got,), got == (["not_covered", "detected", "detected"], [], "partial", None,
                                                       ["azathioprine", "mercaptopurine", "thioguanine"]))
        _require("no panel entry for rs1800462", all(v["rsid"] != "rs1800462" for v in combined["variants"]))
        return True
    attempt("R239.D1_assembled_tpmt", d1_assembled_tpmt)

    def mutant_gaps():
        """r239 mutants: the superset reading alone makes the readings disagree (a T8 row missing for the T7 allele
        too); the unresolved-marker map is validated; the curation checker refuses an entry for an unresolved marker
        and an excluded marker row its table does not list."""
        h = _r239_haplotype()
        rows = [{"gene": "CYP2C9", "rsid": "rs9000002", "allele_name": "*3", "effect_allele": "T",
                 "strand_reconciliation": "orientation:same;dbsnp:rs9000002;guideline:cpic-cyp2c9-alleles",
                 "function_term": "No function", "phenotype_contribution": "x", "actionable_drugs": "-",
                 "source_id": "guideline:cpic-cyp2c9-alleles", "license_confirmed": "yes", "retrieved": "2026-01-01"}]
        calls = {"rs9000002": _r239_det("het")}
        plain = h.call_gene("CYP2C9", "haplotype", rows, calls, [])["pgx"]
        _require("without T8 rows and without a superset allele the result is not ambiguous",
                 plain["phasing"] == "not_needed" and plain["alleles_detected"] == ["*3"])
        sup = h.call_gene("CYP2C9", "haplotype", rows, calls, [], superset_alleles={"*68": "*3"})["pgx"]
        _require("a superset reading alone makes the result unphased-ambiguous: %r" % sup,
                 sup["phasing"] == "unphased_ambiguous" and sup["alleles_detected"] == [])
        table = _v030_read_json(STAGED_PGX_REL)["pgx"]["genes"]["TPMT"]
        for label, value in (("a string", "rs1800462"), ("a repeated marker", ["rs1800462", "rs1800462"]),
                             ("a marker outside T7", ["rs9999999"]), ("a non-string", [1])):
            try:
                h.call_gene("TPMT", "haplotype", table["t7"], {}, table["t8"], unresolved_markers=value)
            except ValueError:
                continue
            raise AssertionError("the caller accepted %s as unresolved markers" % label)
        text, regs = read_doc(), _staged_registries()
        staged = _v030_read_json(STAGED_PGX_REL)
        staged["pgx"]["genes"]["TPMT"]["unresolved_markers"] = []
        _has(check_staged_pgx(text, staged, regs), "excluded-marker-staged: rs1800462",
             "the excluded rs1800462 row while TPMT does not list it as unresolved")
        try:
            _s3b9_merge()(r255_nine_targets(),
                          r255_nine_evidence(), staged)
        except ValueError as exc:
            _require("the merge refuses a T7 marker without an entry: %s" % exc, "T7 defining markers" in str(exc))
        else:
            raise AssertionError("the merge accepted TPMT without its rs1800462 entry or its unresolved listing")
        return True
    attempt("R239.mutant_gaps", mutant_gaps)


# =============================================================================
# v0.5.0 S3 FIX r240 items 2 and 3 (review findings Sol F4, Sol F5, Luna F1): the two staged merges refuse a malformed
# field with a specific ValueError that names the field, before indexing or publishing a merge (a KeyError, a TypeError
# or an AttributeError is a defect), and a registered guideline of another topic is not evidence for a prompt.
# =============================================================================
def _r240_refusal(merge, args, words, why, bad=None):
    """The merge must raise a ValueError naming `words`, leave its inputs unchanged, and not echo `bad`."""
    before = json.dumps(args, sort_keys=True, default=str)
    try:
        merge(*args)
    except ValueError as exc:
        _require("%s: the refusal names %r: %s" % (why, words, exc), words.lower() in str(exc).lower())
        if isinstance(bad, str) and len(bad.strip()) > 3:
            _require("%s: the refusal does not echo the rejected value" % why, bad not in str(exc))
    except Exception as exc:  # noqa: BLE001
        raise AssertionError("%s: raised %s instead of a ValueError naming %r" % (why, type(exc).__name__, words))
    else:
        raise AssertionError("the merge accepted %s" % why)
    _require("%s: the refusal leaves the inputs unchanged" % why, json.dumps(args, sort_keys=True, default=str) == before)


def _run_r240_merge(attempt):
    def fast_track_refuses_malformed_fields():
        merge = _s3b10_merge()

        def case(why, words, edit, bad=None):
            shipped, ev, staged = _s3b10_world()
            edit(staged)
            _r240_refusal(merge, (shipped, ev, staged), words, why, bad)

        def e(s, i=0):
            return s["variants"][i]

        for bad in (" rs9310001", "rs9310001 ", "rs9310001\n", "RS9310001", "rs", "rs\uff19\uff13\uff11\uff10\uff10\uff10\uff11", 9310001, None, ["rs9310001"],
                    True, ""):
            case("the rsID %r" % (bad,), "invalid rsID", lambda s, b=bad: e(s).update(rsid=b), bad)
        case("a missing rsID", "exactly the keys", lambda s: e(s).pop("rsid"))
        for bad in ("Z", "N", "", "a", "AC", None, 1, ["A"], "D", "I"):
            case("the effect allele %r of a snp" % (bad,), "effect allele", lambda s, b=bad: e(s).update(effect_allele=b))
        for bad in ("A", "T", "X", "II", None, ["D"]):
            case("the effect allele %r of an indel" % (bad,), "effect allele",
                 lambda s, b=bad: e(s, 2).update(assayability="indel", effect_allele=b))
        for bad in ("microsatellite", "", None, ["snp"], "SNP"):
            case("the assayability %r" % (bad,), "assayability", lambda s, b=bad: e(s).update(assayability=b))
        for bad in ("reverse", "Forward", "", None, ["forward"], {}, 1, "ambiguous"):
            case("the strand %r" % (bad,), "strand", lambda s, b=bad: e(s).update(strand=b))
        case("a missing result type", "a staged entry is not", lambda s: e(s).pop("result_type"))
        case("a missing category", "a staged entry is not", lambda s: e(s).pop("category"))
        case("a missing result type and category", "a staged entry is not",
             lambda s: (e(s).pop("result_type"), e(s).pop("category")))
        for bad in ([], {}, ["discussion_prompt"], 1, None):
            case("the result type %r" % (bad,), "a staged entry is not", lambda s, b=bad: e(s).update(result_type=b))
        for bad in ([], {}, 1, None):
            case("the category %r" % (bad,), "a staged entry is not", lambda s, b=bad: e(s).update(category=b))
        case("an entry that is a string", "a staged entry is not", lambda s: s["variants"].__setitem__(0, "rs9310001"))
        for bad in ([], {}, 1, None, "lpa-blood-test"):
            case("the prompt object %r" % (bad,), "prompt object", lambda s, b=bad: e(s).update(prompt=b))
        for bad in ([], {}, ["test"], 1, None):
            case("the prompt kind %r" % (bad,), "not a discussion_prompt kind", lambda s, b=bad: e(s)["prompt"].update(kind=b))
        for bad in ([], {}, ["lpa-blood-test"], 1, None, " lpa-blood-test"):
            case("the topic %r" % (bad,), "not a registered topic", lambda s, b=bad: e(s)["prompt"].update(topic_id=b))
        for bad in ([{}], [[]], [1], [None], [["guideline:lpa-acc-aha-2026"]], ["guideline:lpa-acc-aha-2026\n"],
                    ["guideline:made-up"], ["lpa-acc-aha-2026"]):
            case("the source ids %r" % (bad,), "registered guideline id", lambda s, b=bad: e(s)["prompt"].update(source_ids=b))
        for bad in (None, "guideline:lpa-acc-aha-2026", {}, 1, []):
            case("the source ids value %r" % (bad,), "distinct guideline id",
                 lambda s, b=bad: e(s)["prompt"].update(source_ids=b))
        for bad in (["guideline:lpa-acc-aha-2026"] * 2,):
            case("a repeated guideline id", "distinct guideline id", lambda s, b=bad: e(s)["prompt"].update(source_ids=b))
        for bad in ([], {}, 1, None):
            case("the evidence rsID %r" % (bad,), "evidence", lambda s, b=bad: s["evidence"][0].update(rsid=b))
        case("evidence that is not a list of objects", "evidence", lambda s: s.update(evidence=["x"]))
        for bad in (None, "", " ", 1, ["Pathogenic"]):
            case("the evidence significance %r" % (bad,), "significance", lambda s, b=bad: s["evidence"][0].update(significance=b))
            case("the evidence review status %r" % (bad,), "review_status",
                 lambda s, b=bad: s["evidence"][0].update(review_status=b))
        for bad in ("RCV000000001", "clinvar:rcv:RCV1", "clinvar:rcv:RCV000000001\n", None, 1, ["clinvar:rcv:RCV000000001"]):
            case("the evidence record %r" % (bad,), "clinvar_record", lambda s, b=bad: s["evidence"][0].update(clinvar_record=b))
        return True
    attempt("R240.fast_track_merge_refuses_malformed_fields", fast_track_refuses_malformed_fields)

    def fast_track_accepts_the_exact_grammar():
        """The refusals above are not a blanket: an indel with I or D, and a resolved strand, still merge."""
        merge = _s3b10_merge()
        for letter in ("I", "D"):
            shipped, ev, staged = _s3b10_world()
            staged["variants"][2].update(assayability="indel", effect_allele=letter)
            merge(shipped, ev, staged)
        shipped, ev, staged = _s3b10_world()
        staged["variants"][2].update(strand="resolved")
        merge(shipped, ev, staged)
        return True
    attempt("R240.fast_track_merge_accepts_indel_letters", fast_track_accepts_the_exact_grammar)

    def each_registered_guideline_resolves_to_its_topic():
        prompts = _staged_prompts_module()
        topics = getattr(prompts, "GUIDELINE_TOPICS", None)
        _require("tools/prompts.py has GUIDELINE_TOPICS (guideline id -> the prompt topic it supports)", isinstance(topics, dict))
        _require("every registered guideline has exactly one topic", sorted(topics) == sorted(prompts.GUIDELINES))
        for gid, topic in topics.items():
            _require("the topic of %s is a registered discussion-prompt topic" % gid,
                     prompts.TOPICS.get(topic, {}).get("kind") in ("test", "deeper"))
        _require("the two staged prompts keep their pairs", topics == {
            "lpa-acc-aha-2026": "lpa-blood-test", "serpina1-alpha1-foundation-2016": "serpina1-independent-test"})
        merge = _s3b10_merge()
        # a registered guideline of another topic is not evidence for this prompt (the real staged file)
        for entry, other in (("LPA", "guideline:serpina1-alpha1-foundation-2016"),
                             ("SERPINA1", "guideline:lpa-acc-aha-2026")):
            staged = _v030_read_json(S3B10_FT_REL)
            row = next(v for v in staged["variants"] if v["gene"] == entry)
            row["prompt"]["source_ids"] = [other]
            _r240_refusal(merge, (r255_nine_targets(),
                                  r255_nine_evidence(), staged),
                          "guideline does not match", "the %s prompt citing the other registered guideline" % entry)
        # the right guideline beside a wrong one is refused too
        staged = _v030_read_json(S3B10_FT_REL)
        row = next(v for v in staged["variants"] if v["gene"] == "LPA")
        row["prompt"]["source_ids"] = ["guideline:lpa-acc-aha-2026", "guideline:serpina1-alpha1-foundation-2016"]
        _r240_refusal(merge, (r255_nine_targets(),
                              r255_nine_evidence(), staged),
                      "guideline does not match", "a prompt citing its guideline and another topic's guideline")
        return True
    attempt("R240.each_registered_guideline_resolves_to_its_topic", each_registered_guideline_resolves_to_its_topic)

    def pgx_merge_refuses_malformed_input():
        merge = _s3b9_merge()
        base_targets = r255_nine_targets()
        base_ev = r255_nine_evidence()

        def case(why, words, edit):
            staged = _v030_read_json(STAGED_PGX_REL)
            edit(staged)
            _r240_refusal(merge, (json.loads(json.dumps(base_targets)), json.loads(json.dumps(base_ev)), staged), words, why)

        def table(s, gene="CYP2C19"):
            return s["pgx"]["genes"][gene]

        def entry(s, i=0):
            return s["variants"][i]

        for bad in ([], "x", 1, None):
            case("the table of a gene is %r" % (bad,), "table must be", lambda s, b=bad: s["pgx"]["genes"].__setitem__("CYP2C19", b))
        case("an unknown entry key", "unknown entry key", lambda s: entry(s).update(extra=1))
        case("a missing entry key", "exactly the keys", lambda s: entry(s).pop("strand"))
        for bad in ("a", "Z", None, ["T"], "II"):
            case("the entry effect allele %r" % (bad,), "effect allele", lambda s, b=bad: entry(s).update(effect_allele=b))
        for bad in (" rs4244285", "rs4244285\n", 4244285, None, ["rs4244285"]):
            case("the entry rsID %r" % (bad,), "invalid rsID", lambda s, b=bad: entry(s).update(rsid=b))
        for bad in ("reverse", None, ["forward"], ""):
            case("the entry strand %r" % (bad,), "strand", lambda s, b=bad: entry(s).update(strand=b))
        case("a wrong-gene drug topic", "topic does not match",
             lambda s: table(s).update(topic_id=table(s, "TPMT")["topic_id"]))
        case("a prompt topic as the drug topic", "drug topic", lambda s: table(s).update(topic_id="lpa-blood-test"))
        for bad in ([], {}, None, 1):
            case("the topic id %r" % (bad,), "topic", lambda s, b=bad: table(s).update(topic_id=b))
        case("a duplicate actionable drug", "unique actionable drugs",
             lambda s: table(s)["t7"][0].update(actionable_drugs=table(s)["t7"][0]["actionable_drugs"] + ",clopidogrel"))
        case("the genes map is a list", "genes map", lambda s: s["pgx"].update(genes=[]))
        case("a pair that is not an object", "pair", lambda s: table(s)["pairs"].__setitem__(0, "x"))
        case("a T7 row that is not an object", "T7", lambda s: table(s)["t7"].__setitem__(0, "x"))
        case("a T8 row that is not an object", "T8", lambda s: table(s)["t8"].__setitem__(0, "x"))
        case("the pairs value is an object", "pairs", lambda s: table(s).update(pairs={}))
        return True
    attempt("R240.pgx_merge_refuses_malformed_input", pgx_merge_refuses_malformed_input)


# =============================================================================
# v0.5.0 S3 FIX r240 item 1 (review finding Sol F3, DP-12, owner ruling): the T1 sources cell of each staged prompt row
# cites the guideline ids of its staged entry; the typed-id grammar of the checker knows `guideline:`; a malformed or
# unregistered guideline id is refused; the T1 cells follow the staged entry (result type, strand), not constants.
# =============================================================================
def _run_r240_curation(attempt):
    def typed_id_grammar_knows_guidelines():
        for good in ("guideline:lpa-acc-aha-2026", "guideline:abc", "guideline:a" + "b" * 60, "guideline:a1-2"):
            _require("%s is accepted" % good, typed_id_ok(good))
        for bad in ("guideline:", "guideline:ab", "guideline:Abc", "guideline:1abc", "guideline:abc\n", " guideline:abc",
                    "guideline:ab_c", "guideline:a" + "b" * 61, "guideline:abc;dbsnp:rs1", "Guideline:abc", "guideline:-abc"):
            _require("%r is rejected" % bad, not typed_id_ok(bad))
        _require("the grammar is the documented one", _TYPED_RES.get("guideline") == S3B8_TYPED_GRAMMARS["guideline"])
        ok = _t1(rsid="rs9100051", src="dbsnp:rs9100051;guideline:lpa-acc-aha-2026", dec="included")
        _clean(check_provenance([ok]), "a T1 row citing a well formed guideline id")
        bad = _t1(rsid="rs9100052", src="dbsnp:rs9100052;guideline:Not_A_Guideline", dec="included")
        _has(check_provenance([bad]), "typed-id-invalid: rs9100052", "a T1 row citing a malformed guideline id")
        return True
    attempt("R240.typed_id_grammar_knows_guidelines", typed_id_grammar_knows_guidelines)

    def t1_sources_cite_the_staged_guidelines():
        t1 = {r["rsID"]: r for r in doc_tables(read_doc())["T1"]}
        staged = _v030_read_json(S3B10_FT_REL)
        for entry in staged["variants"]:
            if entry["result_type"] != "discussion_prompt":
                continue
            got = sorted(i for i in split_ids(t1[entry["rsid"]]["sources (typed ids)"]) if i.startswith("guideline:"))
            _require("%s: the T1 sources cite exactly the staged guideline ids %r, got %r"
                     % (entry["rsid"], entry["prompt"]["source_ids"], got), got == sorted(entry["prompt"]["source_ids"]))
        body = " ".join(section_body(read_doc(), "Typed ids").split())
        _require("the r228-I text is amended for the T1 cell", "(amended: r240-1)" in body)
        _require("the amendment names the T1 sources cell and guideline ids",
                 "T1 sources cell" in body.split("(amended: r240-1)", 1)[-1] and "guideline:" in body.split("(amended: r240-1)", 1)[-1])
        _require("no clause of the r228-I text is removed", "A T1 sources cell accepts only the first list above" in body
                 and "and the `doc:` id also needs a record (RC-1.2)" in body)
        return True
    attempt("R240.t1_sources_cite_the_staged_guidelines", t1_sources_cite_the_staged_guidelines)

    def checker_validates_the_t1_to_staged_relationship():
        text, regs, base = read_doc(), _s3b10_registries(), _v030_read_json(S3B10_FT_REL)

        def doc_case(why, words, edit):
            errors = check_staged_fast_track(edit(text), base, regs)
            _require("%s: the checker reports %r in %r" % (why, words, errors), any(words in str(e) for e in errors))

        def file_case(why, words, fn):
            s = json.loads(json.dumps(base))
            fn(s)
            errors = check_staged_fast_track(text, s, regs)
            _require("%s: the checker reports %r in %r" % (why, words, errors), any(words in str(e) for e in errors))

        _clean(check_staged_fast_track(text, base, regs), "the real records against the real staged file")
        def sources(rsid, fn):
            return lambda t: _s3b10_edit_sources(t, rsid, fn)

        def without(sid):
            return lambda ids: [i for i in ids if i != sid]

        def with_(*more):
            return lambda ids: [i for i in ids if not i.startswith("guideline:")] + list(more)

        doc_case("a T1 row without its guideline id", "t1-guideline-missing: rs10455872",
                 sources("rs10455872", without("guideline:lpa-acc-aha-2026")))
        doc_case("a T1 row with a second registered guideline id", "t1-guideline-differs: rs10455872",
                 sources("rs10455872", with_("guideline:lpa-acc-aha-2026", "guideline:serpina1-alpha1-foundation-2016")))
        doc_case("a T1 row with an unregistered guideline id", "t1-guideline-unregistered: rs10455872",
                 sources("rs10455872", with_("guideline:lpa-acc-aha-2026", "guideline:made-up-guideline")))
        doc_case("a T1 row with the guideline of the other prompt", "t1-guideline-differs: rs10455872",
                 sources("rs10455872", with_("guideline:serpina1-alpha1-foundation-2016")))
        doc_case("an excluded prompt row citing a guideline id", "t1-guideline-on-other-row: rs17580",
                 sources("rs17580", lambda ids: ids + ["guideline:serpina1-alpha1-foundation-2016"]))
        file_case("a staged prompt that cites another guideline than its T1 row", "t1-guideline-",
                  lambda s: s["variants"][0]["prompt"].update(source_ids=["guideline:serpina1-alpha1-foundation-2016"]))
        file_case("a staged result type that differs from its row", "t1-cells",
                  lambda s: s["variants"][0].update(result_type="carrier_status"))
        file_case("a staged strand that differs from its row", "t1-cells", lambda s: s["variants"][0].update(strand="resolved"))
        return True
    attempt("R240.checker_validates_the_t1_to_staged_relationship", checker_validates_the_t1_to_staged_relationship)


def _s3b10_edit_sources(text, rsid, fn):
    """The text with the T1 sources cell of the one T1 row of `rsid` replaced by `fn(ids)` (a test helper)."""
    out, hit = [], 0
    for ln in text.split("\n"):
        c = ln.split("|")
        if len(c) == 19 and c[1].strip() == rsid and c[16].strip() in ("included", "excluded", "reserve", "deferred"):
            ids = fn([i for i in c[12].strip().split(";") if i])
            c[12] = " %s " % (";".join(ids) or "-")
            ln, hit = "|".join(c), hit + 1
        out.append(ln)
    assert hit == 1, (rsid, hit)
    return "\n".join(out)


# =============================================================================
# v0.5.0 S3 FIX r240 items 4 and 5 (review findings Sol F9 and Sol F11): two curation records cite the frozen packs as
# they are. The gnomAD capture files are in the main capture pack (evidence/v0.5.0), never in a supplement; the six
# MEFV rationales record the current NBK1227 capture (supplement 2) and the owner decision that leaves the precedence
# of the inheritance sources open. The tests are offline: they read the document, not the packs; the existence of each
# cited pack file was checked against the frozen packs when the records were written (the r240 report).
# =============================================================================
R240_MEFV = ("rs61752717", "rs28940579", "rs28940578", "rs104895097", "rs28940580", "rs104895085")
R240_NBK1227 = ("capture/owner-saved/NBK1227.html", "d3b5317d9c367819afc683dbaef5a18026637fdb8cb681ac02946369c7d9e5b6")


def _run_r240_records(attempt):
    def gnomad_files_belong_to_the_main_pack():
        t1 = {r["rsID"]: r for r in doc_tables(read_doc())["T1"]}
        rat = t1["rs671"]["rationale"]
        _require("the ALDH2 rationale names the main capture pack file of the gnomAD record",
                 "main capture pack file capture/gnomad-12-112241766-G-A.json" in rat)
        for rs, r in sorted(t1.items()):
            _require("%s does not attribute a gnomAD capture file to a supplement" % rs,
                     re.search(r"supplement(?: \d)? pack file capture/gnomad-", r["rationale"]) is None)
        return True
    attempt("R240.gnomad_capture_files_belong_to_the_main_pack", gnomad_files_belong_to_the_main_pack)

    def mefv_rationales_record_the_current_sources():
        t1 = {r["rsID"]: r for r in doc_tables(read_doc())["T1"]}
        t3 = {r["rsID"]: r for r in doc_tables(read_doc())["T3"]}
        for rs in R240_MEFV:
            r = t1[rs]
            rat = r["rationale"]
            _require("%s stays excluded inheritance-unresolved" % rs,
                     (r["decision"], r["reason code"]) == ("excluded", "inheritance-unresolved") and t3[rs]["model"] == "UNRESOLVED")
            _require("%s no longer says NBK1227 has no captured text" % rs, "has no captured text" not in rat)
            for word in ("GeneReviews NBK1227", "supplement 2", R240_NBK1227[0], R240_NBK1227[1],
                         "addresses both inheritance patterns", "owner decision r223 answer 7", "MedGen C0031069",
                         "so the model is UNRESOLVED"):
                _require("%s: the rationale says %r" % (rs, word), word in rat)
        return True
    attempt("R240.mefv_rationales_record_the_current_sources", mefv_rationales_record_the_current_sources)


# =============================================================================
# v0.5.0 S3 FIX r240 item 6 (owner answer C-1): the S2 gate check_strand accepts the reason `unresolved-strand` for a
# pgx row of an included gene whose staged table lists the marker in `unresolved_markers`, and for nothing else; every
# other strand-ambiguous exclusion still needs `palindromic`. The TPMT rs1800462 row moves to `unresolved-strand`.
# =============================================================================
def _r240_strand_row(**kw):
    base = dict(rsid="rs9100061", gene="TPMT", cat="pgx", rt="pgx_gene", bs="GRCh37/forward;strand-ambiguous",
                dec="excluded", code="unresolved-strand", src="dbsnp:rs9100061")
    base.update(kw)
    return _t1(**base)


def _r240_check_strand(rows, unresolved):
    import inspect
    _require("check_strand takes the unresolved pgx markers of the staged tables",
             "unresolved" in inspect.signature(check_strand).parameters)
    return check_strand(rows, [], unresolved=unresolved)


def _run_r240_strand(attempt):
    def unresolved_strand_is_accepted_only_for_a_listed_pgx_marker():
        listed = {"TPMT": {"rs9100061"}}
        _clean(_r240_check_strand([_r240_strand_row()], listed), "a pgx row of an included gene, the marker listed")
        for why, row, unresolved in (
                ("no staged tables given", _r240_strand_row(), None),
                ("the marker is not listed", _r240_strand_row(), {"TPMT": {"rs9100062"}}),
                ("the gene's table lists no marker", _r240_strand_row(), {"TPMT": set()}),
                ("the gene is not an included gene (no table)", _r240_strand_row(), {"CYP2C19": {"rs9100061"}}),
                ("a non-pgx row (carrier) of a listed rsID and gene", _r240_strand_row(cat="carrier", rt="carrier_status"), listed),
                ("a non-pgx row (trait) of a listed rsID and gene", _r240_strand_row(cat="trait", rt="trait"), listed),
                ("a prompt row of a listed rsID and gene", _r240_strand_row(cat="prompt", rt="discussion_prompt"), listed),
                ("a pgx row of another gene than the table that lists the rsID", _r240_strand_row(gene="CYP2C9"), listed),
                ("another code on the listed marker", _r240_strand_row(code="single-study"), listed),
                ("another code, evidence-not-in-pack", _r240_strand_row(code="evidence-not-in-pack"), listed),
                ("another code, ancestry-informative", _r240_strand_row(code="ancestry-informative"), listed)):
            _has(_r240_check_strand([row], unresolved), "ambiguous-code: rs9100061", why)
        # a row that is kept is still refused whatever the reason cell says
        _has(_r240_check_strand([_r240_strand_row(dec="included", code="-")], listed), "ambiguous-kept: rs9100061",
             "an included strand-ambiguous pgx row")
        return True
    attempt("R240.unresolved_strand_is_accepted_only_for_a_listed_pgx_marker",
            unresolved_strand_is_accepted_only_for_a_listed_pgx_marker)

    def every_other_strand_ambiguous_exclusion_still_needs_palindromic():
        listed = {"TPMT": {"rs9100061"}}
        for why, row in (("a carrier row", _r240_strand_row(cat="carrier", rt="carrier_status", code="palindromic")),
                         ("a trait row", _r240_strand_row(cat="trait", rt="trait", code="palindromic")),
                         ("a pgx row of an excluded gene", _r240_strand_row(gene="CYP2C9", code="palindromic")),
                         ("the listed pgx row", _r240_strand_row(code="palindromic"))):
            _clean(check_strand([row], []), why + " with palindromic and no staged tables")
        for code in ("unresolved-strand", "single-study", "-"):
            _has(check_strand([_r240_strand_row(cat="carrier", rt="carrier_status", code=code)], []),
                 "ambiguous-code: rs9100061", "a carrier row coded %r with no staged tables" % code)
        return True
    attempt("R240.every_other_strand_ambiguous_exclusion_still_needs_palindromic",
            every_other_strand_ambiguous_exclusion_still_needs_palindromic)

    def the_tpmt_row_says_unresolved_strand():
        staged = _v030_read_json(STAGED_PGX_REL)
        listed = {gene: set(t.get("unresolved_markers") or []) for gene, t in staged["pgx"]["genes"].items()}
        _require("the staged tables list rs1800462 for TPMT only", listed["TPMT"] == {"rs1800462"}
                 and sum(len(v) for v in listed.values()) == 1)
        text = read_doc()
        row = next(r for r in doc_tables(text)["T1"] if r["rsID"] == "rs1800462")
        got = (row["decision"], row["reason code"], row["build/strand"])
        _require("the TPMT rs1800462 T1 row: %r" % (got,), got == ("excluded", "unresolved-strand",
                                                                   "GRCh37/forward;strand-ambiguous"))
        _clean(_r240_check_strand(doc_tables(text)["T1"], listed), "the real T1 rows against the staged tables")
        # the other strand-ambiguous rows of the document keep their reason
        for r in doc_tables(text)["T1"]:
            if r["build/strand"].partition(";")[2] == "strand-ambiguous" and r["rsID"] != "rs1800462":
                _require("%s: another strand-ambiguous exclusion keeps `palindromic`" % r["rsID"],
                         r["reason code"] == "palindromic")
        body = " ".join(read_doc_pgx().split())
        _require("PGX-7 is amended", "(amended: r240-6)" in body)
        tail = body.split("(amended: r240-6)", 1)[-1]
        _require("PGX-7 names the code `unresolved-strand` for the listed marker", "`unresolved-strand`" in tail)
        return True
    attempt("R240.the_tpmt_row_says_unresolved_strand", the_tpmt_row_says_unresolved_strand)


def read_doc_pgx():
    with open(os.path.join(ROOT, "docs", "pharmacogenomics.md"), encoding="utf-8") as fh:
        return fh.read()


# =============================================================================
# v0.5.0 S3 FIX r240 item 7, HBB rs334 (owner ruling S-1 and the orchestrator note): supplement 3 closes the gap of the
# missing per-condition ClinVar record (RCV000016574), but RC-1 (B) is still not met (owner ruling D1 on the vendor record),
# so the strand is unresolved and the row stays excluded under the closed code `palindromic`, flagged strand-ambiguous,
# with no strand resolution row and no staged entry.
# =============================================================================
def _run_r240_hbb(attempt):
    def hbb_rs334_stays_excluded_palindromic():
        text = read_doc()
        tables = doc_tables(text)
        t1 = {r["rsID"]: r for r in tables["T1"]}
        t2 = {r["rsID"]: r for r in tables["T2"]}
        h = t1["rs334"]
        got = (h["decision"], h["reason code"], h["build/strand"])
        _require("HBB T1: excluded, palindromic, flagged strand-ambiguous: %r" % (got,),
                 got == ("excluded", "palindromic", "GRCh37/forward;strand-ambiguous"))
        _require("HBB has no strand resolution row", all(r["rsID"] != "rs334" for r in strand_resolution_rows(text)))
        for word in ("supplement 3", "RCV000016574", "Hb SS disease", "RC-1 (B)", "owner ruling D1", "RC-1 (A) passes"):
            _require("the HBB rationale says %r" % word, word in h["rationale"])
        _require("the HBB rationale no longer says the record is missing", "cannot be re-run" not in h["rationale"]
                 and "evidence-not-in-pack" not in h["rationale"])
        y = t2["rs334"]
        _require("HBB T2 is unchanged and eligible", (y["considered records"], y["stars"], y["pair outcome"])
                 == ("15175=G/other-allele/B/1;15333=A/match/P/2", "2", "eligible"))
        _require("HBB rs334 is not staged", all(e["rsid"] != "rs334" for e in _v030_read_json(S3B10_FT_REL)["variants"]))
        # the code and the gates agree: the gate accepts palindromic for the flagged row and refuses any other code
        _clean(check_strand([h], []), "the HBB row with the strand gate")
        bad = dict(h, **{"reason code": "evidence-not-in-pack"})
        _has(check_strand([bad], []), "ambiguous-code: rs334", "the HBB row with its earlier code")
        return True
    attempt("R240.hbb_rs334_stays_excluded_palindromic", hbb_rs334_stays_excluded_palindromic)


# =============================================================================
# v0.5.0 S3 FIX r241 item 1 (owner answer C1, option 1): the gates that count or compare shipped rows ignore the T1 rows
# of the entries staged in data/targets.release-fast-track.json, keyed by that file's rsIDs (read from the file, as the
# pgx and prompt categories are already ignored). Nothing else of any gate changes: a row that is not staged still
# counts, a staged rsID that the shipped targets also carry is refused, and the carrier bound still refuses an eighth
# shipped carrier. At S4 the bound and the shipped-row pins apply again to the merged panel.
# =============================================================================
def _r241_carriers(start, n, **kw):
    return [_t1(rsid="rs94%05d" % (start + i), cat="carrier", rt="carrier_status", allele="A", dec="included", **kw)
            for i in range(n)]


def _r241_entry(rs, category="carrier", result_type="carrier_status"):
    return {"rsid": rs, "gene": "GENEQ", "condition": "Example recessive condition", "category": category,
            "result_type": result_type, "effect_allele": "A", "assayability": "snp", "strand": "forward"}


def _r241_staged_file(directory, rsids):
    path = os.path.join(directory, "staged.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({"variants": [_r241_entry(rs) for rs in rsids]}, fh)
    return path


# =============================================================================
# v0.5.0 S3 FIX r241 item 2: CFTR rs113993960 (F508del) is staged as a carrier_status entry in the fast-track file.
# Supplement 3 holds the per-condition ClinVar record (RCV000007523, Pathogenic, practice guideline, four stars), the
# RC-5 identity of the deletion is normalized, NBK1250 states autosomal recessive and a deletion has no strand issue,
# so every gate passes (owner decision r223: include if every contract gate passes). HBB rs334 stays excluded.
# =============================================================================
R241_CFTR_EVIDENCE = {"rsid": "rs113993960", "condition": "Cystic fibrosis", "clinvar_record": "clinvar:rcv:RCV000007523",
                      "significance": "Pathogenic", "review_status": "practice guideline", "review_stars": 4}
R241_CFTR_ENTRY = {"rsid": "rs113993960", "gene": "CFTR", "condition": "Cystic fibrosis", "category": "carrier",
                   "result_type": "carrier_status", "effect_allele": "D", "assayability": "indel", "strand": "forward"}
R241_SUPP3 = ("evidence/v0.5.0-supp3", "7d74affa19847cc048a249e8ad11c899504a30196e95e37cf9e8149bbb1086d4", 9)
R241_CFTR_FIXTURE = "raw.fast-track.cftr.synthetic.txt"
RARE_PPV_TEXT = "Rare array calls can be inaccurate; a rare result should be confirmed by a clinical-grade test."
# case -> (genotype line edit or None, expected (state, zygosity), unused)
R241_CFTR_CASES = {
    "detected-carrier": (None, ("detected", "het"), True),
    "detected-two-copies": ("rs113993960\t7\t117199644\tD\tD\n", ("detected", "hom_alt"), True),
    "not-detected": ("rs113993960\t7\t117199644\tI\tI\n", ("covered_reference", "hom_ref"), False),
    "missing": ("", ("not_covered", None), False),
    "no-call": ("rs113993960\t7\t117199644\t0\t0\n", ("covered_nocall", "unknown"), False),
}


def _run_r241_cftr(attempt):
    def cftr_is_staged_as_a_carrier_entry():
        staged = _v030_read_json(S3B10_FT_REL)
        by_rs = {e["rsid"]: e for e in staged["variants"]}
        _require("CFTR is staged exactly: %r" % (by_rs.get("rs113993960"),), by_rs.get("rs113993960") == R241_CFTR_ENTRY)
        _require("HBB rs334 is not staged", "rs334" not in by_rs and "rs334" not in staged["build_inputs"])
        _require("the staged fast-track file grows by CFTR only: %r" % sorted(by_rs),
                 sorted(by_rs) == ["rs10455872", "rs113993960", "rs28929474"])
        _require("the evidence block is the derived entry of supplement 3: %r" % (staged["evidence"],),
                 staged["evidence"] == [R241_CFTR_EVIDENCE])
        _require("the evidence entry has exactly the six staged-evidence keys",
                 sorted(staged["evidence"][0]) == sorted(["rsid", "condition", "clinvar_record", "significance",
                                                         "review_status", "review_stars"]))
        b = staged["build_inputs"]["rs113993960"]
        _require("the build input places the deletion at its GRCh37 dbSNP placement: %r" % (b,),
                 (b["chromosome"], b["position"], b["reference_allele"], b["alternate_alleles"], b["gnomad_variant"])
                 == ("7", 117199645, "TCTT", ["T"], "7-117199644-ATCT-A"))
        _require("the gnomAD frequency follows the build rule (the genome frequency of the pack, 251 of 31374), rare: %r" % (b,),
                 (b["gnomad_af"], b["gnomad_frequency"]) == (0.008000254988206796, "genome")
                 and abs(b["gnomad_af"] - 251 / 31374) < 1e-12 and 0.0001 <= b["gnomad_af"] < 0.01)
        _require("every entry has its build input", sorted(staged["build_inputs"]) == sorted(by_rs))
        packs = [(p["pack"], p["manifest_sha256"], p["entries"]) for p in staged["provenance"]["packs"]]
        _require("the provenance names supplement 3 last, by manifest digest and entry count: %r" % (packs[-1],),
                 packs[-1] == R241_SUPP3 and packs[:-1] == list(STAGED_PGX_PACKS))
        _require("the provenance records the S-1 ruling and the C1 answer", staged["provenance"]["owner_decisions"][-2:]
                 == ["code2-S-1", "code2-C1"])
        _require("the capture time of supplement 3 is recorded", "evidence/v0.5.0-supp3 2026-12-08T13:10:21Z to "
                 "2026-12-08T13:11:19Z" in staged["provenance"]["captured"])
        merge = _s3b10_merge()
        targets, evid = merge(r255_nine_targets(),
                              r255_nine_evidence(), staged)
        _require("the merge appends the staged entries and the CFTR evidence last",
                 [v["rsid"] for v in targets["variants"][-3:]] == [e["rsid"] for e in staged["variants"]]
                 and evid["entries"][-1] == R241_CFTR_EVIDENCE
                 and len(evid["entries"]) == len(r255_nine_evidence()["entries"]) + 1)
        return True
    attempt("R241.cftr_is_staged_as_a_carrier_entry", cftr_is_staged_as_a_carrier_entry)

    def cftr_curation_rows():
        text = read_doc()
        tables = doc_tables(text)
        t1 = {r["rsID"]: r for r in tables["T1"]}
        t2 = {r["rsID"]: r for r in tables["T2"]}
        t3 = {r["rsID"]: r for r in tables["T3"]}
        t5 = {r["rsID"]: split_ids(r["pack file index id"]) for r in tables["T5"]}
        c = t1["rs113993960"]
        _require("CFTR T1: included, no reason: %r" % ((c["decision"], c["reason code"]),),
                 (c["decision"], c["reason code"]) == ("included", "-"))
        _require("CFTR T1 cells: %r" % ([c[k] for k in ("gene", "chrom (GRCh37)", "result type", "category",
                                                         "effect allele (fwd, GRCh37)", "build/strand")],),
                 [c[k] for k in ("gene", "chrom (GRCh37)", "result type", "category", "effect allele (fwd, GRCh37)",
                                 "build/strand")] == ["CFTR", "7", "carrier_status", "carrier", "D", "GRCh37/forward"])
        _require("CFTR T1 cites the per-condition record", "clinvar:rcv:RCV000007523" in split_ids(c["sources (typed ids)"]))
        _require("CFTR T1 carries the retrieval date of supplement 3", c["retrieved (UTC date)"] == "2026-12-08")
        _require("CFTR T5 lists the per-condition record", "clinvar:rcv:RCV000007523" in t5["rs113993960"])
        for word in ("supplement 3", "RCV000007523", "practice guideline", "RC-5", "NBK1250", "autosomal recessive",
                     "rare-allele caveat", "evidence/v0.5.0-supp3", "7d74affa19847cc048a249e8ad11c899504a30196e95e37cf9e8149bbb1086d4",
                     S3B10_PAGES["NBK1250"][0], S3B10_PAGES["NBK1250"][1], "data/targets.release-fast-track.json"):
            _require("the CFTR rationale says %r" % word, word in c["rationale"])
        _require("the CFTR rationale no longer says the record is missing", "evidence-not-in-pack" not in c["rationale"]
                 and "cannot be re-run" not in c["rationale"] and "allele-not-mappable" not in c["rationale"]
                 and "missing:" not in c["rationale"])
        # pin move r255 item 5 (owner answer R2 of r245; adjacent A-1 of r245): the deletion is rare, so a detected copy
        # carries the rare_ppv caveat. Was: "no rare_ppv caveat is attached (D-67-2)" in the limitations and the rationale.
        _require("the CFTR limitations say a detected copy carries the rare_ppv caveat",
                 "`rare_ppv`" in c["limitations"] and "attaches the `rare_ppv` caveat" in c["limitations"]
                 and "D-67-2" not in c["limitations"] and "attaches no" not in c["limitations"]
                 and "clinical-grade test" in c["limitations"])
        _require("the CFTR rationale says the rarity is rare and a detected copy carries rare_ppv",
                 "`rare_ppv`" in c["rationale"] and "rarity `rare`" in c["rationale"] and "owner answer R2" in c["rationale"]
                 and "D-67-2" not in c["rationale"] and "does not carry" not in c["rationale"])
        x = t2["rs113993960"]
        got = (x["pair allele (fwd GRCh37)"], x["pair condition"], x["matched record ids"], x["matched significance"],
               x["matched review status"], x["stars"], x["considered records"], x["resolution"], x["pair outcome"])
        _require("CFTR T2 maps the deletion to D and is eligible: %r" % (got,),
                 got == ("D", "Cystic fibrosis", "7105", "P", "practice guideline", "4", "7105=D/match/P/4", "-", "eligible"))
        y = t3["rs113993960"]
        _require("CFTR T3 keeps the autosomal recessive row with the NBK1250 token",
                 y["model"] == "AR" and "states:genereviews:NBK1250=AR" in split_ids(y["inheritance sources (typed ids)"]))
        return True
    attempt("R241.cftr_curation_rows", cftr_curation_rows)

    def cftr_is_counted_by_the_shipped_row_gates():
        # pin move r255 item 4 (was cftr_is_exempt_from_the_shipped_row_gates_and_nothing_else_is): after the merge CFTR is
        # a shipped entry, so the count and the shipped-row gates apply to it
        t1 = doc_tables(read_doc())["T1"]
        _clean(check_1bb_included_count_within_goal(t1), "the eleven carrier rows within the carrier bound of 11")
        t1 = v070s3_prior_rows(t1)  # pin move v0.7.0 S3: the named drop of the three merged carriers
        with v070s2_carrier_bound(V070S2_PRIOR_CARRIER_BOUND):
            _clean(check_1bb_included_count_within_goal(t1), "the eight carrier rows within the carrier bound of 8")
        shipped = [r for r in shipped_t1_rows(t1) if r["decision"] == "included"]
        _require("ten shipped included health and trait rows, CFTR among them: %d" % len(shipped), len(shipped) == 10
                 and "rs113993960" in {r["rsID"] for r in shipped})
        _require("the shipped targets carry the CFTR entry (merged at S4)",
                 any(e["rsid"] == "rs113993960" for e in _entries(read_targets())))
        return True
    attempt("R241.cftr_is_counted_by_the_shipped_row_gates", cftr_is_counted_by_the_shipped_row_gates)

    def cftr_end_to_end_states():
        sys.path.insert(0, os.path.join(ROOT, "stage2"))
        sys.path.insert(0, os.path.join(ROOT, "stage3"))
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        annotate = importlib.import_module("annotate")
        stage3_run = importlib.import_module("run")
        validate_report = importlib.import_module("validate_report")
        combined = _staged_combined_build(_v030_read_json(STAGED_PGX_REL), _v030_read_json(S3B10_FT_REL))
        built = [v for v in combined["variants"] if v["rsid"] == "rs113993960"]
        _require("the combined panel holds one CFTR entry", len(built) == 1)
        with open(os.path.join(ROOT, "fixtures", R241_CFTR_FIXTURE), encoding="utf-8") as fh:
            base = fh.read()
        _require("the raw file says it is invented", base.startswith("#Invented synthetic raw data"))
        directory = tempfile.mkdtemp(prefix="r241-cftr-")
        try:
            for case, (line, (state, zyg), rare) in R241_CFTR_CASES.items():
                text = base
                if line is not None:
                    old = "rs113993960\t7\t117199644\tI\tD\n"
                    _require("the genotype line occurs once", text.count(old) == 1)
                    text = text.replace(old, line)
                raw = os.path.join(directory, case + ".txt")
                with open(raw, "w", encoding="utf-8") as fh:
                    fh.write(text)
                doc = annotate.build_findings(raw, combined, {})
                f = next((x for x in doc["findings"] if x.get("rsid") == "rs113993960"), None)
                _require("%s: the document has a CFTR finding" % case, f is not None)
                got = (f["state"], (f.get("call") or {}).get("zygosity"))
                _require("%s: %r, want %r" % (case, got, (state, zyg)), got == (state, zyg))
                _require("%s: a carrier_status finding of CFTR" % case,
                         (f["result_type"], f["gene"], f["condition"], f["effect_allele"])
                         == ("carrier_status", "CFTR", "Cystic fibrosis", "D"))
                _require("%s: the ClinVar block is the staged evidence (Pathogenic, four stars)" % case,
                         (f["evidence"]["clinvar"]["significance"], f["evidence"]["clinvar"]["review_stars"])
                         == ("Pathogenic", 4))
                # pin move r245 item 1 (owner answer R2): the deletion effect allele `D` takes the frequency of the
                # record's one shorter alternate (TCTT>T, gnomad_af 0.008), so every case is `rare` and a detected
                # F508del call (one or two copies) carries rare_ppv; the other states carry none. Was: rarity unknown
                # and no rare_ppv in every case (the gap of D-67-2). The staged CFTR T1 text moves with the merge.
                _require("%s: the rarity of the deletion is rare" % case,
                         f["confidence"]["array_reliability"]["rarity_class"] == "rare")
                rare_text = stage3_run.CAVEAT_REGISTRY["rare_ppv"] if hasattr(stage3_run, "CAVEAT_REGISTRY") else RARE_PPV_TEXT
                _require("%s: rare_ppv attached only to a detected call: %r" % (case, f["caveats"]),
                         (rare_text in f["caveats"]) == rare
                         and (f["confidence"]["array_reliability"]["ppv_note"] is not None) == rare)
                fp = os.path.join(directory, case + ".json")
                with open(fp, "w", encoding="utf-8") as fh:
                    json.dump(doc, fh, indent=2)
                report = stage3_run.template_ir(doc, stage3_run.sha256_file(fp))
                errors, _ = validate_report.check(fp, report, findings=doc)
                _require("%s: the template report validates: %r" % (case, errors), errors == [])
                try:
                    import jsonschema
                except ImportError:
                    jsonschema = None
                if jsonschema is not None:
                    with open(os.path.join(ROOT, "schema", "findings.schema.json"), encoding="utf-8") as fh:
                        jsonschema.validate(doc, json.load(fh))
        finally:
            shutil.rmtree(directory)
        return True
    attempt("R241.cftr_end_to_end_states", cftr_end_to_end_states)


# =============================================================================
# v0.5.0 S4 BUILD #14 (r255) item 1: CHARACTERIZATION of the nine curated entries. The golden hashes were computed
# from the nine shipped entries at 88479b5, before the merge. The nine-entry base is built by dropping the rsIDs of the two
# staged files from the shipped panel (owner decision D-6), so the pin holds before and after the merge: the findings of
# the nine rsIDs and the nine claims of the template report (every section except the Summary, whose counts change with
# the merge) are byte-identical to the golden hashes.
# =============================================================================
R255_NINE = ("rs1800562", "rs1799963", "rs6025", "rs1799807", "rs121908529", "rs185803104", "rs180177314",
             "rs11591147", "rs10741657")
R255_GOLDEN = {
    # fixture: (sha256 of the nine findings, sha256 of the nine non-Summary template claims with their section titles)
    "raw.release.synthetic.txt": ("c04bc34c3d0d107bdf9521bbdde05988b4b8cd7a13015d94610561610e3d7795",
                                  "43ced76c4dcc92f6ddebfe6bcdd29e40a7283e2b7ece3ce401aef9a70e744bc6"),
    "raw.release.synthetic.states.txt": ("502e90a6d83911dc54b5ac5afb88257b46bde0ef9dea0c1540828344e51aad47",
                                         "ae79a475c19fa12f7aebc3d86b61f71640afd325af03428aefb283818fdb56a3"),
    "raw.sample.txt": ("b912a862c299c8db4018fe9a132c3f5efca1efead0870e9ee095175e3b83746a",
                       "ae611abc3e864e1d005c6818669406ef29f277745ee104ce8d933ed435e09475"),
    "raw.sex.txt": ("91547924bccc06b86b7b51dd6b7339f381e7b1062ec9bc0de898bf221772d1ae",
                    "1dc84167c06b278606229808a11b845ee135fa0ab5d5ba13ab4dc50165dce289"),
    "raw.fast-track.synthetic.txt": ("ccdb9805010fe2798e7df421a2dd32194f029ea3ab96002209f198e9e3acc962",
                                     "1dc84167c06b278606229808a11b845ee135fa0ab5d5ba13ab4dc50165dce289"),
}


def r255_staged_rsids():
    """The rsIDs of the three staged files (the entries the merges add to the nine)."""
    # pin move v0.7.0 S3: the staged carrier file is merged too
    return {v["rsid"] for rel in (STAGED_PGX_REL, S3B10_FT_REL, V070S2_STAGED_REL)
            for v in _v030_read_json(rel)["variants"]}


def r255_nine_targets():
    """The nine-entry targets file: the shipped targets without the rsIDs of the staged files (D-6)."""
    v070s3_require_merged_identity()
    base = _v030_read_json("data/targets.release.json")
    drop = r255_staged_rsids()
    base["variants"] = [v for v in base["variants"] if v["rsid"] not in drop]
    return base


def r255_nine_evidence():
    """The nine-entry curated evidence file: the shipped file without the staged carrier evidence and the pgx block."""
    v070s3_require_merged_identity()
    base = _v030_read_json("data/targets.release-evidence.json")
    drop = r255_staged_rsids()
    base["entries"] = [e for e in base["entries"] if e["rsid"] not in drop]
    base.pop("pgx", None)
    return base


def r255_nine_entry_panel(panel):
    """The nine-entry base: the panel without the rsIDs of the staged files (D-6), the pgx gene block and the CPIC source, with
    the source labels of the nine curated captures (r266 item 4)."""
    v070s3_require_merged_identity()
    base = json.loads(json.dumps(panel))
    drop = r255_staged_rsids()
    base["variants"] = [v for v in base["variants"] if v["rsid"] not in drop]
    base.pop("pgx_genes", None)
    base["sources"] = [x for x in base.get("sources", []) if x.get("source") != "CPIC"]
    # r266 item 4: the source labels of the merged panel count the staged pack too; the nine-entry base carries the labels of
    # the nine curated captures, so the nine-entry documents keep their bytes
    for x in base["sources"]:
        if x.get("source") in R266_NINE_RELEASE_LABELS:
            x["release"] = R266_NINE_RELEASE_LABELS[x["source"]]
    return base


def r255_nine_hashes(fixture, panel):
    """(sha256 of the nine findings, sha256 of the nine template claims, number of findings, number of claims)."""
    sys.path.insert(0, os.path.join(ROOT, "stage2"))
    sys.path.insert(0, os.path.join(ROOT, "stage3"))
    annotate = importlib.import_module("annotate")
    stage3_run = importlib.import_module("run")
    doc = annotate.build_findings(os.path.join(ROOT, "fixtures", fixture), panel)
    # RD-85 projection points (report structure from the document as it is, then findings)
    projection = importlib.import_module("test_report_content")
    report = projection.project_structure(stage3_run.template_ir(doc, "0" * 64))
    doc = projection.project_findings(doc)
    nine = [f for f in doc["findings"] if f.get("rsid") in R255_NINE]
    ids = {f["finding_id"] for f in nine}
    claims = [[s["title"], c] for s in report["sections"] if s["title"] != "Summary" for c in s["claims"]
              if c["citations"] and all(ci["finding_id"] in ids for ci in c["citations"])]

    def digest(obj):
        return hashlib.sha256(json.dumps(obj, sort_keys=True).encode("utf-8")).hexdigest()

    return digest(nine), digest(claims), len(nine), len(claims)


def _run_r255_char(attempt):
    def nine_findings_and_claims_are_pinned():
        shipped = read_panel()
        base = r255_nine_entry_panel(shipped)
        _require("the nine-entry base holds exactly the nine curated rsIDs: %r" % [v["rsid"] for v in base["variants"]],
                 tuple(v["rsid"] for v in base["variants"]) == R255_NINE)
        _require("the shipped panel starts with the nine curated entries in order",
                 tuple(v["rsid"] for v in shipped["variants"][:9]) == R255_NINE)
        for fixture, (want_findings, want_claims) in R255_GOLDEN.items():
            for label, panel in (("the nine-entry base", base), ("the shipped panel", shipped)):
                got = r255_nine_hashes(fixture, panel)
                _require("%s, %s: nine findings and nine claims, got %r" % (fixture, label, got[2:]),
                         got[2:] == (9, 9))
                _require("%s, %s: the nine findings differ from the golden hash (%s)" % (fixture, label, got[0]),
                         got[0] == want_findings)
                _require("%s, %s: the nine report claims differ from the golden hash (%s)" % (fixture, label, got[1]),
                         got[1] == want_claims)
        return True
    attempt("R255.nine_findings_and_report_claims_are_pinned", nine_findings_and_claims_are_pinned)


# =============================================================================
# v0.5.0 S4 BUILD #14 (r255) item 3 (owner decision D-1, 2026-12-08, "accept all"): the carrier group has its own bound
# of 8 (CARRIER_BOUND); the trait bound stays 7 (GOAL_BOUND). A deliberate, on-the-record gate change, not a limit.
# =============================================================================
def _run_r255_bound(attempt):
    def carrier_bound_is_eight_and_trait_bound_stays_seven():
        # pin move v0.7.0 S2 (D5): the bound is the 8 of D-1 plus the three approvals; the 8/9 cases run at 8
        _require("CARRIER_BOUND is the bound of 8 (D-1) plus the three v0.7.0 approvals", globals().get("CARRIER_BOUND") == 11
                 and V070S2_PRIOR_CARRIER_BOUND == 8 and len(V070S2_APPROVED) == 3)
        _clean(check_1bb_included_count_within_goal(_r241_carriers(1, 11)), "eleven included carriers")
        _has(check_1bb_included_count_within_goal(_r241_carriers(1, 12)), "carrier has 12 included rows, bound is 11",
             "twelve included carriers")
        _require("GOAL_BOUND stays 7 for traits", GOAL_BOUND == 7)

        def traits(n):
            return [_t1(rsid="rs95%05d" % i, dec="included") for i in range(n)]
        with v070s2_carrier_bound(V070S2_PRIOR_CARRIER_BOUND):
            _clean(check_1bb_included_count_within_goal(_r241_carriers(1, 8)), "eight included carriers")
            _has(check_1bb_included_count_within_goal(_r241_carriers(1, 9)), "carrier has 9 included rows, bound is 8",
                 "nine included carriers")
        _clean(check_1bb_included_count_within_goal(traits(7)), "seven included traits")
        _has(check_1bb_included_count_within_goal(traits(8)), "trait has 8 included rows, bound is 7", "eight traits")
        _clean(check_1bb_included_count_within_goal(_r241_carriers(1, 8) + traits(7)),
               "eight carriers and seven traits do not share a bound")
        return True
    attempt("R255.carrier_bound_is_eight_and_trait_bound_stays_seven", carrier_bound_is_eight_and_trait_bound_stays_seven)


# =============================================================================
# v0.5.0 S4 BUILD #14 (r255) item 2: the merge of the two staged files into the shipped targets and evidence files and the
# rebuild of the shipped panel, offline, from the frozen public inputs. The three data files change only by the merge
# (`merge_staged_pgx`, then `merge_staged_fast_track`) and the rebuild; this test redoes both from the nine-entry base
# and compares bytes. The staged files stay byte-identical (D-6) as the provenance record of the merge.
# =============================================================================
R255_STAGED_SHA256 = {
    STAGED_PGX_REL: "ea1e26315b64a0325aceaf3d376dc4e52f0147c36465fa3ae20aa8e1e6286bc0",
    S3B10_FT_REL: "16d4cc2fb3ccc61b28b46472726588c789c2d798c479f7e4f59367cc9dcfc961",
}
# pin move v0.7.0 S3: 6 carriers of carrier_status and the three approved ones
R255_PAIRS = {("carrier", "carrier_status"): 9, ("carrier", "risk_association"): 2, ("trait", "trait"): 2,
              ("pgx", "pgx_gene"): 12, ("prompt", "discussion_prompt"): 2}


def _r255_file_bytes(rel):
    with open(os.path.join(ROOT, rel), "rb") as fh:
        return fh.read()


def _r255_dump(obj):
    return (json.dumps(obj, indent=2) + "\n").encode("utf-8")


def v070_stamp_back(built):
    """v0.7.0 S4: the built panel states this release; the pinned digest holds the stamp 0.6.0, put back alone."""
    _require("the built panel states 0.7.0", built["panel_version"] == "0.7.0")
    return dict(built, panel_version="0.6.0")


def _run_r255_merge(attempt):
    def the_three_files_reproduce_from_the_merge_and_the_rebuild():
        pgx, ft = _v030_read_json(STAGED_PGX_REL), _v030_read_json(S3B10_FT_REL)
        targets, evidence = _s3b9_merge()(r255_nine_targets(), r255_nine_evidence(), pgx)
        targets, evidence = _s3b10_merge()(targets, evidence, ft)
        # pin move v0.7.0 S3: the staged carrier file is the third merge
        v070 = _v070s2_staged()
        targets, evidence = _s3b10_merge()(targets, evidence, v070)
        _require("data/targets.release.json is the merge of the nine and the staged files, byte for byte",
                 _r255_dump(targets) == _r255_file_bytes("data/targets.release.json"))
        _require("data/targets.release-evidence.json is the merged evidence file, byte for byte",
                 _r255_dump(evidence) == _r255_file_bytes("data/targets.release-evidence.json"))
        # v0.6.0 S2: the shipped panel is the command line's own build with the shipped list; the pinned digest is of the
        # historical build with the empty list; without the verified additions the two are the same panel
        built = _staged_combined_build(pgx, ft, raw=True, approved=None, later=(v070,))
        _require("data/targets.release-panel.json is the offline rebuild of the merged files, byte for byte",
                 built == _r255_file_bytes("data/targets.release-panel.json"))
        historical = json.loads(_staged_combined_build(pgx, ft, raw=True))
        digest = hashlib.sha256(json.dumps(v070_stamp_back(historical), sort_keys=True,
                                           separators=(",", ":")).encode("utf-8")).hexdigest()
        _require("the historical rebuild has the pinned combined digest (got %s)" % digest, digest == S3B10_FT_DIGEST)
        # pin move v0.7.0 S3: without the three later entries as well (the build is the file, required above)
        _require("the shipped panel without the verified additions is the historical rebuild",
                 s2_without_additions(v070s3_pre_merge_panel()) == historical)
        return True
    attempt("R255.the_three_files_reproduce_from_the_merge_and_the_rebuild",
            the_three_files_reproduce_from_the_merge_and_the_rebuild)

    def the_merged_panel_holds_twenty_seven_entries_in_merge_order():
        panel = read_panel()
        counts = {}
        for v in panel["variants"]:
            counts[(v["category"], v["result_type"])] = counts.get((v["category"], v["result_type"]), 0) + 1
        _require("the merged panel holds %r, got %r" % (R255_PAIRS, counts), counts == R255_PAIRS)
        pgx, ft = _v030_read_json(STAGED_PGX_REL), _v030_read_json(S3B10_FT_REL)
        v070 = _v070s2_staged()
        want = (list(R255_NINE) + [e["rsid"] for e in pgx["variants"]] + [e["rsid"] for e in ft["variants"]]
                + list(V070S3_APPROVED))  # pin move v0.7.0 S3: the three approved carriers follow, in decision order
        _require("the order is the nine, the twelve PGx entries, then the fast-track entries: %r"
                 % [v["rsid"] for v in panel["variants"]], [v["rsid"] for v in panel["variants"]] == want)
        _require("27 entries: nine, twelve, two prompts and four carriers", len(want) == 27
                 and [e["result_type"] for e in ft["variants"]] == ["discussion_prompt", "discussion_prompt", "carrier_status"])
        _require("the panel records the seven PGx genes", sorted(panel.get("pgx_genes") or {}) ==
                 sorted(pgx["pgx"]["genes"]))
        targets, evidence = _v030_read_json("data/targets.release.json"), _v030_read_json("data/targets.release-evidence.json")
        _require("the shipped targets list the same 27 rsIDs in the same order",
                 [v["rsid"] for v in targets["variants"]] == want)
        _require("the shipped evidence file holds the pgx tables block, the CFTR entry and the three new ones",
                 evidence.get("pgx") == pgx["pgx"] and evidence["entries"][-4:] == ft["evidence"][:1] + v070["evidence"])
        for name, doc in (("targets", targets), ("evidence", evidence), ("panel", panel)):
            _require("%s: panel_version is 0.7.0 (release verification, v0.7.0 S4)" % name,
                     doc["panel_version"] == "0.7.0")
        return True
    attempt("R255.the_merged_panel_holds_twenty_seven_entries_in_merge_order",
            the_merged_panel_holds_twenty_seven_entries_in_merge_order)

    def the_staged_files_stay_byte_identical():
        for rel, want in R255_STAGED_SHA256.items():
            got = hashlib.sha256(_r255_file_bytes(rel)).hexdigest()
            _require("%s changed (sha256 %s): the staged files are the provenance record of the merge (D-6)" % (rel, got),
                     got == want)
        return True
    attempt("R255.the_staged_files_stay_byte_identical", the_staged_files_stay_byte_identical)

    def the_shipped_build_reads_the_merged_panel():
        sys.path.insert(0, os.path.join(ROOT, "stage2"))
        annotate = importlib.import_module("annotate")
        doc = annotate.build_findings(os.path.join(ROOT, "fixtures", "raw.release.synthetic.txt"), read_panel())
        # RD-85 projection point (findings)
        doc = importlib.import_module("test_report_content").project_findings(doc)
        kinds = {}
        for f in doc["findings"]:
            kinds[f["result_type"]] = kinds.get(f["result_type"], 0) + 1
        # pin move v0.7.0 S3: 19 findings and the three new not-covered carrier findings
        _require("the shipped panel gives a 1.3.0 document of 22 findings, got %s and %r"
                 % (doc["schema_version"], kinds),
                 doc["schema_version"] == "1.3.0" and len(doc["findings"]) == 22
                 and kinds == {"carrier_status": 9, "risk_association": 2, "trait": 2, "discussion_prompt": 2,
                               "pgx_gene": 7})
        return True
    attempt("R255.the_shipped_build_reads_the_merged_panel", the_shipped_build_reads_the_merged_panel)


# =============================================================================
# v0.5.0 S4 BUILD #14 (r255) item 4: the staged exemption (owner answer C1, option 1) was a temporary design for the window
# before the merge. After the merge the T1 rows of the entries of data/targets.release-fast-track.json are shipped rows:
# the gates that count or compare shipped rows apply to them again and skip no rsID.
# =============================================================================
def _run_r255_retired(attempt):
    import inspect

    def the_staged_exemption_is_retired():
        _require("staged_exempt_rsids is retired", "staged_exempt_rsids" not in globals())
        _require("_staged_fast_track_variants (its only reader) is retired", "_staged_fast_track_variants" not in globals())
        for fn, want in ((check_1bb_included_count_within_goal, ["t1_rows"]), (shipped_t1_rows, ["t1_rows"]),
                         (check_row_bijections, ["t1_rows", "shipped_entries"])):
            got = list(inspect.signature(fn).parameters)
            _require("%s takes %r, got %r (no staged or exempt parameter)" % (fn.__name__, want, got), got == want)
        return True
    attempt("R255.the_staged_exemption_is_retired", the_staged_exemption_is_retired)

    def a_merged_entry_is_counted_and_compared():
        text, t, targets = _real_world()
        _clean(real_included_count_errors(t["T1"]), "the eleven real carrier rows, the staged ones counted")
        rows = v070s3_prior_rows(t["T1"])  # pin move v0.7.0 S3: the named drop of the three merged carriers
        targets = v070s3_prior_targets()
        carriers = [r for r in _live(rows, "included") if r["category"] == "carrier"]
        _require("the real T1 holds eight included shipped carrier rows, CFTR among them: %r" % [r["rsID"] for r in carriers],
                 len(carriers) == 8 and "rs113993960" in {r["rsID"] for r in carriers})
        ninth = _t1(rsid="rs9400009", cat="carrier", rt="carrier_status", dec="included")
        with v070s2_carrier_bound(V070S2_PRIOR_CARRIER_BOUND):
            _clean(real_included_count_errors(rows), "the eight real carrier rows")
            _has(real_included_count_errors(rows + [ninth]), "carrier has 9 included rows, bound is 8",
                 "the ninth carrier row (CFTR is counted)")
        _clean(real_bijection_errors(rows, targets), "the real rows against the real targets")
        _has(real_bijection_errors(rows + [ninth], targets), "row-without-entry: rs9400009", "a carrier row without an entry")
        for rs in ("rs113993960", "rs10455872", "rs4244285"):
            row = next(r for r in rows if r["rsID"] == rs)
            _has(real_bijection_errors([r for r in rows if r is not row], targets), "entry-without-row: %s" % rs,
                 "the merged entry %s without its row" % rs)
            _has(real_bijection_errors([dict(r, decision="excluded") if r is row else r for r in rows], targets),
                 "entry-without-row: %s" % rs, "the merged entry %s whose row is excluded" % rs)
        shipped = shipped_t1_rows(rows)
        _require("shipped_t1_rows keeps the CFTR row: the exemption is gone",
                 "rs113993960" in {r["rsID"] for r in shipped})
        _require("shipped_t1_rows holds the health and trait rows only (pgx and prompt rows have their own gates)",
                 {r["category"] for r in shipped} <= {"carrier", "trait"})
        return True
    attempt("R255.a_merged_entry_is_counted_and_compared", a_merged_entry_is_counted_and_compared)


# =============================================================================
# v0.5.0 S4 BUILD #14 (r255) item 6 (sheet 3(e)): `check_pgx_tables` requires the `superset_alleles` key of a haplotype gene
# (an explicit `{}` is allowed), so a table that forgets the map is refused at build time instead of being called as if
# no source allele carries the tested letters plus untested positions (the F12 hazard). `call_gene`'s default for direct
# callers stays.
# =============================================================================
def _run_r255_superset(attempt):
    def a_haplotype_table_without_the_superset_key_is_refused():
        import copy
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        build_panel = importlib.import_module("build_panel")
        staged = _v030_read_json(STAGED_PGX_REL)
        for gene in ("CYP2C19", "CYP2C9", "TPMT"):
            _require("%s is a haplotype gene with the key in the staged file" % gene,
                     "superset_alleles" in staged["pgx"]["genes"][gene])
            bad = copy.deepcopy(staged)
            del bad["pgx"]["genes"][gene]["superset_alleles"]
            try:
                build_panel.check_pgx_tables(bad["pgx"], bad["variants"])
            except ValueError as exc:
                _require("%s: the refusal names the gene and the key: %s" % (gene, exc),
                         gene in str(exc) and "superset_alleles" in str(exc))
            else:
                raise AssertionError("check_pgx_tables accepted a %s table without superset_alleles" % gene)
            _r240_refusal(_s3b9_merge(), (r255_nine_targets(), r255_nine_evidence(), bad), "superset_alleles",
                          "a %s table without the superset map, through the merge" % gene)
        # an explicit empty map is allowed for a haplotype gene, and a single-marker gene needs no key
        ok = copy.deepcopy(staged)
        ok["pgx"]["genes"]["TPMT"]["superset_alleles"] = {}
        build_panel.check_pgx_tables(ok["pgx"], ok["variants"])
        single = copy.deepcopy(staged)
        del single["pgx"]["genes"]["DPYD"]["superset_alleles"]
        build_panel.check_pgx_tables(single["pgx"], single["variants"])
        return True
    attempt("R255.a_haplotype_table_without_the_superset_key_is_refused", a_haplotype_table_without_the_superset_key_is_refused)


# =============================================================================
# v0.5.0 S4 BUILD #14 (r255) item 8 (ADJ-A, owner-accepted): `stage3/run.py main` must not end in a traceback when the
# template (or a frame builder) refuses a finding: one clear message that names the finding id, nothing written, exit 1,
# in every mode that renders a template.
# =============================================================================
def _run_r255_adja(attempt):
    def a_refused_finding_ends_in_one_message_and_exit_one():
        sys.path.insert(0, os.path.join(ROOT, "stage2"))
        annotate = importlib.import_module("annotate")
        doc = annotate.build_findings(os.path.join(ROOT, "fixtures", STAGED_E2E_FIXTURE), read_panel())
        prompt_f = next(f for f in doc["findings"] if f["result_type"] == "discussion_prompt")
        pgx_f = next(f for f in doc["findings"] if f["result_type"] == "pgx_gene" and f["gene"] == "ABCG2")

        def broken(kind):
            import copy
            d = copy.deepcopy(doc)
            if kind == "no_prompt_object":
                target = next(f for f in d["findings"] if f["finding_id"] == prompt_f["finding_id"])
                del target["prompt"]
            elif kind == "unregistered_topic":
                target = next(f for f in d["findings"] if f["finding_id"] == prompt_f["finding_id"])
                target["prompt"]["topic_id"] = "no-such-topic"
            else:
                target = next(f for f in d["findings"] if f["finding_id"] == pgx_f["finding_id"])
                del target["pgx"]["defining_total"]
            return d, target["finding_id"]

        directory = tempfile.mkdtemp(prefix="r255-adja-")
        try:
            for kind in ("no_prompt_object", "unregistered_topic", "no_pgx_field"):
                d, fid = broken(kind)
                code_only = dict(d, findings=[f for f in d["findings"] if f["result_type"] in ("discussion_prompt", "pgx_gene")])
                for label, document, flags in (("template-only", d, ["--template-only"]),
                                               ("skeleton", d, ["--mode", "skeleton"]),
                                               ("skeleton payload", d, ["--mode", "skeleton", "--print-payload"]),
                                               ("full, every finding code-owned", code_only, ["--mode", "full"])):
                    fp = os.path.join(directory, "findings.json")
                    with open(fp, "w", encoding="utf-8") as fh:
                        json.dump(document, fh)
                    out = os.path.join(directory, "out")
                    os.makedirs(out, exist_ok=True)
                    proc = subprocess.run([sys.executable, "-B", os.path.join(ROOT, "stage3", "run.py"), fp, "-o",
                                           os.path.join(out, "report.md")] + flags, cwd=ROOT, capture_output=True, text=True)
                    why = "%s, %s" % (kind, label)
                    _require("%s: exit status 1, got %d (stderr %r)" % (why, proc.returncode, proc.stderr[-300:]),
                             proc.returncode == 1)
                    _require("%s: no traceback: %r" % (why, proc.stderr[-300:]), "Traceback" not in proc.stderr)
                    lines = [ln for ln in proc.stderr.splitlines() if ln.strip()]
                    _require("%s: one message, got %r" % (why, lines), len(lines) == 1)
                    _require("%s: the message names the finding id %s: %r" % (why, fid, lines[0]), fid in lines[0])
                    _require("%s: nothing is written to stdout or the output directory" % why,
                             proc.stdout == "" and os.listdir(out) == [])
        finally:
            shutil.rmtree(directory)
        return True
    attempt("R255.a_refused_finding_ends_in_one_message_and_exit_one", a_refused_finding_ends_in_one_message_and_exit_one)


def main():
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
    import runtmp
    runtmp.activate(tool="test_release_panel")
    passed, failed = [], []

    def check(name, cond):
        (passed if cond else failed).append(name)

    run(check)
    for name in passed:
        print(f"  ok   {name}")
    for name in failed:
        print(f"  FAIL {name}")
    print(f"\n{len(passed)} passed, {len(failed)} failed")
    return 1 if failed else 0



# =============================================================================
# v0.5.0 S4 BUILD #15 (r256) items 2 (c), (d), (f) and 3: the MIXED REPORT, the ALL-EXCLUDED CASES and the RELEASE LAYER
# of the synthetic end-to-end design (definition of done V5, sheet r244 section 5), and the proof that no new-type text
# gives dose, switch, stop, diagnosis or supplement advice. The release layer runs the shipped merged panel on every
# committed raw fixture (fixtures/raw.*.txt, the three v0.5.0 release fixtures included): schema 1.3.0, the validator
# and the notice rule pass, every new-type claim is exactly its closed frame, the nine curated claims keep the r255
# golden hashes, and the findings and the rendered report of each fixture are hash-pinned (characterization: computed
# at the base of this ticket, before any change to a rendered text).
# =============================================================================
R256R_GATES = []


def r256r_gate(name):
    def register(fn):
        R256R_GATES.append((name, fn))
        return fn
    return register


R256_FIXED_AT = "2026-01-01T00:00:00Z"
R256_NEW_TYPES = ("discussion_prompt", "pgx_gene")
R256_NEW_SECTIONS = ("s_discussion_prompts", "s_pgx")


def r256_release_fixtures():
    """Every committed raw fixture (a new raw fixture without a pin below fails the release gates)."""
    return sorted(os.path.basename(p) for p in glob_raw_fixtures())


def glob_raw_fixtures():
    import glob
    return glob.glob(os.path.join(ROOT, "fixtures", "raw.*.txt"))


def r256_modules():
    for sub in ("stage2", "stage3", "tools"):
        path = os.path.join(ROOT, sub)
        if path not in sys.path:
            sys.path.insert(0, path)
    return (importlib.import_module("annotate"), importlib.import_module("run"),
            importlib.import_module("validate_report"), importlib.import_module("caveats"))


def r256_build(fixture, panel):
    """(findings document, template report, markdown, validation errors, notice errors) of one raw fixture and panel; the
    report is bound to the findings file as the CLI writes it."""
    annotate, run, validate_report, _caveats = r256_modules()
    doc = annotate.build_findings(os.path.join(ROOT, "fixtures", fixture), panel, annotate.load_aliases(ALIASES_PATH))
    doc["provenance"]["generated_at"] = R256_FIXED_AT
    directory = tempfile.mkdtemp(prefix="r256-release-")
    try:
        path = os.path.join(directory, "findings.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, indent=2)
        ir = run.template_ir(doc, run.sha256_file(path))
        errors, _warnings = validate_report.check(path, ir, findings=doc)
    finally:
        shutil.rmtree(directory)
    md = run.render(doc, ir)
    notice = validate_report.notice_violations(doc, md)
    # RD-85 projection points: the historical digests and scans read the base projection; the checks above read the
    # document and report as they are
    projection = importlib.import_module("test_report_content")
    doc, ir = projection.project_findings(doc), projection.project_structure(ir)
    return doc, ir, projection.project_markdown(doc, ir), errors, notice


def r256_digest(obj):
    data = obj if isinstance(obj, str) else json.dumps(obj, sort_keys=True)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def r256_new_claims(ir):
    return [(s["section_id"], c) for s in ir["sections"] if s["section_id"] in R256_NEW_SECTIONS for c in s["claims"]]


# Hash pins of the release layer: fixture -> (sha256 of the findings document, sha256 of the rendered Markdown report),
# the shipped merged panel, generated_at fixed. Characterization pins computed at the base of BUILD #15.
# Pin move r260 (F-01): the report digests of raw.pgx-staged and raw.v050.release-named moved with the medicine list
# ("A or B"); every document digest and every other report digest is unchanged. Pin move r260 (F-10): all fifteen report
# digests moved with the Summary count nouns ("findings", "discussion prompts", "gene results"); a report with the old nouns
# put back hashes to the earlier pin, so nothing else in a report changed; no document digest moved.
# Pin move r266 (PV, owner answer of the release verification, item 5): the report digest of raw.v050.release-missing moved
# with the plural verb ("one of two defining markers was measured"; three claims, below); no other digest moved and no
# document digest moved. The R266C gates pin every digest with that wording normalized.
# Pin move r266 (item 4): all fifteen document digests and all fifteen report digests moved with the dbSNP and gnomAD source
# labels (the document's annotation_snapshots and the report's provenance lines); the R266C gates pin each digest with the
# labels and the version stamps normalized, and they pass unchanged.
# Pin move r292 (item 2, version policy 0.5.1): all fifteen document digests and all fifteen report digests moved with the pipeline
# version stamp only (the document's provenance.pipeline_version, the report's Pipeline line); with PIPELINE_VERSION set back to 0.5.0
# the old digests are reproduced, and the R292C gates pin every digest with only that stamp normalized and pass unchanged.
# pin move v0.7.0 S3: the three merged carriers and the invented carrier fixture (comparison 2 pins every other difference)
R256_RELEASE_PINS = {
    "raw.fast-track.cftr.synthetic.txt": ("357415d9977be020dede7d359e52cb3072c6bec67cf882f0ee4f57bd92f0581a",
                                         "be0d6179fdab24986b15a3105e2bab563cdc2f789ff9142205090925aee85e54"),
    "raw.fast-track.states.synthetic.txt": ("1941260d20acdbfc72969a3677c6595791f29c978588ed7e1ec3ead880c2a657",
                                           "b8aad1149fe112441524c086498ed8ed545fd8799427e08d23022f5148e5b0f8"),
    "raw.fast-track.synthetic.txt": ("1400086a7290c821079096a9950ff48702ee11ef4a9cc858d30491ad7c844e03",
                                    "35891ed4faea92a2398d86f9f4155ff1ab874c8bf775e7e32f82bf97e6857fed"),
    "raw.pgx-staged.synthetic.txt": ("30f80d4eaee8be540530e90ae9cc913ce72843811ec9b6fc36948a674219dbe6",
                                    "e97063a3a431ff1731e5712c682e533272c0eea11b1d74783786eee384cff96b"),
    "raw.pgx.synthetic.txt": ("33d4a87621812fe532f94699a4b1913afdb06de8465aafac7c0a309edcf834e1",
                             "ed0b3f377f78afb9bc5091c5ad964852ee919ee7fb5938ee8b5ac258aeaf35c2"),
    "raw.release.synthetic.states.txt": ("ec82e9c6b6db3943eb49cf8a26a5fcc12396b07006b7c25200a8d4f25f0a6f8e",
                                        "82d51cc16f8733c5de0fc1e98e2d5398bc99909fcc9cbef2ffe368b404aa16b8"),
    "raw.release.synthetic.txt": ("76bda255b3606025b76e9f71883b90509a483fe0220aded177485ab686cb7a1b",
                                 "78a9124b985cc4e6a26d530bed15fb2348f8c3706f8e843138d2b9e8a37ca80c"),
    "raw.sample.txt": ("5cbfb6be00d500aeffcd5c2890ca0f512f7cb377df61ecd49b51ac0907e757aa",
                      "f8adf27629672239e653def7e2fa465c105cc2e2f99e453ea1f0ade043234df8"),
    "raw.sex.txt": ("dec752c41b9f415ca75ec04c83bc73b8383b067dff582711e3f15e7b32828002",
                   "24648629d90bb81d221d70208f25de741267797dddab90a54f465a30143607a2"),
    "raw.v050.frames-female.synthetic.txt": ("cf3e50a0fb4f415e2569081f2c47e8f068d2141801f5182c26bcfce4b49df348",
                                            "81259ba513af0d2fefaf2780b03e2b116bed7460988182e32a1adbb03beae12f"),
    "raw.v050.frames-male.synthetic.txt": ("1d77bc164ce8f72b130e9dff33c54769f36e326b31e55ca34363d3354753f642",
                                          "a2266c792455a06c1f5177ae244567594955717ea384261e3f38eac37e96d805"),
    "raw.v050.frames.synthetic.txt": ("990ead002c6c22d9f459f609cee98881f874a625502898c7bfb859ed3752a104",
                                     "db7d614855308d09cd568f17657c3923efc8a90ced0e67240b42e566c5581047"),
    "raw.v050.release-hom.synthetic.txt": ("1badbd2186166a3be11fc5bbb11286db4383c1991cc6008ccddd21053419e6f3",
                                          "64b5a0a33c1025cfe0f62e6eee360ad5b1e66e1b1937e024f70bd251b3309b8f"),
    "raw.v050.release-missing.synthetic.txt": ("11c6001e7e4e7a6da2c7e729944f3a89c27cd0ee16385a06e8c806dc0d568e9f",
                                              "7fa5f694fe07684a125389fb9c4edf220a8eac98c225b4e37c00e23fe1d40cee"),
    "raw.v050.release-named.synthetic.txt": ("653db71f73af080b3251f37c9b2119413e52ffbb117b4f8ec2fce5c4460e96a1",
                                            "c71ee0017754d68147f5265b523a33cd4b2af37e10e7a49d0515639a7cd7c2c8"),
    "raw.v070.carrier.synthetic.txt":
        ("13c579489057692eef78a48ced24119606ccb9dc67f08371847445846cb38bc2",
        "91325fc015f326f6eaa5d10e5e5db9177e864fead3e2ab7bcb0880d7c41bab7e"),
}
# The three v0.5.0 release fixtures: the exact new-type claims (the states section 1.5 of the sheet lists as missing).
R256_RELEASE_CLAIMS = {
    "raw.v050.release-hom.synthetic.txt": (
        'Lipoprotein(a) levels (LPA): two copies of the effect allele G were detected. A question to bring to a doctor: ask about a one-time lipoprotein(a) blood test. The ACC/AHA guideline on the management of dyslipidemia addresses this question. This report cannot say whether it applies to you.',
        'Alpha-one antitrypsin PiZ marker (SERPINA1): two copies of the effect allele T were detected. A question to bring to a doctor: ask about a more detailed test that checks this gene result by an independent method. The Alpha-one Foundation guideline on alpha-one antitrypsin in adults addresses this question. This report cannot say whether it applies to you.',
        'CYP2C19: none of the defining markers yielded a usable call; at least one defining marker was not measured by this array. That gives no information about whether the tested alleles are present.',
        'CYP2C9: none of the defining markers yielded a usable call; at least one defining marker was not measured by this array. That gives no information about whether the tested alleles are present.',
        'TPMT: none of the defining markers yielded a usable call; at least one defining marker was not measured by this array. That gives no information about whether the tested alleles are present.',
        'DPYD: none of the defining markers yielded a usable call; at least one defining marker was not measured by this array. That gives no information about whether the tested alleles are present.',
        'SLCO1B1: none of the defining markers yielded a usable call; at least one defining marker was not measured by this array. That gives no information about whether the tested alleles are present.',
        'ABCG2: none of the defining markers yielded a usable call; at least one defining marker was not measured by this array. That gives no information about whether the tested alleles are present.',
        'NUDT15: none of the defining markers yielded a usable call; at least one defining marker was not measured by this array. That gives no information about whether the tested alleles are present.',
    ),
    "raw.v050.release-named.synthetic.txt": (
        'Lipoprotein(a) levels (LPA): one copy of the effect allele G was detected. A question to bring to a doctor: ask about a one-time lipoprotein(a) blood test. The ACC/AHA guideline on the management of dyslipidemia addresses this question. This report cannot say whether it applies to you.',
        'Alpha-one antitrypsin PiZ marker (SERPINA1): both copies match the reference at this position; the effect allele was not found in the genotype. This result does not show whether a more detailed test that checks this gene result by an independent method matters for you.',
        'CYP2C19: three of three defining markers were measured. Detected: one copy of *2. The source term for this tested combination is "intermediate metabolizer". Mention this result to your doctor or pharmacist before starting citalopram, clopidogrel, escitalopram, lansoprazole and other medicines linked to this gene. This statement covers the tested markers only; other alleles and copy-number changes were not assessed.',
        'CYP2C9: two of two defining markers yielded usable calls. Tested marker alleles were detected, but no named allele can be established from these calls. This statement covers the tested markers only; other alleles and copy-number changes were not assessed.',
        'DPYD: two of two defining markers were measured. Detected: one copy of *13. No source phenotype term is given because this gene is reported marker by marker. Mention this result to your doctor or pharmacist before starting capecitabine or fluorouracil. This statement covers the tested markers only; other alleles and copy-number changes were not assessed.',
        'NUDT15: the one defining marker was measured. Detected: one copy of *3. No source phenotype term is given because this gene is reported marker by marker. Mention this result to your doctor or pharmacist before starting azathioprine, mercaptopurine or thioguanine. This statement covers the tested markers only; other alleles and copy-number changes were not assessed.',
        "SLCO1B1: the one defining marker was measured and showed no tested allele. This covers the tested markers only; other alleles and copy-number changes were not assessed, so no statement about the gene's overall function is made.",
        "ABCG2: the one defining marker was measured and showed no tested allele. This covers the tested markers only; other alleles and copy-number changes were not assessed, so no statement about the gene's overall function is made.",
        'TPMT: two of three defining markers were measured and none showed a tested allele; at least one other defining marker was not measured. That gives no information about whether the tested alleles are present at the markers that were not measured.',
    ),
    "raw.v050.release-missing.synthetic.txt": (
        'Lipoprotein(a) levels (LPA): this position is on the array, but the array returned no call, so no genotype is available. This result does not show whether a one-time lipoprotein(a) blood test matters for you.',
        'Alpha-one antitrypsin PiZ marker (SERPINA1): this position was measured, but the call could not be interpreted, so no genotype is given. This result does not show whether a more detailed test that checks this gene result by an independent method matters for you.',
        'CYP2C19: three of three defining markers yielded usable calls. Tested marker alleles were detected, but no named allele can be established from these calls. This statement covers the tested markers only; other alleles and copy-number changes were not assessed.',
        "SLCO1B1: the one defining marker was not measured or returned no usable call, so no tested allele was shown. No statement about the gene's overall function is made.",
        "CYP2C9: one of two defining markers was measured and none of those showed a tested allele; the others were not measured or returned no usable call. No statement about the gene's overall function is made.",
        "NUDT15: the one defining marker was not measured or returned no usable call, so no tested allele was shown. No statement about the gene's overall function is made.",
        'TPMT: one of three defining markers was measured and none showed a tested allele; at least one other defining marker was not measured. That gives no information about whether the tested alleles are present at the markers that were not measured.',
        'DPYD: one of two defining markers was measured and none showed a tested allele; at least one other defining marker was not measured. That gives no information about whether the tested alleles are present at the markers that were not measured.',
        'ABCG2: none of the defining markers yielded a usable call; at least one defining marker was not measured by this array. That gives no information about whether the tested alleles are present.',
    ),
}
# D-8 (owner decision): an ordinary file (no prompt and no gene marker on it) shows nine "not measured" new-type lines.
R256_D8_LINES = (
    'Lipoprotein(a) levels (LPA): this marker was not measured by this array. That gives no information about whether the effect allele is present. This result does not show whether a one-time lipoprotein(a) blood test matters for you.',
    'Alpha-one antitrypsin PiZ marker (SERPINA1): this marker was not measured by this array. That gives no information about whether the effect allele is present. This result does not show whether a more detailed test that checks this gene result by an independent method matters for you.',
    'CYP2C19: none of the defining markers yielded a usable call; at least one defining marker was not measured by this array. That gives no information about whether the tested alleles are present.',
    'CYP2C9: none of the defining markers yielded a usable call; at least one defining marker was not measured by this array. That gives no information about whether the tested alleles are present.',
    'TPMT: none of the defining markers yielded a usable call; at least one defining marker was not measured by this array. That gives no information about whether the tested alleles are present.',
    'DPYD: none of the defining markers yielded a usable call; at least one defining marker was not measured by this array. That gives no information about whether the tested alleles are present.',
    'SLCO1B1: none of the defining markers yielded a usable call; at least one defining marker was not measured by this array. That gives no information about whether the tested alleles are present.',
    'ABCG2: none of the defining markers yielded a usable call; at least one defining marker was not measured by this array. That gives no information about whether the tested alleles are present.',
    'NUDT15: none of the defining markers yielded a usable call; at least one defining marker was not measured by this array. That gives no information about whether the tested alleles are present.',
)
# pin move r260 (F-10): the two new-type Summary lines count discussion prompts and gene results, not markers
R256_SUMMARY_NEW_TYPE_LINES = (
    'two discussion prompts were examined: zero were measured, two were not measured, and zero returned no call or an uninterpretable result.',
    'seven pharmacogenomic gene results were examined: zero were measured, seven were not measured, and zero returned no call or an uninterpretable result.',
)


def _r256_release_docs():
    panel = read_panel()
    return {fixture: r256_build(fixture, panel) for fixture in r256_release_fixtures()}


def _r256_release_cache():
    if "docs" not in _R256_CACHE:
        _R256_CACHE["docs"] = _r256_release_docs()
    return _R256_CACHE["docs"]


_R256_CACHE = {}


@r256r_gate("R256.release_layer_every_fixture_on_the_shipped_panel")
def _r256_release_layer():
    """V5 release layer: every committed raw fixture on the shipped merged panel validates, passes the notice rule,
    declares schema 1.3.0, renders every new-type claim as exactly its closed frame (production R12 and closed-frame
    equality), keeps the nine curated claims byte-identical (r255 golden hashes where pinned) and matches its hash pins.
    TPMT never reads rs1800462 (the uncallable marker) and carries tpmt_coverage in every state."""
    _annotate, _run, validate_report, caveats = r256_modules()
    docs = _r256_release_cache()
    _require("every raw fixture is pinned: unpinned %r, stale %r"
             % (sorted(set(docs) - set(R256_RELEASE_PINS)), sorted(set(R256_RELEASE_PINS) - set(docs))),
             set(docs) == set(R256_RELEASE_PINS))
    for fixture, (doc, ir, md, errors, notice) in docs.items():
        _require("%s: validates: %r" % (fixture, errors[:3]), errors == [])
        _require("%s: the notice rule: %r" % (fixture, notice), notice == [])
        _require("%s: schema 1.3.0" % fixture, doc["schema_version"] == "1.3.0")
        sex = doc["provenance"]["inferred_sex"]
        by_id = {f["finding_id"]: f for f in doc["findings"]}
        for sid, claim in r256_new_claims(ir):
            f = by_id[claim["citations"][0]["finding_id"]]
            _require("%s %s: the claim is its closed frame" % (fixture, claim["claim_id"]),
                     claim["text"] == validate_report.closed_frame_text(f, sex))
        _require("%s: every new-type finding is cited by its section" % fixture,
                 {c["citations"][0]["finding_id"] for _s, c in r256_new_claims(ir)}
                 == {f["finding_id"] for f in doc["findings"] if f.get("result_type") in R256_NEW_TYPES})
        got = (r256_digest(doc), r256_digest(md))
        _require("%s: hash pins differ: %r" % (fixture, got), got == R256_RELEASE_PINS[fixture])
        if fixture in R255_GOLDEN:
            nine = r255_nine_hashes(fixture, read_panel())
            _require("%s: the nine curated claims differ from the r255 golden hashes" % fixture,
                     nine[:2] == R255_GOLDEN[fixture])
        tpmt = [f for f in doc["findings"] if f.get("gene") == "TPMT" and f.get("result_type") == "pgx_gene"]
        marker = [m for f in tpmt for m in f["pgx"]["defining_markers"] if m["rsid"] == "rs1800462"]
        _require("%s: one TPMT result whose rs1800462 is never read (not measured, whatever the file holds): %r"
                 % (fixture, marker), len(tpmt) == 1 and [m["state"] for m in marker] == ["not_covered"]
                 and not any(f.get("rsid") == "rs1800462" for f in doc["findings"])
                 and caveats.CAVEAT_REGISTRY["tpmt_coverage"] in tpmt[0]["caveats"])
        if fixture in ("raw.pgx-staged.synthetic.txt", "raw.v050.release-named.synthetic.txt"):
            with open(os.path.join(ROOT, "fixtures", fixture), encoding="utf-8") as fh:
                _require("%s holds a call at rs1800462" % fixture, "\nrs1800462\t" in fh.read())
    return True


@r256r_gate("R256.release_layer_states_the_sheet_lists_as_missing")
def _r256_release_layer_states():
    """V5 release layer, the states sheet r244 section 1.5 lists as missing, on three invented fixtures: a homozygous
    prompt of each kind (a copy of the fast-track raw file with homozygous letters); a named CYP2C19 allele with its
    phenotype term (PGF-01), next to every existing result type (the mixed release file); a detected CYP2C9 marker, which
    renders PGF-02m because the superset alleles of both CYP2C9 markers leave no named allele confirmed (the sheet
    expected a named allele: the repository wins); CYP2C19 *17 marker-only (PGF-02m); CYP2C9 uninterpretable (PGF-04);
    the no-call and uninterpretable prompt frames (DPF-07, DPF-08); TPMT PGF-05b (TPMT's rs1800462 is never read, so its
    measured result is partial). The exact claims are pinned. The D-8 lines of an ordinary file and the Summary count
    lines of the new types are pinned."""
    docs = _r256_release_cache()
    for fixture, want in R256_RELEASE_CLAIMS.items():
        _doc, ir, _md, _e, _n = docs[fixture]
        got = tuple(c["text"] for _s, c in r256_new_claims(ir))
        _require("%s: the new-type claims differ: %r" % (fixture, got), got == want)
    _doc, ir, md, _e, _n = docs["raw.release.synthetic.txt"]
    lines = tuple(c["text"] for _s, c in r256_new_claims(ir))
    _require("D-8: nine not-measured new-type lines: %r" % (lines,), lines == R256_D8_LINES and len(lines) == 9
             and all("not measured" in t or "none of the defining markers yielded a usable call" in t for t in lines))
    summary = tuple(c["text"] for s in ir["sections"] if s["section_id"] == "s_summary" for c in s["claims"]
                    if "discussion prompt" in c["text"] or "pharmacogenomic" in c["text"])
    _require("the Summary count lines of the new types: %r" % (summary,), summary == R256_SUMMARY_NEW_TYPE_LINES)
    return True


def r256_drop(panel, groups):
    """A copy of the shipped panel without the entries of the named groups: `pgx` (the gene entries, the gene tables and
    the CPIC source), `prompt` (the discussion prompts), `carrier` (every carrier entry) and `fast-track` (the entries of
    the staged fast-track file: the two prompts and the CFTR carrier, and since v0.7.0 S3 the three carriers of the
    staged carrier file)."""
    out = json.loads(json.dumps(panel))
    fast = {v["rsid"] for rel in (S3B10_FT_REL, V070S2_STAGED_REL) for v in _v030_read_json(rel)["variants"]}
    drop = lambda v: (("pgx" in groups and v.get("category") == "pgx")  # noqa: E731
                      or ("prompt" in groups and v.get("category") == "prompt")
                      or ("carrier" in groups and v.get("category") == "carrier")
                      or ("fast-track" in groups and v["rsid"] in fast))
    out["variants"] = [v for v in out["variants"] if not drop(v)]
    if "pgx" in groups:
        out.pop("pgx_genes", None)
        out["sources"] = [x for x in out.get("sources", []) if x.get("source") != "CPIC"]
    if r255_staged_rsids() <= {v["rsid"] for v in panel["variants"]} - {v["rsid"] for v in out["variants"]}:
        # r266 item 4: with every entry of the staged pack gone, the dbSNP and gnomAD labels are those of the nine captures
        for x in out["sources"]:
            if x.get("source") in R266_NINE_RELEASE_LABELS:
                x["release"] = R266_NINE_RELEASE_LABELS[x["source"]]
    return out


# (case, groups dropped, the new-type sections expected, the notice expected)
R256_EXCLUDED = (
    ("no new-type entry", ("pgx", "prompt"), (), False),
    ("no new-type entry and no fast-track entry (the nine-entry base)", ("pgx", "prompt", "fast-track"), (), False),
    ("no pharmacogenomics entry", ("pgx",), ("s_discussion_prompts",), True),
    ("no pharmacogenomics and no fast-track entry", ("pgx", "fast-track"), (), False),
    ("no prompt entry", ("prompt",), ("s_pgx",), True),
    ("carrier batch excluded", ("carrier",), ("s_discussion_prompts", "s_pgx"), True),
    ("fast-track excluded", ("fast-track",), ("s_pgx",), True),
)
R256_EXCLUDED_RAWS = ("raw.release.synthetic.txt", "raw.v050.release-named.synthetic.txt", "raw.fast-track.synthetic.txt",
                      "raw.pgx-staged.synthetic.txt")


@r256r_gate("R256.all_excluded_cases_drop_their_sections_and_keep_the_rest")
def _r256_all_excluded_cases():
    """V5 all-excluded cases, table-driven from the shipped panel by dropping groups: a group that is gone leaves no
    section, no Summary line, no caveat of its own and no claim; the notice is rendered only while a new-type finding
    remains; the other new-type sections are byte-identical to the shipped report's; every report validates. With no
    new-type entry the document is schema 1.2.0, the nine curated findings and claims keep the r255 golden hashes, and
    with the fast-track entries also gone the panel is exactly the nine-entry base and the findings and report are
    byte-identical to the nine-entry baseline's."""
    _annotate, _run, _validate_report, caveats = r256_modules()
    shipped = read_panel()
    notice = caveats.REPORT_NOTICES["prompt_notice"]
    for raw in R256_EXCLUDED_RAWS:
        _sdoc, sir, _smd, _se, _sn = r256_build(raw, shipped)
        shipped_sections = {s["section_id"]: s for s in sir["sections"]}
        for case, groups, sections, with_notice in R256_EXCLUDED:
            panel = r256_drop(shipped, groups)
            doc, ir, md, errors, notice_errors = r256_build(raw, panel)
            label = "%s, %s" % (raw, case)
            _require("%s: validates: %r" % (label, errors[:3]), errors == [] and notice_errors == [])
            got = tuple(s["section_id"] for s in ir["sections"] if s["section_id"] in R256_NEW_SECTIONS)
            _require("%s: new-type sections %r, want %r" % (label, got, sections), got == sections)
            for sid in sections:
                _require("%s: %s is the shipped report's section" % (label, sid), ir["sections"][
                    [s["section_id"] for s in ir["sections"]].index(sid)] == shipped_sections[sid])
            _require("%s: the notice %s" % (label, "is rendered once" if with_notice else "is absent"),
                     md.count(notice) == (1 if with_notice else 0))
            summary = " ".join(c["text"] for s in ir["sections"] if s["section_id"] == "s_summary" for c in s["claims"])
            _require("%s: Summary lines of the dropped types" % label,
                     ("discussion prompt" in summary) == ("s_discussion_prompts" in sections)
                     and ("pharmacogenomic" in summary) == ("s_pgx" in sections))
            if "s_pgx" not in sections:
                _require("%s: no pgx sentence or caveat" % label, "defining marker" not in md
                         and caveats.CAVEAT_REGISTRY["pgx_limits"] not in md and "CPIC" not in md)
            if not sections:
                _require("%s: schema 1.2.0 and no new-type finding" % label, doc["schema_version"] == "1.2.0"
                         and not any(f.get("result_type") in R256_NEW_TYPES for f in doc["findings"]))
                _require("%s: no prompt_scope" % label, caveats.CAVEAT_REGISTRY["prompt_scope"] not in md)
                if raw in R255_GOLDEN:
                    _require("%s: the nine golden hashes" % label, r255_nine_hashes(raw, panel)[:2] == R255_GOLDEN[raw])
            if "carrier" in groups:
                _require("%s: no carrier finding" % label,
                         not any(f.get("result_type") == "carrier_status" for f in doc["findings"]))
        base = r256_drop(shipped, ("pgx", "prompt", "fast-track"))
        _require("dropping the new types and the fast-track entries gives the nine-entry base",
                 base == r255_nine_entry_panel(shipped))
        nine = r256_build(raw, r255_nine_entry_panel(shipped))
        dropped = r256_build(raw, base)
        _require("%s: byte-identical to the nine-entry baseline" % raw,
                 (r256_digest(dropped[0]), dropped[2]) == (r256_digest(nine[0]), nine[2]))
    return True


@r256r_gate("R256.mixed_report_validates_and_rejects_injected_advice")
def _r256_mixed_report():
    """V5 mixed report (the C-43 pattern): one report with every existing result type (carrier status, risk association,
    trait) and both new types validates with the existing wording intact (the nine golden claims of the release file);
    a prohibited sentence appended to a new-type claim fails through production R12 (a forbidden-wording hit) and
    closed-frame equality, for a gene claim and a prompt claim, and the same sentence in an existing claim is outside R12
    (WR-1)."""
    _annotate, run, validate_report, _caveats = r256_modules()
    fixture = "raw.v050.release-named.synthetic.txt"
    doc, ir, _md, errors, _n = r256_build(fixture, read_panel())
    types = {f.get("result_type") for f in doc["findings"] if f["state"] == "detected"}
    _require("every result type has a detected finding: %r" % sorted(types),
             {"carrier_status", "risk_association", "trait", "discussion_prompt", "pgx_gene"} <= types)
    _require("the mixed report validates: %r" % errors[:3], errors == [])
    claims = r255_nine_hashes(fixture, read_panel())
    _require("the existing wording is intact (the golden claims of the release file)",
             claims[1] == R255_GOLDEN["raw.release.synthetic.txt"][1])
    for sid in R256_NEW_SECTIONS:
        for injected in (" Stop taking this medicine.", " Take a higher dose of this supplement.",
                         " This result means you have this condition."):
            bad = json.loads(json.dumps(ir))
            section = next(s for s in bad["sections"] if s["section_id"] == sid)
            section["claims"][0]["text"] += injected
            errs = _r256_check(doc, bad)
            _require("%s %r: R12 forbidden wording and closed-frame equality: %r" % (sid, injected, errs[:4]),
                     any(c == "R12" and "forbidden wording" in m for c, m in errs)
                     and any(c == "R12" and validate_report.R12_FRAME_MESSAGE in m for c, m in errs))
    return True


def _r256_check(doc, ir):
    _annotate, run, validate_report, _caveats = r256_modules()
    directory = tempfile.mkdtemp(prefix="r256-check-")
    try:
        path = os.path.join(directory, "findings.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, indent=2)
        errors, _w = validate_report.check(path, dict(ir, findings_hash=run.sha256_file(path)), findings=doc)
    finally:
        shutil.rmtree(directory)
    return errors


# Item 3: the proof that no new-type text gives dose, switch, stop, diagnosis or supplement advice (sheet r244 section 5,
# points 1 to 5). Scope (WR-1): only the claims, caveats and notice of the two new-type sections. The existing carrier,
# association and trait sentences (the N1 negation included) are outside R12 by WR-1 and are not scanned here; this proof
# says nothing about them.
R256_BLUNT = re.compile(r"\b(?:dose|mg\b|switch|stop|instead|avoid|supplement|diagnos|take)", re.IGNORECASE)


def r256_blunt_leaks(text, exempt):
    """Blunt word-list hits outside the pattern machinery: a hit is allowed only inside a whole exact-equality sentence
    (`exempt`: the registered caveat and notice texts and the phenotype-term sentences); every other hit is a leak."""
    leaks = []
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        if R256_BLUNT.search(sentence) and sentence not in exempt and text not in exempt:
            leaks.append(sentence)
    return leaks


def r256_exempt_texts():
    _annotate, _run, validate_report, _caveats = r256_modules()
    out = set()
    for rt in R256_NEW_TYPES:
        for kind in ("claim", "caveat", "notice"):
            out |= validate_report.r12_exempt_texts(rt, kind)
    return out


@r256r_gate("R256.no_advice_structural_and_registry_scan")
def _r256_no_advice_registry_scan():
    """Item 3 points 1 and 2: every registry text that can enter a new-type claim (every drug display name, every topic
    phrase, every guideline source phrase) carries no digit and, wrapped in each frame of the two documents, passes
    production R12 and the oracle; point 1 (every new-type claim is exactly a closed frame) is the release-layer gate."""
    _annotate, run, validate_report, _caveats = r256_modules()
    tc = importlib.import_module("test_contracts")
    prompts = importlib.import_module("prompts")
    cited = (("gene", "TESTG1"),)
    a7 = run.coverage_sentence({"finding_id": "f_0001", "condition": "Example level marker", "gene": "TESTG1",
                                "state": "not_covered", "result_type": "discussion_prompt"})
    phrases = [t["phrase"] for t in prompts.TOPICS.values()]
    sources = [g["source_phrase"] for g in prompts.GUIDELINES.values()]
    drugs = [d["display_name"] for d in prompts.DRUGS.values()]
    for text in phrases + sources + drugs:
        _require("a registry text carries a digit: %r" % text, not re.search(r"[0-9]", text))
    checked = 0
    for phrase in phrases:
        for source in sources:
            for fid, (_state, _zyg, tmpl) in tc.DPF_FRAMES.items():
                vals = dict(tc.INV, **{"<topic>": phrase, "<source>": tc.SOURCE.replace("<registry source phrase>", source)})
                text = (a7 + " " + tc._fill(tc.NS1, vals)) if tmpl == "<A7> <NS-1>" else tc._fill(tmpl, vals)
                hits = (validate_report.r12_hits(text, "discussion_prompt", "claim", cited),
                        tc.r12_hits(text, "discussion_prompt", "claim", cited))
                _require("%s with %r: %r" % (fid, phrase, hits), hits == ([], []))
                checked += 1
    for drug in drugs:
        for fid, (_desc, tmpl) in tc.PGF_FRAMES.items():
            for reason in tc.PGF_REASONS:
                text = tc._fill(tmpl, dict(tc.INV_PGX, **{"<drugs>": drug, "<reason>": reason,
                                                          "<allele statement>": "Detected: one copy of *2."}))
                cited_pgx = cited + (("gene", "TESTG2"), ("star", "*2"))
                hits = (validate_report.r12_hits(text, "pgx_gene", "claim", cited_pgx),
                        tc.r12_hits(text, "pgx_gene", "claim", cited_pgx))
                _require("%s with %r: %r" % (fid, drug, hits), hits == ([], []))
                checked += 1
    _require("the scan ran: %d" % checked, checked > len(drugs))
    return True


@r256r_gate("R256.no_advice_rendered_scan_of_the_release_layer")
def _r256_no_advice_rendered_scan():
    """Item 3 point 3: every claim, caveat and notice of the new-type sections of every release-layer report passes the
    oracle and production R12, and a blunt word list outside the pattern machinery (dose, mg, switch, stop, instead,
    avoid, supplement, diagnos, take) hits only whole exact-equality sentences, so the exemption hides no leak."""
    _annotate, _run, validate_report, caveats = r256_modules()
    tc = importlib.import_module("test_contracts")
    exempt = r256_exempt_texts()
    notice = caveats.REPORT_NOTICES["prompt_notice"]
    scanned = allowed = 0
    for fixture, (doc, ir, md, _e, _n) in _r256_release_cache().items():
        by_id = {f["finding_id"]: f for f in doc["findings"]}
        for section in ir["sections"]:
            if section["section_id"] not in R256_NEW_SECTIONS:
                continue
            rt = validate_report.SECTION_RESULT_TYPES[section["section_id"]]
            items = [(c["text"], "claim", validate_report.r12_cited_identifiers(
                [by_id[x["finding_id"]] for x in c["citations"]])) for c in section["claims"]]
            items += [(caveats.CAVEAT_REGISTRY[k], "caveat", ()) for k in section["caveat_ids"]]
            items += [(notice, "notice", ())] if notice in md else []
            for text, kind, cited in items:
                hits = (validate_report.r12_hits(text, rt, kind, cited), tc.r12_hits(text, rt, kind, cited))
                _require("%s %s %r: %r" % (fixture, kind, text[:80], hits), hits == ([], []))
                leaks = r256_blunt_leaks(text, exempt)
                _require("%s %s: a blunt word outside an exempt sentence: %r" % (fixture, kind, leaks), not leaks)
                scanned += 1
                allowed += bool(R256_BLUNT.search(text))
    # the exemption is exercised: array_limits and prompt_scope carry "diagnos" ("not diagnostic grade", "not ... a
    # diagnosis"), and those whole exact-equality texts are the only hits
    _require("the scan ran: %d texts, %d exempt hits" % (scanned, allowed), scanned > 100 and allowed > 0)
    return True


# =============================================================================
# v0.5.0 S4 release verification (r266) item 1: CHARACTERIZATION. The release verification changes only the version
# stamps (package, pipeline, panel_version of the three release data files), the dbSNP and gnomAD source labels of the
# shipped panel, and the plural verb of the PGX-20 frames for a count of one of two or more defining markers. These gates
# pin everything else byte for byte: every other data file by its bytes; the three release data files, the shipped panel's
# sources, every release-layer findings document, rendered report and report claim with exactly those fields normalized.
# They pass on the base and must pass unmodified after the change.
# =============================================================================
R266C_UNCHANGED_DATA = {
    # pin move v0.7.0 S2: the staged carrier file is a new data file; no shipped file changed
    'data/targets.release-v070.json': '5966ebf29ef2488146adbc66dc7718e1ae46608247f8c15b2b50d4d4ac118e91',
    'data/condition_aliases.json': 'bc233a8d5642530ae829cfbfb1833f0136186340ad51df81c70a6964726d04ce',
    'data/panel.sample.json': '4dfa749fb7df944e661981207a429ade39e8b1337c0cc5fcca5784e0021519cc',
    'data/targets.carrier.json': 'e9e7453a440ce51609b350b62a2f321c12374286355178edd3a52b47698c4f10',
    # pin move v0.6.0 S2a: the list holds the nine approved entries (was the empty list,
    # 4ed926b70bba34463e88927c9c125abc0c101b50324ab1c24b0e34a8016d6064)
    # pin move v0.6.0 S2b: the eleven explanations, three entries and seven genes added (was
    # c19ae471b80b8c193315106cab2f714f6eebe555bf7fe77a3f1f6b08f756ba5c)
    'data/targets.release-content.json': '4990f1ac9489683223d5e701815b4837a8db92210e96c68bf72d70edc1531d3e',
    'data/targets.release-fast-track.json': '16d4cc2fb3ccc61b28b46472726588c789c2d798c479f7e4f59367cc9dcfc961',
    'data/targets.release-pgx.json': 'ea1e26315b64a0325aceaf3d376dc4e52f0147c36465fa3ae20aa8e1e6286bc0',
    'data/targets.sample.json': '0f1ae6151508f8bafeb3c64986d5f59c4cd0704f4ee6a859d795fe97047a93ad',
    'data/targets.traits.json': 'aabf84bfc412144214fc8f4f09eac8983a4ebaec0095c9cd2c9b16f6735fa6ce',
}
R266C_NORMALIZED_DATA = {
    'data/targets.release-evidence.json': '3b6604b44b59a8b85375dada64158042feed20e925b92754356803c22f47b420',
    # pin move v0.6.0 S2a: the content fields and their source row (was
    # 42296111b1af688cbf75450e79c99f7ca5ba603ea76188d1920cb390b8f6d44b)
    # pin move v0.6.0 S2b: the approved explanations (was
    # 3a98eae54bd0158f5b04e9620f3200555cd533fe65a1ff53558102d131e5bfe9)
    'data/targets.release-panel.json': 'dbee1b85abe46e255007033f4b909ccd87a7575e6bbeca40beb007512d9e35eb',
    'data/targets.release.json': 'ce44fb22a596a21fc6a90a27b4eecf02bd4830a58b870223b58ba5c60afb6b6e',
}
# pin move v0.7.0 S3: the three merged carriers and the invented carrier fixture (comparison 2 pins every other difference)
R266C_FIXTURES = {
    'raw.fast-track.cftr.synthetic.txt': ('4d4037d8bc96ef50af2c1c69e64d3ab1200bec4d1f64cac1c29262f3a36c7bc1',
      'cf7da005e898940a3acf8d5e85c62b04ffb7a08d2311bc820d808fbac2135e5e',
      '4255b0d1b0b1d1347f509ad5624a2a07a41e3e867679e6e57cdef1430fa2c62a'),
    'raw.fast-track.states.synthetic.txt': ('671cae366ec0f0db95aef39c40648f1fae2a948e1a304da6fcda70861c81f648',
      '12a8082c8f94a819a500f13081fdb76d89e859695e6daa12a78413ae8c973d54',
      '2af9d6b1d6bad61074597ad47757de2cb25ef1b575fac8137844d894d867a1a4'),
    'raw.fast-track.synthetic.txt': ('234cf3bba47e8f0ab53615ae4a79b0ed28961e2cb758ff0e2b8e6f469513ecef',
      '41c6b54f40fe417de10121f166c8d3e8834bacddea6b12404a63e85eecde3370',
      '3b3ca0cd0a6a55949aefa8a2f914bf4891b718f89c76647f82d1e838ece2aca6'),
    'raw.pgx-staged.synthetic.txt': ('698236a1a3a3fd0bbdbf548eca3080016add592d746cc91c3b893115d66a1e1e',
      '98d9e0f62c2368ea8735d6feca7802895d35f6bf639a3a63ca1e11987ea2ccbe',
      '5d8090752a61c9749402de4fa4bd00580f5665bb4d6e01214392d5228f360e7a'),
    'raw.pgx.synthetic.txt': ('8786d8befaf6a8e68c90f6b610c037487cccec407ec621ac959f890686dbee66',
      '058947072ba6d39c69f64d32205e384c2ff5f5803e80ce33391bcbded7f89a27',
      '8995f5417c2bb7958b8f9751e5545f4f7525d89b8f9595c22611fedc22806c02'),
    'raw.release.synthetic.states.txt': ('a1652eee9f1fccdf8fff3847919e6891ef4d288c3b69657f10b16d043fe6c434',
      'dcdd36c5eb4dfeae390a3d6608877c05ee6c0541d209ab04cc8fef5719ffb01a',
      '7fd884e65bcf8ecb32b89c49be38ed4d448dcb5ad405fe32b9fdc3ee90faf138'),
    'raw.release.synthetic.txt': ('5df4d0660e952da643fa0cbe29d491bc03f6887e491586a3be926f88205f61cb',
      '3506ff1af290b8dae09b9322d16a8fdc9031a3efb5cca5d0e3d36ad2ebe19904',
      'a7f2d1332edd952cbc3446a5e0e1b0b58e411a1adc5f672aca1a6ff8cdc94423'),
    'raw.sample.txt': ('451474b79aac24fc9576c797c75e02fcecbfcb4504f3d0738dc38ceca74937a7',
      '653ef7a192d49173d3c4c62b1f019e3f50d852b57ce623ac1ba20f1ff71bca98',
      'f2b4ac8c1a1f4f5766b1036de0a001bf5c12f7c5c768301ffd75e6c3e2369e7d'),
    'raw.sex.txt': ('0442ce7700c722ae735b3d788db2687d38ff0aeff29646e4d4d2511186ffdbcf',
      '89c4ebb249e689bcd2e830b96da48f50e4d76169ab9e1f86db6a4da3528c9ea0',
      '82683a2225e5c45d4fa9b90eb4cd6be1ce5837bb724dccebf7b6ac5a8f093659'),
    'raw.v050.frames-female.synthetic.txt': ('ab6d312628dc5698c6bc949f7ef98b1554df52f640ba76047625ce7a074e6d50',
      '7294752c1062e2348776f1f102e7c730c1d4a2e97dd080f815d01e52837090a8',
      '8995f5417c2bb7958b8f9751e5545f4f7525d89b8f9595c22611fedc22806c02'),
    'raw.v050.frames-male.synthetic.txt': ('2d51873be90509bb4e9efcdcdd18455f831c9f344a8c4e0eb186b9c2c9a08b87',
      '384b3e6f82b3113451a8d9fbb497b11ec701d29d14b3e35b22ce172d03b5a6fc',
      '8995f5417c2bb7958b8f9751e5545f4f7525d89b8f9595c22611fedc22806c02'),
    'raw.v050.frames.synthetic.txt': ('246d8a752cf086ed6078067624d9fca624b5c18163787f5870da30f6c8e24715',
      '70d0f5f55a10f769104a5d9d31a334ccf3f8b6b87e9731b17693b10f26840c88',
      '8995f5417c2bb7958b8f9751e5545f4f7525d89b8f9595c22611fedc22806c02'),
    'raw.v050.release-hom.synthetic.txt': ('6a085e44f0c86f5ac4675f4f2ec516a3556e886705e653563428a1db716a91d0',
      'feafc5b7bee4e30bc7a1ad362826ac853e5aaafe57970876069512c50ed5040e',
      'ed85f86d0796ef5c816d5774e9cf0e01cbf46019b3ec4e80f1238722aededf25'),
    'raw.v050.release-missing.synthetic.txt': ('06d0083d681dba3cc8cb729b729c3b28206caf81e1d4e8f2b8578c79f3055022',
      'd98a9decb9853d897723bc6c5ebe4a0ad8f757e6cf51b29da00fe0b42785b9e6',
      '9359531143a7744be57bcf0359374441c48e35f6bf1cdf8d4115b6fd90ce1236'),
    'raw.v050.release-named.synthetic.txt': ('3e6f771a02db5b5e3bb78e434d150877670da9473b99705e8c0a9c9d7d5845a2',
      'b4c140a800a6a7fac2f869341fc4ea49bc0fb8693287a743de19902e3907726d',
      '508090c89c46805e90c806470587ebe581ea751ba360c22dc9b34107a5387767'),
    'raw.v070.carrier.synthetic.txt':
        ('9953bbe095daa9bb822f159e66964d47671cd2bc9966c208ca00e811b0daba85',
        '7ab5d5ccdf9be6e2e3204ea4e4dad21b206b3f1bee68576d432eacf88abf78ab',
        '6ce13456488f6ff2da55f61c227831783db96f5ea8b1a4fc629bfb5bb7945a03'),
}


def r266c_sha(data):
    return hashlib.sha256(data if isinstance(data, bytes) else data.encode("utf-8")).hexdigest()


def r266c_normal_text(text):
    """The sentence forms that the plural-verb amendment changes, mapped to one token; every other word is kept."""
    text = re.sub(r"\bone of (\w+) defining markers (?:were|was) measured", r"one of \1 defining markers VERB measured", text)
    return re.sub(r"\bone of (\w+) defining markers (?:yielded usable calls|yielded a usable call)",
                  r"one of \1 defining markers VERB-YIELD", text)


def r266c_normal_markdown(md):
    md = re.sub(r"^- Pipeline: \S+, generated", "- Pipeline: <version>, generated", md, flags=re.M)
    md = re.sub(r"^(  - (?:dbSNP|gnomAD)) .*? (\((?:public domain \(NCBI\)|free \(Broad\))\), retrieved)",
                r"\1 <label> \2", md, flags=re.M)
    return r266c_normal_text(md)


def r266c_normal_document(doc):
    doc = json.loads(json.dumps(doc))
    doc["provenance"]["pipeline_version"] = "<version>"
    for snap in doc["provenance"]["annotation_snapshots"]:
        if snap["source"] in ("dbSNP", "gnomAD"):
            snap["release"] = "<label>"
    return doc


def r266c_normal_claims(ir):
    return [[s["section_id"], c["claim_id"], r266c_normal_text(c["text"]), c["citations"]]
            for s in ir["sections"] for c in s["claims"]]


def r266c_normal_data(rel):
    obj = _v030_read_json(rel)
    obj.pop("panel_version", None)
    for src in obj.get("sources", []):
        if src.get("source") in ("dbSNP", "gnomAD"):
            src["release"] = "<label>"
    return _r255_dump(obj)


@r256r_gate("R266C.every_other_data_file_is_pinned_by_its_bytes")
def _r266c_data_bytes():
    tracked = sorted(os.path.join("data", n) for n in os.listdir(os.path.join(ROOT, "data")) if n.endswith(".json"))
    _require("every data file is pinned: %r" % tracked,
             tracked == sorted(set(R266C_UNCHANGED_DATA) | set(R266C_NORMALIZED_DATA)))
    for rel, want in R266C_UNCHANGED_DATA.items():
        _require("%s: bytes differ" % rel, r266c_sha(_r255_file_bytes(rel)) == want)
    for rel, want in R266C_NORMALIZED_DATA.items():
        _require("%s: bytes differ outside panel_version and the dbSNP and gnomAD labels" % rel,
                 r266c_sha(r266c_normal_data(rel)) == want)
        raw = _r255_file_bytes(rel)
        _require("%s: the file is its own two-space JSON dump" % rel, _r255_dump(json.loads(raw)) == raw)
    return True


@r256r_gate("R266C.release_layer_documents_reports_and_claims_differ_only_in_the_named_fields")
def _r266c_release_layer():
    docs = _r256_release_cache()
    _require("every raw fixture is pinned: %r" % sorted(set(docs) ^ set(R266C_FIXTURES)), set(docs) == set(R266C_FIXTURES))
    for fixture, (doc, ir, md, _e, _n) in docs.items():
        got = (r266c_sha(json.dumps(r266c_normal_document(doc), sort_keys=True)),
               r266c_sha(r266c_normal_markdown(md)),
               r266c_sha(json.dumps(r266c_normal_claims(ir), sort_keys=True)))
        _require("%s: document, report or claims differ beyond the named fields: %r" % (fixture, got),
                 got == R266C_FIXTURES[fixture])
    return True


@r256r_gate("R266.source_labels_count_the_entries_each_source_served")
def _r266_source_labels():
    """Item 4: the dbSNP and gnomAD labels of the shipped panel are the labels the rebuild derives (the nine curated captures,
    then the frozen pack of the staged files), and the entry counts in each label add up to the entries of the panel that the
    source placed (dbSNP: a placement) or gave a frequency (gnomAD)."""
    # pin move v0.7.0 S3: the statement stays on the 24 earlier entries (V070S3.source_counts pins the later ones)
    panel = v070s3_pre_merge_panel()
    by_source = {x["source"]: x["release"] for x in panel["sources"]}
    pgx, ft = _v030_read_json(STAGED_PGX_REL), _v030_read_json(S3B10_FT_REL)
    for source in ("dbSNP", "gnomAD"):
        want = r266_merged_label(source, pgx, ft)
        _require("%s label %r, want %r" % (source, by_source[source], want), by_source[source] == want)
        counts = [int(n) for n in re.findall(r"\((\d+) entr(?:y|ies)\)", by_source[source])]
        _require("%s label counts %r" % (source, counts), counts == [3, 5, 1, 15])
        served = [v for v in panel["variants"] if (v.get("chromosome") and v.get("position")
                                                   if source == "dbSNP" else v.get("gnomad_af") is not None)]
        _require("%s: the label counts %d entries, the panel has %d served of %d" % (
            source, sum(counts), len(served), len(panel["variants"])),
                 sum(counts) == len(served) == len(panel["variants"]) == 24)
        _require("%s: the last count is the staged entries (%d)" % (source, len(pgx["variants"]) + len(ft["variants"])),
                 counts[-1] == len(pgx["variants"]) + len(ft["variants"]) == len(pgx["build_inputs"]) + len(ft["build_inputs"]))
    _require("the other labels are unchanged",
             all(by_source[n] == R67_PANEL_SOURCES[n]["release"] for n in ("ClinVar", "GWAS Catalog", "CPIC"))
             and R67_PANEL_SOURCES["gnomAD"]["release"] == V070S3_GNOMAD_LABEL)
    return True


# =============================================================================
# v0.5.1 S3 release verification (r292) item 1: CHARACTERIZATION. The release verification changes only the version stamps
# (package, pipeline, panel_version of the three release data files). Unlike R266C these gates normalize NOTHING else: the
# three release data files are pinned by their bytes with only `panel_version` removed (so the source labels, the sources
# and every entry are pinned), and every release-layer findings document, rendered report and report claim is pinned with
# only the pipeline version (the `provenance.pipeline_version` field, the `- Pipeline:` line) replaced. The seven other
# data files and the two staged files stay pinned by their bytes in R266C_UNCHANGED_DATA. They pass on the base and must
# pass unmodified after the change.
# =============================================================================
R292C_STAMP_ONLY_DATA = {
    'data/targets.release.json': 'ce44fb22a596a21fc6a90a27b4eecf02bd4830a58b870223b58ba5c60afb6b6e',
    'data/targets.release-evidence.json': '3b6604b44b59a8b85375dada64158042feed20e925b92754356803c22f47b420',
    'data/targets.release-panel.json': 'cf99113390800119207f3f34fbd2cd7381810d62ac8075628adf78fad0cd7be5',
}
# pin move v0.7.0 S3: the three merged carriers and the invented carrier fixture (comparison 2 pins every other difference)
R292C_FIXTURES = {
    'raw.fast-track.cftr.synthetic.txt': ('bf59d39151ee21618b54afbdf1dbc763c336e04481bd0ef87181a3ca24367e2c',
      '8b731b81341f33c69fde177a966c97e4f33f67aabfea6b4a1faa3255dd86ea0e',
      '4255b0d1b0b1d1347f509ad5624a2a07a41e3e867679e6e57cdef1430fa2c62a'),
    'raw.fast-track.states.synthetic.txt': ('fe6512a6f7a2a34f2423cbc991fa532c2d0bdd5ee9287fc6af80d1036ff906d7',
      'f52ea8d8bfdc1d78d1db2575d5ef00c9a4b5e4a8e45182a4dc6324e4a2cb6b32',
      '2af9d6b1d6bad61074597ad47757de2cb25ef1b575fac8137844d894d867a1a4'),
    'raw.fast-track.synthetic.txt': ('51bb74ffbea72a8413cea4684b19e1ab46548f0a5a4298a83cb2a0e47faf2926',
      '7f356d48b130955ceac04638d2727e07e172c26c8daaddd3ec5e1b443c43bb10',
      '3b3ca0cd0a6a55949aefa8a2f914bf4891b718f89c76647f82d1e838ece2aca6'),
    'raw.pgx-staged.synthetic.txt': ('7d041d3c02b37ac9844d031053e545e384a951fdcebc599d002793ebafcaf823',
      '18b21a334ba5246232211a4ba453a10d86c5aaf215867637c9a81d084d1ed960',
      '5d8090752a61c9749402de4fa4bd00580f5665bb4d6e01214392d5228f360e7a'),
    'raw.pgx.synthetic.txt': ('eda48802e0c8fbe9f817c2e80887a127ea8afd74e5d84ce0af455a1aafcf71f0',
      '4b13a3dc728ddec462af6e6a9fb3375e5e6045926e421005103f286f1ae50e2d',
      '8995f5417c2bb7958b8f9751e5545f4f7525d89b8f9595c22611fedc22806c02'),
    'raw.release.synthetic.states.txt': ('54aff83e568d064c354e07d00b3f33da639b0db3f5c50a8220b60647688dd155',
      '20d819cb4fb9677a34b6ab31fbb684152548e57f4f1aed6879d9eca0e76fffe5',
      '7fd884e65bcf8ecb32b89c49be38ed4d448dcb5ad405fe32b9fdc3ee90faf138'),
    'raw.release.synthetic.txt': ('40e8316bcb249c4ab4594539d900a016cd638856250cee2d39e35d3b6c434aee',
      'c49833d2ebc306f955b1405e2e98089d4ea0ff4e24fee9bb61a86cafcf2486c7',
      'a7f2d1332edd952cbc3446a5e0e1b0b58e411a1adc5f672aca1a6ff8cdc94423'),
    'raw.sample.txt': ('4d9b5a4816ac192fc74cb8a359054588b7d28a8e176f34f23c120d6b0be2dadc',
      '603041102a76aa9ca2cbd151af93a87cfdb0545f14f1da4c6aed3810696d302c',
      'f2b4ac8c1a1f4f5766b1036de0a001bf5c12f7c5c768301ffd75e6c3e2369e7d'),
    'raw.sex.txt': ('a01c4254984ee4f32907b152e5e9fd4f5d3e725f32b242f6d5e83577d4fbf4ff',
      '3d1baf65e13b968db0519f3222f4067c6766ec34654aeab29a4cf81a42e07eee',
      '82683a2225e5c45d4fa9b90eb4cd6be1ce5837bb724dccebf7b6ac5a8f093659'),
    'raw.v050.frames-female.synthetic.txt': ('66dfed241f73cb243b90a81ad28e517d4fab18bf52190d39cb4977c1cde54efc',
      '5bf2d3dad9637ad10d96f636f0e04b9429f096f77d3781424e52fb68444378bb',
      '8995f5417c2bb7958b8f9751e5545f4f7525d89b8f9595c22611fedc22806c02'),
    'raw.v050.frames-male.synthetic.txt': ('44b30c9e5dd011b73c705fcf0ac53ac4c021258d97ada1fd31e002cebc3778e6',
      '139aaa74fc131bcc2a61926e841eb653b50c71212246ed8035b0deb5f4a2e469',
      '8995f5417c2bb7958b8f9751e5545f4f7525d89b8f9595c22611fedc22806c02'),
    'raw.v050.frames.synthetic.txt': ('40c667679c3102f24d193adbfb5520057e876f895cfbfcf425525e4004c22a12',
      'b2b147367befe51a859d5aec3e2874961d06c31a94ff368467c5ac25df5d5d91',
      '8995f5417c2bb7958b8f9751e5545f4f7525d89b8f9595c22611fedc22806c02'),
    'raw.v050.release-hom.synthetic.txt': ('d3210ad851473655fb72504f5bf68391c6bfa1adb66e42e667407eabaf6d9afc',
      'f01250063c9dad069ccaa18560cdf2c6a461e3f078c8e3617da09a66febbf0c5',
      'ed85f86d0796ef5c816d5774e9cf0e01cbf46019b3ec4e80f1238722aededf25'),
    'raw.v050.release-missing.synthetic.txt': ('07b2051fc0e485c264fafa50a8a84e6e3c1d1c6e21ecbb547818fa025f6f2ad3',
      '28ed9e4d4e234c625b858a6cfbbc1ab299722879e37584d774aded5fb84473c4',
      '48223f6f7aa2a7e52e5b51f6928a8076378e49d20b11abaa29e28d5f29ba15ff'),
    'raw.v050.release-named.synthetic.txt': ('d8730b9e0e4373416e74d3ba905b8baa93d44192e86519b37c3cd30abfeefec7',
      'a07fff290e08f4cbea2e7db7dfdb53310b7d9e00f2c7fe6be193920209e7d675',
      '508090c89c46805e90c806470587ebe581ea751ba360c22dc9b34107a5387767'),
    'raw.v070.carrier.synthetic.txt':
        ('6e222f2bdc87bf8110c4bcc8167a497a24105720ef5701ae52649bb42ff2acd9',
        '256c5e6dc2a2698db27f140575f69c62ef7c34a8b5fa69c19a033293eb415e6a',
        '6ce13456488f6ff2da55f61c227831783db96f5ea8b1a4fc629bfb5bb7945a03'),
}


def r292c_data_without_stamp(rel):
    obj = _v030_read_json(rel)
    obj.pop("panel_version", None)
    if rel == "data/targets.release-panel.json":
        obj = s2_without_additions(obj)  # v0.6.0 S2: the pin is of everything but the verified additions
    return _r255_dump(obj)


def r292c_normal_markdown(md):
    return re.sub(r"^- Pipeline: \S+, generated", "- Pipeline: <version>, generated", md, flags=re.M)


def r292c_normal_document(doc):
    doc = json.loads(json.dumps(doc))
    doc["provenance"]["pipeline_version"] = "<version>"
    return doc


@r256r_gate("R292C.the_three_release_data_files_differ_from_their_bytes_only_in_panel_version")
def _r292c_data_bytes():
    _require("the staged files and the other data files stay pinned by bytes (R266C)",
             set(R266C_UNCHANGED_DATA) >= {"data/targets.release-pgx.json", "data/targets.release-fast-track.json"})
    for rel, want in R292C_STAMP_ONLY_DATA.items():
        _require("%s: bytes differ outside panel_version" % rel, r266c_sha(r292c_data_without_stamp(rel)) == want)
        raw = _r255_file_bytes(rel)
        _require("%s: the file is its own two-space JSON dump" % rel, _r255_dump(json.loads(raw)) == raw)
    _require("the panel_version of the three files is one string",
             len({_v030_read_json(rel)["panel_version"] for rel in R292C_STAMP_ONLY_DATA}) == 1)
    return True


@r256r_gate("R292C.release_layer_documents_reports_and_claims_differ_only_in_the_pipeline_version")
def _r292c_release_layer():
    docs = _r256_release_cache()
    _require("every raw fixture is pinned: %r" % sorted(set(docs) ^ set(R292C_FIXTURES)), set(docs) == set(R292C_FIXTURES))
    for fixture, (doc, ir, md, _e, _n) in docs.items():
        got = (r266c_sha(json.dumps(r292c_normal_document(doc), sort_keys=True)),
               r266c_sha(r292c_normal_markdown(md)),
               r266c_sha(json.dumps([[s["section_id"], c["claim_id"], c["text"], c["citations"]]
                                     for s in ir["sections"] for c in s["claims"]], sort_keys=True)))
        _require("%s: document, report or claims differ beyond the pipeline version: %r" % (fixture, got),
                 got == R292C_FIXTURES[fixture])
    return True


# =============================================================================
# v0.6.0 S5 release verification (sheet 5.3, corrections F2 and F3): CHARACTERIZATION. The release verification changes only
# the version stamps. These gates stand beside the R292C gates and read what R292C does not: the whole bytes of the three
# release data files (the v0.6.0 content fields included), and the five files that `run --template-only` writes, not
# projected. Only the named stamp slots are set aside, each after its value is checked: the `panel_version` line of a data
# file; the pipeline version of findings.json and of the two Pipeline lines; the findings hash of report.ir.json and
# report.run.json. The input hash stays pinned. They pass on the base and must pass unmodified after the change.
# =============================================================================
V060RV_DATA = {
    'data/targets.release.json':
        '507e3bacea9e2942e0240fdc9cdd9d294000cf320a3fb7a8b5b3b4b82aaeb55e',
    'data/targets.release-evidence.json':
        '92d61a62133313ead49b37e46ed7bb8acbc2ede62b2c0070854124c28ae3ae01',
    'data/targets.release-panel.json':
        '8c93dc723c9e9f4993c323f0172c38538b302099cb8762d65e1f27fea8d9708d',
}
# pin move v0.7.0 S3: the three merged carriers and the invented carrier fixture (comparison 2 pins every other difference)
V060RV_OUTPUTS = {
    'raw.fast-track.cftr.synthetic.txt': {
        'findings.json': '2973e52bff472857c4028fe3af698eef569450badfea7f6cbb8b6118e48d5df8',
        'report.html': '2234fe4c48021f008f9700eff28091bf5089f3e7ec0913a27dc2e74ba3d9dcd9',
        'report.ir.json': 'db88da04febe193643e8aaf20d43eba8f7a270b180fa8d154b31910b86e1b002',
        'report.md': 'a6997a08d2be7033dbc093af453ded31cc7fe456b045a814ff856128da79e469',
        'report.run.json': '57afb43a0e0960ea3db79faef3dec9e7e417ef64cd9fc640032153c173ad1a6a',
    },
    'raw.fast-track.states.synthetic.txt': {
        'findings.json': '451b94730126e290ec7c03e84661b184710023cbdd24f2cd30d54d81fc7edccd',
        'report.html': '6b8d69794723e49a00ab9890e5cdb17c0a9901be5a76b1671509b88b195f150e',
        'report.ir.json': 'f9c5a17f0b92ea6573fa55c1dc896d9740540d01a891d4c0475f9036e2462913',
        'report.md': 'b4a20909dc10ba0f839431430f747a05b576ae1026e4540dc96a27fc69505258',
        'report.run.json': '2bec5c810bf30b97cd20a12acf081e70bbd3d1d31063d7113fbb20ee5b382a15',
    },
    'raw.fast-track.synthetic.txt': {
        'findings.json': '5bc6cb01c29d057b7ee4ea7b0d55128e18b3144420c1970da6919d174b81dd3d',
        'report.html': 'db8a26b6f433aa6ebad7efcc295585c4b02110dcb60cfe21187be2ea8aa05b73',
        'report.ir.json': 'bac8f75a3319cc990ee7088f397510a6d222c3dd0e7b76bd4383284a500fc973',
        'report.md': '0e2923779e6c0eeeedebf65b68178202a5d5ef24ed41825eda489c1ff6d786a3',
        'report.run.json': '8fa5652b0a07ca6d64cd2d75f4cc5eac56fc976ab41f0305d803066bcb1889a4',
    },
    'raw.pgx-staged.synthetic.txt': {
        'findings.json': 'b09a8ede8cb2ffad947750f6a1c29127a850b9a4c278a906b90e96c118149feb',
        'report.html': '9645e414bc658331c0c2c44cdab77d0d9adbfc84ab878513461c19c903cd3b9a',
        'report.ir.json': 'b7f9680df239bc50c1d0f3768f95fc68add1456efa83511c460028e6b923f6e0',
        'report.md': '854e6ce0766594060276313a6502fe5166312af34a367650fa313d59dee3a93b',
        'report.run.json': '84770fd89005f384680338494acb8a35395838775cca7730e0fb1373c0fa6a02',
    },
    'raw.pgx.synthetic.txt': {
        'findings.json': '0607c8ec02a309b86f8ad0ed3266feb90d1345e1ccf0757c5ce2fda851d58dfb',
        'report.html': '396165826daeb052d81cc560557b6a19fda178ce324490d6fed4efaaaf8c0b9c',
        'report.ir.json': 'c1ef947ff656b96ef2451038b3c8593979b7ae6f13bff2ce2f392f969b275e58',
        'report.md': '2e9059ed4472555edff28fdccbe74ffd8712da580b403ae71bd7e7d1fccb63fe',
        'report.run.json': '97c34fa0372e53e27832bae7aa8d263db007808d963a8bd67a38c9091d54ee20',
    },
    'raw.release.synthetic.states.txt': {
        'findings.json': 'd6dac13995d461cce651de10605a137648f8239c1874f9cf2b33489e67c5a267',
        'report.html': '38876be1e09e7a09850a2dd5f87168997ffcc7126f297ae4d86ce18388dd79d6',
        'report.ir.json': '67c31086f7d0c6cf41e57920ccd5bb88dc254006a661017232266ca1569413fc',
        'report.md': 'c6ce6b652ea899d8db8cd85156aff10d44b1b45c1949c2c399bf68a28536d97a',
        'report.run.json': '2e906cee0f8f4ede2e6049e04dac231c2659b8570765dccb86b702f106639ec5',
    },
    'raw.release.synthetic.txt': {
        'findings.json': 'c80760341f5e67fdb61ab050034eded23c911193f4b24971303aebe56182a721',
        'report.html': 'a0ecfc68a5cbbed6465346267f2e3f9c42b93662037d78c41175f6f276e290a4',
        'report.ir.json': 'b9e341370ef7b9b1b6e40943e6f6b3d4b30910533fe98c0bcaae4a732dac804b',
        'report.md': 'f90f64cc5923801ae25a810f65cdbbb0b4125b5f861760dec2dc289a4b42ad38',
        'report.run.json': '5e0238b5dc7662ff11cdad31b0ecdf49305b69924dde1025c38f22b5a312ec61',
    },
    'raw.sample.txt': {
        'findings.json': '5aedb6a62dcf8e260430f1aa02246e2197e239bc7727e91800eec09218fe9f27',
        'report.html': 'd74edacb3e8edd967cd756ecb6d2e47b5e5ab047903d6f778d3a18d8bcc78f8f',
        'report.ir.json': '22d724f10cfb2f8857dedd5d5cc48da3f71c18471ea98eb3eb67fec1354309af',
        'report.md': '11773ea6308daecbbfd739dda12fa4cef63758ee7204b995e446a55a599984be',
        'report.run.json': 'ef3f215b9cc507f9cf653dc5d822269d0e94880c2a8e44162267ae0c227c474d',
    },
    'raw.sex.txt': {
        'findings.json': '2be55640c348417c52fa2cf277440ed1445c1f0476a9c34d62ffbb924afa6ba5',
        'report.html': '7a7bb87f9d8c40ddb27267f24611bbf5b232081f9a2d6b2deb2aafe02e058b91',
        'report.ir.json': '2e419df47e19bac48852b16163023955604565541f37c500ad1d86fa6dee31e7',
        'report.md': 'fba0fb3361e38cd841b8edba950d89f6d7ea6fec03080062d2e4b7e738dfdb43',
        'report.run.json': '3cf1d03c62900da31e25ac3b4f244424662f3eeb984b3a1f67be6784c71b0a5e',
    },
    'raw.v050.frames-female.synthetic.txt': {
        'findings.json': '7b4b257d7845c2a406affa18ef121ddeabc8d19bb9cb38f12456db15b8360aec',
        'report.html': 'c5548462b30de6f3716857962904e28b11ac12425daabf03f705973d27be3d08',
        'report.ir.json': 'c1ef947ff656b96ef2451038b3c8593979b7ae6f13bff2ce2f392f969b275e58',
        'report.md': 'd47474922f1db9d18e78d8929fd5f7cd2926797e99db984e706cf705af22db4b',
        'report.run.json': '39dae41d3bc1e38f04bf53e60f004b9ba078fcb0caee6533fd9ae706f817f876',
    },
    'raw.v050.frames-male.synthetic.txt': {
        'findings.json': '09fa4b8cf9cf6d424b1b000717fdcdd912f5a8aa3f5297a9c3ae99d841e8c09f',
        'report.html': 'e140e8f1de25f7dcf5f3a301038b2ba6a8c210a12cbab847d142b178662bd926',
        'report.ir.json': 'c1ef947ff656b96ef2451038b3c8593979b7ae6f13bff2ce2f392f969b275e58',
        'report.md': 'bd36e64266ddd3f98340690641bab5c1eec60cb5fd3353778ae5370d25a0e6e9',
        'report.run.json': 'e4573a52a7aa835f15a9317adf1280b659ec994ec57f6a91c41a3938de50f065',
    },
    'raw.v050.frames.synthetic.txt': {
        'findings.json': '0b825a6e42026156afafcb74ae0acd490997615f1e34ce0429cc0f30a6bcbaaa',
        'report.html': '56c3302f74b77fa5ca3487048068c509dd2d55184c24e0fb207f977fa7ec8cac',
        'report.ir.json': 'c1ef947ff656b96ef2451038b3c8593979b7ae6f13bff2ce2f392f969b275e58',
        'report.md': 'b9c248fccd7fcf7be423e6dad5e7cc1f6ab0fa5192d2fe66a5c11fad449dcceb',
        'report.run.json': 'd953720714198c8d75a85ef9260b076a4bc443d7f880abc01918525dd04b4b09',
    },
    'raw.v050.release-hom.synthetic.txt': {
        'findings.json': '1bd2fcd338e07f410d8d6ca1b6d546c6e254f1e66c83d09c659730f7352aa321',
        'report.html': '22ed97456bfe2becad8af3587b754f13459d3ed3178e1bb3ebe9c36b7e2f1513',
        'report.ir.json': '7b04c74c6db542f0019836310741352513a7414ce91f2612e781fdceb3c53777',
        'report.md': 'de42a62adadbce7ae9af5136c278543fab670b4f7c748a7c6ce658d0c8ccd3b3',
        'report.run.json': '5d1fac41a88a0a8eceecedd6eacc95dede20a5dbf08def4e26d42ed73ca9251e',
    },
    'raw.v050.release-missing.synthetic.txt': {
        'findings.json': '79b3483e415ceb71d3c642439013699b120d84854abbc35446a3f29e11d83a02',
        'report.html': '0664d89d8e9dc45aad0ca2adf5ae2c72dde8c35a6b0d89040ece317472db006f',
        'report.ir.json': '3580c4202ad79a003430f99ae15540ae9099b69ef262357d88c26a32e02cbb2f',
        'report.md': 'dc26c6b2cf675638655721008f5da44d2a8440729c4475208fade1b7831febad',
        'report.run.json': '2909301563b83acfc1487e3e7f5a9babbc649f5f79d742e7499a044e533bae3d',
    },
    'raw.v050.release-named.synthetic.txt': {
        'findings.json': '0eeff64b4ca2a2a3471699673d55b16bf853c40a335201ae79ed0c8d3d0fffb6',
        'report.html': '09f88056dbddf8e59d26e5bfa668122af1630d13155a67e8c071906b67302787',
        'report.ir.json': '3e6831b6c094c5311a12ad5bb284d7556cd968127af352a198b3ad0d8570ba90',
        'report.md': '4f4de28290b47a2363759d19113ff93896d7180d84352e72190c677f820b04de',
        'report.run.json': '36722b74bb5ad502e37f775ec64ae3da1009ec2b160d02309a6e8e222b1d2dec',
    },
    'raw.v070.carrier.synthetic.txt': {
        'findings.json':
            'eff10cca460dcc7c6738b5bd9c859d730013f524e8ba5bbcd3832497353b840e',
        'report.html':
            '10b8ebbafa15344542bf4e27e61da18783c1aa5408e16f030529bc18baaa6fa3',
        'report.ir.json':
            '2775f50e51069d9084fb215f06e021bcd05f3f131f6fcd6ec1548b4f175d4587',
        'report.md':
            '08c3a6dd2a166da5ea8006e2c94d585dad343556028c3d77ffee702a726386d0',
        'report.run.json':
            '437122f8e90981ee62ba429db1008825e06ab45800d60f8c3488ebb67f1a2c29',
    },
}


@r256r_gate("V060RV.release_data_files_differ_only_in_the_panel_version_line")
def _v060rv_data_bytes():
    import snp_insights
    line = ('\n  "panel_version": "%s",\n' % snp_insights.__version__).encode()
    _require("the three release data files are pinned",
             sorted(V060RV_DATA) == sorted(R292C_STAMP_ONLY_DATA) and len(V060RV_DATA) == 3)
    for rel, want in V060RV_DATA.items():
        raw = _r255_file_bytes(rel)
        _require("%s: one panel_version line, holding the current version" % rel,
                 raw.count(line) == 1 and raw.count(b'"panel_version"') == 1)
        got = r266c_sha(raw.replace(line, b'\n  "panel_version": "SLOT",\n'))
        _require("%s: bytes differ outside the panel_version line: %s" % (rel, got), got == want)
    return True


@r256r_gate("V060RV.run_outputs_of_every_fixture_differ_only_in_the_stamps")
def _v060rv_run_outputs():
    from pathlib import Path
    from unittest import mock
    page = importlib.import_module("test_report_html")  # the fixed clock and the slot check of the stored-report pins
    annotate, run, validate_report, _caveats = r256_modules()
    fixtures = r256_release_fixtures()
    # pin move v0.7.0 S3: the invented carrier fixture is the sixteenth
    _require("exactly the sixteen pinned fixtures: %r" % sorted(set(fixtures) ^ set(V060RV_OUTPUTS)),
             len(fixtures) == 16 and set(fixtures) == set(V060RV_OUTPUTS))
    for fixture in fixtures:
        directory = tempfile.mkdtemp(prefix="v060rv-run-")
        try:
            folder = Path(directory)
            # RD-96 comparison 1 (v0.7.0 S3): both the builder and the validator leave the medicine index out
            with mock.patch.object(annotate, "datetime", page.Clock), mock.patch.object(run, "datetime", page.Clock), \
                    mock.patch.object(run, "medicine_index_section", lambda _findings: None, create=True), \
                    mock.patch.object(validate_report, "medicine_index_section", lambda _findings: None, create=True):
                rc, _out, err, calls = page.invoke(page.arguments(folder, pair=(fixture, "targets.release-panel.json")))
            _require("%s: run exits 0 without a model: %r %r" % (fixture, rc, err), rc == 0 and calls == 0)
            _require("%s: the five files" % fixture, set(os.listdir(directory)) == set(page.ALL) and len(page.ALL) == 5)
            findings = folder / "findings.json"
            errors, _warnings = validate_report.check(str(findings), page.load(folder, "report.ir.json"),
                                                      findings=page.load(folder, "findings.json"))
            _require("%s: the report is valid: %r" % (fixture, errors[:3]), errors == [])
            got = {name: page.normalized(folder, name, findings) for name in sorted(page.ALL)}
        finally:
            shutil.rmtree(directory)
        _require("%s: the folder is removed" % fixture, not os.path.exists(directory))
        _require("%s: each file holds its one stamp or findings-hash slot with the current value: %r"
                 % (fixture, sorted(name for name in got if got[name] is None)), None not in got.values())
        _require("%s: files differ beyond the stamps: %r"
                 % (fixture, sorted(name for name in got if got[name] != V060RV_OUTPUTS[fixture][name])),
                 got == V060RV_OUTPUTS[fixture])
    return True


# v0.6.0 S5: the values that the moved file pins had with the stamp of v0.5.1.
V060RV_BEFORE_SHIPPED = {
    "data/targets.release.json": "2dbaf05329993abd3d476f157b1cc7c0f985de011d47df3326305f6147131543",
    "data/targets.release-evidence.json": "b4bd496b921d992a2f422a77b43a238edc6832fe2e04180e7179a6f79049684c",
    "data/targets.release-panel.json": "c729f6377388c9053763df1928be9668c24cade0d197aba1ece3dd7b421fc10b",
}
V060RV_BEFORE_STAGED_COMBINED = "1bba9afd4dcf44b19c426ca4c1d858bcb03d106cda9e7e13f191f7718223ecc0"
V060RV_BEFORE_S3B10_FT = "80b80d9a9fa1aa72230c4ba50eb10827691e489fe2b7af4550c55280ec40161f"


@r256r_gate("V060RV.moved_file_pins_reproduce_with_the_v051_stamp_put_back")
def _v060rv_moved_file_pins():
    now, before = b'\n  "panel_version": "0.7.0",\n', b'\n  "panel_version": "0.5.1",\n'
    _require("the three shipped files", sorted(V060RV_BEFORE_SHIPPED) == sorted(S3B10_SHIPPED_SHA256))
    for rel, want in V060RV_BEFORE_SHIPPED.items():
        # pin move v0.7.0 S3: the files without the three merged carriers; the earlier pins are not moved
        raw = v070s3_pre_merge_bytes(rel)
        _require("%s: one panel_version line at this release" % rel, raw.count(now) == 1)
        got = r266c_sha(raw.replace(now, before))
        _require("%s: the earlier pin is not reproduced: %s" % (rel, got), got == want)
        _require("%s: the moved pin differs from the earlier one" % rel, S3B10_SHIPPED_SHA256[rel] != want)
    _require("the reviewed panel pin is the shipped one",
             REVIEWED_PANEL_SHA256 == S3B10_SHIPPED_SHA256["data/targets.release-panel.json"])
    pgx, ft = _v030_read_json(STAGED_PGX_REL), _v030_read_json(S3B10_FT_REL)
    for label, built, want in (("staged combined", _staged_combined_build(pgx), V060RV_BEFORE_STAGED_COMBINED),
                               ("with the fast track", _staged_combined_build(pgx, ft), V060RV_BEFORE_S3B10_FT)):
        _require("%s: the build states this release" % label, built["panel_version"] == "0.7.0")
        built["panel_version"] = "0.5.1"
        got = hashlib.sha256(json.dumps(built, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
        _require("%s: the earlier digest is not reproduced: %s" % (label, got), got == want)
    _require("the targets shape check refuses the previous stamp",
             list(check_targets_shape(dict(_v030_read_json("data/targets.release.json"), panel_version="0.5.1")))
             == ["shape: panel_version '0.5.1'"])
    return True


# =============================================================================
# v0.7.0 S2, curation (the 47 rows of the accepted plan sheet, corrections C1 to C6). Every literal below is the
# approved record, never a value derived from the file under test.
# =============================================================================
V070S2_GATES = []


def v070s2_gate(name):
    def register(fn):
        V070S2_GATES.append((name, fn))
        return fn
    return register


V070S2_UNTOUCHED = {  # pin move v0.7.0 S3: the four merged files left this list
    "data/targets.release-pgx.json":
        "ea1e26315b64a0325aceaf3d376dc4e52f0147c36465fa3ae20aa8e1e6286bc0",
    "data/targets.release-fast-track.json":
        "16d4cc2fb3ccc61b28b46472726588c789c2d798c479f7e4f59367cc9dcfc961",
    "data/condition_aliases.json":
        "bc233a8d5642530ae829cfbfb1833f0136186340ad51df81c70a6964726d04ce",
}
V070S2_LOOP_SPEC_REL = "docs/loop-spec.md"
V070S2_POPULATION_PREFIX = "- **S2 population record rs1801133 (v0.7.0; owner decision D11).** "
V070S2_POPULATION = {
    'rsID':
        'rs1801133',
    'placement':
        'GRCh37 1:11856378',
    'ref':
        'G',
    'effect':
        'A',
    'dataset':
        'gnomAD v2.1.1 gnomad_r2_1',
    'capture':
        'v0.7.0-frequency, new requests 2026-12-30',
    'manifest sha256':
        '6f9bea7a8de509a2a447728a770e12131f2e2285d52dce812d8a19b324a5adc1',
    'response sha256':
        'efc413962b7f207ee2b15a42788a6448bf1e8dcb466fa591ce6fa3b7d46c1ffd',
    'request sha256':
        '2abbb18e00e8c957b9472b4ecdb78a91453135b7eef9190b7d075d92795cd35a',
    'A exome':
        'afr 0.1076, amr 0.5027, asj 0.4569, eas 0.2905, fin 0.2307, nfe 0.3396, sas 0.1451',
    'A genome':
        'afr 0.1107, amr 0.4693, asj 0.4621, eas 0.2884, fin 0.2319, nfe 0.3260',
}


def _v070s2_loop_spec():
    with open(os.path.join(ROOT, *V070S2_LOOP_SPEC_REL.split("/")), encoding="utf-8") as fh:
        return fh.read()


def check_v070s2_population_record(text):
    """The one population record line of the S2 record equals the approved tuple of rs1801133, field for field."""
    lines = [l for l in text.split("\n") if l.startswith(V070S2_POPULATION_PREFIX)]
    if len(lines) != 1:
        return _result(["population-record-count: %d" % len(lines)], len(lines))
    got, errors = {}, []
    for part in lines[0][len(V070S2_POPULATION_PREFIX):].rstrip(".").split("; "):
        key, sep, value = part.partition(": ")
        if not sep or key in got:
            errors.append("population-field-malformed: %r" % part[:40])
        got[key] = value
    errors += ["population-field-missing: %s" % k for k in V070S2_POPULATION if k not in got]
    errors += ["population-field-unknown: %s" % k for k in got if k not in V070S2_POPULATION]
    errors += ["population-field-differs: %s" % k for k, v in V070S2_POPULATION.items() if k in got and got[k] != v]
    return _result(errors, len(got))


@v070s2_gate("V070S2.population_record")
def _v070s2_population_record():
    text = _v070s2_loop_spec()
    _clean(check_v070s2_population_record(text), "the rs1801133 population record")
    line = next(l for l in text.split("\n") if l.startswith(V070S2_POPULATION_PREFIX))
    for old, new, code in (("effect: A", "effect: T", "population-field-differs: effect"),
                           ("1:11856378", "1:11856379", "population-field-differs: placement"),
                           ("response sha256: efc4", "response sha256: 0fc4", "population-field-differs: response sha256"),
                           ("ref: G; ", "", "population-field-missing: ref"),
                           ("nfe 0.3396", "nfe 0.3397", "population-field-differs: A exome")):
        _require("the refusal case edits the record: %r" % old, line.count(old) == 1)
        _has(check_v070s2_population_record(text.replace(line, line.replace(old, new))), code, old)
    _has(check_v070s2_population_record(text + "\n" + line), "population-record-count", "a second record")
    return True


@v070s2_gate("V070S2.shipped_bytes_unchanged")
def _v070s2_shipped_bytes_unchanged():
    for rel, want in sorted(V070S2_UNTOUCHED.items()):
        got = _sha256_file(os.path.join(ROOT, *rel.split("/")))
        _require("%s: the S2 curation does not change it: %s" % (rel, got), got == want)
    return True

V070S2_SITES = {  # rsID: (accession, GRCh37 position, reference, alternates), from the captured dbSNP records
    'rs1801133': ('NC_000001.10', 11856378, 'G', ('A', 'C', 'T')),
    'rs12913832': ('NC_000015.9', 28365618, 'A', ('C', 'G')),
    'rs1800407': ('NC_000015.9', 28230318, 'C', ('T',)),
    'rs1805007': ('NC_000016.9', 89986117, 'C', ('A', 'G', 'T')),
    'rs1805008': ('NC_000016.9', 89986144, 'C', ('A', 'T')),
    'rs4988235': ('NC_000002.11', 136608646, 'G', ('A', 'C', 'T')),
    'rs671': ('NC_000012.11', 112241766, 'G', ('A',)),
    'rs1426654': ('NC_000015.9', 48426484, 'A', ('C', 'G', 'T')),
    'rs16891982': ('NC_000005.9', 33951693, 'C', ('A', 'G')),
    'rs1042602': ('NC_000011.9', 88911696, 'C', ('A',)),
}
# rsID: (label, effect allele, build/strand, decision, reason code)
V070S2_ROSTER = {
    'rs1801152': ('Phenylketonuria', 'T', 'GRCh37/forward', 'included', '-'),
    'rs80338737': ('Arginine:glycine amidinotransferase deficiency', 'T', 'GRCh37/forward', 'included', '-'),
    'rs62653012': ('RPE65-related recessive retinopathy', 'C', 'GRCh37/forward', 'included', '-'),
    'rs1801133': ('Plasma homocysteine levels', 'A', 'GRCh37/forward', 'excluded', 'evidence-not-in-pack'),
    'rs12913832': ('Eye color', 'A', 'GRCh37/forward', 'excluded', 'evidence-not-in-pack'),
    'rs1800407': ('Eye color', '-', '-', 'excluded', 'no-independent-confirmation'),
    'rs1805007': ('Red hair', '-', '-', 'excluded', 'no-independent-confirmation'),
    'rs1805008': ('Red hair', '-', '-', 'excluded', 'no-independent-confirmation'),
    'rs4988235': ('Lactose intolerance', '-', '-', 'excluded', 'no-independent-confirmation'),
    'rs671': ('Alcohol flush reaction', 'A', 'GRCh37/forward', 'excluded', 'single-study'),
    'rs1426654': ('Skin pigmentation', '-', '-', 'excluded', 'no-independent-confirmation'),
    'rs16891982': ('Skin pigmentation', '-', '-', 'excluded', 'palindromic'),
    'rs1042602': ('Freckling', 'C', 'GRCh37/forward', 'excluded', 'no-independent-confirmation'),
    'rs17822931': ('Earwax type', '-', '-', 'excluded', 'no-independent-confirmation'),
    'rs1229984': ('Alcohol metabolism', '-', '-', 'excluded', 'no-independent-confirmation'),
    'rs762551': ('Caffeine metabolism', '-', '-', 'excluded', 'no-independent-confirmation'),
    'rs72921001': ('Cilantro taste perception', '-', '-', 'excluded', 'no-independent-confirmation'),
    'rs601338': ('Total vitamin B12 levels', '-', 'GRCh37/forward', 'excluded', 'no-independent-confirmation'),
    'rs6795970': ('ECG PR interval', 'A', 'GRCh37/forward', 'excluded', 'no-independent-confirmation'),
    'rs174537': ('Arachidonic acid levels', 'T', 'GRCh37/forward', 'excluded', 'no-independent-confirmation'),
    'rs3798220': ('Lipoprotein(a) levels', 'C', 'GRCh37/forward', 'excluded', 'single-study'),
    'rs2282679': ('25-hydroxyvitamin D levels', 'T', 'GRCh37/forward', 'excluded', 'single-study'),
    'rs776746': ('CYP3A5 pharmacogenomics', '-', '-', 'excluded', 'owner-declined'),
    'rs1799945': ('Hereditary hemochromatosis iron studies', 'G', 'GRCh37/forward', 'excluded', 'no-guideline'),
    'rs9923231': ('VKORC1 pharmacogenomics', '-', '-', 'excluded', 'drug-not-named'),
    'rs4987049': ('Breast-ovarian cancer, familial, susceptibility to, 2', 'G', 'GRCh37/forward', 'excluded', 'owner-declined'),
    'rs80358461': ('Breast-ovarian cancer, familial, susceptibility to, 2', 'T', 'GRCh37/forward', 'excluded', 'owner-declined'),
    'rs80356891': ('Breast-ovarian cancer, familial, susceptibility to, 1', 'T', 'GRCh37/forward', 'excluded', 'owner-declined'),
    'rs80356907': ('Breast-ovarian cancer, familial, susceptibility to, 1', 'A', 'GRCh37/forward', 'excluded', 'owner-declined'),
    'rs63749991': ('Lynch syndrome', 'A', 'GRCh37/forward', 'excluded', 'owner-declined'),
    'rs63750894': ('Lynch syndrome', 'G', 'GRCh37/forward', 'excluded', 'owner-declined'),
    'rs63751012': ('Lynch syndrome', 'A', 'GRCh37/forward', 'excluded', 'owner-declined'),
    'rs63751415': ('Lynch syndrome', 'G', 'GRCh37/forward', 'excluded', 'owner-declined'),
    'rs1799970': ('Phenylketonuria', 'G', 'GRCh37/forward', 'excluded', 'owner-declined'),
    'rs74602141': ('Glanzmann thrombasthenia', 'A', 'GRCh37/forward', 'excluded', 'inheritance-unresolved'),
    'rs77229108': ('Glanzmann thrombasthenia', 'C', 'GRCh37/forward', 'excluded', 'inheritance-unresolved'),
    'rs75354240': ('Glanzmann thrombasthenia', 'G', 'GRCh37/forward', 'excluded', 'inheritance-unresolved'),
    'rs104893894': ('Immunodeficiency 104', 'T', 'GRCh37/forward', 'excluded', 'inheritance-unresolved'),
    'rs28940289': ('Ethylmalonic encephalopathy', 'A', 'GRCh37/forward', 'excluded', 'inheritance-unresolved'),
    'rs61748478': ('von Willebrand disease type 2N', 'C', 'GRCh37/forward', 'excluded', 'inheritance-unresolved'),
    'rs61748485': ('von Willebrand disease type 2N', 'T', 'GRCh37/forward', 'excluded', 'inheritance-unresolved'),
    'rs363811': ('Marfan syndrome', 'T', 'GRCh37/forward', 'excluded', 'inheritance-out-of-scope'),
    'rs28730670': ('Immunodeficiency 14', 'A', 'GRCh37/forward', 'excluded', 'inheritance-out-of-scope'),
    'rs60449251': ('Alexander disease', 'C', 'GRCh37/forward', 'excluded', 'inheritance-out-of-scope'),
    'rs61622935': ('Alexander disease', 'A', 'GRCh37/forward', 'excluded', 'inheritance-out-of-scope'),
    'rs28942080': ('Hypercholesterolemia, familial, 1', 'A', 'GRCh37/forward', 'excluded', 'inheritance-unresolved'),
    'rs80356655': ('Maturity-onset diabetes of the young type 2', 'A', 'GRCh37/forward', 'excluded', 'inheritance-unresolved'),
}
# The full captured set of each adjudicated marker (plan 2e): association row id: (rsID, study, PMID, letter,
# orientation, direction, p-value, cohort id, counted)
V070S2_T4 = {
    'a15409': ('rs12913832', 'GCST000685', '20463881', '?', 'unverified', '-', '1e-300', 'unknown', 'no:trait-mismatch'),
    'a15590': ('rs12913832', 'GCST000710', '20585627', 'A', 'verified', 'up', '1e-300', 'unknown', 'no:cohort-unknown'),
    'a15595': ('rs12913832', 'GCST000710', '20585627', 'A', 'verified', '-', '3e-52', 'unknown', 'no:direction-missing'),
    'a34051': ('rs12913832', 'GCST001929', '23548203', 'A', 'verified', 'up', '1e-177', 'unknown', 'no:cohort-unknown'),
    'a34069': ('rs12913832', 'GCST001929', '23548203', 'G', 'unverified', 'down', '1e-158', 'unknown', 'no:allele-mismatch'),
    'a37790206': ('rs12913832', 'GCST007457', '30664655', '?', 'unverified', '-', '6e-7', 'unknown', 'no:trait-mismatch'),
    'a37790245': ('rs12913832', 'GCST007453', '30664655', '?', 'unverified', '-', '1e-200', 'unknown', 'no:allele-mismatch'),
    'a37790315': ('rs12913832', 'GCST007455', '30664655', '?', 'unverified', '-', '1e-200', 'unknown', 'no:trait-mismatch'),
    'a37790344': ('rs12913832', 'GCST007456', '30664655', '?', 'unverified', '-', '1e-92', 'unknown', 'no:trait-mismatch'),
    'a37790198': ('rs1800407', 'GCST007457', '30664655', '?', 'unverified', '-', '1e-7', 'unknown', 'no:trait-mismatch'),
    'a37790261': ('rs1800407', 'GCST007453', '30664655', '?', 'unverified', '-', '6e-17', 'unknown', 'no:allele-mismatch'),
    'a37790335': ('rs1800407', 'GCST007455', '30664655', '?', 'unverified', '-', '1e-19', 'unknown', 'no:trait-mismatch'),
    'a37790340': ('rs1800407', 'GCST007456', '30664655', '?', 'unverified', '-', '5e-6', 'unknown', 'no:trait-mismatch'),
    'a11763': ('rs1805007', 'GCST000115', '17952075', 'T', 'unverified', '-', '2e-142', 'unknown', 'no:trait-mismatch'),
    'a104178444': ('rs1805007', 'GCST90255681', '36672889', 'T', 'unverified', 'up', '4e-27', 'gcat', 'no:trait-mismatch'),
    'a227838466': ('rs671', 'GCST90444449', '37875790', 'A', 'verified', 'up', '1e-507', 'ckb', 'yes'),
    'a27275252': ('rs1426654', 'GCST005188', '29195075', '?', 'unverified', 'down', '1e-8', 'unknown', 'no:allele-mismatch'),
    'a37790106': ('rs1426654', 'GCST007452', '30664655', '?', 'unverified', '-', '2e-130', 'unknown', 'no:allele-mismatch'),
    'a47462287': ('rs1426654', 'GCST008519', '31315583', 'G', 'unverified', 'up', '6e-39', 'unknown', 'no:allele-mismatch'),
    'a47687928': ('rs1426654', 'GCST008518', '31315583', '?', 'unverified', 'up', '3e-7', 'unknown', 'no:allele-mismatch'),
    'a95937934': ('rs1426654', 'GCST90100219', '34570997', 'A', 'unverified', 'up', '5e-10', 'unknown', 'no:allele-mismatch'),
    'a5948': ('rs16891982', 'GCST000114', '17999355', 'C', 'unverified', '-', '3e-11', 'unknown', 'no:allele-mismatch'),
    'a21412795': ('rs16891982', 'GCST004219', '28300201', 'G', 'unverified', 'down', '1e-9', 'unknown', 'no:allele-mismatch'),
    'a37790066': ('rs16891982', 'GCST007452', '30664655', '?', 'unverified', '-', '1e-117', 'unknown', 'no:allele-mismatch'),
    'a41334254': ('rs16891982', 'GCST007488', '30166351', '?', 'unverified', 'up', '9e-92', 'unknown', 'no:trait-mismatch'),
    'a41334320': ('rs16891982', 'GCST007488', '30166351', '?', 'unverified', 'up', '1e-122', 'unknown', 'no:trait-mismatch'),
    'a41334340': ('rs16891982', 'GCST007488', '30166351', '?', 'unverified', 'up', '7e-128', 'unknown', 'no:trait-mismatch'),
    'a41334372': ('rs16891982', 'GCST007488', '30166351', '?', 'unverified', 'down', '2e-130', 'unknown', 'no:trait-mismatch'),
    'a41334382': ('rs16891982', 'GCST007488', '30166351', '?', 'unverified', 'down', '2e-36', 'unknown', 'no:trait-mismatch'),
    'a41334397': ('rs16891982', 'GCST007488', '30166351', '?', 'unverified', 'down', '2e-48', 'unknown', 'no:trait-mismatch'),
    'a41334417': ('rs16891982', 'GCST007488', '30166351', '?', 'unverified', 'up', '4e-55', 'unknown', 'no:trait-mismatch'),
    'a41334442': ('rs16891982', 'GCST007488', '30166351', '?', 'unverified', 'up', '6e-55', 'unknown', 'no:trait-mismatch'),
    'a47462263': ('rs16891982', 'GCST008519', '31315583', 'C', 'unverified', 'down', '2e-23', 'unknown', 'no:allele-mismatch'),
    'a104180521': ('rs16891982', 'GCST90255689', '36672889', 'C', 'unverified', 'up', '1e-111', 'gcat', 'no:trait-mismatch'),
    'a104180921': ('rs16891982', 'GCST90255690', '36672889', 'C', 'unverified', 'down', '1e-140', 'gcat', 'no:allele-mismatch'),
    'a134454558': ('rs16891982', 'GCST90448682', '37963177', 'C', 'unverified', 'down', '7e-30', 'ukb', 'no:trait-mismatch'),
    'a11754': ('rs1042602', 'GCST000119', '17952075', 'C', 'verified', '-', '2e-11', 'unknown', 'no:direction-missing'),
    'a134087602': ('rs1801133', 'GCST90429184', '38626723', 'A', 'unverified', 'up', '2e-21', 'korea4k', 'no:orientation-unverified'),
    'a129422187': ('rs1801133', 'GCST90319530', '37479695', 'A', 'unverified', 'up', '6e-69', 'stromics', 'no:orientation-unverified'),
    'a34417': ('rs1801133', 'GCST002087', '23824729', 'A', 'unverified', 'up', '4e-104', 'unknown', 'no:orientation-unverified'),
    'a14036': ('rs1801133', 'GCST000367', '20031578', 'A', 'unverified', 'up', '8e-35', 'wghs', 'no:orientation-unverified'),
    'a93405495': ('rs1801133', 'GCST90090974', '34707639', 'T', 'unverified', 'up', '1e-120', 'unknown', 'no:allele-mismatch'),
    'a49910257': ('rs1801133', 'GCST009171', '23696881', '?', 'unverified', '-', '2e-11', 'inchianti', 'no:allele-mismatch'),
    'a35667363': ('rs1801133', 'GCST007578', '30339177', '?', 'unverified', 'up', '1e-19', 'unknown', 'no:allele-mismatch'),
}
V070S2_OR_ROWS = ('a15595', 'a11763', 'a5948', 'a11754')  # odds ratio, no captured field names the modeled event
V070S2_NEW_T4 = (
    'a15409', 'a15590', 'a15595', 'a34051', 'a34069', 'a37790206', 'a37790245', 'a37790315',
    'a37790344', 'a37790198', 'a37790261', 'a37790335', 'a37790340', 'a11763', 'a104178444', 'a227838466',
    'a27275252', 'a37790106', 'a47462287', 'a47687928', 'a95937934', 'a5948', 'a21412795', 'a37790066',
    'a41334254', 'a41334320', 'a41334340', 'a41334372', 'a41334382', 'a41334397', 'a41334417', 'a41334442',
    'a47462263', 'a104180521', 'a104180921', 'a134454558', 'a11754',
)
# Projections (plan section 3): a cell is put back to its pre-S2 value only when it holds exactly the S2 value, so
# the gates that read the pre-S2 record still see every other change.
V070S2_PRIOR_T1 = {
    'rs1801152': {'direction/meaning': ('one copy: carrier; two copies: phenylketonuria', '-'),
                  'decision': ('included', 'excluded'), 'reason code': ('-', 'evidence-not-in-pack')},
    'rs80338737': {'direction/meaning': ('one copy: carrier; two copies: arginine:glycine amidinotransferase deficiency', '-'),
                  'decision': ('included', 'excluded'), 'reason code': ('-', 'evidence-not-in-pack')},
    'rs62653012': {'direction/meaning': ('one copy: carrier; two copies: RPE65-related recessive retinopathy', '-'),
                  'decision': ('included', 'excluded'), 'reason code': ('-', 'evidence-not-in-pack'), 'label used in report': ('RPE65-related recessive retinopathy', 'not provided')},
    'rs1801133': {'label used in report': ('Plasma homocysteine levels', 'Plasma total homocysteine'), 'reason code': ('evidence-not-in-pack', 'ancestry-informative')},
    'rs671': {'effect allele (fwd, GRCh37)': ('A', '-'), 'build/strand': ('GRCh37/forward', '-'), 'reason code': ('single-study', 'ancestry-informative')},
    'rs4988235': {'reason code': ('no-independent-confirmation', 'ancestry-informative')},
    'rs1799970': {'reason code': ('owner-declined', 'evidence-not-in-pack'), 'label used in report': ('Phenylketonuria', 'not provided')},
    'rs74602141': {'reason code': ('inheritance-unresolved', 'evidence-not-in-pack')},
    'rs77229108': {'reason code': ('inheritance-unresolved', 'evidence-not-in-pack')},
    'rs75354240': {'reason code': ('inheritance-unresolved', 'evidence-not-in-pack')},
    'rs104893894': {'reason code': ('inheritance-unresolved', 'evidence-not-in-pack')},
    'rs28940289': {'reason code': ('inheritance-unresolved', 'evidence-not-in-pack')},
    'rs61748478': {'reason code': ('inheritance-unresolved', 'evidence-not-in-pack')},
    'rs61748485': {'reason code': ('inheritance-unresolved', 'evidence-not-in-pack'), 'label used in report': ('von Willebrand disease type 2N', 'not provided')},
    'rs363811': {'reason code': ('inheritance-out-of-scope', 'evidence-not-in-pack'), 'label used in report': ('Marfan syndrome', 'not specified')},
    'rs28730670': {'reason code': ('inheritance-out-of-scope', 'evidence-not-in-pack')},
    'rs60449251': {'reason code': ('inheritance-out-of-scope', 'evidence-not-in-pack'), 'label used in report': ('Alexander disease', 'not provided')},
    'rs61622935': {'reason code': ('inheritance-out-of-scope', 'evidence-not-in-pack')},
    'rs28942080': {'sources (typed ids)': (
        'dbsnp:rs28942080;clinvar:vcv:3696;gnomad:19-11224419-G-A;clinvar:rcv:RCV000003884;clingen:assertion_81788cfe-7520-4821-b80b-3ee0b2018909-2021-02-24T170000.000Z',
        'dbsnp:rs28942080;clinvar:vcv:3696;gnomad:19-11224419-G-A;clingen:assertion_81788cfe-7520-4821-b80b-3ee0b2018909-2021-02-24T170000.000Z'),
                   'reason code': ('inheritance-unresolved', 'evidence-not-in-pack')},
    'rs80356655': {'reason code': ('inheritance-unresolved', 'evidence-not-in-pack')},
    'rs4987049': {'reason code': ('owner-declined', 'evidence-not-in-pack')},
    'rs80358461': {'reason code': ('owner-declined', 'evidence-not-in-pack')},
    'rs80356891': {'reason code': ('owner-declined', 'evidence-not-in-pack')},
    'rs80356907': {'reason code': ('owner-declined', 'evidence-not-in-pack')},
    'rs63749991': {'reason code': ('owner-declined', 'evidence-not-in-pack')},
    'rs63750894': {'reason code': ('owner-declined', 'evidence-not-in-pack')},
    'rs63751012': {'reason code': ('owner-declined', 'evidence-not-in-pack')},
    'rs63751415': {'reason code': ('owner-declined', 'evidence-not-in-pack')},
}
V070S2_PRIOR_T4 = {
    'a134087602': {'orientation': ('unverified', 'verified'), 'counted': ('no:orientation-unverified', 'yes')},
    'a129422187': {'orientation': ('unverified', 'verified'), 'counted': ('no:orientation-unverified', 'yes')},
    'a34417': {'orientation': ('unverified', 'verified'), 'counted': ('no:orientation-unverified', 'no:cohort-unknown')},
    'a14036': {'orientation': ('unverified', 'verified'), 'counted': ('no:orientation-unverified', 'yes')},
}


def _v070s2_prior_row(row, cells):
    return dict(row, **{col: prior for col, (now, prior) in cells.items() if row[col] == now})


def v070s2_prior_t1(t1_rows):
    """T1 as it stood before S2, for the gates of earlier stages."""
    return [_v070s2_prior_row(r, V070S2_PRIOR_T1.get(r["rsID"], {})) for r in t1_rows]


def v070s2_prior_tables(tables):
    out = dict(tables, T1=v070s2_prior_t1(tables["T1"]))
    for name in ("T2", "T3"):
        out[name] = [r for r in tables[name] if r["rsID"] not in V070S2_CARRIER_RSIDS]
    out["T4"] = [_v070s2_prior_row(r, V070S2_PRIOR_T4.get(r["row id"], {}))
                 for r in tables["T4"] if r["row id"] not in V070S2_NEW_T4]
    return out


V070S2_ADDED_STARTS = ("For v0.7.0 no candidate was added", "- v0.7.0 S1 captures (")


def v070s2_added_line(line):
    """True for a line that S2 added to docs/panel-curation.md: a T4 row of the reconciliation, the T2 or T3 row of an
    S2 carrier, the v0.7.0 limitation paragraph or the provenance bullet of the S1 captures."""
    if line.startswith(V070S2_ADDED_STARTS):
        return True
    cells = [c.strip() for c in line.split("|")]
    if len(cells) == len(T4_HEADER) + 2 and cells[2] in V070S2_NEW_T4:
        return True
    return len(cells) in (len(T2_HEADER) + 2, len(T3_HEADER) + 2) and cells[1] in V070S2_CARRIER_RSIDS


# pin move v0.7.0 S3: the T10 rows of the three new texts and the two provenance bullets of the merge
V070S3_ADDED_STARTS = ("| phenylalanine-buildup |", "| creatine-making |", "| retina-degeneration |",
                       "- v0.7.0 successor frequency capture:", "- v0.7.0 panel merge (S3):")


def v070s2_prior_lines(lines):
    """The lines of docs/panel-curation.md without the ones S2 and S3 added; the added paragraph takes its blank line."""
    out, paragraph = [], False
    for l in lines:
        added = v070s2_added_line(l) or l.startswith(V070S3_ADDED_STARTS)
        if not added and not (paragraph and not l):
            out.append(l)
        paragraph = added and l.startswith(V070S2_ADDED_STARTS[0])
    return out


_V070S2_SITE_RE = re.compile(r"dbSNP (NC_[0-9]{6}\.[0-9]+) ([0-9]+):([0-9]+) ([ACGT])>([ACGT](?:,[ACGT])*)(?![A-Za-z0-9,>])")
_V070S2_COMPLEMENT = {"A": "T", "C": "G", "G": "C", "T": "A"}


def v070s2_site(rationale):
    """(accession, position, reference, alternates) of the one allele set written in a T1 rationale, else None. A
    chromosome that the accession does not name (NC_000012 is chromosome 12) gives None."""
    placements = _V070S2_SITE_RE.findall(rationale)
    if any(chromosome != str(int(a[3:9])) for a, chromosome, _, _, _ in placements):
        return None
    found = {(a, int(p), ref, tuple(alts.split(","))) for a, _, p, ref, alts in placements}
    return found.pop() if len(found) == 1 else None


def v070s2_orientation(letter, rationale):
    """The per-row orientation rule (plan 2a), fail-closed: a row is verified only from its own letter. It takes no
    frequency: there is no frequency route."""
    site = v070s2_site(rationale)
    if site is None or letter not in _V070S2_COMPLEMENT:
        return "unverified"
    alleles = {site[2], *site[3]}
    return "verified" if letter in alleles and _V070S2_COMPLEMENT[letter] not in alleles else "unverified"


def check_v070s2_orientation(tables):
    errors, t1, seen = [], {r["rsID"]: r for r in tables["T1"]}, 0
    for rs, site in V070S2_SITES.items():
        if v070s2_site(t1[rs]["rationale"]) != site:
            errors.append("orientation-site-differs: %s" % rs)
    for r in tables["T4"]:
        rs = r["rsID"]
        if rs not in V070S2_SITES:
            continue
        seen += 1
        want = v070s2_orientation(r["effect allele (fwd, GRCh37)"], t1[rs]["rationale"])
        if r["orientation"] != want:
            errors.append("orientation-differs: %s %s claims %s, rule %s" % (rs, r["row id"], r["orientation"], want))
        if r["orientation source"] != "dbsnp:" + rs:
            errors.append("orientation-source: %s %s" % (rs, r["row id"]))
    return _result(errors, seen)


def _v070s2_t4_cells(r):
    return (r["rsID"], r["study accession"], r["PMID"], r["effect allele (fwd, GRCh37)"], r["orientation"],
            r["direction"], r["p-value"], r["cohort id"], r["counted"])


# row id of a counted row: (trait (reported), sample ancestry, sample size), from the captured study and association
V070S2_COUNTED_FIELDS = {
    'a227838466': ('Alcohol flushing', 'East Asian discovery, East Asian replication', '13456+1560'),
}


def check_v070s2_t4_complete(tables):
    errors, got = [], {}
    for r in tables["T4"]:
        if r["rsID"] in V070S2_SITES:
            if r["row id"] in got:
                errors.append("t4-row-duplicate: %s" % r["row id"])
            got[r["row id"]] = _v070s2_t4_cells(r)
    errors += ["t4-row-missing: %s %s" % (V070S2_T4[i][0], i) for i in V070S2_T4 if i not in got]
    errors += ["t4-row-unknown: %s" % i for i in got if i not in V070S2_T4]
    errors += ["t4-row-differs: %s %r" % (i, got[i]) for i in V070S2_T4 if i in got and got[i] != V070S2_T4[i]]
    for r in tables["T4"]:
        if r["rsID"] in V070S2_SITES and r["counted"] == "yes":
            fields = tuple(r[c] for c in ("trait (reported)", "sample ancestry", "sample size"))
            if V070S2_COUNTED_FIELDS.get(r["row id"]) != fields:
                errors.append("t4-counted-fields-differ: %s %r" % (r["row id"], fields))
    return _result(errors, len(got))


def _v070s2_computed(tables, rs):
    """(status, reason code, drops) of the T4 rows of `rs` under its T1 effect allele and label, or None."""
    base = next(r for r in tables["T1"] if r["rsID"] == rs)
    t4 = [r for r in tables["T4"] if r["rsID"] == rs]
    if not t4:
        return None
    status, _, drops = evaluate_replication(t4, base["effect allele (fwd, GRCh37)"], base["label used in report"],
                                            _v070s2_aliases(), pack_ids_from_inventory(tables["T5"]))
    return status, replication_exclusion_code(status, drops), drops


def _v070s2_aliases():
    import evidence
    return evidence.load_aliases(ALIASES_PATH)


def check_v070s2_direction_source(tables):
    """C4 (F04): an odds ratio alone gives no trait direction."""
    errors, t4 = [], {r["row id"]: r for r in tables["T4"]}
    for rid in V070S2_OR_ROWS:
        if rid not in t4 or t4[rid]["direction"] != "-":
            errors.append("direction-from-odds-ratio: %s" % rid)
    t1 = {r["rsID"]: r for r in tables["T1"]}
    status, code, drops = _v070s2_computed(tables, "rs1042602") or (None, None, {})
    if drops != {"a11754": "direction-missing"}:
        errors.append("rs1042602-drop: %r" % drops)
    if t1["rs1042602"]["reason code"] != code:
        errors.append("rs1042602-code: T1 %s, computed %s" % (t1["rs1042602"]["reason code"], code))
    return _result(errors, len(V070S2_OR_ROWS))


def check_v070s2_rs671_cohort(tables):
    """C6 (F06): the cohort of association 227838466 is the cohort field of its own study, or unknown."""
    errors, t4 = [], {r["row id"]: r for r in tables["T4"]}
    row = t4.get("a227838466")
    if row is None:
        return _result(["rs671-row-missing"], 0)
    if (row["study accession"], row["cohort id"], row["cohort source"]) != ("GCST90444449", "ckb", "pmid:37875790"):
        errors.append("rs671-cohort: %r" % ((row["study accession"], row["cohort id"], row["cohort source"]),))
    index = t5_pack_index(tables["T5"])["rs671"]
    if not {"gwas:GCST90444449", "pmid:37875790", "dbsnp:rs671"} <= index:
        errors.append("rs671-inventory")
    base = next(r for r in tables["T1"] if r["rsID"] == "rs671")
    status, code, _ = _v070s2_computed(tables, "rs671") or (None, None, {})
    if (status, base["reason code"]) != ("single-study", code):
        errors.append("rs671-code: T1 %s, computed %s/%s" % (base["reason code"], status, code))
    if "cohort field of study GCST90444449" not in base["rationale"]:
        errors.append("rs671-rationale")
    return _result(errors, 1)


# rows whose S2 reason is recorded in the rationale: rsID -> the phrase
V070S2_REASONS = dict({rs: "owner decision O5" for rs in (
    "rs4987049", "rs80358461", "rs80356891", "rs80356907", "rs63749991", "rs63750894", "rs63751012", "rs63751415")},
    rs776746="owner decision O7", rs1799945="owner decision O8", rs9923231="no reference sequence accession was found")


def check_v070s2_roster(tables):
    errors, t1 = [], {r["rsID"]: r for r in tables["T1"]}
    for rs, want in V070S2_ROSTER.items():
        r = t1.get(rs)
        got = r and tuple(r[c] for c in ("label used in report", "effect allele (fwd, GRCh37)", "build/strand",
                                          "decision", "reason code"))
        if got != want:
            errors.append("roster-differs: %s %r" % (rs, got))
    errors += ["roster-rationale: %s lacks %r" % (rs, p) for rs, p in V070S2_REASONS.items() if p not in t1[rs]["rationale"]]
    for rs in V070S2_SITES:
        why = t1[rs]["rationale"]
        for phrase in ("non-GWAS route: not judged, publication text not read", "owner decision O1"):
            if phrase not in why:
                errors.append("roster-rationale: %s lacks %r" % (rs, phrase))
        computed = _v070s2_computed(tables, rs)
        if computed is not None and t1[rs]["reason code"] != "palindromic" and t1[rs]["reason code"] != computed[1]:
            errors.append("roster-code: %s T1 %s, computed %s" % (rs, t1[rs]["reason code"], computed[1]))
    return _result(errors, len(V070S2_ROSTER))


def _v070s2_tables():
    return doc_tables(read_doc())


def _v070s2_edit(tables, table, key, value, **cells):
    """A copy of `tables` with `cells` set on the rows of `table` whose `key` cell is `value`; the edit must hit."""
    out = copy.deepcopy(tables)
    hits = [r for r in out[table] if r[key] == value]
    _require("the refusal case hits a row: %s %s" % (table, value), hits)
    for r in hits:
        r.update(cells)
    return out


def _v070s2_without(tables, table, key, value):
    out = dict(tables, **{table: [r for r in tables[table] if r[key] != value]})
    _require("the refusal case removes a row: %s %s" % (table, value), len(out[table]) < len(tables[table]))
    return out


@v070s2_gate("V070S2.orientation")
def _v070s2_orientation_gate():
    tables = _v070s2_tables()
    res = check_v070s2_orientation(tables)
    _clean(res, "the orientation of every row of the ten markers")
    _require("44 rows are checked: %d" % res.rows_checked, res.rows_checked == 44)
    positive = next(r for r in tables["T4"] if r["row id"] == "a227838466")
    _require("a row whose site lists no complement is verified", positive["orientation"] == "verified")
    for rid, what in (("a134087602", "the site lists the complement"), ("a49910257", "the letter is ?")):
        _has(check_v070s2_orientation(_v070s2_edit(tables, "T4", "row id", rid, orientation="verified")),
             "orientation-differs", what)
    _has(check_v070s2_orientation(_v070s2_edit(tables, "T4", "row id", "a227838466", **{"effect allele (fwd, GRCh37)": ""})),
         "orientation-differs", "the letter is absent")
    why = next(r for r in tables["T1"] if r["rsID"] == "rs671")["rationale"]
    _require("the site of rs671 is written once", why.count("G>A)") == 1)
    for bad, what in ((why.replace("G>A)", ")"), "the allele set is missing"),
                      (why.replace("G>A)", "G>A,N)"), "the allele set does not parse")):
        world = _v070s2_edit(tables, "T1", "rsID", "rs671", rationale=bad)
        _has(check_v070s2_orientation(world), "orientation-differs: rs671 a227838466 claims verified", what)
        _has(check_v070s2_orientation(world), "orientation-site-differs: rs671", what)
    _require("the placement of rs671 is written once", why.count("NC_000012.11 12:112241766") == 1)
    moved = _v070s2_edit(tables, "T1", "rsID", "rs671",
                         rationale=why.replace("NC_000012.11 12:112241766", "NC_000012.11 13:112241766"))
    _has(check_v070s2_orientation(moved), "orientation-site-differs: rs671", "a chromosome its accession does not name")
    listed = next(r for r in tables["T1"] if r["rsID"] == "rs1801133")["rationale"]
    for claim in ("", "; gnomAD complement frequency 0", "; risk allele 0.33 against 0.3396", "; frequency 0.50"):
        _require("a listed complement stays unverified whatever a frequency says",
                 v070s2_orientation("A", listed + claim) == "unverified")
    return True


@v070s2_gate("V070S2.t4_complete")
def _v070s2_t4_complete_gate():
    tables = _v070s2_tables()
    res = check_v070s2_t4_complete(tables)
    _clean(res, "the captured association set of each adjudicated marker")
    _require("44 rows: %d" % res.rows_checked, res.rows_checked == 44)
    for rid in ("a34069", "a34051"):  # an opposing row, an unknown-cohort row
        _has(check_v070s2_t4_complete(_v070s2_without(tables, "T4", "row id", rid)), "t4-row-missing: rs12913832 " + rid, rid)
    _has(check_v070s2_t4_complete(_v070s2_edit(tables, "T4", "row id", "a15590", counted="yes")), "t4-row-differs", "claim")
    for cell, value in (("trait (reported)", "Alcohol flush reaction"), ("sample ancestry", "European"),
                        ("sample size", "1000000")):
        _has(check_v070s2_t4_complete(_v070s2_edit(tables, "T4", "row id", "a227838466", **{cell: value})),
             "t4-counted-fields-differ: a227838466", cell)
    return True


@v070s2_gate("V070S2.direction_source")
def _v070s2_direction_source_gate():
    tables = _v070s2_tables()
    _clean(check_v070s2_direction_source(tables), "no trait direction from an odds ratio alone")
    for rid in V070S2_OR_ROWS:
        _has(check_v070s2_direction_source(_v070s2_edit(tables, "T4", "row id", rid, direction="up")),
             "direction-from-odds-ratio: " + rid, rid)
    _has(check_v070s2_direction_source(_v070s2_edit(tables, "T1", "rsID", "rs1042602",
                                                    **{"reason code": "evidence-not-in-pack"})), "rs1042602-code", "code")
    return True


@v070s2_gate("V070S2.rs671_cohort")
def _v070s2_rs671_cohort_gate():
    tables = _v070s2_tables()
    _clean(check_v070s2_rs671_cohort(tables), "the rs671 cohort")
    unknown = _v070s2_edit(tables, "T4", "row id", "a227838466", **{"cohort id": "unknown"})
    _has(check_v070s2_rs671_cohort(unknown), "rs671-cohort", "an unknown cohort")
    _has(check_v070s2_rs671_cohort(unknown), "rs671-code: T1 single-study, computed no-counted-evidence/evidence-not-in-pack",
         "an unknown cohort changes the code")
    return True


@v070s2_gate("V070S2.roster")
def _v070s2_roster_gate():
    tables = _v070s2_tables()
    _clean(check_v070s2_roster(tables), "the roster of the S2 rows")
    for rs, cell, value in (("rs671", "effect allele (fwd, GRCh37)", "T"), ("rs1801133", "label used in report",
                            "Plasma total homocysteine"), ("rs1426654", "effect allele (fwd, GRCh37)", "A"),
                            ("rs16891982", "reason code", "ancestry-informative"), ("rs2282679", "decision", "included")):
        _has(check_v070s2_roster(_v070s2_edit(tables, "T1", "rsID", rs, **{cell: value})), "roster-differs: " + rs, rs)
    return True


# rsID: (label, considered cell, pair outcome, matched ids, matched review status, stars, T3 model, decision,
# reason code, matched RCV): the label decisions and their branches (F03)
V070S2_MATRIX = {
    'rs1801152': ('Phenylketonuria', '102577=A/other-allele/B/3;1810390=T/match/P/3', 'eligible', '1810390', 'reviewed by expert panel', '3', 'AR', 'included', '-', 'RCV002509877'),
    'rs80338737': ('Arginine:glycine amidinotransferase deficiency', '7302=T/match/P/3;3251330=A/other-allele/U/1', 'eligible', '7302', 'reviewed by expert panel', '3', 'AR', 'included', '-', 'RCV000007725'),
    'rs62653012': ('RPE65-related recessive retinopathy', '98826=C/match/P/3', 'eligible', '98826', 'reviewed by expert panel', '3', 'AR', 'included', '-', 'RCV003764785'),
    'rs1799970': ('Phenylketonuria', '102588=G/match/P/3', 'eligible', '102588', 'reviewed by expert panel', '3', 'AR', 'excluded', 'owner-declined', 'RCV000169029'),
    'rs74602141': ('Glanzmann thrombasthenia', '996196=A/match/P/3', 'eligible', '996196', 'reviewed by expert panel', '3', 'UNRESOLVED', 'excluded', 'inheritance-unresolved', 'RCV001290490'),
    'rs77229108': ('Glanzmann thrombasthenia', '996194=C/match/P/3', 'eligible', '996194', 'reviewed by expert panel', '3', 'UNRESOLVED', 'excluded', 'inheritance-unresolved', 'RCV001290488'),
    'rs75354240': ('Glanzmann thrombasthenia', '996186=G/match/P/3', 'eligible', '996186', 'reviewed by expert panel', '3', 'UNRESOLVED', 'excluded', 'inheritance-unresolved', 'RCV001290480'),
    'rs104893894': ('Immunodeficiency 104', '14843=T/match/P/3', 'eligible', '14843', 'reviewed by expert panel', '3', 'UNRESOLVED', 'excluded', 'inheritance-unresolved', 'RCV000015968'),
    'rs28940289': ('Ethylmalonic encephalopathy', '2317=A/match/P/3;504500=C/other-allele/AP/0', 'eligible', '2317', 'reviewed by expert panel', '3', 'UNRESOLVED', 'excluded', 'inheritance-unresolved', 'RCV000002407'),
    'rs61748478': ('von Willebrand disease type 2N', '312=C/match/P/3', 'eligible', '312', 'reviewed by expert panel', '3', 'UNRESOLVED', 'excluded', 'inheritance-unresolved', 'RCV000000340'),
    'rs61748485': ('von Willebrand disease type 2N', '100231=T/match/P/3', 'eligible', '100231', 'reviewed by expert panel', '3', 'UNRESOLVED', 'excluded', 'inheritance-unresolved', 'RCV004812300'),
    'rs363811': ('Marfan syndrome', '178034=T/match/P/3;2506018=A/other-allele/P/3', 'eligible', '178034', 'reviewed by expert panel', '3', 'AD', 'excluded', 'inheritance-out-of-scope', 'RCV000208039'),
    'rs28730670': ('Immunodeficiency 14', '132806=A/match/P/3;541092=T/other-allele/B/2;578525=G/other-allele/P/3', 'eligible', '132806', 'reviewed by expert panel', '3', 'AD', 'excluded', 'inheritance-out-of-scope', 'RCV000119275'),
    'rs60449251': ('Alexander disease', '66478=C/match/P/3', 'eligible', '66478', 'reviewed by expert panel', '3', 'AD', 'excluded', 'inheritance-out-of-scope', 'RCV000192119'),
    'rs61622935': ('Alexander disease', '16172=A/match/P/3;16173=T/other-allele/P/0', 'eligible', '16172', 'reviewed by expert panel', '3', 'AD', 'excluded', 'inheritance-out-of-scope', 'RCV000017555'),
    'rs28942080': ('Hypercholesterolemia, familial, 1', '3696=A/match/P/3;251900=T/other-allele/P/3;993226=C/other-allele/P/3', 'eligible', '3696', 'reviewed by expert panel', '3', 'UNRESOLVED', 'excluded', 'inheritance-unresolved', 'RCV000003884'),
    'rs80356655': ('Maturity-onset diabetes of the young type 2', '16134=A/match/P/2;3024420=C/other-allele/P/3;3024421=T/other-allele/P/3', 'eligible', '16134', 'criteria provided, multiple submitters, no conflicts', '2', 'UNRESOLVED', 'excluded', 'inheritance-unresolved', 'RCV000020167'),
}
V070S2_CARRIER_RSIDS = (
    'rs1801152', 'rs80338737', 'rs62653012', 'rs1799970', 'rs74602141', 'rs77229108',
    'rs75354240', 'rs104893894', 'rs28940289', 'rs61748478', 'rs61748485', 'rs363811',
    'rs28730670', 'rs60449251', 'rs61622935', 'rs28942080', 'rs80356655',
)
# rsID: (the statement the captured record supports, the earlier statement that it does not support)
_V070S2_MODEL_FACT = ("the cited ClinVar record states autosomal recessive inheritance, but ClinVar is not an accepted "
                      "inheritance source", "no captured structured record states a model")
V070S2_RATIONALE_FACTS = {
    'rs28940289': _V070S2_MODEL_FACT, 'rs61748478': _V070S2_MODEL_FACT, 'rs61748485': _V070S2_MODEL_FACT,
    'rs28942080': ("the pair is eligible at 3 stars (RCV000003884", "no-allele-condition-match"),
}
V070S2_CLINGEN = {
    'PAH': 'assertion_5a617cb4-94ec-4f34-b97e-10d9808a1581-2020-04-24T160000.000Z',
    'GATM': 'assertion_d63bfeff-882d-400f-af17-277a702fd09b-2019-03-08T170000.000Z',
    'RPE65': 'assertion_375ffa04-a8d9-427e-8948-f913bc8ff68d-2022-05-24T214158.160Z',
    'ITGA2B': 'assertion_9fa894f5-f9e4-4b6d-bdde-eeb7ad9507e2-2019-09-04T040000.000Z',
    'ITGB3': 'assertion_e16b727e-c4c6-4d1d-8e66-8acab2b605fa-2019-08-28T040000.000Z',
    'IL7R': 'assertion_6bab0c36-592e-439c-bedf-4ec095fd47e8-2021-06-22T164843.040Z',
    'FBN1': 'assertion_d3fc0bea-4d6e-449e-885c-b204e6a0b2bf-2025-12-19T170000.000Z',
    'PIK3CD': 'assertion_c37954fd-7d7c-4ca9-9cd0-7681c1edf8d3-2022-04-19T150547.546Z',
    'GFAP': 'assertion_1da6d658-360e-4097-95a9-0b6838638e31-2024-01-10T170000.000Z',
    'LDLR': 'assertion_81788cfe-7520-4821-b80b-3ee0b2018909-2021-02-24T170000.000Z',
    'GCK': 'assertion_8a4a40fe-471c-4e9a-a28b-7db3a21cffa6-2026-06-02T160000.000Z',
}
V070S2_T3 = {  # rsID: (model, one copy, two copies, sources)
    'rs1801152': ('AR', 'one copy: carrier', 'two copies: phenylketonuria', 'genereviews:NBK1504;clingen:assertion_5a617cb4-94ec-4f34-b97e-10d9808a1581-2020-04-24T160000.000Z;states:genereviews:NBK1504=AR'),
    'rs80338737': ('AR', 'one copy: carrier', 'two copies: arginine:glycine amidinotransferase deficiency', 'genereviews:NBK3794;clingen:assertion_d63bfeff-882d-400f-af17-277a702fd09b-2019-03-08T170000.000Z;states:genereviews:NBK3794=AR'),
    'rs62653012': ('AR', 'one copy: carrier', 'two copies: RPE65-related recessive retinopathy', 'genereviews:NBK549574;clingen:assertion_375ffa04-a8d9-427e-8948-f913bc8ff68d-2022-05-24T214158.160Z;states:genereviews:NBK549574=AR'),
    'rs1799970': ('AR', 'one copy: carrier', 'two copies: phenylketonuria', 'genereviews:NBK1504;clingen:assertion_5a617cb4-94ec-4f34-b97e-10d9808a1581-2020-04-24T160000.000Z;states:genereviews:NBK1504=AR'),
    'rs74602141': ('UNRESOLVED', '-', '-', 'clingen:assertion_9fa894f5-f9e4-4b6d-bdde-eeb7ad9507e2-2019-09-04T040000.000Z'),
    'rs77229108': ('UNRESOLVED', '-', '-', 'clingen:assertion_9fa894f5-f9e4-4b6d-bdde-eeb7ad9507e2-2019-09-04T040000.000Z'),
    'rs75354240': ('UNRESOLVED', '-', '-', 'clingen:assertion_e16b727e-c4c6-4d1d-8e66-8acab2b605fa-2019-08-28T040000.000Z'),
    'rs104893894': ('UNRESOLVED', '-', '-', 'clingen:assertion_6bab0c36-592e-439c-bedf-4ec095fd47e8-2021-06-22T164843.040Z'),
    'rs28940289': ('UNRESOLVED', '-', '-', '-'),
    'rs61748478': ('UNRESOLVED', '-', '-', '-'),
    'rs61748485': ('UNRESOLVED', '-', '-', '-'),
    'rs363811': ('AD', '-', '-', 'clingen:assertion_d3fc0bea-4d6e-449e-885c-b204e6a0b2bf-2025-12-19T170000.000Z;states:clingen:assertion_d3fc0bea-4d6e-449e-885c-b204e6a0b2bf-2025-12-19T170000.000Z=AD'),
    'rs28730670': ('AD', '-', '-', 'clingen:assertion_c37954fd-7d7c-4ca9-9cd0-7681c1edf8d3-2022-04-19T150547.546Z;states:clingen:assertion_c37954fd-7d7c-4ca9-9cd0-7681c1edf8d3-2022-04-19T150547.546Z=AD'),
    'rs60449251': ('AD', '-', '-', 'clingen:assertion_1da6d658-360e-4097-95a9-0b6838638e31-2024-01-10T170000.000Z;states:clingen:assertion_1da6d658-360e-4097-95a9-0b6838638e31-2024-01-10T170000.000Z=AD'),
    'rs61622935': ('AD', '-', '-', 'clingen:assertion_1da6d658-360e-4097-95a9-0b6838638e31-2024-01-10T170000.000Z;states:clingen:assertion_1da6d658-360e-4097-95a9-0b6838638e31-2024-01-10T170000.000Z=AD'),
    'rs28942080': ('UNRESOLVED', '-', '-', 'clingen:assertion_81788cfe-7520-4821-b80b-3ee0b2018909-2021-02-24T170000.000Z'),
    'rs80356655': ('UNRESOLVED', '-', '-', 'clingen:assertion_8a4a40fe-471c-4e9a-a28b-7db3a21cffa6-2026-06-02T160000.000Z'),
}


def check_v070s2_health_tables(tables):
    """The T1, T2, T3 and T5 records of each S2 carrier row equal its matrix entry, and the pair outcome is computed."""
    errors = []
    t1 = {r["rsID"]: r for r in tables["T1"]}
    t5 = {r["rsID"]: split_ids(r["pack file index id"]) for r in tables["T5"]}
    for rs, (label, cell, outcome, matched, status, stars, model, decision, code, rcv) in V070S2_MATRIX.items():
        base = t1[rs]
        if (base["label used in report"], base["decision"], base["reason code"]) != (label, decision, code):
            errors.append("t1-differs: %s %r" % (rs, (base["label used in report"], base["decision"], base["reason code"])))
        t2 = [r for r in tables["T2"] if r["rsID"] == rs]
        if len(t2) != 1:
            errors.append("t2-count: %s %d" % (rs, len(t2)))
        else:
            got = tuple(t2[0][c] for c in ("pair condition", "considered records", "pair outcome", "matched record ids",
                                           "matched review status", "stars"))
            if got != (label, cell, outcome, matched, status, stars):
                errors.append("t2-differs: %s %r" % (rs, got))
            errors += ["t2-computed: %s" % e for e in check_pair_row(t2[0], base["result type"],
                                                                       base["effect allele (fwd, GRCh37)"])]
        t3 = [r for r in tables["T3"] if r["rsID"] == rs]
        got = [tuple(r[c] for c in ("model", "one-copy meaning", "two-copy meaning", "inheritance sources (typed ids)"))
               for r in t3]
        if got != [V070S2_T3[rs]] or V070S2_T3[rs][0] != model:
            errors.append("t3-differs: %s %r" % (rs, got))
        want_code = {"UNRESOLVED": ("inheritance-unresolved",), "AD": ("inheritance-out-of-scope",),
                     "AR": ("-", "owner-declined")}[model]
        if base["reason code"] not in want_code:
            errors.append("code-differs-from-model: %s %s %s" % (rs, model, base["reason code"]))
        cited = [i for i in split_ids(base["sources (typed ids)"]) if i.startswith("clinvar:rcv:")]
        want = ["clinvar:rcv:" + rcv] if rcv else []
        if cited != want or not set(want) <= set(t5.get(rs, ())):
            errors.append("record-differs: %s cites %r, matched %r" % (rs, cited, want))
    for rs, (stated, unsupported) in V070S2_RATIONALE_FACTS.items():
        if stated not in t1[rs]["rationale"] or unsupported in t1[rs]["rationale"]:
            errors.append("rationale-fact-differs: %s" % rs)
    added = sum(1 for r in tables["T3"] if r["rsID"] in V070S2_CARRIER_RSIDS)
    if added != len(V070S2_MATRIX):
        errors.append("t3-addition-count: %d, the matrix gives %d" % (added, len(V070S2_MATRIX)))
    return _result(errors, len(V070S2_MATRIX))


@v070s2_gate("V070S2.health_tables")
def _v070s2_health_tables_gate():
    tables = _v070s2_tables()
    _clean(check_v070s2_health_tables(tables), "the carrier records against the label matrix")
    cases = (("T1", "rs61748485", {"label used in report": "not provided"}, "t1-differs: rs61748485"),
             ("T1", "rs74602141", {"reason code": "evidence-not-in-pack"}, "t1-differs: rs74602141"),
             ("T2", "rs28942080", {"pair outcome": "excluded:no-allele-condition-match"}, "t2-differs: rs28942080"),
             ("T2", "rs80356655", {"stars": "3"}, "t2-differs: rs80356655"),
             ("T3", "rs363811", {"model": "AR"}, "t3-differs: rs363811"),
             ("T3", "rs28730670", {"model": "UNRESOLVED"}, "t3-differs: rs28730670"))
    for table, rs, cells, code in cases:
        _has(check_v070s2_health_tables(_v070s2_edit(tables, table, "rsID", rs, **cells)), code, rs)
    _has(check_v070s2_health_tables(_v070s2_without(tables, "T3", "rsID", "rs61622935")), "t3-addition-count", "a T3 row")
    src = next(r for r in tables["T1"] if r["rsID"] == "rs80356655")["sources (typed ids)"]
    shared = _v070s2_edit(tables, "T1", "rsID", "rs80356655",
                          **{"sources (typed ids)": src.replace("RCV000020167", "RCV006978316")})
    _has(check_v070s2_health_tables(shared), "record-differs: rs80356655", "the shared record as the matched one")
    for rs, (stated, unsupported) in V070S2_RATIONALE_FACTS.items():
        why = next(r for r in tables["T1"] if r["rsID"] == rs)["rationale"]
        for bad, what in ((why.replace(stated, ""), "the statement removed"), (why + "; " + unsupported, "both stated")):
            _has(check_v070s2_health_tables(_v070s2_edit(tables, "T1", "rsID", rs, rationale=bad)),
                 "rationale-fact-differs: " + rs, what)
    return True


# ---- the three approved carriers (owner approvals A3, A4, A5 of 2026-12-31) and their partition (owner decision D3) ----
V070S2_STAGED_REL = "data/targets.release-v070.json"
V070S2_PRIOR_CARRIER_BOUND = 8  # owner decision D-1 of v0.5.0; D5 adds exactly the number of approved carriers
V070S2_CARRIER_BOUND_MAX = 11
V070S2_EXPERT = "reviewed by expert panel"
V070S2_APPROVED = {  # from the approval record; never derived from the staged file
    "rs1801152": {"entry": "A3", "gene": "PAH", "condition": "Phenylketonuria", "effect": "T", "ref": "G",
                  "chromosome": "12", "position": 103234251, "record": "clinvar:rcv:RCV002509877",
                  "accession": "NC_000012.11", "alts": ("A", "C", "T"), "chapter": "C-PAH",
                  "genereviews": "genereviews:NBK1504"},
    "rs80338737": {"entry": "A4", "gene": "GATM", "condition": "Arginine:glycine amidinotransferase deficiency",
                   "effect": "T", "ref": "C", "chromosome": "15", "position": 45661562,
                   "record": "clinvar:rcv:RCV000007725", "accession": "NC_000015.9", "alts": ("A", "T"),
                   "chapter": "C-GATM", "genereviews": "genereviews:NBK3794"},
    "rs62653012": {"entry": "A5", "gene": "RPE65", "condition": "RPE65-related recessive retinopathy", "effect": "C",
                   "ref": "T", "chromosome": "1", "position": 68903895, "record": "clinvar:rcv:RCV003764785",
                   "accession": "NC_000001.10", "alts": ("C",), "chapter": "C-RPE65",
                   "genereviews": "genereviews:NBK549574"},
}
V070S2_APPROVED_RSIDS = tuple(V070S2_APPROVED)
_V070S2_APPROVAL_RE = re.compile(
    r'^- \*\*S2 approval (A[0-9]+) \(v0\.7\.0\)\.\*\* (rs[0-9]+); ([A-Z0-9]+); "([^"]+)"; (\w+) / (\w+); ([ACGT]); '
    r'GRCh37 ([0-9]+):([0-9]+) ([ACGT])>([ACGT]); (clinvar:rcv:RCV[0-9]{9}) \(P, ([0-4])\*\); (approve|decline)\.$')
_V070S2_CHAPTER_RE = re.compile(
    r'^- \*\*S2 chapter (C-[A-Z0-9]+) \(v0\.7\.0\)\.\*\* Entry (rs[0-9]+); (genereviews:NBK[0-9]+); capture sha256 '
    r'[0-9a-f]+; model (\w+); one copy: carrier; (two copies: [^;]+); answers 1 (yes|no), 2 (yes|no), 3 (yes|no); ')


def _v070s2_no_repeated_keys(pairs):
    keys = [k for k, _v in pairs]
    _require("the staged file repeats no JSON key: %r" % sorted({k for k in keys if keys.count(k) > 1}),
             len(keys) == len(set(keys)))
    return dict(pairs)


def _v070s2_staged():
    """The staged carrier file; an empty staged object when there is none, which every check refuses."""
    path = os.path.join(ROOT, *V070S2_STAGED_REL.split("/"))
    if not os.path.exists(path):
        return {"variants": [], "evidence": [], "build_inputs": {}}
    with open(path, encoding="utf-8") as fh:
        return json.load(fh, object_pairs_hook=_v070s2_no_repeated_keys)


@contextlib.contextmanager
def v070s2_carrier_bound(bound):
    """CARRIER_BOUND as `bound` inside the block: the historical boundary cases of the earlier bound."""
    saved = globals()["CARRIER_BOUND"]
    globals()["CARRIER_BOUND"] = bound
    try:
        yield
    finally:
        globals()["CARRIER_BOUND"] = saved


def check_v070s2_approvals(loop_text, tables, staged):
    """One approval line per proposed entry, equal to the record, the tables and the staged entry; staged exactly when
    the line says approve and every chapter answer is yes."""
    errors, lines, chapters = [], {}, {}
    for line in loop_text.split("\n"):
        if line.startswith("- **S2 approval "):
            m = _V070S2_APPROVAL_RE.match(line)
            if m is None:
                errors.append("approval-line-malformed: %r" % line[:60])
            else:
                lines.setdefault(m.group(2), []).append(m.groups())
        elif line.startswith("- **S2 chapter C-"):
            m = _V070S2_CHAPTER_RE.match(line)
            if m is None:
                errors.append("chapter-line-malformed: %r" % line[:60])
            else:
                chapters.setdefault(m.group(2), []).append(m.groups())
    errors += ["approval-unknown: %s" % rs for rs in sorted(set(lines) - set(V070S2_APPROVED))]
    errors += ["chapter-unknown: %s" % rs for rs in sorted(set(chapters) - set(V070S2_APPROVED))]
    t1 = {r["rsID"]: r for r in tables["T1"]}
    variants = {v.get("rsid"): v for v in staged["variants"]}
    wanted = []
    for rs, a in V070S2_APPROVED.items():
        found, chapter = lines.get(rs, []), chapters.get(rs, [])
        if len(found) != 1 or len(chapter) != 1:
            errors.append("approval-count: %s %d approval, %d chapter" % (rs, len(found), len(chapter)))
            continue
        (entry, _rs, gene, condition, result_type, category, effect, chrom, position, ref, alt, record, stars,
         answer), = found
        (chapter_id, _rs2, review, model, two, *answers), = chapter
        got = (entry, gene, condition, result_type, category, effect, chrom, int(position), ref, alt, record, stars)
        want = (a["entry"], a["gene"], a["condition"], "carrier_status", "carrier", a["effect"], a["chromosome"],
                a["position"], a["ref"], a["effect"], a["record"], "3")
        if got != want:
            errors.append("approval-differs: %s %r" % (rs, got))
        if (chapter_id, review) != (a["chapter"], a["genereviews"]):
            errors.append("chapter-differs: %s %s %s" % (rs, chapter_id, review))
        row = t1[rs]
        got = (row["gene"], row["label used in report"], row["result type"], row["category"],
               row["effect allele (fwd, GRCh37)"], row["chrom (GRCh37)"], v070s2_site(row["rationale"]))
        if got != (gene, condition, result_type, category, effect, chrom,
                   (a["accession"], int(position), ref, a["alts"])):
            errors.append("approval-t1-differs: %s %r" % (rs, got))
        t2 = [(r["pair allele (fwd GRCh37)"], r["pair condition"], r["matched significance"], r["stars"])
              for r in tables["T2"] if r["rsID"] == rs]
        if t2 != [(effect, condition, "P", stars)]:
            errors.append("approval-t2-differs: %s %r" % (rs, t2))
        t3 = [(r["model"], r["two-copy meaning"], review in split_ids(r["inheritance sources (typed ids)"]))
              for r in tables["T3"] if r["rsID"] == rs]
        if t3 != [(model, two, True)] or model != "AR":
            errors.append("approval-t3-differs: %s %r" % (rs, t3))
        v = variants.get(rs)
        if v is not None and (v.get("gene"), v.get("condition"), v.get("effect_allele")) != (gene, condition, effect):
            errors.append("approval-staged-differs: %s" % rs)
        if answer == "approve" and answers == ["yes", "yes", "yes"]:
            wanted.append(rs)
    errors += ["staged-without-approval: %s" % rs for rs in sorted(set(variants) - set(wanted))]
    errors += ["approved-not-staged: %s" % rs for rs in wanted if rs not in variants]
    return _result(errors, len(V070S2_APPROVED))


def check_v070s2_bounds(t1_rows):
    """Every included row, the staged ones counted: the carrier bound is the earlier bound plus the approvals, and no
    gene has a second included carrier marker (owner decisions D5 and D6)."""
    errors = []
    if CARRIER_BOUND != V070S2_PRIOR_CARRIER_BOUND + len(V070S2_APPROVED) or CARRIER_BOUND > V070S2_CARRIER_BOUND_MAX:
        errors.append("bound-differs: %d" % CARRIER_BOUND)
    errors += check_1bb_included_count_within_goal(t1_rows)
    genes = [r["gene"] for r in _live(t1_rows, "included") if r["category"] == "carrier"]
    errors += ["second-carrier-marker: %s" % g for g in sorted(set(genes)) if genes.count(g) > 1]
    return _result(errors, len(genes))


def check_v070s2_staged_join(tables, staged):
    """C1: variants, evidence and build inputs joined by the approved set, exactly one of each, against the approval
    and T1, T2 and T5."""
    errors = []
    if tuple(staged) != ("note", "variants", "evidence", "build_inputs", "provenance"):
        errors.append("staged-keys: %r" % (tuple(staged),))
    ids = {"variants": [v.get("rsid") for v in staged["variants"]],
           "evidence": [e.get("rsid") for e in staged["evidence"]], "build_inputs": list(staged["build_inputs"])}
    for part, got in ids.items():
        errors += ["join-%s: %s has %d" % (part, rs, got.count(rs)) for rs in V070S2_APPROVED_RSIDS if got.count(rs) != 1]
        errors += ["join-%s: %s is not approved" % (part, rs) for rs in sorted(set(got) - set(V070S2_APPROVED_RSIDS))]
    if errors:
        return _result(errors, 0)
    t1 = {r["rsID"]: r for r in tables["T1"]}
    t5 = {r["rsID"]: split_ids(r["pack file index id"]) for r in tables["T5"]}
    for rs, a in V070S2_APPROVED.items():
        variant = next(v for v in staged["variants"] if v["rsid"] == rs)
        ev = next(e for e in staged["evidence"] if e["rsid"] == rs)
        b, row = staged["build_inputs"][rs], t1[rs]
        t2 = [r for r in tables["T2"] if r["rsID"] == rs]
        want = {"rsid": rs, "gene": a["gene"], "condition": a["condition"], "category": "carrier",
                "result_type": "carrier_status", "effect_allele": a["effect"], "assayability": "snp",
                "strand": "forward"}
        if variant != want:
            errors.append("variant-differs: %s" % rs)
        got = (b.get("accession"), b.get("chromosome"), b.get("position"), b.get("reference_allele"),
               tuple(b.get("alternate_alleles") or ()))
        if got != (a["accession"], a["chromosome"], a["position"], a["ref"], a["alts"]) or a["effect"] not in got[4]:
            errors.append("build-input-differs: %s %r" % (rs, got))
        if v070s2_site(row["rationale"]) != (got[0], got[2], got[3], got[4]) or row["chrom (GRCh37)"] != got[1]:
            errors.append("build-input-t1-differs: %s" % rs)
        if len(t2) != 1 or a["record"] not in split_ids(row["sources (typed ids)"]) or a["record"] not in t5.get(rs, ()):
            errors.append("evidence-record-unattributed: %s" % rs)
            continue
        got = (ev.get("condition"), ev.get("clinvar_record"), known_significance_group(ev.get("significance")),
               ev.get("review_status"), ev.get("review_stars"))
        if got != (a["condition"], a["record"], "P", V070S2_EXPERT, 3):
            errors.append("evidence-differs: %s %r" % (rs, got))
        if got[:1] != (row["label used in report"],) or got[0] != t2[0]["pair condition"] or (
                got[2], got[3], str(got[4])) != (t2[0]["matched significance"], t2[0]["matched review status"],
                                                 t2[0]["stars"]):
            errors.append("evidence-record-differs: %s %r" % (rs, got))
        note = "; multi-allelic site (dbSNP alternates %s): criteria 1 and 4 are read for the reference/effect pair (D8)" % (
            ", ".join(a["alts"]))
        if row["limitations"].endswith(note) != (len(a["alts"]) > 1) or (len(a["alts"]) == 1 and "(D8)" in row["limitations"]):
            errors.append("multi-allelic-note: %s" % rs)
    return _result(errors, len(V070S2_APPROVED))


def v070s2_rd86_list():
    """The closed list of ancestry-informative rsIDs of RD-86."""
    with open(os.path.join(ROOT, "docs", "report-content.md"), encoding="utf-8") as fh:
        text = " ".join(fh.read().split())
    lists = re.findall(r"The closed list is: ((?:rs[0-9]+(?:, )?)+)\.", text)
    _require("RD-86 has one closed list", len(lists) == 1)
    return tuple(lists[0].split(", "))


def check_v070s2_carrier_rationale(tables, staged, listed):
    """C2: the criteria 4, 7 and 8 record of each approved carrier. A lookup miss is no frequency figure; a candidate
    in the ancestry list or recorded as ancestry-informative is not included."""
    errors, t1 = [], {r["rsID"]: r for r in tables["T1"]}
    for rs, a in V070S2_APPROVED.items():
        row, why = t1[rs], t1[rs]["rationale"]
        phrases = ("criterion 4: the %s/%s reference and effect pair is non-palindromic" % (a["ref"], a["effect"]),
                   "criterion 7: carrier status only", "two copies are never worded as affected",
                   "criterion 8: the gnomAD v2.1.1 lookup of the variant answers Variant not found",
                   "which is no frequency figure and not a zero",
                   "no captured structured record shows the variant to be ancestry-informative",
                   "it is not in the list of RD-86 and it is not flagged", "assayability stays unknown-provisional")
        errors += ["rationale-lacks: %s %r" % (rs, p) for p in phrases if p not in why]
        if {a["ref"], a["effect"]} in ({"A", "T"}, {"C", "G"}):
            errors.append("palindromic: %s" % rs)
        if rs in listed and row["decision"] == "included":
            errors.append("ancestry-listed-but-included: %s" % rs)
        if row["assayability_status"] != "unknown-provisional":
            errors.append("assayability-differs: %s" % rs)
        b = staged["build_inputs"].get(rs, {})
        for key in ("gnomad_af", "gnomad_frequency", "gnomad_variant"):
            if key not in b or b[key] is not None:
                errors.append("frequency-from-a-miss: %s %s %r" % (rs, key, b.get(key)))
    return _result(errors, len(V070S2_APPROVED))


@v070s2_gate("V070S2.approvals")
def _v070s2_approvals_gate():
    text, tables, staged = _v070s2_loop_spec(), _v070s2_tables(), _v070s2_staged()
    _clean(check_v070s2_approvals(text, tables, staged), "the approvals against the record and the staged file")
    line = next(l for l in text.split("\n") if l.startswith("- **S2 approval A3 "))
    chapter = next(l for l in text.split("\n") if l.startswith("- **S2 chapter C-PAH "))
    cases = ((text.replace(line + "\n", ""), "approval-count: rs1801152", "a missing line"),
             (text.replace(line, line + "\n" + line), "approval-count: rs1801152", "a duplicate line"),
             (text.replace(line, line + "\n" + line.replace("rs1801152", "rs1800562")), "approval-unknown: rs1800562",
              "a stale line"),
             (text.replace(line, line.replace("; T; GRCh37", "; A; GRCh37")), "approval-differs: rs1801152",
              "a wrong effect allele"),
             (text.replace(line, line.replace("12:103234251", "12:103234252")), "approval-differs: rs1801152",
              "a wrong placement"),
             (text.replace(line, line.replace("RCV002509877", "RCV002509878")), "approval-differs: rs1801152",
              "a wrong record"),
             (text.replace(line, line.replace("; approve.", "; decline.")), "staged-without-approval: rs1801152",
              "a declined entry that stays staged"),
             (text.replace(chapter, chapter.replace("2 yes", "2 no")), "staged-without-approval: rs1801152",
              "a chapter answer no with the entry kept"))
    for edited, code, what in cases:
        _require("the refusal case edits the record: %s" % what, edited != text)
        _has(check_v070s2_approvals(edited, tables, staged), code, what)
    without = dict(staged, variants=[v for v in staged["variants"] if v["rsid"] != "rs1801152"])
    _has(check_v070s2_approvals(text, tables, without), "approved-not-staged: rs1801152", "an approved entry not staged")
    for table, cells, code in (("T1", {"effect allele (fwd, GRCh37)": "A"}, "approval-t1-differs: rs80338737"),
                               ("T2", {"stars": "2"}, "approval-t2-differs: rs80338737"),
                               ("T3", {"model": "AD"}, "approval-t3-differs: rs80338737")):
        _has(check_v070s2_approvals(text, _v070s2_edit(tables, table, "rsID", "rs80338737", **cells), staged), code,
             table)
    return True


@v070s2_gate("V070S2.bounds")
def _v070s2_bounds_gate():
    rows = _v070s2_tables()["T1"]
    _clean(check_v070s2_bounds(rows), "the included rows with the staged ones")
    _require("eleven carriers are included, eight shipped and three staged", CARRIER_BOUND == 11 and len(
        [r for r in _live(rows, "included") if r["category"] == "carrier"]) == 11)
    for bound in (10, 12):
        with v070s2_carrier_bound(bound):
            _has(check_v070s2_bounds(rows), "bound-differs: %d" % bound, "a bound of %d" % bound)
    _require("the bound is restored", CARRIER_BOUND == 11)
    _has(check_v070s2_bounds(rows + [_t1(rsid="rs9400012", cat="carrier", rt="carrier_status", dec="included")]),
         "carrier has 12 included rows, bound is 11", "a twelfth carrier")
    second = [dict(r, decision="included") if r["rsID"] == "rs1799970" else r for r in rows]
    _has(check_v070s2_bounds(second), "second-carrier-marker: PAH", "a second PAH marker")
    return True


@v070s2_gate("V070S2.staged_join")
def _v070s2_staged_join_gate():
    tables, staged = _v070s2_tables(), _v070s2_staged()
    _clean(check_v070s2_staged_join(tables, staged), "the staged file joined to the approvals and the tables")
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    build_panel = importlib.import_module("build_panel")
    # pin move v0.7.0 S3: the merge runs on the pre-merge base
    targets, evidence_file = build_panel.merge_staged_fast_track(v070s3_prior_targets(), v070s3_prior_evidence(),
                                                                 staged)
    t = {name: {r["rsID"]: r for r in tables[name]} for name in ("T1", "T2", "T5")}
    _clean(check_evidence_file(evidence_file, targets, t["T1"], t["T2"], t["T5"]), "the merged evidence file")
    rs = "rs80338737"

    def edit(part, **kw):
        out = copy.deepcopy(staged)
        item = out[part][rs] if part == "build_inputs" else next(x for x in out[part] if x["rsid"] == rs)
        item.update(kw)
        return out
    for edited, code in (
            (edit("build_inputs", position=45661563), "build-input-differs: rs80338737"),
            (edit("build_inputs", accession="NC_000015.10"), "build-input-differs: rs80338737"),
            (edit("build_inputs", chromosome="5"), "build-input-differs: rs80338737"),
            (edit("build_inputs", reference_allele="G"), "build-input-differs: rs80338737"),
            (edit("build_inputs", alternate_alleles=["A"]), "build-input-differs: rs80338737"),
            (edit("evidence", review_status="practice guideline"), "evidence-differs: rs80338737"),
            (edit("evidence", review_stars=4), "evidence-differs: rs80338737"),
            (edit("evidence", significance="Uncertain significance"), "evidence-differs: rs80338737"),
            (edit("evidence", clinvar_record="clinvar:rcv:RCV000000001"), "evidence-differs: rs80338737"),
            (edit("evidence", condition="Phenylketonuria"), "evidence-differs: rs80338737"),
            (edit("variants", strand="reverse"), "variant-differs: rs80338737"),
            (dict(staged, evidence=staged["evidence"] + [staged["evidence"][0]]), "join-evidence: rs1801152 has 2"),
            (dict(staged, build_inputs={k: v for k, v in staged["build_inputs"].items() if k != rs}),
             "join-build_inputs: rs80338737 has 0"),
            (dict(staged, variants=staged["variants"][1:]), "join-variants: rs1801152 has 0")):
        _has(check_v070s2_staged_join(tables, edited), code, code)
    why = next(r for r in tables["T1"] if r["rsID"] == "rs1801152")["rationale"]
    _require("the refusal case edits the named GRCh37 placement", why.count("NC_000012.11 12:103234251") == 1)
    _has(check_v070s2_staged_join(_v070s2_edit(tables, "T1", "rsID", "rs1801152", rationale=why.replace(
        "NC_000012.11 12:103234251", "NC_000012.11 13:103234251")), staged),
         "build-input-t1-differs: rs1801152", "a T1 rationale chromosome that differs from the accession")
    stars = _v070s2_edit(tables, "T2", "rsID", rs, stars="2")
    _has(check_v070s2_staged_join(stars, staged), "evidence-record-differs: " + rs, "T2 stars that differ")
    src = next(r for r in tables["T5"] if r["rsID"] == rs)["pack file index id"]
    unindexed = _v070s2_edit(tables, "T5", "rsID", rs,
                             **{"pack file index id": src.replace("clinvar:rcv:RCV000007725", "clinvar:rcv:RCV000000001")})
    _has(check_v070s2_staged_join(unindexed, staged), "evidence-record-unattributed: " + rs, "a record not in T5")
    try:
        _v070s2_no_repeated_keys([("rs1", 1), ("rs1", 2)])
    except AssertionError:
        return True
    raise AssertionError("a repeated JSON key was accepted")


@v070s2_gate("V070S2.carrier_rationale")
def _v070s2_carrier_rationale_gate():
    tables, staged, listed = _v070s2_tables(), _v070s2_staged(), v070s2_rd86_list()
    _clean(check_v070s2_carrier_rationale(tables, staged, listed), "the criteria record of the three carriers")
    rs = "rs62653012"
    why = next(r for r in tables["T1"] if r["rsID"] == rs)["rationale"]
    for phrase, what in (("criterion 4: the T/C", "criterion 4"), ("criterion 7: carrier status only", "criterion 7"),
                         ("which is no frequency figure and not a zero", "criterion 8"),
                         ("no captured structured record shows the variant to be ancestry-informative", "ancestry")):
        _require("the refusal case edits the rationale: " + what, why.count(phrase) == 1)
        edited = _v070s2_edit(tables, "T1", "rsID", rs, rationale=why.replace(phrase, ""))
        _has(check_v070s2_carrier_rationale(edited, staged, listed), "rationale-lacks: " + rs, what)
    zero = copy.deepcopy(staged)
    zero["build_inputs"][rs]["gnomad_af"] = 0.0
    _has(check_v070s2_carrier_rationale(tables, zero, listed), "frequency-from-a-miss: %s gnomad_af" % rs,
         "a zero for a lookup miss")
    _has(check_v070s2_carrier_rationale(tables, staged, listed + (rs,)), "ancestry-listed-but-included: " + rs,
         "an ancestry-listed candidate")
    other = _v070s2_edit(tables, "T1", "rsID", rs, assayability_status="assayed")
    _has(check_v070s2_carrier_rationale(other, staged, listed), "assayability-differs: " + rs, "assayability")
    return True

# The safety text of the three included carriers, cell by cell (owner decisions 1 and 2 of the S2 code reviews)
# pin move v0.7.0 S3 (NQ3): the last statement names the caution that the report now attaches
_V070S2_LIMITS = ("array presence not verified; one of many %s variants, so a result without it does not exclude carrier "
                  "status; a detected copy is an array call that should be confirmed by a clinical-grade test; the "
                  "report attaches the `array_confirm` caveat to a detected copy, because no gnomAD frequency is held")
_V070S2_D8 = ("; multi-allelic site (dbSNP alternates %s): criteria 1 and 4 are read for the reference/effect pair "
              "(D8)")
_V070S2_WHY = ("strand: non-palindromic %(shown)s (dbSNP %(site)s); S0 carrier-batch finder row (r221 survey Part B): "
               "ClinVar VCV %(vid)s, Pathogenic, reviewed by expert panel, %(submitters)s, label %(label)s from its "
               "condition list; v0.7.0 S2 (owner approval %(entry)s, 2026-12-31): ClinVar %(rcv)s, Pathogenic, "
               "reviewed by expert panel (VariationID %(vid)s); AR from GeneReviews %(nbk)s, confirmed by the owner "
               "from its Mode of Inheritance section, with a ClinGen gene-disease record; criterion 4: the %(pair)s "
               "reference and effect pair is non-palindromic; criterion 7: carrier status only, one copy is not the "
               "condition, two copies are never worded as affected, and no diagnosis, risk figure or recommendation "
               "follows; criterion 8: the gnomAD v2.1.1 lookup of the variant answers Variant not found, which is no "
               "frequency figure and not a zero; no captured structured record shows the variant to be "
               "ancestry-informative, it is not in the list of RD-86 and it is not flagged; assayability stays "
               "unknown-provisional")
V070S2_CARRIER_TEXT = {
    "rs1801152": {
        "direction/meaning": "one copy: carrier; two copies: phenylketonuria",
        "rationale": _V070S2_WHY % {
            "shown": "G/T", "site": "NC_000012.11 12:103234251 G>A,C,T", "vid": "1810390",
            "submitters": "1 submitters", "label": "'Phenylketonuria'", "entry": "A3", "rcv": "RCV002509877",
            "nbk": "NBK1504", "pair": "G/T"},
        "limitations": _V070S2_LIMITS % "PAH" + _V070S2_D8 % "A, C, T"},
    "rs80338737": {
        "direction/meaning": "one copy: carrier; two copies: arginine:glycine amidinotransferase deficiency",
        "rationale": _V070S2_WHY % {
            "shown": "C/T", "site": "NC_000015.9 15:45661562 C>A,T", "vid": "7302", "submitters": "4 submitters",
            "label": "'Arginine:glycine amidinotransferase deficiency'", "entry": "A4", "rcv": "RCV000007725",
            "nbk": "NBK3794", "pair": "C/T"},
        "limitations": _V070S2_LIMITS % "GATM" + _V070S2_D8 % "A, T"},
    "rs62653012": {
        "direction/meaning": "one copy: carrier; two copies: RPE65-related recessive retinopathy",
        "rationale": _V070S2_WHY % {
            "shown": "T/C", "site": "NC_000001.10 1:68903895 T>C", "vid": "98826", "submitters": "2 submitters",
            "label": "'not provided'", "entry": "A5", "rcv": "RCV003764785", "nbk": "NBK549574", "pair": "T/C"},
        "limitations": _V070S2_LIMITS % "RPE65"},
}
V070S2_CAUTION = "the `rare_ppv` caveat is not attached while the gnomAD frequency is null, and S3 attaches it"
V070S3_CAUTION_NOTE = ("the report attaches the `array_confirm` caveat to a detected copy, because no gnomAD frequency is "
                       "held")


def check_v070s2_carrier_text(tables):
    """The direction or carrier marking, the classification and criteria record, and the limits of a result of each
    included carrier, each as a whole cell: an added, removed or reversed statement is refused."""
    errors, t1 = [], {r["rsID"]: r for r in tables["T1"]}
    for rs, cells in V070S2_CARRIER_TEXT.items():
        errors += ["carrier-text-differs: %s %s" % (rs, c) for c, want in cells.items() if t1[rs][c] != want]
    return _result(errors, len(V070S2_CARRIER_TEXT))


@v070s2_gate("V070S2.carrier_text")
def _v070s2_carrier_text_gate():
    tables = _v070s2_tables()
    _clean(check_v070s2_carrier_text(tables), "the safety text of the three carriers")
    for rs, cell, old, new in (
            ("rs1801152", "limitations", "should be confirmed by", "needs no confirmation by"),
            ("rs80338737", "limitations", "does not exclude carrier status", "excludes carrier status"),
            ("rs1801152", "rationale", "or recommendation follows", "or recommendation follows, seek treatment"),
            ("rs1801152", "rationale", "ClinVar RCV002509877, Pathogenic", "ClinVar RCV002509877, Uncertain significance"),
            ("rs62653012", "limitations", "is an array call", "is a rare-allele array call"),
            ("rs62653012", "rationale", "unknown-provisional", "unknown-provisional; a rare variant"),
            ("rs80338737", "direction/meaning", "one copy: carrier", "one copy: affected")):
        row = next(r for r in tables["T1"] if r["rsID"] == rs)
        _require("the refusal case edits the row: " + old, row[cell].count(old) == 1)
        _has(check_v070s2_carrier_text(_v070s2_edit(tables, "T1", "rsID", rs, **{cell: row[cell].replace(old, new)})),
             "carrier-text-differs: %s %s" % (rs, cell), new)
    return True


def check_v070s2_rare_caution(tables, staged, loop_text):
    """A null frequency gives the rarity `unknown`, so no detected copy of a staged carrier gets `rare_ppv`. The S2 run
    record keeps the sentence that handed this to S3; since v0.7.0 S3 each limitations cell names the caveat instead."""
    errors, t1 = [], {r["rsID"]: r for r in tables["T1"]}
    for rs in V070S2_APPROVED_RSIDS:
        if staged["build_inputs"].get(rs, {}).get("gnomad_af", 0) is not None:
            errors.append("caution-frequency-held: %s" % rs)
        if V070S3_CAUTION_NOTE not in t1[rs]["limitations"]:
            errors.append("caution-not-recorded: %s" % rs)
    record = [l for l in loop_text.split("\n") if l.startswith("- **S2 run record (v0.7.0")]
    if len(record) != 1 or V070S2_CAUTION not in record[0]:
        errors.append("caution-not-handed-over")
    return _result(errors, len(V070S2_APPROVED))


@v070s2_gate("V070S2.rare_caution_handoff")
def _v070s2_rare_caution_gate():
    tables, staged, text = _v070s2_tables(), _v070s2_staged(), _v070s2_loop_spec()
    _clean(check_v070s2_rare_caution(tables, staged, text), "the missing rare-call caution, recorded and handed to S3")
    for rs in V070S2_APPROVED_RSIDS:
        limits = next(r for r in tables["T1"] if r["rsID"] == rs)["limitations"]
        edited = _v070s2_edit(tables, "T1", "rsID", rs, limitations=limits.replace(V070S3_CAUTION_NOTE, ""))
        _has(check_v070s2_rare_caution(edited, staged, text), "caution-not-recorded: " + rs, rs)
    _has(check_v070s2_rare_caution(tables, staged, text.replace(V070S2_CAUTION, "")), "caution-not-handed-over",
         "the run record without it")
    held = copy.deepcopy(staged)
    held["build_inputs"]["rs1801152"]["gnomad_af"] = 0.001
    _has(check_v070s2_rare_caution(tables, held, text), "caution-frequency-held: rs1801152", "a frequency held")
    panel = read_panel()
    for rs in V070S2_APPROVED_RSIDS:
        chromosome, position, reference, effect = V070S3_CARRIERS[rs][2:6]
        finding = v070s3_finding(v070s3_built_finding(panel, [(rs, chromosome, position, reference + effect)])[0], rs)
        _require("%s: the detected copy carries the caveat that the cell names" % rs,
                 V070S3_CONFIRM in finding["caveats"])
    return True


V070S2_WORDS = {1: "one", 2: "two", 3: "three", 4: "four", 9: "nine", 10: "ten", 13: "thirteen", 44: "44"}


def check_v070s2_record_text(text):
    """The v0.7.0 Limitations paragraph states the S2 outcomes of the roster, and the provenance block names the three
    S1 packs that S2 read."""
    errors = []
    limits = [p for p in (section_body(text, "Limitations") or "").split("\n\n") if p.startswith("For v0.7.0 ")]
    if len(limits) != 1:
        return _result(["v070-limitation-paragraphs: %d" % len(limits)], 0)
    para = " ".join(limits[0].split())
    codes = [v[4] for v in V070S2_ROSTER.values() if v[3] == "excluded"]
    phrases = ["%s as `%s`" % (V070S2_WORDS[codes.count(c)], c) for c in sorted(set(codes))]
    phrases += ["%s (%s)" % (rs, a["gene"]) for rs, a in V070S2_APPROVED.items()]
    phrases += ["None of the other %d rows is included" % len(codes), V070S2_STAGED_REL, "does not exclude carrier status",
                "which is not a zero", "non-GWAS replication route was not judged"]
    # pin move v0.7.0 S3: the three rows are merged, so the paragraph says so
    phrases.append("merged into the release panel from `%s`" % V070S2_STAGED_REL)
    errors += ["limitation-lacks: %r" % p for p in phrases if p not in para]
    if "until a later stage" in para:
        errors.append("limitation-says-not-yet-merged")
    if "DRAFT rsIDs" in para:
        errors.append("limitation-names-the-draft-pool")
    body = section_body(text, "Provenance block") or ""
    for digest in ("85fcd0e7ed75e0603e6871198287936dc56eacccee5b1470dbf5e6e005a05176",
                   "b34dfde933a31394eb8e0d3955126e2fe0465e3e465c50bdc5f75130a974d162",
                   V070S2_POPULATION["manifest sha256"]):
        if digest not in body:
            errors.append("provenance-lacks: %s" % digest[:8])
    return _result(errors, len(codes))


@v070s2_gate("V070S2.record_text")
def _v070s2_record_text_gate():
    text = read_doc()
    _clean(check_v070s2_record_text(text), "the v0.7.0 limitation paragraph and provenance")
    for old, new, code in (("thirteen as `no-independent-confirmation`", "twelve as `no-independent-confirmation`",
                            "limitation-lacks"),
                           ("rs80338737 (GATM)", "rs80338737", "limitation-lacks"),
                           ("b34dfde933a31394", "034dfde933a31394", "provenance-lacks: b34dfde9"),
                           ("For v0.7.0 ", "For v0.7.1 ", "v070-limitation-paragraphs: 0")):
        _require("the refusal case edits the record: " + old, old in text)
        _has(check_v070s2_record_text(text.replace(old, new)), code, old)
    return True


# =============================================================================
# v0.7.0 S3 (panel and report). C1: the closing clause of the medicine sentence (decision D-F03).
# =============================================================================
V070S3_GATES = []


def v070s3_gate(name):
    def register(fn):
        V070S3_GATES.append((name, fn))
        return fn
    return register


V070S3_CARRIER_RSIDS = ("rs1801152", "rs80338737", "rs62653012")
V070S3_NEW_CLAUSE = "and other medicines linked to this gene"
V070S3_OLD_CLAUSE = "and other medicines in the same guideline"
# Frozen on the tip before the clause changed: fixture -> sha256 of the report sections of the template report, the
# release panel without the three v0.7.0 carriers.
V070S3_CLAUSE_BASE = {
    "raw.fast-track.cftr.synthetic.txt":
        "55279412d8e70ad49ff5b984a8f6b8c41109e0bda53e7cc02cbce66a63447c7c",
    "raw.fast-track.states.synthetic.txt":
        "932beda7f2d8f44cfbabf4b89fdd6e06ce8517957c13485f5aea1af4eaaf01b5",
    "raw.fast-track.synthetic.txt":
        "59a4a25d01e3c799aa038e39e369808b23385048334d34999bb51f819096776b",
    "raw.pgx-staged.synthetic.txt":
        "9ecfd0ffa694e9ebf33285dabd90b5b5143db9ee7ef37dbae22dd6df8e27a16c",
    "raw.pgx.synthetic.txt":
        "62ea2032a4c0ed60eb253901dcfb4d2592285feb143e11eef3f9494a9444fd6f",
    "raw.release.synthetic.states.txt":
        "a7e2ce2d314f0273ff402f3e393ebbf3f2b05900a084d760eb2d4ae8bf680824",
    "raw.release.synthetic.txt":
        "cf2ea2f66d0109520f486e29e09547941947a51d746225b1839bbad52cadd768",
    "raw.sample.txt":
        "5234fca17dada3fb1a4c7d0737f352a7480817958ecebaa7b6852d51e02f1283",
    "raw.sex.txt":
        "c96d09ebc0f8db73cccb13afd18fa38fe71e4ef10a219d7e31447e16952d8018",
    "raw.v050.frames-female.synthetic.txt":
        "62ea2032a4c0ed60eb253901dcfb4d2592285feb143e11eef3f9494a9444fd6f",
    "raw.v050.frames-male.synthetic.txt":
        "62ea2032a4c0ed60eb253901dcfb4d2592285feb143e11eef3f9494a9444fd6f",
    "raw.v050.frames.synthetic.txt":
        "62ea2032a4c0ed60eb253901dcfb4d2592285feb143e11eef3f9494a9444fd6f",
    "raw.v050.release-hom.synthetic.txt":
        "cc3910ea9badfcfb7ebeafc25798dc2e13b6513e8b0b15f7b4a64fe62efd2a9a",
    "raw.v050.release-missing.synthetic.txt":
        "1f4b65318869a563bd0098fc43e23f264f46eb28711c3fa566aa89847d8cfe67",
    "raw.v050.release-named.synthetic.txt":
        "74306be4df63a80c6da329740e99feae3849e5054a698c2624bff3bc5b6ce394",
}


def v070s3_pre_merge_panel():
    """The release panel without the three carriers that v0.7.0 S3 merges; before the merge it is the panel itself."""
    v070s3_require_merged_identity()
    panel = read_panel()
    panel["variants"] = [v for v in panel["variants"] if v.get("rsid") not in V070S3_CARRIER_RSIDS]
    for source in panel["sources"]:
        if source["source"] == "dbSNP" and source["release"] == V070S3_DBSNP_AFTER:
            source["release"] = V070S3_DBSNP_BEFORE
    return panel


def v070s3_pre_merge_bytes(rel):
    """A release data file as it stood before the merge, for a gate that reproduces an earlier file pin."""
    obj = {"data/targets.release.json": v070s3_prior_targets,
           "data/targets.release-evidence.json": v070s3_prior_evidence,
           "data/targets.release-panel.json": v070s3_pre_merge_panel}[rel]()
    return _r255_dump(obj)


def v070s3_old_clause_digest(sections):
    return r256_digest(json.loads(json.dumps(sections).replace(V070S3_NEW_CLAUSE, V070S3_OLD_CLAUSE)))


@v070s3_gate("V070S3.clause_only")
def _v070s3_clause_only():
    """Section 8, C1: with the old clause put back for the new one, every report equals the one of before the change;
    another changed claim is caught."""
    panel = v070s3_pre_merge_panel()
    # the carrier fixture of the merge has no report of before
    _require("one base digest per earlier release fixture",
             sorted(V070S3_CLAUSE_BASE) == sorted(set(R256_RELEASE_PINS) - {V070S3_FIXTURE}))
    sample = None
    for fixture, want in sorted(V070S3_CLAUSE_BASE.items()):
        _doc, ir, _md, errors, notice = r256_build(fixture, panel)
        _require("%s validates: %r %r" % (fixture, errors, notice), errors == [] and notice == [])
        _require("%s differs from its report of before in more than the clause" % fixture,
                 v070s3_old_clause_digest(ir["sections"]) == want)
        sample = sample or (fixture, ir["sections"])
    fixture, sections = sample
    altered = copy.deepcopy(sections)
    altered[0]["claims"][0]["text"] += " "
    _require("another altered claim is caught", v070s3_old_clause_digest(altered) != V070S3_CLAUSE_BASE[fixture])
    return True


V070S3_FIXTURE = "raw.v070.carrier.synthetic.txt"
V070S3_SENTENCE_HEAD = "Mention this result to your doctor or pharmacist before starting "
# (four medicines, five or more), written literally
V070S3_STAR17_FOUR = V070S3_SENTENCE_HEAD + "citalopram, escitalopram, sertraline or voriconazole."
V070S3_STAR17_FIVE = (V070S3_SENTENCE_HEAD + "citalopram, clopidogrel, escitalopram, sertraline and other medicines "
                      "linked to this gene.")
V070S3_STAR2_EIGHT = (V070S3_SENTENCE_HEAD + "citalopram, clopidogrel, escitalopram, lansoprazole and other medicines "
                      "linked to this gene.")
V070S3_AMBIGUOUS_FOUR = ("citalopram", "clopidogrel", "escitalopram", "sertraline")
V070S3_AMBIGUOUS_FIVE = V070S3_AMBIGUOUS_FOUR + ("voriconazole",)
V070S3_U_FOUR = V070S3_SENTENCE_HEAD + "citalopram, clopidogrel, escitalopram or sertraline."
V070S3_U_FIVE = V070S3_STAR17_FIVE


@v070s3_gate("V070S3.overflow_sentences")
def _v070s3_overflow_sentences():
    """D-F03: the whole medicine sentence at four and at more than four medicines in PGF-01, PGF-02 and PGF-02u."""
    from unittest import mock
    r256_modules()
    prompts = importlib.import_module("prompts")
    doc = r256_build("raw.v050.release-named.synthetic.txt", v070s3_pre_merge_panel())[0]
    base = [f for f in doc["findings"] if f.get("gene") == "CYP2C19"][0]

    def edit(**pgx):
        finding = copy.deepcopy(base)
        finding["pgx"].update(pgx)
        return finding

    def sentence(finding):
        text = prompts.pgx_gene_claim(finding)["text"]
        _require("one medicine sentence: %r" % text, text.count(V070S3_SENTENCE_HEAD) == 1)
        head = text[text.index(V070S3_SENTENCE_HEAD):]
        return head[:head.index(".") + 1]

    five = ("citalopram", "clopidogrel", "escitalopram", "sertraline", "voriconazole")
    star17 = ("CYP2C19", "rs12248560", "*17")
    for frame, term in (("PGF-01", "intermediate metabolizer"), ("PGF-02", None)):
        for what, alleles, want in (("four", ["*17"], V070S3_STAR17_FOUR), ("eight", ["*2"], V070S3_STAR2_EIGHT)):
            finding = edit(alleles_detected=alleles, phenotype_term=term)
            _require("%s, %s: the frame" % (frame, what),
                     ("The source term for this tested combination" in prompts.pgx_gene_claim(finding)["text"])
                     == (frame == "PGF-01"))
            _require("%s, %s: %r" % (frame, what, sentence(finding)), sentence(finding) == want)
        with mock.patch.dict(prompts.PGX_ACTIONABLE, {star17: five}):
            finding = edit(alleles_detected=["*17"], phenotype_term=term)
            _require("%s, five: %r" % (frame, sentence(finding)), sentence(finding) == V070S3_STAR17_FIVE)
    for what, drugs, want in (("four", V070S3_AMBIGUOUS_FOUR, V070S3_U_FOUR),
                              ("five", V070S3_AMBIGUOUS_FIVE, V070S3_U_FIVE)):
        text = prompts.pgf_02u_text(edit(alleles_detected=[], phasing="unphased_ambiguous",
                                         ambiguous_drugs=list(drugs)))
        _require("PGF-02u, %s: %r" % (what, text), text is not None and (" " + want + " This statement") in text)
    return True


V070S3_STORED_FINDINGS = "findings.v060.overflow.synthetic.json"
V070S3_STORED_REPORT = "report.v060.overflow.synthetic.ir.json"
V070S3_STORED_SHA256 = {
    V070S3_STORED_FINDINGS: "84d2f08a113bb5dd990484d04ce550302bd77e5a2b6e6e5a0e16388486f5c244",
    V070S3_STORED_REPORT: "542f6df96e51f7ccb07a2b1609581fa4a0b900dc2fabddc2a884944099337a1f",
}


@v070s3_gate("V070S3.stored_overflow_report")
def _v070s3_stored_overflow_report():
    """F05: an unedited stored v0.6.0 report that prints the earlier clause is refused, on the validator and its command;
    a report regenerated from the same findings is accepted. The two files are the output of the v0.6.0 code for the
    unedited fixtures/raw.v050.release-named.synthetic.txt on the release panel reduced to its CYP2C19 markers (the
    reduction keeps the tracked tree within the bound of tests/test_tmp_hygiene.py), and are not edited."""
    _annotate, run, validate_report, _caveats = r256_modules()
    paths = {name: os.path.join(ROOT, "fixtures", name) for name in V070S3_STORED_SHA256}
    before = {}
    for name, path in paths.items():
        with open(path, "rb") as fh:
            before[name] = fh.read()
        _require("%s is the unedited stored file" % name,
                 hashlib.sha256(before[name]).hexdigest() == V070S3_STORED_SHA256[name])
    findings_path = paths[V070S3_STORED_FINDINGS]
    report = json.loads(before[V070S3_STORED_REPORT])
    findings = json.loads(before[V070S3_STORED_FINDINGS])
    _require("the stored report prints the earlier clause", V070S3_OLD_CLAUSE in json.dumps(report))
    errors, _warnings = validate_report.check(findings_path, report)
    _require("the stored report is refused, by the frame and the medicine sentence only: %r" % errors,
             errors != [] and all("CYP2C19" in m or "s_pgx" in m for _code, m in errors)
             and any(code == "R12" for code, _m in errors)
             and any("medicine sentence" in m for _code, m in errors))
    with contextlib.redirect_stdout(io.StringIO()):
        status = validate_report.main(["validate_report.py", findings_path, paths[V070S3_STORED_REPORT]])
    _require("the command refuses it: %r" % status, status == 1)
    repaired = json.loads(json.dumps(report).replace(V070S3_OLD_CLAUSE, V070S3_NEW_CLAUSE))
    errors, _warnings = validate_report.check(findings_path, repaired)
    _require("nothing but the clause refuses it: %r" % errors, errors == [])
    fresh = run.template_ir(findings, run.sha256_file(findings_path))
    errors, _warnings = validate_report.check(findings_path, fresh)
    _require("the regenerated report is accepted: %r" % errors, errors == [])
    printed = json.dumps(fresh)
    _require("the regenerated report prints the new clause only",
             V070S3_NEW_CLAUSE in printed and V070S3_OLD_CLAUSE not in printed)
    for name, path in paths.items():
        with open(path, "rb") as fh:
            _require("%s is unchanged by the checks" % name, fh.read() == before[name])
    return True


# =============================================================================
# v0.7.0 S3 C2: the caution of a detected copy that holds no frequency (D-F02, D-Q4, F02, F03, F06). Synthetic panels
# only: the three approved identities beside invented entries, and invented raw files.
# =============================================================================
V070S3_CONFIRM = "Array calls can be inaccurate; this result should be confirmed by a clinical-grade test."
V070S3_RARE = "Rare array calls can be inaccurate; a rare result should be confirmed by a clinical-grade test."
V070S3_LIMITS = ("Array-based genotyping covers a small fraction of the genome (~0.02%), is chip-dependent, and is not "
                 "diagnostic grade.")
# rsid: (gene, label, chromosome, position, reference, effect allele, declared alternates)
V070S3_CARRIERS = {
    "rs1801152": ("PAH", "Phenylketonuria", "12", 103234251, "G", "T", ["A", "C", "T"]),
    "rs80338737": ("GATM", "Arginine:glycine amidinotransferase deficiency", "15", 45661562, "C", "T", ["A", "T"]),
    "rs62653012": ("RPE65", "RPE65-related recessive retinopathy", "1", 68903895, "T", "C", ["C"]),
}


def v070s3_entry(rsid, gene, label, chromosome, position, reference, effect, alternates, result_type="carrier_status",
                 af=None, significance="Pathogenic"):
    return {"rsid": rsid, "gene": gene, "condition": label, "category": "carrier", "result_type": result_type,
            "effect_allele": effect, "assayability": "snp", "strand": "forward", "chromosome": chromosome,
            "position": position, "reference_allele": reference, "alternate_alleles": list(alternates),
            "alternate_allele": effect, "gnomad_af": af,
            "clinvar": {"significance": significance, "review_stars": 3,
                        "review_status_text": "reviewed by expert panel", "source_version": "invented"},
            "snpedia": None, "association": "established"}


def v070s3_carrier(rsid, **kw):
    return v070s3_entry(rsid, *V070S3_CARRIERS[rsid], **kw)


def v070s3_other(number, result_type="carrier_status", af=0.001, significance="Pathogenic"):
    """An invented entry that is none of the three approved identities."""
    return v070s3_entry("rs990000%d" % number, "TESTC%d" % number, "Invented condition %d" % number, "2",
                        1000 + number, "G", "A", ["A"], result_type=result_type, af=af, significance=significance)


def v070s3_document(entries, genotypes):
    """The findings document of invented genotypes ({rsid: two letters}) on a synthetic panel."""
    annotate, _run, _validate_report, _caveats = r256_modules()
    place = {e["rsid"]: (e["chromosome"], e["position"]) for e in entries}
    lines = ["#Invented synthetic raw data for a test; not a real person.",
             "#Data was collected using AncestryDNA array version: TESTARRAY-1",
             "#using human reference build 37.1 coordinates.", "rsid\tchromosome\tposition\tallele1\tallele2"]
    lines += ["%s\t%s\t%d\t%s\t%s" % ((rsid,) + place[rsid] + tuple(pair)) for rsid, pair in genotypes.items()]
    panel = {"genome_build": "GRCh37", "strand": "forward", "sources": [], "merges": {},
             "variants": copy.deepcopy(entries), "pgx_genes": {}}
    with tempfile.TemporaryDirectory(prefix="v070s3-raw-") as directory:
        path = os.path.join(directory, "raw.txt")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
        doc = annotate.build_findings(path, panel, annotate.load_aliases(ALIASES_PATH))
    _require("the raw folder is removed", not os.path.exists(directory))
    doc["provenance"]["generated_at"] = R256_FIXED_AT
    return doc


def v070s3_finding(doc, rsid):
    return [f for f in doc["findings"] if f["rsid"] == rsid][0]


def v070s3_check(doc, report, route):
    """(errors of stage 3's check, bytes unchanged) of one report against the findings file of `doc`."""
    _annotate, run, _validate_report, _caveats = r256_modules()
    with tempfile.TemporaryDirectory(prefix="v070s3-check-") as directory:
        path = os.path.join(directory, "findings.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, indent=2)
        report = dict(copy.deepcopy(report), findings_hash=run.sha256_file(path))
        with open(path, "rb") as fh:
            before = fh.read()
        errors, _warnings = run.check_report(path, report, doc, route=route)
        with open(path, "rb") as fh:
            _require("the check leaves the findings file as it was", fh.read() == before)
    _require("the check folder is removed", not os.path.exists(directory))
    return errors


def v070s3_template(doc):
    _annotate, run, _validate_report, _caveats = r256_modules()
    return run.template_ir(doc, "0" * 64)


def v070s3_as_route(report, route):
    """The template report in the shape of one route: a model label for an accepted skeleton, no label and no reserved
    content for an accepted full reply; a fallback and a stored report keep the template label."""
    out = copy.deepcopy(report)
    if route == "skeleton":
        out["generated_by"] = "model"
    if route == "full":
        del out["generated_by"]
        out["sections"] = [s for s in out["sections"] if s["section_id"] != "s_detected_first"]
        for section in out["sections"]:  # the shipped prompt entry has an explanation, so the template holds a cx_ claim
            section["claims"] = [c for c in section["claims"] if not c["claim_id"].startswith("cx_")]
    return out


V070S3_ROUTES = ("template", "skeleton", "full", None)


def v070s3_lists(report):
    return {s["section_id"]: s["caveat_ids"] for s in report["sections"]}


def v070s3_set_list(report, section_id, add=(), drop=()):
    out = copy.deepcopy(report)
    section = [s for s in out["sections"] if s["section_id"] == section_id][0]
    section["caveat_ids"] = [c for c in section["caveat_ids"] if c not in drop] + list(add)
    return out


@v070s3_gate("V070S3.unheld_caution_annotation")
def _v070s3_unheld_annotation():
    """D-F02, D-Q4: a detected copy of an approved carrier with no held frequency carries the caution and never the rare
    one; no release finding without a frequency gets a gnomAD link; every other entry is as before."""
    sources = lambda f: [r["source"] for r in f["references"]]  # noqa: E731
    for rsid, record in V070S3_CARRIERS.items():
        reference, effect = record[4], record[5]
        for what, pair in (("het", reference + effect), ("hom_alt", effect + effect)):
            f = v070s3_finding(v070s3_document([v070s3_carrier(rsid)], {rsid: pair}), rsid)
            _require("%s %s is detected: %r" % (rsid, what, (f["state"], f["call"])),
                     f["state"] == "detected" and f["call"]["zygosity"] == what)
            _require("%s %s: the caveats: %r" % (rsid, what, f["caveats"]),
                     f["caveats"] == [V070S3_LIMITS, V070S3_CONFIRM])
            _require("%s %s: the warning" % (rsid, what),
                     f["confidence"]["array_reliability"] == {"rarity_class": "unknown", "ppv_note": V070S3_CONFIRM})
            _require("%s %s: no gnomAD link: %r" % (rsid, what, sources(f)), "gnomAD" not in sources(f))
        for what, genotypes in (("covered_reference", {rsid: reference + reference}), ("covered_nocall", {rsid: "00"}),
                                ("not_covered", {})):
            f = v070s3_finding(v070s3_document([v070s3_carrier(rsid)], genotypes), rsid)
            _require("%s: the state %r" % (rsid, f["state"]), f["state"] == what)
            _require("%s %s: no caution" % (rsid, what), V070S3_CONFIRM not in json.dumps(f)
                     and f["confidence"]["array_reliability"]["ppv_note"] is None)
            _require("%s %s: no gnomAD link" % (rsid, what), "gnomAD" not in sources(f))
    pah = "rs1801152"
    held = v070s3_finding(v070s3_document([v070s3_carrier(pah, af=0.001)], {pah: "GT"}), pah)
    _require("a held rare frequency keeps the rare caution only: %r" % held["caveats"],
             held["caveats"] == [V070S3_LIMITS, V070S3_RARE]
             and held["confidence"]["array_reliability"]["ppv_note"] == V070S3_RARE and "gnomAD" in sources(held))
    for what, entry in (("another carrier", v070s3_other(3, af=None)),
                        ("a benign record", v070s3_carrier(pah, significance="Benign")),
                        ("another result type", v070s3_carrier(pah, result_type="risk_association")),
                        ("another position", dict(v070s3_carrier(pah), position=103234252)),
                        ("another effect allele", dict(v070s3_carrier(pah), effect_allele="C", alternate_allele="C"))):
        effect = entry["effect_allele"]
        f = v070s3_finding(v070s3_document([entry], {entry["rsid"]: "G" + effect}), entry["rsid"])
        _require("%s is detected" % what, f["state"] == "detected")
        _require("%s takes no caution: %r" % (what, f["caveats"]), V070S3_CONFIRM not in json.dumps(f))
    legacy = v070s3_carrier(pah)
    del legacy["result_type"]
    f = v070s3_finding(v070s3_document([legacy], {pah: "GT"}), pah)
    _require("a legacy finding keeps its link and takes no caution",
             "gnomAD" in sources(f) and V070S3_CONFIRM not in json.dumps(f))
    mixed = dict(v070s3_other(4, af=None), rsid="rs9900004")
    del mixed["result_type"]
    f = v070s3_finding(v070s3_document([v070s3_carrier(pah), mixed], {pah: "GT", "rs9900004": "GA"}), "rs9900004")
    _require("a legacy entry of a release panel keeps its link", "gnomAD" in sources(f))
    return True


def v070s3_two_sections():
    """An unheld carrier in the carrier section, a rare result in the associations section."""
    return v070s3_document([v070s3_carrier("rs1801152"), v070s3_carrier("rs80338737"), v070s3_carrier("rs62653012"),
                            v070s3_other(1, result_type="risk_association")],
                           {"rs1801152": "GT", "rs80338737": "TT", "rs62653012": "TC", "rs9900001": "GA"})


@v070s3_gate("V070S3.unheld_caution_sections")
def _v070s3_unheld_sections():
    """The literal caveat list of every section, in the report, the Markdown and the HTML, on every route's shape."""
    _annotate, run, validate_report, _caveats = r256_modules()
    render_html = importlib.import_module("render_html")
    doc = v070s3_two_sections()
    report = v070s3_template(doc)
    want = {"s_detected_first": ["array_confirm", "array_limits", "rare_ppv"],
            "s_summary": ["array_confirm", "array_limits", "rare_ppv"],
            "s_carrier_status": ["array_confirm", "array_limits"],
            "s_associations": ["array_limits", "rare_ppv"]}
    _require("the lists of two sections: %r" % v070s3_lists(report), v070s3_lists(report) == want)
    for route in V070S3_ROUTES:
        errors = v070s3_check(doc, v070s3_as_route(report, route), route)
        _require("route %s accepts the report: %r" % (route, errors), errors == [])
    md = run.render(doc, report)
    _require("the Markdown prints the caution", V070S3_CONFIRM in md)
    page = render_html.write(render_html.blocks(doc, report))
    _require("the HTML self-check passes and prints the caution: %r" % render_html.check(page, doc, report, md),
             render_html.check(page, doc, report, md) == [] and "should be confirmed by a clinical-grade test" in page)
    mixed = v070s3_document([v070s3_carrier("rs1801152"), v070s3_other(2)], {"rs1801152": "GT", "rs9900002": "GA"})
    report = v070s3_template(mixed)
    _require("a mixed section holds both: %r" % v070s3_lists(report),
             v070s3_lists(report)["s_carrier_status"] == ["array_confirm", "array_limits", "rare_ppv"])
    errors = v070s3_check(mixed, report, "template")
    _require("the mixed report is valid: %r" % errors, errors == [])
    alone = v070s3_document([v070s3_carrier("rs1801152")], {"rs1801152": "GT"})
    report = v070s3_template(alone)
    _require("no rare result: the rare caution stands nowhere",
             all(c == ["array_confirm", "array_limits"] for c in v070s3_lists(report).values()))
    errors = v070s3_check(alone, report, "template")
    _require("that report is valid: %r" % errors, errors == [])
    reference = v070s3_document([v070s3_carrier("rs1801152")], {"rs1801152": "GG"})
    _require("no detected copy: no caution anywhere", "array_confirm" not in json.dumps(v070s3_template(reference)))
    contradicted = copy.deepcopy(alone)
    contradicted["contradictions"] = [{"contradiction_id": "c_0", "description": "Invented.",
                                       "finding_ids": [alone["findings"][0]["finding_id"]]}]
    report = v070s3_template(contradicted)
    _require("a contradiction section about it carries the caution",
             v070s3_lists(report)["s_c_0"] == ["array_confirm", "array_limits"])
    errors = v070s3_check(contradicted, report, "template")
    _require("and is accepted: %r" % errors, errors == [])
    return True


@v070s3_gate("V070S3.unheld_caution_refusals")
def _v070s3_unheld_refusals():
    """Each layer, each route: a missing or conflicting warning on the finding, a missing or uncalled-for caveat on a
    section, and a rare caution that no cited rare result supports."""
    _annotate, run, _validate_report, _caveats = r256_modules()
    doc = v070s3_two_sections()
    report = v070s3_template(doc)
    pah = v070s3_finding(doc, "rs1801152")["finding_id"]

    def tampered(change):
        out = copy.deepcopy(doc)
        change(v070s3_finding(out, "rs1801152"))
        return out

    def no_caveat(f):
        f["caveats"] = [c for c in f["caveats"] if c != V070S3_CONFIRM]

    def no_note(f):
        f["confidence"]["array_reliability"]["ppv_note"] = None

    def neither(f):
        no_caveat(f)
        no_note(f)

    def rare_class(f):
        f["confidence"]["array_reliability"]["rarity_class"] = "rare"

    def common_class(f):
        f["confidence"]["array_reliability"]["rarity_class"] = "common"

    def rare_text(f):
        f["caveats"].append(V070S3_RARE)

    bare = v070s3_set_list(v070s3_set_list(report, "s_carrier_status", drop=("array_confirm",)),
                           "s_summary", drop=("array_confirm",))
    for change in (no_caveat, no_note, neither, rare_class, common_class, rare_text):
        bad = tampered(change)
        for route in V070S3_ROUTES:
            errors = v070s3_check(bad, v070s3_as_route(report, route), route)
            _require("%s on route %s is refused by R2: %r" % (change.__name__, route, errors),
                     any(code == "R2" and pah in message and "array_confirm" in message for code, message in errors))
        try:
            v070s3_template(bad)
            refused = None
        except run.ReportRefused as exc:
            refused = str(exc)
        _require("%s: the template refuses the finding before any report: %r" % (change.__name__, refused),
                 refused is not None and pah in refused and "array_confirm" in refused)
    for route in V070S3_ROUTES:
        errors = v070s3_check(tampered(neither), v070s3_as_route(bare, route), route)
        _require("finding and section caution removed together, route %s: %r" % (route, errors),
                 any(code == "R2" and pah in message for code, message in errors))
    # an uncited finding is judged too
    quiet = tampered(neither)
    empty = copy.deepcopy(report)
    empty["sections"] = [s for s in empty["sections"] if s["section_id"] == "s_associations"]
    errors = v070s3_check(quiet, empty, None)
    _require("an uncited finding is refused: %r" % errors,
             any(code == "R2" and pah in message and "array_confirm" in message for code, message in errors))

    def has(errors, code, section, caveat):
        return any(c == code and section in m and caveat in m for c, m in errors)
    for route in V070S3_ROUTES:
        shaped = v070s3_as_route(report, route)
        sections = [s["section_id"] for s in shaped["sections"] if "array_confirm" in s["caveat_ids"]]
        _require("the sections that need the caution on route %s: %r" % (route, sections),
                 set(sections) >= {"s_summary", "s_carrier_status"}
                 and ("s_detected_first" in sections) == (route != "full"))
        for sid in sections:
            errors = v070s3_check(doc, v070s3_set_list(shaped, sid, drop=("array_confirm",)), route)
            _require("%s without the caution, route %s: %r" % (sid, route, errors),
                     has(errors, "R2", sid, "array_confirm"))
        errors = v070s3_check(doc, v070s3_set_list(shaped, "s_associations", add=("array_confirm",)), route)
        _require("a caution no cited finding needs, route %s: %r" % (route, errors),
                 has(errors, "R6", "s_associations", "array_confirm"))
        errors = v070s3_check(doc, v070s3_set_list(shaped, "s_carrier_status", add=("rare_ppv",)), route)
        _require("a rare caution with no cited rare result, route %s: %r" % (route, errors),
                 has(errors, "R6", "s_carrier_status", "rare_ppv"))
    return True


def v070s3_status(run, argv):
    """The exit status of stage 3; an abort with a message is a failed gate, not the end of the test file."""
    try:
        return run.main(argv)
    except SystemExit as exc:
        return exc.code


@v070s3_gate("V070S3.unheld_caution_command_refuses")
def _v070s3_unheld_command():
    """Stage 3 refuses the finding before any model call and writes nothing."""
    from unittest import mock
    _annotate, run, _validate_report, _caveats = r256_modules()
    doc = v070s3_two_sections()
    v070s3_finding(doc, "rs1801152")["confidence"]["array_reliability"]["ppv_note"] = None
    calls = []
    with tempfile.TemporaryDirectory(prefix="v070s3-main-") as directory:
        path = os.path.join(directory, "findings.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, indent=2)
        with open(path, "rb") as fh:
            before = fh.read()
        for extra in (["--template-only"], ["--mode", "full"], ["--mode", "skeleton"],
                      ["--mode", "full", "--print-payload"]):
            err, out = io.StringIO(), io.StringIO()
            with mock.patch.object(run.llm, "chat", lambda *a, **k: calls.append(k)), \
                    contextlib.redirect_stderr(err), contextlib.redirect_stdout(out):
                status = v070s3_status(run, [path, "-o", os.path.join(directory, "report.md")] + extra)
            _require("%r exits 1 with the finding named: %r %r" % (extra, status, err.getvalue()),
                     status == 1 and "cannot be written" in err.getvalue() and "array_confirm" in err.getvalue())
            _require("%r prints and writes nothing" % extra,
                     out.getvalue() == "" and os.listdir(directory) == ["findings.json"])
        with open(path, "rb") as fh:
            _require("the findings file is unchanged", fh.read() == before)
    _require("the folder is removed", not os.path.exists(directory))
    _require("no model was called: %d" % len(calls), calls == [])
    return True


def v070s3_narrate(doc, replies, extra=()):
    """(requests, written report, run record, printed) of one full-mode command with scripted model replies."""
    from unittest import mock
    _annotate, run, _validate_report, _caveats = r256_modules()
    requests, queue = [], list(replies)

    def chat(messages=None, **_kw):
        requests.append(json.dumps(messages))
        return queue.pop(0) if len(queue) > 1 else queue[0]
    with tempfile.TemporaryDirectory(prefix="v070s3-full-") as directory:
        path = os.path.join(directory, "findings.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, indent=2)
        with open(path, "rb") as fh:
            before = fh.read()
        digest = run.sha256_file(path)
        out = io.StringIO()
        queue = [r(digest) if callable(r) else r for r in queue]
        with mock.patch.object(run.llm, "chat", chat), contextlib.redirect_stdout(out):
            status = v070s3_status(run, [path, "--mode", "full", "-o", os.path.join(directory, "report.md")]
                                   + list(extra))
        _require("the command succeeds: %r %s" % (status, out.getvalue()), status == 0)
        with open(path, "rb") as fh:
            _require("the findings file is unchanged", fh.read() == before)
        written = record = None
        if "--print-payload" not in extra:
            with open(os.path.join(directory, "report.ir.json"), encoding="utf-8") as fh:
                written = json.load(fh)
            with open(os.path.join(directory, "report.run.json"), encoding="utf-8") as fh:
                record = json.load(fh)
    _require("the folder is removed", not os.path.exists(directory))
    return requests, written, record, out.getvalue()


@v070s3_gate("V070S3.unheld_caution_full_route")
def _v070s3_unheld_full_route():
    """F06 and section 3: no request and no printed payload holds the caution or its id; code places the id after the
    reply, with or without a result of a new type, and a reply that cannot be read falls back."""
    prompt_entry = [v for v in read_panel()["variants"] if v.get("result_type") == "discussion_prompt"][0]
    plain = v070s3_two_sections()
    with_prompt = v070s3_document([v070s3_carrier("rs1801152"), v070s3_other(1, result_type="risk_association"),
                                   prompt_entry], {"rs1801152": "GT", "rs9900001": "GA"})
    # the prompt marker is not in the invented file, so the Summary of that case also says not covered
    for what, doc, absent in (("no new-type finding", plain, []), ("a new-type finding", with_prompt, ["not_covered"])):
        _require("%s: the document warns of the carrier" % what, V070S3_CONFIRM in json.dumps(doc))

        def wrong_reply(digest, doc=doc):
            reply = v070s3_as_route(v070s3_template(doc), "full")
            reply["findings_hash"] = digest
            reply = v070s3_set_list(reply, "s_summary", drop=("array_confirm",))
            reply = v070s3_set_list(reply, "s_carrier_status", drop=("array_confirm",), add=("rare_ppv",))
            reply = v070s3_set_list(reply, "s_associations", add=("array_confirm",))
            return json.dumps(reply)
        requests, written, record, _out = v070s3_narrate(doc, ["{}", wrong_reply])
        _require("%s: a first and a repair request" % what, len(requests) == 2)
        for request in requests:
            _require("%s: the request holds neither the caution nor its id" % what,
                     V070S3_CONFIRM not in request and "array_confirm" not in request)
            _require("%s: the other warning stays" % what, "Array-based genotyping covers" in request)
        _require("%s: the reply is accepted: %r" % (what, record["attempt_violations"]),
                 record["used_fallback"] is False and record["attempts_used"] == 2)
        lists = v070s3_lists(written)
        _require("%s: code placed the caveats: %r" % (what, lists),
                 lists["s_summary"] == ["array_limits"] + absent + ["rare_ppv", "array_confirm"]
                 and lists["s_carrier_status"] == ["array_limits", "array_confirm"]
                 and lists["s_associations"] == ["array_limits", "rare_ppv"])
        printed = v070s3_narrate(doc, ["{}"], extra=("--print-payload",))[3]
        _require("%s: the printed payload holds neither" % what,
                 "rs1801152" in printed and V070S3_CONFIRM not in printed and "array_confirm" not in printed)
        requests, written, record, _out = v070s3_narrate(doc, ["not a report"])
        _require("%s: an unreadable reply falls back to the template" % what,
                 record["used_fallback"] is True and written["generated_by"] == "template"
                 and "array_confirm" in v070s3_lists(written)["s_carrier_status"])
    return True


# ---- C3: the merge of the three approved carriers (sheet sections 2, 4 and 8; r462 F07 to F10) ------------------------
V070S3_APPROVED = V070S3_CARRIER_RSIDS
V070S3_STAGED_COUNT = 24  # the entries of the panel before the merge
# The pre-merge targets entries, evidence entries and PGx block, canonical digests; they equal the v0.6.0 release
V070S3_PRIOR_DIGESTS = {
    "targets": "e21d99bf61d4e42dc8db3173f5568a4cac3598de46c95ea3e204188dcddda563",
    "evidence": "b46752a23dcb57b59ac0872d6680b99b4d85b62b805bdf9bbaa5fce3a8b95b91",
    "pgx": "3a64e0dca14b99879a57bab0c2363693cacc3cdba0a4305fd7ba621cc4450130",
}
V070S3_PRIOR_EVIDENCE_COUNT = 8
V070S3_DBSNP_BEFORE = ("variation-api-2026-11-11 (3 entries), 2026-11-14 (5 entries), 2026-11-23 (1 entry) and "
                       "2026-12-07 (15 entries)")
V070S3_DBSNP_AFTER = ("variation-api-2026-11-11 (3 entries), 2026-11-14 (5 entries), 2026-11-23 (1 entry), "
                      "2026-12-07 (15 entries) and 2026-12-30 (3 entries)")
V070S3_GNOMAD_LABEL = ("graphql-2026-11-11 (3 entries), 2026-11-14 (5 entries), 2026-11-23 (1 entry) and "
                       "2026-12-07 (15 entries)")


def _v070s3_canonical(obj):
    data = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def _v070s3_evidence():
    return _v030_read_json("data/targets.release-evidence.json")


def check_v070s3_merged_identity(t1_rows, targets, evidence, staged):
    """The pure identity of the merged record and files: no projection and no rebuild. Each code names one difference."""
    entries, ids = _entries(targets), [e.get("rsid") for e in _entries(targets)]
    included = [r["rsID"] for r in _live(t1_rows, "included")]
    evidence_ids = [e.get("rsid") for e in evidence.get("entries", [])]
    errors = ["duplicate-target: %s" % rs for rs in sorted(set(ids)) if ids.count(rs) > 1]
    errors += ["duplicate-row: %s" % rs for rs in sorted(set(included)) if included.count(rs) > 1]
    errors += ["duplicate-evidence: %s" % rs for rs in sorted(set(evidence_ids)) if evidence_ids.count(rs) > 1]
    errors += ["row-without-entry: %s" % rs for rs in sorted(set(included) - set(ids))]
    errors += ["entry-without-row: %s" % rs for rs in sorted(set(ids) - set(included))]
    errors += list(check_row_matches_entries(t1_rows, entries))
    errors += ["approved-missing: %s" % rs for rs in V070S3_APPROVED if rs not in ids]
    prior, suffix = entries[:V070S3_STAGED_COUNT], entries[V070S3_STAGED_COUNT:]
    if _v070s3_canonical(prior) != V070S3_PRIOR_DIGESTS["targets"]:
        errors.append("shipped-prefix-differs")
    suffix_ids = [e.get("rsid") for e in suffix]
    errors += ["unapproved-entry: %s" % rs for rs in suffix_ids if rs not in V070S3_APPROVED]
    if sorted(suffix_ids) == sorted(V070S3_APPROVED) and suffix_ids != list(V070S3_APPROVED):
        errors.append("suffix-order-differs")
    by_staged = {v["rsid"]: v for v in staged["variants"]}
    errors += ["suffix-entry-differs: %s" % e.get("rsid") for e in suffix
               if e.get("rsid") in by_staged and e != by_staged[e.get("rsid")]]
    old = evidence.get("entries", [])
    if _v070s3_canonical(old[:V070S3_PRIOR_EVIDENCE_COUNT]) != V070S3_PRIOR_DIGESTS["evidence"]:
        errors.append("evidence-prefix-differs")
    if old[V070S3_PRIOR_EVIDENCE_COUNT:] != staged["evidence"]:
        errors.append("evidence-suffix-differs")
    if _v070s3_canonical(evidence.get("pgx")) != V070S3_PRIOR_DIGESTS["pgx"]:
        errors.append("evidence-pgx-differs")
    return _result(errors, len(included))


def v070s3_require_merged_identity():
    """Every projection of the merged files calls this first (F09)."""
    _clean(check_v070s3_merged_identity(doc_tables(read_doc())["T1"], read_targets(), _v070s3_evidence(),
                                        _v070s2_staged()), "the merged identity, before any projection")


def v070s3_prior_targets():
    v070s3_require_merged_identity()
    out = _v030_read_json("data/targets.release.json")
    out["variants"] = [v for v in out["variants"] if v["rsid"] not in V070S3_APPROVED]
    return out


def v070s3_prior_evidence():
    v070s3_require_merged_identity()
    out = _v070s3_evidence()
    out["entries"] = [e for e in out["entries"] if e["rsid"] not in V070S3_APPROVED]
    return out


def v070s3_prior_rows(t1_rows):
    """`t1_rows` without the three merged carriers, for a gate that states an earlier count."""
    v070s3_require_merged_identity()
    return [r for r in t1_rows if r["rsID"] not in V070S3_APPROVED]


@v070s3_gate("V070S3.projections_check_the_identity_first")
def _v070s3_projections_check_first():
    """F09: every projection of the merged files runs the identity check before it projects."""
    from unittest import mock

    class Refused(Exception):
        pass

    def refuse():
        raise Refused()
    panel, rows = read_panel(), doc_tables(read_doc())["T1"]
    projections = (r255_nine_targets, r255_nine_evidence, lambda: r255_nine_entry_panel(panel), v070s3_prior_targets,
                   v070s3_prior_evidence, lambda: v070s3_prior_rows(rows), v070s3_pre_merge_panel)
    with mock.patch.object(sys.modules[__name__], "v070s3_require_merged_identity", refuse):
        for number, project in enumerate(projections):
            try:
                project()
                refused = False
            except Refused:
                refused = True
            _require("projection %d runs the identity check first" % number, refused)
    return True


@v070s3_gate("V070S3.merged_join")
def _v070s3_merged_join():
    tables, targets = doc_tables(read_doc()), read_targets()
    t1, evidence, staged = tables["T1"], _v070s3_evidence(), _v070s2_staged()
    _clean(check_v070s3_merged_identity(t1, targets, evidence, staged), "the merged record, targets and evidence")
    first, last = targets["variants"][0]["rsid"], targets["variants"][-1]["rsid"]

    def world(t1_edit=None, targets_edit=None, evidence_edit=None):
        rows, t, e = copy.deepcopy(t1), copy.deepcopy(targets), copy.deepcopy(evidence)
        for edit, obj in ((t1_edit, rows), (targets_edit, t), (evidence_edit, e)):
            if edit:
                edit(obj)
        return check_v070s3_merged_identity(rows, t, e, staged)

    def row(rsid):
        return lambda rows: next(r for r in rows if r["rsID"] == rsid)

    def extra_rows(rows):
        rows.append(dict(row("rs62653012")(rows), rsID="rs9999999"))

    def extra_entry(t):
        t["variants"].append(dict(t["variants"][-1], rsid="rs9999999"))

    def swap(a, b):
        def edit(t):
            v = t["variants"]
            v[a], v[b] = v[b], v[a]
        return edit

    def drop_row(rsid):
        return lambda rows: rows.remove(row(rsid)(rows))

    def drop_entry(rsid):
        return lambda t: t["variants"].remove(next(v for v in t["variants"] if v["rsid"] == rsid))
    cases = (
        ("a shipped field, table side", dict(t1_edit=lambda rows: row(first)(rows).update(gene="GENEA")),
         "row-field-differs: " + first),
        ("a shipped field, data side", dict(targets_edit=lambda t: t["variants"][0].update(gene="GENEA")),
         "shipped-prefix-differs"),
        ("a staged field", dict(targets_edit=lambda t: t["variants"][-1].update(assayability="indel")),
         "suffix-entry-differs: " + last),
        ("an unapproved entry in both", dict(t1_edit=extra_rows, targets_edit=extra_entry),
         "unapproved-entry: rs9999999"),
        ("a shipped entry gone from both", dict(t1_edit=drop_row(first), targets_edit=drop_entry(first)),
         "shipped-prefix-differs"),
        ("a row gone, its entry kept", dict(t1_edit=drop_row(first)), "entry-without-row: " + first),
        ("an entry gone, its row kept", dict(targets_edit=drop_entry(first)), "row-without-entry: " + first),
        ("a duplicate in the targets", dict(targets_edit=lambda t: t["variants"].append(dict(t["variants"][0]))),
         "duplicate-target: " + first),
        ("a duplicate in the table", dict(t1_edit=lambda rows: rows.append(dict(row(first)(rows)))),
         "duplicate-row: " + first),
        ("two shipped entries reordered", dict(targets_edit=swap(0, 1)), "shipped-prefix-differs"),
        ("two merged entries reordered", dict(targets_edit=swap(-1, -2)), "suffix-order-differs"),
        ("an approved entry missing", dict(t1_edit=drop_row("rs80338737"), targets_edit=drop_entry("rs80338737")),
         "approved-missing: rs80338737"),
        ("a shipped evidence row", dict(evidence_edit=lambda e: e["entries"][0].update(review_stars=4)),
         "evidence-prefix-differs"),
        ("evidence reordered", dict(evidence_edit=lambda e: e["entries"].insert(0, e["entries"].pop(1))),
         "evidence-prefix-differs"),
        ("a duplicate evidence row", dict(evidence_edit=lambda e: e["entries"].append(dict(e["entries"][0]))),
         "duplicate-evidence: "),
        ("a merged evidence row", dict(evidence_edit=lambda e: e["entries"][-1].update(review_stars=4)),
         "evidence-suffix-differs"),
        ("the PGx block", dict(evidence_edit=lambda e: e["pgx"].update(extra=1)), "evidence-pgx-differs"),
    )
    for label, edits, code in cases:
        _has(world(**edits), code, label)
    got = [r["rsID"] for r in v070s3_prior_rows(t1)]
    _require("the projection removes the three merged rows and nothing else",
             got == [r["rsID"] for r in t1 if r["rsID"] not in V070S3_APPROVED] and len(got) == len(t1) - 3)
    return True


@v070s3_gate("V070S3.merged_rebuild")
def _v070s3_merged_rebuild():
    """The staged merge on the validated pre-merge projection and the offline rebuild give the three tracked files."""
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    build_panel = importlib.import_module("build_panel")
    staged = _v070s2_staged()
    targets, evidence = build_panel.merge_staged_fast_track(v070s3_prior_targets(), v070s3_prior_evidence(), staged)
    _require("data/targets.release.json is the merge, byte for byte",
             _r255_dump(targets) == _r255_file_bytes("data/targets.release.json"))
    _require("data/targets.release-evidence.json is the merge, byte for byte",
             _r255_dump(evidence) == _r255_file_bytes("data/targets.release-evidence.json"))
    built = _staged_combined_build(_v030_read_json(STAGED_PGX_REL), _v030_read_json(S3B10_FT_REL), raw=True,
                                   approved=None, later=(staged,))
    _require("data/targets.release-panel.json is the offline rebuild, byte for byte",
             built == _r255_file_bytes("data/targets.release-panel.json"))
    return True


def check_v070s3_source_counts(panel):
    """F08: dbSNP served every placement, gnomAD only the entries with a held frequency; each label counts its own."""
    labels = {x["source"]: x["release"] for x in panel["sources"]}
    placed = [v for v in panel["variants"] if v.get("chromosome") and v.get("position")]
    held = [v for v in panel["variants"] if v.get("gnomad_af") is not None]
    errors = []
    for source, label, want, counts, served in (
            ("dbSNP", labels["dbSNP"], V070S3_DBSNP_AFTER, [3, 5, 1, 15, 3], placed),
            ("gnomAD", labels["gnomAD"], V070S3_GNOMAD_LABEL, [3, 5, 1, 15], held)):
        if label != want:
            errors.append("%s-label-differs" % source)
        got = [int(n) for n in re.findall(r"\((\d+) entr(?:y|ies)\)", label)]
        if got != counts or sum(got) != len(served):
            errors.append("%s-count-differs: %r served %d" % (source, got, len(served)))
    if len(placed) != 27 or len(held) != 24:
        errors.append("served: %d placed, %d with a frequency" % (len(placed), len(held)))
    return _result(errors, len(panel["variants"]))


@v070s3_gate("V070S3.source_counts")
def _v070s3_source_counts():
    panel = read_panel()
    _clean(check_v070s3_source_counts(panel), "the labels and served counts of the merged panel")
    control = copy.deepcopy(panel)
    next(v for v in control["variants"] if v["rsid"] == "rs1801152")["gnomad_af"] = 0.001
    _has(check_v070s3_source_counts(control), "gnomAD-count-differs", "a frequency on a merged entry")
    pgx, ft, staged = _v030_read_json(STAGED_PGX_REL), _v030_read_json(S3B10_FT_REL), _v070s2_staged()
    for source, want in (("dbSNP", V070S3_DBSNP_AFTER), ("gnomAD", V070S3_GNOMAD_LABEL)):
        _require("the derived %s label" % source, r266_merged_label(source, pgx, ft, later=(staged,)) == want)
    given = copy.deepcopy(staged)
    given["build_inputs"]["rs1801152"]["gnomad_af"] = 0.001
    _require("a gnomAD row for a merged entry changes the gnomAD label",
             r266_merged_label("gnomAD", pgx, ft, later=(given,)) != V070S3_GNOMAD_LABEL)
    built = json.loads(_staged_combined_build(pgx, ft, raw=True, approved=None, later=(given,)))
    _has(check_v070s3_source_counts(built), "gnomAD-label-differs", "the panel built with that gnomAD row")
    return True


# ---- C3, section 8 comparison 2: the outputs of before the merge are frozen on the pre-merge tip ----------------------
def v070_printed_stamp_back(doc):
    """v0.7.0 S4: the document states this release; the pins hold the stamp 0.6.0, put back before it is written."""
    _require("the document states 0.7.0", doc["provenance"]["pipeline_version"] == "0.7.0")
    return importlib.import_module("test_report_content").restore_stamp_060(doc)


def v070s3_outputs(fixture, panel, restore=False):
    """(findings document, template report, Markdown, HTML) of one raw fixture and panel, as the commands write them."""
    annotate, run, validate_report, _caveats = r256_modules()
    render_html = importlib.import_module("render_html")
    doc = annotate.build_findings(os.path.join(ROOT, "fixtures", fixture), panel, annotate.load_aliases(ALIASES_PATH))
    doc["provenance"]["generated_at"] = R256_FIXED_AT
    if restore:
        doc = v070_printed_stamp_back(doc)
    with tempfile.TemporaryDirectory(prefix="v070s3-out-") as directory:
        path = os.path.join(directory, "findings.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, indent=2)
        ir = run.template_ir(doc, run.sha256_file(path))
        errors, _warnings = validate_report.check(path, ir, findings=doc)
    _require("the output folder is removed", not os.path.exists(directory))
    # RD-96 comparison 1: the medicine index is removed from the structure before it is rendered and compared
    ir = importlib.import_module("test_report_content").project_index(ir)
    md = run.render(doc, ir)
    page = render_html.write(render_html.blocks(doc, ir))
    _require("%s validates: %r %r" % (fixture, errors, validate_report.notice_violations(doc, md)),
             errors == [] and validate_report.notice_violations(doc, md) == [])
    _require("%s: the HTML self-check" % fixture, render_html.check(page, doc, ir, md) == [])
    return doc, ir, md, page


def v070s3_output_digest(doc, ir, md, page):
    return r256_digest([doc, ir, md, page])


def v070s3_claims(ir):
    out = {}
    for section in ir["sections"]:
        for claim in section["claims"]:
            _require("a claim id stands once: " + claim["claim_id"], claim["claim_id"] not in out)
            out[claim["claim_id"]] = (section["section_id"], claim)
    return out


def v070s3_per_id(doc, ir, rsids_left_out=V070S3_APPROVED):
    """{finding id or claim id: digest} of every shipped finding and of every claim that cites one of them alone."""
    findings = {f["finding_id"]: r256_digest(f)[:12] for f in doc["findings"] if f.get("rsid") not in rsids_left_out}
    claims = {claim_id: r256_digest([section, claim])[:12]
              for claim_id, (section, claim) in v070s3_claims(ir).items()
              if {c["finding_id"] for c in claim["citations"]} <= set(findings)
              and len({c["finding_id"] for c in claim["citations"]}) == 1}
    return dict(findings, **claims)


def v070s3_frozen_ids(fixture):
    return dict(item.split("=") for item in v070s3_frozen()["ids"][fixture].split())


def check_v070s3_shipped(doc, ir, frozen):
    got = v070s3_per_id(doc, ir)
    errors = ["missing: " + i for i in frozen if i not in got]
    errors += ["added: " + i for i in got if i not in frozen]
    errors += ["changed: " + i for i in frozen if i in got and got[i] != frozen[i]]
    return _result(errors, len(frozen))


@v070s3_gate("V070S3.pre_merge_projection_is_frozen")
def _v070s3_pre_merge_projection():
    """CHARACTERIZATION: without the three carriers, and with the earlier dbSNP label, every output is the one of before
    the merge; a projection that leaves another difference is caught."""
    panel, frozen = v070s3_pre_merge_panel(), v070s3_frozen()["outputs"]
    _require("fifteen frozen fixtures", len(frozen) == 15)
    for fixture, want in sorted(frozen.items()):
        _require("%s differs from the outputs of before the merge" % fixture,
                 v070s3_output_digest(*v070s3_outputs(fixture, panel, restore=True)) == want)
    control = v070s3_pre_merge_panel()
    control["sources"][0]["release"] += " "
    fixture = "raw.release.synthetic.txt"
    _require("one more changed source letter is caught",
             v070s3_output_digest(*v070s3_outputs(fixture, control, restore=True)) != frozen[fixture])
    return True


@v070s3_gate("V070S3.shipped_results_unchanged")
def _v070s3_shipped_results_unchanged():
    """CHARACTERIZATION, frozen on the pre-merge tip: every shipped finding and each of its claims is unchanged by id."""
    panel = read_panel()
    pinned = v070s3_frozen()
    _require("one frozen list per frozen fixture", sorted(pinned["ids"]) == sorted(pinned["outputs"])
             and len(pinned["ids"]) == 15)
    for fixture in sorted(pinned["ids"]):
        doc, ir, _md, _page = v070s3_outputs(fixture, panel)
        _clean(check_v070s3_shipped(doc, ir, v070s3_frozen_ids(fixture)), fixture)
    fixture = "raw.release.synthetic.txt"
    doc, ir, _md, _page = v070s3_outputs(fixture, panel)
    frozen = v070s3_frozen_ids(fixture)
    changed = copy.deepcopy(ir)
    claim = next(c for s in changed["sections"] for c in s["claims"] if c["claim_id"] in frozen)
    claim["text"] += " "
    _has(check_v070s3_shipped(doc, changed, frozen), "changed: " + claim["claim_id"], "one changed shipped claim")
    other = copy.deepcopy(doc)
    other["findings"][0]["gene"] += " "
    _has(check_v070s3_shipped(other, ir, frozen), "changed: " + other["findings"][0]["finding_id"],
         "one changed finding value")
    return True


V070S3_WORDS = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
                "seventeen eighteen nineteen twenty twenty-one twenty-two").split()


def v070s3_plus3(word):
    out = V070S3_WORDS[V070S3_WORDS.index(word.lower()) + 3]
    return out[0].upper() + out[1:] if word[0].isupper() else out


def v070s3_counts_after(claim_id, text):
    """The only changes a merge of three unmeasured carriers may make to a count sentence: each total, and each count of
    results that were not measured or are not in the list, is three higher."""
    def up(match):
        return match.group(1) + v070s3_plus3(match.group(2))
    patterns = {
        "cl_summary_carrier_status": ((r"^()([A-Za-z-]+)(?= carrier status markers)", up),),
        "cl_summary_total": ((r"^()([A-Za-z-]+)(?= findings were)", up),),
        "dl_counts": ((r"^()([A-Za-z-]+)(?= of the )", up), (r"( of the )([a-z-]+)(?= results)", up),
                      (r"(, )([a-z-]+)(?= classified as having a marker that was not measured)", up)),
    }
    for pattern, replacement in patterns.get(claim_id, ()):
        text, count = re.subn(pattern, replacement, text)
        _require("%s: the count phrase occurs once" % claim_id, count == 1)
    if claim_id in ("cl_summary_carrier_status", "cl_summary_total"):
        text, count = re.subn(r", ([a-z-]+) (?:was|were) not measured,",
                              lambda m: ", %s were not measured," % v070s3_plus3(m.group(1)), text)
        _require("%s: one not-measured count" % claim_id, count == 1)
    return text


V070S3_CHANGED_CLAIMS = ("cl_summary_carrier_status", "cl_summary_total", "dl_counts", "dl_empty", "dl_scope")
# The claims that the merge adds to every fixture: rsid -> (label, gene, explanation)
V070S3_NEW_LINES = {
    "rs1801152": ("Phenylketonuria", "PAH",
                  "Phenylketonuria is an inherited condition in which the amino acid phenylalanine builds up in the "
                  "blood."),
    "rs80338737": ("Arginine:glycine amidinotransferase deficiency", "GATM",
                   "Arginine:glycine amidinotransferase deficiency is an inherited condition that disturbs how the body "
                   "makes creatine."),
    "rs62653012": ("RPE65-related recessive retinopathy", "RPE65",
                   "RPE65-related recessive retinopathy is an inherited condition in which the retina of the eye "
                   "degenerates over time."),
}
V070S3_NOT_MEASURED = ("%s (%s): this marker was not measured by this array. That gives no information about whether "
                       "the effect allele is present.")
V070S3_LINKS = ("- %(rsid)s: [dbSNP](https://www.ncbi.nlm.nih.gov/snp/%(rsid)s) \u00b7 "
                "[ClinVar](https://www.ncbi.nlm.nih.gov/clinvar/?term=%(rsid)s) \u00b7 "
                "[SNPedia](https://www.snpedia.com/index.php/%(rsid)s) \u00b7 "
                "[OMIM](https://www.omim.org/search?search=%(rsid)s) \u00b7 "
                "[MedlinePlus Genetics](https://medlineplus.gov/genetics/gene/%(gene)s/) \u00b7 "
                "[GeneReviews](https://www.ncbi.nlm.nih.gov/books/?term=%(term)s)")
V070S3_TERMS = {"rs1801152": "Phenylketonuria", "rs80338737": "Arginine%3Aglycine%20amidinotransferase%20deficiency",
                "rs62653012": "RPE65-related%20recessive%20retinopathy"}


def _v070s3_md_lines(md):
    """The report lines without the reference lists and reference numbers (those follow the claim citations)."""
    return [re.sub(r" \[ref [0-9]+\]", "", line) for line in md.split("\n") if not line.startswith("- [ref ")]


def _v070s3_page_lines(page):
    lines = []
    for line in page.split("\n"):
        if 'id="ref-' in line:
            continue
        text = re.sub(r"\[ref [0-9]+\]", "", html.unescape(re.sub(r"<[^>]*>", "", line))).strip()
        if text:
            lines.append(text)
    return lines


def _v070s3_delta(old, new):
    old, new = collections.Counter(old), collections.Counter(new)
    return sorted((old - new).elements()), sorted((new - old).elements())


def check_v070s3_differences(old, new):
    """The literal inventory of every difference the merge may make between two output sets of one fixture."""
    (doc_a, ir_a, md_a, page_a), (doc_b, ir_b, md_b, page_b) = old, new
    errors = []
    by_a = {f["finding_id"]: f for f in doc_a["findings"]}
    added = [f for f in doc_b["findings"] if f["finding_id"] not in by_a]
    if [f for f in doc_b["findings"] if f["finding_id"] in by_a] != doc_a["findings"]:
        errors.append("shipped-findings")
    if [(f["rsid"], f["state"]) for f in added] != [(rs, "not_covered") for rs in V070S3_APPROVED]:
        errors.append("new-findings")
    new_ids = {f["finding_id"]: f["rsid"] for f in added}
    strip = lambda d: {k: v for k, v in d.items() if k not in ("findings", "provenance")}  # noqa: E731
    pa, pb = copy.deepcopy(doc_a["provenance"]), copy.deepcopy(doc_b["provenance"])
    snaps_a, snaps_b = pa.pop("annotation_snapshots"), pb.pop("annotation_snapshots")
    expected_snaps = [dict(s, release=V070S3_DBSNP_AFTER) if s["source"] == "dbSNP" else s for s in snaps_a]
    if strip(doc_a) != strip(doc_b) or pa != pb or snaps_b != expected_snaps or snaps_a == snaps_b:
        errors.append("provenance")
    if {k for k in set(ir_a) | set(ir_b) if k != "sections" and ir_a.get(k) != ir_b.get(k)} != {"findings_hash"}:
        errors.append("report-keys")
    shape = lambda ir: [(s["section_id"], s["title"], s["caveat_ids"]) for s in ir["sections"]]  # noqa: E731
    if shape(ir_a) != shape(ir_b):
        errors.append("sections-or-caveats")
    claims_a, claims_b = v070s3_claims(ir_a), v070s3_claims(ir_b)
    want_new = {}
    for finding_id, rsid in new_ids.items():
        label, gene, explanation = V070S3_NEW_LINES.get(rsid, ("", "", ""))
        want_new["cl_" + finding_id[2:]] = ("s_carrier_status", V070S3_NOT_MEASURED % (label, gene))
        want_new["cx_about_" + finding_id[2:]] = ("s_carrier_status", explanation)
    if set(claims_a) - set(claims_b):
        errors.append("claims-removed")
    if {i: (claims_b[i][0], claims_b[i][1]["text"]) for i in set(claims_b) - set(claims_a)} != want_new:
        errors.append("new-claims")
    changed_texts_a, changed_texts_b = [], []
    for claim_id in claims_a:
        if claim_id not in claims_b or claims_a[claim_id] == claims_b[claim_id]:
            continue
        (section_a, a), (section_b, b) = claims_a[claim_id], claims_b[claim_id]
        kept = [c for c in b["citations"] if c["finding_id"] not in new_ids]
        if (claim_id not in V070S3_CHANGED_CLAIMS or section_a != section_b or kept != a["citations"]
                or len(b["citations"]) == len(kept)
                or {k: v for k, v in a.items() if k not in ("text", "citations")}
                != {k: v for k, v in b.items() if k not in ("text", "citations")}):
            errors.append("changed-claim: " + claim_id)
        elif b["text"] != v070s3_counts_after(claim_id, a["text"]):
            errors.append("changed-text: " + claim_id)
        elif b["text"] != a["text"]:
            changed_texts_a.append(a["text"])
            changed_texts_b.append(b["text"])
    if not {"cl_summary_carrier_status", "cl_summary_total", "dl_counts", "dl_scope"} <= {
            i for i in claims_a if claims_a[i] != claims_b.get(i)}:
        errors.append("an expected change is absent")
    source = "- dbSNP %s (public domain (NCBI)), retrieved 2026-11-23T19:22:03Z"
    claim_lines = [V070S3_NOT_MEASURED % (label, gene) for label, gene, _text in V070S3_NEW_LINES.values()]
    links = [V070S3_LINKS % {"rsid": rs, "gene": V070S3_NEW_LINES[rs][1].lower(), "term": V070S3_TERMS[rs]}
             for rs in V070S3_APPROVED]
    removed, added_lines = _v070s3_delta(_v070s3_md_lines(md_a), _v070s3_md_lines(md_b))
    want_removed = ["  " + source % V070S3_DBSNP_BEFORE] + ["- " + t for t in changed_texts_a]
    want_added = (["  " + source % V070S3_DBSNP_AFTER] + ["- " + t for t in changed_texts_b]
                  + ["- " + line for line in claim_lines]
                  + ["  - " + text for _l, _g, text in V070S3_NEW_LINES.values()] + links * 2)
    if (removed, added_lines) != (sorted(want_removed), sorted(want_added)):
        errors.append("markdown")
    removed, added_lines = _v070s3_delta(_v070s3_page_lines(page_a), _v070s3_page_lines(page_b))
    plain = [re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", line)[2:] for line in links]
    want_removed = [source[2:] % V070S3_DBSNP_BEFORE] + changed_texts_a
    want_added = ([source[2:] % V070S3_DBSNP_AFTER] + changed_texts_b + claim_lines
                  + [text for _l, _g, text in V070S3_NEW_LINES.values()] + plain * 2)
    if (removed, added_lines) != (sorted(want_removed), sorted(want_added)):
        errors.append("html")
    hrefs = lambda page: re.findall(r'href="(https:[^"]*)"', page)  # noqa: E731
    want_hrefs = [u for line in links for u in re.findall(r"\((https:[^)]*)\)", line)] * 2
    if _v070s3_delta(hrefs(page_a), hrefs(page_b)) != ([], sorted(want_hrefs)):
        errors.append("html-links")
    return _result(errors, len(doc_b["findings"]))


@v070s3_gate("V070S3.merged_differences")
def _v070s3_merged_differences():
    merged, prior = read_panel(), v070s3_pre_merge_panel()
    sample = None
    for fixture in sorted(v070s3_frozen()["outputs"]):
        old, new = v070s3_outputs(fixture, prior), v070s3_outputs(fixture, merged)
        _clean(check_v070s3_differences(old, new), fixture)
        if fixture == "raw.release.synthetic.txt":
            sample = (old, new)
    old, new = sample

    def edited(edit):
        out = copy.deepcopy(new)
        out = [out[0], out[1], out[2], out[3]]
        edit(out)
        return check_v070s3_differences(old, tuple(out))
    first = next(c["claim_id"] for s in new[1]["sections"] for c in s["claims"] if c["claim_id"] in v070s3_claims(old[1]))

    def claim_text(out):
        v070s3_claims(out[1])[first][1]["text"] += " "
    _has(edited(claim_text), "changed-claim: " + first, "another changed claim")
    _has(edited(lambda out: out.__setitem__(2, out[2] + "\nOne more line.")), "markdown", "another report line")
    _has(edited(lambda out: out.__setitem__(3, out[3].replace("</ul>", "<li>More.</li>\n</ul>", 1))), "html",
         "another page line")
    return True


# ---- C3: the alleles of the three carriers, their states and placement (sheet section 2.3; r462 F10) -----------------
# rsid: (accession of the staged build input, reference, effect allele, declared alternates)
V070S3_ALLELES = {
    "rs1801152": ("NC_000012.11", "G", "T", ["A", "C", "T"]),
    "rs80338737": ("NC_000015.9", "C", "T", ["A", "T"]),
    "rs62653012": ("NC_000001.10", "T", "C", ["C"]),
}
V070S3_GENOTYPES = {  # rsid: {expected kind: genotypes}
    "rs1801152": {"reference": "GG", "no-effect": "GA AA CC AC", "het": "GT TA TC", "hom": "TT", "nocall": "00"},
    "rs80338737": {"reference": "CC", "no-effect": "AA CA", "het": "CT TA", "hom": "TT", "uninterpretable": "GG CG",
                   "nocall": "00"},
    "rs62653012": {"reference": "TT", "het": "TC", "hom": "CC", "uninterpretable": "GG GT AA", "nocall": "00"},
}
V070S3_TIER = (" Evidence tier: established, from ClinVar's review level: ClinVar lists this record as Pathogenic with "
               "three review stars (reviewed by expert panel); this is a review level, not a count of independent "
               "studies.")
V070S3_STATES = {  # kind: (state, zygosity, sentence after "<label> (<gene>): ")
    "reference": ("covered_reference", "hom_ref", "no copy of the effect allele was found in the genotype at this position."),
    "no-effect": ("covered_reference", "hom_ref", "no copy of the effect allele was found in the genotype at this position."),
    "het": ("detected", "het", "one copy of the effect allele {effect} was detected (carrier status for {label}; one copy "
                               "is not the condition itself)." + V070S3_TIER),
    "hom": ("detected", "hom_alt", "two copies of the effect allele {effect} were detected (carrier status refers to one "
                                   "copy; this report does not diagnose {label})." + V070S3_TIER),
    "uninterpretable": ("covered_uninterpretable", "unknown",
                        "this position was measured, but the call could not be interpreted, so no genotype is given."),
    "nocall": ("covered_nocall", "unknown",
               "this position is on the array, but the array returned no call, so no genotype is available."),
    "absent": ("not_covered", None, "this marker was not measured by this array. That gives no information about "
                                    "whether the effect allele is present."),
}
V070S3_PLAIN_CITES = ["state", "condition", "rsid", "gene", "effect_allele"]
V070S3_DETECTED_CITES = ["state", "call.zygosity", "result_type", "effect_allele", "condition", "evidence.association",
                         "evidence.clinvar.significance", "evidence.clinvar.review_stars",
                         "evidence.clinvar.review_status_text"]


def v070s3_built_finding(panel, rows):
    """(findings document, template report) of invented rows (rsid, chromosome, position, two letters)."""
    annotate, run, _validate_report, _caveats = r256_modules()
    lines = ["#Invented synthetic raw data for a test; not a real person.",
             "#Data was collected using AncestryDNA array version: TESTARRAY-1",
             "#using human reference build 37.1 coordinates.", "rsid\tchromosome\tposition\tallele1\tallele2"]
    lines += ["%s\t%s\t%d\t%s\t%s" % (rsid, chromosome, position, pair[0], pair[1])
              for rsid, chromosome, position, pair in rows]
    with tempfile.TemporaryDirectory(prefix="v070s3-matrix-") as directory:
        path = os.path.join(directory, "raw.txt")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
        doc = annotate.build_findings(path, panel, annotate.load_aliases(ALIASES_PATH))
    _require("the matrix folder is removed", not os.path.exists(directory))
    doc["provenance"]["generated_at"] = R256_FIXED_AT
    return doc, run.template_ir(doc, "0" * 64)


def v070s3_require_state(doc, ir, rsid, kind, label_of_case):
    gene, label = V070S3_CARRIERS[rsid][0], V070S3_CARRIERS[rsid][1]
    state, zygosity, sentence = V070S3_STATES[kind]
    finding = v070s3_finding(doc, rsid)
    got = (finding["state"], finding["call"].get("zygosity"))
    _require("%s: %r" % (label_of_case, got), got == (state, zygosity))
    claim = v070s3_claims(ir)["cl_" + finding["finding_id"][2:]][1]
    effect = V070S3_ALLELES[rsid][2]
    want = "%s (%s): %s" % (label, gene, sentence.format(effect=effect, label=label))
    _require("%s: the carrier sentence %r" % (label_of_case, claim["text"]), claim["text"] == want)
    cited = [c["field_path"] for c in claim["citations"]]
    _require("%s: the citations %r" % (label_of_case, claim["citations"]),
             {c["finding_id"] for c in claim["citations"]} == {finding["finding_id"]}
             and cited == (V070S3_DETECTED_CITES if state == "detected" else V070S3_PLAIN_CITES))
    _require("%s: the caution stands only on a detected copy" % label_of_case,
             (V070S3_CONFIRM in finding["caveats"]) == (state == "detected") and V070S3_RARE not in finding["caveats"]
             and finding["confidence"]["array_reliability"]["rarity_class"] == "unknown")


@v070s3_gate("V070S3.allele_matrix")
def _v070s3_allele_matrix():
    panel = read_panel()
    by_id = {v["rsid"]: v for v in panel["variants"]}
    _require("the panel holds the three carriers", set(V070S3_ALLELES) <= set(by_id))
    staged = _v070s2_staged()["build_inputs"]
    for rsid, (accession, reference, effect, alternates) in V070S3_ALLELES.items():
        _gene, _label, chromosome, position = V070S3_CARRIERS[rsid][:4]
        entry = by_id[rsid]
        _require("%s: the pinned locus and alleles" % rsid,
                 (entry["chromosome"], entry["position"], entry["reference_allele"], entry["effect_allele"],
                  entry["alternate_alleles"], entry["alternate_allele"], staged[rsid]["accession"])
                 == (chromosome, position, reference, effect, alternates, effect, accession))
        for kind, genotypes in V070S3_GENOTYPES[rsid].items():
            for pair in genotypes.split():
                doc, ir = v070s3_built_finding(panel, [(rsid, chromosome, position, pair)])
                v070s3_require_state(doc, ir, rsid, kind, "%s %s" % (rsid, pair))
        doc, ir = v070s3_built_finding(panel, [("rs1800562", "6", 26093141, "GG")])
        v070s3_require_state(doc, ir, rsid, "absent", rsid + " with no row")
    return True


@v070s3_gate("V070S3.placement")
def _v070s3_placement():
    panel = read_panel()
    _require("the panel holds the three carriers", set(V070S3_ALLELES) <= {v["rsid"] for v in panel["variants"]})
    for rsid, (_accession, reference, effect, _alternates) in V070S3_ALLELES.items():
        chromosome, position = V070S3_CARRIERS[rsid][2:4]
        wrong = "5" if chromosome != "5" else "6"
        het, ref_ref = reference + effect, reference + reference
        cases = (
            ("another chromosome, nothing at the locus", [(rsid, wrong, position, het)], "absent", "high",
             ["rsID present in file on a different chromosome; not matched",
              "panel locus (rsID+position) not present in file manifest"]),
            ("another chromosome, a row at the locus", [(rsid, wrong, position, het),
                                                        ("rs9999999", chromosome, position, ref_ref)],
             "reference", "medium", ["rsID present in file on a different chromosome; not matched",
                                     "matched by position; rsID absent from file"]),
            ("another position", [(rsid, chromosome, position + 857, het)], "het", "medium",
             ["rsID and chromosome agree with dbSNP snapshot", "file build GRCh37 matches panel build GRCh37",
              "position differs from snapshot"]),
            ("found by position only", [("rs9999998", chromosome, position, het)], "het", "medium",
             ["matched by position; rsID absent from file"]),
        )
        for label, rows, kind, level, basis in cases:
            doc, ir = v070s3_built_finding(panel, rows)
            v070s3_require_state(doc, ir, rsid, kind, "%s %s" % (rsid, label))
            got = v070s3_finding(doc, rsid)["confidence"]["annotation_mapping"]
            _require("%s, %s: %r" % (rsid, label, got), got == {"level": level, "basis": basis})
        # the reference-state finding holds no gnomAD link, so no reference letter is witnessed: the sentence stays the
        # conservative zero-effect one
        doc, ir = v070s3_built_finding(panel, [(rsid, chromosome, position, ref_ref)])
        v070s3_require_state(doc, ir, rsid, "reference", rsid + " REF/REF")
        finding = v070s3_finding(doc, rsid)
        _require("%s: no gnomAD link: %r" % (rsid, finding["references"]),
                 "gnomad" not in json.dumps(finding["references"]).lower())
    return True


@v070s3_gate("V070S3.unheld_record_is_the_panel")
def _v070s3_unheld_record():
    """I3: the three identities of the record are exactly the panel entries with no held frequency."""
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    content = importlib.import_module("content")

    def problems(record):
        panel = {v["rsid"]: (v["chromosome"], v["position"], v["effect_allele"])
                 for v in read_panel()["variants"] if v.get("gnomad_af") is None}
        return record != panel
    record = content.UNHELD_FREQUENCY_CARRIERS
    _require("the record and the panel entries with no frequency differ", not problems(record))
    for index, value in enumerate(("13", 1, "A")):
        changed = list(record["rs1801152"])
        changed[index] = value
        _require("a changed field %d of the record is caught" % index,
                 problems(dict(record, rs1801152=tuple(changed))))
    return True


V070S3_T10_SENTENCE = (
    "For a saved PDF, `text line N` counts, from 1, the non-empty lines of the output of `pdftotext -layout` (poppler "
    "26.12.0), a line feed or a form feed ending a line, with each line trimmed; `text lines N-M` is an inclusive range "
    "whose passage is those lines joined by one space. The passage sha256 of such a row is the SHA-256 of the UTF-8 "
    "bytes of that passage, with no trailing newline and without the case folding and word reduction above.")


@v070s3_gate("V070S3.t10_pdf_rule")
def _v070s3_t10_pdf_rule():
    text = read_doc()
    section = text[text.index("### T10 Explanation texts"):text.index("### T11 Direction table")]
    intro = " ".join(section[:section.index("| text id |")].split())
    _require("the T10 introduction states the rule of a PDF line", intro.count(V070S3_T10_SENTENCE) == 1)
    return True


# Frozen on the pre-merge tip (the panel of before the three carriers), by the helpers above; the file is pinned here.
V070S3_PRE_REL = "fixtures/v070.premerge.digests.json"
V070S3_PRE_SHA256 = "e3709feeb5eeb5ac04bee11acb655db0c2edae4ca3e43a8375d8e9317fa03a66"


def v070s3_frozen():
    data = _r255_file_bytes(V070S3_PRE_REL)
    _require("the frozen digests file is the pinned one", hashlib.sha256(data).hexdigest() == V070S3_PRE_SHA256)
    return json.loads(data)


if __name__ == "__main__":
    sys.exit(main())
