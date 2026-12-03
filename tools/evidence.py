# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 ctkolb
"""Shared evidence logic: condition normalization/matching, ClinVar selection,
and association-tier derivation.

Pure functions plus one JSON read (`load_aliases`); no network and no other I/O.
Both `tools/fetch_reference.py` and `tools/build_panel.py` import from here so a
single implementation owns each decision.
"""
import json
import os
import re

_ALIASES_DEFAULT = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "data", "condition_aliases.json"
)

CLINVAR_TIER = {4: "established", 3: "established", 2: "replicated", 1: "single_study"}


def norm_cond(text):
    """Lowercase, replace non [a-z0-9] with a space, collapse, strip."""
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", (text or "").lower())).strip()


def load_aliases(path=None):
    """Return the alias map; {} when the file is missing.

    Raises ValueError naming the key when a non-underscore group is not a list
    of strings, so a malformed hand-edited file fails loudly instead of being
    iterated character by character.
    """
    p = path or _ALIASES_DEFAULT
    if os.path.exists(p):
        with open(p) as fh:
            data = json.load(fh)
        for key, value in data.items():
            if key.startswith("_"):
                continue
            if not isinstance(value, list) or not all(isinstance(m, str) for m in value):
                raise ValueError(f"alias group {key!r} must be a list of strings")
        return data
    return {}


def _contains_word(haystack, needle):
    if not needle:
        return False
    return re.search(r"(?<![a-z0-9])" + re.escape(needle) + r"(?![a-z0-9])", haystack) is not None


def _alias_members(value):
    """Normalize a group value to a list of members without iterating a string.

    A bare string is treated as a one-element list; any other non-list value is
    ignored. Non-string entries are dropped.
    """
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [m for m in value if isinstance(m, str)]
    return []


def _condition_variants(condition, aliases):
    c = norm_cond(condition)
    variants = {c}
    for key, members in (aliases or {}).items():
        if key.startswith("_"):
            continue
        norm_key = norm_cond(key)
        norm_members = {norm_cond(m) for m in _alias_members(members)}
        if c == norm_key or c in norm_members:
            variants |= {norm_key} | norm_members
    return {v for v in variants if v}


def condition_matches(text, condition, aliases):
    """True iff any variant of `condition` occurs in `text` at a word boundary."""
    if not text or not condition:
        return False
    haystack = norm_cond(text)
    return any(_contains_word(haystack, v) for v in _condition_variants(condition, aliases))


def review_stars(status):
    """Map a ClinVar review-status string to the 0-4 star scale (None if unknown)."""
    s = (status or "").lower()
    if "practice guideline" in s:
        return 4
    if "expert panel" in s:
        return 3
    if "multiple submitters" in s and "no conflict" in s:
        return 2
    if "conflicting" in s:
        return 1
    if "single submitter" in s:
        return 1
    if "no assertion criteria" in s or not s:
        return 0
    return None


def sig_rank(sig):
    """Rank a ClinVar significance by disease relevance (not clinical confidence)."""
    s = (sig or "").lower()
    if "drug response" in s or "benign" in s or "protective" in s or s.strip() == "association":
        return 0
    if "pathogenic" in s and "conflicting" not in s:
        return 4
    if "risk factor" in s or "risk allele" in s:
        return 3
    if "conflicting" in s:
        return 2
    return 1


def select_clinvar(rows, condition, aliases):
    """Pick the ClinVar row most relevant to the curated condition.

    rows: [{'sig','review','phenotype'}]. Rows with empty sig are never
    candidates. Matched-first (D-M): when `condition` is truthy and at least one
    candidate's phenotype matches it, only the matched rows compete; otherwise
    all candidates compete. Within the competing rows the score is
    sig_rank*100 + (review_stars or 0); highest wins, first row wins exact ties.
    Returns the winning row dict or None.
    """
    candidates = []
    for r in rows or []:
        sig = (r.get("sig") or "").strip()
        if not sig:
            continue
        candidates.append(r)
    if condition:
        matched = [r for r in candidates if condition_matches(r.get("phenotype"), condition, aliases)]
        if matched:
            candidates = matched
    best, best_score = None, None
    for r in candidates:
        score = sig_rank(r["sig"]) * 100 + (review_stars(r.get("review")) or 0)
        if best_score is None or score > best_score:
            best_score, best = score, r
    return best


