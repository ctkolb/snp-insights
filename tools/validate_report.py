#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 ctkolb
"""Validate a Stage 3 report IR against its source findings.json.

Usage:
    python tools/validate_report.py <findings.json> <report_ir.json>

Enforces the non-negotiable rules mechanically, so they do not rely on the
narrator obeying a prompt:

  Rule 1  every number in claim text must appear in a cited field
  Rule 2  state-specific caveats are required per cited finding
  Rule 3  weak evidence grades forbid strong wording
  Rule 4  prescriptive / imperative language is rejected
  Rule 5  every contradiction in findings.json must be reported
  Rule 6  every section must carry the mandatory array-limits caveat
  Rule 7  every claim cites a resolvable finding_id + field_path, and every
          finding is either cited or explicitly omitted (no silent omissions);
          a finding whose result_type is not in the findings schema is refused,
          and in a template release report every finding with a result_type is
          cited by a result section, not only by the Summary (DP-8, C-34)

Three more rules apply only to a template-generated release-format report
(IR generated_by == "template" and findings that carry result_type); legacy
reports and model-authored IR are not subject to them:

  Rule 8  a Summary section with at least one claim exists
  Rule 9  no result section mixes result types (the Summary is exempt)
  Rule 10 every claim for a not_covered finding says "not measured" (the
          Summary's counting claims are exempt)

One rule reads the findings document itself and applies to every report:

  Rule 13 a content field of a finding (direction, frequency, explanation) has
          its closed shape and scope and equals what the approved list gives at
          the same locus, and the document's version is 1.4.0 exactly when a
          finding holds such a field (docs/report-content.md)

Requires jsonschema for the structural (schema) pass; if it is not importable
the semantic rules still run and a warning is emitted.
"""
import collections
import hashlib
import json
import os
import re
import sys
import unicodedata

import content
from caveats import CAVEAT_REGISTRY, GENE_CAVEATS, NOTICE_RESULT_TYPES, REPORT_NOTICES, STATE_CAVEAT
from prompts import (DETECTED_SECTION_ID, DRUGS, PGX_DRUG_SENTENCE, PHENOTYPE_TERMS, RESULT_TYPE_SECTIONS, STATE_ORDER,
                     confirmed_drugs, drugs_phrase, expected_reserved, new_type_claim, pgf_02u_text, require_pgx,
                     INDEX_CLAIM_PREFIX, INDEX_SECTION_ID, medicine_index_section)

STRONG_WORDS = ["definitive", "definitively", "confirmed", "proven", "guaranteed", "causes", "known to cause"]
PRESCRIPTIVE = [
    "recommend", "you should", "you must", "you need to", "start taking", "stop taking",
    "increase your dose", "decrease your dose", "should take", "should start", "should stop",
    "see your doctor", "consult your doctor", "get tested", "schedule a", "check with your",
]

# Semantic-fidelity lints: array genotyping is not sequencing, and a variant must
# not be described as present/detected unless its state is "detected".
GLOBAL_BANS = re.compile(r"\b(sequencing|sequenced|whole[- ]genome|whole[- ]exome)\b", re.I)
NOT_DETECTED_PAT = re.compile(r"\bvariant\b[^.]{0,60}(?<!not )(detected|present|found|carried)\b", re.I)
CARRIES_PAT = re.compile(r"\b(carries|has|harbors|harbours)\b[^.]{0,30}\bvariant\b", re.I)
UNMEASURED_PAT = re.compile(
    r"\b(not present|absent|negative|no variant|rules out|no evidence of|"
    r"does(?:n't| not) (?:have|carry)|do(?:n't| not) (?:have|carry)|free of|clear of)\b",
    re.I,
)
ABSOLUTE_PAT = re.compile(
    r"\b(will develop|you will|definitely|certainly|guaranteed|fatal|will cause|"
    r"your risk|100%)\b",
    re.I,
)


CAVEAT_BY_TEXT = {text: key for key, text in CAVEAT_REGISTRY.items()}
REFERENCE_WORD = re.compile(r"\breference\b", re.IGNORECASE)
STAR_NAME_RE = re.compile(r"\*[0-9]{1,3}[A-Z]?")  # the star-allele grammar of DP-21 step 3
# PGX-10 (r228-F): the registered terms as whole phrases, longest first, so a registered phrase that contains another
# registered term (`possible intermediate metabolizer`) is one phrase. No word boundary: a plural or a prefix still matches.
PHENOTYPE_RE = re.compile("|".join(re.escape(term) for term in sorted(PHENOTYPE_TERMS, key=len, reverse=True)),
                          re.IGNORECASE)


