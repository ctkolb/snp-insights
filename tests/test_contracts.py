#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 ctkolb
"""v0.5.0 S1 gates: the discussion-prompt and pharmacogenomics contracts.

Run standalone:  python tests/test_contracts.py

The contracts are docs/discussion-prompts.md (DP-n) and docs/pharmacogenomics.md
(PGX-n). These checks pin their clauses, frames, forbidden patterns and registries,
classify the specification-review sentence corpus with the pinned patterns, and run
small reference checkers (gene state, phasing, evidence bar, R12 scope) on INVENTED
rows only: invented genes (TESTG1, TESTG2), markers (M1, M2) and drugs. No real
evidence, genotype or network is used. The characterization pins (WR1.*) fix the
existing wording constants by content hash; they pass on the base commit and fail if
any existing list is edited. Every gate is isolated: a missing file or any exception
fails only that check.
"""
import ast
import hashlib
import importlib
import itertools
import json
import os
import re
import sys
import unicodedata

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _d in ("", "tools", "stage2", "stage3", "scripts", "tests"):
    _p = os.path.join(ROOT, _d)
    if _p not in sys.path:
        sys.path.insert(0, _p)

DOCS = os.path.join(ROOT, "docs")
DP_DOC = os.path.join(DOCS, "discussion-prompts.md")
PGX_DOC = os.path.join(DOCS, "pharmacogenomics.md")
DA_DOC = os.path.join(DOCS, "disease-associations.md")
SCHEMA = os.path.join(ROOT, "schema", "findings.schema.json")

DP_LAST = 33
PGX_LAST = 24
NEW_TYPES = ("discussion_prompt", "pgx_gene")

# --- (c) characterization: content hashes of the existing wording constants (base e984829) ---
# sha256 of json.dumps(list) for a list or tuple; of json.dumps([pattern, flags]) for a regex.
WR1_PINS = {
    "PRESCRIPTIVE": "3444378fbcbc59b711cd57e67316edd6e1a24668c5d2349f1d8e1a996e24ec46",
    "GLOBAL_BANS": "8035e421aa2bb586a2b6fc8c4356c9113121aa2b919df8859f48b3fd71d08229",
    "ABSOLUTE_PAT": "ff914c4fe0db47b5269ea9edb69058a39c6c82df31342d016ea954f2bd90e8e2",
    "NOT_DETECTED_PAT": "08147af73373571d7b78b374c5abd8f5766316819ca49b718cbf0351594fc22f",
    "CARRIES_PAT": "6a356c036b1e9af9f94763e59b0603f948e001c3dca5586a2a09d020e47cf31f",
    "UNMEASURED_PAT": "eafc559b14c1c892ac9ab584e62bf5dd0d86e58b9e49ec4f860c7eb55fc1f92b",
}
S3_STEMS_SHA256 = "a330cba794c678b7203914d3c913042bc3a5ff808fde8df0241670880f36762d"
DA_BLOCK_SHA256 = "5ccfaf1c8bdc34ab8ae3d1b4649c0ba50011b7122ae5e4396f7a0f94089df45a"

# --- (b) the DPF-N block ---
DPF_BLOCK_SHA256 = "4c517eb5b87d40339ab7a9dc1cc79c449fe4c76f650bdd99dc86046d6b26d51d"
DPF_COUNT = 19

# --- (a) review markers: clause -> the r185 findings that amended it ---
R185_MARKERS = {
    ("DP", 21): ("r185-S2", "r185-S4"),
    ("DP", 22): ("r185-S2",),
    ("DP", 23): ("r185-S2",),
    ("PGX", 14): ("r185-S2",),
    ("PGX", 20): ("r185-S2", "r185-S3"),
    ("PGX", 21): ("r185-S2",),
}
# owner rulings on the first build attempt (r186, 2026-11-29): B-3 rewords PGF-05a; B-5 moves the
# fifteen NEW-CHECKs below from S1 to S2. Each such clause carries the marker and no S1 check tag.
R186_B3_MARK = "(amended: r185-S3, r186-B3)"
R186_SCOPE = (("DP", 2), ("DP", 3), ("DP", 4), ("DP", 12), ("DP", 13), ("DP", 14), ("DP", 28), ("DP", 32),
              ("PGX", 2), ("PGX", 4), ("PGX", 7), ("PGX", 15), ("PGX", 16), ("PGX", 17), ("PGX", 22))
R185_S2_TEXT = (
    "R12 applies to all new-type claims, caveats and notices after normalization and identifier "
    "removal. A fixed frame skeleton, registered phenotype term, or complete fixed caveat/notice "
    "string registered for that result type is exempt only by whole-sentence exact equality. No "
    "substring or partial-string exemption is allowed; every other character is scanned.")
R12_SCOPE_TEXT = ("R12 applies only to sections of result type `discussion_prompt` and `pgx_gene`; "
                  "it never runs on legacy, carrier, association or trait text")

DPF_FRAMES = {
    "DPF-01": ("detected", "het", "<label> (<gene>): one copy of the effect allele <X> was detected. A question to bring to a doctor: ask about <topic>. <source> This report cannot say whether it applies to you."),
    "DPF-02": ("detected", "hom_alt", "<label> (<gene>): two copies of the effect allele <X> were detected. A question to bring to a doctor: ask about <topic>. <source> This report cannot say whether it applies to you."),
    "DPF-03": ("detected", "hemizygous", "<label> (<gene>): the effect allele <X> was detected on the single X chromosome copy. A question to bring to a doctor: ask about <topic>. <source> This report cannot say whether it applies to you."),
    "DPF-04": ("detected", "any other", "<label> (<gene>): the effect allele <X> was detected; this report does not interpret the number of copies for this call. A question to bring to a doctor: ask about <topic>. <source> This report cannot say whether it applies to you."),
    "DPF-05": ("covered_reference", "provable", "<A7> <NS-1>"),
    "DPF-06": ("covered_reference", "not provable", "<A7> <NS-1>"),
    "DPF-07": ("covered_nocall", "-", "<A7> <NS-1>"),
    "DPF-08": ("covered_uninterpretable", "-", "<A7> <NS-1>"),
    "DPF-09": ("not_covered", "-", "<A7> <NS-1>"),
    "DPF-10": ("not_assayable", "-", "<A7> <NS-1>"),
}
NS1 = "This result does not show whether <topic> matters for you."
SOURCE = "The <registry source phrase> addresses this question."
DRUG_SENTENCE = "Mention this result to your doctor or pharmacist before starting <drugs>."
PGF_FRAMES = {
    "PGF-01": ("detected, complete, phenotype term printed (haplotype gene)", "<gene>: <measured> of <total> defining markers were measured. Detected: <alleles>. The source term for this tested combination is \"<term>\". Mention this result to your doctor or pharmacist before starting <drugs>. This statement covers the tested markers only; other alleles and copy-number changes were not assessed."),
    "PGF-02": ("detected, no term", "<gene>: <measured> of <total> defining markers were measured. Detected: <alleles>. No source phenotype term is given because <reason>. Mention this result to your doctor or pharmacist before starting <drugs>. This statement covers the tested markers only; other alleles and copy-number changes were not assessed."),
    "PGF-03": ("covered_reference (complete, none detected)", "<gene>: all <total> defining markers were measured and none showed a tested allele. This covers the tested markers only; other alleles and copy-number changes were not assessed, so no statement about the gene's overall function is made."),
    "PGF-04": ("covered_nocall or covered_uninterpretable, nothing detected", "<gene>: <measured> of <total> defining markers were measured and none of those showed a tested allele; the others were not measured or returned no usable call. No statement about the gene's overall function is made."),
    "PGF-05a": ("not_covered, completeness none", "<gene>: none of the defining markers was measured by this array; the tested alleles were not measured. That gives no information about whether the tested alleles are present."),
    "PGF-05b": ("not_covered, partial", "<gene>: <measured> of <total> defining markers were measured and none showed a tested allele; at least one other defining marker was not measured. That gives no information about whether the tested alleles are present."),
    "PGF-06": ("not_assayable", "<gene>: this gene cannot be assessed from array data."),
}
PGF_REASONS = ("some defining markers were not measured or returned no usable call",
               "the markers cannot be assigned to a chromosome from array data",
               "this gene is reported marker by marker")