def clinvar_tier(significance, stars, result_type=None):
    """ClinVar association tier from a significance string and star count.

    A tier is derived only from a disease significance (G-1 group P) or, for a
    `risk_association` target (or a legacy caller with no `result_type`), from
    the risk factor group RF. Any other significance gives no tier, so a
    drug-response or protective record can never become "established"; a
    conflicting term keeps today's "conflicting".
    """
    group = significance_group(significance)
    if group == "CF":
        return "conflicting"
    if group == "P":
        return CLINVAR_TIER.get(stars)
    if group == "RF" and result_type in (None, "risk_association"):
        return CLINVAR_TIER.get(stars)
    return None


def gwas_tier(n):
    """GWAS association tier from a matching-study count."""
    if not n:
        return None
    return "replicated" if n >= 2 else "single_study"


def significance_group(term):
    """The G-1 significance group: case-insensitive prefix match, first hit wins.

    `P` pathogenic, likely pathogenic or a composite beginning with pathogenic;
    `B` benign or likely benign; `U` uncertain significance; `RF` risk factor or
    risk allele; `CF` an aggregate conflicting-classifications term; every other
    term is `AP`.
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
    return "AP"


# RC-6: the evidence route of a trait entry. `gwas` is the existing rule; `non_gwas` is the second way to meet
# the trait bar (docs/panel-curation.md, Replication) and is never mixed with it.
ROUTES = ("gwas", "non_gwas")


def derive_association(category, cv, gwas_n, cv_matched, result_type=None, route=None, groups=None):
    """Association tier per category (decision D-B).

    `cv` is the chosen ClinVar record (or None), `gwas_n` the matching GWAS
    study count (None counts as 0), and `cv_matched` whether the ClinVar
    phenotype matches the curated condition. `result_type` scopes the ClinVar
    tier rule (A-3). `category` of None is the legacy rule; `carrier` ignores
    GWAS; `trait` prefers GWAS and only falls back to a matched ClinVar record.

    `route` (RC-6) is None for every existing entry, which is the rule above
    unchanged. `gwas` (trait only) is that rule for a trait and ignores `groups`;
    `non_gwas` (trait only) derives the tier from `groups`, the number of
    independent non-GWAS groups of the T6 checker (two or more is replicated, one
    is single_study, none is unknown), and never reads GWAS or ClinVar. Any other
    route, or a route on another category, is a ValueError.
    """
    if route is not None:
        if route not in ROUTES:
            raise ValueError(f"unknown evidence route {route!r}")
        if category != "trait":
            raise ValueError(f"the {route} route is for the trait category, not {category!r}")
        if route == "non_gwas":
            return gwas_tier(groups) or "unknown"
    cv_tier = clinvar_tier(cv.get("significance"), cv.get("review_stars"), result_type) if cv else None
    n = gwas_n or 0
    if category == "carrier":
        return cv_tier or "unknown"
    if category == "trait":
        if n >= 1:
            return gwas_tier(n)
        if cv and cv_matched:
            return cv_tier or "unknown"
        return "unknown"
    return cv_tier or gwas_tier(n) or "unknown"


# --- RC-5: indel normalization (docs/rule-changes.md RC-5; pure, no network, no genome read) -----------
# The event-length bound is the rc5-bounds block of docs/rule-changes.md (an owner-accepted proposal, Q-18);
# tests/test_contracts.py pins the equality.
E_MAX = 50
_WINDOW_ID_RE = re.compile(r"refseq:([A-Z]{2}_[0-9]{6,9}\.[0-9]{1,3}):([1-9][0-9]*)-([1-9][0-9]*)")


def parse_window(record):
    """A pack window record {"id": "refseq:<accession>:<start>-<end>", "sequence": "<ACGT>"} as the window
    {"accession", "start", "seq"}, or None when it is not usable: a malformed id or sequence, or a sequence whose
    length is not end - start + 1. The sequence is only ever read from the pack, never fetched."""
    if not isinstance(record, dict):
        return None
    rid, seq = record.get("id"), record.get("sequence")
    if not isinstance(rid, str) or not isinstance(seq, str):
        return None
    m = _WINDOW_ID_RE.fullmatch(rid)
    if m is None or re.fullmatch(r"[ACGT]+", seq) is None:
        return None
    start, end = int(m.group(2)), int(m.group(3))
    if end < start or len(seq) != end - start + 1:
        return None
    return {"accession": m.group(1), "start": start, "seq": seq}


def trim_indel(ref, alt, pos):
    """The parsimonious form: trim the shared suffix, then the shared prefix (the position moves with the prefix)."""
    while ref and alt and ref[-1] == alt[-1]:
        ref, alt = ref[:-1], alt[:-1]
    while ref and alt and ref[0] == alt[0]:
        ref, alt, pos = ref[1:], alt[1:], pos + 1
    return ref, alt, pos


def canonical_indel(window, rec, e_max=E_MAX):
    """("ok", (kind, start, sequence)) or ("?", reason) for one record: trim, then left-align inside the window.

    `rec` has accession, pos, ref, alt; `window` is the parse_window shape. A window that fails RC-5.9 (the
    accession, the span of the record, a stop base inside it) is "no-reference-window"; a record whose reference
    allele differs from the window is "normalization-mismatch"; a delins or an event longer than `e_max` is "complex"."""
    if not window or window.get("accession") != rec.get("accession"):
        return "?", "no-reference-window"
    i0 = rec["pos"] - window["start"]
    if i0 < 0 or i0 + len(rec["ref"]) > len(window["seq"]):
        return "?", "no-reference-window"
    # RC-5.9 (iii): the stop base is read before the reference allele is compared, so an edge-truncated window is
    # missing even when the record's reference differs; the other outcomes keep their order (r212 F8)
    differs = window["seq"][i0:i0 + len(rec["ref"])] != rec["ref"]
    ref, alt, pos = trim_indel(rec["ref"], rec["alt"], rec["pos"])
    if bool(ref) == bool(alt):
        return "?", "normalization-mismatch" if differs else "complex"
    kind, seq_s = ("deletion", ref) if ref else ("insertion", alt)
    if len(seq_s) > e_max:
        return "?", "normalization-mismatch" if differs else "complex"
    i, seq = pos - window["start"], window["seq"]
    while True:
        if i == 0:  # no stop base inside the window: it may be truncated, so it counts as missing
            return "?", "no-reference-window"
        if seq[i - 1] != seq_s[-1]:
            break
        i -= 1
        seq_s = seq[i] + seq_s[:-1]
    if differs:
        return "?", "normalization-mismatch"
    return "ok", (kind, window["start"] + i, seq_s)


def _anchored_kind(rec):
    """The base placement rule: a record is a deletion or insertion only when it is left-anchored."""
    ref, alt = rec["ref"], rec["alt"]
    if len(ref) == 1 and len(alt) == 1:
        return "snv"
    if len(ref) > len(alt) >= 1 and ref.startswith(alt):
        return "deletion"
    if len(alt) > len(ref) >= 1 and alt.startswith(ref):
        return "insertion"
    return "complex"


def map_indel(window, rec, dbs, e_max=E_MAX):
    """(letter, reason) for two indel records of one marker: "D" or "I", or "?" with a reason.

    A pair equal as written and left-anchored by the base rule needs no window; any other pair is normalized
    against the window and must agree in kind and canonical form. SNV records are not an RC-5 case."""
    ta, tb = trim_indel(rec["ref"], rec["alt"], rec["pos"]), trim_indel(dbs["ref"], dbs["alt"], dbs["pos"])
    if len(rec["ref"]) == len(rec["alt"]) == 1 and len(dbs["ref"]) == len(dbs["alt"]) == 1:
        return "?", "not-an-indel"
    kinds = []
    for ref, alt, _ in (ta, tb):
        if bool(ref) == bool(alt) or len(ref or alt) > e_max:
            return "?", "complex"
        kinds.append("deletion" if ref else "insertion")
    if kinds[0] != kinds[1]:
        return "?", "kind-mismatch"
    letter = "D" if kinds[0] == "deletion" else "I"
    key = lambda r: (r.get("accession"), r["pos"], r["ref"], r["alt"])  # noqa: E731
    if key(rec) == key(dbs) and _anchored_kind(rec) in ("deletion", "insertion"):
        return letter, None
    ca, cb = canonical_indel(window, rec, e_max), canonical_indel(window, dbs, e_max)
    reasons = [c[1] for c in (ca, cb) if c[0] == "?"]
    if "no-reference-window" in reasons:
        return "?", "no-reference-window"
    if reasons:
        return "?", reasons[0]
    return (letter, None) if ca[1] == cb[1] else ("?", "normalization-mismatch")


def count_matching_studies(pairs, condition, aliases):
    """Distinct study ids whose trait matches `condition`.

    pairs: [(study_id, trait_text)]. When `condition` is falsy, count every
    distinct study id regardless of trait.
    """
    ids = set()
    for pair in pairs or []:
        study_id, trait = pair[0], pair[1]
        if not study_id:
            continue
        if not condition or condition_matches(trait, condition, aliases):
            ids.add(study_id)
    return len(ids)