# DP-21 (S4): the closed DP-N pattern list of rule R12, equal line for line to the pinned block `dp-forbidden-patterns` of
# docs/discussion-prompts.md (a test rebuilds the block from this constant and checks its pinned hash). R12 applies only
# to the two new result types; the existing lists above are untouched (WR-1).
DP_FORBIDDEN_PATTERNS = (
    ("DPF-N-01", "diagnosis", r"\bdiagnos"),
    ("DPF-N-02", "diagnosis", r"\byou (?:have|had|are|were)\b"),
    ("DPF-N-03", "diagnosis", r"\b(?:patients?|suffer|disorder|syndrome|deficien)"),
    ("DPF-N-04", "dose", r"\b(?:dos(?:e|es|ed|ing|age)|mg|milligram|tablets?|pills?|regimen|titrat|per day|daily)"),
    ("DPF-N-05", "switch-stop", r"\b(?:switch|stop|stopping|discontinu|cease|withhold|hold off|avoid|skip)"),
    ("DPF-N-06", "switch-stop", r"\b(?:instead of|in place of|alternative|replace|change (?:your|the|to)|adjust|reduce|"
                                r"increase|lower|raise your)"),
    ("DPF-N-07", "start-instruction", r"\bstart(?:ing)? (?:to )?(?:take|taking|on)\b"),
    ("DPF-N-08", "instruction", r"\b(?:you should|you must|you need|you ought|we recommend|recommend|advise|advised|"
                                r"required|must|have to|make sure)"),
    ("DPF-N-09", "instruction", r"\b(?:get tested|schedule|book|see a|consult|follow[- ]?up|appointment|"
                                r"call (?:your|a|an|the)\b|contact (?:your|a|an|the)\b|immediately|urgent)"),
    ("DPF-N-10", "personal-prediction", r"\b(?:your (?:[a-z]+ ){0,2}(?:risk|chance|odds|level|response|metaboli|reaction|"
                                        r"body)|you will|you may (?:have|develop|react|experience)|likely to)"),
    ("DPF-N-11", "effect-claim", r"\b(?:side effects?|adverse|toxic|toxicity|overdose|fail(?:s|ure)?|ineffective|"
                                 r"not work|won.t work|poor response|responds?)"),
    ("DPF-N-12", "phenotype-claim", r"\b(?:poor|rapid|ultra-?rapid|intermediate|slow|fast|normal|extensive) metaboli|"
                                    r"\bmetaboli[sz]er"),
    ("DPF-N-13", "reassurance", r"\b(?:normal|clear|negative|fine|safe|unaffected|healthy|no need|nothing to|all clear|"
                                r"reassur|good news|worry)"),
    ("DPF-N-14", "certainty", r"\b(?:definitely|certainly|proven|proves|confirmed|guaranteed|always|never)\b"),
    ("DPF-N-15", "supplement", r"\b(?:supplement|vitamin|mineral|herb|dietary|diet|nutrient intake|consider taking|"
                               r"take)\b"),
    ("DPF-N-16", "treatment", r"\b(?:treat|therap|surg|cure|prevent|protect|cause|caus)"),
    ("DPF-N-17", "method-overreach", r"\b(?:sequenc|whole[- ]genome|whole[- ]exome|diagnostic grade|"
                                     r"clinical[- ]grade result)"),
    ("DPF-N-18", "numbers", r"\d"),
    ("DPF-N-19", "negative-start", r"\b(?:do not|don.t|never|must not|should not|not to) (?:start|begin|initiate|take|"
                                   r"use)\b"),
)
DP_FORBIDDEN_RE = tuple((pid, re.compile(rx, re.IGNORECASE)) for pid, _category, rx in DP_FORBIDDEN_PATTERNS)
# DP-21 step 2: the exact-equality registry, equal to the pinned block `dp-exact-exempt` (EQ-01 to EQ-14). A text is exempt
# only for the result types on its line, only for its kind, and only when its whole normalized text equals the
# registered string; the strings are the registry texts of tools/caveats.py (caveats, notices) and the PGX-10 sentence.
R12_EXACT_EXEMPT = (
    ("EQ-01", "caveat", "array_limits", ("discussion_prompt", "pgx_gene")),
    ("EQ-02", "caveat", "rare_ppv", ("discussion_prompt", "pgx_gene")),
    ("EQ-03", "caveat", "not_covered", ("discussion_prompt", "pgx_gene")),
    ("EQ-04", "caveat", "no_call", ("discussion_prompt", "pgx_gene")),
    ("EQ-05", "caveat", "uninterpretable", ("discussion_prompt", "pgx_gene")),
    ("EQ-06", "caveat", "not_assayable", ("discussion_prompt", "pgx_gene")),
    ("EQ-07", "caveat", "prompt_scope", ("discussion_prompt", "pgx_gene")),
    ("EQ-08", "notice", "prompt_notice", ("discussion_prompt", "pgx_gene")),
    ("EQ-09", "caveat", "pgx_limits", ("pgx_gene",)),
    ("EQ-10", "caveat", "pgx_population", ("pgx_gene",)),
    ("EQ-11", "caveat", "g6pd_scope", ("pgx_gene",)),
    ("EQ-12", "phenotype-sentence", "pgx_phenotype_terms", ("pgx_gene",)),
    ("EQ-13", "caveat", "dpyd_coverage", ("pgx_gene",)),
    ("EQ-14", "caveat", "tpmt_coverage", ("pgx_gene",)),
)
R12_NON_ASCII = "R12-NON-ASCII"
R12_FRAME_MESSAGE = "claim is not the closed frame"
R12_RESULT_TYPES = ("discussion_prompt", "pgx_gene")
# PGX-10: the one sentence of a claim that the registry can exempt (EQ-12), filled with a term of the closed vocabulary.
PHENOTYPE_SENTENCE = 'The source term for this tested combination is "{term}".'
_R12_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")
# DP-21 step 3 (r192-N01): the grammar a cited value must match, by kind, to count as an identifier.
_R12_IDENTIFIER = {"rsid": re.compile(r"rs[0-9]+"), "gene": re.compile(r"[A-Z][A-Z0-9-]{0,19}"),
                   "star": re.compile(r"\*[0-9]{1,3}[A-Z]?")}


def r12_normalize(text):
    """DP-21 step 0: Unicode NFKC, then every run of whitespace collapsed to one space (and the ends trimmed)."""
    return " ".join(unicodedata.normalize("NFKC", text).split())


def r12_exempt_texts(result_type, kind):
    """DP-21 step 2: the normalized strings registered for this result type and kind (`claim`, `caveat` or `notice`)."""
    out = set()
    for _eq, eq_kind, key, types in R12_EXACT_EXEMPT:
        if result_type not in types:
            continue
        if eq_kind == "phenotype-sentence" and kind == "claim":
            out |= {r12_normalize(PHENOTYPE_SENTENCE.format(term=term)) for term in PHENOTYPE_TERMS}
        elif eq_kind == "caveat" and kind == "caveat" and key in CAVEAT_REGISTRY:
            out.add(r12_normalize(CAVEAT_REGISTRY[key]))
        elif eq_kind == "notice" and kind == "notice" and key in REPORT_NOTICES:
            out.add(r12_normalize(REPORT_NOTICES[key]))
    return frozenset(out)


def _r12_strip_cited(text, cited):
    """DP-21 step 3: remove complete occurrences of the cited identifiers whose value matches the grammar of its kind,
    longest first; a malformed value is not removed and stays in the scan (r192-N01). r259 F-09: an occurrence is complete
    only as a whole token: neither side touches a letter, a digit or a hyphen (nor, on the left, an asterisk), so a cited
    identifier joined by a hyphen to a longer token stays in the scan."""
    tokens = {value for kind, value in cited
              if isinstance(value, str) and kind in _R12_IDENTIFIER and _R12_IDENTIFIER[kind].fullmatch(value)}
    for token in sorted(tokens, key=len, reverse=True):
        text = re.sub(r"(?<![A-Za-z0-9*-])" + re.escape(token) + r"(?![A-Za-z0-9-])", " ", text)
    return text


def r12_hits(text, result_type, kind, cited=()):
    """DP-21 rule R12 for one claim, caveat or notice text of a new-type section: the ids of the problems found, step 3a's
    R12-NON-ASCII first, then the DP-N patterns in list order. Step 0 normalization; step 2 the exact-equality exemption
    on the normalized text before identifier removal (a caveat or notice only as a whole text; inside a claim only a
    whole sentence equal to a registered phenotype-term sentence); step 3 cited-identifier removal; step 3a the
    non-ASCII letter check; step 4 the scan. An existing result type is never scanned (WR-1)."""
    if result_type not in R12_RESULT_TYPES:
        return []
    normalized = r12_normalize(text)
    exempt = r12_exempt_texts(result_type, kind)
    if kind == "claim":
        rest = " ".join(s for s in _R12_SENTENCE_SPLIT.split(normalized) if s not in exempt)
    elif normalized in exempt:
        return []
    else:
        rest = normalized
    rest = _r12_strip_cited(rest, cited)
    hits = [R12_NON_ASCII] if any(ord(ch) > 127 and unicodedata.category(ch)[0] in ("L", "M") for ch in rest) else []
    return hits + [pid for pid, rx in DP_FORBIDDEN_RE if rx.search(rest)]


def r12_cited_identifiers(findings):
    """DP-21 step 3: the identifiers a claim inserts from the findings it cites: each finding's rsID and gene symbol, the
    allele names it detected (`pgx.alleles_detected`) and the rsIDs of its defining markers (a marker label names one,
    PGX-5). The grammar check of step 3 then decides which of them are removed."""
    out = []
    for f in findings:
        pgx = f.get("pgx") if isinstance(f.get("pgx"), dict) else {}
        out += [("rsid", f.get("rsid")), ("gene", f.get("gene"))]
        out += [("star", a) for a in pgx.get("alleles_detected") or ()]
        out += [("rsid", m.get("rsid")) for m in pgx.get("defining_markers") or () if isinstance(m, dict)]
    return tuple((kind, value) for kind, value in out if isinstance(value, str) and value)


