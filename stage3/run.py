#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 ctkolb
"""Stage 3: synthesize a report from findings.json.

Default endpoint is a LOCAL Ollama model, so nothing leaves the machine:

    python stage3/run.py findings.json --model qwen2.5:14b-instruct -o report.md

The ONLINE path (OpenRouter) is opt-in and requires an explicit acknowledgment
flag; it warns about exactly what is transmitted:

    python stage3/run.py findings.json --endpoint openrouter \
        --model qwen/qwen-... --accept-privacy-risk -o report.md

Two narration modes:
  skeleton (default)  Code owns the structure, citations, caveats, and
                      contradiction text. The model only writes one sentence per
                      claim. Smaller, faster, far harder to violate the rules.
  full                The model authors the entire report IR. Higher ceiling,
                      more failure modes (use for strong models).

If the model fails, a deterministic template report (Option C) is rendered.
"""
import argparse
import copy
import hashlib
import json
import locale
import os
import re
import sys
from datetime import datetime, timezone

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, "..", "tools"))

import llm  # noqa: E402
import render_html  # noqa: E402
import prompt  # noqa: E402
import validate_report  # noqa: E402
import content  # noqa: E402
from caveats import CAVEAT_REGISTRY, PLACED_CAVEAT_IDS  # noqa: E402
from render_report import render  # noqa: E402
from prompts import (GUIDELINE_TOPICS, GUIDELINES, PGX_DRUG_SENTENCE, PHENOTYPE_TERMS, PROMPT_KINDS, TOPICS,  # noqa: E402
                     confirmed_drugs, drugs_phrase, pgf_02u_text, words)
# DP-16, PGX-20 (r254 item 1 d): the closed frames and the claim sentences they reuse live in tools/prompts.py, so the
# template here and the validator's closed-frame equality build a frame by one code path.
from prompts import (  # noqa: E402,F401
    _citation, _label, _gene_seg, GNOMAD_VARIANT_URL, finding_reference_allele, reference_claim_provable,
    coverage_sentence, _detected_core, _tier_clinvar, _detected_citations, _plain_citations, _x_detected_core,
    DP_QUESTION, DP_SOURCE, DP_SCOPE, DP_NS1, DP_FRAME_KINDS, prompt_registry_text, _prompt_detected_core,
    discussion_prompt_claim, PGX_SCOPE, PGX_MARKER_ONLY, PGX_MARKER_ONLY_ONE, AS_HEMIZYGOUS, AS_UNCOUNTED,
    PGX_REASONS, PGX_FIELDS, _pgx_alleles, _pgx_term_printed, _pgx_allele_statement, _pgx_reason, pgx_gene_claim,
    pgx_missing_claim, new_type_claim, required_caveats, RESULT_TYPE_SECTIONS, STATE_ORDER, LEGACY_DETECTED_TITLE,
    DETECTED_SECTION_ID, cx_claims, detected_first_section, resolved_list, INDEX_SECTION_ID, medicine_index_section)

SECTION_ORDER = [
    ("detected", LEGACY_DETECTED_TITLE),
    ("covered_reference", "On the array, reference genotype"),
    ("covered_nocall", "On the array, no call"),
    ("covered_uninterpretable", "On the array, uninterpretable"),
    ("not_covered", "Not measured by this array"),
    ("not_assayable", "Not accessible to this assay"),
]

PRIVACY_WARNING = """\
You are about to send derived genetic findings to an ONLINE model (OpenRouter).
What leaves this machine: the contents of findings.json for the curated panel
only — including each variant's state (e.g. detected / not measured), zygosity,
and evidence — plus a hash binding, minus the raw allele letters and the raw
file fingerprint (both are withheld by default). The raw DNA file and all
unpaneled positions never leave. The request and response may be retained by the
model provider. Re-run with --accept-privacy-risk to acknowledge and proceed, or
omit --endpoint openrouter to use a local model.\
"""

SKELETON_SYSTEM = """\
You narrate structured genomic findings in plain English. You do not compute or
interpret anything; you turn supplied facts into one sentence per claim.

This is ARRAY GENOTYPING, not sequencing. Say "the array" or "genotyping"; never
say "sequencing", "sequenced", or "whole genome".

Rules:
- Return ONLY a JSON object mapping each claim_id to one sentence.
- Use only the facts given for that claim. Do not add findings, variants, or
  conditions that are not present.
- Do not use any digits (0-9); write numbers as words (e.g. "two-star").
- Follow the state exactly:
  * detected: the variant was detected. You may mention zygosity, gene,
    condition, and evidence.
  * covered_reference: this position is on the array and no copy of the effect
    or variant allele was found. Do NOT say the variant is present or detected,
    and do NOT say the genotype is the reference genotype.
  * covered_nocall: this position is on the array but genotyping returned no call.
  * covered_uninterpretable: this position was measured but the alleles could not
    be interpreted. Do NOT say the variant was detected.
  * not_covered: this marker was not measured by the array. Do NOT say the
    variant is absent or that the person does not have it.
  * not_assayable: this locus cannot be assessed from array data.
- Do not give advice, recommendations, or instructions.
- Do not use definitive, confirmed, proven, guaranteed, or causal language.
"""


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(65536), b""):
            h.update(block)
    return h.hexdigest()