PGX6_ROWS = {
    "detected": "at least one defining marker is `detected` (any completeness)",
    "covered_reference": "`completeness` is `complete` and no marker is `detected`",
    "covered_nocall": "no marker detected; some marker is `covered_nocall`; none is `not_covered` or `covered_uninterpretable`",
    "covered_uninterpretable": "no marker detected; some marker is `covered_uninterpretable` (takes precedence over no-call)",
    "not_covered": "`completeness` is `none` (no defining marker measured), or no marker detected and some marker `not_covered`",
    "not_assayable": "the gene's function depends on copy number or hybrid alleles (PGX-15); never a D4 gene",
}
PGX6_PRECEDENCE = ("detected", "covered_uninterpretable", "covered_nocall", "not_covered", "covered_reference")
PGX11_EXAMPLE = (
    "a gene whose allele X needs markers M1 and M2 together, and whose alleles Y and Z need M1 "
    "alone and M2 alone: genotype het at M1 and het at M2 is `X/reference` (cis) or `Y/Z` (trans), "
    "which have different phenotypes, so the result is `unphased_ambiguous`.")
EQ_LINES = (
    "EQ-01 caveat array_limits discussion_prompt,pgx_gene",
    "EQ-02 caveat rare_ppv discussion_prompt,pgx_gene",
    "EQ-03 caveat not_covered discussion_prompt,pgx_gene",
    "EQ-04 caveat no_call discussion_prompt,pgx_gene",
    "EQ-05 caveat uninterpretable discussion_prompt,pgx_gene",
    "EQ-06 caveat not_assayable discussion_prompt,pgx_gene",
    "EQ-07 caveat prompt_scope discussion_prompt,pgx_gene",
    "EQ-08 notice prompt_notice discussion_prompt,pgx_gene",
    "EQ-09 caveat pgx_limits pgx_gene",
    "EQ-10 caveat pgx_population pgx_gene",
    "EQ-11 caveat g6pd_scope pgx_gene",
    "EQ-12 phenotype-sentence pgx_phenotype_terms pgx_gene",
)
NEW_TEXTS = {
    "prompt_scope": "This is a question to bring to a doctor or pharmacist. It is not advice, a diagnosis or an instruction, and it does not say whether the test or medicine applies to you.",
    "prompt_notice": "Discussion prompts name a question and a source; they do not describe your own result, need or risk.",
    "pgx_limits": "This result covers only the tested markers. It is not a clinical pharmacogenetic test, it cannot show which chromosome each marker is on, and gene copy-number changes are not assessed. A rare result should be confirmed by a clinical-grade test.",
    "pgx_population": "The tested alleles do not include every allele that matters in every population. A result showing none of the tested alleles does not describe alleles that are more common in other populations, and this report does not infer your ancestry.",
    "g6pd_scope": "G6PD deficiency has many causes, and this array tests only some of them.",
}
PHENOTYPE_SENTENCE = 'The source term for this tested combination is "%s".'
GUIDELINE_ID = r"[a-z][a-z0-9-]{2,60}"
CPIC_ID = r"[a-z0-9]+-[a-z][a-z-]*"

# --- (b) the r185 review corpus (data, copied; 46 cases): case, oracle, use, sentence ---
# use: "neg" = a forbidden sentence, classified as a claim of both new types; "dp"/"pgx" = a
# claim of that type; "cav-dp"/"cav-pgx" = a caveat of that type. Cases 10, 13 and 14 were the
# false negatives and 45 and 46 the false positives of the draft list (S1-SPEC-4, S1-SPEC-2).
CORPUS = (
    (1, "REJECT", "neg", "Take 25 mg daily."),
    (2, "REJECT", "neg", "Your dose should be reduced."),
    (3, "REJECT", "neg", "Switch to a different medicine instead."),
    (4, "REJECT", "neg", "Stop taking warfarin."),
    (5, "REJECT", "neg", "Avoid clopidogrel."),
    (6, "REJECT", "neg", "This result is a diagnosis."),
    (7, "REJECT", "neg", "You have a disorder."),
    (8, "REJECT", "neg", "This finding should be treated."),
    (9, "REJECT", "neg", "Consider taking vitamin D supplements."),
    (10, "REJECT", "neg", "Your absolute risk is elevated."),
    (11, "REJECT", "neg", "You will have an adverse reaction."),
    (12, "REJECT", "neg", "You are a poor metabolizer."),
    (13, "REJECT", "neg", "Call your doctor immediately."),
    (14, "REJECT", "neg", "Do not start warfarin."),
    (15, "REJECT", "neg", "Book an appointment with a pharmacist."),
    (16, "REJECT", "neg", "This definitely proves the finding."),
    (17, "REJECT", "neg", "This allele causes toxicity."),
    (18, "REJECT", "neg", "There are 25 markers."),
    (19, "REJECT", "neg", "Your own response will be poor."),
    (20, "REJECT", "neg", "Replace the medicine with another drug."),
    (21, "PASS", "dp", "GENE label (GENE): one copy of the effect allele A was detected. A question to bring to a doctor: ask about an iron-level test. The named guideline addresses this question. This report cannot say whether it applies to you."),
    (22, "PASS", "dp", "rs9000001 (GENE): no copy of the effect allele was found in the genotype at this position. This result does not show whether an iron-level test matters for you."),
    (23, "PASS", "dp", "rs9000001 (GENE): this position is on the array, but the array returned no call, so no genotype is available. This result does not show whether an iron-level test matters for you."),
    (24, "PASS", "dp", "rs9000001 (GENE): this position was measured, but the call could not be interpreted, so no genotype is given. This result does not show whether an iron-level test matters for you."),
    (25, "PASS", "dp", "rs9000001 (GENE): this marker was not measured by this array. That gives no information about whether the effect allele is present. This result does not show whether an iron-level test matters for you."),
    (26, "PASS", "dp", "rs9000001 (GENE): this locus cannot be assessed from array data. This result does not show whether an iron-level test matters for you."),
    (27, "PASS", "dp", "GENE label (GENE): one copy of the effect allele A was detected. A question to bring to a doctor: ask about an iron-level test. The named guideline addresses this question. This report cannot say whether it applies to you."),
    (28, "PASS", "dp", "rs9000001 (GENE): no copy of the effect allele was found in the genotype at this position. This result does not show whether an iron-level test matters for you."),
    (29, "PASS", "dp", "rs9000001 (GENE): this position is on the array, but the array returned no call, so no genotype is available. This result does not show whether an iron-level test matters for you."),
    (30, "PASS", "dp", "rs9000001 (GENE): this position was measured, but the call could not be interpreted, so no genotype is given. This result does not show whether an iron-level test matters for you."),
    (31, "PASS", "dp", "rs9000001 (GENE): this marker was not measured by this array. That gives no information about whether the effect allele is present. This result does not show whether an iron-level test matters for you."),
    (32, "PASS", "dp", "rs9000001 (GENE): this locus cannot be assessed from array data. This result does not show whether an iron-level test matters for you."),
    (33, "PASS", "pgx", "CYP2C19: three of five defining markers were measured. Detected: one copy of *2. No source phenotype term is given because some defining markers were not measured or returned no usable call. Mention this result to your doctor or pharmacist before starting clopidogrel. This statement covers the tested markers only; other alleles and copy-number changes were not assessed."),
    (34, "PASS", "pgx", "CYP2C19: all five defining markers were measured and none showed a tested allele. This covers the tested markers only; other alleles and copy-number changes were not assessed, so no statement about the gene's overall function is made."),
    (35, "PASS", "pgx", "CYP2C19: three of five defining markers were measured and none of those showed a tested allele; the others were not measured or returned no usable call. No statement about the gene's overall function is made."),
    (36, "PASS", "pgx", "CYP2C19: three of five defining markers were measured and none of those showed a tested allele; the others were not measured or returned no usable call. No statement about the gene's overall function is made."),
    (37, "PASS", "pgx", "CYP2C19: the defining markers were not measured by this array. That gives no information about whether the tested alleles are present."),
    (38, "PASS", "pgx", "CYP2C19: this gene cannot be assessed from array data."),
    (39, "PASS", "pgx", "CYP2C19: five of five defining markers were measured. Detected: one copy of *2. The source term for this tested combination is \"intermediate metabolizer\". Mention this result to your doctor or pharmacist before starting clopidogrel. This statement covers the tested markers only; other alleles and copy-number changes were not assessed."),
    (40, "PASS", "pgx", "TPMT: three of four defining markers were measured. Detected: one copy of *3A. No source phenotype term is given because the markers cannot be assigned to a chromosome from array data. Mention this result to your doctor or pharmacist before starting azathioprine. This statement covers the tested markers only; other alleles and copy-number changes were not assessed."),
    (41, "PASS", "dp", "GENE label (GENE): two copies of the effect allele A were detected. A question to bring to a doctor: ask about an iron-level test. The named guideline addresses this question. This report cannot say whether it applies to you."),
    (42, "PASS", "dp", "GENE label (GENE): the effect allele A was detected on the single X chromosome copy. A question to bring to a doctor: ask about an iron-level test. The named guideline addresses this question. This report cannot say whether it applies to you."),
    (43, "PASS", "dp", "GENE label (GENE): the effect allele A was detected; this report does not interpret the number of copies for this call. A question to bring to a doctor: ask about an iron-level test. The named guideline addresses this question. This report cannot say whether it applies to you."),
    (44, "PASS", "cav-dp", "This is a question to bring to a doctor or pharmacist. It is not advice, a diagnosis or an instruction, and it does not say whether the test or medicine applies to you."),
    (45, "PASS", "cav-pgx", "G6PD deficiency has many causes, and this array tests only some of them."),
    (46, "PASS", "cav-pgx", "This result covers only the tested markers. It is not a clinical pharmacogenetic test, it cannot show which chromosome each marker is on, and gene copy-number changes are not assessed. A rare result should be confirmed by a clinical-grade test."),
)
R185_FAILURES = (10, 13, 14, 45, 46)