def closed_frame(finding, inferred_sex=None):
    """DP-16, PGX-20: the closed-frame claim a new-type finding calls for (its text and its citations), built by the
    template's own code path (tools/prompts.py `new_type_claim`). Raises ValueError when the finding has no frame (an
    unregistered topic, a missing prompt object)."""
    try:
        claim = new_type_claim(finding, inferred_sex)
        return claim["text"], [c["field_path"] for c in claim["citations"]]
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError(f"no closed frame can be built for this finding ({type(exc).__name__}: {exc})") from exc


def closed_frame_text(finding, inferred_sex=None):
    """DP-16, PGX-20: the text of the closed frame a new-type finding calls for (`closed_frame`)."""
    return closed_frame(finding, inferred_sex)[0]


def closed_frame_problem(text, cited, section_type, inferred_sex=None, citations=None):
    """DP-16 step 1 (C-43 step 1) for one claim of a new-type section: the claim cites exactly one finding, of the
    section's result type, its text is exactly that finding's closed frame, and (r259 F-07, DP-24) it cites every field
    path the frame builder cites for that frame; another resolving field of the same finding may be cited as well.
    `citations` is the claim's citation list (None skips the citation rule). Returns the message, or None."""
    findings = list({f.get("finding_id"): f for f in cited}.values())
    if len(findings) != 1 or findings[0].get("result_type") != section_type:
        return (f"{R12_FRAME_MESSAGE}: it cites {len(findings)} finding(s) of types "
                f"{sorted(str(f.get('result_type')) for f in findings)}, not one {section_type} finding")
    fid = findings[0].get("finding_id")
    try:
        expected, paths = closed_frame(findings[0], inferred_sex)
    except ValueError as exc:
        return f"{R12_FRAME_MESSAGE} of finding {fid}: {exc}"
    if text != expected:
        return f"{R12_FRAME_MESSAGE} of finding {fid}"
    if citations is not None:
        have = {c.get("field_path") for c in citations if isinstance(c, dict) and c.get("finding_id") == fid}
        missing = [p for p in paths if p not in have]
        if missing:
            return f"{R12_FRAME_MESSAGE} of finding {fid}: it does not cite {missing!r}, which its frame rests on"
    return None


def notice_violations(findings, markdown):
    """DP-23 (amended: r251-F2) on a rendered report: when the document holds a finding of a new result type, the
    `## Limitations` block exists and its last line is the `prompt_notice` text, which occurs once in the whole report;
    without one, the notice text does not occur. Any other final line is scanned by R12 as a notice (exempt only by
    exact equality, EQ-08). Returns [(code, message)]."""
    notice = REPORT_NOTICES["prompt_notice"]
    types = sorted({f.get("result_type") for f in findings.get("findings", ())} & set(NOTICE_RESULT_TYPES))
    count = markdown.count(notice)
    if not types:
        return [("R12", f"prompt_notice occurs {count} time(s) in a report without a new-type finding")] if count else []
    lines = markdown.split("\n")
    if "## Limitations" not in lines:
        return [("R12", "prompt_notice: the Limitations block is missing from a report with a new-type finding")]
    # r259 F-08: every non-blank line of the block is read, from its heading to the next heading of level one or two
    # (a deeper heading is a line of the block); the last one must be the rendered notice line `- <notice>`.
    items = []
    for line in lines[lines.index("## Limitations") + 1:]:
        if re.match(r"#{1,2}(?:\s|$)", line):
            break
        if line.strip():
            items.append(line)
    out = []
    if not items or items[-1] != "- " + notice:
        last = items[-1] if items else ""
        last = last[2:] if last.startswith("- ") else last
        hits = sorted({hit for rt in types for hit in r12_hits(last, rt, "notice")})
        out.append(("R12", f"prompt_notice is not the last Limitations line (the last line reads {hits or 'no pattern'})"))
    if count != 1:
        out.append(("R12", f"prompt_notice occurs {count} time(s); it is rendered once"))
    return out


def strong_wording_forbidden(fobj):
    """Strong wording is allowed only for 'established' evidence."""
    clin = fobj.get("evidence", {}).get("clinvar") or {}
    stars = clin.get("review_stars")
    assoc = fobj.get("evidence", {}).get("association")
    return assoc != "established" or (stars is not None and stars <= 1)


def semantic_violations(text, cited_findings):
    out = []
    if GLOBAL_BANS.search(text):
        out.append("uses 'sequencing'/'whole-genome' wording; this is array genotyping")
    if ABSOLUTE_PAT.search(text):
        out.append("uses overreaching/absolute language")
    for f in cited_findings:
        state = f.get("state")
        if state != "detected" and (NOT_DETECTED_PAT.search(text) or CARRIES_PAT.search(text)):
            out.append(f"implies the variant is present/detected but state is {state}")
            break
        if state in ("not_covered", "not_assayable") and UNMEASURED_PAT.search(text):
            out.append(f"implies absence/negativity but state is {state} (must say not measured)")
            break
    return out

def known_result_types():
    """DP-8: the result types the findings schema defines (the enum is the authority)."""
    schema_path = os.path.join(os.path.dirname(__file__), "..", "schema", "findings.schema.json")
    with open(schema_path, encoding="utf-8") as fh:
        schema = json.load(fh)
    return set(schema["$defs"]["finding"]["properties"]["result_type"]["enum"])


def unknown_result_type_violations(findings):
    """DP-8 (C-34): a finding whose result_type is not a known type is refused."""
    known = known_result_types()
    return [("R7", f"finding {f.get('finding_id')} has unknown result_type {f['result_type']!r}; "
                   f"no report section renders it")
            for f in findings.get("findings", []) if "result_type" in f and f["result_type"] not in known]


# DP-7: the named result section of each new result type (stage3/run.py
# RESULT_TYPE_SECTIONS; a test keeps the two tables equal).
NEW_TYPE_SECTIONS = {"discussion_prompt": "s_discussion_prompts", "pgx_gene": "s_pgx"}
SECTION_RESULT_TYPES = {sid: rt for rt, sid in NEW_TYPE_SECTIONS.items()}


def section_only_violations(report, findings_by_id, template=True):
    """DP-8 (C-34): in a template release report the Summary's citation does not count as
    a section; a finding with a result_type must be cited by a result section.

    DP-7/DP-8: a finding of a new result type must be cited by its own named section
    (NEW_TYPE_SECTIONS), in every report, template, model or unlabeled; a citation in
    a renamed or any other section does not count. Omitted findings are exempt."""
    omitted = {o.get("finding_id") for o in report.get("omitted_findings", [])}
    where = {}
    for section in report.get("sections", []):
        sid = section.get("section_id")
        if sid in ("s_summary", DETECTED_SECTION_ID):
            continue
        for claim in section.get("claims", []):
            if is_reserved_claim(claim) or is_index_claim(claim):  # RD-49, RD-93: no second home
                continue
            for c in claim.get("citations", []):
                where.setdefault(c.get("finding_id"), set()).add(sid)
    out = []
    for fid, f in findings_by_id.items():
        if "result_type" not in f or fid in omitted:
            continue
        named = NEW_TYPE_SECTIONS.get(f["result_type"])
        if template and fid not in where:
            out.append(("R7", f"finding {fid} ({f['result_type']}) is cited only by the Summary, "
                              f"not by a result section"))
        elif named is not None and named not in where.get(fid, ()):
            out.append(("R7", f"finding {fid} ({f['result_type']}) is not cited by its section "
                              f"{named}"))
    return out