# --- readable claim wording (ticket 4A-1; C-1/C-3 + ADDENDUM A-3/A-4/A-7) ----
# Numbers are always words so validator rule R1 holds; every sentence cites the
# finding fields it uses so rule 7 holds. Nothing here is model-authored.
TIER_WORDS = {
    "established": "established",
    "replicated": "replicated",
    "single_study": "single study",
    "conflicting": "conflicting",
    "none": "none",
    "unknown": "unknown",
}

RESULT_TYPE_LABELS = {"carrier_status": "carrier status", "risk_association": "association",
                      "discussion_prompt": "discussion prompt",
                      "pgx_gene": "pharmacogenomic result", "trait": "trait"}
# The result types of the discussion-prompt and pharmacogenomics contracts (DP-3).
NEW_RESULT_TYPES = ("discussion_prompt", "pgx_gene")
MEASURED_STATES = ("detected", "covered_reference")
NOT_MEASURED_STATES = ("not_covered", "not_assayable")
NOCALL_STATES = ("covered_nocall", "covered_uninterpretable")
# Sections whose claims are never model-narrated (the skeleton keeps their text).
# PGX-23, DP-25 (r217-F6): the two new-type sections are code-owned and never sent to a model.
NON_STATE_SECTIONS = ("s_summary", "s_discussion_prompts", "s_pgx", INDEX_SECTION_ID)  # RD-88: never sent


def reference_claim_violations(findings, ir):
    """G-3 (R151-F3): model text may not claim a reference genotype for a covered_reference
    finding whose genotype is not shown to be two reference alleles. One ("G3", message)
    per offending claim; the message names the claim_id so skeleton mode can revert it."""
    unprovable = {f["finding_id"] for f in findings.get("findings", [])
                  if f.get("state") == "covered_reference" and not reference_claim_provable(f)}
    errors = []
    for sec in (ir.get("sections") or []) if isinstance(ir, dict) else []:
        for cl in sec.get("claims") or []:
            cited = {c.get("finding_id") for c in cl.get("citations") or [] if isinstance(c, dict)}
            text = cl.get("text")
            if cited & unprovable and isinstance(text, str) and "reference" in text.lower():
                errors.append(("G3", f"{sec.get('section_id')}/{cl.get('claim_id')}: claims a "
                                     f"reference genotype for a call not shown to be two "
                                     f"reference alleles"))
    return errors


def check_report(findings_path, report, findings, approved=None, route=None):
    """validate_report.check plus the stage-3 reference-claim guard (G-3)."""
    errors, info = validate_report.check(findings_path, report, findings=findings, approved=approved, route=route)
    return list(errors) + reference_claim_violations(findings, report), info


def evidence_clause(f):
    """A3 wording for the evidence tier, attributed to its source."""
    evidence = f.get("evidence") or {}
    association = evidence.get("association")
    clinvar = _tier_clinvar(f)
    if clinvar:
        tier = TIER_WORDS.get(association, association or "unknown")
        stars = clinvar.get("review_stars")
        stars_word = words(stars) if isinstance(stars, int) else "an unknown number of"
        return (f"Evidence tier: {tier}, from ClinVar's review level: ClinVar lists this record "
                f"as {clinvar.get('significance')} with {stars_word} review stars "
                f"({clinvar.get('review_status_text')}); this is a review level, not a count of "
                f"independent studies.")
    if association in (None, "unknown"):
        return "No evidence tier is recorded for this marker."
    tier = TIER_WORDS.get(association, association)
    if f.get("result_type") == "trait":
        if evidence.get("route") == "non_gwas":  # RC-6.2: the non-GWAS route says so
            return f"Evidence tier: {tier}, from published clinical and functional studies."
        return f"Evidence tier: {tier}, from the GWAS Catalog association count."
    return f"Evidence tier: {tier}."


def association_sentence(f):
    """A4: every detected risk_association/trait ends with this exact sentence."""
    condition = f.get("condition") or _label(f)
    if f.get("result_type") == "trait":
        return (f"This is a statistical association with {condition} in published studies; it is "
                f"not a measurement of {condition} and not a diagnosis.")
    return f"This is an association with {condition}; this report does not diagnose the condition."


class ReportRefused(ValueError):
    """r255 (ADJ-A): the template or a frame builder refuses a finding. `main` prints the one message (it names the finding
    id), writes nothing and exits 1. A ValueError subclass, so every caller that caught the refusal still does."""


def readable_claim(f, inferred_sex=None):
    if f.get("result_type") in NEW_RESULT_TYPES:
        try:
            return new_type_claim(f, inferred_sex)
        except ReportRefused:
            raise
        except (ValueError, KeyError, TypeError, AttributeError, IndexError) as exc:
            fid = f.get("finding_id")
            if isinstance(exc, ValueError) and repr(fid) in str(exc):
                raise ReportRefused(str(exc)) from None
            detail = str(exc) if isinstance(exc, ValueError) else "a field the frame needs is missing or malformed (%s)" \
                % type(exc).__name__
            raise ReportRefused(f"finding {fid!r} ({f.get('result_type')}): {detail}") from None
    if f["state"] == "detected":
        text = _detected_core(f) + " " + evidence_clause(f)
        if f.get("result_type") in ("risk_association", "trait"):
            text += " " + association_sentence(f)
        citations = _detected_citations(f)
    else:
        text = coverage_sentence(f)
        citations = _plain_citations(f)
    return {"claim_id": "cl_" + f["finding_id"][2:], "text": text, "citations": citations}


