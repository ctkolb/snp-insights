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
import os
import sys
from datetime import datetime, timezone

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, "..", "tools"))

import llm  # noqa: E402
import prompt  # noqa: E402
import validate_report  # noqa: E402
from caveats import CAVEAT_REGISTRY, STATE_CAVEAT  # noqa: E402
from render_report import render  # noqa: E402
from prompts import (GUIDELINE_TOPICS, GUIDELINES, PGX_DRUG_SENTENCE, PHENOTYPE_TERMS, PROMPT_KINDS, TOPICS,  # noqa: E402
                     confirmed_drugs, drugs_phrase, pgf_02u_text, words)

SECTION_ORDER = [
    ("detected", "Detected variants"),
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


def required_caveats(findings_cited):
    keys = {"array_limits"}
    for f in findings_cited:
        if f["state"] in STATE_CAVEAT:
            keys.add(STATE_CAVEAT[f["state"]])
        if f.get("call", {}).get("strand") == "ambiguous":
            keys.add("strand_ambiguous")
        if f.get("call", {}).get("strand") == "resolved":
            keys.add("strand_resolved")  # RC-1.2: orientation set from public data, not from the array
        rarity = f.get("confidence", {}).get("array_reliability", {}).get("rarity_class")
        if rarity in ("rare", "ultra_rare") and f["state"] == "detected":
            keys.add("rare_ppv")
    return sorted(keys)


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

RESULT_TYPE_SECTIONS = (
    ("carrier_status", "Health-related: carrier status", "s_carrier_status"),
    ("risk_association", "Health-related: associations", "s_associations"),
    # DP-7: the two new result types, after the associations and before the traits.
    # A section renders only when a finding of its type exists.
    ("discussion_prompt", "Discussion prompts", "s_discussion_prompts"),
    ("pgx_gene", "Pharmacogenomics", "s_pgx"),
    ("trait", "Traits", "s_traits"),
)
RESULT_TYPE_LABELS = {"carrier_status": "carrier status", "risk_association": "association",
                      "discussion_prompt": "discussion prompt",
                      "pgx_gene": "pharmacogenomic result", "trait": "trait"}
# The result types of the discussion-prompt and pharmacogenomics contracts (DP-3).
NEW_RESULT_TYPES = ("discussion_prompt", "pgx_gene")
MEASURED_STATES = ("detected", "covered_reference")
NOT_MEASURED_STATES = ("not_covered", "not_assayable")
NOCALL_STATES = ("covered_nocall", "covered_uninterpretable")
# Order claims deterministically inside a result-type section.
STATE_ORDER = ("detected", "covered_reference", "covered_nocall",
               "covered_uninterpretable", "not_covered", "not_assayable")
# Sections whose claims are never model-narrated (the skeleton keeps their text).
# PGX-23, DP-25 (r217-F6): the two new-type sections are code-owned and never sent to a model.
NON_STATE_SECTIONS = ("s_summary", "s_discussion_prompts", "s_pgx")


def _citation(finding_id, field_path):
    return {"finding_id": finding_id, "field_path": field_path}


def _label(f):
    return f.get("condition") or f.get("rsid") or f.get("gene") or "locus"


def _gene_seg(f):
    gene = f.get("gene")
    if gene and f.get("result_type") in NEW_RESULT_TYPES and _label(f) == gene:
        return ""  # owner D-5 (r245 item 4): a new-type label that falls back to the gene does not repeat it
    return f" ({gene})" if gene else ""


GNOMAD_VARIANT_URL = "https://gnomad.broadinstitute.org/variant/"


def finding_reference_allele(f):
    """The reference allele as recorded in the finding's own code-built gnomAD link, or None.

    The findings schema carries no reference allele; tools/references.py builds the gnomAD
    link from the panel's chromosome, position and reference allele, so the link for this
    finding's own locus is the code-owned record of it.
    """
    prefix = f"{GNOMAD_VARIANT_URL}{f.get('chromosome')}-{f.get('position')}-"
    for ref in f.get("references") or ():
        url = ref.get("url") if isinstance(ref, dict) else None
        if ref.get("source") == "gnomAD" and isinstance(url, str) and url.startswith(prefix):
            allele = url[len(prefix):].split("-", 1)[0]
            if allele in ("A", "C", "G", "T"):
                return allele
    return None


def reference_claim_provable(f):
    """True when a covered_reference finding may say both copies match the reference.

    A legacy finding (no effect allele) is classified against its single reference allele,
    so its hom_ref call is the reference genotype. A release finding counts zero effect
    copies, which may include a declared non-effect alternate: it is the reference genotype
    only when both called alleles are the recorded reference allele.
    """
    if f.get("effect_allele_is_reference") is True:
        return False
    if f.get("result_type") == "pgx_gene":
        return False  # PGX-12 (r217-F1): a gene result has no single genotype to call the reference
    if not f.get("effect_allele"):
        return True
    reference = finding_reference_allele(f)
    call = f.get("call") or {}
    return reference is not None and call.get("allele1") == reference == call.get("allele2")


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


def check_report(findings_path, report, findings):
    """validate_report.check plus the stage-3 reference-claim guard (G-3)."""
    errors, info = validate_report.check(findings_path, report, findings=findings)
    return list(errors) + reference_claim_violations(findings, report), info


def coverage_sentence(f):
    """A7 exact wording for covered_reference and the four missing-call states."""
    label, gene, state = _label(f), _gene_seg(f), f["state"]
    if state == "covered_nocall":
        return (f"{label}{gene}: this position is on the array, but the array returned no call, "
                f"so no genotype is available.")
    if state == "covered_uninterpretable":
        # Cause-neutral (R151-F6): the call may be out of the declared allele set, a
        # duplicate-row conflict, or a sex-chromosome contradiction.
        return (f"{label}{gene}: this position was measured, but the call could not be "
                f"interpreted, so no genotype is given.")
    if state == "not_covered":
        return (f"{label}{gene}: this marker was not measured by this array. That gives no "
                f"information about whether the effect allele is present.")
    if state == "not_assayable":
        return f"{label}{gene}: this locus cannot be assessed from array data."
    if state == "covered_reference":
        if not reference_claim_provable(f):
            # Zero effect copies, but the genotype is not shown to be two reference alleles:
            # the effect allele is the reference allele, a copy is a declared non-effect
            # alternate, or the reference allele is not in the finding (G-1, R151-F1).
            return f"{label}{gene}: no copy of the effect allele was found in the genotype at this position."
        return (f"{label}{gene}: both copies match the reference at this position; the effect "
                f"allele was not found in the genotype.")
    return f"{label}{gene}: this result cannot be interpreted from array data."


def _detected_core(f):
    """C-1 + A-4 core sentence for a detected call, by zygosity and result type."""
    label, gene = _label(f), _gene_seg(f)
    result_type = f.get("result_type")
    zygosity = (f.get("call") or {}).get("zygosity")
    allele = f.get("effect_allele")
    condition = f.get("condition") or label
    one = "one copy of the effect allele was detected"
    two = "two copies of the effect allele were detected"
    if allele:
        one = f"one copy of the effect allele {allele} was detected"
        two = f"two copies of the effect allele {allele} were detected"
    if zygosity == "het":
        if result_type == "carrier_status":
            return (f"{label}{gene}: {one} (carrier status for {condition}; one copy is not the "
                    f"condition itself).")
        return f"{label}{gene}: {one}."
    if zygosity == "hom_alt":
        if result_type == "carrier_status":
            return (f"{label}{gene}: {two} (carrier status refers to one copy; this report does "
                    f"not diagnose {condition}).")
        return f"{label}{gene}: {two}."
    # any other detected zygosity (hemizygous, homoplasmic, unknown): neutral
    return (f"{label}{gene}: the effect allele was detected; this report does not interpret the "
            f"number of copies for this call.")


def _tier_clinvar(f):
    """The ClinVar block behind a tier; a trait's tier never comes from ClinVar (P-5)."""
    if f.get("result_type") == "trait":
        return None
    return (f.get("evidence") or {}).get("clinvar")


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


def _detected_citations(f):
    paths = ["state", "call.zygosity", "result_type"]
    if f.get("effect_allele"):
        paths.append("effect_allele")
    if f.get("condition") is not None:
        paths.append("condition")
    evidence = f.get("evidence") or {}
    if evidence.get("association") is not None:
        paths.append("evidence.association")
    if f.get("result_type") == "trait" and evidence.get("route") == "non_gwas" and not _tier_clinvar(f):
        paths.append("evidence.route")  # RC-6.2: the route selects the published-studies clause, so the claim cites it
    clinvar = _tier_clinvar(f)
    if clinvar:
        for key in ("significance", "review_stars", "review_status_text"):
            if key in clinvar:
                paths.append(f"evidence.clinvar.{key}")
    return [_citation(f["finding_id"], p) for p in paths]


def _plain_citations(f):
    paths = ["state"]
    for key in ("condition", "rsid", "gene"):
        if f.get(key) is not None:
            paths.append(key)
    if f.get("effect_allele"):
        paths.append("effect_allele")
    if f.get("state") == "covered_reference" and f.get("effect_allele_is_reference") is True:
        paths.append("effect_allele_is_reference")
    return [_citation(f["finding_id"], p) for p in paths]


def _x_detected_core(f, inferred_sex):
    """RC-2.2, RC-2.3: the detected core sentence of a new-type finding on chromosome X, chosen by call.zygosity and
    never naming the sex. The single-copy frame (DPF-03, AS-2) only for a hemizygous call in an inferred male whose two
    letters agree; het and hom_alt in an inferred female read as for an autosome; every other case, an unknown or
    missing inferred sex above all, is the neutral frame (DPF-04), so no hemizygous claim rests on a guessed sex."""
    label, gene = _label(f), _gene_seg(f)
    call = f.get("call") or {}
    zygosity = call.get("zygosity")
    allele = f.get("effect_allele")
    effect = f"the effect allele {allele}" if allele else "the effect allele"
    if zygosity == "hemizygous" and inferred_sex == "male" and call.get("allele1") \
            and call.get("allele1") == call.get("allele2"):
        return f"{label}{gene}: {effect} was detected on the single X chromosome copy."
    if zygosity in ("het", "hom_alt") and inferred_sex == "female":
        return _detected_core(f)
    return f"{label}{gene}: {effect} was detected; this report does not interpret the number of copies for this call."


# DP-16 (S4, r245 item 2): the fixed parts of the closed discussion-prompt frames DPF-01 to DPF-10. A frame is built
# from these, the shipped core and A7 sentences, and registry text only (topic phrase, guideline source phrase).
DP_QUESTION = "A question to bring to a doctor: ask about {topic}."
DP_SOURCE = "The {phrase} addresses this question."
DP_SCOPE = "This report cannot say whether it applies to you."
DP_NS1 = "This result does not show whether {topic} matters for you."
# DP-2: the prompt kinds whose frames are DPF-01 to DPF-10 (kind `drug` is a pgx_gene result, PGX-20).
DP_FRAME_KINDS = tuple(k for k, rt in PROMPT_KINDS.items() if rt == "discussion_prompt")


def prompt_registry_text(f):
    """(topic phrase, guideline source phrase) of a discussion_prompt finding, from the registries only (DP-18).

    Refuses (ValueError) a finding without its prompt object, a kind that has no DPF frame, a topic that is not
    registered for that kind, or no registered guideline among its typed sources that supports the topic
    (GUIDELINE_TOPICS): such a finding is never rendered with free or borrowed text."""
    obj = f.get("prompt")
    fid = f.get("finding_id")
    if not isinstance(obj, dict):
        raise ValueError(f"finding {fid!r}: a discussion prompt needs its prompt object")
    kind, topic_id = obj.get("kind"), obj.get("topic_id")
    if kind not in DP_FRAME_KINDS:
        raise ValueError(f"finding {fid!r}: prompt kind {kind!r} has no discussion-prompt frame")
    topic = TOPICS.get(topic_id) if isinstance(topic_id, str) else None
    if not topic or topic.get("kind") != kind:
        raise ValueError(f"finding {fid!r}: topic {topic_id!r} is not a registered {kind!r} topic")
    for source in obj.get("source_ids") or ():
        if isinstance(source, str) and source.startswith("guideline:"):
            gid = source.split(":", 1)[1]
            if gid in GUIDELINES and GUIDELINE_TOPICS.get(gid) == topic_id:
                return topic["phrase"], GUIDELINES[gid]["source_phrase"]
    raise ValueError(f"finding {fid!r}: no registered guideline supports topic {topic_id!r}")


def _prompt_detected_core(f, inferred_sex):
    """The first sentence of DPF-01 to DPF-04: by call zygosity on an autosome; on chromosome X by RC-2."""
    allele = f.get("effect_allele")
    if not allele:
        raise ValueError(f"finding {f.get('finding_id')!r}: a detected discussion prompt needs its effect allele")
    if f.get("chromosome") == "X":
        return _x_detected_core(f, inferred_sex)
    head = f"{_label(f)}{_gene_seg(f)}: "
    zygosity = (f.get("call") or {}).get("zygosity")
    if zygosity == "het":
        return head + f"one copy of the effect allele {allele} was detected."
    if zygosity == "hom_alt":
        return head + f"two copies of the effect allele {allele} were detected."
    return head + (f"the effect allele {allele} was detected; this report does not interpret the number of copies "
                   f"for this call.")


def discussion_prompt_claim(f, inferred_sex=None):
    """DP-16 closed frame of a discussion_prompt finding (DPF-01 to DPF-10; DP-9 to DP-12, NS-1).

    detected: the core sentence of its zygosity, the question naming the registry topic, the guideline source
    sentence and the scope sentence (DP-10: the prompt appears only for a detected allele). Every other state: the
    shipped A7 sentence verbatim followed by NS-1."""
    topic, phrase = prompt_registry_text(f)
    if f["state"] == "detected":
        text = " ".join((_prompt_detected_core(f, inferred_sex), DP_QUESTION.format(topic=topic),
                         DP_SOURCE.format(phrase=phrase), DP_SCOPE))
        paths = [c["field_path"] for c in _detected_citations(f)]
        paths += [p for p in ("gene", "prompt.kind", "prompt.topic_id", "prompt.source_ids") if p not in paths]
    else:
        text = coverage_sentence(f) + " " + DP_NS1.format(topic=topic)
        paths = [c["field_path"] for c in _plain_citations(f)] + ["prompt.topic_id"]
    return {"claim_id": "cl_" + f["finding_id"][2:], "text": text,
            "citations": [_citation(f["finding_id"], p) for p in paths]}


# PGX-20 (r246 item 1): the fixed parts of the gene frames PGF-01 and PGF-02 with the allele statements AS-1 to AS-3.
PGX_SCOPE = "This statement covers the tested markers only; other alleles and copy-number changes were not assessed."
PGX_MARKER_ONLY = "Tested marker alleles were detected, but no named allele can be established from these calls."
PGX_MARKER_ONLY_ONE = "Tested marker alleles were detected, but no named allele can be established from this call."
AS_HEMIZYGOUS = "The effect allele was detected on the single X chromosome copy."
AS_UNCOUNTED = "The effect allele was detected; this report does not interpret the number of copies for this call."
PGX_REASONS = {
    "single": "this gene is reported marker by marker",
    "partial": "some defining markers were not measured or returned no usable call",
    "phasing": "the markers cannot be assigned to a chromosome from array data",
    "no_term": "the source table gives no phenotype term for this tested combination",  # PGX-20 (amended: r247-F2)
    "x": "this report does not interpret phenotype terms for chromosome X",  # PGX-20 (amended: r252-F4)
}
PGX_FIELDS = ("class", "defining_markers", "defining_total", "measured_count", "alleles_detected", "completeness",
              "phasing", "phenotype_term")


def _pgx_alleles(alleles):
    """`<alleles>` (PGX-20): the confirmed allele names with their copy counts, built from `pgx.alleles_detected` (one entry
    per copy); a labelled marker is printed under its closed label, never a source star name (PGX-5)."""
    counts = {}
    for name in alleles:
        counts[name] = counts.get(name, 0) + 1
    parts = [("one copy of " if n == 1 else f"{words(n)} copies of ") + name for name, n in counts.items()]
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


def _pgx_term_printed(f):
    """PGX-10: a phenotype term is printed only for a complete haplotype result with a confirmed allele, every detected
    marker with a counted call, no unresolved phasing and a term of the closed vocabulary (chromosome X never)."""
    pgx = f["pgx"]
    detected = [m for m in pgx["defining_markers"] if m["state"] == "detected"]
    return (f["state"] == "detected" and f.get("chromosome") != "X" and pgx["class"] == "haplotype"
            and pgx["completeness"] == "complete" and pgx["phasing"] in ("not_needed", "resolved")
            and bool(pgx["alleles_detected"]) and pgx["phenotype_term"] in PHENOTYPE_TERMS
            and bool(detected) and all(m["zygosity"] in ("het", "hom_alt") for m in detected))


def _pgx_allele_statement(f, inferred_sex):
    """PGX-20 AS-1 to AS-3, bound to the calls of the detected defining markers. A copy count is stated only when every
    detected marker has one (`het`, `hom_alt`); on chromosome X a count needs an inferred female and the single-copy
    statement an inferred male (RC-2: no claim rests on a guessed sex)."""
    pgx = f["pgx"]
    zyg = [m["zygosity"] for m in pgx["defining_markers"] if m["state"] == "detected"]
    on_x = f.get("chromosome") == "X"
    if zyg and all(z in ("het", "hom_alt") for z in zyg) and (not on_x or inferred_sex == "female"):
        return f"Detected: {_pgx_alleles(pgx['alleles_detected'])}.", False
    if zyg and all(z == "hemizygous" for z in zyg) and on_x and inferred_sex == "male":
        return AS_HEMIZYGOUS, True
    return AS_UNCOUNTED, True


def _pgx_reason(f):
    """The closed `<reason>` of PGF-02, in the order of PGX-10: the gene class, completeness, phasing, chromosome X, then the
    absent term."""
    pgx = f["pgx"]
    if pgx["class"] != "haplotype":
        return PGX_REASONS["single"]
    if pgx["completeness"] != "complete":
        return PGX_REASONS["partial"]
    if pgx["phasing"] == "unphased_ambiguous":
        return PGX_REASONS["phasing"]
    if f.get("chromosome") == "X":  # PGX-10 prints no term on chromosome X, whatever the source table holds (r252-F4)
        return PGX_REASONS["x"]
    return PGX_REASONS["no_term"]  # a complete, unambiguous haplotype result with a confirmed allele and no printable term


def pgx_gene_claim(f, inferred_sex=None):
    """The PGX-20 frame of a pgx_gene finding: PGF-01 and PGF-02 (AS-1 to AS-3) for a detected result with a confirmed
    allele, in the selection order 02u, 02m, 01, 02. The frames PGF-02m and PGF-02u are the existing texts."""
    pgx, gene = f["pgx"], f["gene"]
    claim_id = "cl_" + f["finding_id"][2:]
    cite = lambda paths: [_citation(f["finding_id"], p) for p in paths]  # noqa: E731
    one = pgx["defining_total"] == 1  # PGX-20 (amended: r247-F3): a gene with one defining marker reads in the singular
    counts = ("the one defining marker was measured." if one else
              f"{words(pgx['measured_count'])} of {words(pgx['defining_total'])} defining markers were measured.")
    rule = ("pgx.class", "pgx.completeness", "pgx.phasing")
    base = ("state", "gene", "pgx.defining_total", "pgx.measured_count", "pgx.alleles_detected") + rule
    drugs = confirmed_drugs(gene, pgx["alleles_detected"])
    drug = [PGX_DRUG_SENTENCE.format(drugs=drugs_phrase(drugs))] if drugs else []
    cited = base + (("prompt.source_ids",) if drugs else ())
    if _pgx_term_printed(f):
        text = " ".join([f"{gene}: {counts}", f"Detected: {_pgx_alleles(pgx['alleles_detected'])}.",
                         f'The source term for this tested combination is "{pgx["phenotype_term"]}".'] + drug
                        + [PGX_SCOPE])
        return {"claim_id": claim_id, "text": text, "citations": cite(cited + ("pgx.phenotype_term",))}
    statement, uncounted = _pgx_allele_statement(f, inferred_sex)
    text = " ".join([f"{gene}: {counts}", statement,
                     f"No source phenotype term is given because {_pgx_reason(f)}."] + drug + [PGX_SCOPE])
    paths = cited + ("pgx.defining_markers",) + (("chromosome",) if f.get("chromosome") == "X" else ())
    return {"claim_id": claim_id, "text": text, "citations": cite(paths)}


def pgx_missing_claim(f):
    """PGX-20 PGF-04 (covered_nocall, covered_uninterpretable), PGF-05a and PGF-05b (not_covered, by completeness) and
    PGF-06 (not_assayable). None of them names a medicine, an allele or a term (a frame never lists a medicine without a
    confirmed allele)."""
    pgx, gene, state = f["pgx"], f["gene"], f["state"]
    counts = (words(pgx["measured_count"]), words(pgx["defining_total"]))
    # PGX-20 (amended: r247-F3): one defining marker, measured or not, reads in the singular in PGF-04 and PGF-05b
    one = pgx["defining_total"] == 1
    head_one = ("the one defining marker was measured and showed no tested allele" if pgx["measured_count"] else
                "the one defining marker was not measured, so no tested allele was shown")
    if state in ("covered_nocall", "covered_uninterpretable"):
        if one:
            head = head_one if pgx["measured_count"] else ("the one defining marker was not measured or returned no usable "
                                                           "call, so no tested allele was shown")
            text = f"{gene}: {head}. No statement about the gene's overall function is made."
        else:
            text = (f"{gene}: {counts[0]} of {counts[1]} defining markers were measured and none of those showed a tested "
                    f"allele; the others were not measured or returned no usable call. No statement about the gene's "
                    f"overall function is made.")
        paths = ("state", "gene", "pgx.defining_total", "pgx.measured_count")
    elif state == "not_covered" and pgx["completeness"] == "none":
        text = (f"{gene}: none of the defining markers yielded a usable call; at least one defining marker was not "
                f"measured by this array. That gives no information about whether the tested alleles are present.")
        paths = ("state", "gene", "pgx.completeness")
    elif state == "not_covered":
        opening = (head_one if one else f"{counts[0]} of {counts[1]} defining markers were measured and none showed a "
                                        f"tested allele; at least one other defining marker was not measured")
        text = (f"{gene}: {opening}. That gives no information about whether the "
                f"tested alleles are present at the markers that were not measured.")
        paths = ("state", "gene", "pgx.defining_total", "pgx.measured_count", "pgx.completeness")
    else:
        text = f"{gene}: this gene cannot be assessed from array data."
        paths = ("state", "gene")
    return {"claim_id": "cl_" + f["finding_id"][2:], "text": text,
            "citations": [_citation(f["finding_id"], p) for p in paths]}


def new_type_claim(f, inferred_sex=None):
    """Foundation claim for a finding of a new result type (DP-7, DP-8).

    It shows the finding in its own section instead of omitting it: the A7 sentence
    of its state, or the detected core sentence, which is the first sentence of the
    DPF-01 to DPF-04 frames. No evidence tier and no prompt sentence: the closed frames
    are rendered in S4, and until then no new-type finding is in a shipped panel (DP-33).

    PGX-8: a detected pgx_gene finding with no confirmed named allele (an empty
    `pgx.alleles_detected`) is marker-only. Its text states that tested marker alleles
    were detected and never a copy count of an effect allele (the PGF-02m sense); the
    per-marker detected core is used only when a named allele is confirmed.
    """
    if f.get("result_type") == "discussion_prompt":
        return discussion_prompt_claim(f, inferred_sex)
    pgx = f.get("pgx") or {}
    text = pgf_02u_text(f)
    if text is not None:
        return {"claim_id": "cl_" + f["finding_id"][2:],
                "text": text,
                "citations": [_citation(f["finding_id"], p) for p in
                              ("state", "result_type", "gene", "pgx.defining_total", "pgx.measured_count",
                               "pgx.phasing", "pgx.detected_markers", "pgx.alleles_detected", "pgx.ambiguous_drugs")]}
    if f["state"] == "detected" and f.get("result_type") == "pgx_gene" and not pgx.get("alleles_detected"):
        # PGF-02m (PGX-20, r247 F-1): the reviewed table row with the counts as words and the scope sentence; it names no
        # allele, no copy count and no medicine.
        return {"claim_id": "cl_" + f["finding_id"][2:],
                "text": " ".join([f"{f['gene']}: " + (
                    "the one defining marker yielded a usable call." if pgx["defining_total"] == 1 else
                    f"{words(pgx['measured_count'])} of {words(pgx['defining_total'])} defining markers yielded usable calls."),
                    PGX_MARKER_ONLY_ONE if pgx["defining_total"] == 1 else PGX_MARKER_ONLY, PGX_SCOPE]),
                "citations": [_citation(f["finding_id"], p) for p in
                              ("state", "result_type", "gene", "pgx.defining_total", "pgx.measured_count",
                               "pgx.detected_markers", "pgx.alleles_detected")]}
    if f["state"] == "detected" and f.get("result_type") == "pgx_gene" and all(k in pgx for k in PGX_FIELDS):
        return pgx_gene_claim(f, inferred_sex)  # PGF-01, PGF-02 (r246 item 1)
    if (f.get("result_type") == "pgx_gene" and f["state"] != "detected" and f["state"] != "covered_reference"
            and all(k in pgx for k in PGX_FIELDS)):
        return pgx_missing_claim(f)  # PGF-04, PGF-05a, PGF-05b, PGF-06 (r246 item 1)
    if f["state"] == "detected":
        core = _x_detected_core(f, inferred_sex) if f.get("chromosome") == "X" else _detected_core(f)
        citations = _detected_citations(f)
        if f.get("result_type") == "pgx_gene" and "zygosity" not in (f.get("call") or {}):
            # S2 BUILD #7: an assembled gene result has no single call, so the provisional text cites the confirmed
            # alleles it rests on instead of a call zygosity (the S4 frames replace this text).
            citations = [c for c in citations if c["field_path"] != "call.zygosity"] + \
                [_citation(f["finding_id"], "pgx.alleles_detected")]
        return {"claim_id": "cl_" + f["finding_id"][2:], "text": core, "citations": citations}
    if f["state"] == "covered_reference" and f.get("result_type") == "pgx_gene" and f.get("pgx"):
        # PGX-12, PGF-03 (r217-F1): none of the tested alleles, never a reference genotype for the gene. A gene with
        # one defining marker uses the singular form (PGX-20, amended: r245-D5).
        total = f["pgx"]["defining_total"]
        head = ("the one defining marker was measured and showed no tested allele" if total == 1 else
                f"all {words(total)} defining markers were measured and none showed a tested allele")
        return {"claim_id": "cl_" + f["finding_id"][2:],
                "text": (f"{f['gene']}: {head}. This covers the tested markers only; other alleles and "
                         f"copy-number changes were not assessed, so no statement about the gene's overall function "
                         f"is made."),
                "citations": [_citation(f["finding_id"], p) for p in
                              ("state", "gene", "pgx.defining_total", "pgx.measured_count")]}
    return {"claim_id": "cl_" + f["finding_id"][2:], "text": coverage_sentence(f),
            "citations": _plain_citations(f)}


def readable_claim(f, inferred_sex=None):
    if f.get("result_type") in NEW_RESULT_TYPES:
        return new_type_claim(f, inferred_sex)
    if f["state"] == "detected":
        text = _detected_core(f) + " " + evidence_clause(f)
        if f.get("result_type") in ("risk_association", "trait"):
            text += " " + association_sentence(f)
        citations = _detected_citations(f)
    else:
        text = coverage_sentence(f)
        citations = _plain_citations(f)
    return {"claim_id": "cl_" + f["finding_id"][2:], "text": text, "citations": citations}


def _count_claim(group, claim_id, label):
    measured = sum(1 for f in group if f["state"] in MEASURED_STATES)
    not_measured = sum(1 for f in group if f["state"] in NOT_MEASURED_STATES)
    nocall = sum(1 for f in group if f["state"] in NOCALL_STATES)
    noun = (f"{label} marker" if label else "curated marker") + ("" if len(group) == 1 else "s")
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
    for result_type, _title, _sid in RESULT_TYPE_SECTIONS:
        group = [f for f in fs if f.get("result_type") == result_type]
        if group:
            claims.append(_count_claim(group, f"cl_summary_{result_type}",
                                       RESULT_TYPE_LABELS[result_type]))
    if fs:
        claims.append(_count_claim(fs, "cl_summary_total", None))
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
            raise ValueError(f"finding {f.get('finding_id')!r} has result_type "
                             f"{f['result_type']!r}, which has no report section")


def _release_sections(findings):
    """Result type first, state second (C-2): no section mixes result types."""
    fs = findings["findings"]
    refuse_unknown_result_types(fs)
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
            caveat_ids = sorted(set(caveat_ids) | {"prompt_scope"} | {by_text[c] for f in group for c in f.get("caveats", ())
                                                                    if c in by_text})
        sections.append({
            "section_id": section_id,
            "title": title,
            "claims": [readable_claim(f, (findings.get("provenance") or {}).get("inferred_sex")) for f in group],
            "caveat_ids": caveat_ids,
        })
    sections += _legacy_sections([f for f in fs if "result_type" not in f])
    sections += _contradiction_sections(findings)
    return sections


def template_ir(findings, findings_hash):
    """Deterministic Option-C report IR built from findings alone.

    Release-format documents (any finding carries result_type) get the readable
    result-type sections; legacy documents keep today's state-based sections
    byte-for-byte.
    """
    fs = findings["findings"]
    if any("result_type" in f for f in fs):
        sections = _release_sections(findings)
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
        if sec["section_id"].startswith("s_c_") or sec["section_id"] in NON_STATE_SECTIONS:
            continue
        for cl in sec["claims"]:
            yield cl


def build_skeleton(findings, findings_hash):
    """Return (skeleton with blank texts, fallback_text by claim_id)."""
    ir = template_ir(findings, findings_hash)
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


def parse_object(text):
    t = text.strip()
    if t.startswith("```"):
        t = t.split("```", 2)[1]
        if t.startswith("json"):
            t = t[4:]
        t = t.strip()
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


def parse_and_check(text, findings_path, findings):
    try:
        report = json.loads(text)
    except (json.JSONDecodeError, TypeError) as exc:
        return None, [("json", f"unparseable JSON: {exc}")]
    if isinstance(report, dict):
        report.pop("generated_by", None)  # only code labels a report as template-made
    errors, _ = check_report(findings_path, report, findings)
    return report, errors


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


def run_skeleton(findings, findings_path, findings_hash, args, chat_kwargs):
    base_ir, fallback = build_skeleton(findings, findings_hash)
    messages = skeleton_prompt(findings, base_ir, findings_hash)
    attempts_used = 0
    attempt_violations = []
    prose_used = fell_back = 0
    accepted = None

    for _ in range(args.attempts):
        attempts_used += 1
        candidate = copy.deepcopy(base_ir)
        try:
            raw = llm.chat(messages=messages, **chat_kwargs)
        except Exception as exc:  # noqa: BLE001
            attempt_violations.append([f"request: {exc}"])
            break
        prose = parse_object(raw)
        prose_used, fell_back = merge_prose(candidate, fallback, prose)
        errors, _ = check_report(findings_path, candidate, findings)
        attempt_violations.append([c for c, _ in errors])
        if not errors:
            accepted = candidate
            break
        reverted = revert_invalid(candidate, fallback, errors)
        errors, _ = check_report(findings_path, candidate, findings)
        attempt_violations.append([c for c, _ in errors])
        if not errors:
            accepted = candidate
            break
        attempt_violations[-1].append(f"reverted:{reverted}")

    if accepted is None:
        accepted = template_ir(findings, findings_hash)
        errors, _ = validate_report.check(findings_path, accepted, findings=findings)
        if errors:
            print_template_violations(errors)
            raise SystemExit("template IR failed validation (bug)")
        return accepted, attempts_used, attempt_violations, True, 0, len(fallback)
    return accepted, attempts_used, attempt_violations, False, prose_used, fell_back


def main(argv=None):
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

    with open(args.findings) as fh:
        findings = json.load(fh)
    findings_hash = sha256_file(args.findings)

    online = args.endpoint == "openrouter"
    redact_alleles = online and not args.send_alleles
    omit_input_hash = online and not args.keep_input_hash

    if args.mode == "full" and (args.print_payload or not args.template_only) \
            and any(f.get("result_type") in NEW_RESULT_TYPES for f in findings.get("findings", [])):
        # PGX-23, DP-25, Q-4 (r217-F6): the full payload is the whole findings document, so a document with a
        # discussion-prompt or pharmacogenomic finding is never narrated or printed for a model in full mode.
        print("error: full narration cannot include code-owned discussion-prompt or pharmacogenomic findings; "
              "use the default skeleton mode or --template-only", file=sys.stderr)
        return 2

    if args.print_payload:
        if args.mode == "skeleton":
            ir, _ = build_skeleton(findings, findings_hash)
            msgs = skeleton_prompt(findings, ir, findings_hash)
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
        report = template_ir(findings, findings_hash)
        errors, _ = validate_report.check(args.findings, report, findings=findings)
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
                run_skeleton(findings, args.findings, findings_hash, args, chat_kwargs)
        else:
            messages = prompt.build_messages(findings, findings_hash,
                                             redact_alleles=redact_alleles, omit_input_hash=omit_input_hash)
            report, attempts_used, attempt_violations, used_fallback = \
                run_full(findings, args.findings, findings_hash, args, messages, chat_kwargs)

    markdown = render(findings, report)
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
    print(f"wrote {args.out}, {ir_path}, {run_path}  [{mode}]")
    return 0


def run_full(findings, findings_path, findings_hash, args, messages, chat_kwargs):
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
        candidate, errors = parse_and_check(raw, findings_path, findings)
        attempt_violations.append([c for c, _ in errors])
        if candidate is not None and not errors:
            report = candidate
            break
        messages = messages + [
            {"role": "assistant", "content": raw},
            {"role": "user", "content": prompt.repair_message(errors)},
        ]
    if report is None:
        report = template_ir(findings, findings_hash)
        errors, _ = validate_report.check(findings_path, report, findings=findings)
        if errors:
            print_template_violations(errors)
            raise SystemExit("template IR failed validation (bug)")
        return report, attempts_used, attempt_violations, True
    return report, attempts_used, attempt_violations, False


if __name__ == "__main__":
    sys.exit(main())