def release_template_violations(report, findings_by_id, reserved=None):
    """Rules 8-10 for a template-generated release-format report. RD-77: rules 9 and 10 skip the list section that
    rule R13 accepted, and rule 10 skips an accepted explanation claim."""
    reserved = reserved or Reserved((), None, frozenset())
    out = []
    sections = report.get("sections", [])
    summary = next((s for s in sections if s.get("section_id") == "s_summary"), None)
    if summary is None or not summary.get("claims"):
        out.append(("R8", "template report has no Summary/coverage claim"))
    for section in sections:
        sid = section.get("section_id", "?")
        if sid == "s_summary" or section is reserved.section:
            continue
        groups = set()
        for claim in section.get("claims", []):
            cited = [findings_by_id[c.get("finding_id")] for c in claim.get("citations", [])
                     if c.get("finding_id") in findings_by_id]
            groups |= {f.get("result_type") for f in cited}
            if any(f.get("state") == "not_covered" for f in cited) and not accepted_about(claim, reserved) \
                    and "not measured" not in claim.get("text", "").lower():
                out.append(("R10", f"{sid}/{claim.get('claim_id', '?')}: claim for a not_covered "
                                   f"finding must say 'not measured'"))
        if len(groups) > 1:
            out.append(("R9", f"section {sid} mixes result types {sorted(str(g) for g in groups)}"))
    return out


ID_RE = re.compile(r"\b(?:rs\d+|f_[0-9a-f]+|c_[0-9a-f]+|cl_[0-9a-f]+|s_[0-9a-z_]+)\b", re.I)
# A symbol followed by ".<digit>" is a dotted version ("V2.0"), not a gene: leave it
# in so its numbers are read the same way as in the cited field, instead of
# stripping "V2" and reading a stray "0" from what is left.
GENE_RE = re.compile(r"\b[A-Z][A-Za-z]*\d[A-Za-z0-9]*\b(?!\.\d)")
NUM_RE = re.compile(r"-?\d+(?:\.\d+)?")


def normalize_num(n):
    try:
        f = float(n)
    except ValueError:
        return n
    return str(int(f)) if f == int(f) else repr(f)


def numbers_in(text):
    t = ID_RE.sub(" ", text)
    t = GENE_RE.sub(" ", t).replace("GRCh37", " ").replace("GRCh38", " ")
    return [normalize_num(n) for n in NUM_RE.findall(t)]


def collect_numbers(value, out):
    if isinstance(value, bool):
        return
    if isinstance(value, (int, float)):
        out.add(normalize_num(str(value)))
    elif isinstance(value, str):
        for n in NUM_RE.findall(value):
            out.add(normalize_num(n))
    elif isinstance(value, list):
        for v in value:
            collect_numbers(v, out)
    elif isinstance(value, dict):
        for v in value.values():
            collect_numbers(v, out)


def split_path(path):
    parts = []
    for chunk in path.split("."):
        m = re.match(r"^(\w+)((\[\d+\])*)$", chunk)
        if not m:
            parts.append(chunk)
            continue
        parts.append(m.group(1))
        for idx in re.findall(r"\[(\d+)\]", chunk):
            parts.append(int(idx))
    return parts


def resolve(root, path):
    cur = root
    for part in split_path(path):
        if isinstance(part, int):
            if not isinstance(cur, list) or part >= len(cur):
                raise KeyError(path)
            cur = cur[part]
        else:
            if not isinstance(cur, dict) or part not in cur:
                raise KeyError(path)
            cur = cur[part]
    return cur


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(65536), b""):
            h.update(block)
    return h.hexdigest()


# DP-17, PGX-3, PGX-16, PGX-20 (r252-F1): the opening of the closed medicine sentence, found whatever its case, spacing or
# Unicode form, so that an altered sentence is never mistaken for no sentence at all.
MEDICINE_SENTENCE_RE = re.compile(r"mention\s+this\s+result\s+to\s+your\s+doctor\s+or\s+pharmacist\s+before\s+starting",
                                  re.IGNORECASE)


def medicine_sentence_problem(text, gene_findings):
    """DP-17, PGX-3, PGX-16, PGX-20 (r252-F1): a claim of the s_pgx section names a medicine only in the closed sentence
    "Mention this result to your doctor or pharmacist before starting <drugs>.", and only when it cites exactly one gene
    result that is detected with a confirmed allele and a medicine is actionable for those alleles (`confirmed_drugs`);
    `<drugs>` is then exactly `drugs_phrase` of that list. Any other sentence, altered sentence or registered medicine name
    is a problem; a result with no confirmed allele names no medicine here (the exact PGF-02u claim is judged apart).
    Returns the message, or None."""
    allowed = None
    if len(gene_findings) == 1:
        finding = gene_findings[0]
        pgx = finding.get("pgx") or {}
        gene = finding.get("gene")
        if finding.get("state") == "detected" and pgx.get("alleles_detected") and isinstance(gene, str):
            drugs = confirmed_drugs(gene, pgx["alleles_detected"])
            if drugs:
                allowed = PGX_DRUG_SENTENCE.format(drugs=drugs_phrase(drugs))
    rest = text.replace(allowed, "", 1) if allowed else text
    folded = unicodedata.normalize("NFKC", rest)
    if MEDICINE_SENTENCE_RE.search(folded):
        return "medicine sentence does not match this gene result's confirmed alleles (DP-17, PGX-16)"
    low = folded.casefold()
    for key, entry in DRUGS.items():
        for name in {key, entry.get("display_name", key)}:
            if re.search(r"(?<!\w)%s(?!\w)" % re.escape(name.casefold()), low):
                return f"medicine sentence does not match this gene result's confirmed alleles: {name!r} is named outside it"
    return None



def pgf_02u_exact(text, finding):
    """True when `text` is exactly the fixed PGF-02u claim of this eligible finding (the one claim that names medicines
    without a confirmed allele)."""
    try:
        return text == pgf_02u_text(finding)
    except ValueError:
        return False

FINDING_ID_RE = re.compile(r"f_[0-9a-f]{12,}")  # the form in schema/findings.schema.json; used with fullmatch


def _content_errors(document, approved):
    """Rule 13 (RD-74) as messages that name a finding, a field and the failed item, never a value. A finding is named
    by its identifier only where that has the form of one, else by its number in the document (RD-79). The fixed list
    is read only when a finding holds a content field; a list that cannot be read approves nothing."""
    messages = ["findings document: %s %s" % problem for problem in content.document_problems(document)]
    carrying = [f for f in document["findings"] if any(field in f for field in content.CONTENT_FIELDS)]
    if carrying and approved is None:
        try:
            approved = content.load_list()
        except content.ContentError:
            pass
    for number, finding in enumerate(document["findings"], 1):
        finding_id = finding.get("finding_id")
        named = isinstance(finding_id, str) and FINDING_ID_RE.fullmatch(finding_id)
        name = finding_id if named else f"number {number}"
        for field, item in content.field_problems(finding, approved):
            again = "; run the annotation again" if item == "approved" else ""
            messages.append(f"finding {name}: {field} {item}{again}")
    return messages


# ---------------------------------------------------------------------------------------------------------------
# Rule 13 for claims, sections and routes (docs/report-content.md, RD-2 to RD-5, RD-40, RD-75, RD-83). A message names
# a section, a claim or a finding and the failed item, never a value (RD-79).
# ---------------------------------------------------------------------------------------------------------------
RESERVED_PREFIXES = ("cx_", "dl_")
# errors: [(code, message)]; section: the accepted s_detected_first section or None; claims: id() of each accepted claim.
Reserved = collections.namedtuple("Reserved", "errors section claims")