# F-10 (r260): in a document that holds a finding of a new result type, a Summary count says what it counts: the total
# counts findings, and the two new types count discussion prompts and gene results (a gene result stands for several
# defining markers, so "markers" would misstate the unit). A document without one keeps "curated marker" and
# "<label> marker" byte for byte.
NEW_TYPE_COUNT_NOUNS = {"discussion_prompt": "discussion prompt", "pgx_gene": "pharmacogenomic gene result", None: "finding"}


def _count_claim(group, claim_id, label, singular=None):
    measured = sum(1 for f in group if f["state"] in MEASURED_STATES)
    not_measured = sum(1 for f in group if f["state"] in NOT_MEASURED_STATES)
    nocall = sum(1 for f in group if f["state"] in NOCALL_STATES)
    if singular is None:
        singular = f"{label} marker" if label else "curated marker"
    noun = singular + ("" if len(group) == 1 else "s")
    verb = "was" if len(group) == 1 else "were"
    text = (f"{words(len(group))} {noun} {verb} examined: {words(measured)} "
            f"{'was' if measured == 1 else 'were'} measured, {words(not_measured)} "
            f"{'was' if not_measured == 1 else 'were'} not measured, and {words(nocall)} "
            f"returned no call or an uninterpretable result.")
    return {"claim_id": claim_id, "text": text,
            "citations": [_citation(f["finding_id"], "state") for f in group]}


def _summary_section(findings):
    fs = findings["findings"]
    claims = []
    new_type = any(f.get("result_type") in NEW_RESULT_TYPES for f in fs)
    for result_type, _title, _sid in RESULT_TYPE_SECTIONS:
        group = [f for f in fs if f.get("result_type") == result_type]
        if group:
            noun = NEW_TYPE_COUNT_NOUNS[result_type] if new_type and result_type in NEW_RESULT_TYPES else None
            claims.append(_count_claim(group, f"cl_summary_{result_type}",
                                       RESULT_TYPE_LABELS[result_type], noun))
    if fs:
        claims.append(_count_claim(fs, "cl_summary_total", None, NEW_TYPE_COUNT_NOUNS[None] if new_type else None))
    provenance = findings.get("provenance") or {}
    version, build = provenance.get("array_version"), provenance.get("genome_build")
    # The array version is carried verbatim in each finding's coverage.source, so
    # the claim can cite it without citing the provenance block (rule 7).
    anchor = next((f for f in fs if (f.get("coverage") or {}).get("source")), None)
    if anchor is None and fs:
        anchor = fs[0]
    if anchor is not None and version:
        text = f"This report reads array version {version}"
        if build:
            text += f" against build {build}"
        claims.append({"claim_id": "cl_summary_input",
                       "text": text + ".",
                       "citations": [_citation(anchor["finding_id"], "coverage.source")]})
    if anchor is not None:
        claims.append({"claim_id": "cl_summary_coverage",
                       "text": "The array covers a tiny fraction of the genome.",
                       "citations": [_citation(anchor["finding_id"], "state")]})
    if fs and not any(f.get("result_type") == "trait" for f in fs):
        citations = [_citation(f["finding_id"], "result_type")
                     for f in fs if f.get("result_type")]
        if not citations:
            citations = [_citation(fs[0]["finding_id"], "state")]
        claims.append({"claim_id": "cl_summary_zero_traits",
                       "text": "This release panel contains no trait markers.",
                       "citations": citations})
    return {"section_id": "s_summary", "title": "Summary", "claims": claims,
            "caveat_ids": required_caveats(fs)}


def _legacy_claim(f, state):
    label = f.get("rsid") or f.get("gene") or "locus"
    gene = f.get("gene") or "unknown gene"
    return {
        "claim_id": "cl_" + f["finding_id"][2:],
        "text": f"{label} ({gene}): state is {state}.",
        "citations": [{"finding_id": f["finding_id"], "field_path": "state"}],
    }


def _legacy_sections(fs):
    """Today's state-based sections, unchanged (legacy findings keep them)."""
    by_state = {}
    for f in fs:
        by_state.setdefault(f["state"], []).append(f)
    sections = []
    for state, title in SECTION_ORDER:
        group = by_state.get(state, [])
        if not group:
            continue
        sections.append({
            "section_id": "s_" + state,
            "title": title,
            "claims": [_legacy_claim(f, state) for f in group],
            "caveat_ids": required_caveats(group),
        })
    return sections


def _contradiction_sections(findings):
    sections = []
    for c in findings.get("contradictions", []):
        cited = [f for f in findings["findings"] if f["finding_id"] in c["finding_ids"]]
        # The renderer prints the contradiction description from findings.json, so
        # this section carries no duplicate claim; it only signals reporting.
        sections.append({
            "section_id": "s_" + c["contradiction_id"],
            "title": "Contradictions",
            "claims": [],
            "caveat_ids": required_caveats(cited),
            "contradiction_ids": [c["contradiction_id"]],
        })
    return sections


def refuse_unknown_result_types(fs):
    """DP-8 (C-34): a finding whose result_type has no report section is refused, never
    skipped. The Summary's all-findings citation does not count as a section."""
    known = {result_type for result_type, _title, _sid in RESULT_TYPE_SECTIONS}
    for f in fs:
        if "result_type" in f and f["result_type"] not in known:
            raise ReportRefused(f"finding {f.get('finding_id')!r} has result_type "
                                f"{f['result_type']!r}, which has no report section")