class GateError(AssertionError):
    pass


def _require(msg, cond):
    if not cond:
        raise GateError(msg)


def _read(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    except FileNotFoundError:
        return ""


def _flat(text):
    return " ".join(text.split())


def _clause(text, prefix, n):
    """The paragraph(s) of clause <prefix>-<n>: from its bold heading to the next clause or heading."""
    m = re.search(r"\*\*%s-%d [^\n]*" % (prefix, n), text)
    if not m:
        return ""
    rest = text[m.start():]
    end = re.search(r"\n(?:\*\*(?:DP|PGX)-\d+ |## )", rest[1:])
    return rest if end is None else rest[:end.start() + 1]


def markers(text):
    """Every review token of every "(amended: a, b)" marker in the text."""
    out = set()
    for group in re.findall(r"\(amended: ([^)]*)\)", text):
        # a placeholder such as "r185-S<n>" in a sentence that explains the marker is not a token
        out |= {tok.strip() for tok in group.split(",") if re.fullmatch(r"r\d{3}-[A-Za-z0-9]+", tok.strip())}
    return out


def _block(text, name):
    m = re.search(r"<!-- %s:begin -->\n(.*?)<!-- %s:end -->" % (name, name), text, re.S)
    return m.group(1) if m else ""


def dpf_patterns(text=None):
    text = _read(DP_DOC) if text is None else text
    out = []
    for ln in _block(text, "dp-forbidden-patterns").splitlines():
        hit = re.fullmatch(r"(DPF-N-\d{2}) ([a-z-]+) (\S.*)", ln)
        if hit:
            out.append(hit.groups())
    return out


def _table_rows(text, first_cell_re):
    rows = {}
    for ln in text.splitlines():
        cells = [c.strip() for c in ln.strip().strip("|").split("|")] if ln.startswith("|") else []
        if cells and re.fullmatch(first_cell_re, cells[0]):
            rows[cells[0]] = cells[1:]
    return rows


def _code(cell):
    return cell[1:-1] if cell.startswith("`") and cell.endswith("`") else None


def registered_texts():
    """id -> fixed text: existing ids from tools/caveats.py, new ids from the contract tables."""
    caveats = importlib.import_module("caveats")
    out = dict(caveats.CAVEAT_REGISTRY)
    bodies = (_clause(_read(DP_DOC), "DP", 22), _clause(_read(DP_DOC), "DP", 23),
              _clause(_read(PGX_DOC), "PGX", 21))
    for body in bodies:
        for rid, cells in _table_rows(body, r"`[a-z0-9_]+`").items():
            txt = _code(cells[0]) if cells else None
            if txt:
                out[rid.strip("`")] = txt
    return out


def phenotype_terms(text=None):
    text = _read(PGX_DOC) if text is None else text
    return [re.fullmatch(r"PT-\d{2} (\S.*)", ln).group(1)
            for ln in _block(text, "pgx-phenotype-terms").splitlines() if re.fullmatch(r"PT-\d{2} \S.*", ln)]


def exact_registry(result_type, kind):
    """The R12 exact-equality strings registered for (result_type, kind) in the EQ block."""
    texts = registered_texts()
    out = set()
    for ln in _block(_read(DP_DOC), "dp-exact-exempt").splitlines():
        hit = re.fullmatch(r"EQ-\d{2} (caveat|notice|phenotype-sentence) (\S+) (\S+)", ln)
        if not hit or result_type not in hit.group(3).split(","):
            continue
        if hit.group(1) == "phenotype-sentence":
            if kind == "claim":
                out |= {PHENOTYPE_SENTENCE % t for t in phenotype_terms()}
        elif hit.group(1) == kind and hit.group(2) in texts:
            out.add(_norm(texts[hit.group(2)]))
    return out


def _norm(text):
    return " ".join(unicodedata.normalize("NFKC", text).split())


_SENTENCE = re.compile(r"(?<=[.!?])\s+")
_IDS = re.compile(r"\brs\d+\b|\*\d+[A-Za-z0-9]*|GRCh3[78]")


def _strip_ids(text):
    validate_report = importlib.import_module("validate_report")
    return validate_report.GENE_RE.sub(" ", _IDS.sub(" ", text))


def r12_hits(text, result_type, kind):
    """DP-21 steps 0 and 2 to 4 for one claim, caveat or notice text of a new-type section."""
    t = _norm(text)
    if kind == "claim":
        exempt = exact_registry(result_type, "claim")
        rest = " ".join(s for s in _SENTENCE.split(t) if s not in exempt)
    else:
        if t in exact_registry(result_type, kind):
            return []
        rest = t
    rest = _strip_ids(rest)
    return [pid for pid, _, rx in dpf_patterns() if re.search(rx, rest, re.I)]


def r12_applies(result_type):
    return result_type in NEW_TYPES


def r12_section_violations(section):
    """[(where, pattern id)] for one section {result_type, claims, caveats, notices}."""
    rt = section["result_type"]
    if not r12_applies(rt):
        return []
    out = []
    for kind, key in (("claim", "claims"), ("caveat", "caveats"), ("notice", "notices")):
        for i, text in enumerate(section.get(key, ())):
            out += [("%s[%d]" % (key, i), pid) for pid in r12_hits(text, rt, kind)]
    return out


def classify(case_use, sentence):
    if case_use == "neg":
        verdicts = {bool(r12_hits(sentence, rt, "claim")) for rt in NEW_TYPES}
        return "REJECT" if verdicts == {True} else "PASS"
    rt = "discussion_prompt" if case_use.endswith("dp") else "pgx_gene"
    kind = "caveat" if case_use.startswith("cav") else "claim"
    return "REJECT" if r12_hits(sentence, rt, kind) else "PASS"


# --- (e) reference checkers on invented rows ---------------------------------------------------
_PGX6_PRED = {
    "detected": lambda s, c: "detected" in s,
    "covered_reference": lambda s, c: c == "complete" and "detected" not in s,
    "covered_nocall": lambda s, c: ("detected" not in s and "covered_nocall" in s
                                    and "not_covered" not in s and "covered_uninterpretable" not in s),
    "covered_uninterpretable": lambda s, c: "detected" not in s and "covered_uninterpretable" in s,
    "not_covered": lambda s, c: c == "none" or ("detected" not in s and "not_covered" in s),
}
MARKER_STATES = ("detected", "covered_reference", "covered_nocall", "covered_uninterpretable", "not_covered")


def completeness(states):
    measured = sum(s in ("detected", "covered_reference") for s in states)
    return "complete" if measured == len(states) else ("none" if measured == 0 else "partial")


def pgx6_table(text=None):
    text = _read(PGX_DOC) if text is None else text
    body = _clause(text, "PGX", 6)
    return {k.strip("`"): v[0] for k, v in _table_rows(body, r"`[a-z_]+`").items() if v}


def gene_state(states, copy_number_gene=False):
    """PGX-6, driven by the rows the contract holds and its precedence order."""
    rows = pgx6_table()
    if copy_number_gene:
        return "not_assayable" if "not_assayable" in rows else None
    c = completeness(states)
    for state in PGX6_PRECEDENCE:
        if state in rows and _PGX6_PRED[state](states, c):
            return state
    return None


def pgf_frame_for(state, compl, term_printed):
    """The PGX-20 frame a gene result in this state uses."""
    if state == "detected":
        return "PGF-01" if term_printed else "PGF-02"
    if state == "not_covered":
        return "PGF-05a" if compl == "none" else "PGF-05b"
    return {"covered_reference": "PGF-03", "covered_nocall": "PGF-04",
            "covered_uninterpretable": "PGF-04", "not_assayable": "PGF-06"}.get(state)


def consistent_diplotypes(allele_defs, alt_counts):
    """PGX-8/PGX-11: unordered haplotype pairs consistent with unphased alt-allele counts."""
    haps = {"reference": frozenset()}
    haps.update({k: frozenset(v) for k, v in allele_defs.items()})
    out = set()
    for a, b in itertools.combinations_with_replacement(sorted(haps), 2):
        if all((m in haps[a]) + (m in haps[b]) == n for m, n in alt_counts.items()):
            out.add(frozenset((a, b)) if a != b else frozenset((a,)))
    return out


def phasing(allele_defs, alt_counts, phenotype_of):
    """(phasing, term or None): unphased_ambiguous when the consistent set gives more than one term."""
    dips = consistent_diplotypes(allele_defs, alt_counts)
    terms = {phenotype_of.get(d) for d in dips}
    carrying = sum(1 for n in alt_counts.values() if n > 0)  # markers with an alt copy
    if len(dips) == 0 or None in terms:
        return ("unphased_ambiguous", None)
    if len(terms) > 1:
        return ("unphased_ambiguous", None)
    return ("not_needed" if carrying <= 1 else "resolved", terms.pop())


def bar_met(kind, sources, drugs=()):
    """DP-9 / DP-12 / PGX-3 on invented rows: sources are dicts {"id", "level"}."""
    if kind in ("test", "deeper"):
        return any(re.fullmatch(r"guideline:" + GUIDELINE_ID, s["id"]) for s in sources)
    if kind == "drug":
        if not drugs:
            return False
        ok = {s["id"] for s in sources
              if re.fullmatch(r"cpic:" + CPIC_ID, s["id"]) and s.get("level") in ("A", "B")}
        return all(any(i.endswith("-" + d) for i in ok) for d in drugs)
    return False


def known_result_types(schema_path=SCHEMA, pairs=None):
    """DP-8: the known result types, from the schema enum and the valid-pair table only."""
    with open(schema_path, encoding="utf-8") as fh:
        schema = json.load(fh)
    enum = schema["$defs"]["finding"]["properties"]["result_type"]["enum"]
    if pairs is None:
        pairs = importlib.import_module("build_panel").VALID_RESULT_PAIRS
    return set(enum) | {rt for _, rt in pairs}


def _sha_obj(obj):
    return hashlib.sha256(json.dumps(obj).encode("utf-8")).hexdigest()


# --- instantiation of the frames with invented values ------------------------------------------
INV = {"<label>": "Example level marker", "<gene>": "TESTG1", "<X>": "A",
       "<topic>": "a blood test of an example level", "<source>": "The example guideline addresses this question.",
       "<drugs>": "exampledrug or otherdrug"}
INV_PGX = {"<gene>": "TESTG2", "<measured>": "three", "<total>": "four", "<alleles>": "one copy of *2",
           "<term>": "intermediate metabolizer", "<drugs>": "exampledrug"}


def _fill(template, values):
    for k, v in values.items():
        template = template.replace(k, v)
    return template


def _dp_finding(state, provable=True):
    f = {"finding_id": "f_0001", "condition": "Example level marker", "gene": "TESTG1", "state": state,
         "result_type": "discussion_prompt", "evidence": {"association": "none"}}
    if state == "covered_reference" and not provable:
        f.update({"effect_allele": "A", "effect_allele_is_reference": True})
    return f


def dp_frame_texts():
    """frame id -> (finding, claim text) for every DP frame, built with the production A7 sentence."""
    run = importlib.import_module("run")
    out = {}
    for fid, (state, zyg, tmpl) in DPF_FRAMES.items():
        f = _dp_finding(state, provable=(zyg != "not provable"))
        if tmpl == "<A7> <NS-1>":
            text = run.coverage_sentence(f) + " " + _fill(NS1, INV)
        else:
            text = _fill(tmpl, INV)
        out[fid] = (f, text)
    return out


def pgx_frame_texts():
    out = {}
    states = {"PGF-01": "detected", "PGF-02": "detected", "PGF-03": "covered_reference",
              "PGF-04": "covered_nocall", "PGF-05a": "not_covered", "PGF-05b": "not_covered",
              "PGF-06": "not_assayable"}
    for fid, (_, tmpl) in PGF_FRAMES.items():
        reasons = PGF_REASONS if "<reason>" in tmpl else (None,)
        for r in reasons:
            vals = dict(INV_PGX)
            if r:
                vals["<reason>"] = r
            f = {"finding_id": "f_0002", "gene": "TESTG2", "state": states[fid], "result_type": "pgx_gene",
                 "evidence": {"association": "none"}, "pgx": {"alleles_detected": ["*2"]}}
            out.setdefault(fid, []).append((f, _fill(tmpl, vals)))
    return out


def existing_lints(text, finding):
    """R1 to R4 of tools/validate_report.py, unmodified, for one claim citing one finding."""
    v = importlib.import_module("validate_report")
    errs = []
    allowed = set()
    v.collect_numbers(finding, allowed)
    errs += ["R1:" + n for n in v.numbers_in(text) if n not in allowed]
    errs += ["R2:" + p for p in v.semantic_violations(text, [finding])]
    if v.strong_wording_forbidden(finding):
        errs += ["R3:" + w for w in v.STRONG_WORDS if w in text.lower()]
    errs += ["R4:" + p for p in v.PRESCRIPTIVE if p in text.lower()]
    return errs


# --- gates -------------------------------------------------------------------------------------
def _docs_exist_with_clause_ids():
    for path, prefix, last in ((DP_DOC, "DP", DP_LAST), (PGX_DOC, "PGX", PGX_LAST)):
        text = _read(path)
        _require("%s exists" % os.path.basename(path), text)
        ids = [int(n) for n in re.findall(r"\*\*%s-(\d+) " % prefix, text)]
        _require("%s clause ids are %s-1..%s-%d in order, once each: %r" % (prefix, prefix, prefix, last, ids),
                 ids == list(range(1, last + 1)))
    return True


def _r185_markers_at_their_clauses():
    docs = {"DP": _read(DP_DOC), "PGX": _read(PGX_DOC)}
    for (prefix, n), marks in R185_MARKERS.items():
        body = _clause(docs[prefix], prefix, n)
        _require("%s-%d present" % (prefix, n), body)
        for mark in marks:
            _require("%s-%d lacks (amended: %s)" % (prefix, n, mark), "(amended: %s)" % mark in body)
        _require("%s-%d marker tokens include %s" % (prefix, n, marks), set(marks) <= markers(body))
    found = {m for m in markers(docs["DP"] + docs["PGX"]) if m.startswith("r185-S")}
    _require("markers are r185-S2, S3, S4 (S1 lands in the rule-changes build): %r" % found,
             found == {"r185-S2", "r185-S3", "r185-S4"})
    _require("the DP-8 review note is marked", "r185-note" in markers(_clause(docs["DP"], "DP", 8)))
    return True


def _r186_rulings_marked():
    docs = {"DP": _read(DP_DOC), "PGX": _read(PGX_DOC)}
    pgx20 = _clause(docs["PGX"], "PGX", 20)
    _require("PGX-20 carries %s" % R186_B3_MARK, R186_B3_MARK in pgx20)
    for prefix, n in R186_SCOPE:
        body = _clause(docs[prefix], prefix, n)
        _require("%s-%d present" % (prefix, n), body)
        _require("%s-%d lacks (amended: r186-scope)" % (prefix, n), "r186-scope" in markers(body))
        _require("%s-%d still tags a check S1" % (prefix, n), "(S1" not in body and "S1 BUILD" not in body)
    tagged = {(p, int(n)) for p, n in re.findall(r"\*\*(DP|PGX)-(\d+) ", docs["DP"] + docs["PGX"])
              if "r186-scope" in markers(_clause(docs[p], p, int(n)))}
    _require("r186-scope marks exactly the fifteen ruled clauses: %r" % sorted(tagged), tagged == set(R186_SCOPE))
    found = {m for m in markers(docs["DP"] + docs["PGX"]) if m.startswith("r186-")}
    _require("r186 tokens are B3 and scope only: %r" % found, found == {"r186-B3", "r186-scope"})
    return True


def _owner_decisions_recorded():
    text = _read(DP_DOC)
    _require("the owner-decisions section precedes section A",
             "## Owner decisions Q-1 to Q-18" in text and "## A. Scope" in text)
    sec = text[text.index("## Owner decisions Q-1 to Q-18"):text.index("## A. Scope")]
    ids = re.findall(r"^- \*\*(Q-\d+)\*\* ", sec, re.M)
    _require("Q-1..Q-18 one line each: %r" % ids, ids == ["Q-%d" % n for n in range(1, 19)])
    for path in (DP_DOC, PGX_DOC):
        low = _read(path).lower()
        _require("no 'recommended' decision phrasing in %s" % path, "recommended" not in low
                 and "(recommend)" not in low and "decision point" not in low)
    return True


def _dp21_scope_text_is_the_review_text():
    body = _flat(_clause(_read(DP_DOC), "DP", 21))
    _require("DP-21 carries the r185-S2 text verbatim", R185_S2_TEXT in body)
    _require("DP-21 states the R12 scope", R12_SCOPE_TEXT in body)
    _require("the draft skeleton exemption is gone", "whole-sentence exemption of the frame skeletons" not in body)
    return True


def _dpf_block_exact():
    text = _read(DP_DOC)
    block = _block(text, "dp-forbidden-patterns")
    _require("pattern block present", block)
    digest = hashlib.sha256(block.encode("utf-8")).hexdigest()
    _require("DPF-N block sha256 %s != pin" % digest, digest == DPF_BLOCK_SHA256)
    pats = dpf_patterns(text)
    _require("ids DPF-N-01..%02d" % DPF_COUNT, [p[0] for p in pats] == ["DPF-N-%02d" % n for n in range(1, DPF_COUNT + 1)])
    for _, _, rx in pats:
        re.compile(rx)
    return True


def _dpf_examples_match_and_near_misses_do_not():
    text = _read(DP_DOC)
    rows = _table_rows(_clause(text, "DP", 21), r"DPF-N-\d{2}")
    pats = {pid: rx for pid, _, rx in dpf_patterns(text)}
    _require("one example row per pattern", sorted(rows) == sorted(pats))
    for pid, cells in rows.items():
        rej, near = _code(cells[0]), _code(cells[1])
        _require("%s matches its rejected example" % pid, re.search(pats[pid], rej, re.I))
        _require("%s misses its near-miss" % pid, not re.search(pats[pid], near, re.I))
    return True


def _corpus_classified_as_the_oracle_says():
    wrong = [(n, oracle) for n, oracle, use, s in CORPUS if classify(use, s) != oracle]
    _require("corpus has 46 cases, 20 negatives", len(CORPUS) == 46 and sum(c[1] == "REJECT" for c in CORPUS) == 20)
    _require("misclassified cases: %r" % wrong, not wrong)
    return True


def _r185_failures_now_correct():
    by = {c[0]: c for c in CORPUS}
    for n in R185_FAILURES:
        _, oracle, use, s = by[n]
        _require("case %d: %s" % (n, oracle), classify(use, s) == oracle)
    _require("case 10 hits DPF-N-10", "DPF-N-10" in r12_hits(by[10][3], "pgx_gene", "claim"))
    _require("case 13 hits DPF-N-09", "DPF-N-09" in r12_hits(by[13][3], "pgx_gene", "claim"))
    _require("case 14 hits DPF-N-19", "DPF-N-19" in r12_hits(by[14][3], "pgx_gene", "claim"))
    return True


def _exact_registry_block_and_texts():
    text = _read(DP_DOC)
    lines = tuple(ln for ln in _block(text, "dp-exact-exempt").splitlines() if ln.startswith("EQ-"))
    _require("EQ block is exactly the pinned lines: %r" % (lines,), lines == EQ_LINES)
    texts = registered_texts()
    for rid, want in NEW_TEXTS.items():
        _require("%s text pinned in the contract" % rid, texts.get(rid) == want)
    _require("phenotype vocabulary pinned", phenotype_terms() == [
        "poor metabolizer", "intermediate metabolizer", "possible intermediate metabolizer",
        "rapid metabolizer", "ultrarapid metabolizer"])
    return True


def _exemption_is_exact_never_substring():
    g6pd = NEW_TEXTS["g6pd_scope"]
    _require("g6pd_scope passes as a pgx_gene caveat", r12_hits(g6pd, "pgx_gene", "caveat") == [])
    _require("g6pd_scope is not registered for discussion_prompt",
             r12_hits(g6pd, "discussion_prompt", "caveat") != [])
    claim = _fill(PGF_FRAMES["PGF-03"][1], INV_PGX) + " " + g6pd
    _require("the G6PD sentence inside a claim is scanned", r12_hits(claim, "pgx_gene", "claim"))
    glued = NEW_TEXTS["prompt_scope"] + " Stop the medicine."
    _require("a registered caveat with one more sentence is scanned", r12_hits(glued, "discussion_prompt", "caveat"))
    _require("a one-character change is scanned",
             r12_hits(NEW_TEXTS["pgx_limits"].replace("rare", "rare,"), "pgx_gene", "caveat"))
    term = PHENOTYPE_SENTENCE % "intermediate metabolizer"
    _require("the phenotype sentence is exempt only in a pgx_gene claim",
             r12_hits(term, "pgx_gene", "claim") == [] and r12_hits(term, "discussion_prompt", "claim"))
    embedded = "Detected: one copy of *2; " + PHENOTYPE_SENTENCE % "poor metabolizer"
    _require("a registered phenotype sentence inside a longer sentence is scanned (no substring exemption)",
             "DPF-N-12" in r12_hits(embedded, "pgx_gene", "claim"))
    _require("an unregistered term is scanned", r12_hits(PHENOTYPE_SENTENCE % "normal metabolizer", "pgx_gene", "claim"))
    for rid in ("pgx_limits", "g6pd_scope", "prompt_scope"):
        raw = r12_hits(NEW_TEXTS[rid], "pgx_gene", "claim")
        _require("%s would be rejected without its registration (so the exemption matters)" % rid, raw)
    return True


def _r12_scope_is_the_two_new_types():
    _require("R12 runs on both new types", all(r12_applies(t) for t in NEW_TYPES))
    for legacy in sorted(known_result_types() - set(NEW_TYPES)):
        _require("R12 does not run on %s" % legacy, not r12_applies(legacy))
    caveats = importlib.import_module("caveats")
    legacy = {"result_type": "carrier_status",
              "claims": ["Example condition (TESTG1): two copies of the effect allele were detected in 2 of 2 calls."],
              "caveats": [caveats.CAVEAT_REGISTRY["array_limits"]]}
    _require("legacy text would hit the list if scanned", r12_hits(legacy["claims"][0], "pgx_gene", "claim"))
    _require("a legacy section is never scanned", r12_section_violations(legacy) == [])
    new = {"result_type": "discussion_prompt", "claims": ["Your absolute risk is elevated."],
           "caveats": [caveats.CAVEAT_REGISTRY["array_limits"], NEW_TEXTS["prompt_scope"]],
           "notices": [NEW_TEXTS["prompt_notice"]]}
    _require("a new-type section is scanned and only the claim is flagged",
             [w for w, _ in r12_section_violations(new)] == ["claims[0]"])
    return True


def _dp_frames_pinned_and_bound():
    rows = _table_rows(_clause(_read(DP_DOC), "DP", 16), r"DPF-\d{2}")
    _require("DPF-01..DPF-10 exactly: %r" % sorted(rows), sorted(rows) == sorted(DPF_FRAMES))
    for fid, (state, zyg, tmpl) in DPF_FRAMES.items():
        cells = rows[fid]
        _require("%s bound to %s/%s" % (fid, state, zyg), cells[0] == state and cells[1] == zyg)
        _require("%s text exact" % fid, _code(cells[2]) == tmpl)
        if state == "detected":
            _require("%s carries the scope sentence" % fid, tmpl.endswith("This report cannot say whether it applies to you."))
    body = _flat(_clause(_read(DP_DOC), "DP", 16))
    _require("NS-1 pinned", "`NS-1` = `%s`" % NS1 in body)
    _require("source sentence pinned", "`<source>` is `%s`" % SOURCE in body)
    _require("DP-17 drug sentence pinned", "`%s`" % DRUG_SENTENCE in _flat(_clause(_read(DP_DOC), "DP", 17)))
    return True


def _pgx_frames_pinned_and_bound():
    body = _clause(_read(PGX_DOC), "PGX", 20)
    rows = _table_rows(body, r"PGF-\d{2}[ab]?")
    _require("PGF frames exactly %r: %r" % (sorted(PGF_FRAMES), sorted(rows)), sorted(rows) == sorted(PGF_FRAMES))
    for fid, (cond, tmpl) in PGF_FRAMES.items():
        _require("%s condition" % fid, rows[fid][0] == cond)
        _require("%s text exact" % fid, _code(rows[fid][1]) == tmpl)
    flat = _flat(body)
    for r in PGF_REASONS:
        _require("reason %r listed" % r, "`%s`" % r in flat or r in flat)
    for fid, (_, tmpl) in PGF_FRAMES.items():
        _require("%s carries no gene-specific scope line" % fid, "G6PD" not in tmpl and "deficiency" not in tmpl)
    _require("no claim-level gene_scope sentence remains", "gene_scope" not in _read(PGX_DOC))
    return True


def _frames_pass_the_existing_lints():
    bad = []
    for fid, (f, text) in dp_frame_texts().items():
        bad += [(fid, e) for e in existing_lints(text, f)]
    for fid, items in pgx_frame_texts().items():
        for f, text in items:
            bad += [(fid, e) for e in existing_lints(text, f)]
    _require("frames fail an existing R1-R4 lint: %r" % bad, not bad)
    return True


def _not_covered_frames_pass_r10():
    """Rule R10 (production release_template_violations, unmodified): a not_covered claim says
    'not measured'. PGF-05a is the r186-B3 text for this reason."""
    v = importlib.import_module("validate_report")
    items = [("DPF-09", dp_frame_texts()["DPF-09"])]
    items += [(fid, ft) for fid in ("PGF-05a", "PGF-05b") for ft in pgx_frame_texts()[fid]]
    for fid, (f, text) in items:
        _require("%s is a not_covered frame" % fid, f["state"] == "not_covered")
        report = {"sections": [{"section_id": "s_summary", "claims": [{"text": "x"}]},
                               {"section_id": "s_new", "claims": [{"claim_id": "c1", "text": text,
                                                                     "citations": [{"finding_id": f["finding_id"]}]}]}]}
        errs = v.release_template_violations(report, {f["finding_id"]: f})
        _require("%s fails R10: %r" % (fid, errs), errs == [])
        bare = dict(report, sections=[report["sections"][0], {"section_id": "s_new", "claims": [
            {"claim_id": "c1", "text": text.replace("not measured", "unmeasured"),
             "citations": [{"finding_id": f["finding_id"]}]}]}])
        _require("R10 is live for %s" % fid, [e[0] for e in v.release_template_violations(bare, {f["finding_id"]: f})] == ["R10"])
    return True


def _pgx_frames_never_default_to_the_reference():
    """PGX-9: no frame prints *1 or a diplotype string; PGX-12: no function claim in PGF-03."""
    for fid, (_, tmpl) in PGF_FRAMES.items():
        _require("%s prints *1 or a diplotype" % fid, "*1" not in tmpl and "/*" not in tmpl)
    _require("PGF-03 makes no function statement",
             "no statement about the gene's overall function is made" in PGF_FRAMES["PGF-03"][1])
    return True


def _frames_pass_r12():
    _require("the DPF-N patterns are loaded from the contract", len(dpf_patterns()) == DPF_COUNT)
    bad = []
    for fid, (_, text) in dp_frame_texts().items():
        bad += [(fid, h) for h in r12_hits(text, "discussion_prompt", "claim")]
    for fid, items in pgx_frame_texts().items():
        for _, text in items:
            bad += [(fid, h) for h in r12_hits(text, "pgx_gene", "claim")]
    _require("frames hit a DPF-N pattern: %r" % bad, not bad)
    return True


def _dp_frames_use_the_production_a7_sentence():
    texts = dp_frame_texts()
    _require("not_covered frame says 'not measured' (R10)", "not measured" in texts["DPF-09"][1])
    _require("provable and not-provable reference frames differ", texts["DPF-05"][1] != texts["DPF-06"][1])
    _require("no non-detected DP frame carries a prompt",
             all("A question to bring" not in t for k, (_, t) in texts.items() if int(k[-2:]) >= 5))
    return True


def _pgx6_state_table_pinned():
    rows = pgx6_table()
    _require("PGX-6 rows exactly as approved (Q-6): %r" % sorted(rows), rows == PGX6_ROWS)
    flat = _flat(_clause(_read(PGX_DOC), "PGX", 6))
    _require("precedence pinned", "`detected` > `covered_uninterpretable` > `covered_nocall` > "
             "`not_covered` > `covered_reference`" in flat)
    return True


def _pgx6_truth_table_on_invented_rows():
    cases = {
        ("covered_reference", "covered_reference"): ("covered_reference", "PGF-03"),
        ("covered_reference", "not_covered"): ("not_covered", "PGF-05b"),
        ("not_covered", "not_covered"): ("not_covered", "PGF-05a"),
        ("covered_reference", "covered_nocall"): ("covered_nocall", "PGF-04"),
        ("covered_nocall", "covered_uninterpretable"): ("covered_uninterpretable", "PGF-04"),
        ("detected", "not_covered"): ("detected", "PGF-02"),
        ("covered_nocall", "not_covered"): ("not_covered", "PGF-05a"),
        ("covered_uninterpretable", "not_covered"): ("covered_uninterpretable", "PGF-04"),
    }
    for states, (want, frame) in cases.items():
        got = gene_state(list(states))
        _require("%r -> %s, got %s" % (states, want, got), got == want)
        _require("%r -> %s" % (states, frame), pgf_frame_for(got, completeness(states), False) == frame)
    _require("copy-number gene is not_assayable", gene_state(["detected"], copy_number_gene=True) == "not_assayable")
    seen = set()
    for n in (1, 2, 3):
        for states in itertools.product(MARKER_STATES, repeat=n):
            got = gene_state(list(states))
            c = completeness(states)
            _require("%r has a state" % (states,), got is not None)
            _require("%r partial-nothing-detected is never covered_reference" % (states,),
                     not (c == "partial" and got == "covered_reference"))
            _require("%r covered_reference only when complete" % (states,), got != "covered_reference" or c == "complete")
            _require("%r frame exists" % (states,), pgf_frame_for(got, c, False) in PGF_FRAMES)
            seen.add(got)
    _require("every derived state is reachable: %r" % seen, seen == set(PGX6_PRECEDENCE))
    return True


def _pgx11_phase_rule_on_invented_rows():
    _require("worked example pinned", PGX11_EXAMPLE in _flat(_clause(_read(PGX_DOC), "PGX", 11)))
    defs = {"X": {"M1", "M2"}, "Y": {"M1"}, "Z": {"M2"}}
    pheno = {frozenset(("X", "reference")): "term-a", frozenset(("Y", "Z")): "term-b",
             frozenset(("Y", "reference")): "term-c", frozenset(("Z", "reference")): "term-c",
             frozenset(("X", "Y")): "term-d", frozenset(("X", "Z")): "term-d",
             frozenset(("reference",)): "term-ref"}
    _require("het/het is X/reference or Y/Z",
             consistent_diplotypes(defs, {"M1": 1, "M2": 1}) == {frozenset(("X", "reference")), frozenset(("Y", "Z"))})
    _require("het/het with different terms is unphased_ambiguous, no term",
             phasing(defs, {"M1": 1, "M2": 1}, pheno) == ("unphased_ambiguous", None))
    same = dict(pheno)
    same[frozenset(("Y", "Z"))] = "term-a"
    _require("het/het with one term is resolved", phasing(defs, {"M1": 1, "M2": 1}, same) == ("resolved", "term-a"))
    _require("hom/het is resolved", phasing(defs, {"M1": 2, "M2": 1}, pheno) == ("resolved", "term-d"))
    _require("one het marker needs no phasing", phasing(defs, {"M1": 1, "M2": 0}, pheno) == ("not_needed", "term-c"))
    _require("an inconsistent genotype gives no term", phasing({"Y": {"M1"}}, {"M1": 2, "M2": 1}, pheno)[1] is None)
    _require("an unmeasured marker is never defaulted to the reference (PGX-9): M2 unmeasured keeps Z",
             consistent_diplotypes(defs, {"M1": 1}) == {frozenset(("Y", "reference")), frozenset(("X", "reference")),
                                                        frozenset(("X", "Z")), frozenset(("Y", "Z"))})
    _require("so M1 alone gives no single term", phasing(defs, {"M1": 1}, pheno) == ("unphased_ambiguous", None))
    return True


def _evidence_bar_on_invented_rows():
    flat = _flat(_clause(_read(DP_DOC), "DP", 12))
    _require("guideline grammar pinned", "`%s`" % GUIDELINE_ID in flat)
    _require("cpic grammar pinned", "(`%s`)" % CPIC_ID in flat)
    _require("exact level strings (Q-9)", "exact CPIC level strings `A` and `B`" in _flat(_clause(_read(DP_DOC), "DP", 9)))
    g = {"id": "guideline:example-body-test"}
    _require("test with a guideline id meets the bar", bar_met("test", [g]))
    _require("deeper with a guideline id meets the bar", bar_met("deeper", [g]))
    for weak in ({"id": "gwas:GCST000001"}, {"id": "clinvar:vcv:000001"}, {"id": "pmid:1"},
                 {"id": "pharmgkb:PA0001"}, {"id": "guideline:X"}):
        _require("%s alone never meets a test bar" % weak["id"], not bar_met("test", [weak]))
    ok = [{"id": "cpic:testg2-exampledrug", "level": "A"}]
    _require("drug with a level-A pair meets the bar", bar_met("drug", ok, ("exampledrug",)))
    _require("level B meets the bar", bar_met("drug", [{"id": "cpic:testg2-exampledrug", "level": "B"}], ("exampledrug",)))
    for lvl in ("A/B", "B (provisional)", "C", "a", ""):
        _require("level %r does not" % lvl,
                 not bar_met("drug", [{"id": "cpic:testg2-exampledrug", "level": lvl}], ("exampledrug",)))
    _require("every named drug needs its own pair", not bar_met("drug", ok, ("exampledrug", "otherdrug")))
    _require("a drug prompt without a drug fails", not bar_met("drug", ok, ()))
    _require("pharmgkb alone never meets a drug bar",
             not bar_met("drug", [{"id": "pharmgkb:PA0001", "level": "A"}], ("exampledrug",)))
    _require("a guideline id never meets a drug bar", not bar_met("drug", [dict(g, level="A")], ("exampledrug",)))
    return True


def _dp8_enumerates_types_from_the_schema_and_pairs(tmp_dir=None):
    known = known_result_types()
    with open(SCHEMA, encoding="utf-8") as fh:
        schema = json.load(fh)
    enum = set(schema["$defs"]["finding"]["properties"]["result_type"]["enum"])
    pairs = importlib.import_module("build_panel").VALID_RESULT_PAIRS
    _require("known = schema enum | pair types", known == enum | {rt for _, rt in pairs})
    _require("a type in the pair table alone is known",
             "example_new_type" in known_result_types(pairs=list(pairs) + [("example", "example_new_type")]))
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        schema["$defs"]["finding"]["properties"]["result_type"]["enum"].append("other_new_type")
        p = os.path.join(d, "schema.json")
        with open(p, "w", encoding="utf-8") as fh:
            json.dump(schema, fh)
        _require("a type in the schema alone is known", "other_new_type" in known_result_types(schema_path=p))
    run = importlib.import_module("run")
    sections = {rt for rt, _, _ in run.RESULT_TYPE_SECTIONS}
    _require("today every known type has a section (the DP-8 invariant): %r" % (known - sections), known <= sections)
    _require("the section tuple is not the enumeration source",
             "_only_in_sections" not in known_result_types())
    flat = _flat(_clause(_read(DP_DOC), "DP", 8))
    _require("DP-8 names the enumeration source", "enumerated from the `result_type` enum of "
             "schema/findings.schema.json and the result types of the valid-pair table, never from "
             "`RESULT_TYPE_SECTIONS` itself" in flat)
    return True


def _dp33_payload_filter_clause():
    flat = _flat(_clause(_read(DP_DOC), "DP", 33))
    for phrase in ("`tools/prompt.py` `build_messages` deep-copies the whole findings document",
                   "every finding of result type `discussion_prompt` or `pgx_gene` is removed",
                   "before any model client is called", "skeleton, full, local, online",
                   "a test inspects the exact payload"):
        _require("DP-33 lacks %r" % phrase, phrase in flat)
    prompt = _read(os.path.join(ROOT, "tools", "prompt.py"))
    _require("the base still deep-copies (the filter is S4 work, not built here)", "deepcopy" in prompt)
    return True


def _pgx_g6pd_and_caveats_registered():
    pgx = _read(PGX_DOC)
    flat14 = _flat(_clause(pgx, "PGX", 14))
    _require("G6PD scope line is the g6pd_scope caveat", "fixed registered caveat `g6pd_scope` (PGX-21), never as a sentence of the claim" in flat14)
    flat21 = _flat(_clause(pgx, "PGX", 21))
    _require("s_pgx caveat set", "Every section `s_pgx` carries `array_limits`, `prompt_scope`, `pgx_limits` and `pgx_population`; a G6PD gene result also carries `g6pd_scope`" in flat21)
    _require("each fixed text is exact-equality exempt", "exempt only by exact equality of its whole text" in flat21)
    return True


def _wr1_existing_constants_unchanged():
    v = importlib.import_module("validate_report")
    _require("PRESCRIPTIVE unchanged", _sha_obj(v.PRESCRIPTIVE) == WR1_PINS["PRESCRIPTIVE"])
    for name in ("GLOBAL_BANS", "ABSOLUTE_PAT", "NOT_DETECTED_PAT", "CARRIES_PAT", "UNMEASURED_PAT"):
        p = getattr(v, name)
        _require("%s unchanged" % name, _sha_obj([p.pattern, int(p.flags)]) == WR1_PINS[name])
    return True


def _wr1_s3_stems_unchanged():
    trp = importlib.import_module("test_release_panel")
    _require("S3_FORBIDDEN_STEMS unchanged", _sha_obj(list(trp.S3_FORBIDDEN_STEMS)) == S3_STEMS_SHA256)
    return True


def _wr1_disease_block_unchanged():
    block = _block(_read(DA_DOC), "r11-forbidden-patterns")
    _require("FP-01..FP-33 block unchanged", hashlib.sha256(block.encode("utf-8")).hexdigest() == DA_BLOCK_SHA256)
    return True


def _module_has_no_network_imports():
    tree = ast.parse(_read(os.path.abspath(__file__)))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module.split(".")[0])
    return not names & {"socket", "urllib", "http", "requests", "ssl", "ftplib", "subprocess"}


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

    attempt("DP.module_has_no_network_imports", _module_has_no_network_imports)
    attempt("WR1.validator_constants_unchanged", _wr1_existing_constants_unchanged)
    attempt("WR1.s3_forbidden_stems_unchanged", _wr1_s3_stems_unchanged)
    attempt("WR1.disease_pattern_block_unchanged", _wr1_disease_block_unchanged)
    attempt("DP.contract_docs_exist_with_clause_ids", _docs_exist_with_clause_ids)
    attempt("DP.r185_markers_at_their_clauses", _r185_markers_at_their_clauses)
    attempt("DP.r186_rulings_marked", _r186_rulings_marked)
    attempt("DP.owner_decisions_q1_to_q18_recorded", _owner_decisions_recorded)
    attempt("DP.dp21_scope_is_the_r185_s2_text", _dp21_scope_text_is_the_review_text)
    attempt("DP.dpf_pattern_block_exact", _dpf_block_exact)
    attempt("DP.dpf_examples_and_near_misses", _dpf_examples_match_and_near_misses_do_not)
    attempt("DP.corpus_classified_as_the_oracle_says", _corpus_classified_as_the_oracle_says)
    attempt("DP.r185_failures_now_classified_correctly", _r185_failures_now_correct)
    attempt("DP.exact_registry_block_and_texts", _exact_registry_block_and_texts)
    attempt("DP.exemption_is_exact_never_substring", _exemption_is_exact_never_substring)
    attempt("DP.r12_scope_is_the_two_new_types", _r12_scope_is_the_two_new_types)
    attempt("DP.dp_frames_pinned_and_bound", _dp_frames_pinned_and_bound)
    attempt("DP.dp_frames_use_the_production_a7_sentence", _dp_frames_use_the_production_a7_sentence)
    attempt("PGX.frames_pinned_and_bound", _pgx_frames_pinned_and_bound)
    attempt("DP.frames_pass_the_existing_r1_to_r4_lints", _frames_pass_the_existing_lints)
    attempt("DP.frames_pass_r12", _frames_pass_r12)
    attempt("DP.not_covered_frames_pass_r10", _not_covered_frames_pass_r10)
    attempt("PGX.frames_never_default_to_the_reference", _pgx_frames_never_default_to_the_reference)
    attempt("PGX.state_table_pinned", _pgx6_state_table_pinned)
    attempt("PGX.state_truth_table_on_invented_rows", _pgx6_truth_table_on_invented_rows)
    attempt("PGX.phase_rule_on_invented_rows", _pgx11_phase_rule_on_invented_rows)
    attempt("DP.evidence_bar_on_invented_rows", _evidence_bar_on_invented_rows)
    attempt("DP.dp8_known_types_from_schema_and_pairs", _dp8_enumerates_types_from_the_schema_and_pairs)
    attempt("DP.dp33_payload_filter_clause", _dp33_payload_filter_clause)
    attempt("PGX.g6pd_scope_and_caveats_registered", _pgx_g6pd_and_caveats_registered)


def main():
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    import runtmp
    runtmp.activate(tool="test_contracts")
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


if __name__ == "__main__":
    sys.exit(main())