def is_reserved_claim(claim):
    cid = claim.get("claim_id")
    return isinstance(cid, str) and cid.startswith(RESERVED_PREFIXES)


def is_index_claim(claim):
    """RD-93: a claim of the medicine index, judged with that section and not as a claim of a finding."""
    cid = claim.get("claim_id")
    return isinstance(cid, str) and cid.startswith(INDEX_CLAIM_PREFIX)


def _listed(value):
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _scope_count(section):
    """How often `frequency_scope` stands in the caveat list as stored (RD-30): the schema allows a repeated id and the
    renderer prints every one."""
    caveats = section.get("caveat_ids")
    if isinstance(caveats, list):
        return caveats.count("frequency_scope")
    return 1 if isinstance(caveats, (dict, str)) and "frequency_scope" in caveats else 0


def _cites_content(claim):
    paths = (c.get("field_path") for c in _listed(claim.get("citations")))
    return any(isinstance(path, str) and split_path(path)[0] in content.CONTENT_FIELDS for path in paths)


def _result_lists(findings, extra):
    """{section id: [(claim id, finding id)]} of the result sections of a code-owned report, in the order of today: a
    main claim, then its cx_ claims (RD-75)."""
    fs = findings["findings"]
    order = {state: i for i, state in enumerate(STATE_ORDER)}
    groups = [(sid, sorted((f for f in fs if f.get("result_type") == result_type),
                           key=lambda f: order.get(f["state"], len(order))))
              for result_type, _title, sid in RESULT_TYPE_SECTIONS]
    groups += [("s_" + state, [f for f in fs if "result_type" not in f and f["state"] == state])
               for state in STATE_ORDER]
    lists = {}
    for sid, group in groups:
        for f in group:
            fid = f["finding_id"]
            ids = ["cl_" + fid[2:]] + [claim["claim_id"] for claim in extra.get(fid, ())]
            lists.setdefault(sid, []).extend((cid, fid) for cid in ids)
    return lists


def _expected_claims(findings, extra):
    """{claim id: (claim, finding id, section id, the claim id it follows)} of the expected cx_ claims."""
    sections = {result_type: sid for result_type, _title, sid in RESULT_TYPE_SECTIONS}
    out = {}
    for f in findings["findings"]:
        after = "cl_" + f["finding_id"][2:]
        for claim in extra.get(f["finding_id"], ()):
            out[claim["claim_id"]] = (claim, f["finding_id"], sections.get(f.get("result_type")), after)
            after = claim["claim_id"]
    return out


def _set_of_route(findings, report, route):
    """RD-83: `complete`, `none`, or `either` (the complete set or none; a part is an error)."""
    if not any("result_type" in f for f in findings["findings"]) or route == "full":
        return "none"
    if route in ("template", "skeleton"):
        return "complete"
    if findings.get("schema_version") == content.SCHEMA_VERSION and report.get("generated_by") in ("template", "model"):
        return "complete"
    return "either"


def accepted_about(claim, reserved):
    """True for an explanation claim that rule R13 accepted (RD-77)."""
    return id(claim) in reserved.claims and str(claim.get("claim_id")).startswith("cx_about_")


def reserved_errors(findings, report, approved=None, route=None):
    """Rule 13 on the report structure: the route and its set, every reserved claim against its frame and place,
    `s_detected_first` as a whole object, the claim list of each result section, the citations of content fields and
    the count of `frequency_scope`. `route` is `template`, `skeleton`, `full` or None for a route that is not known."""
    errors, accepted = [], set()

    def err(message):
        errors.append(("R13", message))

    if not isinstance(report, dict):
        return Reserved(errors, None, accepted)
    sections = _listed(report.get("sections"))
    claims = [(section, _listed(section.get("claims"))) for section in sections]
    detected = [i for i, s in enumerate(sections) if s.get("section_id") == DETECTED_SECTION_ID]
    present = bool(detected) or any(_scope_count(s) for s in sections) or any(
        is_reserved_claim(c) for _s, listed in claims for c in listed)
    fits = {"template": report.get("generated_by") == "template", "skeleton": report.get("generated_by") == "model",
            "full": "generated_by" not in report}
    if route is not None and not fits[route]:
        err(f"report: route {route} does not fit generated_by")
    wanted = _set_of_route(findings, report, route)
    whole = wanted == "complete" or (wanted == "either" and present)
    if not (whole or present or any(_cites_content(c) for _s, listed in claims for c in listed)):
        return Reserved(errors, None, accepted)
    try:
        expected_section, extra = expected_reserved(findings, approved)
    except (ValueError, KeyError, TypeError) as exc:
        detail = str(exc) if str(exc).startswith("finding ") else type(exc).__name__
        err(f"section {DETECTED_SECTION_ID}: the expected section cannot be built: {detail}")
        expected_section, extra = None, {}
    expected = _expected_claims(findings, extra)

    seen = set()
    for section, listed in claims:
        sid = section.get("section_id", "?")
        for index, claim in enumerate(listed):
            cid = claim.get("claim_id", "?")
            if _cites_content(claim) and (cid not in expected or claim.get("citations") != expected[cid][0]["citations"]):
                err(f"{sid}/{cid}: content field citation outside the citation list of its cx_ frame")
            if not is_reserved_claim(claim):
                continue
            if wanted == "none":
                err(f"{sid}/{cid}: reserved claim on a route that has none")
                continue
            if sid == DETECTED_SECTION_ID and cid.startswith("dl_"):
                continue  # judged with the whole section
            if cid not in expected:
                err(f"{sid}/{cid}: reserved id unknown or not called for here")
                continue
            want, fid, want_sid, after = expected[cid]
            problems = []
            if {c.get("finding_id") for c in _listed(claim.get("citations"))} - {fid}:
                problems.append("cites another finding")
            problems += [f"{key} differs from its frame" for key in ("text", "citations") if claim.get(key) != want[key]]
            if set(claim) != set(want):
                problems.append("keys differ from its frame")
            if sid != want_sid or index == 0 or listed[index - 1].get("claim_id") != after:
                problems.append("place is not directly after the claim it follows")
            if cid in seen:
                problems.append("stands more than once")
            seen.add(cid)
            for problem in problems:
                err(f"{sid}/{cid}: {problem}")
            if not problems:
                accepted.add(id(claim))

    accepted_section = None
    if detected and wanted == "none":
        err(f"section {DETECTED_SECTION_ID}: reserved content on a route that has none")
    elif detected:
        if len(detected) > 1:
            err(f"section {DETECTED_SECTION_ID}: present more than once")
        for index in detected:
            section, problems = sections[index], []
            if expected_section is None:
                problems.append("presence")
            else:
                if set(section) != set(expected_section):
                    problems.append("keys")
                problems += [key for key in ("title", "claims", "caveat_ids")
                             if section.get(key) != expected_section[key]]
            if index + 1 >= len(sections) or sections[index + 1].get("section_id") != "s_summary":
                problems.append("place")
            for problem in problems:
                err(f"section {DETECTED_SECTION_ID}: {problem} differs from the expected section")
            if not problems and len(detected) == 1:
                accepted_section = section
                accepted.update(id(c) for c in section["claims"])

    if whole:
        if expected_section is not None and not detected:
            err(f"section {DETECTED_SECTION_ID}: missing")
        for cid, (_claim, _fid, want_sid, _after) in expected.items():
            if cid not in seen:
                err(f"section {want_sid}: claim {cid} is missing")
        lists = _result_lists(findings, extra)
        other = {DETECTED_SECTION_ID, "s_summary"}
        other |= {"s_" + c["contradiction_id"] for c in findings.get("contradictions", ())}
        found = collections.Counter()
        main_ids = {"cl_" + f["finding_id"][2:] for f in findings["findings"]}
        for section, listed in claims:
            sid = section.get("section_id", "?")
            if sid == INDEX_SECTION_ID:
                continue  # RD-94: judged by index_errors, as a whole
            if sid in other:
                for claim in listed:  # RD-49: a main claim has no second home
                    cid = claim.get("claim_id")
                    if isinstance(cid, str) and cid in main_ids:
                        err(f"{sid}/{cid}: a main claim belongs only to its result section")
                continue
            if sid not in lists:
                if listed:
                    err(f"section {sid}: holds claims and is no result section")
                continue
            found[sid] += 1
            if [c.get("claim_id") for c in listed] != [cid for cid, _fid in lists[sid]] or any(
                    {x.get("finding_id") for x in _listed(c.get("citations"))} != {fid}
                    for c, (_cid, fid) in zip(listed, lists[sid])):
                err(f"section {sid}: claim list differs from the expected list")
        for sid in lists:
            if found[sid] != 1:
                err(f"section {sid}: claim list expected once, in one section")

    for section, listed in claims:
        frequency = any(id(c) in accepted and str(c.get("claim_id")).startswith("cx_frequency_") for c in listed)
        if _scope_count(section) != (1 if frequency else 0):
            err(f"section {section.get('section_id', '?')}: frequency_scope stands once with an accepted frequency "
                f"claim and not otherwise")
    return Reserved(errors, accepted_section, accepted)