def _release_sections(findings, approved):
    """Result type first, state second (C-2): no section mixes result types. Before them stands the list of detected
    results (RD-40), and after each main claim the cx_ claims that the approved list allows (RD-3)."""
    fs = findings["findings"]
    refuse_unknown_result_types(fs)
    approved = resolved_list(findings, approved)
    order = {state: i for i, state in enumerate(STATE_ORDER)}
    sections = [_summary_section(findings)]
    for result_type, title, section_id in RESULT_TYPE_SECTIONS:
        group = [f for f in fs if f.get("result_type") == result_type]
        if not group:
            continue
        group = sorted(group, key=lambda f: order.get(f["state"], len(order)))
        caveat_ids = required_caveats(group)
        if result_type in NEW_RESULT_TYPES:
            # PGX-21, DP-22 (r217-F7): a new-type section carries every registered caveat its findings carry, and
            # always prompt_scope (r245 item 3).
            by_text = {text: key for key, text in CAVEAT_REGISTRY.items()}
            # the rare caution comes from required_caveats alone: only a detected rare result calls for it
            caveat_ids = sorted(set(caveat_ids) | {"prompt_scope"} | {by_text[c] for f in group for c in f.get("caveats", ())
                                                                    if c in by_text and by_text[c] != "rare_ppv"})
        claims = []
        for f in group:
            claims.append(readable_claim(f, (findings.get("provenance") or {}).get("inferred_sex")))
            claims += cx_claims(f, approved)
        if any(c["claim_id"].startswith("cx_frequency_") for c in claims):
            caveat_ids = sorted(set(caveat_ids) | {"frequency_scope"})  # RD-30
        section = {
            "section_id": section_id,
            "title": title,
            "claims": claims,
            "caveat_ids": caveat_ids,
        }
        due = content.section_scope_caveats(section, findings, full=False)  # RD-86, RD-97
        if due:
            section["caveat_ids"] = sorted(set(caveat_ids) | set(due))
        sections.append(section)
        if result_type == "pgx_gene":
            index = medicine_index_section(fs)  # RD-87: directly after s_pgx
            if index:
                sections.append(index)
    sections += _legacy_sections([f for f in fs if "result_type" not in f])
    sections += _contradiction_sections(findings)
    # RD-40: built last, so that a finding a frame refuses is refused with that frame's own message
    try:
        detected = detected_first_section(fs)
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        message = str(exc) if str(exc).startswith("finding ") else \
            "the list of detected results cannot be built (%s)" % type(exc).__name__
        raise ReportRefused(message) from None
    return [detected] + sections


def _given(approved):
    """The keyword for a list that was given; without one a call reads as it does for a command."""
    return {} if approved is None else {"approved": approved}


def template_ir(findings, findings_hash, approved=None):
    """Deterministic Option-C report IR built from findings alone.

    Release-format documents (any finding carries result_type) get the readable
    result-type sections; legacy documents keep today's state-based sections
    byte-for-byte.
    """
    fs = findings["findings"]
    provenance = findings.get("provenance")
    build = provenance.get("genome_build") if isinstance(provenance, dict) else None
    for f in fs:
        # D-F02: a result with no held frequency and without its warning is refused, on every route, before any call
        problem = content.unheld_caution_problem(f)
        if problem:
            raise ReportRefused(problem)
        # RD-86: so is a listed trait without its approved population record
        problem = content.population_record_problem(f, build)
        if problem:
            raise ReportRefused(content.population_record_message("finding %s" % f.get("finding_id"), problem))
    if any("result_type" in f for f in fs):
        sections = _release_sections(findings, approved)
    else:
        sections = _legacy_sections(fs) + _contradiction_sections(findings)

    return {
        "ir_version": "1.0.0",
        "report_id": "r_model",
        "generated_by": "template",
        "findings_hash": findings_hash,
        "sections": sections,
        "omitted_findings": [],
    }


# ---------------------------------------------------------------------------
# skeleton mode
# ---------------------------------------------------------------------------

def _state_claims(ir):
    for sec in ir["sections"]:
        if (sec["section_id"].startswith("s_c_") or sec["section_id"] in NON_STATE_SECTIONS
                or sec["section_id"] == DETECTED_SECTION_ID):
            continue
        for cl in sec["claims"]:
            if not validate_report.is_reserved_claim(cl):  # RD-6: never sent, blanked or reverted
                yield cl


def build_skeleton(findings, findings_hash, approved=None):
    """Return (skeleton with blank texts, fallback_text by claim_id)."""
    ir = template_ir(findings, findings_hash, **_given(approved))
    fallback = {}
    # G-3: a release covered_reference claim stays the code-owned sentence; it is not sent
    # to the model and model text cannot replace it.
    fixed = {f["finding_id"] for f in findings["findings"]
             if f.get("result_type") and f["state"] == "covered_reference"}
    for cl in _state_claims(ir):
        if cl["citations"][0]["finding_id"] in fixed:
            continue
        fallback[cl["claim_id"]] = cl["text"]
        cl["text"] = ""
    return ir, fallback


def skeleton_prompt(findings, ir, findings_hash):
    by_id = {f["finding_id"]: f for f in findings["findings"]}
    items = []
    for cl in _state_claims(ir):
        if cl["text"]:
            continue  # code-owned claim (G-3)
        fid = cl["citations"][0]["finding_id"]
        f = by_id[fid]
        items.append({
            "claim_id": cl["claim_id"],
            "rsid": f.get("rsid"),
            "gene": f.get("gene"),
            "condition": f.get("condition"),
            "state": f["state"],
            "zygosity": f.get("call", {}).get("zygosity"),
            "clinvar": _tier_clinvar(f),
            "association": f.get("evidence", {}).get("association"),
        })
    user = "\n".join([
        "Write one plain-English sentence for each claim below.",
        "Return ONLY a JSON object mapping claim_id to sentence.",
        "No digits. Use only the supplied facts. No advice.",
        "",
        json.dumps({"claims": items}, separators=(",", ":")),
    ])
    return [{"role": "system", "content": SKELETON_SYSTEM},
            {"role": "user", "content": user}]


def _unfenced(text):
    """The reply without a leading code fence."""
    t = text.strip()
    if t.startswith("```"):
        t = t.split("```", 2)[1]
        if t.startswith("json"):
            t = t[4:]
        t = t.strip()
    return t


# RD-79: what only code writes. A model reply that holds any of it is discarded whole.
RESERVED_WORD = re.compile(r"(?<![A-Za-z0-9_])(?:cx_|dl_|mi_)|s_detected_first|s_medicine_index|frequency_scope")
# The first path component as validate_report.split_path reads it: the name, with or without indexes
RESERVED_PATH = re.compile(r'"field_path"\s*:\s*"(?:direction|frequency|explanation)(?:\[\d+\])*(?=[".]|\Z)')
UNICODE_ESCAPE = re.compile(r"\\u([0-9a-fA-F]{4})")
SHORT_ESCAPE = re.compile(r"\\\\|\\[bfnrt]")  # an escaped backslash, matched as a pair, or a short escape


def _reserved_in(text):
    """True when `text` holds reserved content, as written or in a decoded key or value of it."""
    if RESERVED_WORD.search(text) or RESERVED_PATH.search(text):
        return True
    pairs = []

    def keep(found):  # every pair, so a doubled key is read before it collapses
        pairs.extend(found)
        return dict(found)
    try:
        todo = [json.loads(text, object_pairs_hook=keep)]
    except (ValueError, RecursionError):
        # No decoded text to read: a short escape such as \n is a break, so a reserved id behind it starts a word
        return bool(RESERVED_WORD.search(SHORT_ESCAPE.sub(" ", text)))
    for key, value in pairs:
        if (key == "field_path" and isinstance(value, str)
                and validate_report.split_path(value)[0] in content.CONTENT_FIELDS):
            return True
        todo += [key, value]
    while todo:
        item = todo.pop()
        if isinstance(item, str) and RESERVED_WORD.search(item):
            return True
        if isinstance(item, list):
            todo += item
    return False


def reserved_reply(raw):
    """True when the reply as received, the text inside its leading code fence, or either with its escapes decoded
    holds reserved content (RD-79)."""
    if not isinstance(raw, str):
        return False
    forms = [raw, _unfenced(raw)]
    forms += [UNICODE_ESCAPE.sub(lambda found: chr(int(found.group(1), 16)), form) for form in forms]
    return any(_reserved_in(form) for form in forms)


def parse_object(text):
    t = _unfenced(text)
    try:
        obj = json.loads(t)
        return obj if isinstance(obj, dict) else {}
    except (json.JSONDecodeError, TypeError):
        return {}


def merge_prose(ir, fallback, prose):
    used = fell_back = 0
    for cl in _state_claims(ir):
        cid = cl["claim_id"]
        if cid not in fallback:
            continue  # code-owned claim (G-3)
        text = prose.get(cid) if isinstance(prose, dict) else None
        if isinstance(text, str) and text.strip():
            cl["text"] = text.strip()
            used += 1
        else:
            cl["text"] = fallback[cid]
            fell_back += 1
    if used:
        ir["generated_by"] = "model"
    return used, fell_back


def revert_invalid(ir, fallback, errors):
    bad = set()
    for _, msg in errors:
        for cid in fallback:
            if cid in msg:
                bad.add(cid)
    for cl in _state_claims(ir):
        if cl["claim_id"] in bad:
            cl["text"] = fallback[cl["claim_id"]]
    if bad and all(cl["text"] == fallback.get(cl["claim_id"], cl["text"]) for cl in _state_claims(ir)):
        ir["generated_by"] = "template"
    return len(bad)


def parse_and_check(text, findings_path, findings, restore=False, approved=None, route=None):
    try:
        report = json.loads(text)
    except (json.JSONDecodeError, TypeError) as exc:
        return None, [("json", f"unparseable JSON: {exc}")]
    if isinstance(report, dict):
        report.pop("generated_by", None)  # only code labels a report as template-made
        if restore:
            restore_code_owned(report, findings, approved)
            place_code_caveats(report, findings)
    errors, _ = check_report(findings_path, report, findings, approved, route)
    return report, errors