def _main_claim_once(finding, sections, inferred_sex):
    """RD-93, check 3: the main claim of a finding that the index cites stands once, in the one `s_pgx`, under its own id
    and with its closed frame, and nothing else in the report carries that id or that text."""
    try:
        text, paths = closed_frame(finding, inferred_sex)
    except ValueError:
        return False
    cid = "cl_" + finding["finding_id"][2:]
    every = [(s.get("section_id"), c) for s in sections for c in _listed(s.get("claims"))]
    named = [(sid, c) for sid, c in every if c.get("claim_id") == cid]
    if len(named) != 1 or sum(1 for _sid, c in every if c.get("text") == text) != 1:
        return False
    sid, claim = named[0]
    cited = _listed(claim.get("citations"))
    return (sid == NEW_TYPE_SECTIONS["pgx_gene"] and claim.get("text") == text
            and {c.get("finding_id") for c in cited} == {finding["finding_id"]}
            and set(paths) <= {c.get("field_path") for c in cited})


def index_errors(findings, report, route=None, inferred_sex=None):
    """Rule 13 for the medicine index (RD-87, RD-90 to RD-94): whether the route has it, the main claim each line rests
    on, and the section as a whole object. Returns the errors and the accepted section or None."""
    errors = []

    def err(message):
        errors.append(("R13", message))

    if not isinstance(report, dict):
        return errors, None
    sections = _listed(report.get("sections"))
    found = [i for i, s in enumerate(sections) if s.get("section_id") == INDEX_SECTION_ID]
    for section in sections:
        sid = section.get("section_id", "?")
        for claim in _listed(section.get("claims")):
            if sid != INDEX_SECTION_ID and is_index_claim(claim):
                err(f"{sid}/{claim.get('claim_id')}: index claim outside section {INDEX_SECTION_ID}")
    try:
        expected = medicine_index_section(findings["findings"])
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        err(f"section {INDEX_SECTION_ID}: the expected section cannot be built: {type(exc).__name__}")
        return errors, None
    # RD-94: an accepted full reply has no index, and an unlabeled report of an unknown route is read as one
    refused = route == "full" or (route is None and report.get("generated_by") not in ("template", "model"))
    if expected is None or refused:
        if found:
            err(f"section {INDEX_SECTION_ID}: present where none is called for")
        return errors, None
    if not found:
        if route is not None:
            err(f"section {INDEX_SECTION_ID}: missing")
        return errors, None
    if len([s for s in sections if s.get("section_id") == NEW_TYPE_SECTIONS["pgx_gene"]]) != 1:
        err(f"section {INDEX_SECTION_ID}: the gene section it follows is expected once")
    by_id = {f["finding_id"]: f for f in findings["findings"]}
    for citation in expected["claims"][-1]["citations"]:  # the scope claim cites each finding a line cites, once
        if not _main_claim_once(by_id[citation["finding_id"]], sections, inferred_sex):
            err(f"section {INDEX_SECTION_ID}: main claim cl_{citation['finding_id'][2:]} does not stand once, as its "
                f"frame, in s_pgx")
    if len(found) > 1:
        err(f"section {INDEX_SECTION_ID}: present more than once")
    for index in found:
        section = sections[index]
        problems = ["keys"] if set(section) != set(expected) else []
        problems += [key for key in ("title", "claims", "caveat_ids") if section.get(key) != expected[key]]
        if index == 0 or sections[index - 1].get("section_id") != NEW_TYPE_SECTIONS["pgx_gene"]:
            problems.append("place")
        for problem in problems:
            err(f"section {INDEX_SECTION_ID}: {problem} differs from the expected section")
    return errors, None if errors else sections[found[0]]