def place_code_caveats(report, findings):
    """D-F02, F02, F06, RD-86, RD-97 (v0.7.0 S3): on the full route code places these caveats, never the model. In every
    document `rare_ppv` leaves a section that cites no detected rare or ultra_rare result. In every release document the
    placed ids also leave every model section and are added to each section whose citations call for them. A section of
    another shape is left for the validator to refuse."""
    if not isinstance(report.get("sections"), list):
        return
    release = any("result_type" in f for f in findings["findings"])
    for section in report["sections"]:
        if not isinstance(section, dict) or not isinstance(section.get("caveat_ids"), list):
            continue
        needs_confirm, no_rare = content.section_cautions(section, findings)
        if no_rare:
            section["caveat_ids"] = [c for c in section["caveat_ids"] if c != "rare_ppv"]
        if not release:
            continue
        dropped = ("array_confirm",) + content.SCOPE_CAVEAT_IDS
        section["caveat_ids"] = [c for c in section["caveat_ids"] if c not in dropped]
        if needs_confirm:
            section["caveat_ids"].append("array_confirm")
        section["caveat_ids"] += content.section_scope_caveats(section, findings, full=True)


def restore_code_owned(report, findings, approved=None):
    """DP-25, DP-33 (S4): after full narration of the filtered payload, put back what the model never saw. Every model
    section with the id of a new-type section is dropped, every model claim that cites a new-type finding is removed
    (the template text of that finding is in the restored section), and a new-type finding listed as omitted is
    unlisted; then the template's code-owned sections (s_discussion_prompts, s_pgx and the section of a contradiction
    that cites a new-type finding) are inserted verbatim, in template order, before the first model section that the
    template places after them. A document without a new-type finding is left untouched. Returns the number of model
    claims removed."""
    removed = prompt.new_type_ids(findings)
    if not removed or not isinstance(report.get("sections"), list):
        return 0
    template = template_ir(findings, report.get("findings_hash", ""), **_given(approved))
    owned_ids = set(validate_report.NEW_TYPE_SECTIONS.values())
    owned_ids |= {"s_" + c["contradiction_id"] for c in findings.get("contradictions", [])
                  if set(c.get("finding_ids") or ()) & removed}
    # RD-6: the main claims only; an accepted full-mode report has no reserved content
    owned = [dict(s, claims=[c for c in s["claims"] if not validate_report.is_reserved_claim(c)])
             for s in template["sections"] if s["section_id"] in owned_ids]
    dropped = 0
    sections = []
    for section in report["sections"]:
        if not isinstance(section, dict) or section.get("section_id") in owned_ids:
            continue
        claims = section.get("claims")
        if isinstance(claims, list):
            kept = [cl for cl in claims if not (isinstance(cl, dict) and any(
                isinstance(c, dict) and c.get("finding_id") in removed for c in cl.get("citations") or ()))]
            dropped += len(claims) - len(kept)
            section["claims"] = kept
        sections.append(section)
    order = [s["section_id"] for s in template["sections"]]
    for section in owned:
        later = set(order[order.index(section["section_id"]) + 1:])
        at = next((i for i, s in enumerate(sections) if s.get("section_id") in later), len(sections))
        sections.insert(at, copy.deepcopy(section))
    report["sections"] = sections
    if isinstance(report.get("omitted_findings"), list):
        report["omitted_findings"] = [o for o in report["omitted_findings"]
                                      if not (isinstance(o, dict) and o.get("finding_id") in removed)]
    return dropped


def narratable_violations(findings, errors):
    """DP-25: a repair request goes back to the model, so a violation that names a new-type finding, its claim, its
    gene or its section is reported without those names. D-F02, RD-86, RD-97: a violation that names a caveat code
    places, or holds its text, is replaced by one that names neither."""
    names = set()
    for f in findings.get("findings", []):
        if f.get("finding_id") in prompt.new_type_ids(findings):
            names |= {f["finding_id"], f["finding_id"][2:]}
            names |= {v for v in (f.get("gene"), f.get("rsid")) if isinstance(v, str) and v}
    names |= set(validate_report.NEW_TYPE_SECTIONS.values()) | set(validate_report.NEW_TYPE_SECTIONS)
    placed = PLACED_CAVEAT_IDS + tuple(CAVEAT_REGISTRY[key] for key in PLACED_CAVEAT_IDS)
    shown = []
    for code, msg in errors:
        if any(n in str(msg) for n in names):
            msg = "a code-owned section failed validation; do not write discussion-prompt or pharmacogenomic text"
        elif any(part in str(msg) for part in placed):
            msg = "a section failed validation on its caveat_ids; it must be a list of allowed caveat ids"
        shown.append((code, msg))
    return shown


MAX_VIOLATIONS_SHOWN = 20
MAX_VIOLATION_CHARS = 300


def print_template_violations(errors):
    """Show why the template report failed validation: one line per violation.

    Messages carry rule codes, section/claim/finding ids and the offending
    number or word, never a genotype; each is capped so a schema message cannot
    flood the terminal.
    """
    for code, msg in errors[:MAX_VIOLATIONS_SHOWN]:
        print(f"  {code}: {str(msg)[:MAX_VIOLATION_CHARS]}", file=sys.stderr)
    if len(errors) > MAX_VIOLATIONS_SHOWN:
        print(f"  ... and {len(errors) - MAX_VIOLATIONS_SHOWN} more", file=sys.stderr)


def _skeleton_route(report):
    """RD-83: a skeleton report with no model sentence is the template report."""
    return "skeleton" if report["generated_by"] == "model" else "template"


def run_skeleton(findings, findings_path, findings_hash, args, chat_kwargs, approved=None):
    base_ir, fallback = build_skeleton(findings, findings_hash, approved)
    messages = skeleton_prompt(findings, base_ir, findings_hash)
    attempts_used = 0
    attempt_violations = []
    prose_used = fell_back = 0
    accepted = None

    # DP-25 (S4): with no claim left to narrate (every claim is code-owned) no model client is called.
    for _ in range(args.attempts if fallback or not prompt.new_type_ids(findings) else 0):
        attempts_used += 1
        candidate = copy.deepcopy(base_ir)
        try:
            raw = llm.chat(messages=messages, **chat_kwargs)
        except Exception as exc:  # noqa: BLE001
            attempt_violations.append([f"request: {exc}"])
            break
        if reserved_reply(raw):  # RD-79: discarded whole, and no later request
            attempt_violations.append(["R13"])
            break
        prose = parse_object(raw)
        prose_used, fell_back = merge_prose(candidate, fallback, prose)
        errors, _ = check_report(findings_path, candidate, findings, approved, _skeleton_route(candidate))
        attempt_violations.append([c for c, _ in errors])
        if not errors:
            accepted = candidate
            break
        reverted = revert_invalid(candidate, fallback, errors)
        errors, _ = check_report(findings_path, candidate, findings, approved, _skeleton_route(candidate))
        attempt_violations.append([c for c, _ in errors])
        if not errors:
            accepted = candidate
            break
        attempt_violations[-1].append(f"reverted:{reverted}")

    if accepted is None:
        accepted = template_ir(findings, findings_hash, **_given(approved))
        errors, _ = validate_report.check(findings_path, accepted, findings=findings, approved=approved,
                                          route="template")
        if errors:
            print_template_violations(errors)
            raise SystemExit("template IR failed validation (bug)")
        return accepted, attempts_used, attempt_violations, True, 0, len(fallback)
    return accepted, attempts_used, attempt_violations, False, prose_used, fell_back


def main(argv=None, approved=None, html=None):
    """The command. `approved` is the content list of rule R13 for a caller in the same process (D9); no option,
    environment value or file name gives one, so a command reads the fixed list."""
    ap = argparse.ArgumentParser(description="Synthesize a report from findings.json.")
    ap.add_argument("findings")
    ap.add_argument("--endpoint", choices=["ollama", "openrouter"], default="ollama")
    ap.add_argument("--model", default="qwen2.5:14b")
    ap.add_argument("--mode", choices=["skeleton", "full"], default="skeleton")
    ap.add_argument("--attempts", type=int, default=3)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("-o", "--out", default="report.md")
    ap.add_argument("--template-only", action="store_true", help="skip the model; render the deterministic template")
    ap.add_argument("--print-payload", action="store_true", help="print the user payload and exit")
    ap.add_argument("--accept-privacy-risk", action="store_true")
    ap.add_argument("--send-alleles", action="store_true", help="online: include raw alleles (not recommended)")
    ap.add_argument("--keep-input-hash", action="store_true", help="online: include the raw file hash (not recommended)")
    args = ap.parse_args(argv)
    try:
        return _run_main(args, approved, html)
    except ReportRefused as exc:
        # r255 (ADJ-A): a finding the template refuses is one message and exit 1 in every mode; nothing is written
        # (the output files are written after the report is built)
        print(f"error: the report cannot be written: {exc}", file=sys.stderr)
        return 1