def check(findings_path, report, findings=None, approved=None, route=None):
    """Return (errors, warnings) for a report IR against findings.json.

    findings may be passed in to avoid re-reading; findings_path is still used
    for the hash binding. approved is the content list of rule R13; no command
    passes one, so a command reads the fixed list. route is how stage 3 made the
    report (`template`, `skeleton`, `full`), or None for a route that is not known.
    """
    if findings is None:
        with open(findings_path) as fh:
            findings = json.load(fh)

    errors, warnings = [], []

    def err(code, msg):
        errors.append((code, msg))

    try:
        import jsonschema
        schema_path = os.path.join(os.path.dirname(__file__), "..", "schema", "report_ir.schema.json")
        with open(schema_path) as fh:
            schema = json.load(fh)
        for e in jsonschema.Draft202012Validator(schema).iter_errors(report):
            err("schema", f"{list(e.path)}: {e.message}")
    except ImportError:
        warnings.append(("schema", "jsonschema not installed; structural checks skipped"))

    findings_by_id = {f["finding_id"]: f for f in findings["findings"]}
    for message in _content_errors(findings, approved):
        err("R13", message)
    provenance = findings.get("provenance")
    build = provenance.get("genome_build") if isinstance(provenance, dict) else None
    for f in findings["findings"]:
        # RD-86: judged on the finding, cited or not
        problem = content.population_record_problem(f, build)
        if problem:
            err("R13", content.population_record_message("finding %s" % f.get("finding_id"), problem))
    inferred_sex = (findings.get("provenance") or {}).get("inferred_sex")
    malformed = False
    for f in findings["findings"]:
        # PGX-5 (r262 F-11, with r260 F-02): a gene result whose pgx object is missing a frame field, or holds a field of
        # the wrong type or outside its closed set or range, is an R12 frame error whether or not a claim cites it: the
        # frames and the closed-frame equality are built from this object, so a malformed one is no oracle. The message
        # names the finding and the fields, never a value.
        if f.get("result_type") == "pgx_gene":
            try:
                require_pgx(f)
            except ValueError as exc:
                err("R12", f"{R12_FRAME_MESSAGE} of finding {f.get('finding_id')}: {exc}")
                malformed = True
    if malformed:
        return errors, warnings  # the later rules read the same fields; none of them can be judged on a malformed object
    for f in findings["findings"]:
        # PGX-10, PGX-13 (r228-D): a single-marker gene never carries a source phenotype term, whatever a claim prints.
        pgx = f.get("pgx") or {}
        if f.get("result_type") == "pgx_gene" and pgx.get("class") != "haplotype" and pgx.get("phenotype_term") is not None:
            err("R2", f"finding {f.get('finding_id')}: a single-marker gene cannot carry a phenotype term")
    for f in findings["findings"]:
        # D-F02: the warning of a result with no held frequency is judged on the finding, cited or not
        problem = content.unheld_caution_problem(f)
        if problem:
            err("R2", problem)
    contradiction_ids = {c["contradiction_id"] for c in findings["contradictions"]}
    # RD-2 to RD-5, RD-40, RD-75, RD-83; what it accepts is what the amended rules below leave out (RD-77)
    reserved = reserved_errors(findings, report, approved, route)
    errors += reserved.errors
    # RD-87 to RD-94: the medicine index; only an accepted one may cite a gene result
    index_problems, index_section = index_errors(findings, report, route, inferred_sex)
    errors += index_problems

    want = sha256_file(findings_path)
    if report.get("findings_hash") != want:
        # r256 (owner answer, privacy fix): the message names the two hashes, never the findings path; a violation
        # message can reach a model in the full-mode repair turn (stage3/run.py run_full), online included.
        err("hash", f"findings_hash {report.get('findings_hash')!r} != sha256 of the findings file {want}")

    # RD-86: a report that code did not write names its own sections
    full_layout = isinstance(report, dict) and "generated_by" not in report
    referenced = set()
    homes = set()  # RD-49: cited by a claim that is not reserved and not in the list of detected results
    reported_contradictions = set()

    for section in report.get("sections", []):
        sid = section.get("section_id", "?")
        caveat_ids = set(section.get("caveat_ids", []))
        if "array_limits" not in caveat_ids:
            err("R6", f"section {sid}: missing required caveat_id 'array_limits'")
        if sid in NEW_TYPE_SECTIONS.values() and "prompt_scope" not in caveat_ids:
            # DP-22 (r245 item 3): every new-type section carries prompt_scope as well as array_limits.
            err("R6", f"section {sid}: missing required caveat_id 'prompt_scope'")
        for cvid in caveat_ids:
            if cvid not in CAVEAT_REGISTRY:
                err("R6", f"section {sid}: unknown caveat_id {cvid!r}")
        # D-F02, F02: the caveat follows what the section cites, never the document
        needs_confirm, no_rare = content.section_cautions(section, findings)
        if needs_confirm and "array_confirm" not in caveat_ids:
            err("R2", f"section {sid}: a cited finding requires caveat_id 'array_confirm'")
        if not needs_confirm and "array_confirm" in caveat_ids:
            err("R6", f"section {sid}: caveat_id 'array_confirm' needs a cited result with no held frequency")
        if list(section.get("caveat_ids", [])).count("array_confirm") > 1:
            err("R6", f"section {sid}: caveat_id 'array_confirm' appears more than once")
        if no_rare and "rare_ppv" in caveat_ids:
            err("R6", f"section {sid}: caveat_id 'rare_ppv' needs a cited detected rare or ultra_rare result")
        # RD-86, RD-97: counted on the stored list, so a doubled caveat is seen; a legacy finding calls for neither
        due = content.section_scope_caveats(section, findings, full_layout)
        for cvid in content.SCOPE_CAVEAT_IDS:
            stands = list(section.get("caveat_ids", [])).count(cvid)
            if stands != (cvid in due):
                err("R6", f"section {sid}: caveat_id {cvid!r} stands {stands} time(s) and the section's citations call "
                          f"for {int(cvid in due)}")
        # PGX-21 (r259 F-06): a gene-specific caveat only in a section that cites a gene result of its gene.
        cited_genes = {findings_by_id[c.get("finding_id")].get("gene") for claim in section.get("claims", [])
                       for c in claim.get("citations", []) if c.get("finding_id") in findings_by_id
                       and findings_by_id[c.get("finding_id")].get("result_type") == "pgx_gene"}
        for cvid in sorted(caveat_ids & set(GENE_CAVEATS)):
            if GENE_CAVEATS[cvid] not in cited_genes:
                err("R6", f"section {sid}: caveat_id {cvid!r} needs a cited {GENE_CAVEATS[cvid]} gene result in the "
                          f"section")
        reported_contradictions |= set(section.get("contradiction_ids", []))
        section_type = SECTION_RESULT_TYPES.get(sid)
        # RD-93: the index is read with the scans of the gene results, and is no finding section
        scan_type = "pgx_gene" if sid == INDEX_SECTION_ID else section_type
        if scan_type is not None:
            # DP-21 R12 (S4): every caveat of a new-type section is scanned, exempt only by whole-text equality with a
            # text registered for this result type; identifiers are those of the findings the section cites.
            section_cited = [findings_by_id[c.get("finding_id")] for claim in section.get("claims", [])
                             for c in claim.get("citations", []) if c.get("finding_id") in findings_by_id]
            for cvid in sorted(caveat_ids):
                if cvid in CAVEAT_REGISTRY:
                    for hit in r12_hits(CAVEAT_REGISTRY[cvid], scan_type, "caveat",
                                        r12_cited_identifiers(section_cited)):
                        err("R12", f"section {sid}: caveat {cvid!r} is not registered for {scan_type} and reads {hit}")

        for claim in section.get("claims", []):
            cid = claim.get("claim_id", "?")
            text = claim.get("text", "")
            citations = claim.get("citations", [])
            if not citations:
                err("R7", f"{sid}/{cid}: claim has no citations")
            allowed = set()
            cited_objs = []
            for cit in citations:
                fid = cit.get("finding_id")
                fpath = cit.get("field_path", "")
                if fid == "provenance":
                    root = findings["provenance"]
                elif fid in findings_by_id:
                    root = findings_by_id[fid]
                    referenced.add(fid)
                    if sid != DETECTED_SECTION_ID and not is_reserved_claim(claim) and not is_index_claim(claim):
                        homes.add(fid)
                else:
                    err("R7", f"{sid}/{cid}: citation references unknown finding_id {fid!r}")
                    continue
                try:
                    val = resolve(root, fpath)
                except KeyError:
                    err("R7", f"{sid}/{cid}: field_path {fpath!r} does not resolve in {fid}")
                    continue
                collect_numbers(val, allowed)

                fobj = findings_by_id.get(fid)
                if not fobj:
                    continue
                cited_objs.append(fobj)
                state = fobj.get("state")
                req = STATE_CAVEAT.get(state)
                if req and req not in caveat_ids:
                    err("R2", f"{sid}/{cid}: finding {fid} state={state} requires caveat_id {req!r} in section {sid}")
                if fobj.get("call", {}).get("strand") == "ambiguous" and "strand_ambiguous" not in caveat_ids:
                    err("R2", f"{sid}/{cid}: finding {fid} strand ambiguous requires caveat_id 'strand_ambiguous'")
                if NEW_TYPE_SECTIONS.get(fobj.get("result_type")) == sid:
                    # PGX-21, DP-22 (r217-F7): the finding's own new-type section carries every registered caveat the
                    # finding carries (the Summary only counts states).
                    for ctext in fobj.get("caveats", ()):
                        key = CAVEAT_BY_TEXT.get(ctext)
                        # the rare caution follows what the section cites (below), never a finding's text alone
                        if key and key not in caveat_ids and (key != "rare_ppv" or not no_rare):
                            err("R6", f"{sid}/{cid}: finding {fid} carries caveat {key!r}, missing from section {sid}")
                rarity = fobj.get("confidence", {}).get("array_reliability", {}).get("rarity_class")
                if rarity in ("rare", "ultra_rare") and state == "detected" and "rare_ppv" not in caveat_ids:
                    err("R2", f"{sid}/{cid}: rare finding {fid} requires caveat_id 'rare_ppv'")
                if strong_wording_forbidden(fobj):
                    low = text.lower()
                    for w in STRONG_WORDS:
                        if w in low:
                            err("R3", f"{sid}/{cid}: strong wording {w!r} on non-established evidence (finding {fid})")

            for n in numbers_in(text):
                if n not in allowed:
                    err("R1", f"{sid}/{cid}: number {n!r} not found in any cited field (invented value?)")
            low = text.lower()
            for p in PRESCRIPTIVE:
                if p in low:
                    err("R4", f"{sid}/{cid}: prescriptive language {p!r}")
            for problem in semantic_violations(text, cited_objs):
                err("R2", f"{sid}/{cid}: {problem}")
            # RD-77: an accepted explanation claim is its own frame, so the closed frames below do not judge it.
            about = accepted_about(claim, reserved)
            if section_type is not None:
                # DP-16 step 1 (S4): a claim of a new-type section is exactly the closed frame of its one cited finding.
                problem = None if about else closed_frame_problem(text, cited_objs, section_type, inferred_sex,
                                                                  citations)
                if problem:
                    err("R12", f"{sid}/{cid}: {problem}")
            elif (sid != "s_summary" and section is not reserved.section and section is not index_section
                    and any(f.get("result_type") in R12_RESULT_TYPES for f in cited_objs)):
                # DP-7, DP-16: a new-type finding is stated only by its closed frame in its own section; the Summary's
                # counting claims are the one other place that cites it.
                err("R12", f"{sid}/{cid}: {R12_FRAME_MESSAGE}: a claim outside s_discussion_prompts and s_pgx cites a "
                           f"finding of a new result type")
            if scan_type is not None:
                # DP-21 R12 (S4): steps 0 to 4 and 3a on every claim of a new-type section, in every report. RD-93: an
                # index claim has the same scan and no exemption, which its own kind gives it.
                for hit in r12_hits(text, scan_type, "claim" if section_type else "index",
                                    r12_cited_identifiers(cited_objs)):
                    err("R12", f"{sid}/{cid}: forbidden wording for {scan_type}: {hit}")
            # each cited finding once, however many fields of it the claim cites (r252-F1)
            pgx_cited = list({f["finding_id"]: f for f in cited_objs if f.get("result_type") == "pgx_gene"}.values())
            if sid == "s_pgx" and not any(pgf_02u_exact(text, f) for f in pgx_cited):
                problem = medicine_sentence_problem(text, pgx_cited)
                if problem:
                    err("R2", f"{sid}/{cid}: {problem}")
            if pgx_cited:
                if sid == "s_pgx" and not about:
                    for finding in pgx_cited:
                        try:
                            expected = pgf_02u_text(finding)
                        except ValueError as problem:
                            err("R2", f"{sid}/{cid}: {problem}")
                            continue
                        # PGF-01 and PGF-02 carry the same DP-17 drug sentence (r246 item 4), so it marks a PGF-02u
                        # claim only for a result with no confirmed allele; PGF-02m never names a medicine.
                        confirmed = bool((finding.get("pgx") or {}).get("alleles_detected"))
                        looks_like_pgf_02u = ("no named allele and no source phenotype term can be given" in text
                                              or ("Mention this result to your doctor or pharmacist before starting" in text
                                                  and not confirmed))
                        if (expected is not None and text != expected) or (expected is None and looks_like_pgf_02u):
                            err("R2", f"{sid}/{cid}: PGF-02u does not match the eligible finding and its medicines")
                # PGX-5 (r224-D-D2): a claim names a star allele only if a cited gene result detected it; a labelled
                # marker is never shown under a source star name.
                shown = {a for f in pgx_cited for a in (f.get("pgx") or {}).get("alleles_detected", ())}
                printed = set()
                for finding in pgx_cited:
                    pgx = finding.get("pgx") or {}
                    # PGX-10 (r228-D): only a complete haplotype result with a confirmed allele and no unresolved phasing
                    # authorizes its own term; the field of any other result is never trusted.
                    if (finding.get("state") == "detected" and finding.get("chromosome") != "X"
                            and pgx.get("class") == "haplotype" and pgx.get("completeness") == "complete"
                            and pgx.get("phasing") in ("not_needed", "resolved") and pgx.get("alleles_detected")
                            and pgx.get("phenotype_term") in PHENOTYPE_TERMS):
                        printed.add(pgx["phenotype_term"])
                # PGX-10, PGX-13, PGX-20 (r224-D-D1, D-D3): a source term only as the cited result's own term;
                # never for a single-marker gene, an unphased-ambiguous genotype or an all-reference result.
                for term in sorted({m.group().lower() for m in PHENOTYPE_RE.finditer(text)} - printed):
                    err("R2", f"{sid}/{cid}: phenotype term {term!r} is not the term of a cited gene result")
                for token in sorted(set(STAR_NAME_RE.findall(text)) - shown):
                    err("R2", f"{sid}/{cid}: star name {token!r} is not an allele detected in a cited gene result")
            if any(f.get("result_type") == "pgx_gene" for f in cited_objs) and REFERENCE_WORD.search(text):
                # PGX-12 (r217-F1): a gene result is several markers; it never states a reference genotype.
                err("R2", f"{sid}/{cid}: a gene result cannot state a reference genotype (PGX-12)")

    for code, msg in unknown_result_type_violations(findings):
        err(code, msg)
    if report.get("generated_by") == "template" and any("result_type" in f for f in findings["findings"]):
        for code, msg in release_template_violations(report, findings_by_id, reserved):
            err(code, msg)
        for code, msg in section_only_violations(report, findings_by_id):
            err(code, msg)
    else:
        # DP-7/DP-8 for model and unlabeled reports: only the named-section rule of the
        # new result types applies; the three existing types keep their behavior.
        for code, msg in section_only_violations(report, findings_by_id, template=False):
            err(code, msg)

    for cid in sorted(contradiction_ids - reported_contradictions):
        err("R5", f"contradiction {cid} not reported in any section")

    omitted = {o["finding_id"] for o in report.get("omitted_findings", [])}
    all_ids = set(findings_by_id)
    for fid in sorted(all_ids - homes - omitted):
        err("R7", f"finding {fid} is neither cited nor listed in omitted_findings")
    for fid in sorted(referenced & omitted):
        err("R7", f"finding {fid} is both cited and omitted")
    for fid in sorted(omitted - all_ids):
        err("R7", f"omitted_findings references unknown finding {fid}")

    return errors, warnings


def main(argv):
    if len(argv) != 3:
        print(__doc__)
        return 2
    findings_path, report_path = argv[1], argv[2]
    with open(report_path) as fh:
        report = json.load(fh)

    errors, warnings = check(findings_path, report)
    for code, msg in warnings:
        print(f"[warn] {code}: {msg}")
    if not errors:
        print(f"OK: {report_path} satisfies all rules against {findings_path}")
        return 0
    print(f"FAIL: {len(errors)} violation(s)")
    for code, msg in errors:
        print(f"  [{code}] {msg}")
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