def _run_main(args, approved=None, html=None):
    with open(args.findings) as fh:
        findings = json.load(fh)
    findings_hash = sha256_file(args.findings)

    online = args.endpoint == "openrouter"
    redact_alleles = online and not args.send_alleles
    omit_input_hash = online and not args.keep_input_hash

    # DP-25, DP-33, PGX-23 (S4): every model payload is built from the filtered copy of the document (no discussion-prompt
    # or pharmacogenomic finding); the code-owned sections are restored after narration; nothing left, no model call.
    narratable = bool(prompt.narration_view(findings).get("findings"))
    # F-05 (r259, ADJ-A), F-02 (r260): a finding the template refuses is refused first on every route (ReportRefused: exit
    # 1, the finding named once, nothing printed or written, no model call), before the full routes filter the new-type
    # findings out and before any request is sent.
    template_ir(findings, findings_hash, **_given(approved))
    if args.print_payload:
        if args.mode == "skeleton":
            ir, _ = build_skeleton(findings, findings_hash, approved)
            msgs = skeleton_prompt(findings, ir, findings_hash)
        elif not narratable and prompt.new_type_ids(findings):
            print("nothing to narrate: every finding is code-owned, so no model payload is built", file=sys.stderr)
            return 0
        else:
            msgs = prompt.build_messages(findings, findings_hash,
                                         redact_alleles=redact_alleles, omit_input_hash=omit_input_hash)
        sys.stdout.write(msgs[1]["content"] + "\n")
        return 0

    if online and not args.accept_privacy_risk:
        print(PRIVACY_WARNING, file=sys.stderr)
        return 2

    prose_used = fell_back = 0
    if args.template_only:
        report = template_ir(findings, findings_hash, **_given(approved))
        errors, _ = validate_report.check(args.findings, report, findings=findings, approved=approved,
                                          route="template")
        if errors:
            print("template IR failed validation (bug):", file=sys.stderr)
            print_template_violations(errors)
            return 1
        attempts_used, attempt_violations, used_fallback = 0, [], True
    else:
        base, key, provider, headers = llm.resolve_endpoint(args.endpoint)
        if args.endpoint == "openrouter" and not key:
            print("error: OPENROUTER_API_KEY is not set", file=sys.stderr)
            return 2
        chat_kwargs = dict(base_url=base, api_key=key, model=args.model,
                           temperature=0.0, response_format={"type": "json_object"},
                           provider=provider, extra_headers=headers, seed=args.seed)

        if args.mode == "skeleton":
            report, attempts_used, attempt_violations, used_fallback, prose_used, fell_back = \
                run_skeleton(findings, args.findings, findings_hash, args, chat_kwargs, approved)
        elif not narratable and prompt.new_type_ids(findings):
            # DP-25: only code-owned findings: the template report, and no model client is called.
            report = template_ir(findings, findings_hash, **_given(approved))
            errors, _ = validate_report.check(args.findings, report, findings=findings, approved=approved,
                                              route="template")
            if errors:
                print("template IR failed validation (bug):", file=sys.stderr)
                print_template_violations(errors)
                return 1
            attempts_used, attempt_violations, used_fallback = 0, [], True
        else:
            messages = prompt.build_messages(findings, findings_hash,
                                             redact_alleles=redact_alleles, omit_input_hash=omit_input_hash)
            report, attempts_used, attempt_violations, used_fallback = \
                run_full(findings, args.findings, findings_hash, args, messages, chat_kwargs, approved)

    markdown = render(findings, report)
    notice_errors = validate_report.notice_violations(findings, markdown)
    if notice_errors:
        # DP-23 (S4): the Limitations notice rule is checked on the rendered report, however it was written; a failure is a
        # bug, and nothing is written.
        print("rendered report failed the notice rule (bug):", file=sys.stderr)
        print_template_violations(notice_errors)
        return 1
    # Test the encoding used by the existing text writer before publishing any file.
    try:
        markdown.encode(locale.getpreferredencoding(False))
    except UnicodeError as exc:
        print("error: the report text cannot be written in the encoding of this system "
              f"({type(exc).__name__}); no report file was written", file=sys.stderr)
        return 1
    if html is not None:
        try:
            page = render_html.write(render_html.blocks(findings, report))
            codes = render_html.check(page, findings, report, markdown)
        except Exception:
            codes = ["RD-67"]
        if codes:
            print(f"error: the HTML report failed its self-check ({', '.join(codes)}); no report file was written",
                  file=sys.stderr)
            return 1
        try:
            render_html.publish(html["path"], page.encode("utf-8"), html["force"])
        except OSError as exc:
            print(f"error: the HTML report could not be written ({type(exc).__name__}); no report file was written",
                  file=sys.stderr)
            return 1
    base_out = os.path.splitext(args.out)[0]
    ir_path = base_out + ".ir.json"
    run_path = base_out + ".run.json"
    with open(args.out, "w") as fh:
        fh.write(markdown)
    with open(ir_path, "w") as fh:
        json.dump(report, fh, indent=2)
    audit = {
        "endpoint": args.endpoint,
        "model": args.model if not args.template_only else None,
        "mode": args.mode,
        "findings_hash": findings_hash,
        "input_hash": findings.get("provenance", {}).get("input_hash"),
        "attempts_used": attempts_used,
        "attempt_violations": attempt_violations,
        "used_fallback": used_fallback,
        "prose_claims": prose_used,
        "fallback_claims": fell_back,
        "payload": {"redact_alleles": redact_alleles, "omit_input_hash": omit_input_hash},
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    with open(run_path, "w") as fh:
        json.dump(audit, fh, indent=2)

    if used_fallback:
        mode = "template (Option C)"
    else:
        mode = f"{args.mode}:{args.model} in {attempts_used} attempt(s)" + \
               (f", {fell_back} claim(s) fell back" if fell_back else "")
    if html is not None:
        print(f"wrote {html['path']}")
    print(f"wrote {args.out}, {ir_path}, {run_path}  [{mode}]")
    return 0


def run_full(findings, findings_path, findings_hash, args, messages, chat_kwargs, approved=None):
    attempts_used = 0
    attempt_violations = []
    report = None
    for _ in range(args.attempts):
        attempts_used += 1
        try:
            raw = llm.chat(messages=messages, **chat_kwargs)
        except Exception as exc:  # noqa: BLE001
            attempt_violations.append([f"request: {exc}"])
            break
        if reserved_reply(raw):  # RD-79: discarded whole, and no repair request
            attempt_violations.append(["R13"])
            break
        candidate, errors = parse_and_check(raw, findings_path, findings, restore=True, approved=approved,
                                            route="full")
        attempt_violations.append([c for c, _ in errors])
        if candidate is not None and not errors:
            report = candidate
            break
        messages = messages + [
            {"role": "assistant", "content": raw},
            {"role": "user", "content": prompt.repair_message(narratable_violations(findings, errors))},
        ]
    if report is None:
        report = template_ir(findings, findings_hash, **_given(approved))
        errors, _ = validate_report.check(findings_path, report, findings=findings, approved=approved,
                                          route="template")
        if errors:
            print_template_violations(errors)
            raise SystemExit("template IR failed validation (bug)")
        return report, attempts_used, attempt_violations, True
    return report, attempts_used, attempt_violations, False


if __name__ == "__main__":
    sys.exit(main())
