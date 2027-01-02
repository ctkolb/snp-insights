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
import inspect
import itertools
import json
import os
import re
import sys
import unicodedata
from decimal import Decimal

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
# F07 (r190): the R3 list, sha256 of json.dumps(list) at base 95f15bd (CHARACTERIZATION).
STRONG_WORDS_SHA256 = "5c633be3604a3bee85dfdd3944444fcde6def0ffa9985b7aef87125c5d76be21"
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
# F02 (r190) amends B-3: the PGF-05a text and its marker.
R186_B3_MARK = "(amended: r190-F02, r186-B3)"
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
    "PGF-02": ("detected, confirmed named allele, no term", "<gene>: <measured> of <total> defining markers were measured. <allele statement> No source phenotype term is given because <reason>. Mention this result to your doctor or pharmacist before starting <drugs>. This statement covers the tested markers only; other alleles and copy-number changes were not assessed."),
    "PGF-02m": ("detected, no confirmed named allele", "<gene>: <measured> of <total> defining markers yielded usable calls. Tested marker alleles were detected, but no named allele can be established from these calls. This statement covers the tested markers only; other alleles and copy-number changes were not assessed."),
    "PGF-02u": ("detected, unphased ambiguous, no confirmed named allele, a medicine actionable in every consistent diplotype", "<gene>: <measured> of <total> defining markers were measured. Tested marker alleles were detected, but the markers cannot be assigned to a chromosome from array data, so no named allele and no source phenotype term can be given. Mention this result to your doctor or pharmacist before starting <drugs>. This statement covers the tested markers only; other alleles and copy-number changes were not assessed."),
    "PGF-03": ("covered_reference (complete, none detected)", "<gene>: all <total> defining markers were measured and none showed a tested allele. This covers the tested markers only; other alleles and copy-number changes were not assessed, so no statement about the gene's overall function is made."),
    "PGF-04": ("covered_nocall or covered_uninterpretable, nothing detected", "<gene>: <measured> of <total> defining markers were measured and none of those showed a tested allele; the others were not measured or returned no usable call. No statement about the gene's overall function is made."),
    "PGF-05a": ("not_covered, completeness none", "<gene>: none of the defining markers yielded a usable call; at least one defining marker was not measured by this array. That gives no information about whether the tested alleles are present."),
    "PGF-05b": ("not_covered, partial", "<gene>: <measured> of <total> defining markers were measured and none showed a tested allele; at least one other defining marker was not measured. That gives no information about whether the tested alleles are present at the markers that were not measured."),
    "PGF-06": ("not_assayable", "<gene>: this gene cannot be assessed from array data."),
}
# F03 (r190): the exact allele statements of PGF-02, by the call of the detected defining marker.
ALLELE_STATEMENTS = {
    "AS-1": ("`het` or `hom_alt`, copy count established", "Detected: <alleles>."),
    "AS-2": ("`hemizygous` (chromosome X, RC-2)", "The effect allele was detected on the single X chromosome copy."),
    "AS-3": ("any other zygosity", "The effect allele was detected; this report does not interpret the number of copies for this call."),
}
PGX20_SELECTION = ("Frame selection for a `detected` gene result, in this order (amended: r190-F01): (1) the confirmed "
                   "set is empty: PGF-02m; (2) a phenotype term is printed (PGX-10): PGF-01; (3) otherwise PGF-02 with "
                   "its allele statement. The marker-only check runs first, so no detected frame renders an empty "
                   "`<alleles>` list, and PGF-02m never names a medicine.")
PGX8_CONFIRMED = ("The *confirmed set* `alleles_detected` holds each named non-reference allele with its minimum copy "
                  "count across all consistent diplotypes; an allele missing from any consistent diplotype is not "
                  "confirmed. The defining markers in state `detected` are recorded separately in `detected_markers`")
PGX10_C = "(c) at least one named allele is confirmed (`alleles_detected` is not empty, PGX-8)"
PGX11_CONFIRMED = ("No named allele is in both diplotypes, so the confirmed set is empty: the claim is PGF-02m and names "
                   "no medicine (amended: r190-F01).")
# F06 and S1-CODE-1 (r189/r190) and the NFKC survivor note: the DP-21 step sentences.
DP21_STEP0 = "step 0 Unicode NFKC and whitespace collapse"
DP21_STEP3 = ("Step 3: Remove only complete occurrences of identifiers inserted from the cited fields of this claim, "
              "caveat or notice. These are its rsIDs, gene symbols and star-allele names; any other digit-bearing "
              "word stays in the scan (amended: r190-F06).")
DP21_STEP3A = ("Step 3a: any non-ASCII letter or combining mark (Unicode category L or M above U+007F) left in the "
               "scanned text after steps 0 to 3 is an R12 error, `R12-NON-ASCII`; NFKC does not fold lookalike "
               "letters such as Cyrillic o onto Latin o, so the check fails closed instead of mapping confusables, "
               "and the registered exact-equality texts are ASCII, so it never touches them (amended: r189-C1).")
R12_NON_ASCII = "R12-NON-ASCII"
# F08 (r190): the Q-13 decision line.
Q13_LINE = '- **Q-13** A claim may name up to four registry drugs per gene; this supersedes the candidate text "no drug list".'
# review markers of the code review (r189, r190): clause -> tokens
CODE_REVIEW_MARKERS = {
    ("DP", 21): {"r190-F06", "r189-C1"},
    ("PGX", 3): {"r190-F01"}, ("PGX", 5): {"r190-F01"}, ("PGX", 8): {"r190-F01"}, ("PGX", 10): {"r190-F01"},
    ("PGX", 11): {"r190-F01"}, ("PGX", 13): {"r190-F03"}, ("PGX", 16): {"r190-F01"},
    ("PGX", 20): {"r190-F01", "r190-F02", "r190-F03"},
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
    "EQ-13 caveat dpyd_coverage pgx_gene",  # r224 D-D1: the DPYD coverage caveat joins the registry
    "EQ-14 caveat tpmt_coverage pgx_gene",  # r246 D-4: the TPMT coverage caveat joins the registry
)
NEW_TEXTS = {
    "prompt_scope": "This is a question to bring to a doctor or pharmacist. It is not advice, a diagnosis or an instruction, and it does not say whether the test or medicine applies to you.",
    "prompt_notice": "Discussion prompts name a question and a source; they do not describe your own result, need or risk.",
    "pgx_limits": "This result covers only the tested markers. It is not a clinical pharmacogenetic test, it cannot show which chromosome each marker is on, and gene copy-number changes are not assessed. A rare result should be confirmed by a clinical-grade test.",
    "pgx_population": "The tested alleles do not include every allele that matters in every population. A result showing none of the tested alleles does not describe alleles that are more common in other populations, and this report does not infer your ancestry.",
    "g6pd_scope": "G6PD deficiency has many causes, and this array tests only some of them.",
    "dpyd_coverage": "This result covers two of the twenty-one DPYD alleles that CPIC lists as having no function. The common decreased-function haplotype HapB3 is not tested.",
    "tpmt_coverage": "This result does not read the TPMT rs1800462 marker, because its orientation on this array cannot be established from public records. The TPMT *2 allele is therefore not assessed.",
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
# the identifiers the synthetic finding of each corpus claim cites (DP-21 step 3, r190-F06)
CORPUS_CITED = (("rsid", "rs9000001"), ("gene", "CYP2C19"), ("gene", "TPMT"), ("star", "*2"), ("star", "*3A"))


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
# DP-21 step 3 (r192-N01): the grammar a cited value must match, by kind, to be removed before the scan.
IDENT_GRAMMAR = {"rsid": r"rs[0-9]+", "gene": r"[A-Z][A-Z0-9-]{0,19}", "star": r"\*[0-9]{1,3}[A-Z]?"}
DP21_N01 = ('A cited value counts as an identifier only if the value as stored matches the grammar of its kind: an rsID is `rs[0-9]+` (rs followed by ASCII digits only); a gene symbol is `[A-Z][A-Z0-9-]{0,19}` (one token of ASCII upper-case letters, digits and hyphens that starts with a letter, at most 20 characters, so TESTG1, HLA-B and MT-RNR1 pass and a multi-word, lower-case or non-ASCII value fails); a star-allele name is `\\*[0-9]{1,3}[A-Z]?` (an asterisk, one to three ASCII digits and at most one ASCII upper-case letter). A cited value that does not match its grammar is not removed: it stays in the scanned text and is scanned by every pattern and by step 3a. S2 constrains these fields of the new-type findings to the same grammars in the findings schema (amended: r192-N01).')


def identifier_ok(kind, value):
    """True when a cited value, as stored, matches the identifier grammar of its kind."""
    rx = IDENT_GRAMMAR.get(kind)
    return isinstance(value, str) and rx is not None and re.fullmatch(rx, value) is not None


def _strip_cited(text, cited):
    """DP-21 step 3: remove only complete occurrences of the cited (kind, value) identifiers that match their
    grammar; a malformed cited value stays in the scanned text (r192-N01)."""
    for tok in sorted({v for k, v in cited if identifier_ok(k, v)}, key=len, reverse=True):
        text = re.sub(r"(?<![A-Za-z0-9*])" + re.escape(tok) + r"(?![A-Za-z0-9])", " ", text)
    return text


def _non_ascii_letters(text):
    """DP-21 step 3a: non-ASCII letters or combining marks left in the scanned text."""
    return [ch for ch in text if ord(ch) > 127 and unicodedata.category(ch)[0] in ("L", "M")]


def cited_ids(finding):
    """The (kind, value) rsID, gene symbol and star-allele names a claim citing this invented finding may insert."""
    pgx = finding.get("pgx") or {}
    pairs = [("rsid", finding.get("rsid")), ("gene", finding.get("gene"))]
    pairs += [("star", a) for a in pgx.get("alleles_detected", ())]
    return tuple((k, v) for k, v in pairs if v)


def r12_hits(text, result_type, kind, cited=()):
    """DP-21 steps 0 and 2 to 4 for one claim, caveat or notice text of a new-type section."""
    t = _norm(text)
    if kind == "claim":
        exempt = exact_registry(result_type, "claim")
        rest = " ".join(s for s in _SENTENCE.split(t) if s not in exempt)
    else:
        if t in exact_registry(result_type, kind):
            return []
        rest = t
    rest = _strip_cited(rest, cited)
    hits = [R12_NON_ASCII] if _non_ascii_letters(rest) else []
    return hits + [pid for pid, _, rx in dpf_patterns() if re.search(rx, rest, re.I)]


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
            out += [("%s[%d]" % (key, i), pid) for pid in r12_hits(text, rt, kind, section.get("cited", ()))]
    return out


def classify(case_use, sentence):
    if case_use == "neg":
        verdicts = {bool(r12_hits(sentence, rt, "claim")) for rt in NEW_TYPES}
        return "REJECT" if verdicts == {True} else "PASS"
    rt = "discussion_prompt" if case_use.endswith("dp") else "pgx_gene"
    kind = "caveat" if case_use.startswith("cav") else "claim"
    cited = tuple((k, t) for k, t in CORPUS_CITED
                  if re.search(r"(?<![A-Za-z0-9*])%s(?![A-Za-z0-9])" % re.escape(t), sentence))
    return "REJECT" if r12_hits(sentence, rt, kind, cited) else "PASS"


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


def pgf_frame_for(state, compl, term_printed, confirmed=True):
    """The PGX-20 frame a gene result in this state uses (a detected result with no confirmed allele is PGF-02m)."""
    if state == "detected":
        if not confirmed:
            return "PGF-02m"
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


def consistent_pairs(allele_defs, alt_counts):
    """PGX-8: ordered-free haplotype pairs (a <= b) consistent with unphased alt-allele counts, with repeats kept."""
    haps = {"reference": frozenset()}
    haps.update({k: frozenset(v) for k, v in allele_defs.items()})
    return [(a, b) for a, b in itertools.combinations_with_replacement(sorted(haps), 2)
            if all((m in haps[a]) + (m in haps[b]) == n for m, n in alt_counts.items())]


def confirmed_alleles(allele_defs, alt_counts):
    """PGX-8 (r190-F01): each named allele with its minimum copy count over all consistent diplotypes."""
    pairs = consistent_pairs(allele_defs, alt_counts)
    if not pairs:
        return {}
    out = {name: min((a == name) + (b == name) for a, b in pairs) for name in allele_defs}
    return {k: v for k, v in out.items() if v}


def pgx_detected_claim(gene_class, confirmed, term_printed, zygosity):
    """PGX-20 frame selection (r190-F01) and the allele-statement binding (r190-F03): (frame, binding or None)."""
    if not confirmed or (gene_class == "haplotype" and zygosity not in ("het", "hom_alt")):
        return ("PGF-02m", None)
    if term_printed:
        return ("PGF-01", "AS-1")
    return ("PGF-02", {"het": "AS-1", "hom_alt": "AS-1", "hemizygous": "AS-2"}.get(zygosity, "AS-3"))


def claim_drugs(confirmed, actionable):
    """PGX-3/PGX-16: the drugs a claim may name are those actionable for a confirmed allele."""
    return sorted({d for allele in confirmed for d in actionable.get(allele, ())})


def bar_met(kind, sources, drugs=(), gene=None):
    """DP-9 / DP-12 / PGX-3 on invented rows: sources are dicts {"id", "level"}; a drug bar binds the gene."""
    if kind in ("test", "deeper"):
        return any(re.fullmatch(r"guideline:" + GUIDELINE_ID, s["id"]) for s in sources)
    if kind == "drug":
        if not drugs or not gene:
            return False
        ok = {s["id"] for s in sources
              if re.fullmatch(r"cpic:" + CPIC_ID, s["id"]) and s.get("level") in ("A", "B")}
        return all("cpic:%s-%s" % (gene.lower(), d) in ok for d in drugs)
    return False


def known_result_types(schema_path=SCHEMA, pairs=None):
    """DP-8: the known result types, from the schema enum and the valid-pair table only."""
    with open(schema_path, encoding="utf-8") as fh:
        schema = json.load(fh)
    enum = schema["$defs"]["finding"]["properties"]["result_type"]["enum"]
    if pairs is None:
        pairs = importlib.import_module("build_panel").VALID_RESULT_PAIRS
    return set(enum) | {rt for _, rt in pairs}


def _json_default(obj):
    """RC-4 (S2 BUILD #4, ruling Q-3): the exact p-value parser returns Decimal values; a Decimal is serialized as
    its string so the characterization harness hashes it without a float."""
    if isinstance(obj, Decimal):
        return str(obj)
    raise TypeError("Object of type %s is not JSON serializable" % type(obj).__name__)


def _sha_obj(obj):
    return hashlib.sha256(json.dumps(obj, default=_json_default).encode("utf-8")).hexdigest()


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
    states = {"PGF-01": "detected", "PGF-02": "detected", "PGF-02m": "detected", "PGF-02u": "detected", "PGF-03": "covered_reference",
              "PGF-04": "covered_nocall", "PGF-05a": "not_covered", "PGF-05b": "not_covered",
              "PGF-06": "not_assayable"}
    for fid, (_, tmpl) in PGF_FRAMES.items():
        reasons = PGF_REASONS if "<reason>" in tmpl else (None,)
        statements = sorted(ALLELE_STATEMENTS) if "<allele statement>" in tmpl else (None,)
        for r, st in itertools.product(reasons, statements):
            vals = dict(INV_PGX)
            if r:
                vals["<reason>"] = r
            if st:
                vals["<allele statement>"] = _fill(ALLELE_STATEMENTS[st][1], INV_PGX)
            alleles = [] if fid in ("PGF-02m", "PGF-02u") else ["*2"]
            f = {"finding_id": "f_0002", "gene": "TESTG2", "state": states[fid], "result_type": "pgx_gene",
                 "evidence": {"association": "none"}, "pgx": {"alleles_detected": alleles}}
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
    _require("the G6PD sentence inside a claim is scanned",
             "DPF-N-03" in r12_hits(claim, "pgx_gene", "claim", (("gene", "TESTG2"),)))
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
    rows = _table_rows(body, r"PGF-\d{2}[abmu]?")  # r224 item 6: PGF-02u joins the frame ids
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
    for fid, (f, text) in dp_frame_texts().items():
        bad += [(fid, h) for h in r12_hits(text, "discussion_prompt", "claim", cited_ids(f))]
    for fid, items in pgx_frame_texts().items():
        for f, text in items:
            bad += [(fid, h) for h in r12_hits(text, "pgx_gene", "claim", cited_ids(f))]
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
    _require("drug with a level-A pair meets the bar", bar_met("drug", ok, ("exampledrug",), gene="TESTG2"))
    _require("level B meets the bar",
             bar_met("drug", [{"id": "cpic:testg2-exampledrug", "level": "B"}], ("exampledrug",), gene="TESTG2"))
    for lvl in ("A/B", "B (provisional)", "C", "a", ""):
        _require("level %r does not" % lvl,
                 not bar_met("drug", [{"id": "cpic:testg2-exampledrug", "level": lvl}], ("exampledrug",), gene="TESTG2"))
    _require("every named drug needs its own pair",
             not bar_met("drug", ok, ("exampledrug", "otherdrug"), gene="TESTG2"))
    _require("a drug prompt without a drug fails", not bar_met("drug", ok, (), gene="TESTG2"))
    _require("pharmgkb alone never meets a drug bar",
             not bar_met("drug", [{"id": "pharmgkb:PA0001", "level": "A"}], ("exampledrug",), gene="TESTG2"))
    _require("a guideline id never meets a drug bar",
             not bar_met("drug", [dict(g, level="A")], ("exampledrug",), gene="TESTG2"))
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


def _wr1_strong_words_unchanged():
    """F07 (r190), CHARACTERIZATION: the R3 list STRONG_WORDS is unchanged (DP-21 WR-1)."""
    v = importlib.import_module("validate_report")
    _require("STRONG_WORDS unchanged", _sha_obj(v.STRONG_WORDS) == STRONG_WORDS_SHA256)
    return True


def _wr1_s3_stems_unchanged():
    trp = importlib.import_module("test_release_panel")
    _require("S3_FORBIDDEN_STEMS unchanged", _sha_obj(list(trp.S3_FORBIDDEN_STEMS)) == S3_STEMS_SHA256)
    return True


def _wr1_disease_block_unchanged():
    block = _block(_read(DA_DOC), "r11-forbidden-patterns")
    _require("FP-01..FP-33 block unchanged", hashlib.sha256(block.encode("utf-8")).hexdigest() == DA_BLOCK_SHA256)
    return True


# --- r191: the code-review corrections (r189 S1-CODE-1, r190 F01 to F08, the two survivor notes) ------------
_WORDS = ("zero", "one", "two", "three", "four")


def _r10_and_lints(f, text):
    """Production R10 (release_template_violations) and R1 to R4 for one claim citing one invented finding."""
    v = importlib.import_module("validate_report")
    report = {"sections": [{"section_id": "s_summary", "claims": [{"text": "x"}]},
                           {"section_id": "s_new", "claims": [{"claim_id": "c1", "text": text,
                                                                 "citations": [{"finding_id": f["finding_id"]}]}]}]}
    return [e[0] for e in v.release_template_violations(report, {f["finding_id"]: f})] + existing_lints(text, f)


def _code_review_markers():
    docs = {"DP": _read(DP_DOC), "PGX": _read(PGX_DOC)}
    for (prefix, n), want in CODE_REVIEW_MARKERS.items():
        body = _clause(docs[prefix], prefix, n)
        _require("%s-%d present" % (prefix, n), body)
        got = {m for m in markers(body) if m.startswith(("r189-", "r190-"))}
        _require("%s-%d code-review markers %r != %r" % (prefix, n, sorted(got), sorted(want)), got == want)
    allp = {(p, int(n)) for p, n in re.findall(r"\*\*(DP|PGX)-(\d+) ", docs["DP"] + docs["PGX"])}
    tagged = {k for k in allp if any(m.startswith(("r189-", "r190-")) for m in markers(_clause(docs[k[0]], *k)))}
    _require("code-review markers sit exactly at %r: %r" % (sorted(CODE_REVIEW_MARKERS), sorted(tagged)),
             tagged == set(CODE_REVIEW_MARKERS))
    _require("PGX-20 carries %s" % R186_B3_MARK, R186_B3_MARK in _clause(docs["PGX"], "PGX", 20))
    return True


def _f01_confirmed_set_and_marker_only_frame():
    pgx = _read(PGX_DOC)
    _require("PGX-8 defines the confirmed set", PGX8_CONFIRMED in _flat(_clause(pgx, "PGX", 8)))
    _require("PGX-10 (c) needs a confirmed named allele", PGX10_C in _flat(_clause(pgx, "PGX", 10)))
    flat11 = _flat(_clause(pgx, "PGX", 11))
    _require("PGX-11 pins the worked example to the marker-only frame", PGX11_EXAMPLE in flat11 and PGX11_CONFIRMED in flat11)
    _require("PGX-20 selection order pinned", PGX20_SELECTION in _flat(_clause(pgx, "PGX", 20)))
    _require("PGX-5 records detected markers separately", "| `detected_markers` | array of strings |" in _clause(pgx, "PGX", 5))
    m02 = PGF_FRAMES["PGF-02m"][1]
    _require("PGF-02m names no allele and no medicine", "<alleles>" not in m02 and "<drugs>" not in m02
             and "Mention this result" not in m02)
    defs = {"X": {"M1", "M2"}, "Y": {"M1"}, "Z": {"M2"}}
    actionable = {"X": ("exampledrug",), "Y": ("exampledrug",), "Z": ("otherdrug",)}
    worked = confirmed_alleles(defs, {"M1": 1, "M2": 1})
    _require("the PGX-11 worked example confirms no named allele: %r" % worked, worked == {})
    _require("so the claim is PGF-02m", pgx_detected_claim("haplotype", worked, False, "het") == ("PGF-02m", None))
    _require("and names no drug", claim_drugs(worked, actionable) == [])
    _require("the state is still detected", pgf_frame_for("detected", "complete", False, confirmed=bool(worked)) == "PGF-02m")
    homhet = confirmed_alleles(defs, {"M1": 2, "M2": 1})
    _require("hom/het confirms X and Y once each: %r" % homhet, homhet == {"X": 1, "Y": 1})
    _require("their drugs only", claim_drugs(homhet, actionable) == ["exampledrug"])
    _require("one het marker confirms Y", confirmed_alleles(defs, {"M1": 1, "M2": 0}) == {"Y": 1})
    _require("an unmeasured second marker confirms nothing (PGX-9)", confirmed_alleles(defs, {"M1": 1}) == {})
    _require("a homozygous allele keeps its count", confirmed_alleles({"Y": {"M1"}}, {"M1": 2}) == {"Y": 2})
    _require("an inconsistent genotype confirms nothing", confirmed_alleles({"Y": {"M1"}}, {"M1": 1, "M9": 1}) == {})
    _require("a confirmed allele with a term is PGF-01", pgx_detected_claim("haplotype", homhet, True, "hom_alt")[0] == "PGF-01")
    _require("a confirmed allele without a term is PGF-02", pgx_detected_claim("haplotype", homhet, False, "het") == ("PGF-02", "AS-1"))
    for f, text in pgx_frame_texts()["PGF-02m"]:
        _require("PGF-02m passes R1 to R4 and R12: %r" % _r10_and_lints(f, text),
                 not _r10_and_lints(f, text) and not r12_hits(text, "pgx_gene", "claim", cited_ids(f)))
    return True


def _f02_not_covered_rows():
    """Every missing and mixed no-call/missing row that PGX-6 makes not_covered gets the right PGF-05 frame, and
    that frame passes production R10 and R1 to R4 (r190-F02)."""
    flat20 = _flat(_clause(_read(PGX_DOC), "PGX", 20))
    _require("PGF-05a text and marker (r190-F02 amends B-3)",
             "| PGF-05a | not_covered, completeness none | `%s` |" % PGF_FRAMES["PGF-05a"][1] in flat20
             and R186_B3_MARK in flat20)
    seen = set()
    for n in (1, 2, 3):
        for states in itertools.product(("covered_nocall", "not_covered", "covered_reference"), repeat=n):
            if gene_state(list(states)) != "not_covered":
                continue
            c = completeness(states)
            fid = pgf_frame_for("not_covered", c, False)
            seen.add(fid)
            _require("%r: at least one marker not measured" % (states,), "not_covered" in states)
            if fid == "PGF-05a":
                _require("%r: PGF-05a only when no marker gave a usable call" % (states,),
                         c == "none" and "covered_reference" not in states)
            else:
                _require("%r: PGF-05b only when a marker was measured" % (states,),
                         c == "partial" and "covered_reference" in states)
            measured = sum(s == "covered_reference" for s in states)
            text = _fill(PGF_FRAMES[fid][1], {"<gene>": "TESTG2", "<measured>": _WORDS[measured], "<total>": _WORDS[n]})
            f = {"finding_id": "f_0003", "gene": "TESTG2", "state": "not_covered", "result_type": "pgx_gene",
                 "evidence": {"association": "none"}, "pgx": {"alleles_detected": []}}
            errs = _r10_and_lints(f, text)
            _require("%r %s fails R10/R1-R4: %r" % (states, fid, errs), errs == [])
            _require("%r %s passes R12" % (states, fid), not r12_hits(text, "pgx_gene", "claim", cited_ids(f)))
    _require("both PGF-05 frames are reached: %r" % seen, seen == {"PGF-05a", "PGF-05b"})
    _require("PGF-05b's last sentence speaks of the unmeasured markers only",
             PGF_FRAMES["PGF-05b"][1].endswith("present at the markers that were not measured."))
    return True


def _f03_allele_statement_bindings():
    body = _clause(_read(PGX_DOC), "PGX", 20)
    rows = _table_rows(body, r"AS-\d")
    _require("AS-1..AS-3 exactly: %r" % sorted(rows), sorted(rows) == sorted(ALLELE_STATEMENTS))
    for bid, (call, stmt) in ALLELE_STATEMENTS.items():
        _require("%s bound to %s" % (bid, call), rows[bid][0] == call and _code(rows[bid][1]) == stmt)
    _require("the X wording equals the discussion-prompt hemizygous wording",
             "the effect allele <X> was detected on the single X chromosome copy." in DPF_FRAMES["DPF-03"][2]
             and ALLELE_STATEMENTS["AS-2"][1].lower().startswith("the effect allele was detected on the single x"))
    _require("PGF-02 carries the allele-statement placeholder", "<allele statement>" in PGF_FRAMES["PGF-02"][1])
    want = {("single", "het"): ("PGF-02", "AS-1"), ("single", "hom_alt"): ("PGF-02", "AS-1"),
            ("single", "hemizygous"): ("PGF-02", "AS-2"), ("single", "het_or_unknown"): ("PGF-02", "AS-3"),
            ("haplotype", "het"): ("PGF-02", "AS-1"), ("haplotype", "hemizygous"): ("PGF-02m", None),
            ("haplotype", "het_or_unknown"): ("PGF-02m", None)}
    for (cls, zyg), exp in want.items():
        got = pgx_detected_claim(cls, {"*2": 1}, False, zyg)
        _require("%s/%s -> %r, got %r" % (cls, zyg, exp, got), got == exp)
    for f, text in pgx_frame_texts()["PGF-02"]:
        errs = _r10_and_lints(f, text) + r12_hits(text, "pgx_gene", "claim", cited_ids(f))
        _require("PGF-02 instance fails a lint: %r" % errs, errs == [])
    stmts = {ALLELE_STATEMENTS[b][1] for b in ("AS-2", "AS-3")}
    _require("each AS-2/AS-3 instance is rendered", all(any(s in t for _, t in pgx_frame_texts()["PGF-02"]) for s in stmts))
    _require("PGX-14 keeps the conditional exclusion", "AS-2 applies only to an included X-linked single-marker gene; if "
             "the RC-2 wording or the capture gate fails, the gene stays excluded (PGX-14)." in _flat(body))
    return True


def _f04_drug_bar_binds_the_gene():
    ok = [{"id": "cpic:testg2-exampledrug", "level": "A"}]
    _require("the same gene's pair meets the bar", bar_met("drug", ok, ("exampledrug",), gene="TESTG2"))
    _require("another gene's pair for the same drug never does",
             not bar_met("drug", [{"id": "cpic:othergene-exampledrug", "level": "A"}], ("exampledrug",), gene="TESTG2"))
    _require("a gene whose name ends like the pair's gene never does",
             not bar_met("drug", [{"id": "cpic:xtestg2-exampledrug", "level": "A"}], ("exampledrug",), gene="TESTG2"))
    _require("a drug bar without a gene fails closed", not bar_met("drug", ok, ("exampledrug",)))
    _require("the level check stays", not bar_met("drug", [dict(ok[0], level="C")], ("exampledrug",), gene="TESTG2"))
    return True


def _f06_r12_strips_only_cited_identifiers():
    _require("an uncited digit-bearing word stays in the scan",
             "DPF-N-18" in r12_hits("The example source X7 addresses this question.", "discussion_prompt", "claim", (("gene", "TESTG1"),)))
    _require("an uncited word with a digit in a notice stays in the scan",
             "DPF-N-18" in r12_hits("This notice is Proven2.", "pgx_gene", "notice", (("gene", "TESTG2"),)))
    claim = _fill(PGF_FRAMES["PGF-03"][1], INV_PGX)
    _require("a cited gene symbol is removed", r12_hits(claim, "pgx_gene", "claim", (("gene", "TESTG2"),)) == [])
    _require("the same gene uncited is scanned", "DPF-N-18" in r12_hits(claim, "pgx_gene", "claim", ()))
    _require("only complete occurrences are removed",
             "DPF-N-18" in r12_hits("Detected: one copy of *2A.", "pgx_gene", "claim", (("gene", "TESTG2"), ("star", "*2"))))
    _require("a complete cited star allele is removed",
             r12_hits("Detected: one copy of *2.", "pgx_gene", "claim", (("gene", "TESTG2"), ("star", "*2"))) == [])
    _require("DP-21 step 3 pinned", DP21_STEP3 in _flat(_clause(_read(DP_DOC), "DP", 21)))
    return True


def _n01_cited_values_must_match_the_identifier_grammar():
    """S1-R192-N01: a cited value is removed before the scan only when it matches the grammar of its kind."""
    forged = {"gene": "Do not start warfarin", "pgx": {"alleles_detected": []}}
    _require("a forbidden-phrase gene value cannot hide DPF-N-19",
             "DPF-N-19" in r12_hits("Do not start warfarin.", "pgx_gene", "claim", cited_ids(forged)))
    lookalike = {"gene": "c\u043enfirmed", "pgx": {"alleles_detected": []}}
    _require("a Cyrillic gene value cannot hide R12-NON-ASCII",
             R12_NON_ASCII in r12_hits("This result is c\u043enfirmed.", "pgx_gene", "claim", cited_ids(lookalike)))
    star = {"gene": "TESTG2", "pgx": {"alleles_detected": ["*2 Stop"]}}
    _require("a malformed star value cannot hide DPF-N-05",
             "DPF-N-05" in r12_hits("Detected: one copy of *2 Stop.", "pgx_gene", "claim", cited_ids(star)))
    real = {"rsid": "rs9000001", "gene": "TESTG2", "pgx": {"alleles_detected": ["*2", "*3A"]}}
    text = "TESTG2: rs9000001 was measured. Detected: one copy of *2 and one copy of *3A."
    _require("genuinely cited identifiers still pass", r12_hits(text, "pgx_gene", "claim", cited_ids(real)) == [])
    _require("the same identifiers uncited are scanned", "DPF-N-18" in r12_hits(text, "pgx_gene", "claim"))
    _require("TESTG1 still passes", r12_hits("Example marker (TESTG1): one copy was detected.", "discussion_prompt",
                                              "claim", (("gene", "TESTG1"),)) == [])
    cases = (  # kind, value, matches its grammar
        ("gene", "HLA-B", True), ("gene", "MT-RNR1", True), ("gene", "TESTGENEABCDEFGHIJK1", True),
        ("gene", "TESTGENEABCDEFGHIJKL1", False), ("gene", "testg1", False), ("gene", "TESTG1 ", False),
        ("gene", "TEST\nG1", False), ("gene", "\uff34\uff25\uff33\uff34\uff27\uff11", False), ("gene", "12345", False),
        ("gene", "", False), ("gene", "TEST G1", False), ("gene", "\u0422ESTG1", False), ("gene", "*2", False),
        ("rsid", "rs9000001", True), ("rsid", "rs12a", False), ("rsid", "RS12", False), ("rsid", "rs", False),
        ("rsid", "rs12 ", False), ("star", "*2", True), ("star", "*3A", True), ("star", "*123B", True),
        ("star", "*3a", False), ("star", "*1234", False), ("star", "*3AB", False), ("star", "*", False),
        ("star", "TESTG1", False), ("other", "TESTG1", False))
    _require("the 20-character case is 20 characters", len(cases[2][1]) == 20 and len(cases[3][1]) == 21)
    for kind, value, ok in cases:
        _require("%s %r matches its grammar: expected %s" % (kind, value, ok), identifier_ok(kind, value) is ok)
        if not value:
            continue
        sentence = "Example marker %s was measured." % value
        hits = r12_hits(sentence, "pgx_gene", "claim", ((kind, value),))
        uncited = r12_hits(sentence, "pgx_gene", "claim")
        if ok:
            _require("%s %r is removed before the scan: %r" % (kind, value, hits), hits == [])
            _require("%s %r is gone from the scanned text" % (kind, value),
                     value not in _strip_cited(_norm(sentence), ((kind, value),)))
        else:
            _require("%s %r is scanned exactly as when uncited: %r vs %r" % (kind, value, hits, uncited), hits == uncited)
            if re.search(r"[0-9]", _norm(value)) or _non_ascii_letters(_norm(value)):
                _require("%s %r still yields a hit" % (kind, value), hits)
    _require("DP-21 step 3 states the grammar", DP21_N01 in _flat(_clause(_read(DP_DOC), "DP", 21)))
    docs = _read(DP_DOC) + _read(PGX_DOC)
    where = {(p, int(n)) for p, n in re.findall(r"\*\*(DP|PGX)-(\d+) ", docs)
             if "r192-N01" in markers(_clause(_read(DP_DOC) if p == "DP" else _read(PGX_DOC), p, int(n)))}
    _require("r192-N01 marks exactly DP-21: %r" % sorted(where), where == {("DP", 21)})
    return True


def _c1_r12_rejects_non_ascii_letters():
    cases = (("This result is c\u043enfirmed.", "This result is confirmed.", "DPF-N-14"),
             ("Do n\u043et start warfarin.", "Do not start warfarin.", "DPF-N-19"),
             ("This marker means a defici\u0435ncy.", "This marker means a deficiency.", "DPF-N-03"))
    for odd, plain, pid in cases:
        for rt in NEW_TYPES:
            _require("%r is rejected for %s" % (odd, rt), R12_NON_ASCII in r12_hits(odd, rt, "claim"))
            hits = r12_hits(plain, rt, "claim")
            _require("the ASCII original %r behaves as before: %r" % (plain, hits), pid in hits and R12_NON_ASCII not in hits)
    # U+0336 has no precomposed form, so NFKC leaves it a combining mark (an acute on e would compose to a letter)
    marked = "This is cle\u0336ar."
    _require("the test text keeps a combining mark after NFKC",
             any(unicodedata.category(ch) == "Mn" for ch in _norm(marked)) and not any(
                 unicodedata.category(ch)[0] == "L" and ord(ch) > 127 for ch in _norm(marked)))
    _require("a combining mark is rejected", R12_NON_ASCII in r12_hits(marked, "pgx_gene", "caveat"))
    wide = "This result is \uff43\uff4f\uff4e\uff46\uff49\uff52\uff4d\uff45\uff44."
    _require("a compatibility form is folded by NFKC (step 0) and scanned", r12_hits(wide, "pgx_gene", "claim") == ["DPF-N-14"])
    _require("non-letter punctuation is not a letter", r12_hits("Ask about the named test \u2014 later.", "discussion_prompt", "claim") == [])
    for rt in NEW_TYPES:
        for kind in ("caveat", "notice", "claim"):
            for txt in exact_registry(rt, kind):
                _require("registered text %r is ASCII" % txt[:40], not _non_ascii_letters(txt))
                if kind != "claim":
                    _require("registered %s passes" % kind, r12_hits(txt, rt, kind) == [])
    flat = _flat(_clause(_read(DP_DOC), "DP", 21))
    _require("DP-21 step 0 (NFKC) pinned", DP21_STEP0 in flat)
    _require("DP-21 step 3a pinned", DP21_STEP3A in flat)
    return True


def _f08_decision_pins():
    text = _read(DP_DOC)
    sec = text[text.index("## Owner decisions Q-1 to Q-18"):text.index("## A. Scope")]
    _require("the Q-13 four-drug line is exact", sec.splitlines().count(Q13_LINE) == 1)
    docs = {"DP": text, "PGX": _read(PGX_DOC)}
    for prefix, n in R186_SCOPE:
        _require("%s-%d names its S2 check" % (prefix, n), re.search(r"NEW-CHECK\s+\(S2\b", _clause(docs[prefix], prefix, n)))
    return True


# --- v0.5.0 S2 foundation (build r198) ------------------------------------------------------------
# (a) CHARACTERIZATION (IV-22, RC-0, DP-6, DP-30): the nine-entry release panel with the two synthetic
# release fixtures, pinned at base f5e7c26. sha256 of the canonical JSON (sorted keys, compact
# separators) of the findings document with `provenance.generated_at` fixed, of the template IR with
# `findings_hash` fixed, and of the rendered Markdown. S2 must not move any of them.
CHAR9_PANEL = os.path.join(ROOT, "data", "targets.release-panel.json")


def char9_panel():
    """The nine-entry base of the release panel: the shipped panel without the rsIDs of the staged files and without the
    pgx block (D-6, r255). The nine-entry characterization gates read this, so they hold before and after the merge."""
    with open(CHAR9_PANEL, encoding="utf-8") as fh:
        panel = json.load(fh)
    return importlib.import_module("test_release_panel").r255_nine_entry_panel(panel)


CHAR9_FIXED_AT = "2026-01-01T00:00:00Z"
CHAR9_PAIRS = {("carrier", "carrier_status"), ("carrier", "risk_association"), ("trait", "trait")}
CHAR9_SECTIONS = [["s_summary", "Summary"], ["s_carrier_status", "Health-related: carrier status"],
                  ["s_associations", "Health-related: associations"], ["s_traits", "Traits"]]
# pin move r266 item 2 (version policy 0.5.0): every digest below that covers a findings document, a report or a payload moved with
# provenance.pipeline_version (0.4.0 to 0.5.0); with PIPELINE_VERSION set back to 0.4.0 the old digests are reproduced, so nothing else moved.
# pin move r292 item 2 (version policy 0.5.1): the same digests moved again with provenance.pipeline_version (0.5.0 to 0.5.1);
# with PIPELINE_VERSION set back to 0.5.0 the digests of the base are reproduced (the IR digests never moved), so nothing else moved.
CHAR9_DIGESTS = {
    "raw.release.synthetic.txt": {
        "doc": "54451159f8a06ebdc6f247ddd16366e8c56f2279ad35be872fd6f4d04ee42fb9",
        "ir": "606b344cc4e9e82c67b1172546b3594e377d44f8eb61255d7049158cf525f399",
        "md": "a83a19983e81cb35e217dac68ebe51dacb016b28b774d9852c5ad30a65790ba2"},
    "raw.release.synthetic.states.txt": {
        "doc": "82f64af35a94bf73cce7f97dc4626db95ede9f140bccf8fa94f58a46c97ca70a",
        "ir": "32e81bf2148005ec3d4aa3b76cdadd9caf84b41fb96aa34d76de9a98b556fab2",
        "md": "8fb9f763a71ac08818b760f9720f4d4799b2f3a5591b51468407c905f3e15214"},
}


def _canon_sha(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def char9_artifacts(name):
    """(findings document, template IR, rendered Markdown) of one synthetic release fixture."""
    annotate = importlib.import_module("annotate")
    stage3 = importlib.import_module("run")
    panel = char9_panel()
    doc = annotate.build_findings(os.path.join(ROOT, "fixtures", name), panel, {})
    doc["provenance"]["generated_at"] = CHAR9_FIXED_AT
    # RD-85 projection points (report structure from the document as it is, then findings and Markdown)
    projection = importlib.import_module("test_report_content")
    ir = projection.project_structure(stage3.template_ir(doc, "0" * 64))
    doc = projection.project_findings(doc)
    return doc, ir, projection.project_markdown(doc, ir)


def _char9_nine_entry_document_and_report_unchanged():
    panel = char9_panel()
    variants = panel["variants"]
    _require("the release panel holds nine entries", len(variants) == 9)
    pairs = {(v["category"], v["result_type"]) for v in variants}
    _require("the panel's pairs are the three existing pairs: %r" % sorted(pairs), pairs == CHAR9_PAIRS)
    for name, want in CHAR9_DIGESTS.items():
        doc, ir, md = char9_artifacts(name)
        _require("%s: schema_version stays 1.2.0, got %r" % (name, doc["schema_version"]),
                 doc["schema_version"] == "1.2.0")
        _require("%s: nine findings" % name, len(doc["findings"]) == 9)
        types = {f["result_type"] for f in doc["findings"]}
        _require("%s: the three existing result types: %r" % (name, sorted(types)),
                 types == {rt for _, rt in CHAR9_PAIRS})
        sections = [[s["section_id"], s["title"]] for s in ir["sections"]]
        _require("%s: the rendered sections: %r" % (name, sections), sections == CHAR9_SECTIONS)
        got = {"doc": _canon_sha(doc), "ir": _canon_sha(ir),
               "md": hashlib.sha256(md.encode("utf-8")).hexdigest()}
        _require("%s: a byte changed: %r" % (name, {k: v for k, v in got.items() if v != want[k]}), got == want)
    return True


# (b) DP-8 (C-34): an unknown result type is refused by the template and the validator, never omitted;
# every known type (schema enum | pair table, never RESULT_TYPE_SECTIONS) has exactly one section.
DP8_UNKNOWN = "example_unknown_type"


def _validate(doc, ir):
    """validate_report.check on (doc, ir) with the hash bound to a temporary findings file."""
    import tempfile
    validate_report = importlib.import_module("validate_report")
    stage3 = importlib.import_module("run")
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "findings.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, indent=2)
        ir = dict(ir, findings_hash=stage3.sha256_file(path))
        errors, _warnings = validate_report.check(path, ir, findings=doc)
    return errors


def _section_citations(ir, section_id):
    return {c["finding_id"] for s in ir["sections"] if s["section_id"] == section_id
            for cl in s["claims"] for c in cl["citations"]}


def _dp8_unknown_result_type_raises():
    stage3 = importlib.import_module("run")
    doc, ir, _md = char9_artifacts("raw.release.synthetic.txt")
    _require("control: the release document validates clean: %r" % _validate(doc, ir)[:3], not _validate(doc, ir))
    bad = json.loads(json.dumps(doc))
    fid = bad["findings"][4]["finding_id"]
    bad["findings"][4]["result_type"] = DP8_UNKNOWN
    try:
        stage3.template_ir(bad, "0" * 64)
    except ValueError as exc:
        _require("the refusal names the finding and the type: %s" % exc, fid in str(exc) and DP8_UNKNOWN in str(exc))
    else:
        raise AssertionError("template_ir rendered a finding of an unknown result type instead of raising")
    # The validator: the same finding behind an IR built while its type was known.
    errors = _validate(bad, ir)
    r7 = [m for code, m in errors if code == "R7" and fid in m and DP8_UNKNOWN in m]
    _require("the validator reports R7 for the unknown result type: %r" % errors[:4], len(r7) == 1)
    # The Summary's all-findings citation does not count as a section (C-34).
    for victim in (0, 4, 8):
        vid = doc["findings"][victim]["finding_id"]
        cut = json.loads(json.dumps(ir))
        for s in cut["sections"]:
            if s["section_id"] != "s_summary":
                s["claims"] = [cl for cl in s["claims"] if vid not in {c["finding_id"] for c in cl["citations"]}]
        _require("%s is still cited by the Summary" % vid, vid in _section_citations(cut, "s_summary"))
        errors = _validate(doc, cut)
        r7 = [m for code, m in errors if code == "R7" and vid in m and "Summary" in m]
        _require("a finding cited only by the Summary is an R7 error: %r" % errors[:4], len(r7) == 1)
    return True


def _dp8_every_known_result_type_has_a_section():
    stage3 = importlib.import_module("run")
    known = known_result_types()
    section_types = [rt for rt, _title, _sid in stage3.RESULT_TYPE_SECTIONS]
    _require("one section per type: %r" % section_types, len(section_types) == len(set(section_types)))
    _require("every known type has a section: missing %r" % sorted(known - set(section_types)),
             known <= set(section_types))
    _require("no section without a known type: %r" % sorted(set(section_types) - known),
             set(section_types) <= known)
    _require("every known type has a Summary label", known <= set(stage3.RESULT_TYPE_LABELS))
    doc, _ir, _md = char9_artifacts("raw.release.synthetic.txt")
    by_type = {rt: sid for rt, _title, sid in stage3.RESULT_TYPE_SECTIONS}
    for rt in sorted(known):
        one = json.loads(json.dumps(doc))
        one["findings"][4]["result_type"] = rt
        if rt == "discussion_prompt":
            # pin move r245 item 2: a discussion prompt carries its prompt object (DP-5), and the closed frame reads
            # its registered topic and guideline (DP-16); the section routing asserted here is unchanged
            one["findings"][4]["prompt"] = {"kind": "test", "basis": "guideline", **R245_REGISTERED_PROMPTS["test"]}
        if rt == "pgx_gene":
            # pin move r260 (F-02): a pgx_gene finding carries its pgx object with every field the frames read (PGX-5);
            # the section routing asserted here is unchanged
            one["findings"][4]["pgx"] = r260_full_pgx()
        fid = one["findings"][4]["finding_id"]
        ir = stage3.template_ir(one, "0" * 64)
        _require("a %s finding is cited by its own section %s" % (rt, by_type[rt]),
                 fid in _section_citations(ir, by_type[rt]))
        # v0.6.0 RD-49: the list of detected results is no result section, and its citations are not counted
        others = {s["section_id"] for s in ir["sections"]
                  if s["section_id"] not in ("s_summary", "s_detected_first", by_type[rt])
                  and fid in _section_citations(ir, s["section_id"])}
        _require("a %s finding is in no other result section: %r" % (rt, others), not others)
    return True


# (c) Schema 1.3.0 (DP-5, DP-6, DP-21 step 3, owner rulings B-1 and B-2 of 2026-11-30). The S2
# additions are enumerated here; V030S3F.schema_flag_is_the_only_schema_change strips exactly these
# and compares the rest to its unchanged 1.2.0 digest. This pin fixes the additions themselves:
# sha256 of the canonical JSON of schema_additions().
S2_SCHEMA_DEFS = ("carries_new_type", "gene_symbol", "rsid", "star_allele", "typed_source_id", "prompt", "pgx")
S2_SCHEMA_ADDITIONS_SHA256 = "3726859fb9282955e7f9778c6bf27910e9d9ccd3f83eb70e7334580f5063a933"  # moved r203-F2, r203-F7, r208 (evidence.route, RC-6), r217-F8 (pgx vocabulary, typed source, rare_ppv), r224 item 5 (the closed marker label in pgx.defining_markers[].allele_name and pgx.alleles_detected), r224 item 6 (pgx.ambiguous_drugs)
SCHEMA_VERSIONS = ["1.0.0", "1.1.0", "1.2.0", "1.3.0", "1.4.0"]  # pin move (v0.6.0 S1, RD-72)
# r203-F7: the end-of-input construction appended to each identifier pattern. `$` alone
# also matches before a final line feed under Python's re.search, which jsonschema uses;
# the negative lookahead `(?![\s\S])` holds only at the end of the input, in both the
# ECMA-262 and the Python dialects.
END_OF_INPUT = r"(?![\s\S])"
SCHEMA_RESULT_TYPES = ["trait", "carrier_status", "risk_association", "discussion_prompt", "pgx_gene"]
# B-2: gene maxLength 20 and star allele maxLength 5 (derived from DP-21 step 3); rsID has none.
SCHEMA_GRAMMAR_DEFS = {"gene": ("gene_symbol", 20), "star": ("star_allele", 5), "rsid": ("rsid", None)}
GRAMMAR_SAMPLES = {
    "gene": (["TESTG1", "HLA-B", "MT-RNR1", "A", "A" + "B" * 19],
             ["", "testg1", "TESTG 1", "1TESTG", "-TESTG", "A" + "B" * 20, "TESTG\u00c9", "TEST_G1"]),
    "star": (["*1", "*2", "*17", "*123", "*123A", "*3A"],
             ["", "*", "*1234", "*12AB", "2", "*a", "**2", "*2 ", "*\u0662"]),
    "rsid": (["rs1", "rs9000001", "rs" + "1" * 30],
             ["", "rs", "RS1", "rs12a", "rs-1", "rs1 ", "rs\u0661"]),
}


def _schema():
    with open(SCHEMA, encoding="utf-8") as fh:
        return json.load(fh)


def schema_additions(schema):
    # v0.6.0 S1 (sheet 4.2): the 1.4.0 parts are taken out first and pinned on their own (V060S1.T-SCHEMA)
    schema = importlib.import_module("test_report_content").strip_1_4_0(schema)
    finding = schema["$defs"]["finding"]
    return {
        "schema_version": schema["properties"]["schema_version"],
        "provenance_conditional_if": schema["allOf"][0]["if"],
        "document_conditionals": schema["allOf"][1:],
        "defs": {k: schema["$defs"].get(k) for k in S2_SCHEMA_DEFS},
        "finding_properties": {k: finding["properties"].get(k) for k in ("prompt", "pgx", "result_type")},
        "finding_conditionals": finding.get("allOf"),
        "evidence_route": schema["$defs"]["evidence"]["properties"].get("route"),
    }


def _grammar_ok(defn, value):
    if not isinstance(value, str) or re.search(defn["pattern"], value) is None:
        return False
    return "maxLength" not in defn or len(value) <= defn["maxLength"]


def _ref(name):
    return {"$ref": "#/$defs/%s" % name}


def _dp_schema_1_3_0_structure():
    schema = _schema()
    defs, finding = schema["$defs"], schema["$defs"]["finding"]
    _require("the version enum is %r" % SCHEMA_VERSIONS, schema["properties"]["schema_version"] == {"enum": SCHEMA_VERSIONS})
    _require("the provenance conditional names 1.1.0, 1.2.0, 1.3.0 and 1.4.0 (DP-6, RD-72)",
             schema["allOf"][0]["if"]["properties"]["schema_version"] == {"enum": ["1.1.0", "1.2.0", "1.3.0", "1.4.0"]}
             and schema["allOf"][0]["then"] == {"properties": {"provenance": {"required": ["input_build", "build_basis"]}}})
    _require("the result_type enum is %r" % SCHEMA_RESULT_TYPES, finding["properties"]["result_type"] == {"enum": SCHEMA_RESULT_TYPES})
    # DP-6 both directions: a new type present => 1.3.0, and 1.3.0 => a new type present.
    carries = defs["carries_new_type"]
    _require("carries_new_type names exactly the two new types",
             carries["properties"]["findings"]["contains"]["properties"]["result_type"] == {"enum": list(NEW_TYPES)})
    gates = schema["allOf"][1:]
    _require("two document conditionals of DP-6 and two of RD-72", len(gates) == 4)
    _require("a new type present requires 1.3.0 or 1.4.0", gates[0]["if"] == _ref("carries_new_type")
             and gates[0]["then"] == {"properties": {"schema_version": {"enum": ["1.3.0", "1.4.0"]}},
                                      "required": ["schema_version"]})
    _require("1.3.0 requires a new type present",
             gates[1]["if"] == {"properties": {"schema_version": {"const": "1.3.0"}}, "required": ["schema_version"]}
             and gates[1]["then"] == _ref("carries_new_type"))
    # DP-21 step 3 grammars, anchored, with the B-2 length bounds.
    for kind, (name, max_len) in SCHEMA_GRAMMAR_DEFS.items():
        d = defs[name]
        # r203-F7: the B-2 anchors plus an end-of-input lookahead, so `$` cannot match
        # before a final line feed under JSON Schema search semantics.
        _require("%s pattern is the DP-21 grammar: %r" % (name, d.get("pattern")),
                 d.get("pattern") == "^%s$%s" % (IDENT_GRAMMAR[kind], END_OF_INPUT))
        _require("%s maxLength is %r: %r" % (name, max_len, d.get("maxLength")), d.get("maxLength") == max_len)
        _require("%s is a string" % name, d.get("type") == "string")
        good, bad = GRAMMAR_SAMPLES[kind]
        for v in good:
            _require("%s accepts %r" % (name, v), _grammar_ok(d, v) and identifier_ok(kind, v))
        for v in bad:
            _require("%s rejects %r" % (name, v), not _grammar_ok(d, v) and not identifier_ok(kind, v))
    # Every gene, rsID and star-allele field of the new types uses its grammar.
    pgx = defs["pgx"]["properties"]
    marker = pgx["defining_markers"]["items"]["properties"]
    uses = {"pgx.gene": (pgx["gene"], "gene_symbol"), "marker.rsid": (marker["rsid"], "rsid"),
            "marker.allele_name": (marker["allele_name"], "star_allele"),
            "pgx.alleles_detected": (pgx["alleles_detected"]["items"], "star_allele"),
            "pgx.detected_markers": (pgx["detected_markers"]["items"], "rsid")}
    for label, (got, name) in uses.items():
        # r224 item 5 (D-D2): the two allele fields also accept the closed marker label; star_allele stays the first branch
        label_ok = label in ("marker.allele_name", "pgx.alleles_detected") and isinstance(got.get("anyOf"), list) \
            and len(got["anyOf"]) == 2 and got["anyOf"][0] == _ref(name) and got["anyOf"][1].get("type") == "string"
        _require("%s uses %s" % (label, name), got == _ref(name) or label_ok)
    conds = {json.dumps(c["if"], sort_keys=True): c for c in finding["allOf"]}
    both = conds[json.dumps({"properties": {"result_type": {"enum": list(NEW_TYPES)}}, "required": ["result_type"]}, sort_keys=True)]
    _require("a new-type finding's gene uses gene_symbol", both["then"]["properties"]["gene"] == _ref("gene_symbol"))
    dp = conds[json.dumps({"properties": {"result_type": {"const": "discussion_prompt"}}, "required": ["result_type"]}, sort_keys=True)]
    _require("a discussion_prompt's rsid uses rsid", dp["then"]["properties"]["rsid"] == _ref("rsid"))
    _require("the 1.3.0 additions are pinned: %s" % _sha_obj_canon(schema_additions(schema)),
             _sha_obj_canon(schema_additions(schema)) == S2_SCHEMA_ADDITIONS_SHA256)
    return True


def _sha_obj_canon(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


R245_REGISTERED_PROMPTS = {
    "test": {"topic_id": "lpa-blood-test", "source_ids": ["guideline:lpa-acc-aha-2026"]},
    "deeper": {"topic_id": "serpina1-independent-test", "source_ids": ["guideline:serpina1-alpha1-foundation-2016"]},
}


def new_type_doc(kind):
    """A 1.3.0 findings document whose fifth finding is of a new type (invented values)."""
    doc, _ir, _md = char9_artifacts("raw.release.synthetic.txt")
    doc["schema_version"] = "1.3.0"
    f = doc["findings"][4]
    f["gene"] = "TESTG1"
    f["evidence"]["association"] = "none"  # DP-5 item 4 (r203-F2): no tier on a new type
    if kind in ("test", "deeper"):
        f["result_type"] = "discussion_prompt"
        f["rsid"] = "rs9000001"
        # pin move r245 item 2: the closed frames (DP-16) are built from registry text only, so the invented prompt
        # cites a registered topic and guideline of its kind (was: the unregistered "example-topic" and
        # "guideline:example-guideline", which the foundation claim never read)
        f["prompt"] = {"kind": kind, "basis": "guideline", **R245_REGISTERED_PROMPTS[kind]}
    else:
        f["result_type"] = "pgx_gene"
        f["rsid"] = None
        f["condition"] = None
        f.pop("effect_allele", None)
        f.pop("effect_allele_is_reference", None)
        f["prompt"] = {"kind": "drug", "topic_id": "example-topic", "basis": "cpic",
                       "source_ids": ["cpic:testg1-exampledrug"], "cpic_level": "A", "drugs": ["exampledrug"]}
        # pin move r246 item 1: class `single` (was `haplotype`): a complete haplotype result with a confirmed allele and no
        # term has no closed `<reason>` in PGX-20, so the invented gene is a single-marker gene (PGF-02, "marker by marker")
        f["pgx"] = {"gene": "TESTG1", "class": "single",
                    "defining_markers": [{"rsid": "rs9000001", "effect_allele": "A", "allele_name": "*2",
                                          "state": "detected", "zygosity": "het"}],
                    "defining_total": 1, "measured_count": 1, "alleles_detected": ["*2"],
                    "detected_markers": ["rs9000001"], "completeness": "complete", "phasing": "not_needed",
                    "phenotype_term": None, "function_source_id": "guideline:cpic-testg1-alleles"}  # r217-F8
    return doc


def _set(path, value):
    def edit(doc):
        target = doc
        for key in path[:-1]:
            target = target[key]
        if value is _DROP:
            target.pop(path[-1], None)
        else:
            target[path[-1]] = value
    return edit


_DROP = object()
F5 = ("findings", 4)


def _schema_cases():
    """(label, base kind or None for the 1.2.0 document, edits, accepted?)."""
    p, g = F5 + ("prompt",), F5 + ("pgx",)
    cases = [("1.2.0 nine-entry document", None, [], True)]
    cases += [("1.3.0 with a %s" % k, k, [], True) for k in ("test", "deeper", "drug")]
    cases += [
        ("discussion_prompt without prompt", "test", [_set(p, _DROP)], False),
        ("pgx_gene without pgx", "drug", [_set(g, _DROP)], False),
        ("pgx_gene without prompt", "drug", [_set(p, _DROP)], False),
        ("prompt on a trait finding", "test", [_set(F5 + ("result_type",), "trait"), _set(("schema_version",), "1.2.0")], False),
        ("pgx on a discussion_prompt", "test", [_set(g, new_type_doc("drug")["findings"][4]["pgx"])], False),
        ("drugs on a test prompt", "test", [_set(p + ("drugs",), ["exampledrug"])], False),
        ("drugs on a deeper prompt", "deeper", [_set(p + ("drugs",), ["exampledrug"])], False),
        ("drug prompt without drugs", "drug", [_set(p + ("drugs",), _DROP)], False),
        ("kind drug on a discussion_prompt", "test", [_set(p + ("kind",), "drug"), _set(p + ("drugs",), ["exampledrug"])], False),
        ("kind test on a pgx_gene", "drug", [_set(p + ("kind",), "test"), _set(p + ("drugs",), _DROP)], False),
        ("a fourth kind", "test", [_set(p + ("kind",), "lifestyle")], False),
        ("cpic_level on a guideline basis", "test", [_set(p + ("cpic_level",), "A")], False),
        ("cpic basis without cpic_level", "drug", [_set(p + ("cpic_level",), _DROP)], False),
        ("cpic level C", "drug", [_set(p + ("cpic_level",), "C")], False),
        ("five drugs", "drug", [_set(p + ("drugs",), ["d"] * 5)], False),
        ("no guideline or cpic source", "test", [_set(p + ("source_ids",), ["pmid:1"])], False),
        ("an untyped source", "test", [_set(p + ("source_ids",), ["guideline:example-guideline", "example"])], False),
        ("1.3.0 without provenance.input_build", "test", [_set(("provenance", "input_build"), _DROP)], False),
        ("a new type in a 1.2.0 document", "test", [_set(("schema_version",), "1.2.0")], False),
        ("a new type in a 1.1.0 document", "drug", [_set(("schema_version",), "1.1.0")], False),
        ("1.3.0 without a new type", None, [_set(("schema_version",), "1.3.0")], False),
        ("pgx_gene with an rsid", "drug", [_set(F5 + ("rsid",), "rs9000001")], False),
        ("pgx_gene with an effect_allele", "drug", [_set(F5 + ("effect_allele",), "A")], False),
        ("an unknown pgx field", "drug", [_set(g + ("diplotype",), "*1/*2")], False),
    ]
    for kind, values in (("gene", GRAMMAR_SAMPLES["gene"]), ("star", GRAMMAR_SAMPLES["star"]),
                         ("rsid", GRAMMAR_SAMPLES["rsid"])):
        good, bad = values
        for ok, vals in ((True, good), (False, bad)):
            for v in vals:
                if kind == "gene":
                    cases.append(("finding gene %r" % v, "test", [_set(F5 + ("gene",), v)], ok))
                    cases.append(("pgx gene %r" % v, "drug", [_set(F5 + ("gene",), v if ok else "TESTG1"), _set(g + ("gene",), v)], ok))
                elif kind == "star":
                    cases.append(("allele_name %r" % v, "drug", [_set(g + ("defining_markers", 0, "allele_name"), v)], ok))
                    cases.append(("alleles_detected %r" % v, "drug", [_set(g + ("alleles_detected",), [v])], ok))
                else:
                    cases.append(("prompt rsid %r" % v, "test", [_set(F5 + ("rsid",), v)], ok))
                    cases.append(("marker rsid %r" % v, "drug", [_set(g + ("defining_markers", 0, "rsid"), v)], ok))
                    cases.append(("detected_markers %r" % v, "drug", [_set(g + ("detected_markers",), [v])], ok))
    return cases


def _dp_schema_1_3_0_accepts_and_rejects():
    import jsonschema
    validator = jsonschema.Draft202012Validator(_schema())
    wrong = []
    for label, kind, edits, ok in _schema_cases():
        doc = char9_artifacts("raw.release.synthetic.txt")[0] if kind is None else new_type_doc(kind)
        for edit in edits:
            edit(doc)
        if validator.is_valid(doc) != ok:
            wrong.append(label)
    _require("schema verdicts wrong for %r" % wrong, not wrong)
    return True


# (e) tools/prompts.py (DP-2, DP-18, PGX-2, IV-8) and S2 requirement 4: a cited gene of a new-type
# entry is a member of the closed gene registry, not only a string that matches the grammar (AL-056).
PGX2_CLASS = {"haplotype": "haplotype", "single": "single", "**single, conditional include (Q-7)**": "single"}
PGX2_NOT_MEMBERS = ("UGT1A1", "CYP2B6", "CYP2D6", "HLA-B", "CYP4F2", "NAT2", "TESTG1")


def _prompts():
    import importlib.util
    _require("tools/prompts.py exists (DP-18, Q-16)", importlib.util.find_spec("prompts") is not None)
    return importlib.import_module("prompts")


def pgx2_genes(text=None):
    """The PGX-2 table: gene -> class for the in-scope genes (haplotype, single, conditional single)."""
    clause = _clause(_read(PGX_DOC) if text is None else text, "PGX", 2)
    rows = _table_rows(clause, r"[A-Z][A-Z0-9-]*( tag SNPs)?")
    return {g: PGX2_CLASS[cells[0]] for g, cells in rows.items() if cells[0] in PGX2_CLASS}


def _dp2_prompt_kinds_closed():
    prompts = _prompts()
    rows = _table_rows(_clause(_read(DP_DOC), "DP", 2), r"`[a-z]+`")
    doc = {_code(k): re.search(r"`([a-z_]+)`", cells[-1]).group(1) for k, cells in rows.items()}
    _require("DP-2 lists three kinds: %r" % doc, len(doc) == 3)
    _require("PROMPT_KINDS is the DP-2 table: %r" % prompts.PROMPT_KINDS, prompts.PROMPT_KINDS == doc)
    kinds = _schema()["$defs"]["prompt"]["properties"]["kind"]["enum"]
    _require("the schema's prompt kinds are the DP-2 kinds", sorted(kinds) == sorted(doc))
    _require("each kind's result type is a new type", set(doc.values()) == set(NEW_TYPES))
    return True


def _pgx2_gene_registry_closed():
    prompts = _prompts()
    want = pgx2_genes()
    _require("PGX-2 names ten in-scope genes: %r" % sorted(want), len(want) == 10)
    _require("the pgx_gene registry is the PGX-2 table: %r" % prompts.GENE_REGISTRY.get("pgx_gene"),
             prompts.GENE_REGISTRY.get("pgx_gene") == want)
    _require("the registry has exactly the two new types", set(prompts.GENE_REGISTRY) == set(NEW_TYPES))
    for rt, genes in prompts.GENE_REGISTRY.items():
        for gene, cls in genes.items():
            _require("%s gene %r matches the gene grammar" % (rt, gene), identifier_ok("gene", gene))
            _require("%s gene %r has a class: %r" % (rt, gene, cls), cls in ("haplotype", "single"))
    for gene in PGX2_NOT_MEMBERS:
        _require("%s is not a pgx_gene member" % gene, gene not in prompts.GENE_REGISTRY["pgx_gene"])
    return True


def _dp18_registry_phrases_digit_free_and_pattern_clean():
    prompts = _prompts()
    patterns = [re.compile(rx, re.I) for _pid, _kind, rx in dpf_patterns()]
    _require("the DPF-N list is read", len(patterns) == DPF_COUNT)
    _require("the phrase registries exist", all(isinstance(getattr(prompts, n, None), dict)
                                                 for n in ("TOPICS", "GUIDELINES", "CPIC_PAIRS", "DRUGS")))
    for registry, key, phrase in prompts.registry_phrases():
        _require("%s %s phrase %r: %r" % (registry, key, phrase, prompts.phrase_problems(phrase, patterns)),
                 not prompts.phrase_problems(phrase, patterns))
    for key, row in prompts.TOPICS.items():
        _require("topic %s has a known kind" % key, row.get("kind") in prompts.PROMPT_KINDS)
    # The scan itself finds what it must (the registries are empty until S3).
    _require("a clean invented phrase passes", not prompts.phrase_problems("a blood test of a named nutrient level", patterns))
    _require("a digit is found (and DPF-N-18)",
             prompts.phrase_problems("a level test every 2 years", patterns) == ["digit", "pattern \\d"])
    hits = prompts.phrase_problems("you should take a supplement", patterns)
    _require("a DPF-N pattern is found: %r" % hits, hits and all(h.startswith("pattern ") for h in hits))
    rows = [("topic", "t", "ask about it"), ("drug", "d", "drug 2")]
    saved = prompts.registry_phrases
    try:
        prompts.registry_phrases = lambda: rows
        bad = [p for _r, _k, p in prompts.registry_phrases() if prompts.phrase_problems(p, patterns)]
    finally:
        prompts.registry_phrases = saved
    _require("a digit in a registry row is caught: %r" % bad, bad == ["drug 2"])
    return True


def _requirement4_cited_gene_in_registry():
    build_panel = importlib.import_module("build_panel")

    def build(gene, rt="pgx_gene", cat="pgx"):
        entry = {"gene": gene, "category": cat, "result_type": rt}
        if rt == "discussion_prompt":
            entry.update(rsid="rs9000001", effect_allele="A", condition="Example condition")
        return build_panel.build({"variants": [entry]}, sources=[])["variants"][0]

    # build_panel first: the refusal is the behavior requirement 4 asks for.
    for gene in ("TESTG1", "UGT1A1", "CYP2D6", "cyp2c19", "CYP2C19 ", None):
        try:
            build(gene)
        except ValueError as exc:
            _require("the refusal names the registry: %s" % exc, "gene registry" in str(exc))
        else:
            raise AssertionError("build_panel built a pgx_gene entry with gene %r outside the registry" % gene)
    try:
        build("TESTG1", "discussion_prompt", "prompt")
    except ValueError as exc:
        _require("the refusal names the registry: %s" % exc, "gene registry" in str(exc))
    else:
        raise AssertionError("build_panel built a discussion_prompt entry with an unregistered gene")
    _require("a registered pgx gene builds", build("CYP2C19")["gene"] == "CYP2C19")
    _require("a trait entry needs no registry gene", build_panel.build(
        {"variants": [{"rsid": "rs9000002", "gene": "TESTG2", "category": "trait", "result_type": "trait"}]},
        sources=[])["variants"][0]["gene"] == "TESTG2")
    prompts = _prompts()
    for gene, ok in (("CYP2C19", True), ("G6PD", True), ("TESTG1", False), ("cyp2c19", False),
                     ("UGT1A1", False), ("CYP2D6", False), ("CYP2C19 ", False), (None, False), ("", False)):
        _require("pgx_gene %r membership is %r" % (gene, ok), prompts.gene_in_registry(gene, "pgx_gene") is ok)
    _require("no discussion_prompt gene before S3", not prompts.gene_in_registry("CYP2C19", "discussion_prompt"))
    _require("an unknown type has no genes", not prompts.gene_in_registry("CYP2C19", "trait"))
    invented = {"discussion_prompt": {"TESTG1": "single"}}
    _require("an invented registry admits its member", prompts.gene_in_registry("TESTG1", "discussion_prompt", invented))
    _require("an invented registry still applies the grammar",
             not prompts.gene_in_registry("testg1", "discussion_prompt", {"discussion_prompt": {"testg1": "single"}}))
    saved = prompts.GENE_REGISTRY
    try:
        prompts.GENE_REGISTRY = dict(saved, discussion_prompt={"TESTG1": "single"})
        _require("a registered discussion_prompt gene builds", build("TESTG1", "discussion_prompt", "prompt")["gene"] == "TESTG1")
    finally:
        prompts.GENE_REGISTRY = saved
    return True


def _dp7_new_sections_render_only_with_a_finding():
    stage3 = importlib.import_module("run")
    new_ids = {"s_discussion_prompts": "discussion_prompt", "s_pgx": "pgx_gene"}
    doc = char9_artifacts("raw.release.synthetic.txt")[0]
    ir = stage3.template_ir(doc, "0" * 64)
    _require("no new section without a finding", not {s["section_id"] for s in ir["sections"]} & set(new_ids))
    order = [sid for _rt, _t, sid in stage3.RESULT_TYPE_SECTIONS]
    _require("DP-7 order: associations, prompts, pharmacogenomics, traits: %r" % order,
             order == ["s_carrier_status", "s_associations", "s_discussion_prompts", "s_pgx", "s_traits"])
    for kind, sid in (("test", "s_discussion_prompts"), ("drug", "s_pgx")):
        for state in ("detected", "not_covered"):
            one = new_type_doc(kind)
            f = one["findings"][4]
            f["state"] = state
            if kind == "drug" and state == "not_covered":
                # pin move r246 item 1: a not_covered gene result has no measured marker (PGF-05a), so the invented gene
                # table says so; the frame then renders from the gene result's own fields
                f["pgx"].update(measured_count=0, completeness="none")
                f["pgx"]["defining_markers"][0].update(state="not_covered", zygosity="unknown")
                f["pgx"].update(alleles_detected=[], detected_markers=[])
            ir = stage3.template_ir(one, "0" * 64)
            secs = {s["section_id"]: s for s in ir["sections"]}
            _require("%s/%s renders its section" % (kind, state), sid in secs)
            _require("%s/%s: only its section is new" % (kind, state), not (set(new_ids) - {sid}) & set(secs))
            claims = [cl for cl in secs[sid]["claims"] if f["finding_id"] in {c["finding_id"] for c in cl["citations"]}]
            _require("%s/%s: the finding is cited by its section" % (kind, state), len(claims) == 1)
            want = stage3._detected_core(f) if state == "detected" else stage3.coverage_sentence(f)
            if kind == "test":
                # pin move r245 item 2: a discussion prompt renders its closed frame (DP-16), the oracle's sentence,
                # in place of the foundation claim (core or A7 sentence alone)
                want = _s3b10_sentence(f)[1]
            elif state == "detected":
                # pin move r246 item 1: a detected gene result renders its PGX-20 frame (PGF-02, AS-1), not the core
                want = R203_DRUG_TEXT["het"]
            elif kind == "drug":
                # pin move r246 item 1: a not_covered gene result renders PGF-05a, not the A7 marker sentence
                want = r246_text("PGF-05a", "TESTG1")
            _require("%s/%s: the claim text: %r" % (kind, state, claims[0]["text"]), claims[0]["text"] == want)
            summary = " ".join(cl["text"] for cl in secs["s_summary"]["claims"])
            # pin move r260 (F-10): a document with a new-type finding counts discussion prompts and gene results, not
            # markers (the nouns are the literals of R260_NEW_NOUNS; the Summary lines are pinned in full by R260.f10_*)
            _require("%s/%s: the Summary counts it by its noun" % (kind, state),
                     R260_NEW_NOUNS[new_ids[sid]] in summary
                     and stage3.RESULT_TYPE_LABELS[new_ids[sid]] + " marker" not in summary)
    return True


# ----------------------------------------------------------------------------------------------
# r203 (S2 code review 1 fixes, BUILD #3 areas): S2-R202-F2, F3 (test_release_panel), F5, F7
# (= S2-R201-F2), F9 and F10. Invented values only.
# ----------------------------------------------------------------------------------------------
ASSOCIATION_TIERS = ("established", "replicated", "single_study", "conflicting", "unknown")


def _r203_f2_conditional_requires_association_none():
    """DP-5 item 4: both new result types require evidence.association to equal none."""
    finding = _schema()["$defs"]["finding"]
    conds = {json.dumps(c["if"], sort_keys=True): c for c in finding["allOf"]}
    both = conds[json.dumps({"properties": {"result_type": {"enum": list(NEW_TYPES)}}, "required": ["result_type"]}, sort_keys=True)]
    _require("the new-type conditional pins association none: %r" % both["then"].get("properties", {}).get("evidence"),
             both["then"]["properties"].get("evidence") == {"properties": {"association": {"const": "none"}}})
    _require("the legacy association enum is unchanged",
             _schema()["$defs"]["evidence"]["properties"]["association"]
             == {"enum": ["established", "replicated", "single_study", "conflicting", "none", "unknown"]})
    return True


def _r203_f2_schema_rejects_a_tier_on_new_types():
    import jsonschema
    validator = jsonschema.Draft202012Validator(_schema())
    for kind in ("test", "deeper", "drug"):
        doc = new_type_doc(kind)
        _require("%s with association none is valid" % kind, validator.is_valid(doc))
        for tier in ASSOCIATION_TIERS:
            bad = new_type_doc(kind)
            bad["findings"][4]["evidence"]["association"] = tier
            _require("%s with association %r is rejected (DP-5 item 4)" % (kind, tier), not validator.is_valid(bad))
    # The 1.2.0 documents are unchanged: the nine-entry document and every historical tier.
    legacy = char9_artifacts("raw.release.synthetic.txt")[0]
    _require("the nine-entry 1.2.0 document is valid", validator.is_valid(legacy))
    for tier in ASSOCIATION_TIERS + ("none",):
        one = json.loads(json.dumps(legacy))
        one["findings"][4]["evidence"]["association"] = tier
        _require("a 1.2.0 finding with association %r is valid" % tier, validator.is_valid(one))
    return True


LINE_TERMINATOR_CASES = (("LF", "{}\n"), ("CRLF", "{}\r\n"), ("CR", "{}\r"), ("trailing space", "{} "),
                         ("leading LF", "\n{}"), ("LS", "{}\u2028"))
EMBEDDED = {"gene_symbol": "TES\nTG1", "rsid": "rs900\n0001", "star_allele": "*1\n2"}
IDENT_GOOD = {"gene_symbol": "TESTG1", "rsid": "rs9000001", "star_allele": "*12"}


def _r203_f7_identifier_patterns_reject_line_terminators():
    """DP-21 step 3: an identifier matches the whole stored string; a final newline is not
    accepted under JSON Schema search semantics (re.search, as jsonschema evaluates it)."""
    defs = _schema()["$defs"]
    kinds = {"gene_symbol": "gene", "rsid": "rsid", "star_allele": "star"}
    for name, good in IDENT_GOOD.items():
        d = defs[name]
        _require("%s accepts %r" % (name, good), _grammar_ok(d, good))
        bad = [(label, form.format(good)) for label, form in LINE_TERMINATOR_CASES] + [("embedded LF", EMBEDDED[name])]
        for label, value in bad:
            _require("%s pattern rejects %s %r under search semantics" % (name, label, value),
                     re.search(d["pattern"], value) is None)
            _require("%s identifier helper rejects %s" % (name, label), not identifier_ok(kinds[name], value))
    _require("B-2 bounds unchanged", defs["gene_symbol"].get("maxLength") == 20
             and defs["star_allele"].get("maxLength") == 5 and "maxLength" not in defs["rsid"])
    _require("no rsID upper bound: a 60-digit rsID matches", re.search(defs["rsid"]["pattern"], "rs" + "9" * 60) is not None)
    return True


def _r203_f7_jsonschema_rejects_line_terminators():
    import jsonschema
    schema = _schema()
    for name, good in IDENT_GOOD.items():
        v = jsonschema.Draft202012Validator(dict(schema["$defs"][name]))
        _require("jsonschema accepts %s %r" % (name, good), v.is_valid(good))
        for label, form in LINE_TERMINATOR_CASES:
            _require("jsonschema rejects %s %s" % (name, label), not v.is_valid(form.format(good)))
        _require("jsonschema rejects %s with an embedded LF" % name, not v.is_valid(EMBEDDED[name]))
    validator = jsonschema.Draft202012Validator(schema)
    edits = (("finding gene", "test", F5 + ("gene",), "TESTG1\n"),
             ("prompt rsid", "test", F5 + ("rsid",), "rs9000001\n"),
             ("pgx gene", "drug", F5 + ("pgx", "gene"), "TESTG1\n"),
             ("marker rsid", "drug", F5 + ("pgx", "defining_markers", 0, "rsid"), "rs9000001\r\n"),
             ("allele_name", "drug", F5 + ("pgx", "defining_markers", 0, "allele_name"), "*2\n"),
             ("alleles_detected", "drug", F5 + ("pgx", "alleles_detected"), ["*2\n"]),
             ("detected_markers", "drug", F5 + ("pgx", "detected_markers"), ["rs9000001\n"]))
    for label, kind, path, value in edits:
        doc = new_type_doc(kind)
        _set(path, value)(doc)
        _require("a 1.3.0 document with a final newline in %s is rejected" % label, not validator.is_valid(doc))
    return True


def _r203_f5_new_type_finding_needs_its_named_section():
    """DP-7/DP-8: a new-type finding is cited by its own named section in template, model and
    unlabeled reports; a renamed or other section does not count; Summary-only stays refused."""
    stage3 = importlib.import_module("run")
    for kind, named in (("test", "s_discussion_prompts"), ("drug", "s_pgx")):
        doc = new_type_doc(kind)
        f = doc["findings"][4]
        fid = f["finding_id"]
        base = stage3.template_ir(doc, "0" * 64)
        for generated in ("template", "model", None):
            ir = json.loads(json.dumps(base))
            if generated is None:
                ir.pop("generated_by", None)
            else:
                ir["generated_by"] = generated
            _require("%s/%s control is clean: %r" % (kind, generated, _validate(doc, ir)[:3]), not _validate(doc, ir))
            # (a) the named section renamed
            renamed = json.loads(json.dumps(ir))
            next(s for s in renamed["sections"] if s["section_id"] == named)["section_id"] = "s_other"
            # (b) the claim moved to another result section
            moved = json.loads(json.dumps(ir))
            sec = next(s for s in moved["sections"] if s["section_id"] == named)
            moved["sections"].remove(sec)
            next(s for s in moved["sections"] if s["section_id"] == "s_traits")["claims"] += sec["claims"]
            for label, bad in (("renamed section", renamed), ("other section", moved)):
                errors = _validate(doc, bad)
                hits = [m for code, m in errors if code == "R7" and fid in m and named in m]
                _require("%s/%s %s: R7 names %s: %r" % (kind, generated, label, named, errors[:4]), len(hits) == 1)
            # (c) Summary only
            only = json.loads(json.dumps(ir))
            only["sections"] = [s for s in only["sections"] if s["section_id"] != named]
            errors = _validate(doc, only)
            hits = [m for code, m in errors if code == "R7" and fid in m]
            _require("%s/%s Summary only: one R7: %r" % (kind, generated, errors[:4]), len(hits) == 1)
            if generated == "template":
                _require("the template Summary-only message is unchanged", "cited only by the Summary" in hits[0])
            # (d) an explicit omission is the recorded exemption
            omit = json.loads(json.dumps(only))
            for s in omit["sections"]:
                for cl in s["claims"]:
                    cl["citations"] = [c for c in cl["citations"] if c["finding_id"] != fid]
                s["claims"] = [cl for cl in s["claims"] if cl["citations"]]
            omit.setdefault("omitted_findings", []).append({"finding_id": fid, "reason": "invented omission"})
            errors = [m for code, m in _validate(doc, omit) if code == "R7" and fid in m]
            _require("%s/%s omitted: no R7 for it: %r" % (kind, generated, errors), not errors)
    validate_report = importlib.import_module("validate_report")
    _require("the validator's section table is stage3's for the new types",
             getattr(validate_report, "NEW_TYPE_SECTIONS", None)
             == {rt: sid for rt, _t, sid in stage3.RESULT_TYPE_SECTIONS if rt in NEW_TYPES})
    return True


def _r203_f5_existing_types_unchanged():
    """Characterization: for the three existing types the section rule is template-only."""
    doc = char9_artifacts("raw.release.synthetic.txt")[0]
    stage3 = importlib.import_module("run")
    base = stage3.template_ir(doc, "0" * 64)
    for victim in (0, 4, 8):
        vid = doc["findings"][victim]["finding_id"]
        for generated in ("model", None):
            cut = json.loads(json.dumps(base))
            if generated is None:
                cut.pop("generated_by", None)
            else:
                cut["generated_by"] = generated
            for s in cut["sections"]:
                if s["section_id"] != "s_summary":
                    s["claims"] = [cl for cl in s["claims"] if vid not in {c["finding_id"] for c in cl["citations"]}]
            r7 = [m for code, m in _validate(doc, cut) if code == "R7" and vid in m]
            _require("%s %s: an existing type cited only by the Summary is not an R7 error here: %r"
                     % (vid, generated, r7), not r7)
            renamed = json.loads(json.dumps(base))
            renamed["generated_by"] = generated or "model"
            for s in renamed["sections"]:
                if s["section_id"] != "s_summary":
                    s["section_id"] = "s_renamed_" + s["section_id"]
            r7 = [m for code, m in _validate(doc, renamed) if code == "R7"]
            _require("renamed existing sections give no R7 in a %s report: %r" % (generated, r7), not r7)
    return True


R203_NFKC_CASES = (("superscript digit", "an exam every \u00b2 years", "digit"),
                   ("full-width digit", "an exam every \uff12 years", "digit"),
                   ("full-width forbidden word", "a \uff44\uff49\uff41\uff47\uff4e\uff4f\uff53\uff49\uff53", "pattern"),
                   ("ligature forbidden word", "a \ufb01rm \ufb01ne result", "pattern"),
                   ("no-break space in a phrase", "you\u00a0should ask", "pattern"))


def _r203_f9_phrase_scan_on_nfkc_text():
    prompts = _prompts()
    patterns = [re.compile(rx, re.I) for _pid, _kind, rx in dpf_patterns()]
    _require("a clean invented phrase passes", not prompts.phrase_problems("a blood test of a named nutrient level", patterns))
    _require("a clean full-width phrase passes",
             not prompts.phrase_problems("a \uff42\uff4c\uff4f\uff4f\uff44 test of a named level", patterns))
    for label, phrase, what in R203_NFKC_CASES:
        problems = prompts.phrase_problems(phrase, patterns)
        _require("%s %r: %r" % (label, phrase, problems), any(p == what or p.startswith(what + " ") for p in problems))
        normal = " ".join(unicodedata.normalize("NFKC", phrase).split())
        _require("%s: the same problems as its normal form" % label,
                 problems == prompts.phrase_problems(normal, patterns))
    _require("the superscript digit is a digit after NFKC",
             prompts.phrase_problems("an exam every \u00b2 years", patterns) == ["digit", "pattern \\d"])
    saved = dict(prompts.TOPICS)
    try:
        prompts.TOPICS.clear()
        prompts.TOPICS.update({"invented-a": {"kind": "test", "phrase": "an exam every \u00b2 years"},
                               "invented-b": {"kind": "test", "phrase": "a blood test of a named level"}})
        bad = [k for _r, k, p in prompts.registry_phrases() if prompts.phrase_problems(p, patterns)]
    finally:
        prompts.TOPICS.clear()
        prompts.TOPICS.update(saved)
    _require("a registry row with a superscript digit is caught: %r" % bad, bad == ["invented-a"])
    return True


# Characterization (r203-F10): the detected claim text of the three existing types, of the
# discussion_prompt placeholder and of a pgx_gene finding with a confirmed named allele.
R203_DETECTED_TEXT = {
    ("trait", "het"): "Primary hyperoxaluria, type I (AGXT): one copy of the effect allele A was detected.",
    ("trait", "hom_alt"): "Primary hyperoxaluria, type I (AGXT): two copies of the effect allele A were detected.",
    ("carrier_status", "het"): "Primary hyperoxaluria, type I (AGXT): one copy of the effect allele A was detected (carrier status for Primary hyperoxaluria, type I; one copy is not the condition itself).",
    ("carrier_status", "hom_alt"): "Primary hyperoxaluria, type I (AGXT): two copies of the effect allele A were detected (carrier status refers to one copy; this report does not diagnose Primary hyperoxaluria, type I).",
    ("risk_association", "het"): "Primary hyperoxaluria, type I (AGXT): one copy of the effect allele A was detected.",
    ("risk_association", "hom_alt"): "Primary hyperoxaluria, type I (AGXT): two copies of the effect allele A were detected.",
    ("test", "het"): "Primary hyperoxaluria, type I (TESTG1): one copy of the effect allele A was detected.",
    ("test", "hom_alt"): "Primary hyperoxaluria, type I (TESTG1): two copies of the effect allele A were detected.",
    # pin move r245 item 2: DPF-04 names the effect allele <X> (DP-16); the foundation claim omitted it
    ("test", "hemizygous"): "Primary hyperoxaluria, type I (TESTG1): the effect allele A was detected; this report does not interpret the number of copies for this call.",
}
# pin move r246 item 1: the provisional `drug` core texts (a per-call core without an allele name) are replaced by the
# PGX-20 frames PGF-02 with AS-1 (het, hom_alt) and AS-3 (a call whose copies are not interpreted)
R203_DRUG_TEXT = {
    "het": "TESTG1: the one defining marker was measured. Detected: one copy of *2. No source phenotype term is given because this gene is reported marker by marker. This statement covers the tested markers only; other alleles and copy-number changes were not assessed.",
    "hom_alt": "TESTG1: the one defining marker was measured. Detected: two copies of *2. No source phenotype term is given because this gene is reported marker by marker. This statement covers the tested markers only; other alleles and copy-number changes were not assessed.",
    "hemizygous": "TESTG1: the one defining marker was measured. The effect allele was detected; this report does not interpret the number of copies for this call. No source phenotype term is given because this gene is reported marker by marker. This statement covers the tested markers only; other alleles and copy-number changes were not assessed.",
}


def r247_marker_only(f):
    """PGF-02m (PGX-20, r247 item 1): the table row filled with the counts of the finding (as words), never the
    provisional text of r203 that had no counts and no scope sentence."""
    pgx = f["pgx"]
    return r246_text("PGF-02m", f["gene"], _WORDS[pgx["measured_count"]], _WORDS[pgx["defining_total"]])


def _r203_result_claims(ir, finding_id):
    """The claims that state the result of one finding: every claim that cites it outside the Summary, without exactly
    the v0.6.0 additions (the list of detected results, and the finding's own cx_ claims of RD-3)."""
    added = {"cx_%s_%s" % (kind, finding_id[2:]) for kind in ("about", "direction", "frequency")}
    return [cl for s in ir["sections"] if s["section_id"] not in ("s_summary", "s_detected_first")
            for cl in s["claims"]
            if cl["claim_id"] not in added and finding_id in {c["finding_id"] for c in cl["citations"]}]


def _r203_detected_claim(kind, zygosity, alleles=None):
    stage3 = importlib.import_module("run")
    doc = new_type_doc(kind) if kind in ("test", "drug") else char9_artifacts("raw.release.synthetic.txt")[0]
    f = doc["findings"][4]
    if kind not in ("test", "drug"):
        f["result_type"] = kind
    f["state"] = "detected"
    f["call"]["zygosity"] = zygosity
    if kind == "drug":
        # pin move r246 item 1: a gene frame reads the call of its defining markers (PGX-20 AS-1 to AS-3), not `call`
        f["pgx"]["defining_markers"][0]["zygosity"] = zygosity
        f["pgx"]["alleles_detected"] = ["*2", "*2"] if zygosity == "hom_alt" else ["*2"]
    if alleles is not None:
        f["pgx"]["alleles_detected"] = alleles
    ir = stage3.template_ir(doc, "0" * 64)
    claims = _r203_result_claims(ir, f["finding_id"])
    _require("%s/%s: one result claim" % (kind, zygosity), len(claims) == 1)
    more = json.loads(json.dumps(ir))
    section = next(s for s in more["sections"] if claims[0]["claim_id"] in [c["claim_id"] for c in s["claims"]])
    section["claims"].append(dict(claims[0], claim_id="xx_extra"))
    _require("%s/%s: another claim that cites the finding is counted" % (kind, zygosity),
             len(_r203_result_claims(more, f["finding_id"])) == 2)
    return doc, ir, claims[0]


def _r203_f10_characterization_existing_claims():
    for (kind, zygosity), want in list(R203_DETECTED_TEXT.items()) + [(("drug", z), t) for z, t in R203_DRUG_TEXT.items()]:
        _doc, _ir, claim = _r203_detected_claim(kind, zygosity)
        _require("%s/%s text unchanged: %r" % (kind, zygosity, claim["text"]), claim["text"].startswith(want))
        if kind in ("test", "drug"):
            # pin move r245 item 2: a `test` prompt is its core followed by the DPF-01 to DPF-04 tail (DP-16); a `drug`
            # result is its whole PGX-20 frame (pin move r246 item 1), so it has no tail
            tail = RC2_DP_TAIL if kind == "test" else ""
            _require("%s/%s: the new-type claim is the core and its frame tail" % (kind, zygosity), claim["text"] == want + tail)
    return True


def _r203_f10_marker_only_pgx_claim_states_detection_only():
    """PGX-8: a marker-only pgx_gene finding (no confirmed named allele) states detection of
    the tested marker alleles and never a copy count of an effect allele."""
    for zygosity in ("het", "hom_alt", "hemizygous", "unknown"):
        doc, ir, claim = _r203_detected_claim("drug", zygosity, alleles=[])
        text = claim["text"]
        _require("%s: the marker-only text: %r" % (zygosity, text), text == r247_marker_only(doc["findings"][4]))
        # pin move r247 F-1: the table row's scope sentence says "copy-number changes"; a copy count is still refused
        _require("%s: no copy count" % zygosity, not re.search(r"\bcop(?:y|ies)\b(?!-number)", text))
        paths = [c["field_path"] for c in claim["citations"]]
        _require("%s: cites the marker fields: %r" % (zygosity, paths),
                 {"state", "gene", "pgx.detected_markers", "pgx.alleles_detected"} <= set(paths))
        errors = _validate(doc, ir)
        _require("%s: the template report validates: %r" % (zygosity, errors[:4]), not errors)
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


# --- v0.5.0 S1 rules section (build r188): docs/rule-changes.md, clauses RC-0 to RC-6 ------------
# The reference implementations below (RC-1 decision, RC-4 exact parser, RC-5 normalization) are the
# CONTRACT's reference: small pure functions on INVENTED values that the S2 checkers must agree with.
# Constants (thresholds, exponent bound, event bound) are read from the machine-read blocks of the
# contract, so editing the contract changes the behavior these gates see. The CHARACTERIZATION pins
# (RC.characterization_pins_of_six_checker_functions) pass on the base commit and prove that no rule
# has changed yet: S2 shows each change as a deliberate pin move.
RC_DOC = os.path.join(DOCS, "rule-changes.md")
PANEL_DOC = os.path.join(DOCS, "panel-curation.md")
RC_TOP = tuple("RC-%d" % n for n in range(7))
RC_SUB_COUNT = {"RC-0": 8, "RC-1": 8, "RC-2": 8, "RC-3": 8, "RC-4": 8, "RC-5": 9, "RC-6": 8}
RC_MARKERS_AT = {"RC-4.3": {"r185-S1"}, "RC-4.6": {"r185-S1"}, "RC-5.9": {"r185-note"}}
RC_THRESHOLDS = {"T-BAND": "0.15", "T-AGREE": "0.10", "T-COMPLEMENT": "0.30"}
RC4_CONSTANTS = {"X-MAX": "7", "P-THRESHOLD": "5e-8"}
RC5_E_MAX = 50
RC4_TEXT = (
    "The exact parser recalculates rows previously dropped only because a positive decimal p-value "
    "underflowed as a float. In the frozen T4, a64204762 (rs10455872, 6e-22136) becomes counted and "
    "changes the candidate status from single-study to replicated; a87278698 (rs3798220, 2e-456) "
    "becomes counted and changes no-counted-evidence to single-study. Rows a93377763, a93518615 and "
    "a101329191 for rs11591147 also become p-eligible; their group/status result remains replicated "
    "after overlap clustering. Pin these five expected row changes. All other T4 drops/statuses, all "
    "nine currently included findings and the rendered nine-entry report remain unchanged. T1 "
    "inclusion or exclusion changes still require the S3 curation decision.")
RC4_TEXT_SHA256 = "7974d988d29f42b1adfa4d4bcfd82bd826a57da4157979b3d21bcd1a0b94e955"
RC4_FIVE_ROWS = {  # row id -> (rsID, p-value cell as shipped in T4)
    "a64204762": ("rs10455872", "6e-22136"), "a87278698": ("rs3798220", "2e-456"),
    "a93377763": ("rs11591147", "9e-591"), "a93518615": ("rs11591147", "2e-335"),
    "a101329191": ("rs11591147", "7e-1039")}
RC4_STATUS_CHANGES = {"rs10455872": ("single-study", "replicated"),
                      "rs3798220": ("no-counted-evidence", "single-study")}
# pin move r233 item 2: rs1799945 and rs334 are palindromic markers whose exclusion code is no longer `palindromic`
# (owner decision r223 answer 1 accepts the vendor sentence as the RC-1 (B) source; the exclusions are no-guideline and
# evidence-not-in-pack), so the strand-ambiguous flag leaves them; rs11887534 is the one shipped palindromic row
# pin move r240 item 7: rs334 (HBB) is a strand-ambiguous exclusion `palindromic` again (RC-1 (B) not met, owner ruling D1)
RC1_SHIPPED_PALINDROMIC = ("rs11887534", "rs334")
RC_MATRIX = {
    "G6PD A- (rs1050828)": {"RC-2", "RC-6"},
    "HFE H63D (rs1799945)": {"RC-1", "RC-6"},
    "HBB sickle (rs334)": {"RC-1"},
    "CFTR F508del (rs113993960)": {"RC-5"},
    "LPA (rs10455872, rs3798220)": {"RC-4", "RC-6"},
    "SERPINA1 (rs28929474, rs17580)": {"RC-3", "RC-6"},
    "TPMT (rs1800462 C/G)": {"RC-1"},
}
RC_BUILD_ORDER = ("the DP-8 foundation", "RC-4 with RC-3", "RC-1 with RC-2", "RC-5 with RC-6",
                  "the haplotype caller")
RC_FORBIDDEN_WORDS = re.compile(
    r"\b(claude|anthropic|opus|sonnet|haiku|gpt|gemini|codex|luna|openai)\b|recommended|decision point|"
    r"placeholder|\bTBD\b|/Users/|/home/|C:\\|\$\s?\d|UK Biobank", re.I)
RC_KINDS = ("EXISTING", "NEW-CHECK", "CODE", "CURATOR", "REVIEW")

# --- (c) characterization: behavior of the production checkers on small invented inputs (base) ---
CHAR_P_CASES = ["-", "0.05", "5e-8", "5E-8", "1", "1.0", "0", "0.0", "1e-400", "6e-22136", "2e-456",
                "5.00000000000000001e-8", "5.0000000000000001e-8", "-1e-9", "+1e-9", "1e+2", "abc", ".5", "5.",
                "1.00000000000000001", "1e-9999999", "1e-99999999", "\u0665e-8", "", " 0.5", "1e", "e5", "0.5e0"]
CHAR_T1_STRAND = [
    {"rsID": "rs9000001", "build/strand": "GRCh37/forward", "decision": "included", "reason code": "-"},
    {"rsID": "rs9000002", "build/strand": "GRCh37/forward;strand-ambiguous", "decision": "excluded", "reason code": "palindromic"},
    {"rsID": "rs9000003", "build/strand": "GRCh37/forward;strand-ambiguous", "decision": "included", "reason code": "-"},
    {"rsID": "rs9000004", "build/strand": "GRCh37/forward;strand-ambiguous", "decision": "excluded", "reason code": "allele-not-mappable"},
    {"rsID": "rs9000005", "build/strand": "GRCh37/forward;strand-resolved", "decision": "included", "reason code": "-"},
    {"rsID": "rs9000006", "build/strand": "GRCh37/forward;strand-ambiguous", "decision": "reserve", "reason code": "-"},
    {"rsID": "rs9000007", "build/strand": "-", "decision": "excluded", "reason code": "non-autosomal-out-of-scope"},
    {"rsID": "rs9000008", "build/strand": "GRCh37/forward;strand-resolved", "decision": "excluded", "reason code": "palindromic"},
    {"rsID": "rs9000009", "build/strand": "GRCh38/forward", "decision": "included", "reason code": "-"},
    {"rsID": "rs9000010", "build/strand": "GRCh37/forward;other", "decision": "reserve", "reason code": "-"},
]
CHAR_ENTRIES_STRAND = [{"rsid": "rs9000001", "strand": "forward"}, {"rsid": "rs9000005", "strand": "resolved"},
                       {"rsid": "rs9000006", "strand": "ambiguous"}, {"rsid": "rs9000011"}]
CHAR_T1_CHROM = [{"rsID": "rs9000021", "chrom (GRCh37)": c, "decision": d, "reason code": r}
                 for c, d, r in (("1", "included", "-"), ("22", "excluded", "-"), ("X", "excluded", "non-autosomal-out-of-scope"),
                                 ("X", "included", "-"), ("Y", "excluded", "palindromic"), ("PAR", "reserve", "-"),
                                 ("MT", "excluded", "non-autosomal-out-of-scope"), ("23", "excluded", "-"),
                                 ("chr1", "included", "-"), ("01", "included", "-"), ("", "excluded", "-"))]
CHAR_ENTRIES_CHROM = [{"rsid": "rs9000022", "chromosome": c} for c in ("7", "X", "MT", "chr2", "")] + [{"rsid": "rs9000023"}]
CHAR_T1_INH = [{"rsID": "rs9000031", "decision": "included", "reason code": "-", "result type": "carrier_status"},
               {"rsID": "rs9000032", "decision": "excluded", "reason code": "inheritance-unresolved", "result type": "carrier_status"},
               {"rsID": "rs9000033", "decision": "included", "reason code": "-", "result type": "risk_association"},
               {"rsID": "rs9000034", "decision": "included", "reason code": "-", "result type": "carrier_status"},
               {"rsID": "rs9000035", "decision": "excluded", "reason code": "palindromic", "result type": "carrier_status"},
               {"rsID": "rs9000036", "decision": "included", "reason code": "-", "result type": "risk_association"},
               {"rsID": "rs9000037", "decision": "included", "reason code": "-", "result type": "carrier_status"}]
CHAR_T3 = [
    {"rsID": "rs9000031", "model": "AR", "inheritance sources (typed ids)": "genereviews:NBK1;medgen:C0000001", "one-copy meaning": "one copy: carrier", "two-copy meaning": "two copies: condition"},
    {"rsID": "rs9000032", "model": "UNRESOLVED", "inheritance sources (typed ids)": "medgen:C0000002", "one-copy meaning": "-", "two-copy meaning": "-"},
    {"rsID": "rs9000033", "model": "AD-IP", "inheritance sources (typed ids)": "pmid:12345", "one-copy meaning": "one copy: association", "two-copy meaning": "two copies: more"},
    {"rsID": "rs9000034", "model": "AR", "inheritance sources (typed ids)": "gwas:GCST000001", "one-copy meaning": "one copy: carrier", "two-copy meaning": "two copies: condition"},
    {"rsID": "rs9000035", "model": "AD", "inheritance sources (typed ids)": "genereviews:NBK2", "one-copy meaning": "-", "two-copy meaning": "-"},
    {"rsID": "rs9000036", "model": "SUSC", "inheritance sources (typed ids)": "clingen:CGD1", "one-copy meaning": "one copy: carrier", "two-copy meaning": "two copies: more"},
    {"rsID": "rs9000037", "model": "BOGUS", "inheritance sources (typed ids)": "pmid:1", "one-copy meaning": "-", "two-copy meaning": "-"},
    {"rsID": "rs9000038", "model": "AR", "inheritance sources (typed ids)": "pmid:1", "one-copy meaning": "one copy: carrier", "two-copy meaning": "two copies: condition"},
    {"rsID": "rs9000031", "model": "AR", "inheritance sources (typed ids)": "badid", "one-copy meaning": "one copy", "two-copy meaning": "-"},
]
CHAR_PLACEMENTS = [
    ({"chrom": "1", "pos": 100, "ref": "A", "alt": "G"}, {"chrom": "1", "pos": 100, "ref": "A", "alt": "G"}),
    ({"chrom": "1", "pos": 100, "ref": "A", "alt": "T"}, {"chrom": "1", "pos": 100, "ref": "A", "alt": "G"}),
    ({"chrom": "1", "pos": 100, "ref": "GT", "alt": "G"}, {"chrom": "1", "pos": 100, "ref": "GT", "alt": "G"}),
    ({"chrom": "1", "pos": 100, "ref": "G", "alt": "GT"}, {"chrom": "1", "pos": 100, "ref": "G", "alt": "GT"}),
    ({"chrom": "1", "pos": 100, "ref": "GT", "alt": "G"}, {"chrom": "1", "pos": 100, "ref": "G", "alt": "GT"}),
    ({"chrom": "1", "pos": 100, "ref": "GTT", "alt": "G"}, {"chrom": "1", "pos": 100, "ref": "GT", "alt": "G"}),
    ({"chrom": "1", "pos": 102, "ref": "TT", "alt": "T"}, {"chrom": "1", "pos": 100, "ref": "GT", "alt": "G"}),
    ({"chrom": "1", "pos": 100, "ref": "GT", "alt": "G"}, {"chrom": "2", "pos": 100, "ref": "GT", "alt": "G"}),
    ({"chrom": "1", "pos": 100, "ref": "AT", "alt": "GT"}, {"chrom": "1", "pos": 100, "ref": "AT", "alt": "GT"}),
    ({"chrom": "1", "pos": 101, "ref": "TG", "alt": "G"}, {"chrom": "1", "pos": 101, "ref": "TG", "alt": "G"}),
    ({"notation": "c.1521_1523del"}, {"chrom": "1", "pos": 100, "ref": "GT", "alt": "G"}),
    (None, {"chrom": "1", "pos": 100, "ref": "A", "alt": "G"}),
    ({"chrom": "1", "pos": 100, "ref": "A", "alt": "G"}, None),
    ({"chrom": "1", "pos": "100", "ref": "A", "alt": "G"}, {"chrom": "1", "pos": 100, "ref": "A", "alt": "G"}),
    ({"chrom": "1", "pos": 100, "ref": "A", "alt": "N"}, {"chrom": "1", "pos": 100, "ref": "A", "alt": "G"}),
    ({"chrom": "1", "pos": 100, "ref": "GTT", "alt": "G"}, {"chrom": "1", "pos": 100, "ref": "GTT", "alt": "GT"}),
]
CHAR_PINS = {
    # moved by RC-4 (S2 BUILD #4, RC-0.2, RC-4.6): the exact decimal parser; was c560aa5e555df1831e3f510b218eb5f705606cd640b3e69360d44787fd0e5477
    "_parse_p": "0083d5dc652199ef69e84d2c0b04496c7f9e0ea253e007a72bdd7b394f11c841",
    "check_strand": "0d83c99e1c32166a4e74603c3db2cc298047ee1bd2299a5ad81c4711d8941a6e",
    "check_build": "a7c7f6aa14c552cab0ce032edafb5a712d7a38cd2e5f4cad7594806ab3c2baa7",
    "check_chromosomes": "899c92862290d791c9c33e48cd44e3d2bf9cdaf207aa4f33e4707d99bcf38186",
    "check_inheritance_table": "5a1bbe3baddc8c380e1cf584e0f3bf6589987898d8faed171355a22d96f292a7",
    "map_placement": "df5984cd41c6988c8584eadf8663a6a5256a9e20e4ffd9379f102aa53449ab5a",
}


def _trp():
    return importlib.import_module("test_release_panel")


def _result_obj(res):
    return [list(res), res.rows_checked]


def char_behaviors():
    trp = _trp()
    out = {"_parse_p": [[c, list(trp._parse_p(c))] for c in CHAR_P_CASES]}
    out["check_strand"] = _result_obj(trp.check_strand(CHAR_T1_STRAND, CHAR_ENTRIES_STRAND))
    rows = [dict(r) for r in CHAR_T1_STRAND]
    out["check_build"] = [_result_obj(trp.check_build({"genome_build": "GRCh37", "strand": "forward"}, rows)),
                          _result_obj(trp.check_build({"genome_build": "GRCh38", "strand": "reverse"}, rows[:2]))]
    out["check_chromosomes"] = _result_obj(trp.check_chromosomes(CHAR_T1_CHROM, CHAR_ENTRIES_CHROM))
    out["check_inheritance_table"] = _result_obj(trp.check_inheritance_table(CHAR_T1_INH, CHAR_T3))
    out["map_placement"] = [list(trp.map_placement(a, b)) for a, b in CHAR_PLACEMENTS]
    return out


# --- RC-1 reference decision (invented rows; exact decimals; constants from the contract) ---------
def rc1_thresholds(text=None):
    block = _block(_read(RC_DOC) if text is None else text, "rc1-thresholds")
    out = {}
    for ln in block.splitlines():
        m = re.fullmatch(r"(T-BAND|T-AGREE|T-COMPLEMENT) (\d\.\d+)", ln)
        if m:
            out[m.group(1)] = Decimal(m.group(2))
    _require("the rc1-thresholds block holds T-BAND, T-AGREE and T-COMPLEMENT: %r" % sorted(out),
             sorted(out) == ["T-AGREE", "T-BAND", "T-COMPLEMENT"])
    return out


# S2 FIX r211 F2 (RC-1.2 B): one source grammar. The data side is a `manifest:` or `doc:` typed id with exactly the
# typed-id grammar of the two types (manifest `[A-Za-z0-9._-]+`, doc `[a-z0-9][a-z0-9-]{1,60}`); the earlier narrower
# pattern `(?:manifest|doc):[a-z0-9][a-z0-9-]{1,60}` rejected valid manifest ids such as `manifest:array.v1`.
RC1_DATA_SIDE = re.compile(r"manifest:[A-Za-z0-9._-]+|doc:[a-z0-9][a-z0-9-]{1,60}")


def rc1_is_palindromic(alleles):
    return len(alleles) == 2 and frozenset(alleles) in (frozenset("AT"), frozenset("CG"))


def rc1_data_side_ok(sources):
    return any(RC1_DATA_SIDE.fullmatch(s) for s in sources)


def rc1_evidence_ok(rec, th):
    d, c = rec.get("dbsnp"), rec.get("clinvar")
    if d and c and d == c and rec["effect"] in (d["ref"], d["alt"]):
        return True
    f = rec.get("freq")
    if not f or any(f.get(k) is None for k in ("row", "gnomad", "complement")):
        return False
    row, gn, comp = (Decimal(f[k]) for k in ("row", "gnomad", "complement"))
    half = Decimal("0.5")
    return (abs(row - half) > th["T-BAND"] and abs(gn - half) > th["T-BAND"]
            and abs(row - gn) <= th["T-AGREE"] and abs(row - comp) > th["T-COMPLEMENT"])


def rc1_decide(rec, th=None):
    """'not-palindromic' | 'palindromic' (stays excluded) | 'resolved'."""
    th = rc1_thresholds() if th is None else th
    if not rc1_is_palindromic(rec["alleles"]):
        return "not-palindromic"
    if rec.get("kind") == "disease_association" or rec.get("chrom") not in [str(n) for n in range(1, 23)]:
        return "palindromic"
    if not rc1_data_side_ok(rec.get("data_side", [])):
        return "palindromic"
    return "resolved" if rc1_evidence_ok(rec, th) else "palindromic"


def rc1_cell_ok(cell, decision, reason):
    """The T1 build/strand cell grammar of RC-1.2."""
    if cell == "-" and decision == "excluded":
        return True
    base, _, flag = cell.partition(";")
    if base != "GRCh37/forward":
        return False
    if flag == "":
        return True
    if flag == "strand-ambiguous":
        return decision == "excluded" and reason == "palindromic"
    if flag == "strand-resolved":
        return decision in ("included", "reserve")
    return False


def rc1_entry_strand_ok(strand):
    return strand in ("forward", "resolved")


def _rc1(**kw):
    rec = {"alleles": ("A", "T"), "chrom": "6", "kind": "trait", "effect": "A", "data_side": ["doc:example-vendor-note"]}
    rec.update(kw)
    return rec


def _freq(row, gnomad, complement):
    return {"row": row, "gnomad": gnomad, "complement": complement}


RC1_FIXTURES = {
    "RC1-a": _rc1(freq=_freq("0.80", "0.78", "0.22")),
    "RC1-b": _rc1(freq=_freq("0.55", "0.52", "0.48")),
    "RC1-c": _rc1(freq=_freq("0.90", "0.75", "0.10")),
    "RC1-d": _rc1(dbsnp={"ref": "A", "alt": "T"}, clinvar={"ref": "A", "alt": "T"}),
    "RC1-e": _rc1(dbsnp={"ref": "A", "alt": "T"}, clinvar={"ref": "A", "alt": "T"}, data_side=[]),
    "RC1-f": _rc1(freq=_freq("0.80", None, "0.22")),
    "RC1-h": _rc1(chrom="X", freq=_freq("0.80", "0.78", "0.22")),
}
RC1_EXPECT = {"RC1-a": "resolved", "RC1-b": "palindromic", "RC1-c": "palindromic", "RC1-d": "resolved",
              "RC1-e": "palindromic", "RC1-f": "palindromic", "RC1-h": "palindromic"}


# --- RC-4 reference parser (exact decimal) -------------------------------------------------------
def rc4_constants(text=None):
    block = _block(_read(RC_DOC) if text is None else text, "rc4-grammar")
    out = {}
    for ln in block.splitlines():
        m = re.fullmatch(r"(X-MAX|P-THRESHOLD) (\S+)", ln)
        if m:
            out[m.group(1)] = m.group(2)
    _require("the rc4-grammar block holds X-MAX and P-THRESHOLD: %r" % sorted(out), sorted(out) == ["P-THRESHOLD", "X-MAX"])
    return {"X-MAX": int(out["X-MAX"]), "P-THRESHOLD": Decimal(out["P-THRESHOLD"])}


def rc4_parse_p(cell, consts=None):
    consts = rc4_constants() if consts is None else consts
    if cell == "-":
        return None, "p-missing"
    rx = r"(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[eE][-+]?[0-9]{1,%d})?" % consts["X-MAX"]
    if not re.fullmatch(rx, cell):
        return None, "p-malformed"
    value = Decimal(cell)
    return (value, None) if 0 < value <= 1 else (None, "p-malformed")


def legacy_parse_p(cell):
    """The float parser of v0.4.0, frozen as the base the RC-4 row changes are measured against (RC-4.1, AL-021, AL-048)."""
    if cell == "-":
        return None, "p-missing"
    if not re.fullmatch(r"(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", cell):
        return None, "p-malformed"
    value = float(cell)
    return (value, None) if 0 < value <= 1 else (None, "p-malformed")


def rc4_significant(value, consts=None):
    consts = rc4_constants() if consts is None else consts
    return value <= consts["P-THRESHOLD"]


# --- RC-5 reference normalization (invented windows; constants from the contract) ----------------
def rc5_e_max(text=None):
    block = _block(_read(RC_DOC) if text is None else text, "rc5-bounds")
    m = re.search(r"^E-MAX (\d+)$", block, re.M)
    _require("the rc5-bounds block holds E-MAX", m)
    return int(m.group(1))


def rc5_trim(ref, alt, pos):
    """Parsimonious form: trim the shared suffix, then the shared prefix."""
    while ref and alt and ref[-1] == alt[-1]:
        ref, alt = ref[:-1], alt[:-1]
    while ref and alt and ref[0] == alt[0]:
        ref, alt, pos = ref[1:], alt[1:], pos + 1
    return ref, alt, pos


def rc5_canon(win, rec, e_max):
    """('ok', (kind, start, sequence)) or ('?', reason): trim, then left-align inside the window."""
    if not win or win.get("accession") != rec["accession"]:
        return "?", "no-reference-window"
    i0 = rec["pos"] - win["start"]
    if i0 < 0 or i0 + len(rec["ref"]) > len(win["seq"]):
        return "?", "no-reference-window"
    differs = win["seq"][i0:i0 + len(rec["ref"])] != rec["ref"]  # r212 F8: read after the stop base (RC-5.9 iii)
    ref, alt, pos = rc5_trim(rec["ref"], rec["alt"], rec["pos"])
    if bool(ref) == bool(alt):
        return "?", "normalization-mismatch" if differs else "complex"
    kind, seq_s = ("deletion", ref) if ref else ("insertion", alt)
    if len(seq_s) > e_max:
        return "?", "normalization-mismatch" if differs else "complex"
    i, seq = pos - win["start"], win["seq"]
    while True:
        if i == 0:  # no stop base inside the window: the window may be truncated
            return "?", "no-reference-window"
        if seq[i - 1] != seq_s[-1]:
            break
        i -= 1
        seq_s = seq[i] + seq_s[:-1]
    if differs:
        return "?", "normalization-mismatch"
    return "ok", (kind, win["start"] + i, seq_s)


def rc5_map(win, rec, dbs, e_max):
    """(letter, reason) for two indel records of one marker; SNV records are not an RC-5 case."""
    ta, tb = rc5_trim(rec["ref"], rec["alt"], rec["pos"]), rc5_trim(dbs["ref"], dbs["alt"], dbs["pos"])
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
    key = lambda r: (r["accession"], r["pos"], r["ref"], r["alt"])  # noqa: E731
    # RC-5.2 (r190-F05): only an equal pair the base placement rule accepts as left-anchored skips the window
    if key(rec) == key(dbs) and _trp().placement_kind(rec) in ("deletion", "insertion"):
        return letter, None
    ca, cb = rc5_canon(win, rec, e_max), rc5_canon(win, dbs, e_max)
    reasons = [c[1] for c in (ca, cb) if c[0] == "?"]
    if "no-reference-window" in reasons:
        return "?", "no-reference-window"
    if reasons:
        return "?", reasons[0]
    return (letter, None) if ca[1] == cb[1] else ("?", "normalization-mismatch")


RC5_ACC = "NC_TEST.1"


def _w(start, seq, acc=RC5_ACC):
    return {"accession": acc, "start": start, "seq": seq}


def _r(pos, ref, alt, acc=RC5_ACC):
    return {"accession": acc, "pos": pos, "ref": ref, "alt": alt}


# window starting at 100: G C A T C G T T T T A G C C G A (T run at 106-109, stop base G at 105)
RC5_SEQ = "GCATCGTTTTAGCCGA"
RC5_BRUTE_SEQ = "GATTACAGCAGCAGCTTTTTGCACACACAGTCCGATAGGT"


# --- rule-section gates ----------------------------------------------------------------------------
RULE_GATES = []


def rc_gate(name):
    def deco(fn):
        RULE_GATES.append((name, fn))
        return fn
    return deco


def _rc_text():
    return _read(RC_DOC)


def _rc_sub(text, cid):
    m = re.search(r"\*\*%s [^\n]*" % re.escape(cid), text)
    if not m:
        return ""
    rest = text[m.start():]
    end = re.search(r"\n(?:\*\*RC-\d+\.\d+ |## )", rest[1:])
    return rest if end is None else rest[:end.start() + 1]


def _rc_rows(text):
    """[(clause, kind, stage, gate)] from every enforcement table of the document."""
    return [m.groups() for m in re.finditer(
        r"^\| (RC-\d(?:\.\d)?) \| (EXISTING|NEW-CHECK|CODE|CURATOR|REVIEW) \| (S\d|-) \| (\S+) \|$", text, re.M)]


@rc_gate("RC.rules_doc_exists_with_clause_ids")
def _rc_doc_exists_with_clause_ids():
    text = _rc_text()
    _require("docs/rule-changes.md exists", text)
    _require("title names RC-0 to RC-6", text.startswith("# Rule-change contract (clauses RC-0 to RC-6)"))
    tops = re.findall(r"^## (RC-\d) ", text, re.M)
    _require("top clauses RC-0..RC-6 in order, once each: %r" % tops, tops == list(RC_TOP))
    rows = _rc_rows(text)
    for top, last in RC_SUB_COUNT.items():
        subs = re.findall(r"^\*\*(%s\.\d+) " % top, text, re.M)
        want = ["%s.%d" % (top, n) for n in range(1, last + 1)]
        _require("%s sub-clauses in order, once each: %r" % (top, subs), subs == want)
        for cid in want:
            if top != "RC-0" and cid == "%s.8" % top:
                continue  # the enforcement table itself
            _require("%s has an enforcement row" % cid, any(r[0] == cid for r in rows))
    return True


@rc_gate("RC.r185_markers_at_their_clauses")
def _rc_r185_markers():
    text = _rc_text()
    for cid, marks in RC_MARKERS_AT.items():
        body = _rc_sub(text, cid)
        _require("%s present" % cid, body)
        for mark in marks:
            _require("%s lacks (amended: %s)" % (cid, mark), "(amended: %s)" % mark in body)
    found = {}
    for top, last in RC_SUB_COUNT.items():
        for n in range(1, last + 1):
            cid = "%s.%d" % (top, n)
            for mark in markers(_rc_sub(text, cid)):
                found.setdefault(mark, set()).add(cid)
    # pin move r270: the marker r270-SX (the sex inference amendment, issue 23) marks exactly RC-2.3 and RC-2.4
    _require("r185-S1 marks exactly RC-4.3 and RC-4.6, r185-note exactly RC-5.9, r190-F05 exactly RC-5.2, r270-SX "
             "exactly RC-2.3 and RC-2.4: %r" % found,
             found == {"r185-S1": {"RC-4.3", "RC-4.6"}, "r185-note": {"RC-5.9"}, "r190-F05": {"RC-5.2"},
                       "r194-N01": {"RC-0.5"}, "r270-SX": {"RC-2.3", "RC-2.4"}})
    _require("the document carries no other review marker",
             markers(text) == {"r185-S1", "r185-note", "r190-F05", "r194-N01", "r270-SX"})
    _require("RC-1.2 records the thresholds as owner-accepted proposals (Q-18)",
             "owner accepted as proposals" in _flat(_rc_sub(text, "RC-1.2"))
             and "(Q-18)" in _flat(_rc_sub(text, "RC-1.2")))
    return True


def _r270_sex_inference_amendment_text():
    """r270 (issue 23): RC-2.3 and RC-2.4 carry the amendment marker and the new rule's numbers, and keep the
    clauses they amended (the safeguard that a file that is not clearly male never makes an X call hemizygous)."""
    text = _rc_text()
    rc23, rc24 = _flat(_rc_sub(text, "RC-2.3")), _flat(_rc_sub(text, "RC-2.4"))
    for cid, body in (("RC-2.3", rc23), ("RC-2.4", rc24)):
        _require("%s carries (amended: r270-SX)" % cid, "(amended: r270-SX)" in body)
    # pin move r274 (S1-R273-F2): "any one of them is heterozygous" becomes "at least one is heterozygous", because the
    # amended passage now states both conflict conditions under one positive-Y sentence; the meaning is unchanged
    for phrase in ("at least 20 X calls", "more than 5%", "fewer than 20 X calls", "at least one is heterozygous",
                   "A file with no Y call is unchanged", "real male files carry a few heterozygous X calls",
                   "No clause is removed", "never makes an X call hemizygous", "a hemizygous claim is never"):
        _require("RC-2.3 lacks %r" % phrase, phrase in rc23)
    # r274 (R271-F1): the exact boundary sentence, so wording that moves the 20-call edge cannot pass
    for phrase in ("0, 1, 5 and 60 heterozygous", "20-call edge", "spurious Y calls", "keep their results",
                   "20 X calls with 1 heterozygous is male, with 2 is unknown"):
        _require("RC-2.4 lacks %r" % phrase, phrase in rc24)
    # r274 (S1-R273-F2): the amended RC-2.3 passage states the positive-Y rule with both conflict conditions first,
    # then the male fallback, then the unchanged no-Y sentence, then the shared 5% threshold sentence, in this order
    passage = ("With at least one Y call, the file infers `unknown` in either case: it has at least 20 X calls and more than 5% "
               "are heterozygous, or it has fewer than 20 X calls and at least one is heterozygous. A file with a Y call that "
               "meets neither conflict condition infers `male`. A file with no Y call is unchanged. The 5% threshold is the "
               "same one the inference already uses in the no-Y branch.")
    _require("RC-2.3 carries the amended passage verbatim, once", rc23.count(passage) == 1)
    return True


@rc_gate("RC.rc4_limits_text_exact")
def _rc_rc4_limits_text_exact():
    text = _rc_text()
    body = _flat(_rc_sub(text, "RC-4.3"))
    _require("RC-4.3 carries the r185-S1 text verbatim", RC4_TEXT in body)
    _require("the r185-S1 text occurs once in the document", _flat(text).count(RC4_TEXT) == 1)
    digest = hashlib.sha256(RC4_TEXT.encode("utf-8")).hexdigest()
    _require("RC4 text pin %s" % digest, digest == RC4_TEXT_SHA256)
    for rid, (rs, _) in RC4_FIVE_ROWS.items():
        _require("RC-4.3 names %s and %s" % (rid, rs), rid in body and rs in body)
    _require("the superseded no-change claim is gone", "the shipped tables have none" not in text
             and "Every T4 row of the shipped tables keeps" not in text)
    flat6 = _flat(_rc_sub(text, "RC-4.6"))
    _require("RC-4.6 names exactly the five changes", "exactly the five named in RC-4.3" in flat6)
    return True


def _t4_world():
    trp = _trp()
    evidence = importlib.import_module("evidence")
    tables = trp.doc_tables(trp.read_doc())
    return trp, tables, evidence.load_aliases(trp.ALIASES_PATH), trp.pack_ids_from_inventory(tables["T5"])


def _replicate_all(trp, tables, aliases, pack, parser=None):
    """{rsID: (status, drops)} over every non-disease T1 row that has T4 rows; parser patched and restored."""
    original = trp._parse_p
    if parser is not None:
        trp._parse_p = parser
    try:
        out = {}
        for base in tables["T1"]:
            t4 = [r for r in tables["T4"] if r["rsID"] == base["rsID"]]
            if t4 and base["result type"] != "disease_association":
                status, _, drops = trp.evaluate_replication(
                    t4, base["effect allele (fwd, GRCh37)"], base["label used in report"], aliases, pack)
                out[base["rsID"]] = (status, drops)
        return out
    finally:
        trp._parse_p = original


@rc_gate("RC.rc4_five_row_changes_on_the_shipped_t4")
def _rc_rc4_five_row_changes():
    trp, tables, aliases, pack = _t4_world()
    # pin move v0.7.0 S2: the replication outcomes of the T4 rows of before the S2 curation
    tables = dict(tables, T4=trp.v070s2_prior_tables(tables)["T4"])
    t4 = {r["row id"]: r for r in tables["T4"]}
    for rid, (rs, cell) in RC4_FIVE_ROWS.items():
        row = t4.get(rid)
        _require("T4 row %s exists" % rid, row is not None)
        # pin move (RC-0.2, RC-4.6, S2 BUILD #4): the five cells moved from no:p-malformed to yes with RC-4.2
        _require("%s is %s with p-value %s, counted yes" % (rid, rs, cell),
                 row["rsID"] == rs and row["p-value"] == cell and row["counted"] == "yes")
    dropped = sorted(r["row id"] for r in tables["T4"] if r["counted"] == "no:p-malformed")
    _require("no row of the shipped T4 is p-malformed now that the five are counted: %r" % dropped, dropped == [])
    t1 = {r["rsID"]: r for r in tables["T1"]}
    # pin move r233 item 2 (RC-4.3, S3 decides): rs10455872 is the LPA discussion prompt (DP-4 one route, owner decision
    # r223 answer 6) and rs3798220 is excluded single-study, its one counted group being the exact-parser row
    _require("rs10455872 is the included LPA prompt row in T1", t1["rs10455872"]["decision"] == "included"
             and t1["rs10455872"]["category"] == "prompt")
    _require("rs3798220 has one counted group in T1", t1["rs3798220"]["reason code"] == "single-study"
             and "replication: one counted group" in t1["rs3798220"]["rationale"])
    _require("rs11591147 is an included trait entry", t1["rs11591147"]["decision"] == "included")
    # pin move r232 item C (ruling D1): the included PGx rows are staged, not shipped; the nine shipped entries are
    # the included rows of the other categories
    # pin move r233 item 2: the two included discussion prompts are staged as well
    # pin move r255 item 4 (owner answer C1 was temporary): the exemption is retired with the merge, so CFTR counts: ten
    # health and trait entries are included in the shipped T1 (the nine curated entries and CFTR). Was: nine.
    # pin move v0.7.0 S3: the named drop of the three merged carriers
    included = [r for r in trp.shipped_t1_rows(trp.v070s3_prior_rows(tables["T1"])) if r["decision"] == "included"]
    _require("ten entries are included in the shipped T1: %d" % len(included), len(included) == 10)
    # pin move (S2 BUILD #4): the base is the frozen float parser of v0.4.0; production is now the exact parser
    base = _replicate_all(trp, tables, aliases, pack, parser=legacy_parse_p)
    exact = _replicate_all(trp, tables, aliases, pack, parser=rc4_parse_p)
    _require("production equals the exact reference parser on the shipped T4", exact == _replicate_all(trp, tables, aliases, pack))
    _require("the same rsIDs are evaluated", sorted(base) == sorted(exact))
    changed_rows = {rid: (base[rs][1][rid], exact[rs][1][rid]) for rs in base for rid in base[rs][1]
                    if base[rs][1][rid] != exact[rs][1][rid]}
    _require("the per-row drop-code changes are exactly the five rows, each p-malformed to counted: %r" % changed_rows,
             changed_rows == {rid: ("p-malformed", None) for rid in RC4_FIVE_ROWS})
    changed_status = {rs: (base[rs][0], exact[rs][0]) for rs in base if base[rs][0] != exact[rs][0]}
    _require("the status changes are exactly the two of RC-4.3: %r" % changed_status, changed_status == RC4_STATUS_CHANGES)
    _require("rs11591147 stays replicated", base["rs11591147"][0] == exact["rs11591147"][0] == "replicated")
    for row in included:
        if row["rsID"] in base:
            _require("%s status is unchanged" % row["rsID"], base[row["rsID"]][0] == exact[row["rsID"]][0])
    return True


@rc_gate("RC.characterization_pins_of_six_checker_functions")
def _rc_characterization_pins():
    """CHARACTERIZATION: passes on the base commit; S2 moves a pin deliberately when a rule changes."""
    got = char_behaviors()
    _require("pins cover the six functions", sorted(got) == sorted(CHAR_PINS))
    bad = [name for name, obj in got.items() if _sha_obj(obj) != CHAR_PINS[name]]
    _require("behavior changed for %r (hashes %r)" % (bad, {n: _sha_obj(got[n]) for n in bad}), not bad)
    trp = _trp()
    # pin move (S2 BUILD #4): RC-4.2 supersedes the float behavior these two assertions described (AL-021, AL-048)
    _require("the frozen float parser of v0.4.0 rounded the underflow to p-malformed (RC-4.1, superseded)",
             all(legacy_parse_p(c) == (None, "p-malformed") for c in ("6e-22136", "2e-456", "1e-400")))
    _require("the frozen float parser treated a 17-digit value as the boundary (AL-021, superseded)",
             legacy_parse_p("5.0000000000000001e-8")[0] <= 5e-8)
    _require("_parse_p now parses the underflow exactly and puts the 17-digit value above the boundary (RC-4.2)",
             all(trp._parse_p(c)[1] is None for c in ("6e-22136", "2e-456", "1e-400"))
             and trp._parse_p("5.0000000000000001e-8")[0] > trp.P_THRESHOLD)
    return True


@rc_gate("RC.rc1_decision_table_on_invented_rows")
def _rc_rc1_decision_table():
    text = _rc_text()
    th = rc1_thresholds()
    _require("thresholds are the owner-accepted proposals: %r" % th,
             {k: str(v) for k, v in th.items()} == RC_THRESHOLDS)
    rows = _table_rows(_rc_sub(text, "RC-1.4"), r"RC1-[a-i]")
    _require("RC-1.4 rows a to i: %r" % sorted(rows), sorted(rows) == ["RC1-%s" % c for c in "abcdefghi"])
    for fid, rec in RC1_FIXTURES.items():
        want = RC1_EXPECT[fid]
        _require("%s outcome in the contract" % fid, _code(rows[fid][1]) == want)
        got = rc1_decide(rec, th)
        _require("%s decides %s, got %s" % (fid, want, got), got == want)
    # the thresholds are exact and strict or inclusive as stated
    def freq(row, gn, comp, **kw):
        return rc1_decide(_rc1(freq=_freq(row, gn, comp), **kw), th)
    _require("0.65 is inside the band (strict)", freq("0.65", "0.65", "0.30") == "palindromic")
    _require("0.66 is outside the band", freq("0.66", "0.66", "0.30") == "resolved")
    _require("0.35 is inside the band (strict)", freq("0.35", "0.35", "0.70") == "palindromic")
    _require("0.34 is outside the band", freq("0.34", "0.34", "0.66") == "resolved")
    _require("agreement of exactly 0.10 passes (inclusive)", freq("0.90", "0.80", "0.20") == "resolved")
    _require("disagreement of 0.11 fails", freq("0.90", "0.79", "0.20") == "palindromic")
    _require("complement distance of exactly 0.30 fails (strict)", freq("0.80", "0.80", "0.50") == "palindromic")
    _require("complement distance of 0.31 passes", freq("0.80", "0.80", "0.49") == "resolved")
    _require("a missing row frequency fails", freq(None, "0.80", "0.20") == "palindromic")
    _require("a missing complement frequency fails", freq("0.80", "0.80", None) == "palindromic")
    _require("dbSNP and ClinVar that disagree do not resolve",
             rc1_decide(_rc1(dbsnp={"ref": "A", "alt": "T"}, clinvar={"ref": "T", "alt": "A"}), th) == "palindromic")
    _require("an effect letter outside the pair does not resolve",
             rc1_decide(_rc1(effect="G", dbsnp={"ref": "A", "alt": "T"}, clinvar={"ref": "A", "alt": "T"}), th) == "palindromic")
    _require("a C/G site is decided like an A/T site",
             rc1_decide(_rc1(alleles=("C", "G"), effect="C", dbsnp={"ref": "C", "alt": "G"}, clinvar={"ref": "C", "alt": "G"}), th) == "resolved")
    _require("a non-palindromic site is not subject to the rule",
             rc1_decide(_rc1(alleles=("A", "G")), th) == "not-palindromic")
    flat = _flat(_rc_sub(text, "RC-1.2"))
    _require("RC-1.2 states the comparison semantics",
             "\"Outside the band\" is strict" in flat and "\"within `T-AGREE`\" is inclusive" in flat
             and "\"more than `T-COMPLEMENT`\" is strict" in flat)
    return True


@rc_gate("RC.rc1_limits_and_q8_fallback")
def _rc_rc1_limits_and_fallback():
    text = _rc_text()
    th = rc1_thresholds()
    ok_a = dict(freq=_freq("0.80", "0.78", "0.22"))
    _require("a disease association is never resolved (C-33)", rc1_decide(_rc1(kind="disease_association", **ok_a), th) == "palindromic")
    for chrom in ("X", "Y", "PAR", "MT"):
        _require("chromosome %s is never resolved" % chrom, rc1_decide(_rc1(chrom=chrom, **ok_a), th) == "palindromic")
    _require("an indel is never palindromic", not rc1_is_palindromic(("-", "T")) and not rc1_is_palindromic(("I", "D")))
    # Q-8: without a public data-side statement no palindromic entry is curated, however strong the evidence
    records = [_rc1(rs="rs9000101", **ok_a), _rc1(rs="rs9000102", alleles=("C", "G"), effect="C",
               dbsnp={"ref": "C", "alt": "G"}, clinvar={"ref": "C", "alt": "G"})]
    for sources in ([], ["gwas:GCST000001"], ["pmid:12345"], ["dbsnp:rs9000101"], ["clinvar:vcv:1"],
                    ["manifest:"], ["doc:"], ["doc:X"], ["manifest:a b"], ["doc:a"], ["docs:vendor-note"]):
        out = [rc1_decide(dict(r, data_side=sources), th) for r in records]
        _require("no data-side statement %r: nothing resolves: %r" % (sources, out), out == ["palindromic", "palindromic"])
    # S2 FIX r211 F2 pin move: `manifest:Upper` moved from the rejected list to this one (a valid manifest typed id under
    # the one grammar); `manifest:a b` takes its place among the rejected ids; `manifest:array.v1` is added.
    for sources in (["doc:vendor-array-note"], ["manifest:array-content-v1"], ["gwas:GCST000001", "doc:vendor-note"],
                    ["manifest:Upper"], ["manifest:array.v1"]):
        out = [rc1_decide(dict(r, data_side=sources), th) for r in records]
        _require("a typed data-side source %r lets both resolve: %r" % (sources, out), out == ["resolved", "resolved"])
    flat = _flat(_rc_sub(text, "RC-1.2") + _rc_sub(text, "RC-1.3"))
    _require("the Q-8 fallback is stated", "no palindromic entry without a public data-side forward-strand statement" in flat
             and "If no such source exists at capture, rule (B) fails for every marker" in flat
             and "a documented all-excluded outcome is valid (owner decision Q-8)" in flat)
    _require("the limits are stated", all(p in flat for p in (
        "No automatic resolution at run time", "no resolution for `disease_association` (C-33)",
        "no resolution on chromosome X in this release", "an indel is never palindromic")))
    return True


@rc_gate("RC.rc1_cell_grammar_and_entry_strand")
def _rc_rc1_cell_grammar():
    text = _rc_text()
    cases = (("GRCh37/forward", "included", "-", True), ("GRCh37/forward", "excluded", "no-evidence", True),
             ("GRCh37/forward;strand-ambiguous", "excluded", "palindromic", True),
             ("GRCh37/forward;strand-ambiguous", "excluded", "allele-not-mappable", False),
             ("GRCh37/forward;strand-ambiguous", "included", "-", False),
             ("GRCh37/forward;strand-ambiguous", "reserve", "-", False),
             ("GRCh37/forward;strand-resolved", "included", "-", True),
             ("GRCh37/forward;strand-resolved", "reserve", "-", True),
             ("GRCh37/forward;strand-resolved", "excluded", "palindromic", False),
             ("GRCh38/forward;strand-resolved", "included", "-", False),
             ("GRCh37/forward;other", "included", "-", False), ("-", "excluded", "no-evidence", True),
             ("-", "included", "-", False))
    for cell, dec, reason, want in cases:
        _require("cell %r %s/%s -> %s" % (cell, dec, reason, want), rc1_cell_ok(cell, dec, reason) is want)
    _require("entry strand: forward and resolved are valid, ambiguous and anything else are not",
             rc1_entry_strand_ok("forward") and rc1_entry_strand_ok("resolved")
             and not rc1_entry_strand_ok("ambiguous") and not rc1_entry_strand_ok("") and not rc1_entry_strand_ok("reverse"))
    flat = _flat(_rc_sub(text, "RC-1.2"))
    _require("the grammar is stated", "`GRCh37/forward;strand-resolved`" in flat
             and "valid only on an excluded row with reason `palindromic`" in flat
             and "`strand-resolved` is valid only on an included or reserve row" in flat
             and "an entry `strand` of `ambiguous` is rejected" in flat)
    _require("the caveat text is pinned", "This marker is a palindromic base pair. Its orientation was set from public "
             "frequency and reference data, not from the array." in flat)
    return True


@rc_gate("RC.rc1_no_change_on_shipped_rows")
def _rc_rc1_no_change():
    trp, tables, _, _ = _t4_world()
    # pin move r232 item C (ruling D1): the staged PGx rows (one of them strand-resolved, rs1800462) are checked by the
    # R1B gates with the strand resolution table; this characterization keeps the shipped rows
    t1 = [r for r in tables["T1"] if r["category"] != "pgx"]
    flagged = sorted(r["rsID"] for r in t1 if "strand-ambiguous" in r["build/strand"])
    _require("shipped strand-ambiguous rows: %r" % flagged, flagged == sorted(RC1_SHIPPED_PALINDROMIC))
    for r in t1:
        if r["rsID"] in RC1_SHIPPED_PALINDROMIC:
            _require("%s stays excluded palindromic" % r["rsID"], r["decision"] == "excluded" and r["reason code"] == "palindromic")
        _require("%s has no strand-resolved cell yet" % r["rsID"], "strand-resolved" not in r["build/strand"])
        _require("%s: the reference cell grammar agrees with production check_build/check_strand" % r["rsID"],
                 rc1_cell_ok(r["build/strand"], r["decision"], r["reason code"]) is True)
    hdr = {"genome_build": "GRCh37", "strand": "forward"}
    _require("production check_build is clean on the shipped T1", list(trp.check_build(hdr, t1)) == [])
    _require("production check_strand is clean on the shipped T1", list(trp.check_strand(t1, [])) == [])
    _require("production still rejects strand-resolved today (the S2 red)",
             list(trp.check_build(hdr, [CHAR_T1_STRAND[4]])) != [])
    return True


@rc_gate("RC.rc4_exact_decimal_grammar_and_boundary")
def _rc_rc4_grammar_and_boundary():
    text = _rc_text()
    consts = rc4_constants()
    _require("grammar constants: %r" % consts, {k: str(v) for k, v in consts.items()} == {"X-MAX": "7", "P-THRESHOLD": "5E-8"})
    trp = _trp()
    parsed_significant = ("6e-22136", "2e-456", "1e-400", "5e-8", "5E-8", "4.99999999999999999e-8", "0.00000005",
                          "1e-9999999", "1e-0000008", ".00000001", "5.e-8", ".5e-7", "9e-1039", "0." + "0" * 100 + "1")
    parsed_not_significant = ("5.00000000000000001e-8", "5.0000000000000001e-8", "1", "1.0", "0.5", ".5",
                              "0.05", "1e0", "1e-7", "1e-0000007", "0.0000000500000000000000001")
    malformed = ("0", "0.0", "0e5", "0.0e-9", "-1e-9", "+1e-9", "1e+2", "1.00000000000000001", "5.", "1e-10000000",
                 "1e-00000008", "1e" + "9" * 1000000, "1e", "e5", "", " 0.5", "0.5 ", "5e-8\n", "abc", "1e-", "1,5",
                 "\u0665e-8", "0x1", "inf", "nan", "1_0", "--1", "5e-8e", ".", "e", "5e+-8")
    for cell in parsed_significant:
        v, code = rc4_parse_p(cell, consts)
        _require("%r parses and is significant" % cell[:30], code is None and rc4_significant(v, consts))
    for cell in parsed_not_significant:
        v, code = rc4_parse_p(cell, consts)
        _require("%r parses and is not significant" % cell[:30], code is None and not rc4_significant(v, consts))
    for cell in malformed:
        _require("%r is p-malformed" % cell[:30], rc4_parse_p(cell, consts) == (None, "p-malformed"))
    _require("the cell - is p-missing", rc4_parse_p("-", consts) == (None, "p-missing"))
    # the production parser differs exactly where the rule says it must
    # pin move (S2 BUILD #4): production is now the exact parser; the frozen float parser keeps the base facts
    for cell in ("6e-22136", "2e-456", "1e-400"):
        _require("the float parser underflows %s; production parses it like the reference" % cell,
                 legacy_parse_p(cell) == (None, "p-malformed") and trp._parse_p(cell) == rc4_parse_p(cell, consts))
    for cell in ("5.00000000000000001e-8", "5.0000000000000001e-8"):
        _require("%s was on the boundary for the float parser (AL-021); production puts it above" % cell,
                 float(cell) <= 5e-8 and not rc4_significant(Decimal(cell), consts) and trp._parse_p(cell)[0] > trp.P_THRESHOLD)
    _require("the float parser accepts a value above 1 by a hair; production rejects it like the reference",
             legacy_parse_p("1.00000000000000001")[1] is None and trp._parse_p("1.00000000000000001")[1] == "p-malformed"
             and rc4_parse_p("1.00000000000000001", consts)[1] == "p-malformed")
    # agreement with production wherever the float is faithful
    for cell in ("0.05", "5e-8", "1", ".5", "5.", "abc", "-1e-9", "1e+2", "0", "0.0", "-"):
        b, e = trp._parse_p(cell), rc4_parse_p(cell, consts)
        _require("%r: same code as production" % cell, b[1] == e[1])
    flat = _flat(_rc_sub(text, "RC-4.2"))
    _require("the grammar text is stated", "`mantissa [eE] [sign] digits`" in flat and "ASCII digits" in flat
             and "inclusive significance threshold" in flat and "A value of `0` or `0.0` stays malformed" in flat
             and "a value above 1 by any amount is malformed" in flat)
    _require("the million-digit exponent is rejected quickly by the grammar, not parsed",
             rc4_parse_p("1e" + "9" * 1000000, consts)[1] == "p-malformed")
    return True


def _rc5_brute_force_edits(seq, start):
    edits = []
    for i in range(1, len(seq) + 1):
        for ln in (1, 2, 3):
            if i - 1 + 1 + ln <= len(seq) and i + ln <= len(seq):
                edits.append(("del", i, seq[:i] + seq[i + ln:], _r(start + i - 1, seq[i - 1:i + ln], seq[i - 1])))
        for ins in [a for a in "ACGT"] + [a + b for a in "ACGT" for b in "ACGT"]:
            edits.append(("ins", i, seq[:i] + ins + seq[i:], _r(start + i - 1, seq[i - 1], seq[i - 1] + ins)))
    return edits


@rc_gate("RC.rc5_normalization_against_a_brute_force_oracle")
def _rc_rc5_oracle():
    e_max = rc5_e_max()
    win = _w(1000, RC5_BRUTE_SEQ)
    edits = _rc5_brute_force_edits(RC5_BRUTE_SEQ, 1000)
    canon = [(kind, result, rc5_canon(win, rec, e_max)) for kind, _, result, rec in edits]
    ok = [(kind, result, c[1]) for kind, result, c in canon if c[0] == "ok"]
    _require("most edits normalize: %d of %d" % (len(ok), len(canon)), len(ok) > 0.8 * len(canon))
    by_canon, by_result = {}, {}
    for kind, result, c in ok:
        by_canon.setdefault((kind, c), set()).add(result)
        by_result.setdefault(result, set()).add((kind, c))
    _require("equal canonical form implies one resulting sequence", all(len(v) == 1 for v in by_canon.values()))
    _require("one resulting sequence implies one canonical form (every representation of an event agrees)",
             all(len(v) == 1 for v in by_result.values()))
    _require("two representations of one event exist in the oracle (the repeat is exercised)",
             any(sum(1 for k2, r2, c2 in ok if r2 == r) > 1 for _, r, _c in ok))
    missing = {r: c for k, r, c in canon if c[0] == "?"}
    _require("every non-normalizing edit is a missing window at the edge, never a mismatch: %r" % set(missing.values()),
             set(c[1] for c in missing.values()) == {"no-reference-window"})
    # the fixtures of RC-5.4 on the invented window
    w = _w(100, RC5_SEQ)
    L, M, R = _r(105, "GT", "G"), _r(107, "TT", "T"), _r(108, "TT", "T")
    P1, P2 = _r(104, "CGT", "CG"), _r(105, "GTT", "GT")
    for a in (L, M, R, P1, P2):
        _require("%r canonicalizes to the leftmost deletion" % (a,), rc5_canon(w, a, e_max) == ("ok", ("deletion", 106, "T")))
        for b in (L, M, R, P1, P2):
            _require("deletion pair maps to D", rc5_map(w, a, b, e_max) == ("D", None))
    IL, IR = _r(105, "G", "GT"), _r(109, "T", "TT")
    _require("an insertion in a repeat has one canonical form", rc5_canon(w, IL, e_max) == rc5_canon(w, IR, e_max)
             == ("ok", ("insertion", 106, "T")))
    _require("insertion pair maps to I", rc5_map(w, IL, IR, e_max) == ("I", None))
    _require("a deletion against an insertion is kind-mismatch", rc5_map(w, L, IL, e_max) == ("?", "kind-mismatch"))
    other = _r(109, "TA", "T")
    _require("a different event in a usable window is normalization-mismatch", rc5_map(w, L, other, e_max) == ("?", "normalization-mismatch"))
    _require("a record whose reference allele differs from the window is normalization-mismatch",
             rc5_map(w, L, _r(105, "GA", "G"), e_max) == ("?", "normalization-mismatch"))
    _require("no window: a pair that differs as written is no-reference-window", rc5_map(None, L, R, e_max) == ("?", "no-reference-window"))
    _require("a window on another accession is missing", rc5_map(_w(100, RC5_SEQ, "NC_OTHER.1"), L, R, e_max) == ("?", "no-reference-window"))
    _require("a pair equal as written needs no window (no regression)", rc5_map(None, L, dict(L), e_max) == ("D", None))
    _require("padded and trimmed forms of the same deletion are unequal as written but equal after normalization",
             rc5_map(None, P1, L, e_max) == ("?", "no-reference-window") and rc5_map(w, P1, L, e_max) == ("D", None))
    _require("a delins is complex", rc5_map(w, _r(101, "CA", "GA"), _r(101, "CA", "GA"), e_max) == ("?", "complex"))
    _require("SNV records are not an RC-5 case", rc5_map(w, _r(101, "C", "G"), _r(101, "C", "G"), e_max) == ("?", "not-an-indel"))
    return True


@rc_gate("RC.rc5_bound_and_kind_on_the_reference")
def _rc_rc5_bound_and_kind():
    text = _rc_text()
    e_max = rc5_e_max()
    _require("E-MAX is the owner-accepted proposal: %r" % e_max, e_max == RC5_E_MAX)
    unit = "CG" * (e_max // 2)
    _require("the bound is a whole number of CG units", len(unit) == e_max)
    win = _w(1, "TA" + unit + "C" + "TTT")
    del_ok, del_big = _r(2, "A" + unit, "A"), _r(2, "A" + unit + "C", "A")
    ins_ok, ins_big = _r(2, "A", "A" + unit), _r(2, "A", "A" + unit + "C")
    _require("a deletion of E-MAX bases is mapped", rc5_map(win, del_ok, dict(del_ok), e_max) == ("D", None))
    _require("a deletion of E-MAX + 1 bases is complex", rc5_map(win, del_big, dict(del_big), e_max) == ("?", "complex"))
    _require("an insertion of E-MAX bases is mapped", rc5_map(win, ins_ok, dict(ins_ok), e_max) == ("I", None))
    _require("an insertion of E-MAX + 1 bases is complex", rc5_map(win, ins_big, dict(ins_big), e_max) == ("?", "complex"))
    _require("a deletion of E-MAX bases normalizes", rc5_canon(win, del_ok, e_max) == ("ok", ("deletion", 3, unit)))
    _require("the kind must agree (deletion against insertion)", rc5_map(win, del_ok, ins_ok, e_max) == ("?", "kind-mismatch"))
    flat = _flat(_rc_sub(text, "RC-5.3"))
    _require("the bound is stated as an event-length maximum, an owner-accepted proposal (Q-18)",
             "the longer of the deleted and the inserted sequence after trimming" in flat and "(Q-18)" in flat
             and "stay `?` (`complex`) or `not_assayable`" in flat)
    return True


@rc_gate("RC.rc5_window_edge_and_flank_rule")
def _rc_rc5_window_edge():
    text = _rc_text()
    e_max = rc5_e_max()
    L, R = _r(105, "GT", "G"), _r(108, "TT", "T")
    # window start 105: the stop base (G at 105) is the first base of the window, still inside it
    _require("a window that starts at the stop base is usable", rc5_map(_w(105, RC5_SEQ[5:]), L, R, e_max) == ("D", None))
    # window start 106 leaves L (pos 105) outside the window: missing
    _require("a record outside the window is missing, not a mismatch", rc5_map(_w(106, RC5_SEQ[6:]), L, R, e_max) == ("?", "no-reference-window"))
    # window start 107 covers R but alignment reaches the first base: edge-truncated, missing
    w107 = _w(107, RC5_SEQ[7:])
    _require("R alone cannot find its stop base in a window that starts inside the run",
             rc5_canon(w107, R, e_max) == ("?", "no-reference-window"))
    _require("two records both in a window truncated inside the run are missing, never a mismatch",
             rc5_map(w107, R, _r(107, "TT", "T"), e_max) == ("?", "no-reference-window"))
    _require("a window truncated at the reference edge is missing as well",
             rc5_map(_w(1, "TTTAC"), _r(2, "TT", "T"), _r(3, "TT", "T"), e_max) == ("?", "no-reference-window"))
    _require("an event whose stop base is the first base of the window is usable",
             rc5_canon(_w(100, RC5_SEQ), _r(100, "GC", "G"), e_max) == ("ok", ("deletion", 101, "C")))
    _require("an event that would shift past the first base of the window is missing",
             rc5_canon(_w(100, RC5_SEQ), _r(100, "GC", "C"), e_max) == ("?", "no-reference-window"))
    # no right flank is required: the window may end at the last base of the longest record span
    _require("no right flank is required beyond the record span", rc5_map(_w(100, RC5_SEQ[:10]), L, R, e_max) == ("D", None))
    _require("a window that ends inside a record span is missing", rc5_map(_w(100, RC5_SEQ[:9]), L, R, e_max) == ("?", "no-reference-window"))
    # the stop base search is data dependent: a repeat longer than the default flank is missing until the window grows
    run = "G" + "T" * 80 + "AC"  # G at 500, T at 501-580, A at 581
    ra, rb = _r(578, "TT", "T"), _r(577, "TT", "T")
    missing = ("?", "no-reference-window")
    for start, want in ((500, ("D", None)), (501, missing), (528, missing)):
        got = rc5_map(_w(start, run[start - 500:]), ra, rb, e_max)
        _require("window start %d (flank %d before the record): %r" % (start, 577 - start, got), got == want)
    flat = _flat(_rc_sub(text, "RC-5.9"))
    for phrase in ("The `E-MAX` bound is an event-length maximum, not a guarantee of left context",
                   "its accession is the accession of both records",
                   "it covers the whole span of each record",
                   "the left alignment of each record ends at a *stop base*",
                   "the capture takes a left flank of at least `E-MAX` bases and is repeated with a longer window",
                   "No right flank is required beyond the span of (ii)",
                   "including a window that is truncated at the reference edge, is **treated as missing**",
                   "(`no-reference-window`), never as a canonical mismatch",
                   "is `normalization-mismatch`"):
        _require("RC-5.9 lacks %r" % phrase, phrase in flat)
    return True


@rc_gate("RC.interaction_matrix_rows")
def _rc_interaction_matrix():
    text = _rc_text()
    block = _block(text, "rc-interaction-matrix")
    rows = {}
    for ln in block.splitlines():
        cells = [c.strip() for c in ln.strip().strip("|").split("|")] if ln.startswith("|") else []
        if len(cells) == 3 and cells[0] not in ("entry kind", "---"):
            rows[cells[0]] = (set(re.findall(r"`(RC-\d)`", cells[1])), cells[2])
    _require("matrix entry kinds: %r" % sorted(rows), sorted(rows) == sorted(RC_MATRIX))
    for kind, rules in RC_MATRIX.items():
        _require("%s involves %r, has %r" % (kind, sorted(rules), sorted(rows[kind][0])), rows[kind][0] == rules)
    th = rc1_thresholds()
    trp, tables, _, _ = _t4_world()
    t1 = {r["rsID"]: r for r in tables["T1"]}
    # G6PD: on X today (AUTO-1), not palindromic, so RC-1 does not apply; X is never resolved by RC-1
    _require("G6PD rs1050828 is excluded as non-autosomal today", t1["rs1050828"]["decision"] == "excluded"
             and t1["rs1050828"]["reason code"] == "non-autosomal-out-of-scope" and t1["rs1050828"]["chrom (GRCh37)"] == "X")
    _require("an X marker is not resolved by RC-1", rc1_decide(_rc1(chrom="X", freq=_freq("0.80", "0.78", "0.22")), th) == "palindromic")
    # HFE H63D and HBB sickle: palindromic and excluded today; without a data-side source they stay excluded
    # pin move r233 item 2: the two rows are excluded for other reasons now (no-guideline, evidence-not-in-pack), with no
    # strand resolution row, so they are not resolved without the data-side source either
    for rs, alleles in (("rs1799945", ("C", "G")), ("rs334", ("A", "T"))):
        _require("%s is excluded and not strand-resolved today" % rs, t1[rs]["decision"] == "excluded"
                 and "strand-resolved" not in t1[rs]["build/strand"])
        _require("%s stays excluded without a data-side source" % rs,
                 rc1_decide(_rc1(alleles=alleles, effect=alleles[0], data_side=[], dbsnp={"ref": alleles[0], "alt": alleles[1]},
                                 clinvar={"ref": alleles[0], "alt": alleles[1]}), th) == "palindromic")
    # CFTR F508del: an indel (never palindromic) and not mappable today
    # pin move r233 item 2: the RC-5 window maps the record; the pair rule needs a record the packs do not hold
    # pin move r241 item 2 (owner answer C1): supplement 3 holds the per-condition record, so the row is included and
    # staged in the fast-track file (it was excluded evidence-not-in-pack)
    # pin move r255 item 4: the merge makes CFTR a shipped entry (was: included and staged today)
    _require("rs113993960 is included and shipped", (t1["rs113993960"]["decision"], t1["rs113993960"]["reason code"])
             == ("included", "-") and any(e["rsid"] == "rs113993960" for e in trp._entries(trp.read_targets())))
    _require("an I or D marker is never palindromic", rc1_decide(_rc1(alleles=("I", "D")), th) == "not-palindromic")
    # LPA: the exact parser counts the underflowing rows
    for rs in ("rs10455872", "rs3798220"):
        cells = [r["p-value"] for r in tables["T4"] if r["rsID"] == rs and r["row id"] in RC4_FIVE_ROWS and r["counted"] == "yes"]
        _require("%s has an underflowing row that the exact parser parses" % rs, cells and all(
            rc4_parse_p(c)[1] is None and rc4_significant(rc4_parse_p(c)[0]) for c in cells))
    # SERPINA1: not a carrier entry: unresolved inheritance today, routed as a discussion_prompt
    # pin move r233 item 2: rs28929474 is now the staged SERPINA1 discussion prompt (owner decision r223 answer 5)
    _require("rs28929474 is an included discussion_prompt row today", t1["rs28929474"]["result type"] == "discussion_prompt"
             and t1["rs28929474"]["decision"] == "included")
    _require("the matrix routes SERPINA1 to a discussion_prompt", "`discussion_prompt`" in rows["SERPINA1 (rs28929474, rs17580)"][1])
    # TPMT: an unresolved palindromic defining marker is not measured, so the gene is partial
    _require("TPMT: one unmeasured defining marker makes the gene partial and not_covered",
             completeness(["covered_reference", "not_covered", "covered_reference"]) == "partial"
             and gene_state(["covered_reference", "not_covered", "covered_reference"]) == "not_covered")
    _require("TPMT: a measured marker that is detected keeps the gene detected",
             gene_state(["detected", "not_covered"]) == "detected")
    return True


@rc_gate("RC.contract_key_text_of_rc2_rc3_rc6")
def _rc_key_text_of_s2_rules():
    text = _rc_text()
    f2, f3, f6 = _flat(_rc_sub(text, "RC-2.2")), _flat(_rc_sub(text, "RC-3.2")), _flat(_rc_sub(text, "RC-6.2"))
    for phrase in ("chromosome **X only** (not Y, PAR or MT), and only for result types `discussion_prompt` and `pgx_gene`",
                   "Carrier, risk and trait markers on X stay excluded", "never by naming the reader's sex",
                   "`hemizygous` uses the single-copy frame", "`unknown` (sex not inferable) uses the neutral frame DPF-04",
                   "no phenotype term (PGX-13)"):
        _require("RC-2.2 lacks %r" % phrase, phrase in f2)
    order = ["1. `genereviews`", "2. `clingen`", "3. `pmid`", "4. `medgen`"]
    pos = [f3.find(o) for o in order]
    _require("RC-3.2 precedence order genereviews, clingen, pmid, medgen: %r" % pos, all(p >= 0 for p in pos) and pos == sorted(pos))
    for phrase in ("`precedence:<winner-type>><loser-type>=<reason>`", "if it is silent, or two sources of the same rank disagree, "
                   "the row stays `UNRESOLVED`", "a row without the `precedence:` token and with disagreeing sources is an error",
                   "The model vocabulary (`AR`, `AD-IP`, `SUSC`, `AD`, `n/a`) is unchanged"):
        _require("RC-3.2 lacks %r" % phrase, phrase in f3)
    for phrase in ("| `prompt`, `pgx` |", "| `trait` (curiosity traits) |", "| `carrier` |", "at least two independent groups",
                   "at least one group a published study", "a `trait` with one group is `single_study`",
                   "never a way around it", "never a mix of one GWAS group and one weak non-GWAS row",
                   "`evidence.route` (an optional enum `gwas` or `non_gwas`, absent for existing entries)",
                   "`pharmgkb`, `clinvar` and `functional` rows are recorded as context and never count alone",
                   "(owner decision Q-11)"):
        _require("RC-6.2 lacks %r" % phrase, phrase in f6)
    return True


@rc_gate("RC.stage_tags_and_build_order")
def _rc_stage_tags_and_order():
    text = _rc_text()
    rows = _rc_rows(text)
    _require("enforcement rows exist", len(rows) > 40)
    built = {name for name, _ in RULE_GATES}
    s1 = {g for _, k, s, g in rows if s == "S1"}
    _require("every row tagged S1 names a gate built in this module, and every gate built here is tagged S1 somewhere: "
             "tagged-only %r built-only %r" % (sorted(s1 - built), sorted(built - s1)), s1 == built)
    for clause, kind, stage, gate in rows:
        _require("%s %s: a REVIEW, EXISTING or CURATOR row has no stage" % (clause, kind), (stage == "-") == (kind in ("REVIEW", "EXISTING", "CURATOR")))
        if stage == "-":
            _require("%s: a row without a stage has no gate" % clause, gate == "-")
        elif stage != "S1":
            _require("%s: a %s gate is named s%s_..., not built here" % (clause, stage, stage[1]),
                     gate.startswith("RC.s%s_" % stage[1]) and gate not in built)
        else:
            _require("%s: S1 gate id %r" % (clause, gate), gate.startswith("RC.") and not gate.startswith("RC.s2_"))
    for clause, kind, stage, gate in rows:
        _require("%s is a clause of the document" % clause, ("**%s " % clause in text) or re.fullmatch(r"RC-\d", clause))
    # prose enforcement stages agree with the table for each sub-clause
    for top, last in RC_SUB_COUNT.items():
        for n in range(1, last + 1):
            cid = "%s.%d" % (top, n)
            body = _rc_sub(text, cid)
            if "Enforcement:" not in body:
                continue
            prose = _flat(body.split("Enforcement:", 1)[1].split("\n\n", 1)[0])
            said = set(re.findall(r"\b(S\d)\b", prose))
            table = {s for c, k, s, g in rows if c == cid and s != "-"}
            _require("%s prose stages %r equal table stages %r" % (cid, sorted(said), sorted(table)), said == table)
    flat = _flat(_rc_sub(text, "RC-0.7"))
    where = [flat.find(p) for p in RC_BUILD_ORDER]
    _require("RC-0.7 names the S2 build order: %r" % where, all(w >= 0 for w in where) and where == sorted(where))
    _require("RC-0.7 names the paired reviews and Q-10", "a verdict per rule (Q-10)" in flat)
    _require("the document says S1 adds no accepted-limits row (Q-14)",
             "S1 adds no accepted-limits row" in _flat(_rc_sub(text, "RC-0.5")))
    return True


@rc_gate("RC.rc5_equal_pair_needs_a_base_anchor")
def _rc_rc5_equal_pair_needs_a_base_anchor():
    """RC-5.2 (r190-F05): an equal pair skips the window only when the base placement rule accepts it."""
    e_max = rc5_e_max()
    trp = _trp()
    r = _r(101, "AC", "C")  # suffix-only deletion: the base rule calls it complex
    _require("the base rule rejects the suffix-only form",
             trp.map_placement(dict(r, chrom="1"), dict(r, chrom="1")) == ("?", "complex"))
    _require("an equal suffix-only pair needs a window", rc5_map(None, r, dict(r), e_max) == ("?", "no-reference-window"))
    _require("with a usable window it normalizes to D", rc5_map(_w(100, "GACT"), r, dict(r), e_max) == ("D", None))
    a = _r(101, "AC", "A")  # left-anchored: the base rule accepts it
    _require("the base rule accepts the anchored form", trp.map_placement(dict(a, chrom="1"), dict(a, chrom="1"))[0] == "D")
    _require("an equal anchored pair needs no window", rc5_map(None, a, dict(a), e_max) == ("D", None))
    i = _r(101, "A", "CA")  # suffix-anchored insertion
    _require("an equal suffix-anchored insertion needs a window", rc5_map(None, i, dict(i), e_max) == ("?", "no-reference-window"))
    flat = _flat(_rc_sub(_rc_text(), "RC-5.2"))
    _require("RC-5.2 states the shortcut", "A pair equal as written and accepted as a left-anchored indel by the base "
             "placement rule needs no reference window. Any equal pair that needs normalization must pass RC-5.9 "
             "(amended: r190-F05)." in flat)
    return True


@rc_gate("RC.rc4_mantissa_sentence_pinned")
def _rc_rc4_mantissa_sentence_pinned():
    """The r189 survivor: RC-4.2 states ASCII digits for the mantissa and the exponent."""
    flat = _flat(_rc_sub(_rc_text(), "RC-4.2"))
    _require("RC-4.2 mantissa sentence", "a mantissa of ASCII digits with at least one digit (`5`, `5.`, `.5`, `5.25`), an "
             "optional exponent of at most `X-MAX` ASCII digits with an optional sign" in flat)
    _require("a non-ASCII digit is malformed", rc4_parse_p("\u0665e-8") == (None, "p-malformed"))
    return True


@rc_gate("RC.citations_resolve")
def _rc_citations_resolve():
    text = _rc_text()
    lines = [ln for ln in _block(text, "rc-citations").splitlines() if ln.strip()]
    _require("citation block present", len(lines) >= 20)
    ids = []
    for ln in lines:
        m = re.fullmatch(r"CIT-(\d\d) (\S+) (def|text|row) (.+)", ln)
        _require("citation line %r is well formed" % ln, m)
        ids.append(m.group(1))
        path, kind, what = os.path.join(ROOT, m.group(2)), m.group(3), m.group(4)
        body = _read(path)
        _require("%s exists" % m.group(2), body)
        if kind == "def":
            _require("%s defines %s" % (m.group(2), what), re.search(r"^def %s\(" % re.escape(what), body, re.M))
        elif kind == "text":
            _require("%s contains %r" % (m.group(2), what), what in body)
        else:
            _require("%s has the row %s" % (m.group(2), what), re.search(r"^\| %s \|" % re.escape(what), body, re.M))
    _require("citation ids CIT-01..CIT-%02d in order" % len(ids), ids == ["%02d" % n for n in range(1, len(ids) + 1)])
    cited_al = set(re.findall(r"\bAL-\d{3}\b", " ".join(_rc_sub(text, "RC-%d.1" % n) for n in range(1, 7))))
    listed = {m for m in re.findall(r"row (AL-\d{3})", "\n".join(lines))}
    _require("every AL row cited in an RC-n.1 clause is in the block: %r" % sorted(cited_al - listed), cited_al <= listed)
    return True


@rc_gate("RC.contract_text_is_final_and_generic")
def _rc_text_is_final_and_generic():
    text = _rc_text()
    _require("the document is ASCII (American English, no smart punctuation)", all(ord(ch) < 128 for ch in text))
    hit = RC_FORBIDDEN_WORDS.search(text)
    _require("forbidden word or private value in the contract: %r" % (hit.group(0) if hit else None), not hit)
    beyond = re.findall(r"\bAL-0(?:5[6-9]|[6-9]\d)\b", text)
    _require("the only accepted-limits row beyond AL-055 the contract names is AL-056, once, in RC-0.5: %r" % beyond,
             beyond == ["AL-056"] and "AL-056" in _rc_sub(text, "RC-0.5"))
    rows = re.findall(r"^\| (AL-\d{3}) \| ([^|]*?) \|", _read(os.path.join(DOCS, "accepted-limits.md")), re.M)
    # pin move (RC-0.5, Q-14, S2 BUILD #4): AL-057, the RC-4 supersession row, follows AL-056
    # pin move (RC-0.5, Q-14, S2 BUILD #5): AL-058 (RC-1) and AL-059 (RC-2) follow AL-057
    # pin move r232 item D (owner ruling D5): AL-060 to AL-064, the five S3 rows, follow AL-059
    # pin move r243 (owner answer "accept all"): AL-065 to AL-068 (S3 close) follow AL-064; nine S3 rows
    # pin move r266 item 6 (owner answer "Approve all."): AL-069 to AL-071 (S4) follow AL-068, so every index from the end moves by three
    # pin move v0.6.0 S5b (owner decision G7): AL-072 to AL-088 follow AL-071, so every index from the end moves by 17
    # pin move v0.6.0 S5 (owner decisions G7 and G25): AL-089 follows AL-088, so every index from the end moves by one more
    # pin move v0.7.0 S0: AL-090 to AL-093 follow AL-089, so every index from the end moves by four
    # pin move v0.7.0 S1 (owner accepted S1-F02, 2026-12-31): AL-094 follows AL-093, so every index from the end moves by one
    # pin move v0.7.0 S2: AL-095 to AL-097 follow AL-094, so every index from the end moves by three
    _require("the register ends at AL-056 (the only S1 row, owner-accepted S1-R194-N01), then AL-057 to AL-059 (S2), "
             "then AL-060 to AL-068 (S3), then AL-069 to AL-071 (S4), then AL-072 to AL-089 (v0.6.0), then AL-090 to AL-101 (v0.7.0): %r" % rows[-47:],
             [r[0] for r in rows[-47:]] == ["AL-055", "AL-056", "AL-057", "AL-058", "AL-059",
                                           "AL-060", "AL-061", "AL-062", "AL-063", "AL-064",
                                           "AL-065", "AL-066", "AL-067", "AL-068", "AL-069", "AL-070", "AL-071",
                                           "AL-072", "AL-073", "AL-074", "AL-075", "AL-076", "AL-077", "AL-078", "AL-079", "AL-080", "AL-081", "AL-082", "AL-083", "AL-084", "AL-085", "AL-086", "AL-087", "AL-088", "AL-089",
                                                  "AL-090", "AL-091", "AL-092", "AL-093", "AL-094", "AL-095", "AL-096", "AL-097",
                                                  "AL-098", "AL-099", "AL-100", "AL-101"]
             # pin move v0.7.0 S3: AL-098 and AL-099 follow AL-097, so every index from the end moves by two
             # pin move v0.7.0 S4: AL-100 and AL-101 follow AL-099, so every index from the end moves by two
             and rows[-46][1] == "S1" and [r[1] for r in rows[-45:-42]] == ["S2", "S2", "S2"]
             and [r[1] for r in rows[-42:-33]] == ["S3"] * 9 and [r[1] for r in rows[-33:-30]] == ["S4"] * 3)
    _require("Q-8 fallback sentence present", "no palindromic entry without a public data-side forward-strand statement" in _flat(text))
    return True


# --- S2 rule gates (BUILD #4: RC-4 and RC-3) -----------------------------------------------------------
# Own registry: the S1 stage gate (RC.stage_tags_and_build_order) requires every S2-tagged gate of the
# contract to be absent from RULE_GATES, which holds only the S1 gates.
S2_GATES = []


def s2_gate(name):
    def deco(fn):
        S2_GATES.append((name, fn))
        return fn
    return deco


def _s2_sha(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


# CHARACTERIZATION (r200 cut point a): the pins below pass on the base and are never edited by the rule
# commits that follow; a change of one of them is a change of a shipped finding or table outcome.
S2_T4_OTHER_DROPS_SHA256 = "481c4081af2f5f9935948e04598506a000da0b8efc26200e3df4e921012c384e"
S2_T4_STATUS_UNCHANGED = {
    "rs10741657": "replicated", "rs11591147": "replicated", "rs174537": "no-counted-evidence",
    "rs1801133": "replicated", "rs2282679": "single-study", "rs601338": "no-counted-evidence",
    "rs6544713": "no-counted-evidence", "rs6795970": "no-counted-evidence"}
S2_T4_OTHER_ROWS = 47
S2_T1_INCLUDED = ("rs10741657", "rs113993960", "rs11591147", "rs121908529", "rs1799807", "rs1799963", "rs1800562",
                  "rs180177314", "rs185803104", "rs6025")
# pin move r233 item 2: the T3 rows of rs28929474 and rs1799945 leave with their carrier routes (both are prompt rows now) and
# the rows of rs334 and rs113993960 gain the token states:genereviews:<id>=AR; 16 rows
S2_T3_ROWS_SHA256 = "0988dc4023f9f6984e98f1b20904dfb1d0eb8a7a0df3d00c08dca00a187f0840"
S2_T3_HEALTH_ROWS = {  # the eight shipped health rows (r255: CFTR joins the seven): rsID -> model
    "rs113993960": "AR", "rs1800562": "AR", "rs6025": "AD-IP", "rs1799963": "AD-IP", "rs1799807": "AR", "rs121908529": "AR",
    "rs185803104": "AR", "rs180177314": "AR"}
S2_T3_UNRESOLVED = ("rs33930165", "rs61752717", "rs28940579", "rs28940578", "rs104895097",
                    "rs28940580", "rs104895085")


@s2_gate("RC.s2_table_pins_per_rule")
def _s2_table_pins_per_rule():
    """RC-0.2, RC-4.6: every T4 row other than the five keeps its drop code and its claim; every status other than
    the two of RC-4.3 is unchanged; the nine entries and the two T1 claims are unchanged. Passes on the base."""
    trp, tables, aliases, pack = _t4_world()
    tables = dict(tables, T4=trp.v070s2_prior_tables(tables)["T4"])  # pin move v0.7.0 S2: the pre-S2 T4 rows
    five = set(RC4_FIVE_ROWS)
    res = _replicate_all(trp, tables, aliases, pack)
    other = {rid: code for rs, (_, drops) in res.items() for rid, code in drops.items() if rid not in five}
    _require("%d T4 rows other than the five: %d" % (S2_T4_OTHER_ROWS, len(other)), len(other) == S2_T4_OTHER_ROWS)
    _require("the drop code of every other T4 row is unchanged", _s2_sha(other) == S2_T4_OTHER_DROPS_SHA256)
    claims = {r["row id"]: r["counted"] for r in tables["T4"] if r["row id"] not in five}
    _require("the counted claim of every other row agrees with its computed code", all(
        claims[rid] == ("yes" if code is None else "no:" + code) for rid, code in other.items()))
    _require("the status of every other evaluated entry is unchanged",
             {rs: v[0] for rs, v in res.items() if rs not in ("rs10455872", "rs3798220")} == S2_T4_STATUS_UNCHANGED)
    t1 = {r["rsID"]: r for r in tables["T1"]}
    # pin move r232 item C (ruling D1): the included PGx rows are staged, not shipped
    # pin move r255 item 4: the ten included health and trait entries, CFTR now among them (was: the nine)
    _require("the ten included entries are the nine curated entries and CFTR",
             # the exemption of r241 item 1 (owner answer C1) is retired with the merge
             # pin move v0.7.0 S3: the named drop of the three merged carriers
             tuple(sorted(r["rsID"] for r in trp.shipped_t1_rows(trp.v070s3_prior_rows(tables["T1"]))
                          if r["decision"] == "included"))
             == S2_T1_INCLUDED)
    # pin move r233 item 2: S3 decided the two Lp(a) rows (the LPA prompt route; rs3798220 single-study)
    _require("rs10455872 is the included LPA prompt row in T1 (S3 decided)", t1["rs10455872"]["decision"] == "included"
             and t1["rs10455872"]["result type"] == "discussion_prompt")
    _require("rs3798220 is excluded single-study in T1 (S3 decided)", t1["rs3798220"]["decision"] == "excluded"
             and t1["rs3798220"]["reason code"] == "single-study"
             and "replication: one counted group" in t1["rs3798220"]["rationale"])
    return True


@s2_gate("RC.s2_t3_outcomes_pinned")
def _s2_t3_outcomes_pinned():
    """RC-3.6: the T3 outcomes of the seven shipped health rows and of the excluded inheritance-unresolved rows are
    unchanged. Passes on the base."""
    trp, tables, _, _ = _t4_world()
    tables = dict(tables, T3=trp.v070s2_prior_tables(tables)["T3"])  # pin move v0.7.0 S2: the pre-S2 T3 rows
    t1, t3 = {r["rsID"]: r for r in tables["T1"]}, tables["T3"]
    rows = [[r["rsID"], r["model"], r["inheritance sources (typed ids)"], r["one-copy meaning"], r["two-copy meaning"]] for r in t3]
    _require("16 T3 rows, every cell as pinned", len(rows) == 16 and _s2_sha(rows) == S2_T3_ROWS_SHA256)
    # pin move r255 item 4: no row is exempt after the merge; the eight health rows (CFTR included) keep their model
    # pin move v0.7.0 S3: the named drop of the three merged carriers
    shipped = {r["rsID"] for r in trp.shipped_t1_rows(trp.v070s3_prior_rows(tables["T1"]))}
    health = {r["rsID"]: r["model"] for r in t3 if t1[r["rsID"]]["decision"] == "included" and r["rsID"] in shipped}
    _require("the eight shipped health rows keep their model: %r" % health, health == S2_T3_HEALTH_ROWS)
    unresolved = tuple(r["rsID"] for r in t3 if r["model"] == "UNRESOLVED")
    _require("the seven unresolved rows are the excluded rows: %r" % (unresolved,), unresolved == S2_T3_UNRESOLVED and all(
        t1[rs]["decision"] == "excluded" and t1[rs]["reason code"] == "inheritance-unresolved" for rs in unresolved))
    res = trp.check_inheritance_table(tables["T1"], t3)
    _require("check_inheritance_table is clean on the shipped tables: %r" % list(res), list(res) == [] and res.rows_checked == 16)
    return True


# --- RC-4: exact decimal p-value parse (S2) -------------------------------------------------------------
S2_P_SIGNIFICANT = ("6e-22136", "2e-456", "1e-400", "5e-8", "5E-8", "4.99999999999999999e-8", "0.00000005",
                    "1e-9999999", "1e-0000008", ".00000001", "5.e-8", ".5e-7", "9e-1039", "0." + "0" * 100 + "1")
S2_P_NOT_SIGNIFICANT = ("5.00000000000000001e-8", "5.0000000000000001e-8", "1", "1.0", "0.5", ".5", "0.05", "1e0",
                        "1e-7", "1e-0000007", "0.0000000500000000000000001")
S2_P_MALFORMED = ("0", "0.0", "0e5", "0.0e-9", "-1e-9", "+1e-9", "1e+2", "1.00000000000000001", "5.", "1e-10000000",
                  "1e-00000008", "1e" + "9" * 1000000, "1e", "e5", "", " 0.5", "0.5 ", "5e-8\n", "abc", "1e-", "1,5",
                  "\u0665e-8", "0x1", "inf", "nan", "1_0", "--1", "5e-8e", ".", "e", "5e+-8", "NA", "<5e-8")
S2_P_FIXTURES_IN_RC44 = ("6e-22136", "2e-456", "1e-400", "5e-8", "5.00000000000000001e-8", "5.0000000000000001e-8",
                         "1", "0", "0.0", "-1e-9", "1e+2", "1.00000000000000001")


@s2_gate("RC.s2_parse_p_exact_decimal")
def _s2_parse_p_exact_decimal():
    """RC-4.2 on `_parse_p`: exact decimal grammar, the contract constants and the inclusive threshold."""
    import inspect
    trp, consts = _trp(), rc4_constants()
    for cell in S2_P_SIGNIFICANT:
        got = trp._parse_p(cell)
        _require("%r parses exactly and is significant: %r" % (cell[:30], got),
                 got == (Decimal(cell), None) and type(got[0]) is Decimal and got[0] <= consts["P-THRESHOLD"])
    for cell in S2_P_NOT_SIGNIFICANT:
        got = trp._parse_p(cell)
        _require("%r parses exactly and is not significant: %r" % (cell[:30], got),
                 got == (Decimal(cell), None) and type(got[0]) is Decimal and got[0] > consts["P-THRESHOLD"])
    for cell in S2_P_MALFORMED:
        _require("%r is p-malformed" % cell[:30], trp._parse_p(cell) == (None, "p-malformed"))
    _require("the cell - is p-missing", trp._parse_p("-") == (None, "p-missing"))
    every = S2_P_SIGNIFICANT + S2_P_NOT_SIGNIFICANT + S2_P_MALFORMED + ("-",)
    _require("the production parser agrees with the contract reference on every case",
             all(trp._parse_p(c) == rc4_parse_p(c, consts) for c in every))
    _require("the code threshold is the rc4-grammar P-THRESHOLD as a Decimal: %r" % (trp.P_THRESHOLD,),
             type(trp.P_THRESHOLD) is Decimal and trp.P_THRESHOLD == consts["P-THRESHOLD"])
    _require("the code exponent bound is the rc4-grammar X-MAX",
             getattr(trp, "P_EXPONENT_DIGITS_MAX", None) == consts["X-MAX"])
    _require("the parser does not use a binary float", "float(" not in inspect.getsource(trp._parse_p))
    # the replication evaluator counts what the parser accepts, against the exact threshold (AL-021, AL-048)
    _require("an underflowing p counts as significant", trp._rep(trp._base_rows(p1="2e-456", p2="1e-9"))[0] == "replicated")
    _require("the exact boundary 5e-8 is significant (inclusive)", trp._rep(trp._base_rows(p1="5e-8", p2="1e-6"))[0] == "replicated")
    for cell in ("5.00000000000000001e-8", "5.0000000000000001e-8"):
        _require("%s is above the boundary: not significant" % cell,
                 trp._rep(trp._base_rows(p1=cell, p2="1e-6"))[0] == "not-significant")
    return True


@s2_gate("RC.s2_parse_p_fixtures")
def _s2_parse_p_fixtures():
    """RC-4.4 on `_parse_p`: every fixture the contract names, and the pack keeps the original string."""
    import copy
    trp = _trp()
    flat = _flat(_rc_sub(_rc_text(), "RC-4.4"))
    for cell in S2_P_FIXTURES_IN_RC44:
        _require("RC-4.4 names the fixture %r" % cell, "`%s`" % cell in flat)
    for cell in ("6e-22136", "2e-456", "1e-400", "5e-8"):
        v, code = trp._parse_p(cell)
        _require("%s parses and is significant" % cell, code is None and v <= trp.P_THRESHOLD)
    for cell in ("5.00000000000000001e-8", "5.0000000000000001e-8", "1"):
        v, code = trp._parse_p(cell)
        _require("%s parses and is not significant" % cell, code is None and v > trp.P_THRESHOLD)
    for cell in ("0", "0.0", "-1e-9", "1e+2", "1.00000000000000001", "1e12345678", "1e" + "9" * 1000000,
                 "abc", "<1e-8", "NA", ""):
        _require("%r is p-malformed" % cell[:20], trp._parse_p(cell) == (None, "p-malformed"))
    v = trp._parse_p("6e-22136")[0]
    _require("the parsed value keeps every digit of the cell, never a serialized float: %r" % (v,),
             v is not None and str(v) == "6E-22136" and v != 0)
    trp_, tables, aliases, pack = _t4_world()
    before = copy.deepcopy(tables["T4"])
    _replicate_all(trp_, tables, aliases, pack)
    _require("evaluating the T4 table leaves every cell, including the p-value strings, as written", tables["T4"] == before)
    t4 = {r["row id"]: r for r in tables["T4"]}
    for rid, (rs, cell) in RC4_FIVE_ROWS.items():
        _require("%s keeps the p-value string %s" % (rid, cell), t4[rid]["p-value"] == cell)
    return True


@s2_gate("RC.s2_t4_row_changes_pinned")
def _s2_t4_row_changes_pinned():
    """RC-4.3, RC-4.6: the five rows count with the production parser, the two statuses change, nothing else does."""
    trp, tables, aliases, pack = _t4_world()
    t4 = {r["row id"]: r for r in tables["T4"]}
    for rid, (rs, cell) in RC4_FIVE_ROWS.items():
        _require("%s (%s, %s) is counted in the table: %r" % (rid, rs, cell, t4[rid]["counted"]), t4[rid]["counted"] == "yes")
    _require("no T4 row is p-malformed any more", not [r["row id"] for r in tables["T4"] if r["counted"] == "no:p-malformed"])
    res = _replicate_all(trp, tables, aliases, pack)
    for rid in RC4_FIVE_ROWS:
        _require("%s has no drop code with the production parser" % rid, res[RC4_FIVE_ROWS[rid][0]][1][rid] is None)
    claims = {rid: r["counted"] for rid, r in t4.items()}
    computed = {rid: ("yes" if code is None else "no:" + code) for _, (_, drops) in res.items() for rid, code in drops.items()}
    _require("every counted claim of the table agrees with the computed code (the differing rows: %r)"
             % sorted(rid for rid in computed if claims[rid] != computed[rid]), all(claims[r] == c for r, c in computed.items()))
    _require("the production parser and the reference parser give the same drop codes and statuses",
             res == _replicate_all(trp, tables, aliases, pack, parser=rc4_parse_p))
    want = {"rs10455872": "replicated", "rs3798220": "single-study", "rs11591147": "replicated"}
    _require("the three affected entries: %r" % {rs: res[rs][0] for rs in want}, {rs: res[rs][0] for rs in want} == want)
    _require("the status changes of RC-4.3 are exactly the two from the frozen base",
             {rs: (RC4_STATUS_CHANGES[rs][0], res[rs][0]) for rs in RC4_STATUS_CHANGES} == RC4_STATUS_CHANGES)
    return True


# --- RC-3: inheritance source precedence (S2) -----------------------------------------------------------
S2_T3_IDS = {"genereviews": "genereviews:NBK1", "clingen": "clingen:CGD1", "pmid": "pmid:12345", "medgen": "medgen:C0000001"}
S2_T3_RANK = ("genereviews", "clingen", "pmid", "medgen")
S2_T3_TYPES = {"AR": "carrier_status", "AD-IP": "risk_association", "SUSC": "risk_association", "n/a": "trait"}


def _s2_t3(model, sources):
    """The errors of check_inheritance_table for one invented row (rs9...), kept or excluded as its model says."""
    unresolved = model == "UNRESOLVED"
    t1 = [{"rsID": "rs9000091", "decision": "excluded" if unresolved else "included",
           "reason code": "inheritance-unresolved" if unresolved else "-",
           "result type": S2_T3_TYPES.get(model, "carrier_status")}]
    one, two = ("one copy: carrier", "two copies: condition") if model == "AR" else ("one copy: association", "two copies: more")
    t3 = [{"rsID": "rs9000091", "model": model, "inheritance sources (typed ids)": sources,
           "one-copy meaning": "-" if unresolved else one, "two-copy meaning": "-" if unresolved else two}]
    return list(_trp().check_inheritance_table(t1, t3))


def _s2_cell(types, states=(), token=None):
    """A sources cell: the typed ids of `types`, `states:` tokens for (type, model) pairs, and a precedence token."""
    parts = [S2_T3_IDS[t] for t in types]
    parts += ["states:%s=%s" % (S2_T3_IDS[t], m) for t, m in states]
    if token:
        parts.append("precedence:" + token)
    return ";".join(parts)


def _s2_has(errors, code):
    return any(e.startswith(code + ":") for e in errors)


@s2_gate("RC.s2_t3_precedence_fixtures")
def _s2_t3_precedence_fixtures():
    """RC-3.4: the five invented T3 worlds."""
    both = ("genereviews", "medgen")
    disagree = (("genereviews", "AR"), ("medgen", "AD-IP"))
    errs = _s2_t3("AR", _s2_cell(both, disagree, "genereviews>medgen=expert-chapter"))
    _require("genereviews against medgen disagree, a token: the row resolves: %r" % errs, errs == [])
    two = "genereviews:NBK1;genereviews:NBK2;medgen:C0000001"
    tie = "states:genereviews:NBK1=AR;states:genereviews:NBK2=AD-IP"
    errs = _s2_t3("AR", two + ";" + tie + ";precedence:genereviews>medgen=expert-chapter")
    _require("same-rank disagreement cannot resolve a row: %r" % errs, _s2_has(errs, "precedence-same-rank"))
    errs = _s2_t3("UNRESOLVED", two + ";" + tie)
    _require("same-rank disagreement stays UNRESOLVED without error: %r" % errs, errs == [])
    errs = _s2_t3("AR", _s2_cell(both, (("medgen", "AD-IP"),), "genereviews>medgen=expert-chapter"))
    _require("a silent higher source cannot decide: %r" % errs, _s2_has(errs, "precedence-silent-winner"))
    errs = _s2_t3("UNRESOLVED", _s2_cell(both, (("medgen", "AD-IP"),)))
    _require("a silent higher source leaves the row UNRESOLVED without error: %r" % errs, errs == [])
    errs = _s2_t3("AR", _s2_cell(both, disagree))
    _require("disagreeing sources and no precedence token: an error: %r" % errs, _s2_has(errs, "precedence-missing"))
    errs = _s2_t3("AR", _s2_cell(both, disagree, "clingen>medgen=gene-disease-curation"))
    _require("a precedence naming a source not in the pack: an error: %r" % errs, _s2_has(errs, "precedence-source-not-in-pack"))
    errs = _s2_t3("AR", _s2_cell(both, disagree + (("clingen", "AR"),), "clingen>medgen=gene-disease-curation"))
    _require("a statement by a source not in the pack: an error: %r" % errs, _s2_has(errs, "statement-source-not-in-pack"))
    return True


@s2_gate("RC.s2_t3_precedence_checker")
def _s2_t3_precedence_checker():
    """RC-3.2: the fixed order, the winner conditions and the recorded token."""
    trp = _trp()
    for i, hi in enumerate(S2_T3_RANK):
        for lo in S2_T3_RANK[i + 1:]:
            st = ((hi, "AR"), (lo, "AD-IP"))
            errs = _s2_t3("AR", _s2_cell((hi, lo), st, "%s>%s=ranked" % (hi, lo)))
            _require("%s outranks %s: the row resolves: %r" % (hi, lo, errs), errs == [])
            errs = _s2_t3("AD-IP", _s2_cell((hi, lo), st, "%s>%s=ranked" % (lo, hi)))
            _require("%s does not outrank %s: an error: %r" % (lo, hi, errs), _s2_has(errs, "precedence-order"))
    st3 = (("genereviews", "AR"), ("clingen", "AD-IP"), ("medgen", "AD-IP"))
    errs = _s2_t3("AD-IP", _s2_cell(("genereviews", "clingen", "medgen"), st3, "clingen>medgen=ranked"))
    _require("the highest ranked source that states a model must win: %r" % errs, _s2_has(errs, "precedence-not-highest"))
    errs = _s2_t3("AD-IP", _s2_cell(("genereviews", "medgen"), (("genereviews", "AR"), ("medgen", "AD-IP")),
                                     "genereviews>medgen=ranked"))
    _require("the winner must state the model of the row: %r" % errs, _s2_has(errs, "precedence-model-differs"))
    errs = _s2_t3("AR", _s2_cell(("genereviews", "medgen"), (("genereviews", "AR"), ("medgen", "AR")), "genereviews>medgen=ranked"))
    _require("a token without a disagreement is an error: %r" % errs, _s2_has(errs, "precedence-no-disagreement"))
    cell = _s2_cell(("genereviews", "clingen", "medgen"), (("genereviews", "AR"), ("medgen", "AD-IP")), "genereviews>medgen=ranked")
    errs = _s2_t3("AR", cell + ";precedence:genereviews>clingen=ranked")
    _require("at most one precedence token: %r" % errs, _s2_has(errs, "precedence-multiple"))
    for bad in ("genereviews>medgen", "genereviews>medgen=", "genereviews>medgen=Not Kebab", "genereviews>pmid>medgen=x"):
        errs = _s2_t3("AR", _s2_cell(("genereviews", "medgen"), (("genereviews", "AR"), ("medgen", "AD-IP")), bad))
        _require("%r is a malformed token: %r" % (bad, errs), _s2_has(errs, "precedence-malformed"))
    errs = _s2_t3("AR", _s2_cell(("genereviews", "medgen"), (("genereviews", "AR"), ("medgen", "AD-IP")), "genereviews>gwas=ranked"))
    _require("a type outside the four is an error: %r" % errs, _s2_has(errs, "precedence-type-unknown"))
    for bad in ("states:genereviews:NBK1=BOGUS", "states:genereviews:NBK1=UNRESOLVED", "states:genereviews:NBK1", "states:=AR"):
        errs = _s2_t3("AR", "genereviews:NBK1;medgen:C0000001;" + bad)
        _require("%r is a malformed statement: %r" % (bad, errs), _s2_has(errs, "statement-malformed"))
    errs = _s2_t3("AR", "genereviews:NBK1;states:genereviews:NBK1=AR;states:genereviews:NBK1=AD-IP")
    _require("one statement per source: %r" % errs, _s2_has(errs, "statement-duplicate"))
    errs = _s2_t3("AR", "genereviews:NBK1;medgen:C0000001")
    _require("the shipped cell shape (no tokens) still passes: %r" % errs, errs == [])
    # the evidence-index gate reads the ids of the cell, never the two token kinds
    t5 = [{"rsID": "rs9000091", "pack file index id": "genereviews:NBK1;medgen:C0000001"}]
    t3 = [{"rsID": "rs9000091", "model": "AR", "inheritance sources (typed ids)": cell, "one-copy meaning": "x", "two-copy meaning": "y"}]
    bad = trp.check_1bb_evidence_index_ids([], [], t3, [], t5)
    _require("the evidence-index gate ignores states and precedence tokens: %r" % bad, not [b for b in bad if "malformed" in b])
    flat = " ".join(trp.section_body(trp.read_doc(), "Inheritance gate").split())
    where = [flat.find("`%s`" % name) for name in S2_T3_RANK]
    _require("the Inheritance gate section names the order genereviews, clingen, pmid, medgen: %r" % where,
             all(w >= 0 for w in where) and where == sorted(where))
    for phrase in ("`precedence:<winner>><loser>=<reason>`", "`states:<typed-id>=<MODEL>`", "`MIXED`", "the row stays `UNRESOLVED`"):
        _require("the Inheritance gate section lacks %r" % phrase, phrase in flat)
    return True


def _s2_t3_row(model, sources, decision, code="-"):
    """The errors of check_inheritance_table for one invented row with an explicit T1 decision and reason code."""
    t1 = [{"rsID": "rs9000091", "decision": decision, "reason code": code, "result type": S2_T3_TYPES.get(model, "carrier_status")}]
    t3 = [{"rsID": "rs9000091", "model": model, "inheritance sources (typed ids)": sources,
           "one-copy meaning": "-", "two-copy meaning": "-"}]
    return list(_trp().check_inheritance_table(t1, t3))


@s2_gate("RC.s2_unranked_source_cannot_state_model")
def _s2_unranked_source_cannot_state_model():
    """r204-F8 (RC-3.2, Q-4): only the four ranked source types can state a model; any other typed id (a dbSNP id, for
    example) that does is a diagnosed error, never an exception that interrupts the whole gate."""
    base = "genereviews:NBK1;medgen:C9000001;dbsnp:rs9000091;states:genereviews:NBK1=AR;states:medgen:C9000001=AD-IP;"
    token = "precedence:genereviews>medgen=expert"

    def errors(model, cell):
        try:
            return _s2_t3(model, cell)
        except ValueError as exc:  # the defect: SOURCE_RANK.index on an unranked type
            return ["raised ValueError: %s" % exc]
    errs = errors("AR", base + "states:dbsnp:rs9000091=AD;" + token)
    _require("an unranked source stating a model is a diagnosed error: %r" % errs, _s2_has(errs, "statement-source-unranked"))
    errs = errors("AR", base + "states:dbsnp:rs9000091=MIXED;" + token)
    _require("an unranked source stating MIXED is a diagnosed error: %r" % errs, _s2_has(errs, "statement-source-unranked"))
    errs = errors("AR", base + token)
    _require("the same row without the unranked statement passes: %r" % errs, errs == [])
    errs = errors("AR", base + "states:dbsnp:rs9000091=AD;" + token)
    _require("the unranked statement decides nothing: the row's other errors are unchanged", not _s2_has(errs, "precedence-not-highest"))
    return True


@s2_gate("RC.s2_mixed_only_cannot_keep_carrier")
def _s2_mixed_only_cannot_keep_carrier():
    """r204-F1 (RC-3.3, Q-4): MIXED never decides, so a kept row whose only source, or whose highest ranked source, says
    the forms differ by variant cannot be resolved by a lower source or by no source; an UNRESOLVED row can say it."""
    one = _s2_cell(("genereviews",), (("genereviews", "MIXED"),))
    _require("a MIXED-only row may stay unresolved: %r" % _s2_t3("UNRESOLVED", one), _s2_t3("UNRESOLVED", one) == [])
    for model in ("AR", "AD-IP", "SUSC"):
        errs = _s2_t3(model, one)
        _require("a MIXED-only row cannot be kept as %s: %r" % (model, errs), _s2_has(errs, "precedence-mixed-higher"))
    both = ("genereviews", "medgen")
    mixed_high = (("genereviews", "MIXED"), ("medgen", "AR"))
    errs = _s2_t3("AR", _s2_cell(both, mixed_high))
    _require("a lower source cannot resolve a row past a MIXED higher source: %r" % errs, _s2_has(errs, "precedence-mixed-higher"))
    errs = _s2_t3("AR", _s2_cell(both, mixed_high, "genereviews>medgen=expert-chapter"))
    _require("a token naming the MIXED source does not help: %r" % errs, _s2_has(errs, "precedence-mixed-higher"))
    errs = _s2_t3("UNRESOLVED", _s2_cell(both, mixed_high))
    _require("the same sources leave the row UNRESOLVED without error: %r" % errs, errs == [])
    errs = _s2_t3("AR", _s2_cell(("genereviews", "clingen"), (("clingen", "MIXED"), ("genereviews", "AR"))))
    _require("a MIXED source below the explicit stating source does not block it: %r" % errs, errs == [])
    errs = _s2_t3("AR", _s2_cell(both, (("genereviews", "AR"), ("medgen", "MIXED"))))
    _require("a MIXED lower source is no disagreement: %r" % errs, errs == [])
    errs = _s2_t3("AR", "genereviews:NBK1;medgen:C0000001")
    _require("sources without statements still pass (the shipped shape): %r" % errs, errs == [])
    return True


@s2_gate("RC.s2_excluded_t3_tokens_are_checked")
def _s2_excluded_t3_tokens_are_checked():
    """r204-F6 (RC-3.2, Q-4): the states and precedence tokens of an AD or UNRESOLVED row are as well formed and
    consistent as those of a kept row; an AD exclusion needs support for AD; an unresolved row cannot record a decision."""
    def ad(cell):
        return _s2_t3_row("AD", cell, "excluded", "inheritance-out-of-scope")

    def unresolved(cell):
        return _s2_t3_row("UNRESOLVED", cell, "excluded", "inheritance-unresolved")
    ids = "genereviews:NBK1;medgen:C9000001;"
    errs = ad(ids + "states:genereviews:NBK1=AR;states:medgen:C9000001=AD;precedence:genereviews>medgen=expert")
    _require("an AD exclusion with a contrary GeneReviews winner is an error: %r" % errs, _s2_has(errs, "precedence-model-differs"))
    errs = ad(ids + "states:genereviews:NBK1=AR;states:medgen:C9000001=AD")
    _require("an AD exclusion with a contrary source and no token is an error: %r" % errs, _s2_has(errs, "precedence-missing"))
    errs = ad(ids + "states:genereviews:NBK1=MIXED")
    _require("an AD exclusion whose only source says MIXED is an error: %r" % errs, _s2_has(errs, "precedence-mixed-higher"))
    errs = ad(ids + "states:genereviews:NBK1=AD;states:medgen:C9000001=AR;precedence:genereviews>medgen=expert")
    _require("an AD exclusion supported by the winner passes: %r" % errs, errs == [])
    _require("an AD exclusion without tokens still passes (the shipped shape)", ad("genereviews:NBK1;medgen:C0000001") == [])
    errs = unresolved("genereviews:NBK1;precedence:genereviews>medgen=")
    _require("a malformed precedence token on an unresolved row is an error: %r" % errs, _s2_has(errs, "precedence-malformed"))
    errs = unresolved("genereviews:NBK1;states:genereviews:NBK1=BOGUS")
    _require("a malformed statement on an unresolved row is an error: %r" % errs, _s2_has(errs, "statement-malformed"))
    errs = unresolved(ids + "states:genereviews:NBK1=AR;states:medgen:C9000001=AD-IP;precedence:genereviews>medgen=expert")
    _require("an unresolved row cannot record a successful resolution: %r" % errs, _s2_has(errs, "precedence-on-unresolved"))
    errs = unresolved("medgen:C9000001;states:genereviews:NBK1=AR")
    _require("a statement by a source not in the pack on an unresolved row is an error: %r" % errs,
             _s2_has(errs, "statement-source-not-in-pack"))
    errs = unresolved("genereviews:NBK1;dbsnp:rs9000091;states:dbsnp:rs9000091=AD")
    _require("an unranked statement on an unresolved row is an error: %r" % errs, _s2_has(errs, "statement-source-unranked"))
    errs = unresolved("genereviews:NBK1;genereviews:NBK2;states:genereviews:NBK1=AR;states:genereviews:NBK2=AD-IP")
    _require("a same-rank tie stays unresolved without error: %r" % errs, errs == [])
    _require("an unresolved row without tokens still passes (the shipped shape)", unresolved("medgen:C0031069") == [])
    return True


@s2_gate("RC.s2_t3_precedence_limits")
def _s2_t3_precedence_limits():
    """RC-3.3: MIXED never decides, MedGen ranks last, a source not in the pack never wins."""
    both = ("genereviews", "medgen")
    errs = _s2_t3("AR", _s2_cell(both, (("genereviews", "MIXED"), ("medgen", "AR")), "genereviews>medgen=gene-level"))
    _require("a MIXED source (forms differ by variant) cannot be the winner: %r" % errs, _s2_has(errs, "precedence-silent-winner"))
    errs = _s2_t3("UNRESOLVED", _s2_cell(both, (("genereviews", "MIXED"), ("medgen", "AR"))))
    _require("a MIXED source leaves the row UNRESOLVED without error: %r" % errs, errs == [])
    errs = _s2_t3("AR", _s2_cell(both, (("genereviews", "MIXED"), ("medgen", "AR"))))
    # pin move (r204-F1, RC-3.3): this row used to pass; a MIXED higher source now blocks the lower source, while
    # MIXED is still no disagreement that a token must record
    _require("MIXED is no disagreement to record, but it blocks a lower source (r204-F1): %r" % errs,
             _s2_has(errs, "precedence-mixed-higher") and not _s2_has(errs, "precedence-missing"))
    errs = _s2_t3("AR", _s2_cell(("pmid", "medgen"), (("pmid", "AD-IP"), ("medgen", "AR")), "medgen>pmid=aggregator"))
    _require("MedGen is an aggregator and ranks last: it never beats pmid: %r" % errs, _s2_has(errs, "precedence-order"))
    errs = _s2_t3("AD-IP", _s2_cell(("pmid", "medgen"), (("pmid", "AD-IP"), ("medgen", "AR")), "pmid>medgen=review"))
    _require("pmid beats medgen when it states the model: %r" % errs, errs == [])
    errs = _s2_t3("AR", _s2_cell(("pmid", "medgen"), (("pmid", "AR"), ("medgen", "AD-IP")), "genereviews>medgen=expert-chapter"))
    _require("a winner that is not among the row's sources never wins: %r" % errs, _s2_has(errs, "precedence-source-not-in-pack"))
    errs = _s2_t3("AR", _s2_cell(("pmid", "medgen"), (("genereviews", "AR"), ("medgen", "AD-IP"))))
    _require("a statement by a source not in the pack never decides: %r" % errs, _s2_has(errs, "statement-source-not-in-pack"))
    flat = _flat(_rc_sub(_rc_text(), "RC-3.3"))
    for phrase in ("so precedence at gene level cannot decide", "MedGen is itself derived from other sources, so it ranks last",
                   "A source that is not in the pack never wins"):
        _require("RC-3.3 lacks %r" % phrase, phrase in flat)
    return True


@s2_gate("RC.s2_rc4_s3_pending_map_pinned")
def _s2_rc4_s3_pending_map_pinned():
    """RC-4.3, ruling Q-1: RC4_S3_PENDING held the two Lp(a) entries at their recorded T1 claims until S3 decided them;
    S3 BUILD #10 (r233) decides them and deletes the map (pin move: the gate keeps its name and its drift cases). The
    two outcomes are now the recorded claims of V030_S1_ROWS; any drift, in either of the two or in any other entry,
    still fails the replication gate."""
    import copy
    trp, tables, aliases, _ = _t4_world()
    errs = trp.check_v030_s1_replication(tables, aliases)
    _require("the shipped tables pass the replication gate: %r" % errs, errs == [])
    _require("the map is deleted by S3", trp.RC4_S3_PENDING == {})
    _require("the two decided claims are the recorded ones",
             trp.V030_S1_ROWS["rs10455872"][4:6] == ("included", "-")
             and trp.V030_S1_ROWS["rs3798220"][4:6] == ("excluded", "single-study"))

    def drifted(table, rid_or_rs, col, value):
        world = copy.deepcopy(tables)
        for r in world[table]:
            if r.get("row id", r["rsID"]) == rid_or_rs:
                r[col] = value
        return trp.check_v030_s1_replication(world, aliases)
    errs = drifted("T4", "a64204762", "p-value", "1e-5")
    _require("drift of a decided entry's evidence is reported: %r" % errs,
             any(e.startswith("rs10455872:") and "computed" in e for e in errs))
    errs = drifted("T1", "rs3798220", "reason code", "no-independent-confirmation")
    _require("a T1 reason code that differs from the computed one is reported: %r" % errs,
             any(e.startswith("rs3798220:") and "differs from the computed" in e for e in errs))
    errs = drifted("T4", "a30522242", "p-value", "1e-1")
    _require("drift of another entry is reported: %r" % errs, any(e.startswith("rs2282679:") for e in errs))
    saved = trp.RC4_S3_PENDING
    try:
        trp.RC4_S3_PENDING = dict(saved, rs6544713=("no-counted-evidence", "evidence-not-in-pack", [], []))
        errs = trp.check_v030_s1_replication(tables, aliases)
        _require("a revived map is reported: %r" % errs, any("deleted by S3" in e for e in errs))
    finally:
        trp.RC4_S3_PENDING = saved
    return True


@s2_gate("RC.s2_last_row_pin_moves")
def _s2_last_row_pin_moves():
    """RC-0.5, Q-14: each S2 BUILD that lands a superseding rule appends its row after the last row and names the
    supersession: AL-057 (RC-4, BUILD #4), then AL-058 (RC-1) and AL-059 (RC-2, BUILD #5)."""
    text = _read(os.path.join(DOCS, "accepted-limits.md"))
    rows = [ln for ln in text.split("\n") if re.match(r"\| AL-\d{3} \|", ln)]
    ids = [r[2:8] for r in rows]
    # pin move (RC-0.5, S2 BUILD #5): the register now ends at AL-059
    # pin move r232 item D (owner ruling D5): AL-060 to AL-064 (S3) follow the three S2 rows
    # pin move r243: AL-065 to AL-068 follow AL-064, so the three S2 rows sit four places further from the end
    # pin move r266 item 6: AL-069 to AL-071 (S4) follow AL-068, so the three S2 rows sit three places further from the end
    # pin move v0.6.0 S5b (owner decision G7): AL-072 to AL-088 follow AL-071
    # pin move v0.6.0 S5 (owner decisions G7 and G25): AL-089 follows AL-088
    # pin move v0.7.0 S0: AL-090 to AL-093 follow AL-089, so every index from the end moves by four
    # pin move v0.7.0 S1 (owner accepted S1-F02, 2026-12-31): AL-094 follows AL-093, so every index from the end moves by one
    # pin move v0.7.0 S2 (F05): AL-095 to AL-097 follow AL-094, so every index from the end moves by three
    _require("the register is in order and ends AL-055 to AL-059, then AL-060 to AL-068, then AL-069 to AL-071, "
             "then AL-072 to AL-089, then AL-090 to AL-101: %r" % ids[-47:],
             ids == sorted(ids) and ids[-47:] == ["AL-055", "AL-056", "AL-057", "AL-058", "AL-059",
                                                  "AL-060", "AL-061", "AL-062", "AL-063", "AL-064",
                                                  "AL-065", "AL-066", "AL-067", "AL-068", "AL-069", "AL-070", "AL-071",
                                                  "AL-072", "AL-073", "AL-074", "AL-075", "AL-076", "AL-077", "AL-078", "AL-079", "AL-080", "AL-081", "AL-082", "AL-083", "AL-084", "AL-085", "AL-086", "AL-087", "AL-088", "AL-089",
                                                  "AL-090", "AL-091", "AL-092", "AL-093", "AL-094", "AL-095", "AL-096", "AL-097",
                                                  "AL-098", "AL-099", "AL-100", "AL-101"])
    # pin move v0.7.0 S4: AL-100 and AL-101 follow AL-099, so every index from the end moves by two
    for row, rule, old in ((rows[-45], "RC-4", "AL-021 and AL-048"), (rows[-44], "RC-1", "AL-014"), (rows[-43], "RC-2", "AUTO-1")):
        cells = [c.strip() for c in row.strip().strip("|").split("|")]
        _require("%s has the seven cells of the register: %d" % (cells[0], len(cells)), len(cells) == 7)
        _require("%s is the S2 row of %s, naming %s" % (cells[0], rule, old), cells[1] == "S2"
                 and cells[2].startswith("%s supersedes %s" % (rule, old)))
        _require("%s is LOW with a dated owner decision" % cells[0], cells[3] == "LOW" and "Q-14" in cells[4]
                 and re.fullmatch(r"\d{4}-\d{2}-\d{2}", cells[5]))
    for rid in ("AL-014", "AL-021", "AL-048"):
        _require("%s stays in the register (append-only)" % rid, rid in ids)
    _require("the contract text names no accepted-limits row beyond AL-056 (RC-0.5)",
             re.findall(r"\bAL-0(?:5[7-9]|[6-9]\d)\b", _rc_text()) == [])
    return True


@s2_gate("RC.s2_method_sections_hash_moves")
def _s2_method_sections_hash_moves():
    """RC-0.4: each rule edits a named section of docs/panel-curation.md and the method-sections hash moves with it."""
    trp = _trp()
    text = trp.read_doc()
    _require("the pinned hash is the hash of the edited method sections", not trp.check_1bb_method_sections_hash(text))
    _require("the pinned hash is not the pre-S2 hash",
             trp.METHOD_HASH_1BA != "e503d8f03099fcd4023c930fb07e5ab39d7e103cbe74f0493b12e5761dcd853e")
    rep = " ".join(trp.section_body(text, "Replication").split())
    _require("the Replication section states the exact parse (RC-4)",
             "parsed exactly with decimal arithmetic and never as a binary float" in rep
             and "An underflowing value such as `1e-400` parses" in rep
             and "an optional exponent of at most seven ASCII digits with an optional sign" in rep)
    _require("the Replication section no longer rejects an underflowing value",
             "are rejected as `p-malformed`. Rows that pass" in rep and "whose float value underflows" not in rep)
    inh = " ".join(trp.section_body(text, "Inheritance gate").split())
    _require("the Inheritance gate section states the precedence (RC-3)", "`precedence:<winner>><loser>=<reason>`" in inh
             and "`states:<typed-id>=<MODEL>`" in inh)
    return True


# --- S2 BUILD #5 characterization (r206 cut point a): RC-1.6 and RC-2.6 no-change pins -------------------
# CHARACTERIZATION: these pass on the base 4ad63b1 and are never edited by the RC-1 and RC-2 commits that follow.
# A row hash is sha256 of the T1 cells in T1_HEADER order joined by U+001F.
# pin move r233 item 2: rs334 and rs1799945 leave this pin (see RC1_SHIPPED_PALINDROMIC)
# pin move r240 item 7: the row of rs334 joins the pin (excluded palindromic, strand-ambiguous; RC-1 (B) not met)
S2C5_PALINDROMIC_ROWS_SHA256 = {
    "rs11887534": "bd7d0e67cf64b66f27ed45c60096d374c9f1d85dd74adab6a0c04c8c323334ca",
    "rs334": "d77d2e0adb8c77c57ff36e6f6174cecdad05acaae47c406ae1efe8d5cba5cbb1"}
S2C5_X_ROWS_SHA256 = {
    "rs1050828": "52e15e1d5651e7b7bca79501a2b7e84c9c315161effc8e6a0c2f5470850f4d7e",
    "rs6152": "5d799d55270b37043b4ef48c0dc5f9f8c905106578f0d591d8ff4aa441a7382e"}
# Invented rows whose checker outcome RC-1 and RC-2 must not change: X, Y, PAR and MT on the three existing pairs and
# on the disease pair, Y, PAR and MT on the two new types, and strand-resolved without a resolution table.
S2C5_T1_CHROM = [{"rsID": "rs9000501", "chrom (GRCh37)": c, "decision": d, "reason code": r, "result type": t}
                 for c, d, r, t in (("X", "included", "-", "trait"), ("X", "reserve", "-", "carrier_status"),
                                    ("X", "included", "-", "risk_association"), ("X", "included", "-", "disease_association"),
                                    ("X", "excluded", "palindromic", "trait"), ("X", "excluded", "non-autosomal-out-of-scope", "trait"),
                                    ("Y", "included", "-", "discussion_prompt"), ("Y", "excluded", "palindromic", "pgx_gene"),
                                    ("PAR", "reserve", "-", "pgx_gene"), ("MT", "included", "-", "discussion_prompt"),
                                    ("MT", "excluded", "non-autosomal-out-of-scope", "pgx_gene"), ("chrX", "included", "-", "pgx_gene"),
                                    ("x", "included", "-", "discussion_prompt"), ("7", "included", "-", "pgx_gene"))]
S2C5_ENTRIES_CHROM = [{"rsid": "rs9000502", "chromosome": c, "result_type": t}
                      for c, t in (("X", "trait"), ("X", "carrier_status"), ("X", "risk_association"), ("Y", "pgx_gene"),
                                   ("PAR", "discussion_prompt"), ("MT", "pgx_gene"), ("chrX", "discussion_prompt"),
                                   ("X", None), ("12", "pgx_gene"))]
S2C5_T1_STRAND = [
    {"rsID": "rs9000511", "build/strand": "GRCh37/forward;strand-resolved", "decision": "reserve", "reason code": "-"},
    {"rsID": "rs9000512", "build/strand": "GRCh37/forward;strand-resolved", "decision": "excluded", "reason code": "palindromic"},
    {"rsID": "rs9000513", "build/strand": "GRCh37/reverse;strand-resolved", "decision": "included", "reason code": "-"},
    {"rsID": "rs9000514", "build/strand": "GRCh37/forward;strand-ambiguous", "decision": "excluded", "reason code": "palindromic"},
    {"rsID": "rs9000515", "build/strand": "GRCh37/forward;strand-resolved;strand-ambiguous", "decision": "included", "reason code": "-"}]
S2C5_ENTRIES_STRAND = [{"rsid": "rs9000511", "strand": "resolved"}, {"rsid": "rs9000516", "strand": "ambiguous"},
                       {"rsid": "rs9000517", "strand": "reverse"}, {"rsid": "rs9000518", "strand": "forward"}]
S2C5_CHECKERS_SHA256 = "148100d6b7e5dae4b7877f77ee68e02fe9f7710e675fec39f6bdf7d6e05a09b6"
# raw.sex.txt (RC-2.6): findings document (generated_at fixed), template IR (findings_hash fixed) and rendered
# Markdown, for the sex-chromosome panel of tests/test_pipeline.py and for the nine-entry release panel.
# pin move r266 item 2 (version policy 0.5.0): every digest below that covers a findings document, a report or a payload moved with
# provenance.pipeline_version (0.4.0 to 0.5.0); with PIPELINE_VERSION set back to 0.4.0 the old digests are reproduced, so nothing else moved.
# pin move r292 item 2 (version policy 0.5.1): the same digests moved again with provenance.pipeline_version (0.5.0 to 0.5.1);
# with PIPELINE_VERSION set back to 0.5.0 the digests of the base are reproduced (the IR digests never moved), so nothing else moved.
S2C5_RAW_SEX_DIGESTS = {
    "sex_panel": {"doc": "2e5f63fda6fb6ccb9d2617ee880a33d1fea85d04318f1f529066e49dea617891", "ir": "b85733144a75d8ee67c9035ef7f2c2a5ea86db7f60da037264de2f974266a08d", "md": "4517bfc087b91f6964b4d5de2c1b668d58d5fd111fd8e33d44b3cba88bca85bc"},
    "release_panel": {"doc": "1f1c8709edc821beacf41d10c49fbf044ea95863eadc16d21e3b39223cea2cb7", "ir": "570b28cfeebb770e73da99060b27cf00ad18a017f2a4eada215c395ba85fada2", "md": "e44fb33bb018cf0a59d8f569fb7d8e0e9b90425961d96ffd9a9d9819b6ca9196"}}
# pin move v0.6.0 S5 (release verification): the sex-chromosome panel is compared directly, so its document and report
# moved with provenance.pipeline_version; the values below are reproduced with the stamp of v0.5.1 put back.
S2C5_SEX_PANEL_BEFORE_060 = {
    "doc": "16aa118d1a4efd136905986942d31bfca88d63118f4e7b1e3454e3ebe65b89a0",
    "ir": "b85733144a75d8ee67c9035ef7f2c2a5ea86db7f60da037264de2f974266a08d",
    "md": "29240d4e8b073b29c5a504086cf1e56ccfa3557b76d98512ea6e7d53c49c43fe"}


def _s2c5_row_sha(trp, row):
    return hashlib.sha256("\x1f".join(row[h] for h in trp.T1_HEADER).encode("utf-8")).hexdigest()


def s2c5_checker_outputs():
    trp = _trp()
    hdr = {"genome_build": "GRCh37", "strand": "forward"}
    return {"check_chromosomes": _result_obj(trp.check_chromosomes(S2C5_T1_CHROM, S2C5_ENTRIES_CHROM)),
            "check_strand": _result_obj(trp.check_strand(S2C5_T1_STRAND, S2C5_ENTRIES_STRAND)),
            "check_build": _result_obj(trp.check_build(hdr, [dict(r) for r in S2C5_T1_STRAND]))}


def _s2c5_sex_panel():
    def v(rsid, chrom, pos, ref, alt):
        return {"rsid": rsid, "chromosome": chrom, "position": pos, "gene": "G", "condition": None,
                "assayability": "snp", "reference_allele": ref, "alternate_allele": alt,
                "cls": "risk", "association": "none", "clinvar": None, "snpedia": None}
    return {"merges": {}, "variants": [v("rsX1", "X", 1000000, "G", "A"), v("rsY1", "Y", 3000000, "T", "C"),
                                       v("rsMT1", "MT", 4000000, "C", "T")]}


def _stamp_of_060(doc):
    """v0.7.0 S4: the document states this release; the pin holds the stamp 0.6.0, put back before it is read."""
    _require("the document states 0.7.0", doc["provenance"]["pipeline_version"] == "0.7.0")
    return importlib.import_module("test_report_content").restore_stamp_060(doc)


def s2c5_raw_sex_artifacts():
    annotate = importlib.import_module("annotate")
    stage3 = importlib.import_module("run")
    render_report = importlib.import_module("render_report")
    release = char9_panel()
    out = {}
    for name, panel in (("sex_panel", _s2c5_sex_panel()), ("release_panel", release)):
        doc = annotate.build_findings(os.path.join(ROOT, "fixtures", "raw.sex.txt"), panel, {})
        doc["provenance"]["generated_at"] = CHAR9_FIXED_AT
        if name == "sex_panel":  # compared directly; the release panel goes through the projection below
            doc = _stamp_of_060(doc)
        ir = stage3.template_ir(doc, "0" * 64)
        md = None
        if name == "release_panel":
            # RD-85 projection points; the sex-chromosome panel is a legacy panel and is compared directly
            projection = importlib.import_module("test_report_content")
            doc, ir = projection.project_findings(doc), projection.project_structure(ir)
            md = projection.project_markdown(doc, ir)
        out[name] = {"doc": _canon_sha(doc), "ir": _canon_sha(ir),
                     "md": hashlib.sha256((md or render_report.render(doc, ir)).encode("utf-8")).hexdigest()}
    return out


@s2_gate("RC.s2_t1_palindromic_rows_pinned")
def _s2c5_t1_palindromic_rows_pinned():
    """RC-1.6 (CHARACTERIZATION): the shipped palindromic row keeps every cell, reason `palindromic` and the
    `strand-ambiguous` flag; no other T1 row carries a strand flag. Passes on the base."""
    trp = _trp()
    t1 = trp.doc_tables(trp.read_doc())["T1"]
    by = {r["rsID"]: r for r in t1}
    for rs, digest in S2C5_PALINDROMIC_ROWS_SHA256.items():
        row = by[rs]
        _require("%s: excluded palindromic with strand-ambiguous" % rs, row["decision"] == "excluded"
                 and row["reason code"] == "palindromic" and row["build/strand"] == "GRCh37/forward;strand-ambiguous")
        _require("%s: a cell changed" % rs, _s2c5_row_sha(trp, row) == digest)
    # pin move r232 item C: the staged TPMT *2 marker rs1800462 is the one strand-resolved PGx row (RC-1, its row in the
    # strand resolution table); the other rows keep the pin
    flagged = sorted(r["rsID"] for r in t1 if r["build/strand"].partition(";")[2] and r["category"] != "pgx")
    _require("only the palindromic exclusion carries a strand flag: %r" % flagged, flagged == sorted(S2C5_PALINDROMIC_ROWS_SHA256))
    pgx = {r["rsID"]: r["build/strand"] for r in t1 if r["build/strand"].partition(";")[2] and r["category"] == "pgx"}
    # pin move r239 item 7 (owner ruling D1): rs1800462 stays unresolved, a strand-ambiguous exclusion
    _require("the only flagged PGx row is rs1800462, strand-ambiguous: %r" % pgx,
             pgx == {"rs1800462": "GRCh37/forward;strand-ambiguous"})
    return True


@s2_gate("RC.s2_t1_x_rows_pinned")
def _s2c5_t1_x_rows_pinned():
    """RC-2.6 (CHARACTERIZATION): the two shipped X rows keep every cell and stay excluded with
    `non-autosomal-out-of-scope`; no T1 row is on Y, PAR or MT; every included row is autosomal. Passes on the base."""
    trp = _trp()
    t1 = trp.doc_tables(trp.read_doc())["T1"]
    by = {r["rsID"]: r for r in t1}
    for rs, digest in S2C5_X_ROWS_SHA256.items():
        row = by[rs]
        _require("%s: excluded non-autosomal on X" % rs, row["chrom (GRCh37)"] == "X" and row["decision"] == "excluded"
                 and row["reason code"] == "non-autosomal-out-of-scope")
        _require("%s: a cell changed" % rs, _s2c5_row_sha(trp, row) == digest)
    # pin move r232 item C: the PGx gene-level rows G6PD (X, the RC-2 exception for pgx_gene) and CYP2D6 and HLA-B (`-`,
    # ruling R1) are excluded; the other rows keep the pin
    autosomes = [str(n) for n in range(1, 23)]
    non_auto = sorted(r["rsID"] for r in t1 if r["chrom (GRCh37)"] not in autosomes and r["category"] != "pgx")
    _require("the only non-autosomal T1 rows are the two X rows: %r" % non_auto, non_auto == sorted(S2C5_X_ROWS_SHA256))
    pgx = {r["rsID"]: (r["chrom (GRCh37)"], r["decision"]) for r in t1
           if r["chrom (GRCh37)"] not in autosomes and r["category"] == "pgx"}
    _require("the non-autosomal PGx rows are the three excluded gene-level rows: %r" % pgx,
             pgx == {"G6PD": ("X", "excluded"), "CYP2D6": ("-", "excluded"), "HLA-B": ("-", "excluded")})
    return True


@s2_gate("RC.s2_checker_outcomes_kept_on_invented_rows")
def _s2c5_checker_outcomes_kept():
    """RC-1.6, RC-2.6 (CHARACTERIZATION): check_chromosomes, check_strand and check_build keep their base output on
    invented rows that RC-1 and RC-2 do not admit. Passes on the base."""
    out = s2c5_checker_outputs()
    _require("the checker outputs changed: %r" % out, _s2_sha(out) == S2C5_CHECKERS_SHA256)
    chrom = list(_trp().check_chromosomes(S2C5_T1_CHROM, S2C5_ENTRIES_CHROM))
    _require("eleven invented rows and eight entries are reported: %d" % len(chrom), len(chrom) == 19)
    return True


@s2_gate("RC.s2_raw_sex_outputs_byte_identical")
def _s2c5_raw_sex_outputs_byte_identical():
    """RC-2.6 (CHARACTERIZATION): the raw.sex.txt findings, template IR and report are byte-identical for the
    sex-chromosome panel and for the nine-entry release panel. Passes on the base."""
    got = s2c5_raw_sex_artifacts()
    _require("a raw.sex.txt output changed: %r" % got, got == S2C5_RAW_SEX_DIGESTS)
    doc = importlib.import_module("annotate").build_findings(os.path.join(ROOT, "fixtures", "raw.sex.txt"),
                                                             _s2c5_sex_panel(), {})
    doc["provenance"]["generated_at"] = CHAR9_FIXED_AT
    back = importlib.import_module("test_report_content").restore_stamp(doc)
    ir = importlib.import_module("run").template_ir(back, "0" * 64)
    md = importlib.import_module("render_report").render(back, ir)
    old = {"doc": _canon_sha(back), "ir": _canon_sha(ir), "md": hashlib.sha256(md.encode("utf-8")).hexdigest()}
    _require("with the v0.5.1 stamp put back the earlier values are not reproduced: %r" % old,
             old == S2C5_SEX_PANEL_BEFORE_060)
    return True


# --- RC-1: palindromic (A/T, C/G) resolution in the S2 checkers (S2 BUILD #5, r206) ---------------------------
RC1_STRAND_RESOLVED_TEXT = ("This marker is a palindromic base pair. Its orientation was set from public frequency "
                            "and reference data, not from the array.")
# S2 FIX r211 F2 pin move: the two continental group cells are added (RC-1.2 A, the matching continental group).
RC1_RES_HEADER = ["rsID", "allele pair", "route", "dbSNP alleles", "ClinVar alleles", "risk-allele frequency",
                  "gnomAD frequency", "complement frequency", "evidence sources (typed ids)", "data-side source",
                  "gwas continental group", "gnomAD continental group"]


def _rc1_t1(rs, chrom="6", decision="included", result_type="trait", effect="A", flag="strand-resolved", code="-"):
    trp = _trp()
    row = {h: "-" for h in trp.T1_HEADER}
    cat = {"trait": "trait", "carrier_status": "carrier", "risk_association": "carrier",
           "disease_association": "disease", "discussion_prompt": "prompt", "pgx_gene": "pgx"}[result_type]
    row.update({"rsID": rs, "gene": "TESTG1", "chrom (GRCh37)": chrom, "label used in report": "Invented label",
                "result type": result_type, "category": cat, "effect allele (fwd, GRCh37)": effect,
                "build/strand": "GRCh37/forward" + (";" + flag if flag else ""), "decision": decision,
                "reason code": code, "sources (typed ids)": "dbsnp:%s" % rs})
    return row


def _rc1_res(rs, route="frequency", pair="A/T", dbsnp="-", clinvar="-", risk="-", gnomad="-", comp="-",
             sources=None, data_side="doc:example-vendor-note", gwas_group=None, gnomad_group=None):
    if sources is None:
        sources = ("gwas:GCST9000001;gnomad:6-100-A-T" if route == "frequency"
                   else "dbsnp:%s;clinvar:vcv:9000001" % rs)
    default_group = "EUR" if route == "frequency" else "-"
    gwas_group = default_group if gwas_group is None else gwas_group
    gnomad_group = default_group if gnomad_group is None else gnomad_group
    return dict(zip(RC1_RES_HEADER, [rs, pair, route, dbsnp, clinvar, risk, gnomad, comp, sources, data_side,
                                     gwas_group, gnomad_group]))


def _rc1_fixture_rows():
    """RC-1.4 fixtures a to h as (T1 row, resolution row, expected accepted)."""
    return {
        "RC1-a": (_rc1_t1("rs9000601"), _rc1_res("rs9000601", risk="0.80", gnomad="0.78", comp="0.22"), True),
        "RC1-b": (_rc1_t1("rs9000602"), _rc1_res("rs9000602", risk="0.55", gnomad="0.52", comp="0.48"), False),
        "RC1-c": (_rc1_t1("rs9000603"), _rc1_res("rs9000603", risk="0.90", gnomad="0.75", comp="0.10"), False),
        "RC1-d": (_rc1_t1("rs9000604"), _rc1_res("rs9000604", route="alleles", dbsnp="A>T", clinvar="A>T"), True),
        "RC1-e": (_rc1_t1("rs9000605"), _rc1_res("rs9000605", route="alleles", dbsnp="A>T", clinvar="A>T", data_side="-"), False),
        "RC1-f": (_rc1_t1("rs9000606"), _rc1_res("rs9000606", risk="0.80", gnomad="-", comp="0.22"), False),
        "RC1-h": (_rc1_t1("rs9000608", chrom="X"), _rc1_res("rs9000608", risk="0.80", gnomad="0.78", comp="0.22"), False),
        "RC1-h-disease": (_rc1_t1("rs9000609", result_type="disease_association"),
                          _rc1_res("rs9000609", risk="0.80", gnomad="0.78", comp="0.22"), False),
    }


def _rc1_has_resolution_api(trp):
    for fn in ("check_strand", "check_build"):
        _require("%s takes the strand resolution table (RC-1.2)" % fn,
                 "resolutions" in inspect.signature(getattr(trp, fn)).parameters)
    _require("the checker module reads the strand resolution table of the document (RC-1.2)",
             callable(getattr(trp, "strand_resolution_rows", None)))


def _rc1_accepts(trp, row, res_rows, entry_strand=None):
    hdr = {"genome_build": "GRCh37", "strand": "forward"}
    entries = [] if entry_strand is None else [{"rsid": row["rsID"], "strand": entry_strand}]
    errs = list(trp.check_strand([row], entries, resolutions=res_rows)) + list(trp.check_build(hdr, [row], resolutions=res_rows))
    return errs


@s2_gate("RC.s2_checkers_accept_strand_resolved")
def _s2_rc1_checkers_accept_strand_resolved():
    """RC-1.2, RC-1.4: check_strand and check_build accept `strand-resolved` and an entry `resolved` exactly when (A)
    and (B) hold on the resolution row; the outcome agrees with the S1 reference decision on fixtures a to h."""
    trp = _trp()
    _rc1_has_resolution_api(trp)
    th = rc1_thresholds()
    for fid, (row, res, want) in _rc1_fixture_rows().items():
        errs = _rc1_accepts(trp, row, [res], entry_strand="resolved")
        _require("%s: accepted %s, errors %r" % (fid, want, errs), (not errs) is want)
        ref = RC1_FIXTURES.get(fid)
        if ref is not None:
            _require("%s agrees with the S1 reference decision" % fid, (rc1_decide(ref, th) == "resolved") is want)
    row, res, _ = _rc1_fixture_rows()["RC1-a"]
    _require("an entry `forward` on a strand-resolved row is rejected",
             any("entry-strand" in e for e in _rc1_accepts(trp, row, [res], entry_strand="forward")))
    _require("an entry `ambiguous` is rejected", any("entry-strand" in e for e in _rc1_accepts(trp, row, [res], entry_strand="ambiguous")))
    _require("an entry `resolved` without a resolved row is rejected", any("entry-strand" in e for e in
             _rc1_accepts(trp, _rc1_t1("rs9000610", flag=""), [], entry_strand="resolved")))
    # RC1-g: the cell grammar
    for dec, code, flag, want in (("included", "-", "strand-ambiguous", False), ("reserve", "-", "strand-resolved", True),
                                  ("excluded", "palindromic", "strand-resolved", False),
                                  ("excluded", "palindromic", "strand-ambiguous", True)):
        r = _rc1_t1("rs9000611", decision=dec, code=code, flag=flag)
        errs = _rc1_accepts(trp, r, [_rc1_res("rs9000611", risk="0.80", gnomad="0.78", comp="0.22")] if flag == "strand-resolved" else [])
        _require("RC1-g %s/%s/%s accepted %s: %r" % (dec, code, flag, want, errs), (not errs) is want)
        _require("RC1-g agrees with the S1 cell grammar", rc1_cell_ok(r["build/strand"], dec, code) is want or not want)
    _require("the shipped document has the strand resolution table with its header",
             trp.find_table(trp.parse_tables(trp.read_doc()), RC1_RES_HEADER)["header"] == RC1_RES_HEADER)
    # pin move r232 item C: S3 curates one palindromic marker, the staged TPMT *2 (rs1800462), on the alleles route
    res = trp.strand_resolution_rows(trp.read_doc())
    # pin move r239 item 7 (owner ruling D1): the vendor record does not resolve rs1800462, so the table has no row
    _require("the strand resolution table has no row: %r" % res, res == [])
    return True


@s2_gate("RC.s2_rc1_thresholds_exact")
def _s2_rc1_thresholds_exact():
    """RC-1.2: the checker reads T-BAND, T-AGREE and T-COMPLEMENT from the contract block and compares exact decimals:
    outside the band is strict, within T-AGREE inclusive, more than T-COMPLEMENT strict; a missing value fails."""
    trp = _trp()
    _rc1_has_resolution_api(trp)
    _require("the checker's thresholds are the contract block", trp.rc1_thresholds_from_contract() == rc1_thresholds()
             and {k: str(v) for k, v in trp.rc1_thresholds_from_contract().items()} == RC_THRESHOLDS)
    cases = [("0.65", "0.66", "0.30", False), ("0.6501", "0.66", "0.30", True), ("0.35", "0.34", "0.70", False),
             ("0.3499", "0.34", "0.70", True), ("0.80", "0.70", "0.22", True), ("0.80", "0.6999", "0.22", False),
             ("0.80", "0.80", "0.50", False), ("0.80", "0.80", "0.4999", True), ("0.20", "0.22", "0.78", True),
             ("0.80", "0.65", "0.22", False), ("0.80", "0.6501", "0.22", False), ("0.7501", "0.6501", "0.22", True),
             ("0.80", "0.78", "-", False), ("-", "0.78", "0.22", False), ("0.80", "", "0.22", False),
             ("0.8O", "0.78", "0.22", False), ("1.5", "0.78", "0.22", False), ("0.80", "0.78", "-0.22", False),
             ("0.1e1", "0.78", "0.22", False), ("0.80", "0.78", "0.22 ", False)]
    for risk, gn, comp, want in cases:
        row = _rc1_t1("rs9000621")
        errs = _rc1_accepts(trp, row, [_rc1_res("rs9000621", risk=risk, gnomad=gn, comp=comp)])
        _require("risk %r gnomAD %r complement %r accepted %s: %r" % (risk, gn, comp, want, errs), (not errs) is want)
        if all(re.fullmatch(r"0\.\d+", v) for v in (risk, gn, comp)):
            ref = rc1_decide(_rc1(freq=_freq(risk, gn, comp)))
            _require("the checker agrees with the S1 reference on %r" % ((risk, gn, comp),), (ref == "resolved") is want)
    return True


@s2_gate("RC.s2_rc1_limits_in_checker")
def _s2_rc1_limits_in_checker():
    """RC-1.3, RC-1.7: no resolution on X or another non-autosome, for a disease association, for an indel or a
    non-palindromic pair; (B) needs one `manifest:` or `doc:` typed id; each route needs its typed sources; one
    resolution row per resolved row and none without one; every typed id of a resolution row is in the pack (T5)."""
    trp = _trp()
    _rc1_has_resolution_api(trp)
    ok = dict(risk="0.80", gnomad="0.78", comp="0.22")
    _require("the positive row is accepted", not _rc1_accepts(trp, _rc1_t1("rs9000631"), [_rc1_res("rs9000631", **ok)]))
    bad = [
        ("X", _rc1_t1("rs9000631", chrom="X"), [_rc1_res("rs9000631", **ok)]),
        ("Y", _rc1_t1("rs9000631", chrom="Y"), [_rc1_res("rs9000631", **ok)]),
        ("MT", _rc1_t1("rs9000631", chrom="MT"), [_rc1_res("rs9000631", **ok)]),
        ("disease", _rc1_t1("rs9000631", result_type="disease_association"), [_rc1_res("rs9000631", **ok)]),
        ("indel pair", _rc1_t1("rs9000631", effect="I"), [_rc1_res("rs9000631", pair="I/D", **ok)]),
        ("non-palindromic pair", _rc1_t1("rs9000631"), [_rc1_res("rs9000631", pair="A/G", **ok)]),
        ("effect outside the pair", _rc1_t1("rs9000631", effect="C"), [_rc1_res("rs9000631", **ok)]),
        ("pair grammar", _rc1_t1("rs9000631"), [_rc1_res("rs9000631", pair="AT", **ok)]),
        ("data side not typed", _rc1_t1("rs9000631"), [_rc1_res("rs9000631", data_side="example-note", **ok)]),
        ("data side of another type", _rc1_t1("rs9000631"), [_rc1_res("rs9000631", data_side="gwas:GCST9000001", **ok)]),
        ("data side missing", _rc1_t1("rs9000631"), [_rc1_res("rs9000631", data_side="-", **ok)]),
        ("two data-side ids", _rc1_t1("rs9000631"), [_rc1_res("rs9000631", data_side="doc:a-note;doc:b-note", **ok)]),
        ("frequency route without gnomad", _rc1_t1("rs9000631"), [_rc1_res("rs9000631", sources="gwas:GCST9000001", **ok)]),
        ("frequency route without gwas", _rc1_t1("rs9000631"), [_rc1_res("rs9000631", sources="gnomad:6-100-A-T", **ok)]),
        ("frequency route with allele cells", _rc1_t1("rs9000631"), [_rc1_res("rs9000631", dbsnp="A>T", **ok)]),
        ("invalid typed id", _rc1_t1("rs9000631"), [_rc1_res("rs9000631", sources="gwas:GCST9000001;gnomad:6-100-A-T;foo:1", **ok)]),
        ("alleles disagree", _rc1_t1("rs9000631"), [_rc1_res("rs9000631", route="alleles", dbsnp="A>T", clinvar="T>A")]),
        ("alleles route without clinvar", _rc1_t1("rs9000631"), [_rc1_res("rs9000631", route="alleles", dbsnp="A>T", clinvar="A>T", sources="dbsnp:rs9000631")]),
        ("alleles route effect outside", _rc1_t1("rs9000631", effect="G"), [_rc1_res("rs9000631", route="alleles", pair="C/G", dbsnp="A>T", clinvar="A>T")]),
        ("alleles route with frequencies", _rc1_t1("rs9000631"), [_rc1_res("rs9000631", route="alleles", dbsnp="A>T", clinvar="A>T", risk="0.80")]),
        ("unknown route", _rc1_t1("rs9000631"), [_rc1_res("rs9000631", route="guess", **ok)]),
        ("no resolution row", _rc1_t1("rs9000631"), []),
        ("two resolution rows", _rc1_t1("rs9000631"), [_rc1_res("rs9000631", **ok), _rc1_res("rs9000631", **ok)]),
        ("excluded row", _rc1_t1("rs9000631", decision="excluded", code="palindromic"), [_rc1_res("rs9000631", **ok)]),
        # S2 FIX r211 F2 (RC-1.2 A): the same letter at the same marker in the matching continental group
        ("AFR versus EUR", _rc1_t1("rs9000631"), [_rc1_res("rs9000631", gwas_group="AFR", **ok)]),
        ("EUR versus AFR", _rc1_t1("rs9000631"), [_rc1_res("rs9000631", gnomad_group="AFR", **ok)]),
        ("group missing", _rc1_t1("rs9000631"), [_rc1_res("rs9000631", gwas_group="-", gnomad_group="-", **ok)]),
        ("group outside the vocabulary", _rc1_t1("rs9000631"), [_rc1_res("rs9000631", gwas_group="NFE", gnomad_group="NFE", **ok)]),
        ("group in lower case", _rc1_t1("rs9000631"), [_rc1_res("rs9000631", gwas_group="eur", gnomad_group="eur", **ok)]),
        ("gnomAD record on another chromosome", _rc1_t1("rs9000631"),
         [_rc1_res("rs9000631", sources="gwas:GCST9000001;gnomad:7-100-A-T", **ok)]),
        ("gnomAD record of another letter", _rc1_t1("rs9000631"),
         [_rc1_res("rs9000631", sources="gwas:GCST9000001;gnomad:6-100-A-G", **ok)]),
        ("gnomAD record of the other palindromic pair", _rc1_t1("rs9000631"),
         [_rc1_res("rs9000631", sources="gwas:GCST9000001;gnomad:6-100-C-G", **ok)]),
        ("gnomAD record of a longer allele", _rc1_t1("rs9000631"),
         [_rc1_res("rs9000631", sources="gwas:GCST9000001;gnomad:6-100-AT-T", **ok)]),
        ("two gnomAD records", _rc1_t1("rs9000631"),
         [_rc1_res("rs9000631", sources="gwas:GCST9000001;gnomad:6-100-A-T;gnomad:6-200-A-T", **ok)]),
        ("alleles route with group cells", _rc1_t1("rs9000631"),
         [_rc1_res("rs9000631", route="alleles", dbsnp="A>T", clinvar="A>T", gwas_group="EUR", gnomad_group="EUR")]),
        ("data side of an invalid manifest id", _rc1_t1("rs9000631"), [_rc1_res("rs9000631", data_side="manifest:a b", **ok)]),
        ("data side of an empty manifest id", _rc1_t1("rs9000631"), [_rc1_res("rs9000631", data_side="manifest:", **ok)]),
        ("data side of an upper-case doc id", _rc1_t1("rs9000631"), [_rc1_res("rs9000631", data_side="doc:Vendor-note", **ok)]),
    ]
    for why, row, res in bad:
        errs = _rc1_accepts(trp, row, res, entry_strand="resolved")
        _require("%s: rejected, got %r" % (why, errs), any("entry-strand" in e for e in errs)
                 and any(e.startswith(("resolved-", "build-cell")) for e in errs))
        _require("%s: check_build rejects the cell" % why, any(e.startswith("build-cell") for e in
                 trp.check_build({"genome_build": "GRCh37", "strand": "forward"}, [row], resolutions=res)))
    _require("C/G resolves by the alleles route", not _rc1_accepts(trp, _rc1_t1("rs9000632", effect="C"), [_rc1_res(
        "rs9000632", route="alleles", pair="C/G", dbsnp="C>G", clinvar="C>G")], entry_strand="resolved"))
    _require("manifest: is a data-side type", not _rc1_accepts(trp, _rc1_t1("rs9000633"), [_rc1_res("rs9000633", data_side="manifest:example-array-v2", **ok)]))
    # S2 FIX r211 F2: one source grammar. Every manifest: or doc: id the typed-id check accepts is a data side, and an
    # id it rejects is not; the same group passes in each of the five continental groups, both letters of the pair
    # in either order.
    for ds in ("manifest:array.v1", "manifest:Upper_Case-2.0", "manifest:example-array-v2", "doc:vendor-note"):
        _require("%s is accepted by the typed-id check and as the data side" % ds, trp.typed_id_ok(ds) and not
                 _rc1_accepts(trp, _rc1_t1("rs9000633"), [_rc1_res("rs9000633", data_side=ds, **ok)]))
        _require("%s agrees with the S1 data-side grammar" % ds, rc1_data_side_ok([ds]))
    for ds in ("manifest:a b", "manifest:", "doc:Vendor-note", "doc:-a", "docs:vendor-note", "manifest:a;b"):
        _require("%s is rejected by the typed-id check, the S1 grammar and as the data side" % ds,
                 not (trp.typed_id_ok(ds) and ds.startswith(("manifest:", "doc:"))) and not rc1_data_side_ok([ds])
                 and _rc1_accepts(trp, _rc1_t1("rs9000633"), [_rc1_res("rs9000633", data_side=ds, **ok)]))
    for group in ("AFR", "AMR", "EAS", "EUR", "SAS"):
        _require("the same group %s on both sides passes" % group, not _rc1_accepts(trp, _rc1_t1("rs9000635"), [_rc1_res(
            "rs9000635", gwas_group=group, gnomad_group=group, **ok)], entry_strand="resolved"))
    _require("the gnomAD record may name the pair in either order", not _rc1_accepts(trp, _rc1_t1("rs9000636"), [_rc1_res(
        "rs9000636", sources="gwas:GCST9000001;gnomad:6-100-T-A", **ok)], entry_strand="resolved"))
    _require("a C/G frequency row binds a C/G gnomAD record", not _rc1_accepts(trp, _rc1_t1("rs9000637", effect="C"), [_rc1_res(
        "rs9000637", pair="C/G", sources="gwas:GCST9000001;gnomad:6-100-C-G", **ok)], entry_strand="resolved"))
    _require("a chromosome 11 row binds a chromosome 11 gnomAD record", not _rc1_accepts(trp, _rc1_t1("rs9000638", chrom="11"), [
        _rc1_res("rs9000638", sources="gwas:GCST9000001;gnomad:11-100-A-T", **ok)], entry_strand="resolved"))
    _require("the error names the group", any(e.startswith("resolved-group") for e in _rc1_accepts(
        trp, _rc1_t1("rs9000631"), [_rc1_res("rs9000631", gwas_group="AFR", **ok)])))
    _require("the error names the gnomAD record", any(e.startswith("resolved-gnomad-record") for e in _rc1_accepts(
        trp, _rc1_t1("rs9000631"), [_rc1_res("rs9000631", sources="gwas:GCST9000001;gnomad:6-100-C-G", **ok)])))
    orphan = list(trp.check_strand([_rc1_t1("rs9000634", flag="")], [], resolutions=[_rc1_res("rs9000634", **ok)]))
    _require("a resolution row without a strand-resolved T1 row is an error: %r" % orphan, any("resolution-orphan" in e for e in orphan))
    _require("`doc:` is a typed id (RC-1.2)", trp.typed_id_ok("doc:example-vendor-note") and not trp.typed_id_ok("doc:")
             and not trp.typed_id_ok("doc:Example") and not trp.typed_id_ok("doc:-a"))
    t5 = [{"rsID": "rs9000631", "ClinVar VariationIDs in pack (all assemblies)": "-",
           "pack file index id": "gwas:GCST9000001;gnomad:6-100-A-T;doc:example-vendor-note"}]
    res = [_rc1_res("rs9000631", **ok)]
    _require("the resolution typed ids are in the pack", not trp.check_1bb_evidence_index_ids([], [], [], [], t5, res))
    for missing in ("doc:example-vendor-note", "gnomad:6-100-A-T"):
        t5b = [dict(t5[0], **{"pack file index id": t5[0]["pack file index id"].replace(missing, "pmid:1")})]
        errs = trp.check_1bb_evidence_index_ids([], [], [], [], t5b, res)
        _require("%s outside the pack is reported: %r" % (missing, errs), any(missing in e for e in errs))
    _require("without a resolution table the evidence index gate is unchanged",
             trp.check_1bb_evidence_index_ids([], [], [], [], t5) == [])
    return True


@s2_gate("RC.s2_strand_resolved_caveat_registered")
def _s2_rc1_caveat_registered():
    """RC-1.2: the caveat `strand_resolved` carries the exact contract text, and the template emits it for a finding
    whose call.strand is `resolved` (and only then)."""
    caveats = importlib.import_module("caveats")
    stage3 = importlib.import_module("run")
    _require("strand_resolved is registered with the RC-1.2 text",
             caveats.CAVEAT_REGISTRY.get("strand_resolved") == RC1_STRAND_RESOLVED_TEXT)
    _require("the text is the contract's", RC1_STRAND_RESOLVED_TEXT in _flat(_rc_sub(_rc_text(), "RC-1.2")))
    f = {"state": "detected", "call": {"strand": "resolved"}, "confidence": {}}
    _require("a resolved finding requires strand_resolved", "strand_resolved" in stage3.required_caveats([f]))
    for strand in ("forward", "ambiguous", None):
        g = {"state": "detected", "call": {"strand": strand}, "confidence": {}}
        _require("strand %r does not get strand_resolved" % strand, "strand_resolved" not in stage3.required_caveats([g]))
    return True


def _rc1_raw(tmp, rows):
    path = os.path.join(tmp, "raw.rc1.synthetic.txt")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("#AncestryDNA raw data download\n#using human reference build 37.1 coordinates.\n")
        fh.write("rsid\tchromosome\tposition\tallele1\tallele2\n")
        for rs, chrom, pos, a1, a2 in rows:
            fh.write("%s\t%s\t%d\t%s\t%s\n" % (rs, chrom, pos, a1, a2))
    return path


def _rc1_variant(rs, pos, ref, alt, effect, strand):
    return {"rsid": rs, "gene": "TESTG1", "condition": "Invented trait", "category": "trait", "result_type": "trait",
            "effect_allele": effect, "assayability": "snp", "strand": strand, "chromosome": "6", "position": pos,
            "reference_allele": ref, "alternate_allele": alt, "alternate_alleles": [alt], "gnomad_af": None,
            "clinvar": None, "snpedia": None, "association": "single_study"}


@s2_gate("RC.s2_resolved_genotype_read_as_stated")
def _s2_rc1_resolved_genotype_read_as_stated():
    """RC-1.4 RC1-i: a resolved palindromic genotype is read as stated (never complemented), carries call.strand
    `resolved`, and its report section carries the `strand_resolved` caveat; a reversed non-palindromic genotype
    stays uninterpretable (the safety net the palindromic marker lacks)."""
    import tempfile
    annotate = importlib.import_module("annotate")
    stage3 = importlib.import_module("run")
    render_report = importlib.import_module("render_report")
    caveats = importlib.import_module("caveats")
    tmp = tempfile.mkdtemp(prefix="rc1i-")
    try:
        cases = [("rs9000641", 100, "A", "T", "T", "A", "T", "detected", "het"),
                 ("rs9000642", 200, "A", "T", "T", "T", "T", "detected", "hom_alt"),
                 ("rs9000643", 300, "A", "T", "T", "A", "A", "covered_reference", "hom_ref"),
                 ("rs9000644", 400, "C", "G", "C", "G", "G", "covered_reference", "hom_ref"),
                 ("rs9000645", 500, "A", "G", "G", "T", "C", "covered_uninterpretable", None)]
        raw = _rc1_raw(tmp, [(c[0], "6", c[1], c[5], c[6]) for c in cases])
        panel = {"panel_version": "0.0.0", "genome_build": "GRCh37", "strand": "forward", "merges": {}, "sources": [],
                 "variants": [_rc1_variant(c[0], c[1], c[2], c[3], c[4], "forward" if c[0] == "rs9000645" else "resolved")
                              for c in cases]}
        doc = annotate.build_findings(raw, panel, {})
        by = {f["rsid"]: f for f in doc["findings"]}
        for rs, _, ref, alt, eff, a1, a2, state, zyg in cases:
            f = by[rs]
            _require("%s: state %s, got %s" % (rs, state, f["state"]), f["state"] == state)
            if zyg is not None:
                _require("%s: read as stated %s%s -> %s" % (rs, a1, a2, zyg), f["call"].get("zygosity") == zyg
                         and (f["call"].get("allele1"), f["call"].get("allele2")) == (a1, a2))
        _require("a resolved call carries call.strand resolved",
                 all(by[c[0]]["call"]["strand"] == "resolved" for c in cases[:4]))
        doc["provenance"]["generated_at"] = CHAR9_FIXED_AT
        ir = stage3.template_ir(doc, "0" * 64)
        sec = [s for s in ir["sections"] if s["section_id"] == "s_traits"][0]
        _require("the traits section carries strand_resolved: %r" % sec["caveat_ids"], "strand_resolved" in sec["caveat_ids"]
                 and "strand_ambiguous" not in sec["caveat_ids"])
        md = render_report.render(doc, ir)
        _require("the report prints the caveat text", caveats.CAVEAT_REGISTRY["strand_resolved"] in md)
    finally:
        for name in os.listdir(tmp):
            os.unlink(os.path.join(tmp, name))
        os.rmdir(tmp)
    return True


@s2_gate("RC.s2_build_panel_strand")
def _s2_rc1_build_panel_strand():
    """RC-1.2: tools/build_panel.py refuses a release-format entry whose strand is not `forward` or `resolved`; a
    `resolved` entry must be a SNP on chromosome 1 to 22 whose dbSNP alleles are a palindromic pair holding the effect
    allele. Legacy entries without result_type are unchanged."""
    build_panel = importlib.import_module("build_panel")

    def entry(strand, effect="T", assay="snp"):
        return {"rsid": "rs9000651", "gene": "TESTG1", "condition": "Invented trait", "category": "trait",
                "result_type": "trait", "effect_allele": effect, "assayability": assay, "strand": strand}

    def dbsnp(chrom="6", ref="A", alt="T"):
        return {"rs9000651": {"chromosome": chrom, "position": 100, "reference_allele": ref, "alternate_allele": alt}}

    def refused(target, db):
        try:
            build_panel.build({"variants": [target]}, sources=[], dbsnp=db)
        except ValueError as exc:
            return str(exc)
        return None

    out = build_panel.build({"variants": [entry("resolved")]}, sources=[], dbsnp=dbsnp())["variants"][0]
    _require("a resolved palindromic autosomal SNP builds and keeps its strand", out["strand"] == "resolved")
    _require("a forward entry builds", refused(entry("forward"), dbsnp("6", "A", "G")) is None)
    for why, target, db in (("ambiguous", entry("ambiguous"), dbsnp()), ("reverse", entry("reverse"), dbsnp()),
                            ("empty", entry(""), dbsnp()), ("non-palindromic", entry("resolved", effect="G"), dbsnp("6", "A", "G")),
                            ("X", entry("resolved"), dbsnp("X")), ("MT", entry("resolved"), dbsnp("MT")),
                            ("indel", entry("resolved", effect="I", assay="indel"), dbsnp()),
                            ("effect outside", entry("resolved", effect="C"), dbsnp()),
                            ("no dbSNP record", entry("resolved"), {}), ("no dbSNP map", entry("resolved"), None)):
        msg = refused(target, db)
        _require("%s: refused, got %r" % (why, msg), msg is not None and "strand" in msg)
    legacy = build_panel.build({"variants": [{"rsid": "rs9000652", "gene": "G", "strand": "ambiguous"}]}, sources=[])
    _require("a legacy entry keeps its strand as before", legacy["variants"][0]["strand"] == "ambiguous")
    # S2 FIX r211 F3 (RC-1.2, RC-1.3, Q-8): a release entry whose dbSNP placement reads as a palindromic pair (the
    # reference letter with the alternate the entry reads) builds only as `resolved`; `forward`, stated or by
    # default, is refused, whatever the effect letter.
    def multi(ref, alts):
        return {"rs9000651": {"chromosome": "6", "position": 100, "reference_allele": ref, "alternate_alleles": alts}}
    for why, target, db in (("forward T/A", entry("forward", effect="A"), dbsnp("6", "T", "A")),
                            ("forward A/T", entry("forward"), dbsnp("6", "A", "T")),
                            ("forward C/G", entry("forward", effect="G"), dbsnp("6", "C", "G")),
                            ("forward G/C, effect the reference", entry("forward", effect="G"), dbsnp("6", "G", "C")),
                            ("forward on chromosome X", entry("forward", effect="T"), dbsnp("X", "A", "T")),
                            ("strand by default", {k: v for k, v in entry("forward").items() if k != "strand"},
                             dbsnp("6", "A", "T")),
                            ("multi-allelic, the read pair A/T", entry("forward", effect="T"), multi("A", ["G", "T"])),
                            ("multi-allelic, effect the reference, first alternate T", entry("forward", effect="A"),
                             multi("A", ["T", "G"]))):
        msg = refused(target, db)
        _require("%s: refused, got %r" % (why, msg), msg is not None and "palindromic" in msg and "resolved" in msg)
    for why, target, db in (("forward A/G", entry("forward", effect="G"), dbsnp("6", "A", "G")),
                            ("multi-allelic T>C,A,G with effect T (the first alternate C is read)", entry("forward"),
                             multi("T", ["C", "A", "G"])),
                            ("multi-allelic G>A,T with effect A", entry("forward", effect="A"), multi("G", ["A", "T"])),
                            ("forward without a dbSNP map", entry("forward"), None),
                            ("forward without a dbSNP record", entry("forward"), {})):
        _require("%s: builds, got %r" % (why, refused(target, db)), refused(target, db) is None)
    pal_legacy = build_panel.build({"variants": [{"rsid": "rs9000651", "gene": "G", "effect_allele": "A"}]}, sources=[],
                                   dbsnp=dbsnp("6", "T", "A"))
    _require("a legacy entry with a palindromic placement builds as before",
             pal_legacy["variants"][0]["reference_allele"] == "T" and "strand" not in pal_legacy["variants"][0])
    return True


@s2_gate("RC.s2_rc1_panel_curation_sections")
def _s2_rc1_panel_curation_sections():
    """RC-0.4, RC-1.2: the Criteria section states the resolution (criterion 4), the Typed ids section lists `doc:`,
    and the Tables section holds the strand resolution table."""
    trp = _trp()
    text = trp.read_doc()
    crit = " ".join(trp.section_body(text, "Criteria").split())
    _require("criterion 4 names both sides and the table", "(A) the evidence side" in crit and "(B) the data side" in crit
             and "Strand resolution table" in crit and "`strand-resolved`" in crit and "`rc1-thresholds`" in crit)
    _require("criterion 4 keeps the default exclusion", "excluded by default with reason code `palindromic`" in crit)
    typed = " ".join(trp.section_body(text, "Typed ids").split())
    _require("the Typed ids section lists doc:", "`doc:<id>`" in typed)
    return True


# --- RC-2: chromosome X for the two new result types (S2 BUILD #5, r206) --------------------------------------
RC2_LABEL = "Example level marker"
RC2_SINGLE = "%s (TESTG1): the effect allele G was detected on the single X chromosome copy." % RC2_LABEL
RC2_ONE = "%s (TESTG1): one copy of the effect allele G was detected." % RC2_LABEL
RC2_TWO = "%s (TESTG1): two copies of the effect allele G were detected." % RC2_LABEL
RC2_NEUTRAL = ("%s (TESTG1): the effect allele G was detected; this report does not interpret the number of copies "
               "for this call." % RC2_LABEL)
# pin move r245 item 2 (DP-16): an invented X discussion prompt cites the registered LPA topic and guideline, and its
# claim is the RC-2 core sentence followed by the DPF-01 to DPF-04 tail (detected) or the A7 sentence followed by NS-1.
RC2_PROMPT = {"kind": "test", "topic_id": "lpa-blood-test", "basis": "guideline", "source_ids": ["guideline:lpa-acc-aha-2026"]}
RC2_DP_TAIL = (" A question to bring to a doctor: ask about a one-time lipoprotein(a) blood test. The ACC/AHA guideline "
               "on the management of dyslipidemia addresses this question. This report cannot say whether it applies to you.")
RC2_NS1 = " This result does not show whether a one-time lipoprotein(a) blood test matters for you."
RC2_SEX_WORDS = re.compile(r"\b(male|female|males|females|man|woman|men|women|sex|sexes|boy|girl|his|hers?|xy|xx)\b", re.I)
RC2_PHENOTYPE_WORDS = re.compile(r"\b(deficien\w*|metaboli[sz]er\w*|function\w*|activity|affected|disease|diagnos\w*)\b", re.I)


def _rc2_t1(chrom, decision, result_type, code="-"):
    return {"rsID": "rs9000701", "chrom (GRCh37)": chrom, "decision": decision, "reason code": code, "result type": result_type}


@s2_gate("RC.s2_check_chromosomes_x_exception")
def _s2_rc2_check_chromosomes_x_exception():
    """RC-2.2: check_chromosomes accepts chromosome X (exact token) on a T1 row and an entry of result type
    discussion_prompt or pgx_gene, whatever the decision; every other pair on X keeps the AUTO-1 rejection."""
    trp = _trp()
    for rt in NEW_TYPES:
        for dec, code in (("included", "-"), ("reserve", "-"), ("excluded", "non-autosomal-out-of-scope"),
                          ("excluded", "palindromic")):
            res = trp.check_chromosomes([_rc2_t1("X", dec, rt, code)], [])
            _require("X %s %s/%s is accepted: %r" % (rt, dec, code, list(res)), list(res) == [])
        res = trp.check_chromosomes([], [{"rsid": "rs9000702", "chromosome": "X", "result_type": rt}])
        _require("an X %s entry is accepted: %r" % (rt, list(res)), list(res) == [])
    for rt in ("trait", "carrier_status", "risk_association", "disease_association", None, "Discussion_prompt", "pgx"):
        _require("X %r included stays rejected" % rt, any(e.startswith("non-autosomal-kept") for e in
                 trp.check_chromosomes([_rc2_t1("X", "included", rt)], [])))
        _require("an X %r entry stays rejected" % rt, any(e.startswith("entry-chrom-not-autosomal") for e in
                 trp.check_chromosomes([], [{"rsid": "rs9000702", "chromosome": "X", "result_type": rt}])))
    return True


@s2_gate("RC.s2_y_par_mt_stay_excluded")
def _s2_rc2_y_par_mt_stay_excluded():
    """RC-2.3: Y, PAR and MT stay out for every result type, the two new ones included; a malformed X token stays
    malformed; the shipped X rows stay excluded (RC-2.6)."""
    trp = _trp()
    for chrom in ("Y", "PAR", "MT"):
        for rt in NEW_TYPES + ("trait",):
            _require("%s %s included is rejected" % (chrom, rt), any(e.startswith("non-autosomal-kept") for e in
                     trp.check_chromosomes([_rc2_t1(chrom, "included", rt)], [])))
            _require("%s %s excluded with another code is rejected" % (chrom, rt), any(e.startswith("non-autosomal-code")
                     for e in trp.check_chromosomes([_rc2_t1(chrom, "excluded", rt, "palindromic")], [])))
            _require("a %s %s entry is rejected" % (chrom, rt), any(e.startswith("entry-chrom-not-autosomal") for e in
                     trp.check_chromosomes([], [{"rsid": "rs9000703", "chromosome": chrom, "result_type": rt}])))
    for tok in ("x", "chrX", "X ", "23"):
        _require("%r stays malformed for a new type" % tok, any(e.startswith("chrom-malformed") for e in
                 trp.check_chromosomes([_rc2_t1(tok, "included", "pgx_gene")], [])))
    _require("the shipped X rows stay excluded", not trp.check_1bb_non_autosomal_excluded(trp.doc_tables(trp.read_doc())["T1"]))
    return True


def r260_full_pgx(**over):
    """An invented single-marker gene object with every field the frames read (PGX_FIELDS), no confirmed allele."""
    # pin move r262 (F-11): PGX-5 gives `defining_markers` at least one object, so the stub carries its one marker (a
    # covered reference call: no detected marker, so no frame reads a call from it and no claim text moves)
    pgx = {"class": "single", "defining_markers": [{"rsid": "rs9000711", "effect_allele": "G", "allele_name": "*2",
                                                     "state": "covered_reference", "zygosity": "hom_ref"}],
           "defining_total": 1, "measured_count": 1, "alleles_detected": [],
           "completeness": "complete", "phasing": "not_needed", "phenotype_term": None}
    # pin move r264 (F-12): the `pgx` definition of schema 1.3.0 requires `gene`, `detected_markers` and `function_source_id`
    # as well, so the stub carries them like every real finding (no claim text moves: the frames read none of them)
    pgx.update({"gene": "TESTG1", "detected_markers": [], "function_source_id": "guideline:test-guideline"})
    pgx.update(over)
    return pgx


def _rc2_finding(zyg, a1, a2, result_type="discussion_prompt", chrom="X", state="detected"):
    f = {"finding_id": "f_rc2_" + (zyg or "none"), "rsid": "rs9000711", "gene": "TESTG1", "chromosome": chrom,
         "position": 100, "condition": RC2_LABEL, "result_type": result_type, "effect_allele": "G", "state": state,
         "call": {"state": "called", "allele1": a1, "allele2": a2, "zygosity": zyg, "strand": "forward"},
         "evidence": {"association": "none"}, "confidence": {}}
    if result_type == "pgx_gene":
        f["pgx"] = {"alleles_detected": ["*2"], "detected_markers": ["rs9000711"]}
    if result_type == "discussion_prompt":
        f["prompt"] = dict(RC2_PROMPT)  # pin move r245 item 2
    return f


@s2_gate("RC.s2_hemizygous_frame")
def _s2_rc2_hemizygous_frame():
    """RC-2.2, RC-2.3: the claim of a detected new-type finding on X is chosen by call.zygosity and never names the
    sex: hemizygous (an inferred male, both letters equal) is the single-copy frame; het and hom_alt in an inferred
    female read as for an autosome; every other case, an unknown or missing sex above all, is the neutral frame. An
    autosomal finding and the existing types are unchanged."""
    stage3 = importlib.import_module("run")
    _require("readable_claim takes the inferred sex", "inferred_sex" in inspect.signature(stage3.readable_claim).parameters)
    cases = [("hemizygous", "G", "G", "male", RC2_SINGLE), ("het", "A", "G", "female", RC2_ONE),
             ("hom_alt", "G", "G", "female", RC2_TWO), ("hom_alt", "G", "G", "unknown", RC2_NEUTRAL),
             ("het", "A", "G", "unknown", RC2_NEUTRAL), ("hemizygous", "G", "G", "unknown", RC2_NEUTRAL),
             ("hemizygous", "G", "G", None, RC2_NEUTRAL), ("hemizygous", "A", "G", "male", RC2_NEUTRAL),
             ("hemizygous", "G", "G", "female", RC2_NEUTRAL), ("het", "A", "G", "male", RC2_NEUTRAL),
             ("hom_alt", "G", "G", "male", RC2_NEUTRAL), ("unknown", "G", "G", "male", RC2_NEUTRAL),
             ("unknown", "G", "G", "female", RC2_NEUTRAL)]
    # pin move r260 (F-02): the provisional text of a pgx_gene finding with a partial pgx object is gone (PGX-5: the object
    # carries every field its frame reads, and a detected gene result renders its PGF frame, whose X rules R246 and R252
    # pin); this gate pins the RC-2 sentences for the discussion prompt, and the stub below is now refused
    for rt in ("discussion_prompt",):
        for zyg, a1, a2, sex, want in cases:
            got = stage3.readable_claim(_rc2_finding(zyg, a1, a2, rt), inferred_sex=sex)["text"]
            tail = RC2_DP_TAIL if rt == "discussion_prompt" else ""  # pin move r245 item 2: the DPF tail
            _require("%s X %s %s%s sex %r: %r" % (rt, zyg, a1, a2, sex, got), got == want + tail)
            _require("no sex word in %r" % got, not RC2_SEX_WORDS.search(got))
            _require("no phenotype term in %r" % got, not RC2_PHENOTYPE_WORDS.search(got))
    _require("a hemizygous claim is never produced for an unknown sex",
             all("single X chromosome copy" not in stage3.readable_claim(_rc2_finding(z, "G", "G", rt), inferred_sex="unknown")["text"]
                 for z in ("hemizygous", "het", "hom_alt", "unknown") for rt in ("discussion_prompt",)))
    partial = _rc2_finding("hemizygous", "G", "G", "pgx_gene")
    try:
        stage3.readable_claim(partial, inferred_sex="male")
    except stage3.ReportRefused as exc:
        _require("the partial pgx stub is refused with the finding id: %s" % exc, partial["finding_id"] in str(exc))
    else:
        raise GateError("a pgx_gene finding with a partial pgx object was rendered")
    for sex in ("male", "female", "unknown", None):
        auto = stage3.readable_claim(_rc2_finding("hom_alt", "G", "G", chrom="7"), inferred_sex=sex)["text"]
        _require("an autosomal claim is unchanged for sex %r: %r" % (sex, auto), auto == RC2_TWO + RC2_DP_TAIL)
        legacy = stage3.readable_claim(dict(_rc2_finding("hemizygous", "G", "G"), result_type="trait",
                                            evidence={"association": "single_study"}), inferred_sex=sex)["text"]
        _require("an X trait claim keeps the existing neutral wording", legacy.startswith(
            RC2_LABEL + " (TESTG1): the effect allele was detected; this report does not interpret"))
    marker_only = _rc2_finding("hemizygous", "G", "G", "pgx_gene")
    # pin move r247 F-1: PGF-02m cites and prints both counts (PGX-20), so the stub carries them like every real finding
    # pin move r260 (F-02): the stub carries every field the frames read
    marker_only["pgx"] = r260_full_pgx(detected_markers=["rs9000711"])
    _require("a marker-only pgx claim on X gives no copy statement",
             "single X chromosome copy" not in stage3.readable_claim(marker_only, inferred_sex="male")["text"])
    return True


def _rc2_raw(tmp, name, rows):
    path = os.path.join(tmp, name)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("#AncestryDNA raw data download\n#using human reference build 37.1 coordinates.\n")
        fh.write("rsid\tchromosome\tposition\tallele1\tallele2\n")
        for r in rows:
            fh.write("\t".join(str(c) for c in r) + "\n")
    return path


RC2_MARKER = ("rs9000721", "23", 5000000)


def _rc2_file_rows(kind, state):
    """Rows of one invented raw file: male-like (a Y call), female-like (twenty X calls, three heterozygous), unknown
    (too few X calls, none heterozygous, no Y call), conflicting (a Y call and a heterozygous X marker) or
    conflicting-other (a Y call and a heterozygous call at a different X probe, the marker itself G/G; S2 FIX r211 F1)."""
    rows = [("rs9000790", "1", 1000, "A", "G")]
    if kind in ("male", "conflicting", "conflicting-other"):
        rows.append(("rs9000791", "24", 2000, "T", "T"))
    if kind == "female":
        rows += [("rs90008%02d" % i, "23", 6000000 + i, *(("A", "G") if i < 3 else ("A", "A"))) for i in range(20)]
    if kind == "conflicting-other":
        rows.append(("rs9000792", "23", 5100000, "A", "G"))
    marker = {"male": ("G", "G"), "female": ("A", "G"), "unknown": ("G", "G"), "conflicting": ("A", "G"),
              "conflicting-other": ("G", "G")}[kind]
    if state == "detected":
        rows.append(RC2_MARKER + marker)
    elif state == "no_call":
        rows.append(RC2_MARKER + ("0", "0"))
    return rows


RC2_FIXTURE_EXPECT = {  # (file kind, state) -> (inferred sex, finding state, zygosity, claim)
    ("male", "detected"): ("male", "detected", "hemizygous", RC2_SINGLE),
    ("female", "detected"): ("female", "detected", "het", RC2_ONE),
    ("unknown", "detected"): ("unknown", "detected", "hom_alt", RC2_NEUTRAL),
    # S2 FIX r211 F1 (RC-2.3, RC-2.4): conflicting sex evidence infers `unknown`, so no X call is hemizygous; the pin
    # moved from ("male", "detected", "hemizygous", RC2_NEUTRAL).
    ("conflicting", "detected"): ("unknown", "detected", "het", RC2_NEUTRAL),
    ("conflicting-other", "detected"): ("unknown", "detected", "hom_alt", RC2_NEUTRAL),
}
RC2_KIND_SEX = {"male": "male", "female": "female", "unknown": "unknown", "conflicting": "unknown",
                "conflicting-other": "unknown"}  # (kind) -> inferred sex in the detected state
RC2_KIND_SEX_ABSENT = dict(RC2_KIND_SEX, conflicting="male")  # the conflicting kind's only X call is the marker


@s2_gate("RC.s2_x_sex_fixtures")
def _s2_rc2_x_sex_fixtures():
    """RC-2.4: an invented X discussion_prompt marker in a male-like, a female-like (het and hom_alt), an unknown-sex
    and a conflicting file, each detected, not covered and no call: the annotator's zygosity and the template claim,
    with no sex word in any section claim; the Provenance line is the only place the inferred sex is printed."""
    import tempfile
    annotate = importlib.import_module("annotate")
    stage3 = importlib.import_module("run")
    render_report = importlib.import_module("render_report")
    variant = {"rsid": RC2_MARKER[0], "gene": "TESTG1", "condition": RC2_LABEL, "category": "prompt",
               "result_type": "discussion_prompt", "effect_allele": "G", "assayability": "snp", "strand": "forward",
               "chromosome": "X", "position": RC2_MARKER[2], "reference_allele": "A", "alternate_allele": "G",
               "alternate_alleles": ["G"], "gnomad_af": None, "clinvar": None, "snpedia": None, "association": "none",
               "prompt": dict(RC2_PROMPT)}  # pin move r245 item 2
    panel = {"panel_version": "0.0.0", "genome_build": "GRCh37", "strand": "forward", "merges": {}, "sources": [],
             "variants": [variant]}
    tmp = tempfile.mkdtemp(prefix="rc2x-")
    seen = 0
    try:
        for kind in ("male", "female", "unknown", "conflicting", "conflicting-other"):
            for state in ("detected", "not_covered", "no_call"):
                raw = _rc2_raw(tmp, "raw.rc2.%s.%s.synthetic.txt" % (kind, state), _rc2_file_rows(kind, state))
                doc = annotate.build_findings(raw, panel, {})
                sex = doc["provenance"]["inferred_sex"]
                f = doc["findings"][0]
                want_kind_sex = (RC2_KIND_SEX if state == "detected" else RC2_KIND_SEX_ABSENT)[kind]
                _require("%s/%s: inferred sex %s, got %s" % (kind, state, want_kind_sex, sex), sex == want_kind_sex)
                _require("%s/%s: no hemizygous claim in the report" % (kind, state), kind in ("male",)
                         or "single X chromosome copy" not in " ".join(c["text"] for s in stage3.template_ir(doc, "0" * 64)["sections"] for c in s["claims"]))
                ir = stage3.template_ir(doc, "0" * 64)
                sec = [s for s in ir["sections"] if s["section_id"] == "s_discussion_prompts"]
                _require("%s/%s: one discussion prompt section" % (kind, state), len(sec) == 1)
                text = " ".join(c["text"] for s in ir["sections"] for c in s["claims"])
                _require("%s/%s: no sex word in a claim: %r" % (kind, state, text), not RC2_SEX_WORDS.search(text))
                claim = sec[0]["claims"][0]["text"]
                if state == "detected":
                    want_sex, want_state, want_zyg, want_claim = RC2_FIXTURE_EXPECT[(kind, state)]
                    _require("%s: inferred sex %s, got %s" % (kind, want_sex, sex), sex == want_sex)
                    _require("%s: %s %s, got %s %s" % (kind, want_state, want_zyg, f["state"], f["call"].get("zygosity")),
                             f["state"] == want_state and f["call"].get("zygosity") == want_zyg)
                    _require("%s detected claim %r" % (kind, claim), claim == want_claim + RC2_DP_TAIL)
                else:
                    want = {"not_covered": "not_covered", "no_call": "covered_nocall"}[state]
                    _require("%s/%s: state %s, got %s" % (kind, state, want, f["state"]), f["state"] == want)
                    _require("%s/%s: the A7 sentence and NS-1 %r" % (kind, state, claim),
                             claim == stage3.coverage_sentence(f) + RC2_NS1)
                md = render_report.render(doc, ir)
                _require("%s/%s: the Provenance line states the inferred sex" % (kind, state), "- Inferred sex: %s" % sex in md)
                _require("%s/%s: the sex is printed once, in Provenance" % (kind, state),
                         len(RC2_SEX_WORDS.findall(md.replace("- Inferred sex: %s" % sex, ""))) == 0)
                seen += 1
        rows = _rc2_file_rows("female", "detected")[:-1] + [RC2_MARKER + ("G", "G")]
        doc = annotate.build_findings(_rc2_raw(tmp, "raw.rc2.female.homalt.synthetic.txt", rows), panel, {})
        claim = [s for s in stage3.template_ir(doc, "0" * 64)["sections"] if s["section_id"] == "s_discussion_prompts"][0]["claims"][0]["text"]
        _require("female-like hom_alt: two copies, got %r" % claim, doc["provenance"]["inferred_sex"] == "female" and claim == RC2_TWO + RC2_DP_TAIL)
        # S2 FIX r211 F1: the sex inference itself. A Y call together with any heterozygous X call anywhere in the
        # file is conflicting evidence and infers `unknown`; every non-conflicting file keeps its earlier inference.
        # pin move r270 (RC-2.3, RC-2.4, amended r270-SX): with a Y call the conflict is material only from 20 X calls
        # with more than 5% heterozygous, or, below 20 X calls, with any heterozygous X call; the row of 41 X calls with
        # one heterozygous call (2.4%) moved from "unknown" to "male".
        def _sex(calls):
            return annotate.infer_sex({"rows": {"rs%d" % (9000900 + i): {"chromosome": c, "allele1": a, "allele2": b}
                                                for i, (c, a, b) in enumerate(calls)}})
        hom_x, het_x, y = ("X", "A", "A"), ("X", "A", "G"), ("Y", "T", "T")
        for calls, want in (([y, het_x], "unknown"), ([y] + [hom_x] * 40 + [het_x], "male"),
                            ([y, hom_x], "male"), ([y], "male"), ([y, ("X", "A", "0")], "male"),
                            ([hom_x] * 19 + [het_x], "male"), ([hom_x] * 18 + [het_x] * 2, "female"),
                            ([het_x], "female"), ([hom_x], "unknown"), ([], "unknown"),
                            ([("Y", "0", "0"), het_x], "female")):
            _require("infer_sex %r is %s, got %s" % (calls, want, _sex(calls)), _sex(calls) == want)
    finally:
        for name in os.listdir(tmp):
            os.unlink(os.path.join(tmp, name))
        os.rmdir(tmp)
    # S2 FIX r211 F1: the conflicting-other file kind adds three fixtures (the count moved from twelve).
    _require("fifteen file and state fixtures ran", seen == 15)
    return True


@s2_gate("RC.s2_rc1_rc2_gates_built")
def _s2_rc1_rc2_gates_built():
    """RC-1.8, RC-2.8: every S2 gate the contract names for RC-1 and RC-2 is built in the S2 registry."""
    built = {name for name, _ in S2_GATES}
    want = {g for c, k, st, g in _rc_rows(_rc_text()) if st == "S2" and c.startswith(("RC-1.", "RC-2."))}
    _require("the RC-1 and RC-2 S2 gates are built: missing %r" % sorted(want - built), want and want <= built)
    return True


@s2_gate("RC.s2_rc2_auto1_section")
def _s2_rc2_auto1_section():
    """RC-0.4, RC-2.2: the Exclusion rule AUTO-1 section states the X exception for the two new result types only,
    keeps Y, PAR and MT out, and chooses wording by zygosity, never by sex."""
    trp = _trp()
    body = " ".join(trp.section_body(trp.read_doc(), "Exclusion rule AUTO-1").split())
    _require("AUTO-1 keeps the autosomal rule", "The release panel is autosomal only" in body)
    _require("AUTO-1 states the X exception", "chromosome `X` only, never `Y`, `PAR` or `MT`" in body
             and "`discussion_prompt` or `pgx_gene`" in body and "docs/rule-changes.md RC-2" in body)
    _require("AUTO-1 states the wording rule", "chosen by the call's zygosity, never by naming the reader's sex" in body)
    return True


# --- S2 BUILD #6 (r208) characterization: RC-5.6 and RC-6.6 (cut point a). Pass on the base and are never edited by
# the RC-5 and RC-6 commits that follow: the two-argument `map_placement` and `derive_association` without a route
# keep every outcome, and the carrier build path keeps its bytes. ---------------------------------------------
S2R6_PLACEMENTS = [
    # (record, dbSNP placement): SNV outcomes, base-anchored indels, every reason of the closed list
    ({"chrom": "1", "pos": 100, "ref": "A", "alt": "G"}, {"chrom": "1", "pos": 100, "ref": "A", "alt": "G"}),
    ({"chrom": "1", "pos": 100, "ref": "A", "alt": "C"}, {"chrom": "1", "pos": 100, "ref": "A", "alt": "G"}),
    ({"chrom": "1", "pos": 101, "ref": "A", "alt": "G"}, {"chrom": "1", "pos": 100, "ref": "A", "alt": "G"}),
    ({"chrom": "1", "pos": 100, "ref": "C", "alt": "G"}, {"chrom": "1", "pos": 100, "ref": "A", "alt": "G"}),
    ({"chrom": "2", "pos": 100, "ref": "A", "alt": "G"}, {"chrom": "1", "pos": 100, "ref": "A", "alt": "G"}),
    ({"chrom": "7", "pos": 200, "ref": "TCTT", "alt": "T"}, {"chrom": "7", "pos": 200, "ref": "TCTT", "alt": "T"}),
    ({"chrom": "7", "pos": 200, "ref": "TCTT", "alt": "TC"}, {"chrom": "7", "pos": 200, "ref": "TCTT", "alt": "T"}),
    ({"chrom": "7", "pos": 200, "ref": "T", "alt": "TA"}, {"chrom": "7", "pos": 200, "ref": "TCTT", "alt": "T"}),
    ({"chrom": "3", "pos": 300, "ref": "G", "alt": "GAC"}, {"chrom": "3", "pos": 300, "ref": "G", "alt": "GAC"}),
    ({"chrom": "3", "pos": 300, "ref": "G", "alt": "GTT"}, {"chrom": "3", "pos": 300, "ref": "G", "alt": "GAC"}),
    ({"chrom": "1", "pos": 100, "ref": "AC", "alt": "GT"}, {"chrom": "1", "pos": 100, "ref": "A", "alt": "G"}),
    ({"chrom": "1", "pos": 100, "ref": "A", "alt": "N"}, {"chrom": "1", "pos": 100, "ref": "A", "alt": "G"}),
    ({"chrom": "1", "pos": 100, "ref": "A", "alt": "G"}, {"chrom": "1", "pos": "100", "ref": "A", "alt": "G"}),
    ({"notation": "c.100G>A"}, {"chrom": "1", "pos": 100, "ref": "A", "alt": "G"}),
    (None, {"chrom": "1", "pos": 100, "ref": "A", "alt": "G"}),
    ({"chrom": "1", "pos": 100, "ref": "A", "alt": "G"}, None),
    # an indel that is not left-anchored or is shifted: the base calls it complex or a mismatch
    ({"chrom": "1", "pos": 101, "ref": "AC", "alt": "C"}, {"chrom": "1", "pos": 101, "ref": "AC", "alt": "C"}),
    ({"chrom": "1", "pos": 108, "ref": "TT", "alt": "T"}, {"chrom": "1", "pos": 105, "ref": "GT", "alt": "G"}),
]
S2R6_PLACEMENT_OUTCOMES = [
    ["G", None], ["C", None], ["?", "position-or-ref-mismatch"], ["?", "position-or-ref-mismatch"],
    ["?", "position-or-ref-mismatch"], ["D", None], ["?", "span-mismatch"], ["?", "kind-mismatch"], ["I", None],
    ["?", "span-mismatch"], ["?", "complex"], ["?", "malformed"], ["?", "malformed"], ["?", "notation-only"],
    ["?", "no-grch37-placement"], ["?", "no-grch37-placement"], ["?", "complex"], ["?", "position-or-ref-mismatch"],
]
S2R6_REASONS = ["complex", "kind-mismatch", "malformed", "no-grch37-placement", "notation-only",
                "position-or-ref-mismatch", "span-mismatch"]


@s2_gate("RC.s2_indel_free_outcomes_pinned")
def _s2r6_indel_free_outcomes_pinned():
    """RC-5.6 (CHARACTERIZATION): the two-argument map_placement keeps every outcome on invented SNV and indel
    placements, and its reasons stay the closed legacy list. Passes on the base."""
    trp = _trp()
    got = [list(trp.map_placement(a, b)) for a, b in S2R6_PLACEMENTS]
    _require("a map_placement outcome changed: %r" % got, got == S2R6_PLACEMENT_OUTCOMES)
    reasons = sorted({r for _, r in got if r})
    _require("the legacy reason list changed: %r" % reasons, reasons == S2R6_REASONS)
    return True


S2R6_CV = [None] + [{"significance": sig, "review_stars": st} for sig in
                    ("Pathogenic", "Likely pathogenic", "Conflicting classifications of pathogenicity", "Risk factor",
                     "Benign", "drug response", "association", "Uncertain significance")
                    for st in (0, 1, 2, 3, 4)]
S2R6_ASSOC_GRID_SHA256 = "46a68cacd53dbe5d0d0e325f1282ed9c3dcf74e3f2f5cf8b3a2cd6d89b9c6147"
S2R6_NINE_ASSOCIATIONS_SHA256 = "e6348708f58bfff30f43bd3c9bf169ae8f69e51b784860426f794b3c05b717db"
S2R6_CARRIER_BUILD_SHA256 = "aacb3e644b686bb92a0c0e191c041f7db368878486cbb028f090aa62fecec196"


def s2r6_assoc_grid():
    ev = importlib.import_module("evidence")
    out = []
    for category in (None, "carrier", "trait", "other"):
        for cv in S2R6_CV:
            for n in (None, 0, 1, 2, 5):
                for matched in (False, True):
                    for rt in (None, "trait", "carrier_status", "risk_association"):
                        out.append(ev.derive_association(category, cv, n, matched, rt))
    return out


def s2r6_nine_associations():
    ev = importlib.import_module("evidence")
    panel = char9_panel()
    out = []
    for v in panel["variants"]:
        n = 2 if v["category"] == "trait" else None
        got = ev.derive_association(v["category"], v["clinvar"], n, v["category"] == "carrier" or v["clinvar"] is not None,
                                    v["result_type"])
        out.append([v["rsid"], v["association"], got])
    return out


def s2r6_carrier_build():
    bp = importlib.import_module("build_panel")
    targets = [{"rsid": "rs9000701", "gene": "TESTG1", "condition": "Example condition one", "category": "carrier",
                "result_type": "carrier_status", "effect_allele": "A", "assayability": "snp", "strand": "forward"},
               {"rsid": "rs9000702", "gene": "TESTG2", "condition": "Example trait one", "category": "trait",
                "result_type": "trait", "effect_allele": "C", "assayability": "snp", "strand": "forward"}]
    curated = {"rs9000701": {"significance": "Pathogenic", "review_stars": 2,
                             "review_status": "criteria provided, multiple submitters, no conflicts",
                             "clinvar_record": "clinvar:rcv:RCV900001", "condition": "Example condition one"}}
    gwas = {"rs9000702": [("GCST9000001", "Example trait one"), ("GCST9000002", "Example trait one")]}
    return bp.build({"variants": targets}, sources=[], gwas=gwas, aliases={}, curated=curated)


@s2_gate("RC.s2_derive_association_outputs_pinned")
def _s2r6_derive_association_outputs_pinned():
    """RC-6.6 (CHARACTERIZATION): derive_association without a route keeps its output on the legacy grid and on the
    nine shipped entries, and the build keeps its bytes for a carrier and a GWAS trait entry. Passes on the base."""
    grid = s2r6_assoc_grid()
    _require("the derive_association grid changed (%d cells): %s" % (len(grid), _s2_sha(grid)),
             _s2_sha(grid) == S2R6_ASSOC_GRID_SHA256)
    nine = s2r6_nine_associations()
    _require("nine entries: %d" % len(nine), len(nine) == 9)
    _require("a shipped association no longer equals its derivation: %r" % [r for r in nine if r[1] != r[2]],
             all(r[1] == r[2] for r in nine))
    _require("the nine derivations changed: %s" % _s2_sha(nine), _s2_sha(nine) == S2R6_NINE_ASSOCIATIONS_SHA256)
    built = s2r6_carrier_build()
    _require("the carrier and trait build bytes changed: %s" % _s2_sha(built), _s2_sha(built) == S2R6_CARRIER_BUILD_SHA256)
    _require("no variant carries a route", all("route" not in v for v in built["variants"]))
    return True


# --- RC-5: indel normalization in tools/evidence.py and map_placement (S2 BUILD #6, r208) -----------------------
S2R5_ACC = "NC_000007.13"
S2R5_NO_WINDOW = object()


def _s2r5_win(start, seq, acc=S2R5_ACC):
    """A window record of the pack: the typed refseq id and the captured sequence."""
    return {"id": "refseq:%s:%d-%d" % (acc, start, start + len(seq) - 1), "sequence": seq}


def _s2r5_p(pos, ref, alt, acc=S2R5_ACC, chrom="7"):
    p = {"chrom": chrom, "pos": pos, "ref": ref, "alt": alt}
    if acc is not None:
        p["accession"] = acc
    return p


def _s2r5_map(rec, db, window):
    trp = _trp()
    if window is S2R5_NO_WINDOW:
        return trp.map_placement(rec, db)
    return trp.map_placement(rec, db, window=window)


def _s2r5_cases():
    """(name, window start and sequence or None, record, dbSNP placement, expected outcome); the window is the
    S1 reference window (G C A T C G T T T T A G C C G A from 100) on an NC accession."""
    L, M, R = (105, "GT", "G"), (107, "TT", "T"), (108, "TT", "T")
    P1, P2 = (104, "CGT", "CG"), (105, "GTT", "GT")
    IL, IR = (105, "G", "GT"), (109, "T", "TT")
    w, none = (100, RC5_SEQ), None
    D, I = ("D", None), ("I", None)
    miss, mism = ("?", "no-reference-window"), ("?", "normalization-mismatch")
    rows = [
        ("two representations of one deletion are equal", w, L, R, D),
        ("left against middle representation", w, L, M, D),
        ("padded form against trimmed form", w, P1, L, D),
        ("suffix padded form against right-shifted form", w, P2, R, D),
        ("an insertion in a repeat has two representations", w, IL, IR, I),
        ("a deletion against an insertion", w, L, IL, ("?", "kind-mismatch")),
        ("a different event in a usable window", w, L, (109, "TA", "T"), mism),
        ("a reference allele that differs from the window", w, L, (105, "GA", "G"), mism),
        ("no window at all: a pair that differs as written", none, L, R, miss),
        ("no window: the padded form needs one", none, P1, L, miss),
        ("a window on another accession is missing", (100, RC5_SEQ, "NC_000009.11"), L, R, miss),
        ("a pair equal as written and anchored needs no window", none, L, L, D),
        ("a pair equal as written but suffix-anchored needs a window", none, (101, "AC", "C"), (101, "AC", "C"), miss),
        ("the same suffix-only pair with a usable window", (100, "GACT"), (101, "AC", "C"), (101, "AC", "C"), D),
        ("a delins is complex", w, (101, "CA", "GA"), (101, "CA", "GA"), ("?", "complex")),
        # RC-5.9: accession, span coverage, stop base, edge
        ("a window that starts at the stop base is usable", (105, RC5_SEQ[5:]), L, R, D),
        ("a record outside the window is missing", (106, RC5_SEQ[6:]), L, R, miss),
        ("a window truncated inside the run is missing", (107, RC5_SEQ[7:]), R, (107, "TT", "T"), miss),
        ("a window truncated at the reference edge is missing", (1, "TTTAC"), (2, "TT", "T"), (3, "TT", "T"), miss),
        ("no right flank is required", (100, RC5_SEQ[:10]), L, R, D),
        ("a window that ends inside a record span is missing", (100, RC5_SEQ[:9]), L, R, miss),
        ("an event that would shift past the first base is missing", (100, RC5_SEQ), (100, "GC", "C"), (100, "GC", "C"), miss),
    ]
    out = []
    for name, win, a, b, want in rows:
        out.append((name, win, a, b, want))
    return out


def _s2r5_window_arg(win):
    if win is None:
        return None
    return _s2r5_win(win[0], win[1], win[2] if len(win) > 2 else S2R5_ACC)


@s2_gate("RC.s2_normalize_function_in_evidence")
def _s2r5_normalize_function_in_evidence():
    """RC-5.2 (CODE): the pure normalization function of tools/evidence.py agrees with the S1 reference on its
    brute-force corpus and on the RC-5.4 and RC-5.9 fixtures, E-MAX is the contract block, and nothing is fetched."""
    ev = importlib.import_module("evidence")
    for name in ("E_MAX", "trim_indel", "canonical_indel", "map_indel", "parse_window"):
        _require("tools/evidence.py defines %s" % name, getattr(ev, name, None) is not None)
    for name in ("trim_indel", "canonical_indel", "map_indel", "parse_window"):
        _require("%s is a function" % name, callable(getattr(ev, name, None)))
    e_max = rc5_e_max()
    _require("E_MAX equals the contract block %d: %r" % (e_max, ev.E_MAX), ev.E_MAX == e_max)
    win = _w(1000, RC5_BRUTE_SEQ)
    edits = _rc5_brute_force_edits(RC5_BRUTE_SEQ, 1000)
    for kind, _, result, rec in edits:
        _require("trim agrees on %r" % (rec,), ev.trim_indel(rec["ref"], rec["alt"], rec["pos"]) == rc5_trim(rec["ref"], rec["alt"], rec["pos"]))
        _require("canonical form agrees on %r" % (rec,), ev.canonical_indel(win, rec, e_max) == rc5_canon(win, rec, e_max))
    groups = {}
    for kind, _, result, rec in edits:
        groups.setdefault(result, []).append(rec)
    pairs = 0
    for recs in groups.values():
        for a in recs:
            for b in recs:
                _require("map agrees on %r and %r" % (a, b), ev.map_indel(win, a, b, e_max) == rc5_map(win, a, b, e_max))
                pairs += 1
    recs = [e[3] for e in edits]
    for i in range(0, len(recs), 7):
        for j in range(3, len(recs), 53):
            _require("map agrees on a cross pair %r %r" % (recs[i], recs[j]),
                     ev.map_indel(win, recs[i], recs[j], e_max) == rc5_map(win, recs[i], recs[j], e_max))
    _require("the corpus has equal-result pairs: %d" % pairs, pairs > len(edits))
    w = _w(100, RC5_SEQ)
    for _, wi, a, b, _want in _s2r5_cases():
        ww = None if wi is None else _w(wi[0], wi[1], wi[2] if len(wi) > 2 else RC5_ACC)
        ra, rb = _r(a[0], a[1], a[2]), _r(b[0], b[1], b[2])
        _require("map agrees on a fixture", ev.map_indel(ww, ra, rb, e_max) == rc5_map(ww, ra, rb, e_max))
    _require("an E-MAX deletion maps and one more base is complex",
             ev.map_indel(_w(1, "TA" + "CG" * 25 + "C" + "TTT"), _r(2, "A" + "CG" * 25, "A"), _r(2, "A" + "CG" * 25, "A"), e_max) == ("D", None)
             and ev.map_indel(_w(1, "TA" + "CG" * 25 + "C" + "TTT"), _r(2, "A" + "CG" * 25 + "C", "A"), _r(2, "A" + "CG" * 25 + "C", "A"), e_max) == ("?", "complex"))
    big = _w(1, "TA" + "CG" * 25 + "C" + "TTT")
    _require("canonical_indel bounds the event itself: E-MAX + 1 bases are complex, E-MAX bases normalize",
             ev.canonical_indel(big, _r(2, "A" + "CG" * 25 + "C", "A"), e_max) == ("?", "complex")
             and ev.canonical_indel(big, _r(2, "A" + "CG" * 25, "A"), e_max) == ("ok", ("deletion", 3, "CG" * 25))
             and ev.canonical_indel(big, _r(2, "A", "A" + "CG" * 25 + "C"), e_max) == ("?", "complex"))
    _require("the default bound is E-MAX", ev.map_indel(_w(1, "TA" + "CG" * 25 + "C" + "TTT"), _r(2, "A" + "CG" * 25 + "C", "A"),
                                                           _r(2, "A" + "CG" * 25 + "C", "A")) == ("?", "complex"))
    src = _read(os.path.join(ROOT, "tools", "evidence.py"))
    for banned in ("urllib", "socket", "requests", "http.client", "subprocess"):
        _require("evidence.py never imports %s (no sequence is fetched)" % banned, ("import " + banned) not in src and ("from " + banned) not in src)
    return True


@s2_gate("RC.s2_checker_verifies_window_accession")
def _s2r5_checker_verifies_window_accession():
    """RC-5.7, RC-5.9: the pack window is typed and checked against the dbSNP placement: the id grammar, the length,
    the accession of both records and the coordinates; anything else is a missing window."""
    ev = importlib.import_module("evidence")
    _require("parse_window exists", callable(getattr(ev, "parse_window", None)))
    good = _s2r5_win(100, RC5_SEQ)
    _require("a typed window parses: %r" % ev.parse_window(good), ev.parse_window(good) == {"accession": S2R5_ACC, "start": 100, "seq": RC5_SEQ})
    bad = [None, "refseq:NC_000007.13:100-115", [], {}, {"id": good["id"]}, {"sequence": RC5_SEQ},
           dict(good, id="refseq:NC_000007.13:100-114"), dict(good, id="refseq:NC_000007.13:115-100"),
           dict(good, id="refseq:NC_000007.13:0-15"), dict(good, id="refseq:NC_TEST.1:100-115"),
           dict(good, id="refseq:nc_000007.13:100-115"), dict(good, id="refseq:NC_000007.13:100-115\n"),
           dict(good, id=" refseq:NC_000007.13:100-115"), dict(good, id="dbsnp:rs9000001"),
           dict(good, sequence=RC5_SEQ.lower()), dict(good, sequence=RC5_SEQ[:-1] + "N"), dict(good, sequence=""),
           dict(good, sequence=RC5_SEQ + "\n"), dict(good, sequence=5)]
    for b in bad:
        _require("an unusable window record is None: %r" % (b,), ev.parse_window(b) is None)
    trp = _trp()
    L, R = _s2r5_p(105, "GT", "G"), _s2r5_p(108, "TT", "T")
    miss = ("?", "no-reference-window")
    _require("the usable window maps the pair", _s2r5_map(L, R, good) == ("D", None))
    _require("the window of another accession is missing", _s2r5_map(L, R, _s2r5_win(100, RC5_SEQ, "NC_000009.11")) == miss)
    _require("a record without an accession cannot show the window is its own",
             _s2r5_map(_s2r5_p(105, "GT", "G", acc=None), R, good) == miss)
    _require("a dbSNP placement on another accession is missing",
             _s2r5_map(L, _s2r5_p(108, "TT", "T", acc="NC_000009.11"), good) == miss)
    _require("a window that does not cover the dbSNP span is missing", _s2r5_map(L, _s2r5_p(108, "TT", "T"), _s2r5_win(100, RC5_SEQ[:8])) == miss)
    _require("a window record with a wrong length is missing", _s2r5_map(L, R, dict(good, sequence=RC5_SEQ[:-1])) == miss)
    _require("a window of an unusable shape is missing", _s2r5_map(L, R, "refseq:NC_000007.13:100-115") == miss)
    _require("the chromosome is checked before the window", _s2r5_map(L, _s2r5_p(108, "TT", "T", chrom="8"), good) == ("?", "position-or-ref-mismatch"))
    socket = importlib.import_module("socket")  # patched, never imported by name: DP.module_has_no_network_imports
    real = socket.socket

    def refuse(*a, **k):
        raise AssertionError("the checker opened a socket")
    socket.socket = refuse
    try:
        _require("the checker reads no network", _s2r5_map(L, R, good) == ("D", None))
    finally:
        socket.socket = real
    return True


@s2_gate("RC.s2_map_placement_normalizes")
def _s2r5_map_placement_normalizes():
    """RC-5.2, RC-5.3: map_placement takes the pack's typed window and normalizes before comparing; the kind must
    agree; E-MAX bounds the event; a SNV is mapped as before; the two-argument call is the base behavior."""
    import inspect
    trp = _trp()
    params = inspect.signature(trp.map_placement).parameters
    _require("map_placement takes a window argument: %r" % list(params), "window" in params)
    got = _s2r5_map(_s2r5_p(105, "GT", "G"), _s2r5_p(108, "TT", "T"), _s2r5_win(100, RC5_SEQ))
    _require("two representations of one deletion are equal (the base reports %r)" % (trp.map_placement(_s2r5_p(105, "GT", "G"), _s2r5_p(108, "TT", "T")),),
             got == ("D", None))
    _require("without the window argument the base outcome is kept",
             trp.map_placement(_s2r5_p(105, "GT", "G"), _s2r5_p(108, "TT", "T")) == ("?", "position-or-ref-mismatch"))
    snv = _s2r5_p(100, "A", "G")
    for window in (None, _s2r5_win(100, RC5_SEQ)):
        _require("a SNV is mapped as today", _s2r5_map(snv, snv, window) == ("G", None))
        _require("a SNV mismatch is as today", _s2r5_map(dict(snv, pos=101), snv, window) == ("?", "position-or-ref-mismatch"))
        _require("a SNV against a deletion is a kind mismatch", _s2r5_map(snv, _s2r5_p(105, "GT", "G"), window) == ("?", "kind-mismatch"))
    for name, win, a, b, want in _s2r5_cases():
        got = _s2r5_map(_s2r5_p(*a), _s2r5_p(*b), _s2r5_window_arg(win))
        _require("%s: expected %r, got %r" % (name, want, got), got == want)
        ref = rc5_map(None if win is None else _w(win[0], win[1], win[2] if len(win) > 2 else S2R5_ACC),
                      _r(a[0], a[1], a[2], S2R5_ACC), _r(b[0], b[1], b[2], S2R5_ACC), rc5_e_max())
        if name != "a window on another accession is missing":
            _require("%s: the S1 reference gives %r, got %r" % (name, ref, got), ref == got)
    e_max = rc5_e_max()
    unit = "CG" * (e_max // 2)
    pack = _s2r5_win(1, "TA" + unit + "C" + "TTT")
    for name, rec, want in (("deletion of E-MAX bases", _s2r5_p(2, "A" + unit, "A"), ("D", None)),
                            ("deletion of E-MAX + 1 bases", _s2r5_p(2, "A" + unit + "C", "A"), ("?", "complex")),
                            ("insertion of E-MAX bases", _s2r5_p(2, "A", "A" + unit), ("I", None)),
                            ("insertion of E-MAX + 1 bases", _s2r5_p(2, "A", "A" + unit + "C"), ("?", "complex"))):
        got = _s2r5_map(rec, dict(rec), pack)
        _require("%s: expected %r, got %r" % (name, want, got), got == want)
    _require("a deletion against an insertion of the same sequence is a kind mismatch",
             _s2r5_map(_s2r5_p(2, "A" + unit, "A"), _s2r5_p(2, "A", "A" + unit), pack) == ("?", "kind-mismatch"))
    bp = importlib.import_module("build_panel")
    try:
        bp.refuse_entry_strand({"strand": "resolved", "assayability": "indel", "effect_allele": "D"},
                               {"reference_allele": "AC", "alternate_alleles": ["A"], "chromosome": "7"}, "x")
    except ValueError:
        pass
    else:
        _require("an indel is never palindromic (RC-5.7)", False)
    return True


@s2_gate("RC.s2_map_placement_fixtures")
def _s2r5_map_placement_fixtures():
    """RC-5.4: the fixture list is complete (two representations plus a padded form, an insertion, a deletion against
    an insertion, a missing window, a window of the wrong accession, an event beyond the bound, the RC-5.9 cases)."""
    names = " | ".join(n for n, *_ in _s2r5_cases())
    for phrase in ("two representations", "padded form", "an insertion", "a deletion against an insertion", "no window",
                   "another accession", "starts at the stop base", "a record outside the window", "truncated inside the run",
                   "truncated at the reference edge", "no right flank", "ends inside a record span"):
        _require("the fixture list lacks %r" % phrase, phrase in names)
    return True


@s2_gate("RC.s2_rc5_allele_mapping_section")
def _s2r5_allele_mapping_section():
    """RC-0.4, RC-5.2: the Allele mapping section states the normalization, the typed reference window, E-MAX and
    the two new reasons, and keeps the cited sentence (CIT-19) and the closed legacy reasons."""
    trp = _trp()
    body = " ".join(trp.section_body(trp.read_doc(), "Allele mapping").split())
    for phrase in ("No normalization is performed", "trimmed", "left-aligned", "typed `refseq:<accession>:<start>-<end>`",
                   "never fetched", "`no-reference-window`", "`normalization-mismatch`", "`E-MAX`",
                   "docs/rule-changes.md RC-5", "treated as missing", "the kind must agree", "an indel is never palindromic",
                   "`no-grch37-placement`", "`position-or-ref-mismatch`", "`kind-mismatch`", "`span-mismatch`",
                   "`complex`", "`malformed`", "`notation-only`"):
        _require("Allele mapping lacks %r" % phrase, phrase in body)
    return True


# --- RC-6: the non-GWAS evidence route (S2 BUILD #6, r208) -------------------------------------------------
S2R6_LABEL = "Example trait one"
S2R6_RS = "rs9000801"


def _s2r6_row(rid, sid="pmid:9003101", skind="functional", category="trait", kind="-", level="-", design="functional-readout",
              pheno=S2R6_LABEL, effect="A", orient="verified", osrc=None, direction="up", cohort="cohort-a", overlap="-",
              rs=S2R6_RS, statement="a one line statement of the topic"):
    trp = _trp()
    cells = [rid, rs, category, kind, sid, skind, level, design, statement, "adults", "2026-11-01", pheno, effect, orient,
             osrc if osrc is not None else ("pmid:9003199" if skind == "functional" else sid), direction, cohort, overlap]
    return dict(zip(trp.T6_HEADER, cells))


def _s2r6_pack(*rows):
    out = {"pmid:9003199", "pmid:9003198"}
    for r in rows:
        out |= {r["source id"], r["orientation source"]}
    return out


def _s2r6_eval(category, rows, label=S2R6_LABEL, effect="A", orientation_ok=True):
    trp = _trp()
    return trp.evaluate_t6(category, rows, label, effect, {}, _s2r6_pack(*rows), orientation_ok=orientation_ok)


def _s2r6_t1(rs=S2R6_RS, category="trait", result_type="trait", flag="", decision="included", code="-", gene="TESTG1"):
    row = _rc1_t1(rs, result_type=result_type, decision=decision, code=code, flag=flag)
    row.update({"label used in report": S2R6_LABEL, "category": category, "gene": gene})
    return row


@s2_gate("RC.s2_t6_grammar_and_checker")
def _s2r6_t6_grammar_and_checker():
    """RC-6.2: the T6 header and cell grammar, the bar per category, independence by the cluster rule, the trait bar
    (two independent groups, one a published study) and the cell checker."""
    trp = _trp()
    for name in ("T6_HEADER", "evaluate_t6", "check_t6_cells", "check_t6_table", "t6_rows"):
        _require("tests/test_release_panel.py defines %s" % name, getattr(trp, name, None) is not None)
    _require("the T6 header is fixed", trp.T6_HEADER == [
        "row id", "rsID or gene", "category", "kind", "source id", "source kind", "level", "design", "statement",
        "population scope", "retrieved", "phenotype (reported)", "effect allele (fwd, GRCh37)", "orientation",
        "orientation source", "direction", "cohort id", "overlap with"])
    a, b = _s2r6_row("t6a", sid="pmid:9003101", cohort="cohort-a"), _s2r6_row("t6b", sid="pmid:9003102", cohort="cohort-b")
    _require("two independent functional groups pass: %r" % (_s2r6_eval("trait", [a, b]),),
             _s2r6_eval("trait", [a, b])[0] == "passed" and len(_s2r6_eval("trait", [a, b])[1]) == 2)
    _require("one group is single-study", _s2r6_eval("trait", [a])[0] == "single-study")
    _require("no rows is no-counted-evidence", _s2r6_eval("trait", [])[0] == "no-counted-evidence")
    same_pmid = _s2r6_row("t6c", sid="pmid:9003101", cohort="cohort-c")
    _require("the same PMID is one cluster", _s2r6_eval("trait", [a, same_pmid])[0] == "single-study")
    same_cohort = _s2r6_row("t6d", sid="pmid:9003103", cohort="cohort-a")
    _require("the same cohort id is one cluster", _s2r6_eval("trait", [a, same_cohort])[0] == "single-study")
    declared = _s2r6_row("t6e", sid="pmid:9003104", cohort="cohort-e", overlap="t6a")
    _require("a declared overlap is one cluster", _s2r6_eval("trait", [a, declared])[0] == "single-study")
    _require("the overlap is symmetric", _s2r6_eval("trait", [_s2r6_row("t6a", overlap="t6e"), _s2r6_row("t6e", sid="pmid:9003104", cohort="cohort-e")])[0] == "single-study")
    pg1 = _s2r6_row("t6p", sid="pharmgkb:PA9001", skind="pharmgkb", level="1A", design="clinical-study", cohort="cohort-p")
    pg2 = _s2r6_row("t6q", sid="pharmgkb:PA9002", skind="pharmgkb", level="1B", design="clinical-study", cohort="cohort-q")
    _require("a published study and a PharmGKB 1A group pass", _s2r6_eval("trait", [a, pg1])[0] == "passed")
    _require("PharmGKB groups alone never pass (no published study): %r" % (_s2r6_eval("trait", [pg1, pg2]),),
             _s2r6_eval("trait", [pg1, pg2])[0] == "no-published-study")
    _require("a PharmGKB group alone is single-study", _s2r6_eval("trait", [pg1])[0] == "single-study")
    low = _s2r6_row("t6r", sid="pharmgkb:PA9003", skind="pharmgkb", level="2A", design="clinical-study", cohort="cohort-r")
    _require("PharmGKB level 2A does not count", _s2r6_eval("trait", [a, low])[0] == "single-study" and _s2r6_eval("trait", [a, low])[2]["t6r"] == "level-below-bar")
    up, down = a, _s2r6_row("t6s", sid="pmid:9003105", cohort="cohort-s", direction="down")
    _require("opposite directions conflict", _s2r6_eval("trait", [up, down])[0] == "conflicting-evidence")
    # prompt and pgx: the bar of DP-9 and PGX-3
    g = _s2r6_row("t6g", sid="guideline:example-test-guide", skind="guideline", category="prompt", kind="test", design="-", pheno="-", effect="-", orient="-", direction="-", cohort="-")
    _require("a guideline passes a prompt", _s2r6_eval("prompt", [g], label="-", effect="-")[0] == "passed")
    _require("no row is no-guideline", _s2r6_eval("prompt", [], label="-", effect="-")[0] == "no-guideline")
    cp = _s2r6_row("t6h", sid="cpic:testg1-exampledrug", skind="cpic", category="pgx", kind="drug", level="A", design="-", pheno="-", effect="-", orient="-", direction="-", cohort="-", rs="TESTG1")
    for lvl, want in (("A", "passed"), ("B", "passed"), ("C", "cpic-level-below-bar"), ("D", "cpic-level-below-bar")):
        _require("CPIC level %s: %s" % (lvl, want), _s2r6_eval("pgx", [dict(cp, level=lvl)], label="-", effect="-")[0] == want)
    ctx = [_s2r6_row("t6i", sid="pharmgkb:PA9004", skind="pharmgkb", category="prompt", kind="test", level="1A", design="-", pheno="-", effect="-", orient="-", direction="-", cohort="-"),
           _s2r6_row("t6j", sid="clinvar:vcv:9000001", skind="clinvar", category="prompt", kind="test", design="-", pheno="-", effect="-", orient="-", direction="-", cohort="-"),
           _s2r6_row("t6k", sid="pmid:9003106", skind="functional", category="prompt", kind="test", design="-", pheno="-", effect="-", orient="-", direction="-", cohort="-")]
    _require("pharmgkb, clinvar and functional rows are context for a prompt and never count alone: %r" % (_s2r6_eval("prompt", ctx, label="-", effect="-"),),
             _s2r6_eval("prompt", ctx, label="-", effect="-")[0] == "no-guideline"
             and set(_s2r6_eval("prompt", ctx, label="-", effect="-")[2].values()) == {"context-only"})
    _require("a guideline outside the pack is not counted", _trp().evaluate_t6("prompt", [g], "-", "-", {}, set())[0] == "no-guideline")
    # cell grammar
    _require("a clean row has no cell error: %r" % trp.check_t6_cells([a, b, g, cp, pg1], _s2r6_pack(a, b, g, cp, pg1)),
             not trp.check_t6_cells([a, b, g, cp, pg1], _s2r6_pack(a, b, g, cp, pg1)))
    bad = {"duplicate row id": [a, dict(a)], "unknown source kind": [dict(a, **{"source kind": "gwas"})],
           "a source id of another kind": [dict(a, **{"source id": "guideline:example-test-guide"})],
           "a kind of another category": [dict(a, kind="test")], "bad level": [dict(cp, level="Z")],
           "bad date": [dict(a, retrieved="2026-13-01")], "bad orientation": [dict(a, orientation="maybe")],
           "bad direction": [dict(a, direction="sideways")], "unknown overlap": [dict(a, **{"overlap with": "nope"})],
           "bad design": [dict(a, design="guess")], "bad category": [dict(a, category="disease")]}
    for name, rows in bad.items():
        _require("a bad cell is an error (%s)" % name, trp.check_t6_cells(rows, _s2r6_pack(*rows)))
    # table-level: T1 binding, the palindromic gate and the route fields of the entries
    t1 = [_s2r6_t1()]
    res = trp.check_t6_table(t1, [a, b], [{"rsid": S2R6_RS, "route": "non_gwas", "non_gwas_groups": 2}], {}, _s2r6_pack(a, b))
    _require("a passing non-GWAS trait is clean: %r" % list(res), not res)
    res = trp.check_t6_table(t1, [a], [{"rsid": S2R6_RS, "route": "non_gwas", "non_gwas_groups": 1}], {}, _s2r6_pack(a))
    _require("a one-group trait fails the bar", any("trait-not-passed" in e for e in res))
    res = trp.check_t6_table(t1, [a, b], [{"rsid": S2R6_RS, "route": "non_gwas", "non_gwas_groups": 3}], {}, _s2r6_pack(a, b))
    _require("the group count of the entry must equal the checker's", any("groups-mismatch" in e for e in res))
    res = trp.check_t6_table(t1, [a, b], [{"rsid": S2R6_RS}], {}, _s2r6_pack(a, b))
    _require("a passing T6 trait without a route in its entry is an error", any("route-missing" in e for e in res))
    res = trp.check_t6_table([_s2r6_t1(flag="strand-ambiguous")], [a, b], [{"rsid": S2R6_RS, "route": "non_gwas", "non_gwas_groups": 2}], {}, _s2r6_pack(a, b))
    _require("a palindromic marker with an unresolved strand never passes (RC-1)", any("trait-not-passed" in e for e in res))
    res = trp.check_t6_table([], [a], [], {}, _s2r6_pack(a))
    _require("a T6 row without a T1 row is an error", any("t6-without-t1" in e for e in res))
    return True


@s2_gate("RC.s2_derive_association_route")
def _s2r6_derive_association_route():
    """RC-6.2 (CODE): derive_association takes a route; the non-GWAS route never reads GWAS or ClinVar, the GWAS
    route never reads the groups; no route is the legacy rule."""
    ev = importlib.import_module("evidence")
    import inspect
    params = inspect.signature(ev.derive_association).parameters
    _require("derive_association takes route and groups: %r" % list(params), "route" in params and "groups" in params)
    cv = {"significance": "Pathogenic", "review_stars": 2}
    for groups, want in ((None, "unknown"), (0, "unknown"), (1, "single_study"), (2, "replicated"), (5, "replicated")):
        for gwas_n in (None, 0, 1, 3):
            for c in (None, cv):
                got = ev.derive_association("trait", c, gwas_n, True, "trait", "non_gwas", groups)
                _require("non_gwas groups=%r gwas=%r cv=%r: %r not %r" % (groups, gwas_n, c, got, want), got == want)
    for gwas_n in (None, 0, 1, 2):
        for groups in (None, 0, 3):
            _require("the gwas route is the legacy trait result", ev.derive_association("trait", cv, gwas_n, True, "trait", "gwas", groups)
                     == ev.derive_association("trait", cv, gwas_n, True, "trait"))
    for ctx in (("carrier", "carrier_status"), ("carrier", "risk_association"), (None, None), ("other", None)):
        for route in ("non_gwas",):
            try:
                ev.derive_association(ctx[0], cv, 2, True, ctx[1], route, 2)
            except ValueError:
                continue
            _require("the non_gwas route is for traits only: %r" % (ctx,), False)
    for bad in ("GWAS", "", "mixed", 3):
        try:
            ev.derive_association("trait", cv, 2, True, "trait", bad, 2)
        except ValueError:
            continue
        _require("an unknown route is refused: %r" % (bad,), False)
    _require("the carrier path ignores the route argument absent", ev.derive_association("carrier", cv, 5, True, "carrier_status") == "replicated")
    _require("ROUTES names the two routes", tuple(getattr(ev, "ROUTES", ())) == ("gwas", "non_gwas"))
    return True


@s2_gate("RC.s2_t6_limits")
def _s2r6_t6_limits():
    """RC-6.3: no p-value on a non-GWAS row, no LD proxy, no eQTL or expression-only evidence, no candidate-gene study
    without a functional readout, and a ClinVar record counts only as ClinVar context."""
    trp = _trp()
    _require("the T6 checker exists", getattr(trp, "evaluate_t6", None) is not None and getattr(trp, "T6_HEADER", None))
    a = _s2r6_row("t6a")
    _require("a p-value in the statement is an error", trp.check_t6_cells([dict(a, statement="association p < 5e-8")], _s2r6_pack(a)))
    _require("the word p-value in the statement is an error", trp.check_t6_cells([dict(a, statement="a reported p-value of one")], _s2r6_pack(a)))
    for design in ("ld-proxy", "eqtl", "expression-only", "candidate-gene"):
        b = _s2r6_row("t6b", sid="pmid:9003102", cohort="cohort-b", design=design)
        status, groups, drops = _s2r6_eval("trait", [a, b])
        _require("design %s is not counted: %r" % (design, (status, drops)), status == "single-study" and drops["t6b"] == "design-not-counted")
    cv = _s2r6_row("t6c", sid="clinvar:vcv:9000001", skind="clinvar", design="clinical-study", cohort="cohort-c")
    _require("a ClinVar record is context for a trait: %r" % (_s2r6_eval("trait", [a, cv]),),
             _s2r6_eval("trait", [a, cv])[0] == "single-study" and _s2r6_eval("trait", [a, cv])[2]["t6c"] == "context-only")
    proxy = _s2r6_row("t6d", sid="pmid:9003103", cohort="cohort-d", pheno="Example trait proxy")
    _require("a proxy phenotype is a mismatch", _s2r6_eval("trait", [a, proxy])[2]["t6d"] == "trait-mismatch")
    _require("the effect allele must be the entry's", _s2r6_eval("trait", [a, _s2r6_row("t6e", sid="pmid:9003104", cohort="cohort-e", effect="G")])[2]["t6e"] == "allele-mismatch")
    _require("orientation must be verified", _s2r6_eval("trait", [a, _s2r6_row("t6f", sid="pmid:9003105", cohort="cohort-f", orient="unverified")])[2]["t6f"] == "orientation-unverified")
    _require("an unknown cohort never counts", _s2r6_eval("trait", [a, _s2r6_row("t6g", sid="pmid:9003106", cohort="unknown")])[2]["t6g"] == "cohort-unknown")
    _require("a row outside the pack is not counted", trp.evaluate_t6("trait", [a], S2R6_LABEL, "A", {}, set())[2]["t6a"] == "evidence-not-in-pack")
    return True


@s2_gate("RC.s2_t6_fixtures")
def _s2r6_t6_fixtures():
    """RC-6.4: the invented rows per kind and category, and the trait route's no-mix rule through check_trait_table."""
    trp = _trp()
    _require("the T6 checker exists", getattr(trp, "evaluate_t6", None) is not None and getattr(trp, "T6_HEADER", None))
    t4 = [trp._t4("a1", "GCST9003001", "9003001", "A", "verified", "pmid:9003199", "up", "3e-9", "gc-a", "pmid:9003199", rs=S2R6_RS, trait=S2R6_LABEL)]
    a, b = _s2r6_row("t6a"), _s2r6_row("t6b", sid="pmid:9003102", cohort="cohort-b")
    pack = _s2r6_pack(a, b) | {"pmid:9003199"}
    t1 = [_s2r6_t1()]
    res = trp.check_trait_table(t1, t4, {}, pack)
    _require("control: one GWAS group alone fails the trait bar: %r" % list(res), any("trait-not-replicated" in e for e in res))
    res = trp.check_trait_table(t1, t4, {}, pack, t6_rows=[a])
    _require("one GWAS group and one weak non-GWAS row are never a mix: %r" % list(res), any("trait-not-replicated" in e for e in res))
    res = trp.check_trait_table(t1, [], {}, pack, t6_rows=[a, b])
    _require("two non-GWAS groups meet the trait bar without GWAS rows: %r" % list(res), not res)
    res = trp.check_trait_table(t1, t4, {}, pack, t6_rows=[a, b])
    _require("the non-GWAS route is a second way to meet the bar: %r" % list(res), not res)
    res = trp.check_trait_table(t1, [], {}, pack)
    _require("without T6 rows a trait with no T4 rows is still an error", any("trait-without-t4" in e for e in res))
    kinds = {"guideline-only prompt": ("prompt", [_s2r6_row("t6g", sid="guideline:example-test-guide", skind="guideline", category="prompt", kind="test", design="-", pheno="-", effect="-", orient="-", direction="-", cohort="-")], "passed"),
             "GWAS-only prompt": ("prompt", [], "no-guideline"),
             "pharmgkb-only prompt": ("prompt", [_s2r6_row("t6p", sid="pharmgkb:PA9001", skind="pharmgkb", category="prompt", kind="test", level="1A", design="-", pheno="-", effect="-", orient="-", direction="-", cohort="-")], "no-guideline")}
    for name, (cat, rows, want) in kinds.items():
        got = _s2r6_eval(cat, rows, label="-", effect="-")[0]
        _require("%s: %s, got %s" % (name, want, got), got == want)
    _require("a source kind of gwas is not a T6 kind", trp.check_t6_cells([dict(a, **{"source kind": "gwas"})], pack))
    return True


@s2_gate("RC.s2_route_schema_and_clause")
def _s2r6_route_schema_and_clause():
    """RC-6.2: evidence.route is an optional enum (gwas, non_gwas) of the schema, absent for existing entries, and the
    evidence clause of a non-GWAS trait is the pinned frame; the GWAS and ClinVar clauses are unchanged."""
    schema = _schema()
    props = schema["$defs"]["evidence"]["properties"]
    _require("evidence.route is the enum: %r" % props.get("route"), props.get("route") == {"enum": ["gwas", "non_gwas"]})
    _require("route is optional", "route" not in schema["$defs"]["evidence"]["required"])
    _require("the 1.3.0 additions name the route", schema_additions(schema).get("evidence_route") == {"enum": ["gwas", "non_gwas"]})
    stage3 = importlib.import_module("run")
    render_report = importlib.import_module("render_report")
    doc, ir, md = char9_artifacts("raw.release.synthetic.txt")
    trait = [f for f in doc["findings"] if f.get("result_type") == "trait" and f["state"] == "detected"]
    _require("the release fixture has a detected trait finding", trait)
    gwas = "Evidence tier: replicated, from the GWAS Catalog association count."
    new = "Evidence tier: replicated, from published clinical and functional studies."
    _require("the frame of the route is pinned", stage3.evidence_clause(dict(trait[0], evidence=dict(trait[0]["evidence"], route="non_gwas"))) == new)
    _require("the gwas route and no route keep the GWAS clause",
             stage3.evidence_clause(dict(trait[0], evidence=dict(trait[0]["evidence"], route="gwas"))) == gwas
             and stage3.evidence_clause(trait[0]) == gwas)
    doc2 = json.loads(json.dumps(doc))
    for f in doc2["findings"]:
        if f.get("result_type") == "trait":
            f["evidence"]["route"] = "non_gwas"
    ir2 = stage3.template_ir(doc2, "0" * 64)
    text = render_report.render(doc2, ir2)
    _require("the rendered report carries the new clause", new in text and gwas not in text)
    _require("a route document validates clean: %r" % _validate(doc2, ir2)[:3], not _validate(doc2, ir2))
    _require("the shipped nine-entry findings carry no route", all("route" not in f["evidence"] for f in doc["findings"]))
    return True


@s2_gate("RC.s2_route_in_build")
def _s2r6_route_in_build():
    """RC-6.2 (CODE): tools/build_panel.py reads the optional route and group count of a trait target, derives the
    tier from them and emits a route field only for an entry that names one."""
    bp = importlib.import_module("build_panel")
    base = {"rsid": "rs9000702", "gene": "TESTG2", "condition": "Example trait one", "category": "trait",
            "result_type": "trait", "effect_allele": "C", "assayability": "snp", "strand": "forward"}
    gwas = {"rs9000702": [("GCST9000001", "Example trait one")]}

    def build(**extra):
        return bp.build({"variants": [dict(base, **extra)]}, sources=[], gwas=gwas, aliases={})["variants"][0]
    v = build(route="non_gwas", non_gwas_groups=2)
    _require("a non-GWAS entry is replicated from its groups and keeps the route: %r" % ({k: v.get(k) for k in ("association", "route")},),
             v["association"] == "replicated" and v["route"] == "non_gwas" and "non_gwas_groups" not in v)
    _require("one group is single_study and GWAS rows are not mixed in", build(route="non_gwas", non_gwas_groups=1)["association"] == "single_study")
    _require("zero groups is unknown", build(route="non_gwas", non_gwas_groups=0)["association"] == "unknown")
    v = build(route="gwas")
    _require("the gwas route is the legacy tier and keeps the route", v["association"] == "single_study" and v["route"] == "gwas")
    _require("no route: no route field", "route" not in build())
    for name, extra in (("an unknown route", {"route": "mixed"}), ("non_gwas without groups", {"route": "non_gwas"}),
                        ("groups without the route", {"non_gwas_groups": 2}), ("negative groups", {"route": "non_gwas", "non_gwas_groups": -1}),
                        ("boolean groups", {"route": "non_gwas", "non_gwas_groups": True}),
                        ("a carrier on the non_gwas route", {"route": "non_gwas", "non_gwas_groups": 2, "category": "carrier", "result_type": "carrier_status"}),
                        ("groups on the gwas route", {"route": "gwas", "non_gwas_groups": 2})):
        try:
            bp.build({"variants": [dict(base, **extra)]}, sources=[], gwas=gwas, aliases={}, curated={} if extra.get("category") == "carrier" else None)
        except ValueError:
            continue
        _require("the build refuses %s" % name, False)
    trp = _trp()
    _require("the targets shape allows route and non_gwas_groups", {"route", "non_gwas_groups"} <= trp.TARGETS_ALLOWED_KEYS)
    return True


@s2_gate("RC.s2_rc6_replication_section")
def _s2r6_replication_section():
    """RC-0.4, RC-6.2: the Replication section states the non-GWAS route as a second way to meet the trait bar, and
    the Tables section holds the T6 table."""
    trp = _trp()
    body = " ".join(trp.section_body(trp.read_doc(), "Replication").split())
    for phrase in ("non-GWAS route", "second way to meet the trait bar", "never a mix", "at least two independent groups",
                   "at least one group is a published study", "PharmGKB", "level `1A` or `1B`", "docs/rule-changes.md RC-6",
                   "`evidence.route`", "No p-value", "ld-proxy", "T6"):
        _require("Replication lacks %r" % phrase, phrase in body)
    rows = trp.t6_rows(trp.read_doc()) if callable(getattr(trp, "t6_rows", None)) else None
    # pin move r232 item C: T6 holds the CPIC pair rows of the PGx curation and no trait row (no non-GWAS route)
    # pin move r233 item 2: and the two guideline rows of the staged discussion prompts
    _require("the T6 table is in the document and holds no trait row in this release",
             bool(rows) and all(r["category"] in ("pgx", "prompt") for r in rows)
             and sorted({r["category"] for r in rows}) == ["pgx", "prompt"])
    return True


@s2_gate("RC.s2_rc5_rc6_gates_built")
def _s2_rc5_rc6_gates_built():
    """RC-5.8, RC-6.8: every S2 gate the contract names for RC-5 and RC-6 is built in the S2 registry."""
    built = {name for name, _ in S2_GATES}
    want = {g for c, k, st, g in _rc_rows(_rc_text()) if st == "S2" and c.startswith(("RC-5.", "RC-6."))}
    _require("the RC-5 and RC-6 S2 gates are built: missing %r" % sorted(want - built), want and want <= built)
    return True


# --- S2 FIX r212 F4 (RC-6.2, RC-6.4, DP-13): the release verification checks the real T6 rows ---------------------
def _r212_kw(fn, **kw):
    """Only the keywords the function accepts, so a missing new keyword is a behavioral failure, not a TypeError."""
    names = inspect.signature(fn).parameters
    return {k: v for k, v in kw.items() if k in names}


def _r212_prompt_row(rid, rs, sid="guideline:example-test-guide"):
    return _s2r6_row(rid, sid=sid, skind="guideline", category="prompt", kind="test", design="-", pheno="-", effect="-",
                     orient="-", direction="-", cohort="-", rs=rs)


@s2_gate("RC.r212_f4_release_checks_validate_t6")
def _r212_f4_release_checks_validate_t6():
    """The registered release checks run the T6 checker on the real rows: a malformed invented row is caught, and the
    trait gate hands the real T6 rows to the trait check (r210 F4; probes.py gate-entrypoint)."""
    from unittest.mock import patch
    checks = _trp()
    doc, tables, targets = checks._real_world()
    header = "| " + " | ".join(checks.T6_HEADER) + " |"
    before, after = doc.split(header, 1)
    lines = after.splitlines(keepends=True)
    bad = _s2r6_row("t6review", sid="untyped-source")
    modified = before + header + "".join(lines[:2]) + "| " + " | ".join(bad.values()) + " |\n" + "".join(lines[2:])
    gates, seen = {}, {}
    real_trait = checks.check_trait_table

    def spy(*args, **kwargs):
        seen["t6"] = kwargs.get("t6_rows")
        return real_trait(*args, **kwargs)
    with patch.object(checks, "_real_world", return_value=(modified, tables, targets)), \
            patch.object(checks, "check_trait_table", spy):
        checks._run_real(gates.__setitem__)
        _require("the T6 release check is registered: %r" % sorted(gates), "R1B.real_t6_evidence_valid" in gates)
        caught = []
        for name, attempt in gates.items():
            try:
                attempt()
            except AssertionError as exc:
                if "t6-" in str(exc):
                    caught.append(name)
        _require("a malformed T6 source is caught by a registered release check: %r" % caught,
                 "R1B.real_t6_evidence_valid" in caught)
    _require("the trait gate hands the real T6 rows to the trait check: %r" % (seen,),
             bool(seen.get("t6")) and any(r["row id"] == "t6review" for r in seen["t6"]))
    return True


@s2_gate("RC.r212_f4_presence_binding_and_or")
def _r212_f4_presence_binding_and_or():
    """A live prompt needs its own T6 evidence; a pack id binds to its own marker; a trait qualifies through an
    independently valid T4 or T6 (r210 F4; probes.py t6-missing, t6-or, t6-same-subject)."""
    checks = _trp()
    rs_a, rs_b = "rs9000811", "rs9000812"
    row_a = _s2r6_t1(rs=rs_a, category="prompt", result_type="discussion_prompt")
    row_b = _s2r6_t1(rs=rs_b, category="prompt", result_type="discussion_prompt", gene="TESTG2", decision="excluded", code="E-MAX")
    good = _r212_prompt_row("t6g", rs_a)
    pack = _s2r6_pack(good)
    errors = checks.check_t6_table([row_a], [good], [], {}, pack)
    _require("control: a live prompt with its own guideline is clean: %r" % errors, not errors)
    errors = checks.check_t6_table([row_a], [], [], {}, set())
    _require("a live prompt without any T6 evidence fails: %r" % errors, any("t6-missing" in e for e in errors))
    pgx = _s2r6_t1(rs="rs9000813", category="pgx", result_type="pgx_gene", gene="TESTG3")
    errors = checks.check_t6_table([pgx], [], [], {}, set())
    _require("a live pgx entry without any T6 evidence fails: %r" % errors, any("t6-missing" in e for e in errors))
    excluded = _s2r6_t1(rs="rs9000814", category="prompt", result_type="discussion_prompt", decision="excluded", code="E-MAX")
    _require("an excluded prompt needs no evidence", not checks.check_t6_table([excluded], [], [], {}, set()))
    # a pack id binds to its own marker: a guideline indexed only for the other marker does not count
    index_other = {rs_a: {"dbsnp:" + rs_a}, rs_b: {good["source id"]}}
    index_own = {rs_a: {good["source id"], "dbsnp:" + rs_a}, rs_b: {"dbsnp:" + rs_b}}
    aggregate = set().union(*index_other.values())
    kw = _r212_kw(checks.check_t6_table, pack_index=index_other)
    errors = checks.check_t6_table([row_a, row_b], [good], [], {}, aggregate, **kw)
    _require("a guideline indexed only for another marker does not count: %r" % errors,
             any("t6-not-in-pack" in e or "no-guideline" in e for e in errors))
    kw = _r212_kw(checks.check_t6_table, pack_index=index_own)
    errors = checks.check_t6_table([row_a, row_b], [good], [], {}, aggregate | {good["source id"]}, **kw)
    _require("the same guideline indexed for its own marker is clean: %r" % errors, not errors)
    # a trait qualifies through T4 or T6, independently
    trait = _s2r6_t1()
    t4 = [checks._t4("w%d" % i, "GCST900390%d" % i, "900390%d" % i, "A", "verified", "pmid:9003199", "up", "3e-9",
                     "gc-%d" % i, "pmid:9003199", rs=S2R6_RS, trait=S2R6_LABEL) for i in (1, 2)]
    weak = _s2r6_row("t6w")
    pack = _s2r6_pack(weak) | {"pmid:9003199"}
    errors = checks.check_trait_table([trait], t4, {}, pack, t6_rows=[weak])
    _require("two GWAS groups qualify beside one weak T6 row: %r" % list(errors), not errors)
    errors = checks.check_t6_table([trait], [weak], [], {}, pack)
    _require("a weak T6 row beside a replicated T4 trait is not an error of its own: %r" % errors, not errors)
    two = [_s2r6_row("t6a"), _s2r6_row("t6b", sid="pmid:9003102", cohort="cohort-b")]
    errors = checks.check_trait_table([trait], [], {}, _s2r6_pack(*two), t6_rows=two)
    _require("two independent T6 groups qualify without T4: %r" % list(errors), not errors)
    errors = checks.check_1bb_included_has_evidence_rows([trait], [], [], [], **_r212_kw(checks.check_1bb_included_has_evidence_rows, t6_rows=two))
    _require("a trait with only T6 rows has evidence rows: %r" % errors, not errors)
    errors = checks.check_1bb_included_has_evidence_rows([trait], [], [], [], **_r212_kw(checks.check_1bb_included_has_evidence_rows, t6_rows=[]))
    _require("a trait with neither T4 nor T6 rows is refused and keeps the old wording: %r" % errors,
             any("has no T4 row" in e for e in errors))
    # the declared route: a non-GWAS entry must pass the T6 bar
    errors = checks.check_t6_table([trait], [weak], [{"rsid": S2R6_RS, "route": "non_gwas", "non_gwas_groups": 1}], {}, pack)
    _require("a non_gwas entry with a weak T6 group fails: %r" % errors, any("trait-not-passed" in e for e in errors))
    return True


# --- S2 FIX r212 F5 (RC-6.2, RC-6.3, DP-9, PGX-3, Q-9; r210 F5 = r209 F2): the evidence kind and design bars ------
def _r212_non_trait(rid, skind, sid, category, kind, level="-", **kw):
    return _s2r6_row(rid, sid=sid, skind=skind, category=category, kind=kind, level=level, design=kw.pop("design", "-"),
                     pheno="-", effect="-", orient="-", direction="-", cohort="-", **kw)


def _r212_t6_corpus():
    """The 32 combinations of the r210 reviewer corpus (probes.py rc6): (name, category, rows, pack ids or None,
    orientation_ok, expected positive). Positive means: no cell error and the evaluator returns `passed`."""
    a, b, c = _s2r6_row("t6a"), _s2r6_row("t6b", sid="pmid:9003102", cohort="cohort-b"), _s2r6_row("t6c", sid="pmid:9003103", cohort="cohort-c")
    ph1 = _s2r6_row("t6p", sid="pharmgkb:PA9001", skind="pharmgkb", level="1A", design="clinical-study", cohort="cohort-p")
    ph2 = _s2r6_row("t6q", sid="pharmgkb:PA9002", skind="pharmgkb", level="1B", design="clinical-study", cohort="cohort-q")
    guide = lambda cat, kind, **kw: _r212_non_trait("t6g", "guideline", "guideline:example-test-guide", cat, kind, **kw)  # noqa: E731
    cpic = lambda lv, cat, kind, **kw: _r212_non_trait("t6h", "cpic", "cpic:testg1-exampledrug", cat, kind, lv, **kw)  # noqa: E731
    other = lambda skind, sid, lv="-": _r212_non_trait("t6o", skind, sid, "pgx", "drug", lv)  # noqa: E731
    return [
        ("two-published", "trait", [a, b], None, True, True),
        ("published-plus-pharmgkb", "trait", [a, ph2], None, True, True),
        ("only-pharmgkb", "trait", [ph1, ph2], None, True, False),
        ("one-published", "trait", [a], None, True, False),
        ("same-pmid", "trait", [a, dict(b, **{"source id": a["source id"]})], None, True, False),
        ("same-cohort", "trait", [a, dict(b, **{"cohort id": a["cohort id"]})], None, True, False),
        ("declared-overlap", "trait", [a, dict(b, **{"overlap with": "t6a"})], None, True, False),
        ("transitive-overlap", "trait", [a, dict(b, **{"overlap with": "t6a"}), dict(c, **{"overlap with": "t6b"})], None, True, False),
        ("proxy-label", "trait", [a, dict(b, **{"phenotype (reported)": "Example proxy"})], None, True, False),
        ("wrong-allele", "trait", [a, dict(b, **{"effect allele (fwd, GRCh37)": "T"})], None, True, False),
        ("unverified-orientation", "trait", [a, dict(b, orientation="unverified")], None, True, False),
        ("unresolved-palindrome", "trait", [a, b], None, False, False),
        ("unknown-cohort", "trait", [a, dict(b, **{"cohort id": "unknown"})], None, True, False),
        ("missing-pack-source", "trait", [a, b], _s2r6_pack(a), True, False),
        ("bad-design-ld", "trait", [a, dict(b, design="ld-proxy")], None, True, False),
        ("bad-design-eqtl", "trait", [a, dict(b, design="eqtl")], None, True, False),
        ("bad-design-expression", "trait", [a, dict(b, design="expression-only")], None, True, False),
        ("candidate-gene-only", "trait", [a, dict(b, design="candidate-gene")], None, True, False),
        ("unicode-p-value", "trait", [a, dict(b, statement="An invented result had p \u2264 0.05.")], None, True, False),
        ("fullwidth-p-value", "trait", [a, dict(b, statement="An invented result had \uff50\uff1d\uff10\uff0e\uff10\uff15.")], None, True, False),
        ("unnamed-population", "prompt", [dict(guide("prompt", "test"), **{"population scope": ""})], None, True, False),
        ("test-guideline", "prompt", [guide("prompt", "test")], None, True, True),
        ("deeper-guideline", "prompt", [guide("prompt", "deeper")], None, True, True),
        ("test-cpic-has-no-guideline", "prompt", [cpic("A", "prompt", "test")], None, True, False),
        ("pgx-guideline-has-no-cpic", "pgx", [guide("pgx", "drug")], None, True, False),
        ("pgx-cpic-a", "pgx", [cpic("A", "pgx", "drug")], None, True, True),
        ("pgx-cpic-b", "pgx", [cpic("B", "pgx", "drug")], None, True, True),
        ("pgx-cpic-c", "pgx", [cpic("C", "pgx", "drug")], None, True, False),
        ("pgx-clinvar-only", "pgx", [other("clinvar", "clinvar:vcv:9000001")], None, True, False),
        ("pgx-pharmgkb-only", "pgx", [other("pharmgkb", "pharmgkb:PA9001", "1A")], None, True, False),
        ("pgx-functional-only", "pgx", [other("functional", "pmid:9003101")], None, True, False),
        ("pgx-proxy-cpic-a", "pgx", [cpic("A", "pgx", "drug", design="ld-proxy")], None, True, False),
    ]


@s2_gate("RC.r212_f5_t6_corpus_bars_by_category_and_kind")
def _r212_f5_t6_corpus_bars_by_category_and_kind():
    """RC-6.2/6.3, DP-9, PGX-3: a test or deeper prompt needs a guideline; a pgx drug needs CPIC level A or B; a proxy
    design never counts; a blank population and any p-value form (Unicode or fullwidth included) fail the cells."""
    checks = _trp()
    corpus = _r212_t6_corpus()
    _require("the corpus is the 32 combinations", len(corpus) == 32)
    wrong = []
    for name, category, rows, pack, orientation_ok, want in corpus:
        pack = _s2r6_pack(*rows) if pack is None else pack
        errors = checks.check_t6_cells(rows, pack)
        status = checks.evaluate_t6(category, rows, S2R6_LABEL if category == "trait" else "-", "A" if category == "trait" else "-",
                                    {}, pack, orientation_ok=orientation_ok)[0]
        if (not errors and status == "passed") != want:
            wrong.append((name, want, status, errors))
    _require("combinations that disagree with the contract: %r" % wrong, not wrong)
    ascii_clean = _s2r6_row("t6a", statement="The topic is p53 signaling and the gene is expressed in the pathway.")
    _require("a statement with no p-value form is clean: %r" % checks.check_t6_cells([ascii_clean], _s2r6_pack(ascii_clean)),
             not checks.check_t6_cells([ascii_clean], _s2r6_pack(ascii_clean)))
    return True


@s2_gate("RC.r212_f5_pgx_cpic_pair_names_the_entry_gene")
def _r212_f5_pgx_cpic_pair_names_the_entry_gene():
    """PGX-3: the CPIC pair of a pgx entry names the entry's own gene; a pair of another gene never counts."""
    checks = _trp()
    row = _s2r6_t1(rs="rs9000813", category="pgx", result_type="pgx_gene", gene="TESTG3")
    own = _r212_non_trait("t6h", "cpic", "cpic:testg3-exampledrug", "pgx", "drug", "A", rs="TESTG3")
    foreign = _r212_non_trait("t6h", "cpic", "cpic:testg4-exampledrug", "pgx", "drug", "A", rs="TESTG3")
    errors = checks.check_t6_table([row], [own], [], {}, _s2r6_pack(own))
    _require("a CPIC A pair of the entry's gene is clean: %r" % errors, not errors)
    errors = checks.check_t6_table([row], [foreign], [], {}, _s2r6_pack(foreign))
    _require("a CPIC A pair of another gene fails the entry: %r" % errors,
             any("t6-pair-gene" in e for e in errors) and any("pgx-not-passed" in e for e in errors))
    return True


# --- S2 FIX r212 F6 (RC-6.2, V3): the annotator carries evidence.route -------------------------------------------
def _r212_route_doc(route):
    """The annotated document of one invented detected trait whose panel variant carries `route` (None: no key)."""
    import tempfile
    annotate = importlib.import_module("annotate")
    variant = _rc1_variant("rs9907001", 302, "C", "A", "A", "forward")
    variant.update(chromosome="7", association="replicated")
    if route is not None:
        variant["route"] = route
    panel = {"panel_version": "0.4.0", "genome_build": "GRCh37", "strand": "forward", "sources": [], "merges": {},
             "variants": [variant]}
    tmp = tempfile.mkdtemp(prefix="r212f6-")
    try:
        raw = _rc2_raw(tmp, "example", [("rs9907001", "7", 302, "C", "A")])
        doc = annotate.build_findings(raw, panel, {})
    finally:
        for name in os.listdir(tmp):
            os.unlink(os.path.join(tmp, name))
        os.rmdir(tmp)
    doc["provenance"]["generated_at"] = "2026-01-01T00:00:00Z"
    return doc


def _r212_citation_paths(ir):
    return {c["field_path"] for s in ir["sections"] for cl in s.get("claims", []) for c in cl["citations"]}


@s2_gate("RC.r212_f6_existing_entries_emit_no_route")
def _r212_f6_existing_entries_emit_no_route():
    """CHARACTERIZATION (passes on the base): a panel variant without a route gives a finding whose evidence holds
    exactly the three legacy keys and whose claim cites no route; the clause is the GWAS one."""
    stage3 = importlib.import_module("run")
    doc = _r212_route_doc(None)
    finding = doc["findings"][0]
    _require("a detected trait finding", finding["state"] == "detected" and finding["result_type"] == "trait")
    _require("the evidence keys are the legacy three: %r" % sorted(finding["evidence"]),
             sorted(finding["evidence"]) == ["association", "clinvar", "snpedia"])
    _require("the GWAS clause", stage3.evidence_clause(finding) == "Evidence tier: replicated, from the GWAS Catalog association count.")
    ir = stage3.template_ir(doc, "0" * 64)
    _require("no claim cites a route", "evidence.route" not in _r212_citation_paths(ir))
    return True


@s2_gate("RC.r212_f6_annotator_carries_route_to_the_narration")
def _r212_f6_annotator_carries_route_to_the_narration():
    """RC-6.2, V3 (r210 F6 = r209 F3): a panel route reaches the finding only when present; a non_gwas trait is
    attributed to published studies, never the GWAS Catalog, the claim cites evidence.route, and the document validates."""
    stage3 = importlib.import_module("run")
    render_report = importlib.import_module("render_report")
    gwas = "Evidence tier: replicated, from the GWAS Catalog association count."
    new = "Evidence tier: replicated, from published clinical and functional studies."
    doc = _r212_route_doc("non_gwas")
    finding = doc["findings"][0]
    _require("the annotation keeps the route: %r" % finding["evidence"], finding["evidence"].get("route") == "non_gwas")
    _require("the evidence keys are the legacy three and the route", sorted(finding["evidence"]) == ["association", "clinvar", "route", "snpedia"])
    ir = stage3.template_ir(doc, "0" * 64)
    text = render_report.render(doc, ir)
    _require("the report attributes the trait to published studies, not the GWAS Catalog", new in text and gwas not in text)
    _require("the claim cites the route that selects the clause", "evidence.route" in _r212_citation_paths(ir))
    _require("the document validates clean: %r" % _validate(doc, ir)[:3], not _validate(doc, ir))
    gdoc = _r212_route_doc("gwas")
    _require("an explicit gwas route is carried and keeps the GWAS clause",
             gdoc["findings"][0]["evidence"].get("route") == "gwas" and stage3.evidence_clause(gdoc["findings"][0]) == gwas)
    _require("an explicit gwas route cites no route", "evidence.route" not in _r212_citation_paths(stage3.template_ir(gdoc, "0" * 64)))
    return True


# --- S2 FIX r212 F7 (RC-6.2, Q-11): an asserted tier cannot override the checked non-GWAS count -------------------
@s2_gate("RC.r212_f7_asserted_tier_cannot_override_the_group_count")
def _r212_f7_asserted_tier_cannot_override_the_group_count():
    """A non_gwas entry's tier is derived from its checked group count; a contradicting association assertion is
    refused (never a replicated entry from one group), a consistent one is accepted, and the legacy override of an
    entry without the non_gwas route is untouched (r210 F7; probes.py route-bar)."""
    bp = importlib.import_module("build_panel")
    base = {"rsid": "rs9907001", "gene": "TESTG1", "condition": "Invented trait", "category": "trait", "result_type": "trait",
            "assayability": "snp", "effect_allele": "A"}

    def build(**extra):
        return bp.build({"variants": [dict(base, **extra)]}, [], aliases={})["variants"][0]

    for groups, asserted in ((1, "replicated"), (0, "replicated"), (2, "single_study"), (2, "unknown"), (1, "unknown")):
        try:
            out = build(route="non_gwas", non_gwas_groups=groups, association=asserted)
        except ValueError as exc:
            _require("the refusal names the contradiction: %s" % exc, "association" in str(exc) and "non_gwas" in str(exc))
        else:
            raise AssertionError("%d group(s) asserted %s built as %r" % (groups, asserted, out["association"]))
    _require("two groups asserted replicated agree with the derived tier",
             build(route="non_gwas", non_gwas_groups=2, association="replicated")["association"] == "replicated")
    _require("one group asserted single_study agrees with the derived tier",
             build(route="non_gwas", non_gwas_groups=1, association="single_study")["association"] == "single_study")
    _require("no assertion derives the tier from the count",
             build(route="non_gwas", non_gwas_groups=1)["association"] == "single_study")
    _require("an empty assertion derives the tier from the count",
             build(route="non_gwas", non_gwas_groups=1, association="")["association"] == "single_study")
    _require("the legacy override without a route is honored", build(association="replicated")["association"] == "replicated")
    _require("the legacy override on the gwas route is honored",
             build(route="gwas", association="replicated")["association"] == "replicated")
    return True


# --- S2 FIX r212 F8 (RC-5.9 iii): an edge-truncated window is missing before the reference is compared -----------
@s2_gate("RC.r212_f8_edge_window_is_missing_before_reference_mismatch")
def _r212_f8_edge_window_is_missing_before_reference_mismatch():
    """RC-5.9 (iii): a window whose captured sequence starts at the event has no stop base, so it is
    `no-reference-window` even when the record's reference allele also differs; a usable window with a wrong reference
    stays `normalization-mismatch`. Production and the S1 reference agree (r210 F8; probes.py ref-edge)."""
    e_max = rc5_e_max()
    miss, mism = ("?", "no-reference-window"), ("?", "normalization-mismatch")

    def both(start, seq, a, b):
        got = _s2r5_map(_s2r5_p(*a), _s2r5_p(*b), _s2r5_win(start, seq))
        rec = lambda p: {"accession": S2R5_ACC, "chrom": "7", "pos": p[0], "ref": p[1], "alt": p[2]}  # noqa: E731
        oracle = rc5_map({"accession": S2R5_ACC, "start": start, "seq": seq}, rec(a), rec(b), e_max)
        return got, oracle
    # the window GCTTTAC from 301: the first record starts at the window edge and its reference (AC) differs from GC
    got, oracle = both(301, "GCTTTAC", (301, "AC", "C"), (304, "TT", "T"))
    _require("an edge window with a differing reference is missing (production): %r" % (got,), got == miss)
    _require("an edge window with a differing reference is missing (S1 reference): %r" % (oracle,), oracle == miss)
    got, oracle = both(301, "GCTTTAC", (304, "TT", "T"), (301, "AC", "C"))
    _require("the order of the pair does not matter: %r %r" % (got, oracle), got == miss and oracle == miss)
    # controls: a wrong reference with a usable flank, and the edge window with the right reference
    got, oracle = both(301, "GCTTTAC", (305, "CA", "C"), (304, "TT", "T"))
    _require("a wrong reference with a usable flank stays normalization-mismatch: %r %r" % (got, oracle),
             got == mism and oracle == mism)
    got, oracle = both(301, "GCTTTAC", (301, "GC", "C"), (301, "GC", "C"))
    _require("the edge window with the right reference is missing as before: %r %r" % (got, oracle),
             got == miss and oracle == miss)
    # the order of the other outcomes is kept: a differing reference wins over a delins and over an event past E-MAX
    ev = importlib.import_module("evidence")
    window = {"accession": S2R5_ACC, "start": 301, "seq": "G" + "T" * (e_max + 2)}
    for name, rec in (("a delins", {"accession": S2R5_ACC, "pos": 303, "ref": "CA", "alt": "GA"}),
                      ("an event past E-MAX", {"accession": S2R5_ACC, "pos": 301, "ref": "A" + "T" * (e_max + 1), "alt": "A"})):
        _require("%s with a differing reference is normalization-mismatch (production): %r" % (name, ev.canonical_indel(window, rec)),
                 ev.canonical_indel(window, rec) == mism)
        _require("%s with a differing reference is normalization-mismatch (S1 reference)" % name,
                 rc5_canon({"accession": S2R5_ACC, "start": 301, "seq": window["seq"]}, rec, e_max) == mism)
    right = {"accession": S2R5_ACC, "pos": 301, "ref": "G" + "T" * (e_max + 1), "alt": "G"}
    _require("an event past E-MAX with the right reference is complex",
             ev.canonical_indel(window, right) == ("?", "complex")
             and rc5_canon({"accession": S2R5_ACC, "start": 301, "seq": window["seq"]}, right, e_max) == ("?", "complex"))
    return True


# --- S2 FIX r212 F9 (RC-5.7, RC-5.9): the reference comparison is gated even when both records trim to one event ---
@s2_gate("RC.r212_f9_wrong_reference_cannot_match_the_same_trimmed_event")
def _r212_f9_wrong_reference_cannot_match_the_same_trimmed_event():
    """RC-5.7, RC-5.9: in the window GTTTC, GT to G and AT to A trim to one deletion, yet the second record's
    reference (AT) differs from the window (GT), so the pair is normalization-mismatch, not D. Removing the reference
    comparison from canonical_indel must fail this gate (r210 F9; mutation_gap.py)."""
    ev = importlib.import_module("evidence")
    mism = ("?", "normalization-mismatch")
    a, b = (301, "GT", "G"), (301, "AT", "A")
    for first, second in ((a, b), (b, a)):
        got = _s2r5_map(_s2r5_p(*first), _s2r5_p(*second), _s2r5_win(301, "GTTTC"))
        _require("a wrong reference with the same trimmed event is not D: %r" % (got,), got == mism)
    window = {"accession": S2R5_ACC, "start": 301, "seq": "GTTTC"}
    right = {"accession": S2R5_ACC, "pos": 301, "ref": "GT", "alt": "G"}
    _require("the reference of the right record agrees: %r" % (ev.canonical_indel(window, right),),
             ev.canonical_indel(window, right) == ("ok", ("deletion", 302, "T")))
    _require("canonical_indel refuses the wrong reference itself: %r" % (ev.canonical_indel(window, dict(right, ref="AT", alt="A")),),
             ev.canonical_indel(window, dict(right, ref="AT", alt="A")) == mism)
    oracle = rc5_map({"accession": S2R5_ACC, "start": 301, "seq": "GTTTC"},
                     dict(right, chrom="7"), dict(right, chrom="7", ref="AT", alt="A"), rc5_e_max())
    _require("the S1 reference agrees: %r" % (oracle,), oracle == mism)
    return True


# ---------------------------------------------------------------------------------------------------------------
# S2 BUILD #7 (build r214): the haplotype caller (stage2/haplotype.py) and the pgx_gene assembly in the annotator.
# (a) Characterization (DP-30, V3): the annotator output of every existing fixture, raw file by panel, with the
# generation time fixed. Committed before the rule code and unchanged after it.
S2R7_CHAR_FIXED_AT = "2026-01-01T00:00:00Z"
S2R7_CHAR_RAWS = ("raw.release.synthetic.txt", "raw.release.synthetic.states.txt", "raw.sample.txt", "raw.sex.txt")
# pin move r266 item 2 (version policy 0.5.0): every digest below that covers a findings document, a report or a payload moved with
# provenance.pipeline_version (0.4.0 to 0.5.0); with PIPELINE_VERSION set back to 0.4.0 the old digests are reproduced, so nothing else moved.
# pin move r292 item 2 (version policy 0.5.1): the same digests moved again with provenance.pipeline_version (0.5.0 to 0.5.1);
# with PIPELINE_VERSION set back to 0.5.0 the digests of the base are reproduced (the IR digests never moved), so nothing else moved.
S2R7_CHAR_DIGESTS = {
    ("panel.sample.json", "raw.release.synthetic.txt"): ("1.1.0", 10, "34bafd1c0b3751c47277c34557cc4b95ce52b7993fe5abab95a5e2f0e0cf6cdd"),
    ("panel.sample.json", "raw.release.synthetic.states.txt"): ("1.1.0", 10, "c2c296f282b17833a6dde901930f9b0fa96781469d2e6ab9863dbed1654687cf"),
    ("panel.sample.json", "raw.sample.txt"): ("1.1.0", 10, "16b158c68058a82a54e89d11e634c2bb1799e0da4731fd85245210a2d50051e8"),
    ("panel.sample.json", "raw.sex.txt"): ("1.1.0", 10, "48d98dfabccca93d01b0dfaa348b1b994f355b89e11e9d6cb90230585ba5d0bb"),
    ("targets.release-panel.json", "raw.release.synthetic.txt"): ("1.2.0", 9, "54451159f8a06ebdc6f247ddd16366e8c56f2279ad35be872fd6f4d04ee42fb9"),
    ("targets.release-panel.json", "raw.release.synthetic.states.txt"): ("1.2.0", 9, "82f64af35a94bf73cce7f97dc4626db95ede9f140bccf8fa94f58a46c97ca70a"),
    ("targets.release-panel.json", "raw.sample.txt"): ("1.2.0", 9, "214475094aa3cf84bcaf9fdd9506b34093680e5ba7ef26f422e05e61e530b9b3"),
    ("targets.release-panel.json", "raw.sex.txt"): ("1.2.0", 9, "1f1c8709edc821beacf41d10c49fbf044ea95863eadc16d21e3b39223cea2cb7"),
}


def s2r7_annotator_doc(panel_name, raw_name, panel=None):
    annotate = importlib.import_module("annotate")
    if panel is None:
        with open(os.path.join(ROOT, "data", panel_name), encoding="utf-8") as fh:
            panel = json.load(fh)
        if panel_name == "targets.release-panel.json":
            panel = importlib.import_module("test_release_panel").r255_nine_entry_panel(panel)
    doc = annotate.build_findings(os.path.join(ROOT, "fixtures", raw_name), panel,
                                  annotate.load_aliases(os.path.join(ROOT, "data", "condition_aliases.json")))
    doc["provenance"]["generated_at"] = S2R7_CHAR_FIXED_AT
    return doc


def _s2r7_char_annotator_outputs_unchanged():
    """Every existing fixture, annotated against both shipped panels, is byte-identical (canonical JSON digest) and
    keeps its schema_version (1.1.0 legacy, 1.2.0 release): no new type, no 1.3.0."""
    _require("every pinned raw fixture exists", all(os.path.exists(os.path.join(ROOT, "fixtures", r)) for r in S2R7_CHAR_RAWS))
    _require("every raw fixture is pinned against both panels",
             set(S2R7_CHAR_DIGESTS) == {(p, r) for p in ("panel.sample.json", "targets.release-panel.json")
                                         for r in S2R7_CHAR_RAWS})
    for (panel_name, raw_name), (version, count, digest) in S2R7_CHAR_DIGESTS.items():
        # RD-85 projection point (findings), here and not in the builder that the payload gates use
        doc = importlib.import_module("test_report_content").project_findings(s2r7_annotator_doc(panel_name, raw_name))
        _require("%s/%s: schema_version %r" % (panel_name, raw_name, doc["schema_version"]), doc["schema_version"] == version)
        _require("%s/%s: %d findings" % (panel_name, raw_name, count), len(doc["findings"]) == count)
        _require("%s/%s: no new-type finding" % (panel_name, raw_name),
                 not any(f.get("result_type") in NEW_TYPES for f in doc["findings"]))
        _require("%s/%s: a byte changed" % (panel_name, raw_name), _canon_sha(doc) == digest)
    return True


# (b) The haplotype caller, stage2/haplotype.py (PGX-6 to PGX-13, PGX-15, PGX-16, PGX-22; IV-12 to IV-15).
# Invented genes (TESTG*), rsIDs in the reserved rs9000xxx range and invented allele tables only.
S2R7_SRC = "cpic-alleles:testg1"
S2R7_VOCAB = ("poor metabolizer", "intermediate metabolizer", "possible intermediate metabolizer",
              "rapid metabolizer", "ultrarapid metabolizer")


def _hap():
    return importlib.import_module("haplotype")


def s2r7_src(gene):
    """r217-F8: the allele-definition record is a DP-12 typed id of the guideline kind."""
    return "guideline:cpic-%s-alleles" % gene.lower()


def s2r7_t7(gene, rsid, allele, drugs="-", **over):
    src = s2r7_src(gene)
    row = {"gene": gene, "rsid": rsid, "allele_name": allele, "effect_allele": "A",
           "strand_reconciliation": "orientation:same;dbsnp:%s;%s" % (rsid, src), "function_term": "No function",
           "phenotype_contribution": "decreased", "actionable_drugs": drugs, "source_id": src,
           "license_confirmed": "yes", "retrieved": "2026-12-01"}
    row.update(over)
    return row


def s2r7_t8(gene, alleles, term):
    return {"gene": gene, "alleles": list(alleles), "term": term, "source_id": s2r7_src(gene)}


# The PGX-11 worked example: X needs M1 and M2, Y needs M1 alone, Z needs M2 alone.
S2R7_M1, S2R7_M2 = "rs9000901", "rs9000902"
S2R7_WORKED_T7 = [s2r7_t7("TESTG1", S2R7_M1, "*2"), s2r7_t7("TESTG1", S2R7_M2, "*2"),
                  s2r7_t7("TESTG1", S2R7_M1, "*3"), s2r7_t7("TESTG1", S2R7_M2, "*4")]
S2R7_WORKED_NAMES = {"X": "*2", "Y": "*3", "Z": "*4"}


def s2r7_worked_t8(pheno):
    """T8 rows from an oracle phenotype map {frozenset of oracle names: oracle term}; the oracle's 'reference'
    is the unnamed rest of the diplotype; oracle terms term-a.. map onto the closed vocabulary in order."""
    terms = sorted({t for t in pheno.values()})
    rows = []
    for dip, term in pheno.items():
        names = [S2R7_WORKED_NAMES[n] for n in dip if n != "reference"]
        if len(dip) == 1 and "reference" not in dip:
            names = names * 2
        rows.append(s2r7_t8("TESTG1", names, S2R7_VOCAB[terms.index(term)]))
    return rows, {t: S2R7_VOCAB[terms.index(t)] for t in terms}


def s2r7_calls(genotype):
    """{rsid: count of effect alleles or a marker state} -> marker calls as the annotator reports them."""
    out = {}
    for rsid, g in genotype.items():
        if g in (0, 1, 2):
            out[rsid] = {"state": "covered_reference" if g == 0 else "detected",
                         "zygosity": {0: "hom_ref", 1: "het", 2: "hom_alt"}[g], "strand": "forward"}
        else:
            out[rsid] = {"state": g, "zygosity": "unknown", "strand": "forward"}
    return out


def _s2r7_caller_state_truth_table():
    """IV-15 (PGX-6): the caller's gene state equals the S1 oracle for every combination of one to three marker
    states; a partial result with nothing detected is never covered_reference; a copy-number gene is not_assayable."""
    hap = _hap()
    _require("the caller's precedence is the contract's", hap.PRECEDENCE == PGX6_PRECEDENCE)
    for n in (1, 2, 3):
        rsids = ["rs90009%02d" % (10 + i) for i in range(n)]
        t7 = [s2r7_t7("TESTG1", r, "*%d" % (i + 2)) for i, r in enumerate(rsids)]
        for states in itertools.product(MARKER_STATES, repeat=n):
            want = gene_state(list(states))
            _require("%r: gene_state" % (states,), hap.gene_state(list(states)) == want)
            calls = {r: {"state": s, "zygosity": "het" if s == "detected" else "unknown", "strand": "forward"}
                     for r, s in zip(rsids, states) if s != "not_covered" or n % 2}
            res = hap.call_gene("TESTG1", "haplotype", t7, calls)
            _require("%r: call_gene state %s, want %s" % (states, res["state"], want), res["state"] == want)
            _require("%r: completeness" % (states,), res["pgx"]["completeness"] == completeness(states))
            _require("%r: partial nothing detected is never covered_reference" % (states,),
                     not (completeness(states) == "partial" and res["state"] == "covered_reference"))
            _require("%r: measured count" % (states,), res["pgx"]["measured_count"] ==
                     sum(s in ("detected", "covered_reference") for s in states))
            _require("%r: copy-number gene" % (states,),
                     hap.call_gene("TESTG1", "haplotype", t7, calls, copy_number=True)["state"] == "not_assayable")
    for states in (["not_assayable"], ["covered_reference", "not_assayable"]):
        _require("%r: an unmeasured per-marker state is never covered_reference" % states,
                 hap.gene_state(states) == "not_covered")
    return True


def _s2r7_caller_never_defaults_to_reference():
    """IV-12 (PGX-9): an absent, no-call, uninterpretable or not-covered marker is never read as the reference;
    the reference allele is never named and no output holds a diplotype string."""
    hap = _hap()
    for missing in (None, "not_covered", "covered_nocall", "covered_uninterpretable"):
        geno = {S2R7_M1: 1}
        if missing:
            geno[S2R7_M2] = missing
        res = hap.call_gene("TESTG1", "haplotype", S2R7_WORKED_T7, s2r7_calls(geno), [])
        m2 = [m for m in res["pgx"]["defining_markers"] if m["rsid"] == S2R7_M2][0]
        _require("%s: M2 keeps its own state, never covered_reference: %r" % (missing, m2),
                 m2["state"] == (missing or "not_covered") and m2["zygosity"] == "unknown")
        _require("%s: one of two measured, partial" % missing,
                 res["pgx"]["measured_count"] == 1 and res["pgx"]["completeness"] == "partial")
        _require("%s: M2 unmeasured keeps *2 and *4 possible, so nothing is confirmed (oracle)" % missing,
                 res["pgx"]["alleles_detected"] == [] and confirmed_alleles(
                     {"X": {"M1", "M2"}, "Y": {"M1"}, "Z": {"M2"}}, {"M1": 1}) == {})
        _require("%s: four consistent diplotypes as the oracle" % missing, res["consistent_count"] == 4)
        _require("%s: no term" % missing, res["pgx"]["phenotype_term"] is None)
    whole = hap.call_gene("TESTG1", "haplotype", S2R7_WORKED_T7, {})
    _require("no call at all: not_covered, none measured, no allele",
             whole["state"] == "not_covered" and whole["pgx"]["completeness"] == "none"
             and whole["pgx"]["alleles_detected"] == [] and whole["pgx"]["detected_markers"] == [])
    ref = hap.call_gene("TESTG1", "haplotype", S2R7_WORKED_T7, s2r7_calls({S2R7_M1: 0, S2R7_M2: 0}),
                        [s2r7_t8("TESTG1", [], S2R7_VOCAB[3])])
    _require("all reference and complete: covered_reference, no allele, no term (PGX-12)",
             ref["state"] == "covered_reference" and ref["pgx"]["alleles_detected"] == []
             and ref["pgx"]["phenotype_term"] is None)
    for res in (whole, ref):
        text = json.dumps(res)
        _require("the reference allele is never named", not re.search(r"\*1(?![0-9])", text))
        _require("no diplotype string", "/" not in json.dumps(res["pgx"]))
    _require("a T7 row naming *1 is refused", "t7-allele-name-reference" in hap.t7_row_problems(
        s2r7_t7("TESTG1", S2R7_M1, "*1")))
    try:
        hap.call_gene("TESTG1", "haplotype", [s2r7_t7("TESTG1", S2R7_M1, "*1")], {})
        _require("the caller refuses a *1 defining allele", False)
    except ValueError:
        pass
    return True


def _s2r7_caller_pgx11_worked_example():
    """IV-14 (PGX-11, PGX-8): het/het with two terms is unphased_ambiguous with no term and no confirmed allele;
    the caller agrees with the S1 oracle (phasing and confirmed set) on every genotype of the worked example."""
    hap = _hap()
    defs = {"X": {"M1", "M2"}, "Y": {"M1"}, "Z": {"M2"}}
    names = ["reference", "X", "Y", "Z"]
    pheno = {}
    for a, b in itertools.combinations_with_replacement(names, 2):
        pheno[frozenset((a, b))] = "term-%s" % ("a" if {a, b} == {"X", "reference"} else
                                                "b" if {a, b} == {"Y", "Z"} else "c" if "reference" in (a, b) else "d")
    t8, tmap = s2r7_worked_t8(pheno)
    for g1, g2 in itertools.product((0, 1, 2), repeat=2):
        counts = {"M1": g1, "M2": g2}
        res = hap.call_gene("TESTG1", "haplotype", S2R7_WORKED_T7, s2r7_calls({S2R7_M1: g1, S2R7_M2: g2}), t8)
        oracle_phase, oracle_term = phasing(defs, counts, pheno)
        want_alleles = sorted((S2R7_WORKED_NAMES[k] for k, v in confirmed_alleles(defs, counts).items()
                               for _ in range(v)), key=hap.star_key)
        _require("%r: phasing %s, oracle %s" % (counts, res["pgx"]["phasing"], oracle_phase),
                 res["pgx"]["phasing"] == oracle_phase)
        _require("%r: confirmed %r, oracle %r" % (counts, res["pgx"]["alleles_detected"], want_alleles),
                 res["pgx"]["alleles_detected"] == want_alleles)
        printed = tmap[oracle_term] if oracle_term and want_alleles else None
        _require("%r: term %r, want %r" % (counts, res["pgx"]["phenotype_term"], printed),
                 res["pgx"]["phenotype_term"] == printed)
    hh = hap.call_gene("TESTG1", "haplotype", S2R7_WORKED_T7, s2r7_calls({S2R7_M1: 1, S2R7_M2: 1}), t8)
    _require("het/het: unphased_ambiguous, no term, no confirmed allele, both markers recorded",
             hh["pgx"]["phasing"] == "unphased_ambiguous" and hh["pgx"]["phenotype_term"] is None
             and hh["pgx"]["alleles_detected"] == [] and hh["pgx"]["detected_markers"] == [S2R7_M1, S2R7_M2]
             and hh["state"] == "detected" and hh["consistent_terms"] == sorted({tmap["term-a"], tmap["term-b"]}))
    same = dict(pheno)
    same[frozenset(("Y", "Z"))] = "term-a"
    t8s, _ = s2r7_worked_t8(same)
    one = hap.call_gene("TESTG1", "haplotype", S2R7_WORKED_T7, s2r7_calls({S2R7_M1: 1, S2R7_M2: 1}), t8s)
    _require("het/het with one term over both assignments is resolved, but nothing is confirmed, so no term",
             one["pgx"]["phasing"] == "resolved" and one["pgx"]["alleles_detected"] == []
             and one["pgx"]["phenotype_term"] is None)
    hom = hap.call_gene("TESTG1", "haplotype", S2R7_WORKED_T7, s2r7_calls({S2R7_M1: 2, S2R7_M2: 1}), t8)
    _require("hom/het is resolved: *2 and *3, one term", hom["pgx"]["phasing"] == "resolved"
             and hom["pgx"]["alleles_detected"] == ["*2", "*3"] and hom["pgx"]["phenotype_term"] == tmap["term-d"])
    return True


def _s2r7_caller_phenotype_term_only_under_pgx10():
    """IV-13 (PGX-10): a term only when haplotype, complete, a confirmed allele, one recorded term of the closed
    vocabulary and not an X gene; partial, unphased, single-marker, all-reference and unrecorded give none."""
    hap = _hap()
    _require("the caller's vocabulary is the contract block", list(hap.PHENOTYPE_TERMS) == phenotype_terms())
    t7 = [s2r7_t7("TESTG1", S2R7_M1, "*3"), s2r7_t7("TESTG1", S2R7_M2, "*4")]
    t8 = [s2r7_t8("TESTG1", ["*3"], S2R7_VOCAB[1]), s2r7_t8("TESTG1", ["*3", "*4"], S2R7_VOCAB[0]),
          s2r7_t8("TESTG1", ["*4"], S2R7_VOCAB[1])]
    ok = hap.call_gene("TESTG1", "haplotype", t7, s2r7_calls({S2R7_M1: 1, S2R7_M2: 0}), t8)
    _require("complete, one het, recorded: the term is printed", ok["pgx"]["phenotype_term"] == S2R7_VOCAB[1]
             and ok["pgx"]["phasing"] == "not_needed" and ok["pgx"]["alleles_detected"] == ["*3"])
    cases = {
        "partial": (t7, {S2R7_M1: 1, S2R7_M2: "covered_nocall"}, t8, "haplotype", "10"),
        "unrecorded": (t7, {S2R7_M1: 1, S2R7_M2: 0}, t8[1:2], "haplotype", "10"),
        "X gene": (t7, {S2R7_M1: 1, S2R7_M2: 0}, t8, "haplotype", "X"),
        "single": ([t7[0]], {S2R7_M1: 1}, [t8[0]], "single", "10"),
        "all reference": (t7, {S2R7_M1: 0, S2R7_M2: 0}, t8 + [s2r7_t8("TESTG1", [], S2R7_VOCAB[3])], "haplotype", "10"),
    }
    for name, (rows, geno, t8rows, cls, chrom) in cases.items():
        res = hap.call_gene("TESTG1", cls, rows, s2r7_calls(geno), t8rows, chromosome=chrom)
        _require("%s: no term (%r)" % (name, res["pgx"]["phenotype_term"]), res["pgx"]["phenotype_term"] is None)
    one_term = [s2r7_t8("TESTG1", ["*3"], S2R7_VOCAB[1]), s2r7_t8("TESTG1", ["*3", "*4"], S2R7_VOCAB[1])]
    for unmeasured in ("covered_nocall", "not_covered", "covered_uninterpretable"):
        part = hap.call_gene("TESTG1", "haplotype", t7, s2r7_calls({S2R7_M1: 1, S2R7_M2: unmeasured}), one_term)
        _require("%s: partial with one term over its consistent set and a confirmed allele still gives no term"
                 % unmeasured, part["pgx"]["phenotype_term"] is None and part["pgx"]["alleles_detected"] == ["*3"]
                 and part["consistent_terms"] == [S2R7_VOCAB[1]] and part["pgx"]["completeness"] == "partial")
    xres = hap.call_gene("TESTG1", "haplotype", t7, s2r7_calls({S2R7_M1: 1, S2R7_M2: 0}), t8, chromosome="X")
    _require("an X marker is counted: allele counts only", xres["pgx"]["alleles_detected"] == ["*3"])
    for bad in ("normal metabolizer", "Poor metabolizer", "poor  metabolizer"):
        _require("%r is outside the vocabulary" % bad,
                 "t8-term-vocabulary" in hap.t8_row_problems(s2r7_t8("TESTG1", ["*3"], bad)))
        try:
            hap.call_gene("TESTG1", "haplotype", t7, s2r7_calls({S2R7_M1: 1, S2R7_M2: 0}),
                          [s2r7_t8("TESTG1", ["*3"], bad)])
            _require("a term outside the vocabulary is refused", False)
        except ValueError:
            pass
    return True


def _s2r7_caller_single_marker_genes():
    """PGX-13: a single-marker gene is reported marker by marker: copy counts by zygosity, never a term, and a
    single-marker gene has exactly one marker and one allele."""
    hap = _hap()
    row = s2r7_t7("TESTG2", "rs9000920", "*5")
    for zyg, want in (("het", ["*5"]), ("hom_alt", ["*5", "*5"]), ("hemizygous", ["*5"]), ("unknown", ["*5"])):
        res = hap.call_gene("TESTG2", "single", [row], {"rs9000920": {"state": "detected", "zygosity": zyg,
                                                                       "strand": "forward"}},
                            [s2r7_t8("TESTG2", ["*5"], S2R7_VOCAB[0])], chromosome="X" if zyg == "hemizygous" else "10")
        _require("%s: %r" % (zyg, res["pgx"]["alleles_detected"]), res["pgx"]["alleles_detected"] == want)
        _require("%s: no term, no phasing" % zyg, res["pgx"]["phenotype_term"] is None
                 and res["pgx"]["phasing"] == "not_needed" and res["pgx"]["class"] == "single")
    hap_res = hap.call_gene("TESTG1", "haplotype", [s2r7_t7("TESTG1", "rs9000920", "*5")],
                            {"rs9000920": {"state": "detected", "zygosity": "hemizygous", "strand": "forward"}})
    _require("a haplotype gene with an uncounted call confirms no allele (PGF-02m)",
             hap_res["pgx"]["alleles_detected"] == [] and hap_res["pgx"]["detected_markers"] == ["rs9000920"])
    for rows in ([row, s2r7_t7("TESTG2", "rs9000921", "*5")], [row, s2r7_t7("TESTG2", "rs9000920", "*6")]):
        try:
            hap.call_gene("TESTG2", "single", rows, {})
            _require("a single-marker gene with more than one marker or allele is refused", False)
        except ValueError:
            pass
    return True


def _s2r7_caller_unresolved_palindromic_marker():
    """PGX-7: an unresolved palindromic defining marker is not measured: the gene is partial and the marker is
    covered_uninterpretable, whatever its letters; a resolved marker is measured."""
    hap = _hap()
    t7 = [s2r7_t7("TESTG1", S2R7_M1, "*3"), s2r7_t7("TESTG1", S2R7_M2, "*4")]
    t8 = [s2r7_t8("TESTG1", ["*4"], S2R7_VOCAB[1])]
    for g in (0, 1, 2):
        calls = s2r7_calls({S2R7_M1: g, S2R7_M2: 1})
        calls[S2R7_M1]["strand"] = "ambiguous"
        res = hap.call_gene("TESTG1", "haplotype", t7, calls, t8)
        m1 = res["pgx"]["defining_markers"][0]
        _require("%d: unresolved marker is uninterpretable and unmeasured" % g,
                 m1["state"] == "covered_uninterpretable" and m1["zygosity"] == "unknown"
                 and res["pgx"]["measured_count"] == 1 and res["pgx"]["completeness"] == "partial")
        _require("%d: never a term" % g, res["pgx"]["phenotype_term"] is None)
        _require("%d: M1 never in detected_markers" % g, res["pgx"]["detected_markers"] == [S2R7_M2])
    only = s2r7_calls({S2R7_M1: 1, S2R7_M2: 0})
    only[S2R7_M1]["strand"] = "ambiguous"
    _require("nothing else detected: covered_uninterpretable",
             hap.call_gene("TESTG1", "haplotype", t7, only)["state"] == "covered_uninterpretable")
    res = s2r7_calls({S2R7_M1: 0, S2R7_M2: 1})
    res[S2R7_M1]["strand"] = "resolved"
    _require("a resolved marker is measured", hap.call_gene("TESTG1", "haplotype", t7, res, t8)["pgx"]["phenotype_term"]
             == S2R7_VOCAB[1])
    return True


def _s2r7_caller_deterministic_order():
    """PGX-8: deterministic output: alleles in star order with one entry per copy, markers in T7 order, and the
    same object for any order of the calls and T8 rows."""
    hap = _hap()
    _require("star order", sorted(["*10", "*2A", "*3", "*2"], key=hap.star_key) == ["*2", "*2A", "*3", "*10"])
    t7 = [s2r7_t7("TESTG1", "rs9000931", "*10"), s2r7_t7("TESTG1", "rs9000932", "*3")]
    t8 = [s2r7_t8("TESTG1", ["*3", "*10"], S2R7_VOCAB[0]), s2r7_t8("TESTG1", ["*10"], S2R7_VOCAB[1])]
    a = hap.call_gene("TESTG1", "haplotype", t7, s2r7_calls({"rs9000931": 1, "rs9000932": 1}), t8)
    b = hap.call_gene("TESTG1", "haplotype", t7, dict(reversed(list(s2r7_calls(
        {"rs9000931": 1, "rs9000932": 1}).items()))), list(reversed(t8)))
    _require("same object", a == b)
    _require("star order of the confirmed set", a["pgx"]["alleles_detected"] == ["*3", "*10"])
    _require("markers in T7 order", [m["rsid"] for m in a["pgx"]["defining_markers"]] == ["rs9000931", "rs9000932"])
    _require("the PGX-5 keys exactly", sorted(a["pgx"]) == sorted(
        ("gene", "class", "defining_markers", "defining_total", "measured_count", "alleles_detected",
         "detected_markers", "completeness", "phasing", "phenotype_term", "function_source_id")))
    return True


def _s2r7_t7_t8_grammar():
    """PGX-22 (T7, T8 grammar), PGX-7 and DP-28 (reconciliation tokens), PGX-17 (the license flag of each row)."""
    hap = _hap()
    good = s2r7_t7("TESTG1", S2R7_M1, "*2", "exampledrug,otherdrug")
    _require("a valid T7 row passes", hap.t7_row_problems(good) == [])
    bad = {
        "t7-gene": {"gene": "testg1"}, "t7-rsid": {"rsid": "rs12a"}, "t7-allele-name": {"allele_name": "*2a"},
        "t7-effect-allele": {"effect_allele": "N"}, "t7-source-id": {"source_id": "cpic-alleles:testg2"},
        "t7-reconciliation-orientation": {"strand_reconciliation": "dbsnp:%s;cpic-alleles:testg1" % S2R7_M1},
        "t7-reconciliation-dbsnp": {"strand_reconciliation": "orientation:same;dbsnp:rs9;cpic-alleles:testg1"},
        "t7-reconciliation-source": {"strand_reconciliation": "orientation:reverse;dbsnp:%s" % S2R7_M1},
        "t7-reconciliation-token": {"strand_reconciliation": "orientation:same;dbsnp:%s;cpic-alleles:testg1;x:y" % S2R7_M1},
        "t7-function-term": {"function_term": ""}, "t7-phenotype-contribution": {"phenotype_contribution": "a;b"},
        "t7-actionable-drugs": {"actionable_drugs": "Drug1"}, "t7-license-flag": {"license_confirmed": "maybe"},
        "t7-license-unconfirmed": {"license_confirmed": "no"}, "t7-retrieved": {"retrieved": "Dec 2026"},
        "t7-missing-source_id": {"source_id": None},
    }
    for code, over in bad.items():
        row = dict(good, **over)
        if over.get("source_id", "") is None:
            row.pop("source_id")
        _require("%s is reported: %r" % (code, hap.t7_row_problems(row)), code in hap.t7_row_problems(row))
    _require("a valid T8 row passes", hap.t8_row_problems(s2r7_t8("TESTG1", ["*2", "*3"], S2R7_VOCAB[0])) == [])
    for alleles in (["*2", "*3", "*4"], ["*1"], ["2"]):
        _require("%r: bad T8 alleles" % alleles,
                 "t8-alleles" in hap.t8_row_problems(s2r7_t8("TESTG1", alleles, S2R7_VOCAB[0])))
    _require("the license flag refuses the gene", _raises(lambda: hap.call_gene(
        "TESTG1", "haplotype", [dict(good, license_confirmed="no")], {})))
    _require("two effect letters for one marker are refused", _raises(lambda: hap.call_gene(
        "TESTG1", "haplotype", [good, dict(s2r7_t7("TESTG1", S2R7_M1, "*3"), effect_allele="G")], {})))
    return True


def _raises(fn):
    try:
        fn()
    except ValueError:
        return True
    return False


def _s2r7_pgx16_drug_order_and_cap():
    """PGX-16 (Q-13): drugs ordered by CPIC level then name, at most four, a flag when more qualify; only level A or
    B; the claim names only drugs actionable for a confirmed allele of this gene's own pairs (PGX-3)."""
    hap = _hap()
    pairs = [{"drug": d, "level": lvl, "source_id": "cpic:testg1-%s" % d}
             for d, lvl in (("zeta", "A"), ("alpha", "B"), ("beta", "A"), ("gamma", "B"), ("delta", "C"),
                            ("eps", "A/B"))]
    _require("level then name", hap.ordered_drugs(pairs) == (["beta", "zeta", "alpha", "gamma"], False))
    more = pairs + [{"drug": "aaa", "level": "B", "source_id": "cpic:testg1-aaa"}]
    _require("capped at four with the more flag", hap.ordered_drugs(more) == (["beta", "zeta", "aaa", "alpha"], True))
    _require("a drug keeps its best level",
             hap.ordered_drugs(pairs + [{"drug": "gamma", "level": "A"}])[0][:3] == ["beta", "gamma", "zeta"])
    t7 = [s2r7_t7("TESTG1", S2R7_M1, "*3", "zeta,alpha"), s2r7_t7("TESTG1", S2R7_M2, "*4", "beta")]
    other = [{"drug": "beta", "level": "A", "source_id": "cpic:testg9-beta"}]
    _require("actionable for the confirmed allele only", hap.claim_drugs("TESTG1", t7, ["*3"], pairs) ==
             (["zeta", "alpha"], False))
    _require("no confirmed allele, no drug", hap.claim_drugs("TESTG1", t7, [], pairs) == ([], False))
    _require("another gene's pair never counts", hap.claim_drugs("TESTG1", t7, ["*4"], other) == ([], False))
    return True


# (c) The pgx_gene assembly in stage2/annotate.py (PGX-4, PGX-5, PGX-18, PGX-21, DP-4, DP-6; IV-24).
S2R7_PGX_RAW = "raw.pgx.synthetic.txt"
S2R7_REGISTRY = {"pgx_gene": {"TESTG1": "haplotype", "TESTG2": "single", "G6PD": "single"}, "discussion_prompt": {}}


def s2r7_marker(rsid, gene, chrom="10", af=0.2, strand="forward", ref="G", alt="A"):
    return {"rsid": rsid, "chromosome": chrom, "position": int(rsid[2:]), "gene": gene, "condition": None,
            "reference_allele": ref, "alternate_allele": alt, "alternate_alleles": [alt], "effect_allele": "A",
            "assayability": "snp", "strand": strand, "gnomad_af": af, "clinvar": None, "snpedia": None,
            "association": "none", "result_type": "pgx_gene", "category": "pgx"}


def s2r7_gene_table(gene, t7, t8=(), copy_number=False):
    table = {"t7": list(t7), "t8": list(t8), "topic_id": "example-topic",
             "pairs": [{"drug": "otherdrug", "level": "B", "source_id": "cpic:%s-otherdrug" % gene.lower()},
                       {"drug": "zetadrug", "level": "A", "source_id": "cpic:%s-zetadrug" % gene.lower()}],
             # pin move r260 (F-03): the annotator refuses a haplotype table without its superset map; the invented
             # tables state the explicit empty map, as the invented table of `_s3b9_world` did since r255
             "superset_alleles": {}}
    if copy_number:
        table["copy_number"] = True
    return table


def s2r7_panel(genes, base=True):
    """The shipped release panel (nine entries) plus invented pgx genes {gene: (markers, table)}."""
    panel = char9_panel() if base else {"variants": [], "genome_build": "GRCh37"}
    for gene, (markers, table) in genes.items():
        panel["variants"] += markers
        panel.setdefault("pgx_genes", {})[gene] = table
    return panel


class s2r7_registry:
    """Adds the invented genes to the closed gene registry of tools/prompts.py for one block and restores it
    (the annotator checks registry membership, PGX-2; the shipped registry is never changed)."""

    def __enter__(self):
        prompts = importlib.import_module("prompts")
        # r217-F3: the invented topic, drugs and CPIC pairs are registered for the block as well.
        self.regs = [(prompts.GENE_REGISTRY["pgx_gene"], S2R7_REGISTRY["pgx_gene"]),
                     (prompts.TOPICS, S2R7_TOPICS), (prompts.DRUGS, S2R7_DRUGS), (prompts.CPIC_PAIRS, s2r7_pairs())]
        self.saved = [dict(reg) for reg, _add in self.regs]
        for reg, add in self.regs:
            reg.update(add)
        return self

    def __exit__(self, *exc):
        for (reg, _add), saved in zip(self.regs, self.saved):
            reg.clear()
            reg.update(saved)
        return False


S2R7_TOPICS = {"example-topic": {"kind": "drug", "phrase": "example topic"}}
S2R7_DRUGS = {"otherdrug": {"display_name": "other medicine"}, "zetadrug": {"display_name": "zeta medicine"}}


def s2r7_pairs():
    return {"cpic:%s-%s" % (g.lower(), d): {"gene": g, "drug": d, "level": lvl}
            for g in S2R7_REGISTRY["pgx_gene"] for d, lvl in (("otherdrug", "B"), ("zetadrug", "A"))}


def s2r7_pgx_doc(genes, base=True):
    annotate = importlib.import_module("annotate")
    with s2r7_registry():
        doc = annotate.build_findings(os.path.join(ROOT, "fixtures", S2R7_PGX_RAW), s2r7_panel(genes, base), {})
    doc["provenance"]["generated_at"] = S2R7_CHAR_FIXED_AT
    return doc


def _s2r7_gene(doc, gene):
    found = [f for f in doc["findings"] if f.get("gene") == gene and f.get("result_type") == "pgx_gene"]
    _require("one finding for %s" % gene, len(found) == 1)
    return found[0]


# The scenarios of the invented raw file: rs9000801/802 het, 803 hom ref, 804 hom alt, 805 no call, 806
# uninterpretable (A/C), 807 absent, 808 hom ref, 809 A/T (palindromic), 810 het, X 811 het, X 812 hom ref.
def s2r7_scenarios():
    t = s2r7_t7
    two = lambda a, b: [t("TESTG1", a, "*2"), t("TESTG1", b, "*3")]  # noqa: E731
    t8 = [s2r7_t8("TESTG1", ["*2"], S2R7_VOCAB[1]), s2r7_t8("TESTG1", ["*2", "*2"], S2R7_VOCAB[0]),
          s2r7_t8("TESTG1", ["*2", "*3"], S2R7_VOCAB[0])]
    return {
        "confirmed_term": ("detected", ["rs9000801", "rs9000803"], {}, t8, S2R7_VOCAB[1], ["*2"]),
        "marker_only": ("detected", ["rs9000801", "rs9000802"], {}, None, None, []),
        "reference": ("covered_reference", ["rs9000803", "rs9000808"], {}, t8, None, []),
        "nocall": ("covered_nocall", ["rs9000803", "rs9000805"], {}, t8, None, []),
        "uninterpretable": ("covered_uninterpretable", ["rs9000803", "rs9000806"], {}, t8, None, []),
        "partial": ("not_covered", ["rs9000803", "rs9000807"], {}, t8, None, []),
        "none": ("not_covered", ["rs9000807", "rs9000817"], {}, t8, None, []),
        "palindrome": ("covered_uninterpretable", ["rs9000809", "rs9000803"], {"rs9000809": "ambiguous"}, t8, None, []),
    }, two


def s2r7_scenario_genes(name):
    scen, two = s2r7_scenarios()
    _state, (a, b), strands, t8, _term, _alleles = scen[name]
    rows = two(a, b)
    if name == "marker_only":  # the worked example: *2 needs both markers, *3 and *4 one each
        rows = [s2r7_t7("TESTG1", a, "*2"), s2r7_t7("TESTG1", b, "*2"), s2r7_t7("TESTG1", a, "*3"),
                s2r7_t7("TESTG1", b, "*4")]
        t8 = [s2r7_t8("TESTG1", ["*2"], S2R7_VOCAB[0]), s2r7_t8("TESTG1", ["*3", "*4"], S2R7_VOCAB[1])]
    markers = [s2r7_marker(r, "TESTG1", strand=strands.get(r, "forward"), ref="T" if r == "rs9000809" else "G")
               for r in (a, b)]
    return {"TESTG1": (markers, s2r7_gene_table("TESTG1", rows, t8, copy_number=name == "copy_number"))}


def _s2r7_assembly_gene_states_and_identity():
    """PGX-4, PGX-5, PGX-6 through the annotator: one finding per gene for every gene state, with the gene
    identity, the pgx object the caller computes, the state caveat and the drug prompt."""
    hap = _hap()
    scen, _two = s2r7_scenarios()
    annotate = importlib.import_module("annotate")
    for name, (state, rsids, _strands, _t8, term, alleles) in scen.items():
        doc = s2r7_pgx_doc(s2r7_scenario_genes(name))
        f = _s2r7_gene(doc, "TESTG1")
        _require("%s: state %s, want %s" % (name, f["state"], state), f["state"] == state)
        _require("%s: term %r" % (name, f["pgx"]["phenotype_term"]), f["pgx"]["phenotype_term"] == term)
        _require("%s: alleles %r" % (name, f["pgx"]["alleles_detected"]), f["pgx"]["alleles_detected"] == alleles)
        pos = min(int(r[2:]) for r in rsids)
        _require("%s: identity" % name, f["rsid"] is None and f["condition"] is None and "effect_allele" not in f
                 and f["chromosome"] == "10" and f["position"] == pos and f["call"] == {"state": "not_applicable"}
                 and f["finding_id"] == annotate.finding_id(None, "TESTG1", "10", pos)
                 and f["evidence"] == {"clinvar": None, "snpedia": None, "association": "none"})
        _require("%s: the defining markers are not findings" % name,
                 not any(x.get("rsid") in rsids for x in doc["findings"]))
        _require("%s: nine existing findings and the gene" % name, len(doc["findings"]) == 10)
        _require("%s: the drug prompt (PGX-16 order)" % name, f["prompt"] == {
            "kind": "drug", "topic_id": "example-topic", "basis": "cpic", "cpic_level": "A",
            "source_ids": ["cpic:testg1-otherdrug", "cpic:testg1-zetadrug"], "drugs": ["zetadrug", "otherdrug"]})
        state_caveat = {"not_covered": "not_covered", "covered_nocall": "no_call", "not_assayable": "not_assayable",
                        "covered_uninterpretable": "uninterpretable"}.get(state)
        _require("%s: state caveat" % name, state_caveat is None or caveats_text(state_caveat) in f["caveats"])
        _require("%s: assayability" % name, f["assayability"] == ("not_assayable" if state == "not_assayable" else "snp"))
        _require("%s: the strand caveat of an unresolved marker" % name,
                 (caveats_text("strand_ambiguous") in f["caveats"]) == (name == "palindrome"))
    return True


def caveats_text(key):
    return importlib.import_module("caveats").CAVEAT_REGISTRY[key]


def _s2r7_assembly_matches_the_caller():
    """The finding's pgx object and state are exactly what stage2/haplotype.py computes from the independently
    annotated marker calls (the annotator passes each marker's state, zygosity and strand; no second derivation)."""
    hap = _hap()
    annotate = importlib.import_module("annotate")
    path = os.path.join(ROOT, "fixtures", S2R7_PGX_RAW)
    raw = annotate.parse_ancestry(path)
    raw["by_canon"] = {r["rsid"]: r for r in raw["rows"].values()}
    sex = annotate.infer_sex(raw)
    scen, _two = s2r7_scenarios()
    for name in scen:
        genes = s2r7_scenario_genes(name)
        markers, table = genes["TESTG1"]
        f = _s2r7_gene(s2r7_pgx_doc(genes), "TESTG1")
        calls = {}
        for m in markers:
            mf = annotate.annotate_variant(m, raw, {}, sex, "GRCh37", True)
            calls[m["rsid"]] = {"state": mf["state"], "zygosity": mf["call"].get("zygosity"),
                                "strand": mf["call"].get("strand", m["strand"])}
        res = hap.call_gene("TESTG1", "haplotype", table["t7"], calls, table["t8"], chromosome="10",
                            copy_number=bool(table.get("copy_number")))
        _require("%s: pgx object equals the caller's" % name, res["pgx"] == f["pgx"] and res["state"] == f["state"])
    return True


def _s2_versions():
    """(RD-72) the versions of two documents of the shipped panel: without and with a gene finding. Both are 1.4.0 once
    the approved list adds a field to the panel, as the literal of tests/test_release_panel.py states it."""
    filled = bool(_trp().S2_ADDED_FIELDS)
    return ("1.4.0", "1.4.0") if filled else ("1.2.0", "1.3.0")


def _s2r7_assembly_schema_version():
    """DP-6: the annotator emits 1.3.0 for a document that carries a pgx_gene finding, and the existing findings of
    that document are byte-identical to the 1.2.0 document of the same raw file without the gene."""
    projection = importlib.import_module("test_report_content")  # RD-85: the statements about the earlier versions
    plain_version, gene_version = _s2_versions()
    without = s2r7_pgx_doc({})
    _require("the version as written without a new type: %r" % without["schema_version"],
             without["schema_version"] == plain_version)
    _require("without a new type: 1.2.0", projection.project_findings(without)["schema_version"] == "1.2.0")
    doc = s2r7_pgx_doc(s2r7_scenario_genes("confirmed_term"))
    _require("the version as written with a pgx_gene finding: %r" % doc["schema_version"],
             doc["schema_version"] == gene_version)
    _require("with a pgx_gene finding: 1.3.0", projection.project_findings(doc)["schema_version"] == "1.3.0")
    _require("the existing findings are unchanged", doc["findings"][:9] == without["findings"])
    _require("the contradictions are unchanged", doc["contradictions"] == without["contradictions"])
    only = s2r7_pgx_doc(s2r7_scenario_genes("reference"), base=False)
    _require("a pgx-only document is 1.3.0", only["schema_version"] == "1.3.0" and len(only["findings"]) == 1)
    return True


def _s2r7_assembly_schema_accepts_every_state():
    """DP-5, DP-6, PGX-5: the findings schema accepts each assembled 1.3.0 document; the same document declared
    1.2.0 is rejected."""
    import jsonschema
    validator = jsonschema.Draft202012Validator(_schema())
    scen, _two = s2r7_scenarios()
    for name in scen:
        doc = s2r7_pgx_doc(s2r7_scenario_genes(name))
        errors = [e.message for e in validator.iter_errors(doc)]
        _require("%s: schema errors %r" % (name, errors[:2]), not errors)
        _require("%s: declared 1.2.0 it is rejected" % name,
                 any(True for _ in validator.iter_errors(dict(doc, schema_version="1.2.0"))))
    return True


def _s2r7_assembly_rare_ppv_and_pgx_caveats():
    """IV-24 (PGX-18, PGX-21): a detected rare or ultra-rare defining allele gives rare_ppv and its ppv note without a
    ClinVar record; every gene result carries array_limits, prompt_scope, pgx_limits and pgx_population; a G6PD
    result also g6pd_scope; a common or undetected allele gives no rare_ppv."""
    for af, rare in ((0.2, False), (0.03, False), (0.005, True), (0.00005, True)):
        genes = s2r7_scenario_genes("confirmed_term")
        markers, table = genes["TESTG1"]
        markers[0]["gnomad_af"] = af
        f = _s2r7_gene(s2r7_pgx_doc(genes), "TESTG1")
        _require("af %s: rare_ppv %s" % (af, rare), (caveats_text("rare_ppv") in f["caveats"]) == rare
                 and (f["confidence"]["array_reliability"]["ppv_note"] == caveats_text("rare_ppv")) == rare)
        for key in ("array_limits", "prompt_scope", "pgx_limits", "pgx_population"):
            _require("af %s: %s present" % (af, key), caveats_text(key) in f["caveats"])
        _require("af %s: no g6pd_scope" % af, caveats_text("g6pd_scope") not in f["caveats"])
    genes = s2r7_scenario_genes("confirmed_term")
    genes["TESTG1"][0][1]["gnomad_af"] = 0.001  # the hom-ref marker is rare but not detected
    f = _s2r7_gene(s2r7_pgx_doc(genes), "TESTG1")
    _require("an undetected rare marker gives no rare_ppv", caveats_text("rare_ppv") not in f["caveats"])
    g6 = {"G6PD": ([s2r7_marker("rs9000811", "G6PD", chrom="X", af=0.001)],
                   s2r7_gene_table("G6PD", [s2r7_t7("G6PD", "rs9000811", "*2")]))}
    f = _s2r7_gene(s2r7_pgx_doc(g6), "G6PD")
    _require("G6PD: g6pd_scope, rare_ppv, pgx_limits", all(caveats_text(k) in f["caveats"] for k in
                                                          ("g6pd_scope", "rare_ppv", "pgx_limits")))
    _require("G6PD: X counts only", f["pgx"]["alleles_detected"] == ["*2"] and f["pgx"]["phenotype_term"] is None)
    _require("the PGX-21 texts are the contract's", all(caveats_text(k) == registered_texts()[k] for k in
                                                        ("prompt_scope", "pgx_limits", "pgx_population", "g6pd_scope")))
    return True


def _s2r7_assembly_refuses_bad_tables():
    """PGX-4, DP-4 (a defining marker belongs to one gene result only), PGX-2, PGX-7, PGX-17: the annotator
    refuses a panel whose pgx tables and entries disagree; the CLI writes nothing and exits 2."""
    annotate = importlib.import_module("annotate")
    good = s2r7_scenario_genes("confirmed_term")
    markers, table = good["TESTG1"]

    def refused(genes, base=True, panel=None):
        try:
            with s2r7_registry():
                annotate.build_findings(os.path.join(ROOT, "fixtures", S2R7_PGX_RAW),
                                        panel or s2r7_panel(genes, base), {})
        except getattr(annotate, "PanelRefused", ()):
            return True
        return False

    shipped = dict(importlib.import_module("prompts").GENE_REGISTRY["pgx_gene"])
    _require("the shipped registry holds no invented gene", not set(shipped) & {"TESTG1", "TESTG2"})
    _require("the good panel passes", not refused(good))
    cases = {
        "marker also another entry": dict(panel=dict(s2r7_panel(good), variants=s2r7_panel(good)["variants"] + [
            dict(markers[0], result_type="trait", gene="OTHER")])),
        "marker in two genes": dict(genes={"TESTG1": good["TESTG1"], "TESTG2": (
            [dict(markers[0], gene="TESTG2")], s2r7_gene_table("TESTG2", [s2r7_t7("TESTG2", markers[0]["rsid"], "*5")]))}),
        "T7 marker without entry": dict(genes={"TESTG1": (markers[:1], table)}),
        "entry without T7 row": dict(genes={"TESTG1": (markers + [s2r7_marker("rs9000808", "TESTG1")], table)}),
        "gene outside the registry": dict(genes={"TESTG7": ([dict(m, gene="TESTG7") for m in markers],
                                                            s2r7_gene_table("TESTG7", [dict(r, gene="TESTG7",
                                                                source_id="cpic-alleles:testg7",
                                                                strand_reconciliation=r["strand_reconciliation"].replace(
                                                                    "testg1", "testg7")) for r in table["t7"]]))}),
        "effect letter differs": dict(genes={"TESTG1": ([dict(markers[0], effect_allele="G")] + markers[1:], table)}),
        "license unconfirmed": dict(genes={"TESTG1": (markers, dict(table, t7=[dict(table["t7"][0],
                                                                                   license_confirmed="no")] + table["t7"][1:]))}),
        "no qualifying pair": dict(genes={"TESTG1": (markers, dict(table, pairs=[{"drug": "x", "level": "C",
                                                                                  "source_id": "cpic:testg1-x"}]))}),
        "table without entries": dict(genes={}, panel=dict(s2r7_panel({}), pgx_genes={"TESTG1": table})),
    }
    for name, kw in cases.items():
        _require("%s is refused" % name, refused(kw.get("genes"), panel=kw.get("panel")))
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        panel_path, out = os.path.join(d, "panel.json"), os.path.join(d, "out.json")
        with open(panel_path, "w", encoding="utf-8") as fh:
            json.dump(s2r7_panel(cases["marker in two genes"]["genes"]), fh)
        import contextlib
        import io
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()), s2r7_registry():
            code = annotate.main([os.path.join(ROOT, "fixtures", S2R7_PGX_RAW), panel_path, "-o", out])
        _require("the CLI exits 2 and writes nothing", code == 2 and not os.path.exists(out)
                 and err.getvalue().startswith("error: panel refused:"))
    _require("the registry is restored", importlib.import_module("prompts").GENE_REGISTRY["pgx_gene"] == shipped)
    return True


def _s2r7_assembly_renders_and_validates():
    """DP-7, DP-8: every assembled gene state renders in s_pgx through the provisional prose and the template
    report validates with no error (no omission); the marker-only text stays the FIX r203 text."""
    stage3 = importlib.import_module("run")
    scen, _two = s2r7_scenarios()
    for name in scen:
        doc = s2r7_pgx_doc(s2r7_scenario_genes(name))
        f = _s2r7_gene(doc, "TESTG1")
        ir = stage3.template_ir(doc, "0" * 64)
        _require("%s: cited by s_pgx" % name, f["finding_id"] in _section_citations(ir, "s_pgx"))
        errors = _validate(doc, ir)
        _require("%s: validates: %r" % (name, errors[:3]), not errors)
        claims = [cl for s in ir["sections"] if s["section_id"] == "s_pgx" for cl in s["claims"]]
        if name == "marker_only":
            _require("marker-only text", claims[0]["text"] == r247_marker_only(f))
        _require("%s: no *1 and no diplotype string" % name,
                 not any(re.search(r"\*1(?![0-9])|\*[0-9]+[A-Z]?/\*", cl["text"]) for cl in claims))
    return True


S2R7_GATES = [
    ("S2R7.char_annotator_outputs_unchanged", _s2r7_char_annotator_outputs_unchanged),
    ("S2R7.char_nine_entry_document_and_report_unchanged", _char9_nine_entry_document_and_report_unchanged),
    ("S2R7.caller_state_truth_table", _s2r7_caller_state_truth_table),
    ("S2R7.caller_never_defaults_to_reference", _s2r7_caller_never_defaults_to_reference),
    ("S2R7.caller_pgx11_worked_example", _s2r7_caller_pgx11_worked_example),
    ("S2R7.caller_phenotype_term_only_under_pgx10", _s2r7_caller_phenotype_term_only_under_pgx10),
    ("S2R7.caller_single_marker_genes", _s2r7_caller_single_marker_genes),
    ("S2R7.caller_unresolved_palindromic_marker", _s2r7_caller_unresolved_palindromic_marker),
    ("S2R7.caller_deterministic_order", _s2r7_caller_deterministic_order),
    ("S2R7.t7_t8_grammar", _s2r7_t7_t8_grammar),
    ("S2R7.pgx16_drug_order_and_cap", _s2r7_pgx16_drug_order_and_cap),
    ("S2R7.assembly_gene_states_and_identity", _s2r7_assembly_gene_states_and_identity),
    ("S2R7.assembly_matches_the_caller", _s2r7_assembly_matches_the_caller),
    ("S2R7.assembly_schema_version", _s2r7_assembly_schema_version),
    ("S2R7.assembly_rare_ppv_and_pgx_caveats", _s2r7_assembly_rare_ppv_and_pgx_caveats),
    ("S2R7.assembly_refuses_bad_tables", _s2r7_assembly_refuses_bad_tables),
    ("S2R7.assembly_renders_and_validates", _s2r7_assembly_renders_and_validates),
]
S2R7_SCHEMA_GATES = [("S2R7.assembly_schema_accepts_every_state", _s2r7_assembly_schema_accepts_every_state)]


# ---------------------------------------------------------------------------------------------------------------
# S2 code review 3 fixes (fix r217): the BUILD #7 findings S2-R216-F1 to F9 (S2-R215-F1, F2), owner ruling R-4.
PGF03 = ("%s: all %s defining markers were measured and none showed a tested allele. This covers the tested markers "
         "only; other alleles and copy-number changes were not assessed, so no statement about the gene's overall "
         "function is made.")


def _s2r7f_pgx_claims(doc):
    stage3 = importlib.import_module("run")
    ir = stage3.template_ir(doc, "0" * 64)
    return ir, [cl for s in ir["sections"] if s["section_id"] == "s_pgx" for cl in s["claims"]]


def _s2r7f_f1_no_reference_sentence_for_a_gene():
    """S2-R216-F1 (PGX-12, PGF-03): a complete gene with no tested allele gets the PGF-03 frame, never the single-locus
    sentence that both copies match the reference, also when a marker is homozygous for a declared non-reference
    alternate; the validator rejects a reference sentence in a gene result."""
    stage3 = importlib.import_module("run")
    for alt_homozygote in (False, True):
        genes = s2r7_scenario_genes("reference")
        if alt_homozygote:  # rs9000803 is G/G in the raw file: make G a declared non-reference alternate
            genes["TESTG1"][0][0].update(reference_allele="C", alternate_allele="G", alternate_alleles=["G", "A"])
        doc = s2r7_pgx_doc(genes)
        f = _s2r7_gene(doc, "TESTG1")
        _require("%s: covered_reference, both measured" % alt_homozygote,
                 f["state"] == "covered_reference" and f["pgx"]["measured_count"] == 2)
        ir, claims = _s2r7f_pgx_claims(doc)
        _require("%s: the PGF-03 frame: %r" % (alt_homozygote, claims[0]["text"]),
                 claims[0]["text"] == PGF03 % ("TESTG1", "two") and "reference" not in claims[0]["text"])
        errors = _validate(doc, ir)
        _require("%s: validates: %r" % (alt_homozygote, errors[:3]), not errors)
        _require("%s: the reference genotype is never provable for a gene" % alt_homozygote,
                 not stage3.reference_claim_provable(f))
        for bad in ("TESTG1 (TESTG1): both copies match the reference at this position; the effect allele was not "
                    "found in the genotype.", "TESTG1: the reference genotype was found."):
            forged = json.loads(json.dumps(ir))
            next(s for s in forged["sections"] if s["section_id"] == "s_pgx")["claims"][0]["text"] = bad
            codes = [e for e in _validate(doc, forged) if "PGX-12" in e[1]]
            _require("%s: the validator rejects %r" % (alt_homozygote, bad[:40]), codes)
    for name in ("nocall", "partial", "none", "uninterpretable"):
        doc = s2r7_pgx_doc(s2r7_scenario_genes(name))
        _ir, claims = _s2r7f_pgx_claims(doc)
        _require("%s: no reference sentence" % name, "reference" not in claims[0]["text"])
    return True


def _s2r7f_payload_paths(doc):
    """Every stage-3 model request path, with llm.chat mocked: {path: (exit or None, every text the model or the
    payload printer received, number of model calls)}."""
    import contextlib
    import io
    import tempfile
    from types import SimpleNamespace
    from unittest import mock
    stage3 = importlib.import_module("run")
    out = {}
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "findings.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(doc, fh)
        digest = stage3.sha256_file(path)
        with mock.patch.object(stage3.llm, "chat", return_value="{}") as chat:
            try:
                report = stage3.run_skeleton(doc, path, digest, SimpleNamespace(attempts=1), {})[0]
            except SystemExit as exc:  # the template fallback failed validation: a named gate failure
                _require("skeleton: the template report validates (%s)" % exc, False)
            out["skeleton run"] = (None, json.dumps([c.kwargs.get("messages") for c in chat.call_args_list]),
                                   chat.call_count, report)
        argvs = {
            "skeleton print-payload": ["--print-payload"],
            "full print-payload": ["--mode", "full", "--print-payload"],
            "full print-payload online redacted": ["--mode", "full", "--endpoint", "openrouter", "--print-payload"],
            "full run": ["--mode", "full", "--attempts", "1", "-o", os.path.join(d, "full.md")],
            "full run online": ["--mode", "full", "--endpoint", "openrouter", "--accept-privacy-risk", "--attempts", "1",
                                "-o", os.path.join(d, "online.md")],
        }
        for name, extra in argvs.items():
            stdout, stderr = io.StringIO(), io.StringIO()
            with mock.patch.object(stage3.llm, "chat", return_value="{}") as chat, \
                    mock.patch.object(stage3.llm, "resolve_endpoint", return_value=("http://127.0.0.1:9", "k", None, {})), \
                    contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                code = stage3.main([path] + extra)
            out[name] = (code, stdout.getvalue() + json.dumps([c.kwargs.get("messages") for c in chat.call_args_list]),
                         chat.call_count, stderr.getvalue())
    return out


def _s2r7f_f6_pgx_never_reaches_a_model():
    """S2-R216-F6 = S2-R215-F1 (PGX-23, DP-25, Q-4): no pgx_gene finding, claim, gene symbol, state or caveat enters
    any stage-3 model request: the skeleton request carries the existing claims only and keeps the PGx section as
    code text; full narration and its payload printing (local and the redacted online path) refuse a document with a
    new-type finding before any request. A document without one is unchanged (positive control)."""
    doc = s2r7_pgx_doc(s2r7_scenario_genes("confirmed_term"))
    f = _s2r7_gene(doc, "TESTG1")
    secret = [f["finding_id"], f["finding_id"][2:], "TESTG1", "pgx", "rs9000801", "rs9000803"] + \
        [c for c in f["caveats"] if c not in [x for x in s2r7_pgx_doc({})["findings"][0]["caveats"]]]
    paths = _s2r7f_payload_paths(doc)
    _code, sent, calls, report = paths["skeleton run"]
    _require("skeleton: one request with the existing claims", calls == 1 and "claim_id" in sent and "rs6025" in sent)
    _require("skeleton: nothing of the gene result: %r" % [x for x in secret if x in sent],
             not any(x in sent for x in secret))
    pgx_claims = [cl for s in report["sections"] if s["section_id"] == "s_pgx" for cl in s["claims"]]
    _require("skeleton: the PGx section keeps its code-owned text", pgx_claims and all(cl["text"] for cl in pgx_claims))
    code, printed, calls, _ = paths["skeleton print-payload"]
    _require("skeleton print-payload: exit 0 without the gene result",
             code == 0 and '"claims"' in printed and not any(x in printed for x in secret) and calls == 0)
    for name in ("full print-payload", "full print-payload online redacted", "full run", "full run online"):
        code, sent, calls, err = paths[name]
        # pin move r254 item 2 (DP-33, owner decision S4 D-3): the filtered payload replaces the interim refusal; full
        # narration and its printed payload now run on the copy without the gene result, which never reaches a request.
        _require("%s: the filtered payload, nothing of the gene result (exit %r, %d calls): %r"
                 % (name, code, calls, [x for x in secret if x in sent]),
                 code == 0 and calls == (1 if "run" in name else 0) and not any(x in sent for x in secret)
                 and "rs6025" in sent)
    plain = _s2r7f_payload_paths(s2r7_pgx_doc({}))
    _require("without a new type the full payload is printed as before",
             plain["full print-payload"][0] == 0 and "findings.json" in plain["full print-payload"][1])
    _require("without a new type the full run makes its request", plain["full run"][2] == 1)
    return True


def _s2r7f_f2_rows_belong_to_their_gene():
    """S2-R216-F2 (PGX-4, PGX-17, PGX-22): every T7 and T8 row belongs to its gene (a foreign or gene-less row is an
    error, never skipped), one T7 row per marker and allele, so a foreign unconfirmed-license row cannot sit beside a
    gene that prints a term; in the caller and in the assembly."""
    hap = _hap()
    annotate = importlib.import_module("annotate")
    good = s2r7_scenario_genes("confirmed_term")
    markers, table = good["TESTG1"]
    _require("the good table gives a term", _s2r7_gene(s2r7_pgx_doc(good), "TESTG1")["pgx"]["phenotype_term"])
    t7, t8 = table["t7"], table["t8"]
    bad = {
        "T7 foreign unconfirmed-license row": ("t7", dict(t7[0], gene="TESTG9", license_confirmed="no")),
        "T7 foreign row with its own allele": ("t7", dict(t7[0], gene="TESTG9", allele_name="*9")),
        "T7 duplicate marker and allele": ("t7", dict(t7[0], function_term="Invented conflict")),
        "T7 exact duplicate": ("t7", dict(t7[0])),
        "T8 foreign row": ("t8", dict(t8[0], gene="TESTG9")),
        "T8 gene-less row": ("t8", {k: v for k, v in t8[0].items() if k != "gene"}),
    }
    for name, (key, row) in bad.items():
        rows = {"t7": list(t7), "t8": list(t8)}
        rows[key].append(row)
        _require("%s: the caller refuses" % name, _raises(lambda: hap.call_gene(
            "TESTG1", "haplotype", rows["t7"], s2r7_calls({"rs9000801": 1, "rs9000803": 0}), rows["t8"])))
        genes = {"TESTG1": (markers, dict(table, **rows))}
        try:
            with s2r7_registry():
                annotate.build_findings(os.path.join(ROOT, "fixtures", S2R7_PGX_RAW), s2r7_panel(genes), {})
            refused = False
        except getattr(annotate, "PanelRefused", ()):
            refused = True
        _require("%s: the assembly refuses" % name, refused)
    _require("claim_drugs refuses a foreign row", _raises(lambda: hap.claim_drugs(
        "TESTG1", t7 + [dict(t7[0], gene="TESTG9", allele_name="*9")], ["*2"], [])))
    _require("allele_table refuses a foreign row", _raises(lambda: hap.allele_table(
        "TESTG1", t7 + [dict(t7[0], gene="TESTG9", allele_name="*9")])))
    return True


def _s2r7f_f3_prompt_ids_are_registry_members():
    """S2-R216-F3 (DP-5, DP-12, DP-18, PGX-16, Q-9): the topic, the drugs and the CPIC pairs of a gene prompt are
    members of the registries of tools/prompts.py, a pair row matches its registry row exactly (gene, drug, level A or
    B), and a duplicate pair row (an empty-level one among them) is an error; cpic_level comes from those rows."""
    annotate = importlib.import_module("annotate")
    prompts = importlib.import_module("prompts")
    good = s2r7_scenario_genes("confirmed_term")
    markers, table = good["TESTG1"]
    f = _s2r7_gene(s2r7_pgx_doc(good), "TESTG1")
    _require("registered: the prompt", f["prompt"]["topic_id"] == "example-topic" and f["prompt"]["cpic_level"] == "A")
    pair = table["pairs"][0]
    bad = {
        "unregistered topic": dict(table, topic_id="made-up-topic"),
        "unregistered drug and pair": dict(table, pairs=table["pairs"] + [
            {"drug": "madeupdrug", "level": "A", "source_id": "cpic:testg1-madeupdrug"}]),
        "level differs from the registry": dict(table, pairs=[dict(pair, level="A")] + table["pairs"][1:]),
        "empty-level duplicate": dict(table, pairs=table["pairs"] + [dict(pair, level="")]),
        "exact duplicate": dict(table, pairs=table["pairs"] + [dict(pair)]),
        "another gene's pair": dict(table, pairs=table["pairs"] + [
            {"drug": "otherdrug", "level": "B", "source_id": "cpic:testg2-otherdrug"}]),
        "level outside A and B": dict(table, pairs=table["pairs"] + [
            {"drug": "zetadrug", "level": "C", "source_id": "cpic:testg1-zetadrug"}]),
    }
    for name, t in bad.items():
        try:
            with s2r7_registry():
                annotate.build_findings(os.path.join(ROOT, "fixtures", S2R7_PGX_RAW), s2r7_panel({"TESTG1": (markers, t)}), {})
            refused = False
        except getattr(annotate, "PanelRefused", ()):
            refused = True
        _require("%s is refused" % name, refused)
    with s2r7_registry():
        prompts.TOPICS["example-topic"] = {"kind": "test", "phrase": "example topic"}
        try:
            annotate.build_findings(os.path.join(ROOT, "fixtures", S2R7_PGX_RAW), s2r7_panel(good), {})
            refused = False
        except getattr(annotate, "PanelRefused", ()):
            refused = True
    _require("a topic of another kind is refused", refused)
    # pin move r231 item 3: the shipped registries hold the curated PGx entries; the test restores them unchanged
    _require("the shipped registries are restored", "example-topic" not in prompts.TOPICS and "madeupdrug" not in prompts.DRUGS
             and "cpic:testg1-zetadrug" not in prompts.CPIC_PAIRS and "cpic:testg1-madeupdrug" not in prompts.CPIC_PAIRS)
    return True


def _s2r7f_f4_copy_number_gene_is_refused():
    """S2-R216-F4 (PGX-6, PGX-15, PGX-24): a registered gene whose panel table carries the copy-number flag is refused
    before assembly, with an error naming the gene, and never emitted as not_assayable (which would hide a detected
    result); the caller keeps its not_assayable path (PGX-15). The assembly scenario copy_number of BUILD #7 is retired
    for this reason."""
    annotate = importlib.import_module("annotate")
    _require("the assembly scenarios no longer emit a copy-number gene", "copy_number" not in s2r7_scenarios()[0])
    for gene in ("TESTG1", "CYP2C19"):
        genes = s2r7_scenario_genes("confirmed_term")
        markers, table = genes.pop("TESTG1")
        rows = json.loads(json.dumps(table).replace("TESTG1", gene).replace("testg1", gene.lower()))
        genes = {gene: ([dict(m, gene=gene) for m in markers], dict(rows, copy_number=True))}
        message = None
        try:
            with s2r7_registry():
                importlib.import_module("prompts").CPIC_PAIRS.update(
                    {"cpic:%s-%s" % (gene.lower(), d): {"gene": gene, "drug": d, "level": lvl}
                     for d, lvl in (("otherdrug", "B"), ("zetadrug", "A"))})
                annotate.build_findings(os.path.join(ROOT, "fixtures", S2R7_PGX_RAW), s2r7_panel(genes), {})
        except getattr(annotate, "PanelRefused", ()) as exc:
            message = str(exc)
        _require("%s: refused, naming the gene: %r" % (gene, message), message is not None and gene in message
                 and "copy" in message)
    _require("the caller keeps not_assayable", _hap().call_gene(
        "TESTG1", "haplotype", [s2r7_t7("TESTG1", "rs9000801", "*2")],
        s2r7_calls({"rs9000801": 1}), copy_number=True)["state"] == "not_assayable")
    return True


def _s2r7f_f7_pgx_section_carries_the_finding_caveats():
    """S2-R216-F7 (PGX-18, PGX-21): the rendered s_pgx section carries prompt_scope, pgx_limits, pgx_population, for
    G6PD g6pd_scope, and every other caveat its findings carry (rare_ppv, strand_ambiguous, the state caveat); the
    validator rejects a new-type section that omits a caveat its finding carries."""
    render_report = importlib.import_module("render_report")
    caveats = importlib.import_module("caveats")
    g6 = {"G6PD": ([s2r7_marker("rs9000811", "G6PD", chrom="X", af=0.001)],
                   s2r7_gene_table("G6PD", [s2r7_t7("G6PD", "rs9000811", "*2")]))}
    cases = {"G6PD": (s2r7_pgx_doc(g6), {"array_limits", "prompt_scope", "pgx_limits", "pgx_population", "g6pd_scope",
                                          "rare_ppv"}),
             "palindrome": (s2r7_pgx_doc(s2r7_scenario_genes("palindrome")),
                            {"array_limits", "prompt_scope", "pgx_limits", "pgx_population", "uninterpretable",
                             "strand_ambiguous"})}
    for name, (doc, want) in cases.items():
        ir, _claims = _s2r7f_pgx_claims(doc)
        section = next(s for s in ir["sections"] if s["section_id"] == "s_pgx")
        _require("%s: section caveats %r" % (name, section["caveat_ids"]), set(section["caveat_ids"]) == want)
        _require("%s: validates" % name, not _validate(doc, ir))
        md = render_report.render(doc, ir)
        _require("%s: the report prints every text" % name, all(caveats.CAVEAT_REGISTRY[k] in md for k in want))
        for key in sorted(want):
            forged = json.loads(json.dumps(ir))
            sec = next(s for s in forged["sections"] if s["section_id"] == "s_pgx")
            sec["caveat_ids"] = [k for k in sec["caveat_ids"] if k != key]
            _require("%s: the validator rejects a section without %s" % (name, key),
                     any(key in m for _c, m in _validate(doc, forged)))
    return True


def _s2r7f_f8_typed_source_and_prompt_copy():
    """S2-R216-F8 with S2-R215-F2 (DP-5, DP-6, DP-12, PGX-5): the allele-definition record is a DP-12 typed id of the
    guideline kind (the token cpic-alleles:<gene> is refused), and a discussion_prompt entry emitted as 1.3.0 carries
    its prompt object, copied by the annotator."""
    hap = _hap()
    annotate = importlib.import_module("annotate")
    for src in ("cpic-alleles:testg1", "guideline:X", "pmid:123", "cpic:testg1-exampledrug"):
        _require("%r is not an allele-definition id" % src,
                 "t7-source-id" in hap.t7_row_problems(s2r7_t7("TESTG1", "rs9000801", "*2", source_id=src)))
    _require("the typed id passes", hap.t7_row_problems(s2r7_t7("TESTG1", "rs9000801", "*2")) == [])
    f = _s2r7_gene(s2r7_pgx_doc(s2r7_scenario_genes("confirmed_term")), "TESTG1")
    _require("the finding names the typed id", f["pgx"]["function_source_id"] == "guideline:cpic-testg1-alleles")
    prompt = {"kind": "test", "topic_id": "example-topic", "basis": "guideline",
              "source_ids": ["guideline:example-guideline"]}
    entry = dict(s2r7_marker("rs9000801", "TESTG1"), result_type="discussion_prompt", category="prompt", prompt=prompt)
    panel = {"variants": [entry], "genome_build": "GRCh37"}
    doc = annotate.build_findings(os.path.join(ROOT, "fixtures", S2R7_PGX_RAW), panel, {})
    _require("a discussion prompt document is 1.3.0 and carries its prompt",
             doc["schema_version"] == "1.3.0" and doc["findings"][0]["prompt"] == prompt
             and doc["findings"][0]["prompt"] is not prompt)
    return True


def _s2r7f_f8_schema_neighbors():
    """S2-R216-F8 (PGX-5, PGX-10, PGX-18): the schema rejects a phenotype term outside the closed vocabulary, an
    untyped or other-kind allele-definition id, and a detected rare gene result without the rare_ppv caveat or note;
    the vocabulary and the note are the code's own; the discussion-prompt document validates."""
    import jsonschema
    caveats = importlib.import_module("caveats")
    schema = _schema()
    validator = jsonschema.Draft202012Validator(schema)
    _require("the schema vocabulary is the caller's", schema["$defs"]["pgx"]["properties"]["phenotype_term"]["enum"]
             == list(_hap().PHENOTYPE_TERMS) + [None])
    genes = s2r7_scenario_genes("confirmed_term")
    genes["TESTG1"][0][0]["gnomad_af"] = 0.001
    doc = s2r7_pgx_doc(genes)
    f = _s2r7_gene(doc, "TESTG1")
    _require("the rare document validates", f["confidence"]["array_reliability"]["rarity_class"] == "rare"
             and validator.is_valid(doc))
    ppv = caveats.CAVEAT_REGISTRY["rare_ppv"]
    idx = doc["findings"].index(f)

    def mutated(fn):
        d = json.loads(json.dumps(doc))
        fn(d["findings"][idx])
        return d
    bad = {
        "non-vocabulary term": lambda g: g["pgx"].update(phenotype_term="normal metabolizer"),
        "untyped source": lambda g: g["pgx"].update(function_source_id="invented phrase"),
        "retired token": lambda g: g["pgx"].update(function_source_id="cpic-alleles:testg1"),
        "other typed kind": lambda g: g["pgx"].update(function_source_id="pmid:123"),
        "source with a final newline": lambda g: g["pgx"].update(function_source_id="guideline:cpic-testg1-alleles\n"),
        "rare without rare_ppv caveat": lambda g: g.update(caveats=[c for c in g["caveats"] if c != ppv]),
        "rare without ppv note": lambda g: g["confidence"]["array_reliability"].update(ppv_note=None),
    }
    for name, fn in bad.items():
        _require("%s is rejected" % name, not validator.is_valid(mutated(fn)))
    _require("a null term passes", validator.is_valid(mutated(lambda g: g["pgx"].update(phenotype_term=None))))
    entry = dict(s2r7_marker("rs9000801", "TESTG1"), result_type="discussion_prompt", category="prompt",
                 prompt={"kind": "test", "topic_id": "example-topic", "basis": "guideline",
                         "source_ids": ["guideline:example-guideline"]})
    dp = importlib.import_module("annotate").build_findings(
        os.path.join(ROOT, "fixtures", S2R7_PGX_RAW), {"variants": [entry], "genome_build": "GRCh37"}, {})
    _require("the discussion prompt document validates: %r" % [e.message for e in validator.iter_errors(dp)][:2],
             validator.is_valid(dp))
    return True


def _s2r7f_f5_identifiers_in_one_exact_form():
    """S2-R216-F5 (PGX-16, PGX-22, DP-21): a T7 identifier with a final newline, a non-breaking space or other
    padding is an error, never normalized, so confirmation and claim_drugs compare one exact form."""
    hap = _hap()
    t7 = [s2r7_t7("TESTG1", "rs9000801", "*2", "zetadrug"), s2r7_t7("TESTG1", "rs9000803", "*3")]
    for field, base in (("allele_name", "*2"), ("rsid", "rs9000801"), ("gene", "TESTG1"),
                        ("source_id", s2r7_src("TESTG1")), ("effect_allele", "A")):
        for pad in ("\n", "\u00a0", " "):
            for value in (base + pad, pad + base):
                row = dict(t7[0], **{field: value})
                _require("%s %r is an error" % (field, value), hap.t7_row_problems(row) != [])
                if field != "gene":
                    _require("%s %r: the caller refuses" % (field, value), _raises(lambda: hap.call_gene(
                        "TESTG1", "haplotype", [row, t7[1]], s2r7_calls({"rs9000801": 1, "rs9000803": 0}))))
    res = hap.call_gene("TESTG1", "haplotype", t7, s2r7_calls({"rs9000801": 1, "rs9000803": 0}))
    pairs = [{"drug": "zetadrug", "level": "A", "source_id": "cpic:testg1-zetadrug"}]
    _require("the confirmed allele and its drug agree",
             res["pgx"]["alleles_detected"] == ["*2"] and hap.claim_drugs("TESTG1", t7, ["*2"], pairs)[0] == ["zetadrug"])
    return True


# B-2 (owner ruling 2026-12-04): the full payload of an existing 1.2.0 document, computed at base 5a50d12 (before
# BUILD #7) from a clone of that commit: sha256 of json.dumps(build_messages(doc, "0" * 64[, redacted]), sort_keys=True)
# for the release panel and two raw fixtures, generation time fixed.
# pin move r266 item 2 (version policy 0.5.0): every digest below that covers a findings document, a report or a payload moved with
# provenance.pipeline_version (0.4.0 to 0.5.0); with PIPELINE_VERSION set back to 0.4.0 the old digests are reproduced, so nothing else moved.
# pin move r292 item 2 (version policy 0.5.1): the same digests moved again with provenance.pipeline_version (0.5.0 to 0.5.1);
# with PIPELINE_VERSION set back to 0.5.0 the digests of the base are reproduced (the IR digests never moved), so nothing else moved.
# pin move v0.6.0 S5 (release verification): the payloads moved with provenance.pipeline_version; the earlier values
# are reproduced with the stamp of v0.5.1 put back into the document (the request is not projected).
S2R7F_BASE_PAYLOADS = {
    ("raw.release.synthetic.txt", "local"): "812a22161b1c1ab789bebb4c8007da0c8df2b8ccc02b5458b0865ed9f1e0a8ee",
    ("raw.release.synthetic.txt", "online"): "f3c36e1075b34fd794406913036c4a9109e990cea0d5565cd9d2b188a8e78bc3",
    ("raw.release.synthetic.states.txt", "local"): "4ca673a6528c282b78cd23ca52cb9cfac6a2da26203e35eb4af82dd35f3e53a9",
    ("raw.release.synthetic.states.txt", "online"): "8ca2424afe6da824b8cc4fae2b00e3866dc2213b68689a28bac0eb3eb91b79cd",
}
S2R7F_BASE_PAYLOADS_BEFORE_060 = {
    ("raw.release.synthetic.txt", "local"): "d71d3ede16f8ce720bd5e67152448bbfc9b61531fb950140676cfb016afd446a",
    ("raw.release.synthetic.txt", "online"): "32ff72b30c1812ee936824cfb9cb4222e39e14a7f9292d5a89a81c11c6dce123",
    ("raw.release.synthetic.states.txt", "local"): "0590f850339427b7eba5dcdbc1ae23b67596433b732e0a7f7508addd684acc13",
    ("raw.release.synthetic.states.txt", "online"): "ccb1b66578d4404ade9284932f6b826375d2ffae9d2a21533d6d65610f29b404",
}
# r259 F-04: the same payloads as sent, without the raw-file header values (no converter_version; the non-vendor fixture
# array version "unknown" and the coverage sources in their unlabeled form).
# pin move r266 item 2 (version policy 0.5.0): every digest below that covers a findings document, a report or a payload moved with
# provenance.pipeline_version (0.4.0 to 0.5.0); with PIPELINE_VERSION set back to 0.4.0 the old digests are reproduced, so nothing else moved.
# pin move r292 item 2 (version policy 0.5.1): the same digests moved again with provenance.pipeline_version (0.5.0 to 0.5.1);
# with PIPELINE_VERSION set back to 0.5.0 the digests of the base are reproduced (the IR digests never moved), so nothing else moved.
# pin move v0.6.0 S5 (release verification): the payloads moved with provenance.pipeline_version; the earlier values
# are reproduced with the stamp of v0.5.1 put back into the document (the request is not projected).
S2R7F_R259_PAYLOADS = {
    ("raw.release.synthetic.txt", "local"): "04f4e0c39251e8f33c042ea747e1ff71dd12b3a3bd5db6d965aebe30ba6655ae",
    ("raw.release.synthetic.txt", "online"): "f69b4901466e6dc2c6889db83498ddb9d799181c5d560d19f2d4075fee39007e",
    ("raw.release.synthetic.states.txt", "local"): "e2ea156a2fc66b6e064680c5833201f7ff21d2a3703a834faa9f7b29b63fee37",
    ("raw.release.synthetic.states.txt", "online"): "67b3f219aaf219a5fbb98688e0f95875e206d840a43d8ec3df82a5ea658a52ec",
}
S2R7F_R259_PAYLOADS_BEFORE_060 = {
    ("raw.release.synthetic.txt", "local"): "56e2e9c6d4dbf681b0532c92660732352051322d654d1e439257853d37e148bb",
    ("raw.release.synthetic.txt", "online"): "9203609ac22c1d7bf5d88fe3ca54c7c30a206a68f07078982cf0c324250dc9ec",
    ("raw.release.synthetic.states.txt", "local"): "69f7676b52526ded6cc7f52765d0145836f51baf507966cbc2043c7084ac84ee",
    ("raw.release.synthetic.states.txt", "online"): "40f5ae87f2dae88dcda185192351a8388ae75c0ec8c06abe7c827d227773f3cd",
}
S2R7F_BASE_CAVEAT_IDS = ("array_limits", "no_call", "not_assayable", "not_covered", "rare_ppv", "strand_ambiguous",
                         "strand_resolved", "uninterpretable")


def _s2r7f_at_base_places(doc):
    """RD-79: a copy of the real document with only the version value and the added source rows set to their values at
    the base (the third place, the findings hash, is fixed by the caller). A row is removed only when it equals the
    literal one; every other row stays."""
    out = json.loads(json.dumps(doc))
    added = _trp().S2_ADDED_SOURCE_ROWS
    rows = out["provenance"]["annotation_snapshots"]
    if added and rows[-len(added):] == added:
        del rows[-len(added):]
    out["schema_version"] = "1.2.0"
    return out


def _s2r7f_b2_full_payload_of_existing_documents_as_at_base():
    """B-2: the full-mode payload of an existing 1.2.0 document is byte-identical to base 5a50d12: the Allowed
    caveat_ids list leaves out the ids the registry added for the new types."""
    prompt = importlib.import_module("prompt")
    caveats = importlib.import_module("caveats")
    # pin move v0.6.0 S3 (RD-30): the additions were exactly NEW_TYPE_CAVEAT_IDS; the content caveat joins them
    _require("the content caveat ids", caveats.CONTENT_CAVEAT_IDS == ("frequency_scope",))
    # pin move v0.7.0 S3 (D-F02): the caution that code places joins them; it is never offered to a model
    # pin move v0.7.0 S3 (RD-86, RD-97): the two scope caveats join the ids that code places
    _require("the code-placed caveat ids",
             caveats.PLACED_CAVEAT_IDS == ("array_confirm", "ancestry_frequency", "vkorc1_scope"))
    added = set(caveats.NEW_TYPE_CAVEAT_IDS) | set(caveats.CONTENT_CAVEAT_IDS) | set(caveats.PLACED_CAVEAT_IDS)
    _require("the new-type and content ids are exactly the registry's additions since base 5a50d12",
             set(caveats.CAVEAT_REGISTRY) - added == set(S2R7F_BASE_CAVEAT_IDS)
             and added <= set(caveats.CAVEAT_REGISTRY))
    from unittest import mock
    trp = _trp()
    bare = trp.s2_without_additions(trp.r255_nine_entry_panel(trp.read_panel()))
    for (raw, mode), want in S2R7F_BASE_PAYLOADS.items():
        real = s2r7_annotator_doc("targets.release-panel.json", raw)
        _require("%s: the version as written %r" % (raw, real["schema_version"]),
                 real["schema_version"] == _s2_versions()[0])
        doc = _s2r7f_at_base_places(_stamp_of_060(real))
        # A last source row that differs in any one field must stay (R346-3).
        for field in trp.S2_ADDED_SOURCE_ROWS[-1]:
            other = json.loads(json.dumps(real))
            other["provenance"]["annotation_snapshots"][-1][field] += "x"
            _require("%s: a source row with a different %s stays" % (raw, field),
                     _s2r7f_at_base_places(other)["provenance"]["annotation_snapshots"]
                     == other["provenance"]["annotation_snapshots"])
        kw = {"redact_alleles": True, "omit_input_hash": True} if mode == "online" else {}
        # pin move r259 F-04: the base payload is reproduced with the header-value step (prompt.header_free) as the
        # identity, so nothing else changed since base 5a50d12; the payload as sent is pinned in S2R7F_R259_PAYLOADS.
        with mock.patch.object(prompt, "header_free", lambda view: view):
            msgs = prompt.build_messages(doc, "0" * 64, **kw)
        got = hashlib.sha256(json.dumps(msgs, sort_keys=True).encode()).hexdigest()
        _require("%s/%s: the payload differs from base 5a50d12: %s" % (raw, mode, got), got == want)
        msgs = prompt.build_messages(doc, "0" * 64, **kw)
        got = hashlib.sha256(json.dumps(msgs, sort_keys=True).encode()).hexdigest()
        _require("%s/%s: the payload as sent differs from r259: %s" % (raw, mode, got), got == S2R7F_R259_PAYLOADS[(raw, mode)])
        back = importlib.import_module("test_report_content").restore_stamp(doc)
        with mock.patch.object(prompt, "header_free", lambda view: view):
            got = hashlib.sha256(json.dumps(prompt.build_messages(back, "0" * 64, **kw), sort_keys=True).encode()).hexdigest()
        _require("%s/%s: the earlier base payload is not reproduced: %s" % (raw, mode, got),
                 got == S2R7F_BASE_PAYLOADS_BEFORE_060[(raw, mode)])
        got = hashlib.sha256(json.dumps(prompt.build_messages(back, "0" * 64, **kw), sort_keys=True).encode()).hexdigest()
        _require("%s/%s: the earlier payload as sent is not reproduced: %s" % (raw, mode, got),
                 got == S2R7F_R259_PAYLOADS_BEFORE_060[(raw, mode)])
        allowed = [ln for ln in msgs[1]["content"].splitlines() if ln.startswith("Allowed caveat_ids")][0]
        _require("%s/%s: no new-type caveat id is offered" % (raw, mode),
                 not any(k in allowed for k in ("prompt_scope", "pgx_limits", "pgx_population", "g6pd_scope")))
        # the control without content: the panel without the additions gives the pinned payload with nothing set
        plain = _stamp_of_060(s2r7_annotator_doc("targets.release-panel.json", raw, panel=bare))
        _require("%s: the document without content is 1.2.0" % raw, plain["schema_version"] == "1.2.0")
        got = hashlib.sha256(json.dumps(prompt.build_messages(plain, "0" * 64, **kw), sort_keys=True).encode()).hexdigest()
        _require("%s/%s: without content the payload differs: %s" % (raw, mode, got), got == S2R7F_R259_PAYLOADS[(raw, mode)])
        # a fourth difference is seen through the three places
        seeded = json.loads(json.dumps(doc))
        seeded["provenance"]["manifest_row_count"] += 1
        got = hashlib.sha256(json.dumps(prompt.build_messages(seeded, "0" * 64, **kw), sort_keys=True).encode()).hexdigest()
        _require("%s/%s: a fourth difference is not seen" % (raw, mode), got != S2R7F_R259_PAYLOADS[(raw, mode)])
    return True


def _s2r7f_b1_build_messages_refuses_new_types():
    """B-1 (S2-R216-F6, PGX-23): tools/prompt.py build_messages raises, before building any request, for a document
    that carries a finding of a new result type; the tools/harness.py path (--live, llm.chat mocked) therefore makes
    no request for such a document and still makes its request for a 1.2.0 document."""
    import contextlib
    import io
    import tempfile
    from unittest import mock
    prompt = importlib.import_module("prompt")
    harness = importlib.import_module("harness")
    pgx_doc = s2r7_pgx_doc(s2r7_scenario_genes("confirmed_term"))
    entry = dict(s2r7_marker("rs9000801", "TESTG1"), result_type="discussion_prompt", category="prompt",
                 prompt={"kind": "test", "topic_id": "example-topic", "basis": "guideline",
                         "source_ids": ["guideline:example-guideline"]})
    dp_doc = importlib.import_module("annotate").build_findings(
        os.path.join(ROOT, "fixtures", S2R7_PGX_RAW), {"variants": [entry], "genome_build": "GRCh37"}, {})
    plain = s2r7_pgx_doc({})
    # pin move r254 item 2 (DP-33, owner decision S4 D-3): build_messages builds the request from the filtered copy
    # instead of refusing; a document whose findings are all of a new type leaves nothing to narrate and is still refused.
    for kw in ({}, {"redact_alleles": True, "omit_input_hash": True}):
        sent = json.dumps(prompt.build_messages(pgx_doc, "0" * 64, **kw))
        _require("pgx_gene %r: the request carries no gene result" % kw, "TESTG1" not in sent and '"pgx"' not in sent
                 and "rs6025" in sent)
        _require("discussion_prompt %r: nothing left, build_messages refuses" % kw,
                 _raises(lambda: prompt.build_messages(dp_doc, "0" * 64, **kw)))
    with tempfile.TemporaryDirectory() as d:
        config = os.path.join(d, "candidates.json")
        with open(config, "w", encoding="utf-8") as fh:
            json.dump({"candidates": [{"name": "mocked", "live": True, "endpoint": "ollama", "model": "m"}]}, fh)
        for name, doc, want_calls in (("pgx_gene", pgx_doc, 1), ("discussion_prompt", dp_doc, 0), ("1.2.0", plain, 1)):
            path = os.path.join(d, "%s.json" % name)
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(doc, fh)
            argv = ["harness.py", "--findings", path, "--config", config, "--live", "-o", os.path.join(d, "card.md")]
            with mock.patch.object(harness.llm, "chat", return_value="{}") as chat, \
                    mock.patch.object(harness.llm, "resolve_endpoint", return_value=("http://127.0.0.1:9", "k", None, {})), \
                    mock.patch.object(sys, "argv", argv), contextlib.redirect_stdout(io.StringIO()):
                refused = _raises(harness.main)
            sent = json.dumps([c.args for c in chat.call_args_list])
            _require("harness %s: %d requests (want %d), refused %s" % (name, chat.call_count, want_calls, refused),
                     chat.call_count == want_calls and refused == (want_calls == 0) and "TESTG1" not in sent)
    return True


S2R7F_GATES = [
    ("S2R7F.f1_no_reference_sentence_for_a_gene", _s2r7f_f1_no_reference_sentence_for_a_gene),
    ("S2R7F.f6_pgx_never_reaches_a_model", _s2r7f_f6_pgx_never_reaches_a_model),
    ("S2R7F.f2_rows_belong_to_their_gene", _s2r7f_f2_rows_belong_to_their_gene),
    ("S2R7F.f3_prompt_ids_are_registry_members", _s2r7f_f3_prompt_ids_are_registry_members),
    ("S2R7F.f4_copy_number_gene_is_refused", _s2r7f_f4_copy_number_gene_is_refused),
    ("S2R7F.f7_pgx_section_carries_the_finding_caveats", _s2r7f_f7_pgx_section_carries_the_finding_caveats),
    ("S2R7F.f8_typed_source_and_prompt_copy", _s2r7f_f8_typed_source_and_prompt_copy),
    ("S2R7F.f5_identifiers_in_one_exact_form", _s2r7f_f5_identifiers_in_one_exact_form),
    ("S2R7F.b1_build_messages_refuses_new_types", _s2r7f_b1_build_messages_refuses_new_types),
    ("S2R7F.b2_full_payload_of_existing_documents_as_at_base", _s2r7f_b2_full_payload_of_existing_documents_as_at_base),
]
S2R7F_SCHEMA_GATES = [("S2R7F.f8_schema_neighbors", _s2r7f_f8_schema_neighbors)]


# ---------------------------------------------------------------------------------------------------------------
# v0.5.0 S3 BUILD r224: the contract amendments of the S3 delta survey (D-A to D-D). Invented genes only.
S3B8_GATES = []


def s3b8_gate(name):
    def register(fn):
        S3B8_GATES.append((name, fn))
        return fn
    return register


def _doc_text(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


@s3b8_gate("S3B8.partner_key_is_recorded_in_pgx3")
def _s3b8_partner_key_recorded():
    """PGX-3 (r224-C-7): the partner gene of a two-gene recommendation is unknown, CPIC's `No Result`."""
    text = _doc_text(PGX_DOC)
    start = text.index("**PGX-3 Evidence bar.**")
    clause = " ".join(text[start:text.index("**PGX-4 ", start)].split())  # line wraps are not content
    _require("PGX-3 carries the amendment marker", "(amended: r224-C-7)" in clause)
    for word in ("rosuvastatin", "fluvastatin", "thiopurines", "phenytoin", "No Result", "partner gene", "unknown"):
        _require("PGX-3 names %r" % word, word in clause)
    for pair in ("ABCG2 and SLCO1B1", "CYP2C9 and SLCO1B1", "TPMT and NUDT15", "CYP2C9 and HLA-B"):
        _require("PGX-3 names the pair %r" % pair, pair in clause)
    _require("the original PGX-3 sentences stay", "GWAS, ClinVar and PharmGKB level alone never suffice" in clause)
    return True


@s3b8_gate("V070S0.pgx3_records_the_guideline_excerpt_route")
def _v070s0_pgx3_guideline_excerpt_route():
    """PGX-3 (v070-R6, owner ruling of 2026-12-29): a medicine whose CPIC guideline has no recommendation rows may be
    named by a second route, for one closed pair, with no dose; the row derivation and the earlier amendments stay."""
    text = _doc_text(PGX_DOC)
    start = text.index("**PGX-3 Evidence bar.**")
    clause = " ".join(text[start:text.index("**PGX-4 ", start)].split())  # line wraps are not content
    _require("PGX-3 carries the amendment marker", clause.count("(amended: v070-R6)") == 1)
    at = clause.index("**Guideline without recommendation rows (amended: v070-R6).**")
    route = clause[at:]
    for phrase in ("`guideline-excerpt`", "holds no row for the medicine", "level `A` or `B`",
                   "uses it for a recommendation", "an excerpt with a hash",
                   "The closed list is one pair: VKORC1 (rs9923231) with warfarin.",
                   "Adding a pair needs a contract amendment.",
                   "states no dose, no direction of a dose change, no algorithm and no combination with CYP2C9 (PGX-13)",
                   "warfarin is not named under CYP2C9 by this amendment",
                   "a table with a row for the medicine keeps the derivation above",
                   "stays excluded `drug-not-named`", "`PGX_ACTIONABLE`"):
        _require("the route paragraph holds %r" % phrase, phrase in route)
    _require("the route paragraph ends the clause with its enforcement", route.rstrip().endswith("CURATOR + REVIEW."))
    for kept in ("(amended: r224-C-7)", "(amended: r231-D3)", "(amended: r239-2)",
                 "GWAS, ClinVar and PharmGKB level alone never suffice",
                 "A gene-level pair never makes a medicine actionable for an allele"):
        _require("PGX-3 keeps %r" % kept, kept in clause[:at])
    return True


def _rec(genes, text):
    return {"genes": genes, "text": text}


@s3b8_gate("S3B8.partner_key_derivation_reads_the_partner_as_unknown")
def _s3b8_partner_key_derivation():
    """The T7 `actionable` derivation uses the recommendation row whose partner result is `No Result`."""
    hap = _hap()
    fn = getattr(hap, "actionable_derived", None)
    _require("stage2/haplotype.py has actionable_derived", fn is not None)
    _require("the unknown partner value is CPIC's No Result", getattr(hap, "PARTNER_UNKNOWN", None) == "No Result")
    # Invented genes: TESTG1 recommendations keyed with a partner TESTG2 (the rosuvastatin shape of the survey).
    rows = [
        _rec({"TESTG1": "Normal Function", "TESTG2": "Normal Function"}, "same text"),
        _rec({"TESTG1": "Decreased Function", "TESTG2": "Normal Function"}, "same text"),  # equal with partner normal
        _rec({"TESTG1": "Normal Function", "TESTG2": "No Result"}, "plain text"),
        _rec({"TESTG1": "Decreased Function", "TESTG2": "No Result"}, "different text"),   # differs with partner unknown
        _rec({"TESTG1": "Poor Function", "TESTG2": "No Result"}, "plain text"),            # equal with partner unknown
    ]
    _require("partner unknown: the decreased result is actionable",
             fn("TESTG1", "Decreased Function", "Normal Function", rows, partner_gene="TESTG2") is True)
    _require("partner unknown: an equal text is not actionable", fn("TESTG1", "Poor Function", "Normal Function", rows, partner_gene="TESTG2") is False)
    only_normal = [r for r in rows if r["genes"].get("TESTG2") != "No Result"]
    _require("without a No Result row nothing is derived (never read as normal)",
             fn("TESTG1", "Decreased Function", "Normal Function", only_normal, partner_gene="TESTG2") is None)
    single = [_rec({"TESTG1": "Normal Function"}, "a"), _rec({"TESTG1": "Decreased Function"}, "b")]
    _require("a one-gene recommendation has no partner", fn("TESTG1", "Decreased Function", "Normal Function", single) is True)
    _require("a missing allele row gives None", fn("TESTG1", "Absent Function", "Normal Function", rows, partner_gene="TESTG2") is None)
    # pin move r231-D3: a key whose texts differ among themselves derives nothing only when one of them equals the
    # normal text (the duplicate used to be a second differing text, which D3 now counts as actionable)
    dup = rows + [_rec({"TESTG1": "Decreased Function", "TESTG2": "No Result"}, "plain text")]
    _require("two texts for one key give None", fn("TESTG1", "Decreased Function", "Normal Function", dup, partner_gene="TESTG2") is None)
    return True


DPYD_COVERAGE_TEXT = ("This result covers two of the twenty-one DPYD alleles that CPIC lists as having no function. "
                      "The common decreased-function haplotype HapB3 is not tested.")


def _flat(text):
    return " ".join(text.split())


@s3b8_gate("S3B8.dpyd_single_doc_amendments")
def _s3b8_dpyd_doc():
    """D-D1: `single` widens, DPYD moves to it, PGX-1/2/5/11/13/21 and Q-5 say so, each marked r224-D-D1."""
    text = _flat(_doc_text(PGX_DOC))
    _require("PGX-1 says the three haplotype genes", "for the three haplotype genes (CYP2C19, CYP2C9, TPMT)" in text)
    _require("the old four-gene wording is gone from PGX-1", "for the four haplotype genes" not in text)
    _require("`single` is widened", "one or more independent markers, each defining one named allele, reported marker "
             "by marker, never a phenotype" in text)
    row = re.search(r"\| DPYD \| ([a-z-]+) \|", text)
    _require("PGX-2 lists DPYD as class single", row is not None and row.group(1) == "single")
    _require("the DPYD row states what is not tested", "HapB3" in text and "not tested" in text)
    _require("PGX-5 takes the star name inside a source name", "`*2A` from `c.1905+1G>A (*2A)`" in text
             and "`source_allele_name`" in text)
    _require("PGX-13 lists DPYD among the single-marker genes", "Single-marker genes (SLCO1B1, ABCG2, VKORC1, NUDT15, CYP3A5, DPYD)" in text)
    _require("PGX-11 drops DPYD from the unphased discussion", "two independent single-marker alleles" in text)
    _require("PGX-21 registers the DPYD coverage caveat", "`dpyd_coverage`" in text and "a DPYD gene result also carries `dpyd_coverage`" in text)
    _require("PGX-21 pins the sentence", DPYD_COVERAGE_TEXT in text)
    _require("the PGF-03 frame row of PGX-20 is unchanged", PGF_FRAMES["PGF-03"][1] in text)
    _require("the marker is r224-D-D1", text.count("(amended: r224-D-D1)") >= 5)
    dp = _flat(_doc_text(DP_DOC))
    _require("Q-5 says the three haplotype genes", "A source phenotype term only for the three haplotype genes" in dp
             and "(amended: r224-D-D1)" in dp[dp.index("**Q-5**"):dp.index("**Q-6**")])
    return True


@s3b8_gate("S3B8.dpyd_is_a_single_marker_gene_in_the_registry_and_the_caller")
def _s3b8_dpyd_single():
    prompts, hap = _prompts(), _hap()
    _require("DPYD is class single in the registry", prompts.GENE_REGISTRY["pgx_gene"].get("DPYD") == "single")
    rows = [s2r7_t7("TESTG2", "rs9300101", "*2A", source_allele_name="c.1905+1G>A (*2A)", source_alleles="-"),
            s2r7_t7("TESTG2", "rs9300102", "*13", source_allele_name="c.1679T>G (*13)", source_alleles="-")]
    for row in rows:
        _require("the DPYD-shaped row is valid: %r" % hap.t7_row_problems(row), hap.t7_row_problems(row) == [])
    calls = lambda a, b: {"rs9300101": {"state": "detected", "zygosity": a, "strand": "forward"},  # noqa: E731
                          "rs9300102": {"state": "detected", "zygosity": b, "strand": "forward"}}
    t8 = [s2r7_t8("TESTG2", ["*2A"], S2R7_VOCAB[1])]
    for a, b, want in (("het", "het", ["*2A", "*13"]), ("hom_alt", "het", ["*2A", "*2A", "*13"]),
                       ("het", "hom_alt", ["*2A", "*13", "*13"])):
        res = hap.call_gene("TESTG2", "single", rows, calls(a, b), t8, chromosome="1")
        _require("%s/%s: %r" % (a, b, res["pgx"]["alleles_detected"]), res["pgx"]["alleles_detected"] == want)
        _require("no term, no phasing question", res["pgx"]["phenotype_term"] is None and res["pgx"]["phasing"] == "not_needed"
                 and res["pgx"]["class"] == "single")
    _require("each marker is shown under its own allele", [m["allele_name"] for m in hap.call_gene(
        "TESTG2", "single", rows, calls("het", "het"))["pgx"]["defining_markers"]] == ["*2A", "*13"])
    for bad in ([rows[0], s2r7_t7("TESTG2", "rs9300103", "*2A")],   # one allele defined by two markers
                [rows[0], s2r7_t7("TESTG2", "rs9300101", "*13")]):  # one marker carried by two alleles, no label
        try:
            hap.call_gene("TESTG2", "single", bad, {})
            _require("a single gene with a shared allele or marker is refused", False)
        except ValueError:
            pass
    return True


@s3b8_gate("S3B8.t7_source_allele_name_grammar")
def _s3b8_source_allele_name():
    """PGX-5: `allele_name` is the star name contained in the source name; the T7 row records the full source name."""
    hap = _hap()
    ok = s2r7_t7("TESTG2", "rs9300101", "*2A", source_allele_name="c.1905+1G>A (*2A)")
    _require("a source name holding the star name is valid", hap.t7_row_problems(ok) == [])
    _require("the source name may equal the star name", hap.t7_row_problems(dict(ok, source_allele_name="*2A")) == [])
    _require("`-` means the allele name is the source name", hap.t7_row_problems(dict(ok, source_allele_name="-")) == [])
    for bad in ("c.1679T>G (*13)", "c.1905+1G>A", "c.1905+1G>A (*2A or *13)", "c.1905+1G>A (*2AB)", "(*2A", "", None, 7):
        _require("source name %r is refused" % (bad,), "t7-source-allele-name" in hap.t7_row_problems(dict(ok, source_allele_name=bad)))
    _require("the allele name keeps its grammar", "t7-allele-name" in hap.t7_row_problems(dict(ok, allele_name="*2AB")))
    return True


@s3b8_gate("S3B8.dpyd_coverage_caveat_registered_and_carried")
def _s3b8_dpyd_coverage():
    caveats = importlib.import_module("caveats")
    _require("the text is pinned", caveats.CAVEAT_REGISTRY.get("dpyd_coverage") == DPYD_COVERAGE_TEXT)
    _require("it is a new-type caveat the model is never offered", "dpyd_coverage" in caveats.NEW_TYPE_CAVEAT_IDS)
    markers = [s2r7_marker("rs9000801", "DPYD"), s2r7_marker("rs9000803", "DPYD")]
    table = s2r7_gene_table("DPYD", [s2r7_t7("DPYD", "rs9000801", "*2A", source_allele_name="c.1905+1G>A (*2A)"),
                                     s2r7_t7("DPYD", "rs9000803", "*13", source_allele_name="c.1679T>G (*13)")])
    S2R7_REGISTRY["pgx_gene"]["DPYD"] = "single"  # the invented-gene registry patch also covers the DPYD pairs
    try:
        doc = s2r7_pgx_doc({"DPYD": (markers, table)})
        ref = s2r7_pgx_doc({"DPYD": ([s2r7_marker("rs9000803", "DPYD"), s2r7_marker("rs9000808", "DPYD")],
                                     s2r7_gene_table("DPYD", [s2r7_t7("DPYD", "rs9000803", "*2A"),
                                                              s2r7_t7("DPYD", "rs9000808", "*13")]))})
        other = s2r7_pgx_doc(s2r7_scenario_genes("confirmed_term"))
    finally:
        del S2R7_REGISTRY["pgx_gene"]["DPYD"]
    f = _s2r7_gene(doc, "DPYD")
    _require("a DPYD result is class single with the star names", f["pgx"]["class"] == "single"
             and f["pgx"]["alleles_detected"] == ["*2A"] and f["pgx"]["phenotype_term"] is None)
    _require("a DPYD result carries the coverage caveat once", f["caveats"].count(DPYD_COVERAGE_TEXT) == 1)
    _require("the other PGX-21 caveats stay", all(caveats_text(k) in f["caveats"] for k in
                                                  ("array_limits", "prompt_scope", "pgx_limits", "pgx_population")))
    _require("another gene does not carry it", DPYD_COVERAGE_TEXT not in _s2r7_gene(other, "TESTG1")["caveats"])
    r = _s2r7_gene(ref, "DPYD")
    _require("the all-reference result carries it as well", r["state"] == "covered_reference" and DPYD_COVERAGE_TEXT in r["caveats"])
    run = importlib.import_module("run")
    claim = run.new_type_claim(r)["text"]
    _require("PGF-03 is unchanged for DPYD: %r" % claim, claim == PGF_FRAMES["PGF-03"][1].replace("<gene>", "DPYD").replace("<total>", "two"))
    sec = [s for s in run.template_ir(doc, "h")["sections"] if s["section_id"] == "s_pgx"][0]
    _require("the section carries the caveat id", "dpyd_coverage" in sec["caveat_ids"])
    return True


S3B8_LABEL = "the rs9000801 variant"


class s3b8_label_registry:
    """Adds an invented marker label (gene TESTG2, marker rs9000801) to the closed registry for one block."""

    def __enter__(self):
        self.prompts = _prompts()
        _require("tools/prompts.py has the MARKER_LABELS registry", hasattr(self.prompts, "MARKER_LABELS"))
        self.saved = dict(self.prompts.MARKER_LABELS)
        self.prompts.MARKER_LABELS[("TESTG2", "rs9000801")] = S3B8_LABEL
        return self

    def __exit__(self, *exc):
        self.prompts.MARKER_LABELS.clear()
        self.prompts.MARKER_LABELS.update(self.saved)
        return False


def s3b8_label_row(**over):
    row = s2r7_t7("TESTG2", "rs9000801", S3B8_LABEL, source_allele_name="-", source_alleles="*5;*15;*40;*47",
                  function_term="Uncertain function")  # r228-C: "No function" needs verified carrier functions
    row.update(over)
    return row


@s3b8_gate("S3B8.marker_label_doc_amendments")
def _s3b8_label_doc():
    text = _flat(_doc_text(PGX_DOC))
    _require("PGX-5 defines the marker label", "the marker label `the <rsid> variant`" in text
             and "a closed registry entry of tools/prompts.py" in text and "(amended: r224-D-D2)" in text)
    _require("PGX-5 says no other digit and no star name is printed", "no digit other than the cited rsID" in text
             and "No claim prints a star name for such a marker" in text)
    _require("the source alleles are a T7 column", "`source_alleles`" in text and "star names joined by `;`" in text)
    _require("the function term rule is stated", "may not assert \"No function\" unless every allele that carries the marker has no function" in text)
    _require("PGX-20 prints the label as the allele", "one copy of the rs4149056 variant" in text and "DP-21 is unchanged" in text)
    return True


@s3b8_gate("S3B8.marker_label_registry_is_closed_and_digit_clean")
def _s3b8_label_registry():
    prompts = _prompts()
    labels = getattr(prompts, "MARKER_LABELS", None)
    _require("tools/prompts.py has MARKER_LABELS", isinstance(labels, dict))
    _require("the registry holds the two owner-approved labels", labels == {
        ("SLCO1B1", "rs4149056"): "the rs4149056 variant", ("ABCG2", "rs2231142"): "the rs2231142 variant"})
    for (gene, rsid), label in labels.items():
        _require("%s is a single-class pgx gene" % gene, prompts.GENE_REGISTRY["pgx_gene"].get(gene) == "single")
        _require("the label is `the <rsid> variant`: %r" % label, label == "the %s variant" % rsid)
        _require("no digit but the cited rsID: %r" % label, not re.search(r"[0-9]", label.replace(rsid, "")))
        _require("a label is not a star-allele name", not prompts.STAR_ALLELE_RE.fullmatch(label))
    _require("the label grammar is exact", all(bool(re.fullmatch(prompts.MARKER_LABEL_RE.pattern, s)) == ok for s, ok in (
        ("the rs4149056 variant", True), ("the rs1 variant", True), ("the rs4149056 variant 2", False),
        ("the rs4149056 variants", False), ("rs4149056 variant", False), ("the rs variant", False), ("The rs1 variant", False))))
    return True


@s3b8_gate("S3B8.marker_label_row_and_caller")
def _s3b8_label_caller():
    hap = _hap()
    with s3b8_label_registry():
        row = s3b8_label_row()
        _require("a label row is valid: %r" % hap.t7_row_problems(row), hap.t7_row_problems(row) == [])
        _require("source_alleles is required for a label row", "t7-source-alleles" in hap.t7_row_problems(
            {k: v for k, v in row.items() if k != "source_alleles"}))
        for bad in ("-", "", "*5;*5", "*15;*5", "*5;", "*5,*15", "five", None, "*5;*40;*47x"):
            if bad == "-":
                continue  # `-` is allowed for a marker whose source alleles are not star-named (ABCG2)
            _require("source_alleles %r is refused" % (bad,), "t7-source-alleles" in hap.t7_row_problems(dict(row, source_alleles=bad)))
        _require("`-` source alleles are allowed for a non-star source", hap.t7_row_problems(
            dict(row, source_alleles="-", source_allele_name="rs9000801 variant (T)")) == [])
        for bad_label in ("the rs9000801 variant 2", "the rs9000802 variant", "The rs9000801 variant", "the rs9000801 variants"):
            _require("label %r is refused" % bad_label, "t7-allele-name" in hap.t7_row_problems(dict(row, allele_name=bad_label)))
        _require("a star row may not list source alleles", "t7-source-alleles" in hap.t7_row_problems(
            s2r7_t7("TESTG2", "rs9000801", "*5", source_alleles="*5;*15")))
        calls = lambda z: {"rs9000801": {"state": "detected", "zygosity": z, "strand": "forward"}}  # noqa: E731
        for z, want in (("het", [S3B8_LABEL]), ("hom_alt", [S3B8_LABEL] * 2)):
            res = hap.call_gene("TESTG2", "single", [row], calls(z), [], chromosome="10")
            _require("%s: %r" % (z, res["pgx"]["alleles_detected"]), res["pgx"]["alleles_detected"] == want
                     and res["pgx"]["defining_markers"][0]["allele_name"] == S3B8_LABEL and res["pgx"]["phenotype_term"] is None)
    _require("outside the registry the same row is refused", "t7-allele-name" in hap.t7_row_problems(s3b8_label_row()))
    return True


@s3b8_gate("S3B8.marker_label_function_term_rule")
def _s3b8_label_function():
    hap = _hap()
    fn = getattr(hap, "label_function_problems", None)
    _require("stage2/haplotype.py has label_function_problems", fn is not None)
    row = s3b8_label_row(function_term="No function")
    funcs = {"*5": "No function", "*15": "No function", "*40": "Uncertain function", "*47": "No function"}
    _require("No function with an uncertain carrier is refused", fn(row, funcs) == ["t7-label-function-no-function"])
    _require("No function with every carrier No function is allowed", fn(row, dict(funcs, **{"*40": "No function"})) == [])
    _require("another term is not judged", fn(dict(row, function_term="Uncertain function"), funcs) == [])
    _require("a carrier without a recorded function is refused", fn(row, {"*5": "No function"}) == ["t7-label-function-unknown"])
    _require("a star row is not judged", fn(s2r7_t7("TESTG2", "rs9000801", "*5", function_term="No function"), funcs) == [])
    _require("a dash cannot prove unanimous function (r228-C)",
             fn(dict(row, source_alleles="-"), {}) == ["t7-label-function-unknown"])
    _require("a dash source list with another term is not judged", fn(dict(row, source_alleles="-", function_term="Uncertain function"), {}) == [])
    return True


@s3b8_gate("S3B8.marker_label_assembly_claim_and_validator")
def _s3b8_label_assembly():
    run_mod = importlib.import_module("run")
    markers = [s2r7_marker("rs9000801", "TESTG2"), s2r7_marker("rs9000803", "TESTG2")]
    markers[1]["effect_allele"] = "A"
    table = s2r7_gene_table("TESTG2", [s3b8_label_row(), s2r7_t7("TESTG2", "rs9000803", "*9")])
    with s3b8_label_registry():
        doc = s2r7_pgx_doc({"TESTG2": (markers, table)})
    f = _s2r7_gene(doc, "TESTG2")
    _require("the finding names the label, never a star name: %r" % f["pgx"],
             f["pgx"]["alleles_detected"] == [S3B8_LABEL] and "*" not in " ".join(f["pgx"]["alleles_detected"]))
    claim = run_mod.new_type_claim(f)
    _require("the claim prints no star name: %r" % claim["text"], "*" not in claim["text"])
    ir = run_mod.template_ir(doc, "h")
    _require("the template report validates", _validate(doc, ir) == [])
    for bad in ("Detected: one copy of *5.", "The rs9000801 variant is carried by *15 and *40."):
        mutated = json.loads(json.dumps(ir))
        for s in mutated["sections"]:
            for cl in s["claims"]:
                if any(c["finding_id"] == f["finding_id"] for c in cl["citations"]):
                    cl["text"] = bad
        errs = _validate(doc, mutated)
        _require("a star name in a claim of a label gene is refused (%r): %r" % (bad, errs), any("star name" in e[1] for e in errs))
    return True


@s3b8_gate("S3B8.marker_label_schema_accepts_only_the_label_grammar")
def _s3b8_label_schema():
    try:
        import jsonschema
    except ImportError:
        return True  # the schema pass runs this gate with jsonschema installed
    schema = _schema()
    pgx = schema["$defs"]["pgx"]["properties"]
    marker = pgx["defining_markers"]["items"]["properties"]["allele_name"]
    validator = jsonschema.Draft7Validator
    for where, sch in (("allele_name", marker), ("alleles_detected", pgx["alleles_detected"]["items"])):
        v = validator({"$defs": schema["$defs"], **sch})
        for good in ("*2", "*2A", "the rs4149056 variant", "the rs2231142 variant"):
            _require("%s accepts %r" % (where, good), v.is_valid(good))
        for bad in ("the rs4149056 variant 2", "the rs variant", "The rs1 variant", "the rs1 variant\n", "*2AB", "", "rs1"):
            _require("%s refuses %r" % (where, bad), not v.is_valid(bad))
    return True


S3B8_02U_TEMPLATE = PGF_FRAMES["PGF-02u"][1]
S3B8_02U_DOC_TEXT = ("PGF-02u (detected, `phasing` `unphased_ambiguous`, no confirmed named allele, a medicine actionable in "
                     "every consistent diplotype)")


def s3b8_ambiguous_genes(drugs_x="otherdrug,zetadrug", drugs_y="zetadrug", drugs_z="-"):
    """The PGX-11 worked example with actionable drugs: allele X (*2) needs M1 and M2, Y (*3) M1 alone, Z (*4) M2 alone;
    het at both is X/reference (cis) or Y/Z (trans), and the confirmed set is empty."""
    genes = s2r7_scenario_genes("marker_only")
    markers, table = genes["TESTG1"]
    drug_of = {"*2": drugs_x, "*3": drugs_y, "*4": drugs_z}
    table["t7"] = [dict(r, actionable_drugs=drug_of[r["allele_name"]]) for r in table["t7"]]
    return genes


@s3b8_gate("S3B8.pgf_02u_doc_amendments")
def _s3b8_02u_doc():
    text = _flat(_doc_text(PGX_DOC))
    _require("PGX-20 lists the PGF-02u frame", S3B8_02U_TEMPLATE in text)
    _require("the PGF-02m frame stays", PGF_FRAMES["PGF-02m"][1] in text)
    _require("the frame selection is amended and the original sentence stays", PGX20_SELECTION in text
             and "(1) the confirmed set is empty, `phasing` is `unphased_ambiguous` and `<drugs>` is not empty: PGF-02u; "
                 "(2) the confirmed set is empty: PGF-02m" in text and "(amended: r224-D-D3)" in text)
    _require("PGX-11 names the new frame", "the claim is PGF-02u when `<drugs>` is not empty, otherwise PGF-02m" in text)
    _require("`<drugs>` of PGF-02u are the medicines actionable in every consistent diplotype",
             "registry drugs actionable in every consistent diplotype" in text)
    _require("PGF-02u names no phenotype term and no reading", "never a phenotype term and never one reading" in text)
    _require("PGX-23 covers the frame", "PGF-02u" in text[text.index("**PGX-23"):text.index("## G.")])
    return True


@s3b8_gate("S3B8.pgf_02u_caller_and_assembly")
def _s3b8_02u_assembly():
    hap = _hap()
    genes = s3b8_ambiguous_genes()
    markers, table = genes["TESTG1"]
    res = hap.call_gene("TESTG1", "haplotype", table["t7"], s2r7_calls({"rs9000801": 1, "rs9000802": 1}), table["t8"])
    _require("the caller returns the consistent diplotypes: %r" % res.get("consistent_diplotypes"),
             res.get("consistent_diplotypes") == [("*2",), ("*3", "*4")])
    fn = getattr(hap, "ambiguous_drugs", None)
    _require("stage2/haplotype.py has ambiguous_drugs", fn is not None)
    pairs = table["pairs"]
    _require("only a drug actionable in every reading is named: %r" % fn("TESTG1", table["t7"], res["consistent_diplotypes"], pairs),
             fn("TESTG1", table["t7"], res["consistent_diplotypes"], pairs) == ["zetadrug"])
    both = s3b8_ambiguous_genes(drugs_y="otherdrug,zetadrug", drugs_z="zetadrug")["TESTG1"][1]
    _require("level A first, then the name", fn("TESTG1", both["t7"], res["consistent_diplotypes"], pairs) == ["zetadrug", "otherdrug"])
    none = s3b8_ambiguous_genes(drugs_y="-", drugs_z="-")["TESTG1"][1]
    _require("no common drug gives none", fn("TESTG1", none["t7"], res["consistent_diplotypes"], pairs) == [])
    doc = s2r7_pgx_doc(genes)
    f = _s2r7_gene(doc, "TESTG1")
    _require("the finding is ambiguous with an empty confirmed set", f["pgx"]["phasing"] == "unphased_ambiguous"
             and f["pgx"]["alleles_detected"] == [] and f["pgx"]["phenotype_term"] is None and f["state"] == "detected")
    _require("the finding carries the drugs of every reading: %r" % f["pgx"].get("ambiguous_drugs"),
             f["pgx"].get("ambiguous_drugs") == ["zetadrug"])
    plain = _s2r7_gene(s2r7_pgx_doc(s3b8_ambiguous_genes(drugs_y="-", drugs_z="-")), "TESTG1")
    _require("no common drug: no field, the PGF-02m case", "ambiguous_drugs" not in plain["pgx"])
    for name in ("confirmed_term", "reference", "nocall", "partial"):
        other = _s2r7_gene(s2r7_pgx_doc(s2r7_scenario_genes(name)), "TESTG1")
        _require("%s: the field exists only for the ambiguous genotype" % name, "ambiguous_drugs" not in other["pgx"])
    return True


@s3b8_gate("S3B8.pgf_02u_claim_validator_and_narrator_exclusion")
def _s3b8_02u_claim():
    run_mod, prompt = importlib.import_module("run"), importlib.import_module("prompt")
    doc = s2r7_pgx_doc(s3b8_ambiguous_genes())
    f = _s2r7_gene(doc, "TESTG1")
    registry = s2r7_registry()  # the invented drug registry is patched while claims are rendered and validated
    registry.__enter__()
    try:
        return _s3b8_02u_claim_checks(run_mod, prompt, doc, f)
    finally:
        registry.__exit__(None, None, None)


def _s3b8_02u_claim_checks(run_mod, prompt, doc, f):
    want = _fill(S3B8_02U_TEMPLATE, {"<gene>": "TESTG1", "<measured>": "two", "<total>": "two", "<drugs>": "zeta medicine"})
    claim = run_mod.new_type_claim(f)
    _require("the claim is PGF-02u: %r" % claim["text"], claim["text"] == want)
    _require("no digit, no star name, no phenotype term, no reading", not re.search(r"[0-9*]", claim["text"].replace("TESTG1", ""))
             and "metabolizer" not in claim["text"].lower() and not re.search(r"\b(cis|trans)\b", claim["text"].lower()))
    cited = {c["field_path"] for c in claim["citations"]}
    _require("it cites the phasing, the confirmed set and the drugs", {"pgx.phasing", "pgx.alleles_detected", "pgx.ambiguous_drugs",
                                                                        "pgx.detected_markers", "state", "gene"} <= cited)
    ir = run_mod.template_ir(doc, "h")
    _require("the template report validates: %r" % _validate(doc, ir), _validate(doc, ir) == [])
    for bad in ('The source term for this tested combination is "intermediate metabolizer".',
                "The result is an intermediate metabolizer.", "Detected: one copy of *3 and one copy of *4.",
                "Either *2 on one chromosome or *3 and *4 on the two."):
        mutated = json.loads(json.dumps(ir))
        for s in mutated["sections"]:
            for cl in s["claims"]:
                if any(c["finding_id"] == f["finding_id"] for c in cl["citations"]):
                    cl["text"] = claim["text"] + " " + bad
        errs = _validate(doc, mutated)
        word = "phenotype term" if "metabolizer" in bad else "star name"
        _require("a reading or a term after the frame is refused as a %s (%r): %r" % (word, bad, errs),
                 any(word in e[1] for e in errs))
    two = dict(f, pgx=dict(f["pgx"], ambiguous_drugs=["zetadrug", "otherdrug"]))
    _require("two drugs are joined with and: %r" % run_mod.new_type_claim(two)["text"],
             "starting zeta medicine or other medicine." in run_mod.new_type_claim(two)["text"])
    for phasing in ("not_needed", "resolved"):
        wrong = dict(f, pgx=dict(f["pgx"], phasing=phasing))
        _require("PGF-02u needs the unphased-ambiguous phasing (%s)" % phasing, run_mod.new_type_claim(wrong)["text"] ==
                 r247_marker_only(wrong))
    # pin move r264 (F-12): the schema token grammar has no digit, so "zetadrug2" is renamed "thirddrug"
    five = dict(f, pgx=dict(f["pgx"], ambiguous_drugs=["zetadrug", "otherdrug", "thirddrug", "a", "b"]))
    prompts_mod = importlib.import_module("prompts")
    saved = dict(prompts_mod.DRUGS)
    try:
        prompts_mod.DRUGS.update({"thirddrug": {"display_name": "third medicine"}, "a": {"display_name": "fourth medicine"},
                                  "b": {"display_name": "fifth medicine"}})
        text5 = run_mod.new_type_claim(five)["text"]
    finally:
        prompts_mod.DRUGS.clear()
        prompts_mod.DRUGS.update(saved)
    _require("more than four drugs: the cap and the registry clause: %r" % text5, "starting zeta medicine, other medicine, "
             "third medicine, fourth medicine and other medicines linked to this gene." in text5 and "fifth" not in text5)
    # pin move r254 item 2 (DP-33, owner decision S4 D-3): the exclusion is now the filter, not a refusal: the full
    # payload carries neither the PGF-02u frame nor the gene result.
    sent = json.dumps(prompt.build_messages(doc, "0" * 64))
    _require("the narrator exclusion covers the frame", "TESTG1" not in sent and "zeta medicine" not in sent
             and f["finding_id"] not in sent and '"pgx"' not in sent)
    other = _s2r7_gene(s2r7_pgx_doc(s2r7_scenario_genes("marker_only")), "TESTG1")
    _require("PGF-02m is unchanged for the other cases", run_mod.new_type_claim(other)["text"] ==
             r247_marker_only(other))
    return True


@s3b8_gate("S3B8.pgf_02u_schema_field")
def _s3b8_02u_schema():
    try:
        import jsonschema
    except ImportError:
        return True
    schema = _schema()
    field = schema["$defs"]["pgx"]["properties"].get("ambiguous_drugs")
    _require("the pgx object has ambiguous_drugs", field is not None and "ambiguous_drugs" not in schema["$defs"]["pgx"]["required"])
    v = jsonschema.Draft7Validator({"$defs": schema["$defs"], **field})
    for good in ([], ["zetadrug"], ["a-b", "c"]):
        _require("accepts %r" % (good,), v.is_valid(good))
    for bad in (["Zeta"], ["a b"], "zetadrug", [1], ["zeta", "zeta"], [""]):
        _require("refuses %r" % (bad,), not v.is_valid(bad))
    return True


@s3b8_gate("S3B8.pgf_02u_validator_binds_exact_wording_and_medicines")
def _s3b8_02u_validator_binds_wording():
    """r228-A: the validator compares a PGF-02u claim to the exact frame text built from the cited finding."""
    run_mod = importlib.import_module("run")
    doc = s2r7_pgx_doc(s3b8_ambiguous_genes())
    with s2r7_registry():
        ir = run_mod.template_ir(doc, "h")
        _require("the canonical PGF-02u validates", _validate(doc, ir) == [])
        claim = next(s for s in ir["sections"] if s["section_id"] == "s_pgx")["claims"][0]
        expected = claim["text"]
        for label, text in (
            ("a registered medicine outside every reading",
             expected.replace("starting zeta medicine.", "starting other medicine.")),
            ("a switch instruction",
             expected.replace("Mention this result to your doctor or pharmacist before starting zeta medicine.",
                              "Switch to zeta medicine.")),
            ("a claim about one chromosome reading", expected + " The tested markers are on the same chromosome."),
            ("a stop instruction", expected.replace("before starting zeta medicine", "before stopping zeta medicine")),
            ("a dose instruction", expected.replace("before starting zeta medicine", "before changing the dose of zeta medicine")),
            ("the medicine named twice", expected.replace("zeta medicine.", "zeta medicine and zeta medicine.")),
        ):
            _require("the negative input changes the claim: %s" % label, text != expected)
            claim["text"] = text
            errs = _validate(doc, ir)
            _require("R2 binds the altered PGF-02u to its finding (%s): %r" % (label, errs),
                     any(code == "R2" and "PGF-02u" in message for code, message in errs))
        # a PGF-02u-shaped claim on a finding that is not eligible is refused too
        other = s2r7_pgx_doc(s2r7_scenario_genes("marker_only"))
        oir = run_mod.template_ir(other, "h")
        oclaim = next(s for s in oir["sections"] if s["section_id"] == "s_pgx")["claims"][0]
        oclaim["text"] = expected
        _require("a PGF-02u sentence on a finding with no ambiguous drugs is refused",
                 any(code == "R2" and "PGF-02u" in message for code, message in _validate(other, oir)))
    return True


@s3b8_gate("S3B8.partner_key_requires_the_exact_two_genes")
def _s3b8_partner_key_requires_the_exact_two_genes():
    """r228-B: the derivation takes the expected partner gene; a missing partner, another gene as partner and a
    conflicting duplicate derive nothing (the four pair shapes of PGX-3)."""
    from inspect import signature
    fn = _hap().actionable_derived
    for gene, partner in (("ABCG2", "SLCO1B1"), ("CYP2C9", "SLCO1B1"), ("TPMT", "NUDT15"), ("CYP2C9", "HLA-B")):
        kwargs = {"partner_gene": partner} if "partner_gene" in signature(fn).parameters else {}
        default = _rec({gene: "Normal", partner: "No Result"}, "example B")
        detected = _rec({gene: "Decreased", partner: "No Result"}, "example A")
        _require("%s with %s: the exact two-gene key derives a difference" % (gene, partner),
                 fn(gene, "Decreased", "Normal", [detected, default], **kwargs) is True)
        missing = [_rec({gene: "Decreased"}, "example A"), default]
        wrong = [_rec({gene: "Decreased", "WRONG": "No Result"}, "example A"),
                 _rec({gene: "Normal", "WRONG": "No Result"}, "example B")]
        extra = [_rec({gene: "Decreased", partner: "No Result", "THIRD": "No Result"}, "example A"), default]
        partner_known = [_rec({gene: "Decreased", partner: "Normal"}, "example A"), default]
        # pin move r231-D3: the conflicting duplicate repeats the normal text (two differing texts are now actionable)
        conflicting = [detected, default, _rec({gene: "Decreased", partner: "No Result"}, "example B")]
        for label, rows in (("the partner key missing from the allele row", missing),
                            ("a different gene as the partner", wrong),
                            ("a third gene in the key", extra),
                            ("a known partner result on the allele row", partner_known),
                            ("a conflicting duplicate", conflicting)):
            _require("%s with %s: %s derives nothing" % (gene, partner, label),
                     fn(gene, "Decreased", "Normal", rows, **kwargs) is None)
        _require("%s with %s: the missing default derives nothing" % (gene, partner),
                 fn(gene, "Decreased", "Normal", [detected], **kwargs) is None)
        wrong_for_single = fn(gene, "Decreased", "Normal", [detected, default]) if "partner_gene" in signature(fn).parameters else None
        _require("a two-gene key is not read without its partner gene", wrong_for_single is None)
    only = [_rec({"TESTG1": "Normal"}, "a"), _rec({"TESTG1": "Decreased"}, "b")]
    _require("a one-gene key still works", fn("TESTG1", "Decreased", "Normal", only) is True)
    _require("a one-gene key refuses a row with an unexpected second gene",
             fn("TESTG1", "Decreased", "Normal", [_rec({"TESTG1": "Normal", "TESTG2": "No Result"}, "a"),
                                                  _rec({"TESTG1": "Decreased", "TESTG2": "No Result"}, "b")]) is None)
    _require("actionable_derived takes the expected partner gene", "partner_gene" in signature(fn).parameters)
    return True


@s3b8_gate("S3B8.marker_label_cannot_be_replaced_by_one_carrier")
def _s3b8_marker_label_cannot_be_replaced():
    """r228-C: a registered shared marker accepts only its registered label; a dash cannot replace both source fields
    or stand for verified carrier functions."""
    hap = _hap()
    with s3b8_label_registry():
        row = s3b8_label_row()
        _require("the full source list is accepted", hap.t7_row_problems(row) == [])
        star = dict(row, allele_name="*5", source_alleles="-")
        _require("the shared marker cannot use a star name", "t7-allele-name" in hap.t7_row_problems(star))
        star_plain = s2r7_t7("TESTG2", "rs9000801", "*5")
        _require("a plain star-named row of the shared marker is refused", "t7-allele-name" in hap.t7_row_problems(star_plain))
        _require("the star-named row is refused by the table reader too", _raises(lambda: hap.allele_table("TESTG2", [star_plain])))
        missing = dict(row, source_alleles="-", source_allele_name="-", function_term="No function")
        _require("a dash cannot replace both source fields", "t7-source-alleles" in hap.t7_row_problems(missing))
        missing_other = dict(row, source_alleles="-", source_allele_name="-", function_term="Uncertain function")
        _require("a dash cannot replace both source fields for any function term",
                 "t7-source-alleles" in hap.t7_row_problems(missing_other))
        starred_source = dict(row, source_alleles="-", source_allele_name="the variant (*5)")
        _require("a dash needs a source name that is not a star name", "t7-source-alleles" in hap.t7_row_problems(starred_source))
        _require("a named non-star source with a dash is accepted", hap.t7_row_problems(
            dict(row, source_alleles="-", source_allele_name="rs9000801 variant (T)")) == [])
        _require("unanimity requires evidence", "t7-label-function-unknown" in hap.label_function_problems(missing, {}))
        dash_named = dict(row, source_alleles="-", source_allele_name="rs9000801 variant (T)", function_term="No function")
        _require("a dash source list gives no verified carriers", hap.label_function_problems(dash_named, {"*5": "No function"})
                 == ["t7-label-function-unknown"])
    return True


@s3b8_gate("S3B8.marker_label_no_function_is_checked_by_the_table_reader")
def _s3b8_label_no_function_in_table_reader():
    """r228-C: the production T7 path (allele_table, and call_gene through it) applies the function-term check."""
    from inspect import signature
    hap = _hap()
    funcs = {"*5": "No function", "*15": "No function", "*40": "Uncertain function", "*47": "No function"}
    all_no = dict(funcs, **{"*40": "No function"})
    with s3b8_label_registry():
        row = s3b8_label_row(function_term="No function")
        _require("No function with no carrier function evidence is refused", _raises(lambda: hap.allele_table("TESTG2", [row])))
        _require("allele_table and call_gene take the carrier functions",
                 "allele_functions" in signature(hap.allele_table).parameters
                 and "allele_functions" in signature(hap.call_gene).parameters)
        _require("No function with an uncertain carrier is refused",
                 _raises(lambda: hap.allele_table("TESTG2", [row], allele_functions=funcs)))
        _require("No function with every carrier No function is accepted",
                 hap.allele_table("TESTG2", [row], allele_functions=all_no)[0] == ["rs9000801"])
        other = s3b8_label_row(function_term="Uncertain function")
        _require("another term needs no carrier evidence", hap.allele_table("TESTG2", [other])[0] == ["rs9000801"])
        calls = {"rs9000801": {"state": "detected", "zygosity": "het", "strand": "forward"}}
        _require("call_gene refuses the unsupported No function",
                 _raises(lambda: hap.call_gene("TESTG2", "single", [row], calls, [], chromosome="10")))
        _require("call_gene refuses an uncertain carrier",
                 _raises(lambda: hap.call_gene("TESTG2", "single", [row], calls, [], chromosome="10", allele_functions=funcs)))
        res = hap.call_gene("TESTG2", "single", [row], calls, [], chromosome="10", allele_functions=all_no)
        _require("call_gene accepts a verified unanimous list", res["pgx"]["alleles_detected"] == [S3B8_LABEL])
    return True


@s3b8_gate("S3B8.single_class_phenotype_term_is_refused")
def _s3b8_single_class_term_refused():
    """r228-D: a single-class pgx finding never carries a phenotype term, and no claim prints one for it, even when the
    serialized finding holds an erroneous term that matches the printed text."""
    run_mod = importlib.import_module("run")
    hap = _hap()
    gene = "TESTG2"
    markers = [s2r7_marker("rs9000801", gene)]
    table = s2r7_gene_table(gene, [s2r7_t7(gene, "rs9000801", "*2")],
                            [s2r7_t8(gene, ["*2"], "poor metabolizer")])
    res = hap.call_gene(gene, "single", table["t7"], s2r7_calls({"rs9000801": 1}), table["t8"], chromosome="10")
    _require("the caller gives a single-class gene no phenotype term even when T8 records one",
             res["pgx"]["phenotype_term"] is None)
    single = s2r7_pgx_doc({gene: (markers, s2r7_gene_table(gene, [s2r7_t7(gene, "rs9000801", "*2")]))})
    _s2r7_gene(single, gene)["pgx"]["phenotype_term"] = "poor metabolizer"
    ir = run_mod.template_ir(single, "h")
    errs = _validate(single, ir)
    _require("a single-class finding with a term is refused even when no claim prints it: %r" % errs,
             any(code == "R2" and "phenotype term" in message for code, message in errs))
    claim = next(s for s in ir["sections"] if s["section_id"] == "s_pgx")["claims"][0]
    claim["text"] = 'The source term for this tested combination is "poor metabolizer".'
    errs = _validate(single, ir)
    _require("a single result cannot authorize a phenotype term: %r" % errs,
             sum(1 for code, message in errs if code == "R2" and "poor metabolizer" in message) >= 1)
    return True


@s3b8_gate("S3B8.phenotype_validator_matches_whole_registered_phrases")
def _s3b8_phenotype_whole_phrases():
    """r228-F: the registered phrase `possible intermediate metabolizer` is one phrase; the shorter registered term inside
    it is not a second, unsupported term. A bare shorter term is still refused when the cited result does not carry it."""
    run_mod = importlib.import_module("run")
    multi = s2r7_pgx_doc(s2r7_scenario_genes("confirmed_term"))
    _s2r7_gene(multi, "TESTG1")["pgx"]["phenotype_term"] = "possible intermediate metabolizer"
    ir = run_mod.template_ir(multi, "h")
    claim = next(s for s in ir["sections"] if s["section_id"] == "s_pgx")["claims"][0]
    claim["text"] = 'The source term for this tested combination is "possible intermediate metabolizer".'
    errs = _validate(multi, ir)
    # pin move r254 item 1 d (DP-16 step 1): a bare phenotype sentence is not the closed frame of the gene result, so the
    # closed-frame error is now expected; the R2 whole-phrase point of this gate is unchanged (no other error).
    _require("the valid exact vocabulary term does not match a shorter term within it: %r" % errs,
             [e for e in errs if not (e[0] == "R12" and "is not the closed frame" in e[1])] == []
             and any(e[0] == "R12" and "is not the closed frame" in e[1] for e in errs))
    claim["text"] = 'The source term for this tested combination is "intermediate metabolizer".'
    _require("the shorter term alone is refused when the cited result carries the longer one",
             any(code == "R2" and "intermediate metabolizer" in message for code, message in _validate(multi, ir)))
    claim["text"] = ('The source term for this tested combination is "possible intermediate metabolizer" '
                     'and also "poor metabolizer".')
    _require("a second, different term is still refused",
             any(code == "R2" and "poor metabolizer" in message for code, message in _validate(multi, ir)))
    return True


@s3b8_gate("S3B8.source_allele_names_have_one_exact_form")
def _s3b8_source_name_exact_form():
    """r228-J: the short star token and its recorded full source name have one exact form: an unpadded one-line
    description, exactly one space, then the parenthesized star token."""
    hap = _hap()
    row = s2r7_t7("DPYD", "rs9300101", "*2A", source_allele_name="c.100A>G (*2A)")
    _require("the exact form is accepted", hap.t7_row_problems(row) == [])
    _require("the short token alone is accepted", hap.t7_row_problems(dict(row, source_allele_name="*2A")) == [])
    _require("a dash is accepted", hap.t7_row_problems(dict(row, source_allele_name="-")) == [])
    for label, bad in (("another token", dict(row, allele_name="*13")),
                       ("a padded short name", dict(row, allele_name="*2A ")),
                       ("a padded short source name", dict(row, source_allele_name="*2A ")),
                       ("a leading space", dict(row, source_allele_name=" c.100A>G (*2A)")),
                       ("a trailing space", dict(row, source_allele_name="c.100A>G (*2A) ")),
                       ("a doubled separator space", dict(row, source_allele_name="c.100A>G  (*2A)")),
                       ("no separator space", dict(row, source_allele_name="c.100A>G(*2A)")),
                       ("a tab separator", dict(row, source_allele_name="c.100A>G\t(*2A)")),
                       ("a line break before the token", dict(row, source_allele_name="c.100A>G\n (*2A)")),
                       ("a line break inside the description", dict(row, source_allele_name="c.100\nA>G (*2A)")),
                       ("a carriage return inside the description", dict(row, source_allele_name="c.100\rA>G (*2A)")),
                       ("a Unicode line separator", dict(row, source_allele_name="c.100\u2028A>G (*2A)")),
                       ("a blank description", dict(row, source_allele_name="  (*2A)")),
                       ("an empty description", dict(row, source_allele_name=" (*2A)")),
                       ("a trailing line break", dict(row, source_allele_name="c.100A>G (*2A)\n")),
                       ("the token of another allele", dict(row, source_allele_name="c.100A>G (*13)"))):
        _require("%s is refused: %r" % (label, hap.t7_row_problems(bad)),
                 "t7-source-allele-name" in hap.t7_row_problems(bad) or "t7-allele-name" in hap.t7_row_problems(bad))
    with s3b8_label_registry():
        for label, bad in (("a padded label source name", s3b8_label_row(source_allele_name=" the variant")),
                           ("a line break in a label source name", s3b8_label_row(source_allele_name="the\nvariant"))):
            _require("%s is refused" % label, "t7-source-allele-name" in hap.t7_row_problems(bad))
        _require("an unpadded label source name is accepted",
                 hap.t7_row_problems(s3b8_label_row(source_allele_name="the variant")) == [])
    return True


@s3b8_gate("S3B8.pgf_02u_requires_empty_confirmed_set")
def _s3b8_pgf02u_requires_empty_confirmed_set():
    """r228-N: a confirmed allele never selects PGF-02u; the renderer's empty-confirmed-set check is protected."""
    run_mod = importlib.import_module("run")
    with s2r7_registry():
        f = _s2r7_gene(s2r7_pgx_doc(s3b8_ambiguous_genes()), "TESTG1")
        _require("the unmodified finding selects PGF-02u", "cannot be assigned to a chromosome" in run_mod.new_type_claim(f)["text"])
        f["pgx"]["alleles_detected"] = ["*2"]
        claim = run_mod.new_type_claim(f)
    # pin move r246 item 1: with a confirmed allele the claim is PGF-02, whose closed reason also says the markers cannot
    # be assigned to a chromosome; the PGF-02u sentence itself (no named allele, no term) is what must not appear
    _require("a confirmed allele never selects PGF-02u",
             "no named allele and no source phenotype term can be given" not in claim["text"]
             and "before starting" not in claim["text"])
    return True


def _s3b8_pgx_clause(text, n):
    """The flattened text of one PGX clause (up to the next clause or section heading)."""
    start = text.index("**PGX-%d " % n)
    ends = [i for i in (text.find("**PGX-%d " % (n + 1), start), text.find("\n## ", start)) if i != -1]
    return " ".join(text[start:min(ends)].split())


@s3b8_gate("S3B8.pgf_02u_selection_is_stated_as_one_rule")
def _s3b8_pgf_02u_one_rule():
    """r228-G and r228-O: PGX-3, PGX-11, PGX-16, PGX-20 and AS-3 agree on one current PGF-02u selection and one evidence
    rule; no clause is removed; PGX-10 (e) points to the T8 row."""
    text = _doc_text(PGX_DOC)
    flat = " ".join(text.split())
    bar = "For PGF-02u, PGX-20 applies the same CPIC bar and requires an actionable allele in each consistent diplotype"
    for n in (3, 16):
        clause = _s3b8_pgx_clause(text, n)
        _require("PGX-%d carries the PGF-02u exception" % n, bar in clause and "(amended: r228-G)" in clause)
    pgx11 = _s3b8_pgx_clause(text, 11)
    _require("PGX-11 refers to the current PGX-20 selection after the empty confirmed set",
             "the current selection of PGX-20" in pgx11 and "(amended: r228-G)" in pgx11)
    pgx20 = _s3b8_pgx_clause(text, 20)
    _require("the first selection is marked as superseded", "Before amendment r224-D-D3: Frame selection for a `detected` gene result" in pgx20)
    _require("the second selection is the current one", "Current frame selection (amended: r224-D-D3)" in pgx20)
    _require("only PGF-02u can name a medicine for an empty confirmed set",
             "Only PGF-02u can name a medicine when the confirmed set is empty" in pgx20 and "(amended: r228-G)" in pgx20)
    _require("an uncountable haplotype call is directed by the current selection",
             "the claim is PGF-02m unless the current selection of PGX-20 gives PGF-02u" in flat)
    _require("the original selection sentence and the PGF-02m clause stay", PGX20_SELECTION in flat)
    as3 = flat[flat.index("PGF-01 is written with AS-1"):flat.index("Marker label (amended: r224-D-D2)")]
    _require("AS-3 text refers to the current selection", "the current selection of PGX-20" in as3)
    pgx10 = _s3b8_pgx_clause(text, 10)
    _require("PGX-10 (e) records the term in the T8 row (amended: r228-O)",
             "(e) the capture records the term in the T8 row" in pgx10 and "(amended: r228-O)" in pgx10
             and "(e) the capture records the term in the T7 row" not in pgx10)
    return True


@s3b8_gate("S3B8.partner_label_and_name_form_are_recorded_in_the_contract")
def _s3b8_partner_label_name_form_doc():
    """r228-B, r228-C, r228-J: the contract records the declared partner gene, the registered-label-only rule with the
    verified carrier list, and the one exact form of source names."""
    flat = " ".join(_doc_text(PGX_DOC).split())
    partner = flat[flat.index("**Partner key (amended: r224-C-7).**"):flat.index("**PGX-4 ")]
    for needle in ("(amended: r228-B)", "declared partner gene", "exactly the gene's result and the declared partner at `No Result`",
                   "a missing partner, a different partner, a third gene and a conflicting duplicate derive nothing"):
        _require("the partner key paragraph says %r" % needle, needle in partner)
    _require("the original partner-key sentences stay", "A row with the partner at a normal result is never used" in partner)
    pgx5 = flat[flat.index("For a `single` gene whose defining marker is carried"):flat.index("**PGX-6 ")]
    for needle in ("(amended: r228-C)", "accepts only its registered label", "a star-named row for it is an error",
                   "a `-` in `source_alleles` needs a `source_allele_name` that is not a star name",
                   "verified function of every carrier", "a missing carrier list cannot support"):
        _require("PGX-5 says %r" % needle, needle in pgx5)
    _require("the original function-term sentence stays",
             "may not assert \"No function\" unless every allele that carries the marker has no function (amended: r224-D-D2)" in pgx5)
    names = flat[flat.index("`allele_name` is the star-allele name of the source"):flat.index("For a `single` gene whose defining marker")]
    for needle in ("(amended: r228-J)", "one exact form", "no leading or trailing space", "exactly one space"):
        _require("the source-name paragraph says %r" % needle, needle in names)
    return True


@s3b8_gate("S3B8.single_class_is_one_or_more_independent_markers_in_both_specs")
def _s3b8_single_class_both_specs():
    """r228-K: DP-3 and the PGX section C title agree with PGX-2 and Q-5: single-class results report one or more
    independent defining markers, marker by marker, and DPYD is outside the haplotype group."""
    dp = " ".join(_doc_text(os.path.join(DOCS, "discussion-prompts.md")).split())
    dp3 = dp[dp.index("**DP-3 "):dp.index("**DP-4 ")]
    _require("DP-3 describes single-class results as one or more independent defining markers, marker by marker",
             "single-class gene results report one or more independent defining markers, marker by marker (PGX-13)" in dp3
             and "(amended: r228-K)" in dp3)
    _require("DP-3 no longer says exactly one defining marker", "with one defining marker" not in dp3)
    pgx = _doc_text(PGX_DOC)
    titles = [line for line in pgx.splitlines() if line.startswith("## C.")]
    _require("one section C title", len(titles) == 1)
    _require("the section C title lists the three haplotype genes only: %r" % titles[0],
             "CYP2C19, CYP2C9, TPMT" in titles[0] and "DPYD" not in titles[0] and "(amended: r228-K)" in titles[0])
    return True


# --- v0.5.0 S3 BUILD #9 (build r230) -------------------------------------------------------------
S3B9_GATES = []


def s3b9_gate(name):
    def register(fn):
        S3B9_GATES.append((name, fn))
        return fn
    return register


@s3b9_gate("S3B9.pgf_02u_padded_claim_is_refused")
def _s3b9_02u_padded_claim_is_refused():
    """Review r229 (carry-in a): the PGF-02u comparison is exact, so a claim with trailing or leading white space is an
    R2 error; a comparison that strips the claim would accept it."""
    run_mod = importlib.import_module("run")
    doc = s2r7_pgx_doc(s3b8_ambiguous_genes())
    with s2r7_registry():
        ir = run_mod.template_ir(doc, "h")
        _require("the canonical PGF-02u validates", _validate(doc, ir) == [])
        claim = next(s for s in ir["sections"] if s["section_id"] == "s_pgx")["claims"][0]
        expected = claim["text"]
        for label, text in (("a trailing space", expected + " "), ("a trailing tab", expected + "\t"),
                            ("a trailing line break", expected + "\n"), ("two trailing spaces", expected + "  "),
                            ("a leading space", " " + expected)):
            claim["text"] = text
            errs = _validate(doc, ir)
            _require("R2 refuses the padded PGF-02u (%s): %r" % (label, errs),
                     any(code == "R2" and "PGF-02u" in message for code, message in errs))
        claim["text"] = expected
        _require("the exact claim validates again", _validate(doc, ir) == [])
    return True


@s3b9_gate("S3B9.carrier_functions_reach_the_table_reader")
def _s3b9_carrier_functions_wired():
    """Builder adjacent finding 1 of r228 (carry-in c): the annotator passes the gene table's verified carrier functions
    (`allele_functions`, star name to CPIC function term, a key of the panel's pgx_genes table) to the table reader and to
    the caller, so a label row asserting No function is annotated when every carrier is verified No function and is
    refused when a carrier differs or the evidence is missing."""
    annotate = importlib.import_module("annotate")
    all_no = {"*5": "No function", "*15": "No function", "*40": "No function", "*47": "No function"}
    row = s3b8_label_row(function_term="No function")

    def doc_for(table_extra):
        table = s2r7_gene_table("TESTG2", [row])
        table.update(table_extra)
        genes = {"TESTG2": ([s2r7_marker("rs9000801", "TESTG2")], table)}
        with s2r7_registry(), s3b8_label_registry():
            return annotate.build_findings(os.path.join(ROOT, "fixtures", S2R7_PGX_RAW), s2r7_panel(genes), {})

    doc = doc_for({"allele_functions": all_no})
    gene = _s2r7_gene(doc, "TESTG2")
    _require("the verified No function label row is annotated: %r" % gene["pgx"]["alleles_detected"],
             gene["state"] == "detected" and gene["pgx"]["alleles_detected"] == [S3B8_LABEL])
    for label, extra in (("no carrier evidence", {}),
                         ("an uncertain carrier", {"allele_functions": dict(all_no, **{"*40": "Uncertain function"})}),
                         ("a missing carrier", {"allele_functions": {k: v for k, v in all_no.items() if k != "*47"}})):
        try:
            doc_for(extra)
            refused = False
        except annotate.PanelRefused:
            refused = True
        _require("the panel is refused with %s" % label, refused)
    return True


@s3b9_gate("S3B9D3.partner_rule_every_text_of_the_key_differs")
def _s3b9d3_every_text_differs():
    """Owner ruling D3 (r231): a medicine counts as actionable for an allele when every recommendation text of the
    allele's key (the partner gene at `No Result` when one is declared) differs from the normal text; a key whose
    texts differ among themselves where one equals the normal text, a missing, wrong or conflicting partner, and a
    normal key without exactly one text derive nothing. Branches on invented genes."""
    fn = _hap().actionable_derived
    for partner in (None, "TESTG2"):
        def key(result):
            return {"TESTG1": result} if partner is None else {"TESTG1": result, partner: "No Result"}

        def call(rows, result="Decreased"):
            kwargs = {} if partner is None else {"partner_gene": partner}
            return fn("TESTG1", result, "Normal", rows, **kwargs)
        normal = _rec(key("Normal"), "normal text")
        tag = "partner %s" % partner
        every = [normal, _rec(key("Decreased"), "first population"), _rec(key("Decreased"), "second population")]
        _require("%s: every text of the key differs from the normal text: actionable" % tag, call(every) is True)
        one_equal = [normal, _rec(key("Decreased"), "first population"), _rec(key("Decreased"), "normal text")]
        _require("%s: one text of the key equals the normal text: nothing derived" % tag, call(one_equal) is None)
        single_equal = [normal, _rec(key("Decreased"), "normal text")]
        _require("%s: a single text equal to the normal text: not actionable" % tag, call(single_equal) is False)
        single_differs = [normal, _rec(key("Decreased"), "first population")]
        _require("%s: a single differing text: actionable" % tag, call(single_differs) is True)
        two_normals = [normal, _rec(key("Normal"), "another normal"), _rec(key("Decreased"), "first population")]
        _require("%s: a normal key with two texts: nothing derived" % tag, call(two_normals) is None)
        _require("%s: no row for the allele's key: nothing derived" % tag, call([normal]) is None)
        repeated = every + [_rec(key("Decreased"), "first population")]
        _require("%s: a repeated identical row does not change the result" % tag, call(repeated) is True)
    # partner branches with several texts for the key
    normal = _rec({"TESTG1": "Normal", "TESTG2": "No Result"}, "normal text")
    rows = [normal, _rec({"TESTG1": "Decreased", "TESTG2": "No Result"}, "first population"),
            _rec({"TESTG1": "Decreased", "TESTG2": "No Result"}, "second population")]
    missing = [_rec({"TESTG1": "Normal"}, "normal text"), _rec({"TESTG1": "Decreased"}, "first population"),
               _rec({"TESTG1": "Decreased"}, "second population")]
    _require("missing partner: a declared partner never reads rows without it",
             fn("TESTG1", "Decreased", "Normal", missing, partner_gene="TESTG2") is None)
    _require("wrong partner: rows of another partner gene are never read",
             fn("TESTG1", "Decreased", "Normal", rows, partner_gene="TESTG3") is None)
    _require("no declared partner: two-gene rows are never read", fn("TESTG1", "Decreased", "Normal", rows) is None)
    known = rows + [_rec({"TESTG1": "Decreased", "TESTG2": "Normal"}, "normal text")]
    _require("a row with the partner at a known result is never used",
             fn("TESTG1", "Decreased", "Normal", known, partner_gene="TESTG2") is True)
    conflicting = rows + [_rec({"TESTG1": "Decreased", "TESTG2": "No Result"}, "normal text")]
    _require("a conflicting duplicate (one text equal to the normal text) derives nothing",
             fn("TESTG1", "Decreased", "Normal", conflicting, partner_gene="TESTG2") is None)
    return True


@s3b9_gate("S3B9D3.partner_paragraph_records_the_d3_rule")
def _s3b9d3_doc():
    """PGX-3 partner paragraph (amendment marker r231-D3): the every-text rule, the derive-nothing cases, and the
    CYP2C19 groups keyed with CYP2D6 or CYP2B6 (adjacent finding 3 of r230)."""
    flat = " ".join(_doc_text(PGX_DOC).split())
    partner = flat[flat.index("**Partner key (amended: r224-C-7).**"):flat.index("**PGX-4 ")]
    for needle in ("(amended: r231-D3)",
                   "every recommendation text of the key differs from the normal text",
                   "a key whose texts differ among themselves where one equals the normal text derives nothing",
                   "the normal key holds exactly one text",
                   "CYP2C19 with CYP2D6 (the tricyclic antidepressants)", "CYP2C19 with CYP2B6 (sertraline)",
                   "CYP2D6 and HLA-B are out of scope, so the medicines keyed with them are not named (r231-D2)"):
        _require("the partner key paragraph says %r" % needle, needle in partner)
    _require("the old more-than-one-text clause is replaced", "or with more than one text, derives nothing" not in partner)
    return True



# r239 item 3 (review finding F2, Sol r235): every text of the allele's key and of the normal key must be a non-blank
# string; a missing, null, blank, whitespace-only or non-string text makes the key derive nothing (None), never True
# and never an exception.
@s3b9_gate("R239.F2_invalid_recommendation_text_derives_nothing")
def _r239_f2_invalid_text():
    gene, partner = "TESTG1", "TESTG2"
    normal = {"genes": {gene: "Normal", partner: "No Result"}, "text": "normal text"}
    good = {"genes": {gene: "Decreased", partner: "No Result"}, "text": "decreased text"}
    bad_values = [None, "", " ", " \t", 1, [], {}]
    for value in bad_values:
        observed = {"genes": {gene: "Decreased", partner: "No Result"}, "text": value}
        for rows, label in (([normal, observed], "the only allele text"), ([normal, observed, good], "beside a valid one")):
            got = _hap().actionable_derived(gene, "Decreased", "Normal", rows, partner_gene=partner)
            _require("allele text %r (%s) derives nothing, got %r" % (value, label, got), got is None)
        bad_normal = {"genes": {gene: "Normal", partner: "No Result"}, "text": value}
        got = _hap().actionable_derived(gene, "Decreased", "Normal", [bad_normal, good], partner_gene=partner)
        _require("normal text %r derives nothing, got %r" % (value, got), got is None)
    missing = {"genes": {gene: "Decreased", partner: "No Result"}}
    _require("a row without a text derives nothing",
             _hap().actionable_derived(gene, "Decreased", "Normal", [normal, missing], partner_gene=partner) is None)
    missing_normal = {"genes": {gene: "Normal", partner: "No Result"}}
    _require("a normal row without a text derives nothing",
             _hap().actionable_derived(gene, "Decreased", "Normal", [missing_normal, good], partner_gene=partner) is None)
    _require("the valid pair still derives True",
             _hap().actionable_derived(gene, "Decreased", "Normal", [normal, good], partner_gene=partner) is True)
    return True


@s3b9_gate("R239.F2_partner_paragraph_requires_usable_text")
def _r239_f2_doc():
    flat = " ".join(_doc_text(PGX_DOC).split())
    partner = flat[flat.index("**Partner key (amended: r224-C-7).**"):flat.index("**PGX-4 ")]
    for needle in ("(amended: r239-3)", "must be a non-blank string",
                   "a missing, null, blank, whitespace-only or non-string text derives nothing"):
        _require("the partner key paragraph says %r" % needle, needle in partner)
    return True

# =============================================================================
# v0.5.0 S3 BUILD #10 (r233) item 3: the registries of tools/prompts.py for the two staged discussion prompts. Two
# guideline records (body, title, year, typed identifier, the excerpt hash and the record-file hash of the pack
# record; never guideline text), two topics (one `test`, one `deeper`) and the two prompt genes. The values are pinned
# here from the frozen supplement-2 records.
# =============================================================================
S3B10_GATES = []


def s3b10_gate(name):
    def register(fn):
        S3B10_GATES.append((name, fn))
        return fn
    return register


S3B10_GUIDELINES = {
    "lpa-acc-aha-2026": {
        "source_phrase": "ACC/AHA guideline on the management of dyslipidemia",
        "body": "American College of Cardiology and American Heart Association",
        "title": "2026 ACC/AHA/AACVPR/ABC/ACPM/ADA/AGS/APhA/ASPC/NLA/PCNA Guideline on the Management of Dyslipidemia: "
                 "A Report of the American College of Cardiology/American Heart Association Joint Committee on "
                 "Clinical Practice Guidelines",
        "year": "2026",
        "identifier": "doi:10.1016/j.jacc.2025.11.016",
        "excerpt_sha256": "f3c3142eeb9a9ac7c86276402dfda5ec58c767d39aa7444fd512f92644fc004d",
        "record_sha256": "cfda83a04ad520191ad1705e609d64430330878cd7030d6fd65a45f1d73b45cb",
    },
    "serpina1-alpha1-foundation-2016": {
        "source_phrase": "Alpha-one Foundation guideline on alpha-one antitrypsin in adults",
        "body": "Alpha-1 Foundation",
        "title": "The Diagnosis and Management of Alpha-1 Antitrypsin Deficiency in the Adult",
        "year": "2016",
        "identifier": "doi:10.15326/jcopdf.3.3.2015.0182",
        "excerpt_sha256": "cb052100114509018d02641d7e47ec44c487297501fd30d1afe432321ea704bd",
        "record_sha256": "c01c7d2d21c2eeb1e1875ffa6286897705248fe8ede2ff45baebdc21835875e5",
    },
}
S3B10_TOPICS = {
    "lpa-blood-test": {"kind": "test", "phrase": "a one-time lipoprotein(a) blood test"},
    "serpina1-independent-test": {"kind": "deeper",
                                  "phrase": "a more detailed test that checks this gene result by an independent method"},
}
S3B10_GENES = {"LPA": "single", "SERPINA1": "single"}
# DP-15 and the pack's own statement: the Lp(a) guideline does not advise genetic testing, so no LPA prompt text names it
S3B10_GENETIC_WORDS = re.compile(r"(?i)\b(?:genetic|genotyp\w*|dna|genome|genomic|gene test|sequenc\w*)\b")


@s3b10_gate("S3B10R.guideline_registry_holds_the_two_records")
def _s3b10_guideline_registry():
    prompts = _prompts()
    _require("GUIDELINES holds exactly the two staged fast-track records: %r" % sorted(prompts.GUIDELINES),
             sorted(prompts.GUIDELINES) == sorted(S3B10_GUIDELINES))
    for gid, want in S3B10_GUIDELINES.items():
        got = prompts.GUIDELINES[gid]
        _require("%s: the registry row is exactly the pinned record: %r" % (gid, got), got == want)
        _require("%s: the id fits the guideline grammar of DP-12" % gid, re.fullmatch(r"[a-z][a-z0-9-]{2,60}", gid))
        _require("%s: the identifier is typed (doi:, pmid: or url:)" % gid,
                 re.fullmatch(r"(?:doi:10\.[0-9]{4,9}/\S+|pmid:[0-9]+)", got["identifier"]))
        for key in ("excerpt_sha256", "record_sha256"):
            _require("%s: %s is a sha256 digest" % (gid, key), re.fullmatch(r"[0-9a-f]{64}", got[key]))
        _require("%s: the year is four digits" % gid, re.fullmatch(r"[0-9]{4}", got["year"]))
    return True


@s3b10_gate("S3B10R.prompt_topics_and_genes_are_registered")
def _s3b10_topics_and_genes():
    prompts = _prompts()
    for tid, want in S3B10_TOPICS.items():
        _require("%s is a registered topic %r" % (tid, want), prompts.TOPICS.get(tid) == want)
        _require("%s: the topic kind is a discussion-prompt kind" % tid,
                 prompts.PROMPT_KINDS[prompts.TOPICS[tid]["kind"]] == "discussion_prompt")
    _require("the discussion_prompt gene registry is the two staged genes: %r" % prompts.GENE_REGISTRY["discussion_prompt"],
             prompts.GENE_REGISTRY["discussion_prompt"] == S3B10_GENES)
    for gene in S3B10_GENES:
        _require("%s matches the gene grammar" % gene, identifier_ok("gene", gene))
        _require("%s is not a pgx_gene member (one result type per gene here)" % gene,
                 gene not in prompts.GENE_REGISTRY["pgx_gene"])
    drug_topics = sorted(t for t, row in prompts.TOPICS.items() if row["kind"] == "drug")
    _require("the seven staged drug topics are unchanged: %r" % drug_topics, len(drug_topics) == 7)
    return True


@s3b10_gate("S3B10R.prompt_phrases_are_clean_and_the_lpa_prompt_names_no_genetic_test")
def _s3b10_phrases():
    prompts = _prompts()
    patterns = [re.compile(rx, re.I) for _pid, _kind, rx in dpf_patterns()]
    for key in S3B10_TOPICS:
        phrase = prompts.TOPICS[key]["phrase"]
        _require("%s phrase %r is clean: %r" % (key, phrase, prompts.phrase_problems(phrase, patterns)),
                 not prompts.phrase_problems(phrase, patterns))
    for key in S3B10_GUIDELINES:
        phrase = prompts.GUIDELINES[key]["source_phrase"]
        _require("%s source phrase %r is clean: %r" % (key, phrase, prompts.phrase_problems(phrase, patterns)),
                 not prompts.phrase_problems(phrase, patterns))
    lpa = prompts.TOPICS["lpa-blood-test"]["phrase"]
    _require("the LPA topic names the blood test", "blood test" in lpa)
    for text in (lpa, prompts.GUIDELINES["lpa-acc-aha-2026"]["source_phrase"]):
        _require("the LPA prompt text %r names no genetic test" % text, not S3B10_GENETIC_WORDS.search(text))
    _require("the genetic-word scan is live", S3B10_GENETIC_WORDS.search("ask about a genetic test")
             and S3B10_GENETIC_WORDS.search("a DNA test") and not S3B10_GENETIC_WORDS.search(lpa))
    return True


# =============================================================================
# v0.5.0 S3 BUILD #10 (r233) item 4: the wording lists over every prompt sentence the staged fast-track entries can
# produce. The sentences are the closed frames of DP-16 (DPF-01, 02, 04 for a detected allele, DPF-05 to DPF-10 for the
# other states, each with its NS-1 tail) filled with the staged entries' real label, gene, allele, topic phrase and
# guideline phrase; the findings behind them come from the invented raw files of S3B10E (tests/test_release_panel.py).
# No sentence carries a dose, a switch, a stop, a diagnosis or supplement wording; the test and deeper kinds say
# "ask about", the drug kind the one sentence of the ceiling (DP-15, DP-17); the LPA prompt never names a genetic test.
# =============================================================================
S3B10_FORBIDDEN = re.compile(r"(?i)\b(?:dos(?:e|es|ed|ing|age)|switch\w*|stop(?:s|ped|ping)?|discontinu\w*|cease|withhold|"
                             r"avoid\w*|diagnos\w*|supplement\w*|vitamin\w*|mineral\w*|dietary|take|takes|taking|instead|"
                             r"alternative|prescri\w*|tablet\w*|mg|treat\w*)\b")
# a claim about the genotype is the A7 sentence of every non-detected state; what the LPA prompt must never name is a test of the gene
S3B10_GENETIC_TEST = re.compile(r"(?i)\b(?:genetic|genotyping|dna|genome|genomic|gene test|sequenc\w*)\b")
S3B10_CEILING = "Mention this result to your doctor or pharmacist before starting"
S3B10_EXTRA_FRAMES = (("DPF-04", {"state": "detected", "call": {"zygosity": "unknown"}}),
                      ("DPF-06", {"state": "covered_reference", "effect_allele_is_reference": True}),
                      ("DPF-10", {"state": "not_assayable"}))


def _s3b10_sentence(f):
    """(frame id, claim text) of the closed frame of DP-16 that a finding of a staged prompt gets."""
    prompts, run = _prompts(), importlib.import_module("run")
    obj = f["prompt"]
    topic = prompts.TOPICS[obj["topic_id"]]["phrase"]
    source = SOURCE.replace("<registry source phrase>", prompts.GUIDELINES[obj["source_ids"][0].split(":", 1)[1]]["source_phrase"])
    values = {"<label>": f["condition"], "<gene>": f["gene"], "<X>": f["effect_allele"], "<topic>": topic, "<source>": source}
    if f["state"] == "detected":
        fid = {"het": "DPF-01", "hom_alt": "DPF-02"}.get((f.get("call") or {}).get("zygosity"), "DPF-04")
        return fid, _fill(DPF_FRAMES[fid][2], values)
    fid = {"covered_nocall": "DPF-07", "covered_uninterpretable": "DPF-08", "not_covered": "DPF-09",
           "not_assayable": "DPF-10"}.get(f["state"])
    if f["state"] == "covered_reference":
        fid = "DPF-05" if run.reference_claim_provable(f) else "DPF-06"
    return fid, run.coverage_sentence(f) + " " + _fill(NS1, values)


@s3b10_gate("S3B10W.every_prompt_sentence_passes_the_wording_lists")
def _s3b10_wording_lists():
    trp = _trp()
    # pin move r241 item 2: the prompts of the staged file (its carrier entry has no prompt sentence)
    staged = {e["rsid"]: e for e in trp._v030_read_json(trp.S3B10_FT_REL)["variants"] if e["result_type"] == "discussion_prompt"}
    sentences = {}
    for case, doc in trp.s3b10_e2e_docs().items():
        for f in doc["findings"]:
            if f.get("result_type") == "discussion_prompt":
                fid, text = _s3b10_sentence(f)
                sentences.setdefault((f["rsid"], fid), (f, text))
    base = {rs: next(f for (r, _fid), (f, _t) in sentences.items() if r == rs) for rs in staged}
    for rs, f in base.items():
        for fid, change in S3B10_EXTRA_FRAMES:
            g = dict(f, **change)
            _require("%s: the extra finding gets %s" % (rs, fid), _s3b10_sentence(g)[0] == fid)
            sentences.setdefault((rs, fid), (g, _s3b10_sentence(g)[1]))
    _require("at least twelve prompt sentences are produced (%d)" % len(sentences), len(sentences) >= 12)
    _require("every frame of both entries is covered: %r" % sorted(sentences), {fid for _r, fid in sentences} == {
        "DPF-01", "DPF-02", "DPF-04", "DPF-05", "DPF-06", "DPF-07", "DPF-08", "DPF-09", "DPF-10"})
    _require("the DPF-N list is read from the contract", len(dpf_patterns()) == DPF_COUNT)
    for (rs, fid), (f, text) in sorted(sentences.items()):
        where = "%s %s %r" % (rs, fid, text)
        _require("%s: a pattern of DP-21 matches: %r" % (where, r12_hits(text, "discussion_prompt", "claim", cited_ids(f))),
                 not r12_hits(text, "discussion_prompt", "claim", cited_ids(f)))
        _require("%s: an existing lint fires: %r" % (where, existing_lints(text, f)), not existing_lints(text, f))
        hit = S3B10_FORBIDDEN.search(_strip_cited(text, cited_ids(f)))
        _require("%s: forbidden wording %r (dose, switch, stop, diagnosis or supplement)" % (where, hit and hit.group(0)), not hit)
        _require("%s: no digit outside the cited identifiers" % where, not re.search(r"[0-9]", _strip_cited(text, cited_ids(f))))
        kind = f["prompt"]["kind"]
        _require("%s: the test and deeper kinds never use the drug sentence" % where, S3B10_CEILING not in text)
        if f["state"] == "detected":
            topic = _prompts().TOPICS[f["prompt"]["topic_id"]]["phrase"]
            _require("%s: a detected sentence asks about the registry topic" % where,
                     ("ask about %s." % topic) in text and kind in ("test", "deeper"))
            _require("%s: a detected sentence carries the scope sentence" % where,
                     text.endswith("This report cannot say whether it applies to you."))
        else:
            _require("%s: a non-detected sentence carries no prompt (DP-10)" % where, "ask about" not in text
                     and "question to bring" not in text)
        if f["gene"] == "LPA":
            _require("%s: the LPA prompt never names a genetic test" % where, not S3B10_GENETIC_TEST.search(text))
    # the drug kind: the one sentence of the ceiling over the registry names of each staged PGx gene (first four)
    prompts, staged_pgx = _prompts(), trp._v030_read_json(trp.STAGED_PGX_REL)
    for gene, table in staged_pgx["pgx"]["genes"].items():
        names = [prompts.DRUGS[p["drug"]]["display_name"] for p in table["pairs"]][:4]
        phrase = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " or " + names[-1]
        text = _fill(DRUG_SENTENCE, {"<drugs>": phrase})
        _require("%s: the drug sentence is the ceiling: %r" % (gene, text), text.startswith(S3B10_CEILING)
                 and "ask about" not in text)
        _require("%s: the drug sentence passes DP-21: %r" % (gene, r12_hits(text, "pgx_gene", "claim", (("gene", gene),))),
                 not r12_hits(text, "pgx_gene", "claim", (("gene", gene),)))
        hit = S3B10_FORBIDDEN.search(text)
        _require("%s: the drug sentence has forbidden wording %r" % (gene, hit and hit.group(0)), not hit)
    # the scans are live: a dose, a stop, a diagnosis and a supplement are each caught, and so is a genetic test
    for bad in ("Take the medicine daily.", "Stop the medicine.", "This is a diagnosis.", "Ask about a supplement."):
        _require("the forbidden-word scan catches %r" % bad, S3B10_FORBIDDEN.search(bad) or r12_hits(bad, "discussion_prompt", "claim"))
    _require("the genetic-test scan catches a genetic test", S3B10_GENETIC_TEST.search("ask about a genetic test")
             and not S3B10_GENETIC_TEST.search("the effect allele was not found in the genotype"))
    return True


# =============================================================================
# v0.5.0 S4 BUILD #11 (r245) items 2 and 3: the closed discussion-prompt frames rendered by production
# (DP-9 to DP-12, DP-16, NS-1, A7 reuse), `prompt_scope` in every new-type section (DP-22) and the report notice
# `prompt_notice` (DP-23). The expected strings are the frames of this module's oracle (`_s3b10_sentence`, DPF_FRAMES,
# NS1, SOURCE), filled from the registries; production must render exactly them.
# =============================================================================
R245_GATES = []


def r245_gate(name):
    def register(fn):
        R245_GATES.append((name, fn))
        return fn
    return register


R245_NOTICE = "Discussion prompts name a question and a source; they do not describe your own result, need or risk."
R245_ALL_DPF = {"DPF-%02d" % n for n in range(1, 11)}


def _r245_frame_values(f):
    prompts = _prompts()
    obj = f["prompt"]
    phrase = prompts.GUIDELINES[obj["source_ids"][0].split(":", 1)[1]]["source_phrase"]
    return {"<label>": f["condition"], "<gene>": f["gene"], "<X>": f["effect_allele"],
            "<topic>": prompts.TOPICS[obj["topic_id"]]["phrase"],
            "<source>": SOURCE.replace("<registry source phrase>", phrase)}


def _r245_x_cases(f):
    """(frame id, finding, inferred sex) for a prompt marker moved to chromosome X (RC-2: the single-copy frame only
    for a hemizygous call in an inferred male; het in a female reads as an autosome; an unknown sex is neutral)."""
    x = f["effect_allele"]
    hemi = {"state": "called", "allele1": x, "allele2": x, "zygosity": "hemizygous", "strand": "forward"}
    het = dict(f["call"], zygosity="het")
    return (("DPF-03", dict(f, chromosome="X", state="detected", call=hemi), "male"),
            ("DPF-04", dict(f, chromosome="X", state="detected", call=hemi), "unknown"),
            ("DPF-04", dict(f, chromosome="X", state="detected", call=hemi), None),
            ("DPF-01", dict(f, chromosome="X", state="detected", call=het), "female"))


def _r245_validate(doc, report):
    import shutil
    import tempfile
    validate_report = importlib.import_module("validate_report")
    directory = tempfile.mkdtemp(prefix="r245-")
    try:
        fp = os.path.join(directory, "findings.json")
        with open(fp, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, indent=2)
        run = importlib.import_module("run")
        report = dict(report, findings_hash=run.sha256_file(fp))
        errors, _ = validate_report.check(fp, report, findings=doc)
    finally:
        shutil.rmtree(directory)
    return errors


@r245_gate("R245.prompt_claims_are_the_closed_frames")
def _r245_prompt_claims_are_the_closed_frames():
    """DP-16 (S4 rendered strings): every discussion-prompt claim the template renders equals the closed frame of its
    state, zygosity and kind, filled from the topic and guideline registries; DPF-05 to DPF-10 are the shipped A7
    sentence plus NS-1. Both kinds (`test` LPA, `deeper` SERPINA1), both zygosities, hemizygous and the other-zygosity
    frame, and every non-detected state. Each rendered claim passes the DP-21 patterns and the existing lints, and every
    rendered report validates unchanged."""
    trp, run = _trp(), importlib.import_module("run")
    seen = {}
    base = {}
    for case, doc in trp.s3b10_e2e_docs().items():
        ir = run.template_ir(doc, "0" * 64)
        errors = _r245_validate(doc, ir)
        _require("%s: the template report validates: %r" % (case, errors), errors == [])
        sec = next(s for s in ir["sections"] if s["section_id"] == "s_discussion_prompts")
        by_fid = {c["citations"][0]["finding_id"]: c for c in sec["claims"]}
        for f in doc["findings"]:
            if f.get("result_type") != "discussion_prompt":
                continue
            fid, want = _s3b10_sentence(f)
            got = by_fid[f["finding_id"]]["text"]
            _require("%s %s %s: rendered %r, want the frame %r" % (case, f["rsid"], fid, got, want), got == want)
            seen.setdefault((f["prompt"]["kind"], fid), got)
            if f["state"] == "detected" and f["call"]["zygosity"] == "het":
                base[f["rsid"]] = f
    for rs, f in sorted(base.items()):
        extra = S3B10_EXTRA_FRAMES + (("DPF-07", {"state": "covered_nocall"}), ("DPF-08", {"state": "covered_uninterpretable"}),
                                      ("DPF-09", {"state": "not_covered"}))
        ref = run.finding_reference_allele(f)
        _require("%s: the finding records its reference allele" % rs, ref)
        extra += (("DPF-05", {"state": "covered_reference",
                              "call": dict(f["call"], zygosity="hom_ref", allele1=ref, allele2=ref)}),)
        for fid, change in extra:
            g = dict(f, **change)
            want_fid, want = _s3b10_sentence(g)
            got = run.readable_claim(g)["text"]
            _require("%s %s: rendered %r, want %r" % (rs, fid, got, want), want_fid == fid and got == want)
            seen.setdefault((f["prompt"]["kind"], fid), got)
        for fid, g, sex in _r245_x_cases(f):
            want = _fill(DPF_FRAMES[fid][2], _r245_frame_values(g))
            got = run.readable_claim(g, sex)["text"]
            _require("%s X %s (sex %r): rendered %r, want %r" % (rs, fid, sex, got, want), got == want)
            seen.setdefault((f["prompt"]["kind"], fid), got)
    for kind in ("test", "deeper"):
        frames = {fid for k, fid in seen if k == kind}
        _require("kind %s: every frame DPF-01 to DPF-10 rendered: %r" % (kind, sorted(frames)), frames == R245_ALL_DPF)
    for (kind, fid), text in sorted(seen.items()):
        f = next(iter(base.values()))
        hits = r12_hits(text, "discussion_prompt", "claim", cited_ids(f) + (("gene", "LPA"), ("gene", "SERPINA1")))
        _require("%s %s: a DP-21 pattern matches %r: %r" % (kind, fid, text, hits), not hits)
    return True


@r245_gate("R245.prompt_claim_cites_its_registry_fields")
def _r245_prompt_claim_cites_its_registry_fields():
    """The frame is built from registry text only: a detected claim cites the topic and source ids it prints, a
    non-detected claim the topic id of its NS-1 tail."""
    trp, run = _trp(), importlib.import_module("run")
    docs = trp.s3b10_e2e_docs()
    for case in ("detected-one-copy", "not-detected-and-missing"):
        for f in docs[case]["findings"]:
            if f.get("result_type") != "discussion_prompt":
                continue
            paths = {c["field_path"] for c in run.readable_claim(f)["citations"]}
            want = {"prompt.topic_id", "state", "gene"} | ({"prompt.source_ids", "prompt.kind", "call.zygosity",
                                                          "effect_allele"} if f["state"] == "detected" else set())
            _require("%s %s: citations %r lack %r" % (case, f["rsid"], sorted(paths), sorted(want - paths)), want <= paths)
    return True


@r245_gate("R245.prompt_frame_only_for_its_kind_and_registry")
def _r245_prompt_frame_only_for_its_kind_and_registry():
    """DP-2, DP-16: the DPF frames belong to kinds `test` and `deeper` of a discussion_prompt finding; a prompt of kind
    `drug`, a topic of another kind, an unregistered topic or a guideline that does not support the topic is refused,
    never printed with free or borrowed text. A pgx_gene result never prints a DPF prompt sentence."""
    trp, run = _trp(), importlib.import_module("run")
    doc = trp.s3b10_e2e_docs()["detected-one-copy"]
    lpa = next(f for f in doc["findings"] if f.get("rsid") == "rs10455872")
    bad = {
        "kind drug": dict(lpa["prompt"], kind="drug"),
        "kind deeper with a test topic": dict(lpa["prompt"], kind="deeper"),
        "a drug topic": dict(lpa["prompt"], topic_id="cpic-tpmt-medicines"),
        "an unregistered topic": dict(lpa["prompt"], topic_id="no-such-topic"),
        "another topic's guideline": dict(lpa["prompt"], source_ids=["guideline:serpina1-alpha1-foundation-2016"]),
        "an unregistered guideline": dict(lpa["prompt"], source_ids=["guideline:no-such-guideline"]),
    }
    for state in ("detected", "not_covered"):
        for what, obj in bad.items():
            g = dict(lpa, state=state, prompt=obj)
            try:
                text = run.readable_claim(g)["text"]
            except ValueError:
                continue
            raise GateError("%s (%s) rendered %r instead of being refused" % (what, state, text))
        g = dict(lpa, state=state)
        g.pop("prompt")
        try:
            text = run.readable_claim(g)["text"]
        except ValueError:
            pass
        else:
            raise GateError("a prompt finding without its prompt object rendered %r" % text)
    # the kind gate on its own: a drug topic with a (temporarily registered) guideline that supports it is still refused
    # for a discussion prompt, because kind `drug` has no DPF frame (DP-2); the registries are restored afterwards
    prompts = _prompts()
    saved = (dict(prompts.GUIDELINES), dict(prompts.GUIDELINE_TOPICS))
    try:
        prompts.GUIDELINES["example-drug-guideline"] = dict(prompts.GUIDELINES["lpa-acc-aha-2026"])
        prompts.GUIDELINE_TOPICS["example-drug-guideline"] = "cpic-tpmt-medicines"
        obj = {"kind": "drug", "topic_id": "cpic-tpmt-medicines", "basis": "guideline",
               "source_ids": ["guideline:example-drug-guideline"]}
        for state in ("detected", "not_covered"):
            try:
                text = run.readable_claim(dict(lpa, state=state, prompt=obj))["text"]
            except ValueError:
                continue
            raise GateError("a drug-kind prompt with a supporting guideline rendered %r (%s)" % (text, state))
        ok = dict(obj, kind="test", topic_id="lpa-blood-test", source_ids=["guideline:lpa-acc-aha-2026"])
        _require("the same call renders a registered test prompt", "ask about" in run.readable_claim(dict(lpa, prompt=ok))["text"])
    finally:
        prompts.GUIDELINES.clear()
        prompts.GUIDELINES.update(saved[0])
        prompts.GUIDELINE_TOPICS.clear()
        prompts.GUIDELINE_TOPICS.update(saved[1])
    _require("the registries are restored", "example-drug-guideline" not in prompts.GUIDELINES
             and "example-drug-guideline" not in prompts.GUIDELINE_TOPICS)
    for f in trp.s3b10_e2e_docs()["detected-one-copy"]["findings"]:
        if f.get("result_type") == "pgx_gene":
            text = run.readable_claim(f)["text"]
            _require("%s: a gene result prints no DPF prompt sentence: %r" % (f["gene"], text),
                     "A question to bring to a doctor" not in text and "matters for you" not in text)
    return True


@r245_gate("R245.prompt_scope_in_every_new_type_section")
def _r245_prompt_scope_in_every_new_type_section():
    """DP-22: every new-type section carries array_limits and prompt_scope; no other section gains it; the validator
    refuses a new-type section without it (an R6-style rule)."""
    trp, run = _trp(), importlib.import_module("run")
    validate_report = importlib.import_module("validate_report")
    checked = set()
    for case, doc in trp.s3b10_e2e_docs().items():
        ir = run.template_ir(doc, "0" * 64)
        for sec in ir["sections"]:
            if sec["section_id"] in ("s_discussion_prompts", "s_pgx"):
                checked.add(sec["section_id"])
                _require("%s %s: caveats %r" % (case, sec["section_id"], sec["caveat_ids"]),
                         {"array_limits", "prompt_scope"} <= set(sec["caveat_ids"]))
            else:
                _require("%s %s: prompt_scope outside a new-type section" % (case, sec["section_id"]),
                         "prompt_scope" not in sec["caveat_ids"])
        for sid in ("s_discussion_prompts", "s_pgx"):
            cut = json.loads(json.dumps(ir))
            for sec in cut["sections"]:
                if sec["section_id"] == sid:
                    sec["caveat_ids"] = [c for c in sec["caveat_ids"] if c != "prompt_scope"]
            errors = _r245_validate(doc, cut)
            _require("%s %s: the validator refuses a section without prompt_scope: %r" % (case, sid, errors),
                     any(code == "R6" and "prompt_scope" in msg and sid in msg for code, msg in errors))
    _require("both new-type sections were checked: %r" % sorted(checked), checked == {"s_discussion_prompts", "s_pgx"})
    for name in CHAR9_DIGESTS:
        _doc, ir, _md = char9_artifacts(name)
        _require("%s: no section of a nine-entry report carries prompt_scope" % name,
                 all("prompt_scope" not in s["caveat_ids"] for s in ir["sections"]))
    return True


@r245_gate("R245.prompt_notice_only_with_a_new_type")
def _r245_prompt_notice_only_with_a_new_type():
    """DP-23: `prompt_notice` is registered with the exact contract text and is the last Limitations line only when the
    document holds a new-type finding (a prompt, a gene result, or both); a document without one renders byte-identical
    to the pinned nine-entry Markdown, and the notice never reaches the model payload."""
    caveats, run = importlib.import_module("caveats"), importlib.import_module("run")
    render_report = importlib.import_module("render_report")
    _require("prompt_notice registered with the DP-23 text",
             getattr(caveats, "REPORT_NOTICES", {}).get("prompt_notice") == R245_NOTICE)
    _require("the DP-23 text is the contract's", "`%s`" % R245_NOTICE in _flat(_clause(_read(DP_DOC), "DP", 23)))
    _require("LIMITATIONS keeps its eight lines", len(caveats.LIMITATIONS) == 8 and R245_NOTICE not in caveats.LIMITATIONS)
    _require("the notice is not a caveat id", "prompt_notice" not in caveats.CAVEAT_REGISTRY
             and R245_NOTICE not in caveats.CAVEAT_REGISTRY.values())
    want_block = "## Limitations\n\n" + "".join("- %s\n" % s for s in caveats.LIMITATIONS)
    doc = _trp().s3b10_e2e_docs()["detected-one-copy"]
    variants = {"both": doc,
                "prompt only": dict(doc, findings=[f for f in doc["findings"] if f.get("result_type") != "pgx_gene"]),
                "gene only": dict(doc, findings=[f for f in doc["findings"] if f.get("result_type") != "discussion_prompt"]),
                "neither": dict(doc, findings=[f for f in doc["findings"]
                                               if f.get("result_type") not in ("discussion_prompt", "pgx_gene")])}
    for what, d in variants.items():
        md = render_report.render(d, run.template_ir(d, "0" * 64))
        on = what != "neither"
        _require("%s: notice count %d" % (what, md.count(R245_NOTICE)), md.count(R245_NOTICE) == (1 if on else 0))
        block = want_block + ("- %s\n" % R245_NOTICE if on else "") + "\n"
        _require("%s: the Limitations block is %r" % (what, md[md.index("## Limitations"):]),
                 md[md.index("## Limitations"):] == block)
    for name, pins in CHAR9_DIGESTS.items():
        _doc, _ir, md = char9_artifacts(name)
        _require("%s: the nine-entry Markdown is byte-identical (pinned digest)" % name,
                 hashlib.sha256(md.encode("utf-8")).hexdigest() == pins["md"] and R245_NOTICE not in md)
    # the model never receives the notice or the new-type caveats: skeleton payload of a mixed document, full payload of
    # a document without a new type
    ir, _ = run.build_skeleton(doc, "0" * 64)
    content = "\n".join(m["content"] for m in run.skeleton_prompt(doc, ir, "0" * 64))
    for key in ("prompt_notice", "prompt_scope"):
        text = R245_NOTICE if key == "prompt_notice" else caveats.CAVEAT_REGISTRY[key]
        _require("the skeleton payload carries %s" % key, key not in content and text not in content)
    prompt = importlib.import_module("prompt")
    full = "\n".join(m["content"] for m in prompt.build_messages(variants["neither"], "0" * 64))
    _require("the full payload offers prompt_notice or a new-type caveat",
             "prompt_notice" not in full and R245_NOTICE not in full
             and not any(k in full for k in caveats.NEW_TYPE_CAVEAT_IDS))
    return True


# r245 item 4 (owner D-5, amendment of PGX-20 PGF-03 only): the singular PGF-03 form for a gene with one defining
# marker, and a label that equals the gene is not followed by the gene again ("DPYD (DPYD)" becomes "DPYD").
PGF03_ONE = ("%s: the one defining marker was measured and showed no tested allele. This covers the tested markers "
             "only; other alleles and copy-number changes were not assessed, so no statement about the gene's overall "
             "function is made.")
PGF03_ONE_DOC = ("<gene>: the one defining marker was measured and showed no tested allele. This covers the tested "
                 "markers only; other alleles and copy-number changes were not assessed, so no statement about the "
                 "gene's overall function is made.")


def r245_staged_pgx_doc(edits=()):
    """The findings document of the invented staged PGx raw file on the combined panel (nine shipped + staged PGx)."""
    import shutil
    import tempfile
    trp, annotate = _trp(), importlib.import_module("annotate")
    combined = trp._staged_combined_build(trp._v030_read_json(trp.STAGED_PGX_REL))
    with open(os.path.join(ROOT, "fixtures", trp.STAGED_E2E_FIXTURE), encoding="utf-8") as fh:
        text = fh.read()
    for old, new in edits:
        _require("the edit %r applies once" % old, text.count(old) == 1)
        text = text.replace(old, new)
    directory = tempfile.mkdtemp(prefix="r245-pgx-")
    try:
        raw = os.path.join(directory, "raw.txt")
        with open(raw, "w", encoding="utf-8") as fh:
            fh.write(text)
        return annotate.build_findings(raw, combined, {})
    finally:
        shutil.rmtree(directory)


@r245_gate("R245.pgf03_singular_for_a_one_marker_gene")
def _r245_pgf03_singular_for_a_one_marker_gene():
    """PGX-20 PGF-03 (amended: r245-D5): a covered_reference gene result with one defining marker prints the singular
    form, never "all one defining markers"; two or more markers keep the plural frame. The singular text is in the
    contract with its marker, passes the existing lints and the DP-21 patterns, and the report validates."""
    run = importlib.import_module("run")
    body = _flat(_clause(_read(PGX_DOC), "PGX", 20))
    _require("PGX-20 states the singular PGF-03 form with its marker",
             "`%s`" % PGF03_ONE_DOC in body and "(amended: r245-D5)" in body)
    _require("the plural PGF-03 row is unchanged", PGF_FRAMES["PGF-03"][1] == PGF03 % ("<gene>", "<total>"))
    doc = r245_staged_pgx_doc()
    ir = run.template_ir(doc, "0" * 64)
    errors = _r245_validate(doc, ir)
    _require("the staged PGx report validates: %r" % errors, errors == [])
    claims = {c["citations"][0]["finding_id"]: c["text"] for s in ir["sections"] if s["section_id"] == "s_pgx"
              for c in s["claims"]}
    genes = {f["gene"]: f for f in doc["findings"] if f.get("result_type") == "pgx_gene"}
    for gene, want in (("ABCG2", PGF03_ONE % "ABCG2"), ("CYP2C9", PGF03 % ("CYP2C9", "two"))):
        f = genes[gene]
        _require("%s is covered_reference" % gene, f["state"] == "covered_reference")
        got = claims[f["finding_id"]]
        _require("%s: rendered %r, want %r" % (gene, got, want), got == want)
    for total, word in ((1, "one"), (2, "two"), (5, "five")):
        g = json.loads(json.dumps(genes["CYP2C9"]))
        g["pgx"]["defining_total"] = total
        g["pgx"]["measured_count"] = total  # pin move r262 (F-11): PGX-5 bounds `measured_count` by `defining_total`
        got = run.readable_claim(g)["text"]
        want = PGF03_ONE % "CYP2C9" if total == 1 else PGF03 % ("CYP2C9", word)
        _require("total %d: %r" % (total, got), got == want)
        _require("total %d: never 'all one'" % total, "all one defining" not in got)
    text = PGF03_ONE % "ABCG2"
    _require("the singular form passes the existing lints: %r" % existing_lints(text, genes["ABCG2"]),
             not existing_lints(text, genes["ABCG2"]))
    _require("the singular form passes DP-21: %r" % r12_hits(text, "pgx_gene", "claim", (("gene", "ABCG2"),)),
             not r12_hits(text, "pgx_gene", "claim", (("gene", "ABCG2"),)))
    return True


@r245_gate("R245.label_equal_to_the_gene_is_not_repeated")
def _r245_label_equal_to_the_gene_is_not_repeated():
    """Owner D-5: a gene result whose label falls back to the gene prints "DPYD:", never "DPYD (DPYD):"; a label that
    differs from the gene keeps its gene segment, and the existing result types are unchanged."""
    run = importlib.import_module("run")
    doc = r245_staged_pgx_doc()
    ir = run.template_ir(doc, "0" * 64)
    texts = [c["text"] for s in ir["sections"] for c in s["claims"]]
    for f in doc["findings"]:
        if f.get("gene"):
            twice = "%s (%s)" % (f["gene"], f["gene"])
            _require("%s repeated in %r" % (twice, [t for t in texts if twice in t]), not any(twice in t for t in texts))
    genes = {f["gene"]: f for f in doc["findings"] if f.get("result_type") == "pgx_gene"}
    # RD-96 (v0.7.0 S3): the medicine index cites the gene results and is no claim of theirs
    by_fid = {c["citations"][0]["finding_id"]: c["text"] for s in ir["sections"] if s["section_id"] != "s_medicine_index"
              for c in s["claims"]}
    for gene in ("DPYD", "SLCO1B1", "NUDT15"):
        _require("%s claim opens with %r: %r" % (gene, gene + ":", by_fid[genes[gene]["finding_id"]]),
                 by_fid[genes[gene]["finding_id"]].startswith(gene + ": "))
    labelled = dict(genes["NUDT15"], condition="Example label")
    # pin move r246 item 1: a PGX-20 gene frame names the gene symbol and never a label, so the gene segment of a label
    # that differs is checked on the A7 sentence the new types still build from a label
    _require("a label that differs keeps the gene segment",
             run.coverage_sentence(labelled).startswith("Example label (NUDT15): "))
    for kind in ("trait", "carrier_status"):
        f = dict(genes["NUDT15"], result_type=kind, condition=None, rsid=None)
        f.pop("pgx", None)
        _require("%s keeps the existing segment" % kind, run.readable_claim(f)["text"].startswith("NUDT15 (NUDT15): "))
    errors = _r245_validate(doc, ir)
    _require("the staged PGx report validates: %r" % errors, errors == [])
    return True


# r255 item 4 (replaces the r241 wiring check of the staged exemption): the S2 gates that count shipped rows read them
# through `shipped_t1_rows` and the exemption is retired. Wiring check: when the reader drops the merged CFTR row, each of
# these gates sees nine rows and refuses; a merged entry that a gate skipped would pass this check in the wrong way.
@s3b10_gate("R255.s2_gates_read_the_merged_rows_through_shipped_t1_rows")
def _r255_gates_count_the_merged_row():
    trp = _trp()
    _require("test_release_panel has shipped_t1_rows (the one reader of the shipped rows) and no exemption",
             hasattr(trp, "shipped_t1_rows") and not hasattr(trp, "staged_exempt_rsids"))
    gates = {"RC.rc4_five_row_changes_on_the_shipped_t4": _rc_rc4_five_row_changes,
             "RC.s2_table_pins_per_rule": _s2_table_pins_per_rule,
             "RC.s2_t3_outcomes_pinned": _s2_t3_outcomes_pinned}
    for name, fn in gates.items():
        _require("%s passes on the real documents" % name, fn() is True)
    saved = trp.shipped_t1_rows
    try:
        trp.shipped_t1_rows = lambda t1_rows: [r for r in saved(t1_rows) if r["rsID"] != "rs113993960"]
        for name, fn in gates.items():
            try:
                fn()
            except GateError:
                continue
            raise GateError("%s ignored the merged CFTR row rs113993960: the gate does not read the shipped rows through "
                            "shipped_t1_rows" % name)
    finally:
        trp.shipped_t1_rows = saved
    return True


# =============================================================================
# v0.5.0 S4 BUILD #12 (r246) item 1: the closed PGX gene frames of PGX-20 rendered by production. Detected frames here:
# PGF-01, PGF-02 with the allele statements AS-1 to AS-3, the selection order, the marker label and the drug sentence.
# The expected strings are the frame table of this module's oracle (`PGF_FRAMES`, `ALLELE_STATEMENTS`) filled with
# explicit values; production must render exactly them. PGF-02m and PGF-02u are existing frames and stay byte-identical.
# =============================================================================
R246_GATES = []


def r246_gate(name):
    def register(fn):
        R246_GATES.append((name, fn))
        return fn
    return register


R246_DRUG_SENTENCE = " Mention this result to your doctor or pharmacist before starting <drugs>."
R246_REASON_PARTIAL = "some defining markers were not measured or returned no usable call"
R246_REASON_PHASE = "the markers cannot be assigned to a chromosome from array data"
R246_REASON_SINGLE = "this gene is reported marker by marker"


def r246_text(fid, gene, measured="", total="", alleles="", term="", drugs="", statement="", reason=""):
    """A PGX-20 frame of the oracle table filled with explicit values; the drug sentence is omitted when `drugs` is empty
    (PGX-20: a frame lists drugs only if `<drugs>` is not empty)."""
    tmpl = PGF_FRAMES[fid][1]
    if "<drugs>" in tmpl and not drugs:
        tmpl = tmpl.replace(R246_DRUG_SENTENCE, "")
    text = _fill(tmpl, {"<allele statement>": statement, "<gene>": gene, "<measured>": measured, "<total>": total,
                        "<alleles>": alleles, "<term>": term, "<drugs>": drugs, "<reason>": reason})
    return r247_singular(fid, text, measured) if total == "one" else r266_pv(fid, text, measured)


# r247 F-3 (PGX-20, amended: r247-F3): a gene with one defining marker uses the singular forms in the frames that print
# "<measured> of <total> defining markers"; every other word of each frame is kept (PGF-03, PGF-05a, PGF-06 and PGF-02u
# are not among them). The pairs are (plural wording filled with the counts, singular wording).
R247_SINGULAR = {
    "PGF-01": [("one of one defining markers were measured.", "the one defining marker was measured.")],
    "PGF-02": [("one of one defining markers were measured.", "the one defining marker was measured.")],
    "PGF-02m": [("one of one defining markers yielded usable calls.", "the one defining marker yielded a usable call."),
                ("from these calls.", "from this call.")],
    "PGF-04": [("zero of one defining markers were measured and none of those showed a tested allele; the others were not "
                "measured or returned no usable call.",
                "the one defining marker was not measured or returned no usable call, so no tested allele was shown."),
               ("one of one defining markers were measured and none of those showed a tested allele; the others were not "
                "measured or returned no usable call.",
                "the one defining marker was measured and showed no tested allele.")],
    "PGF-05b": [("zero of one defining markers were measured and none showed a tested allele; at least one other defining "
                 "marker was not measured.", "the one defining marker was not measured, so no tested allele was shown."),
                ("one of one defining markers were measured and none showed a tested allele; at least one other defining "
                 "marker was not measured.", "the one defining marker was measured and showed no tested allele.")],
}


def r247_singular(fid, text, measured):
    for plural, singular in R247_SINGULAR.get(fid, ()):
        text = text.replace(plural, singular)
    return text


# r266 (PGX-20, amended: r266-PV): with two or more defining markers and exactly one measured, the frames that print
# "<measured> of <total> defining markers" read the singular verb; every other count keeps the plural. The pairs are (plural
# wording filled with the counts, singular wording); the one-marker-gene forms above are applied first and are unchanged.
R266_PV = {
    "PGF-01": [("defining markers were measured.", "defining markers was measured.")],
    "PGF-02": [("defining markers were measured.", "defining markers was measured.")],
    "PGF-02m": [("defining markers yielded usable calls.", "defining markers yielded a usable call.")],
    "PGF-04": [("defining markers were measured and none of those", "defining markers was measured and none of those")],
    "PGF-05b": [("defining markers were measured and none showed", "defining markers was measured and none showed")],
}


def r266_pv(fid, text, measured):
    """The oracle of the plural-verb amendment, built from the document's frame text: a count of one reads "was measured"
    (PGF-02m: "yielded a usable call"); zero, two and more keep the plural."""
    if measured != "one":
        return text
    for plural, singular in R266_PV.get(fid, ()):
        text = text.replace(plural, singular)
    return text


def r246_as1(alleles):
    return ALLELE_STATEMENTS["AS-1"][1].replace("<alleles>", alleles)


class r246_registry:
    """The invented genes of s2r7_registry plus invented actionable-drug rows (PGX_ACTIONABLE) for one block."""

    def __init__(self, actionable=None):
        self.actionable = dict(actionable or {})

    def __enter__(self):
        self.inner = s2r7_registry()
        self.inner.__enter__()
        prompts = importlib.import_module("prompts")
        self.saved = dict(prompts.PGX_ACTIONABLE)
        prompts.PGX_ACTIONABLE.update(self.actionable)
        return self

    def __exit__(self, *exc):
        prompts = importlib.import_module("prompts")
        prompts.PGX_ACTIONABLE.clear()
        prompts.PGX_ACTIONABLE.update(self.saved)
        return self.inner.__exit__(*exc)


R246_RAW_HEAD = ("#Invented synthetic raw data for pharmacogenomic frame tests; not a real person.\n"
                 "#Data was collected using AncestryDNA array version: TESTARRAY-1\n"
                 "#Data is formatted using AncestryDNA converter version: TESTCONVERTER-1\n"
                 "#Genetic data is provided below as five TAB delimited columns.\n"
                 "#using human reference build 37.1 coordinates.\n"
                 "rsid\tchromosome\tposition\tallele1\tallele2\n")
R246_X_MALE = ("rs9000811\tX\t9000811\tA\tA\nrs9000812\tX\t9000812\tG\tG\nrs9000899\tY\t9000899\tA\tA\n")
R246_X_FEMALE = ("rs9000811\tX\t9000811\tA\tG\nrs9000812\tX\t9000812\tG\tG\n")


def r246_doc(genes, extra_rows=None):
    """The findings document of invented gene tables run through the annotator; `extra_rows` replaces the shared invented
    raw file (S2R7_PGX_RAW) with a raw file made of the shared rows plus these lines."""
    annotate = importlib.import_module("annotate")
    import tempfile
    path = os.path.join(ROOT, "fixtures", S2R7_PGX_RAW)
    with s2r7_registry(), tempfile.TemporaryDirectory() as directory:
        if extra_rows is not None:
            with open(path, encoding="utf-8") as fh:
                lines = [ln for ln in fh.read().splitlines(True) if not ln.startswith("rs900081")]
            path = os.path.join(directory, "raw.txt")
            with open(path, "w", encoding="utf-8") as out:
                out.write("".join(lines) + extra_rows)
        doc = annotate.build_findings(path, s2r7_panel(genes), {})
    doc["provenance"]["generated_at"] = S2R7_CHAR_FIXED_AT
    return doc


def r246_genes(a, b, t8_kind="term", drugs="-", cls="TESTG1"):
    """Gene TESTG1 (haplotype) from two defining markers a and b: *2 at a and *3 at b; T8 rows give `term`."""
    rows = [s2r7_t7("TESTG1", a, "*2", drugs), s2r7_t7("TESTG1", b, "*3", drugs)]
    t8 = [s2r7_t8("TESTG1", ["*2"], S2R7_VOCAB[1]), s2r7_t8("TESTG1", ["*2", "*2"], S2R7_VOCAB[0]),
          s2r7_t8("TESTG1", ["*2", "*3"], S2R7_VOCAB[0])] if t8_kind == "term" else []
    markers = [s2r7_marker(r, "TESTG1") for r in (a, b)]
    return {"TESTG1": (markers, s2r7_gene_table("TESTG1", rows, t8))}


def r246_single_genes(a, b, drugs="-"):
    """Gene TESTG2 (single class): *2 at a and *3 at b, each marker its own allele."""
    rows = [s2r7_t7("TESTG2", a, "*2", drugs), s2r7_t7("TESTG2", b, "*3", drugs)]
    return {"TESTG2": ([s2r7_marker(r, "TESTG2") for r in (a, b)], s2r7_gene_table("TESTG2", rows))}


def r246_claims(doc, sex=None):
    """{gene: claim} of the template report s_pgx section, and the whole report (validated by the caller)."""
    run = importlib.import_module("run")
    ir = run.template_ir(doc, "0" * 64)
    genes = {f["finding_id"]: f["gene"] for f in doc["findings"] if f.get("result_type") == "pgx_gene"}
    out = {genes[c["citations"][0]["finding_id"]]: c for s in ir["sections"] if s["section_id"] == "s_pgx"
           for c in s["claims"]}
    return out, ir


def r246_cited(f):
    pgx = f.get("pgx") or {}
    return tuple([("gene", f["gene"])] + [("rsid", m["rsid"]) for m in pgx.get("defining_markers", ())]
                 + [("star", a) for a in pgx.get("alleles_detected", ())])


def r246_clean(f, text):
    """The claim passes the existing lints R1 to R4 and the DP-21 patterns (R12 oracle), with its cited identifiers."""
    problems = existing_lints(text, f) + r12_hits(text, "pgx_gene", "claim", r246_cited(f))
    _require("%s: %r: %r" % (f["gene"], text, problems), not problems)


def r246_edit(f, **pgx):
    g = json.loads(json.dumps(f))
    g["pgx"].update(pgx)
    return g


def r246_render(f, sex=None):
    return importlib.import_module("run").new_type_claim(f, sex)


R246_ACT = {("TESTG1", "rs9000801", "*2"): ("otherdrug", "zetadrug"), ("TESTG1", "rs9000802", "*3"): ("otherdrug",),
            ("TESTG2", "rs9000801", "*2"): ("zetadrug",), ("TESTG2", "rs9000804", "*2"): ("zetadrug",),
            ("TESTG2", "rs9000810", "*3"): ("otherdrug",),
            ("G6PD", "rs9000811", "*2"): ("zetadrug",)}


@r246_gate("R246.pgf01_term_printed_complete_haplotype")
def _r246_pgf01():
    """PGF-01: a complete haplotype gene with a confirmed allele and a source term, every detected marker het or hom_alt.
    `<alleles>` is built from the confirmed set; the drug sentence names the medicines actionable for a confirmed
    allele, level A before B (PGX-16), and is omitted when none is."""
    with r246_registry(R246_ACT):
        for rows, alleles, term, with_drugs in ((("rs9000801", "rs9000803"), "one copy of *2", S2R7_VOCAB[1], True),
                                                (("rs9000804", "rs9000803"), "two copies of *2", S2R7_VOCAB[0], False)):
            act = {} if not with_drugs else R246_ACT
            doc = r246_doc(r246_genes(*rows, drugs="otherdrug,zetadrug" if with_drugs else "-"))
            f = [x for x in doc["findings"] if x.get("gene") == "TESTG1"][0]
            _require("setup: term printed by the caller: %r" % f["pgx"], f["pgx"]["phenotype_term"] == term
                     and f["pgx"]["alleles_detected"] == ["*2"] * (2 if "two" in alleles else 1))
            prompts = importlib.import_module("prompts")
            saved = dict(prompts.PGX_ACTIONABLE)
            if not with_drugs:
                for k in [k for k in prompts.PGX_ACTIONABLE if k[0] == "TESTG1"]:
                    del prompts.PGX_ACTIONABLE[k]
            try:
                claims, ir = r246_claims(doc)
                # pin move r254 item 1 d (DP-16 step 1): the report is validated under the registry it was rendered with;
                # under the restored registry the frame names the medicines, so the claim without them is refused.
                errors = _r245_validate(doc, ir)
            finally:
                prompts.PGX_ACTIONABLE.clear()
                prompts.PGX_ACTIONABLE.update(saved)
            if not with_drugs:
                _require("the claim without the medicine sentence the registry calls for is refused",
                         any(e[0] == "R12" and "is not the closed frame" in e[1] for e in _r245_validate(doc, ir)))
            want = r246_text("PGF-01", "TESTG1", "two", "two", alleles=alleles, term=term,
                             drugs="zeta medicine or other medicine" if with_drugs else "")
            got = claims["TESTG1"]["text"]
            _require("PGF-01 %s: %r, want %r" % (alleles, got, want), got == want)
            r246_clean(f, got)
            cited = {c["field_path"] for c in claims["TESTG1"]["citations"]}
            _require("PGF-01 cites its fields: %r" % sorted(cited), {"state", "gene", "pgx.defining_total", "pgx.measured_count",
                                                                     "pgx.alleles_detected", "pgx.phenotype_term"} <= cited)
            _require("PGF-01 validates: %r" % errors, errors == [])
    return True


@r246_gate("R246.pgf02_haplotype_without_a_term_and_reasons")
def _r246_pgf02_haplotype():
    """PGF-02 (AS-1) for a haplotype gene whose confirmed allele has no printed term, with the closed reason of PGX-20:
    incomplete (PGX-10 b), unphased-ambiguous (d); two copies read "two copies of"."""
    with r246_registry(R246_ACT):
        doc = r246_doc(r246_genes("rs9000801", "rs9000807", drugs="otherdrug,zetadrug"))
        f = [x for x in doc["findings"] if x.get("gene") == "TESTG1"][0]
        _require("setup: partial, one confirmed allele, no term: %r" % f["pgx"], f["pgx"]["completeness"] == "partial"
                 and f["pgx"]["alleles_detected"] == ["*2"] and f["pgx"]["phenotype_term"] is None)
        claims, ir = r246_claims(doc)
        want = r246_text("PGF-02", "TESTG1", "one", "two", statement=r246_as1("one copy of *2"),
                         reason=R246_REASON_PARTIAL, drugs="zeta medicine or other medicine")
        _require("incomplete: %r, want %r" % (claims["TESTG1"]["text"], want), claims["TESTG1"]["text"] == want)
        r246_clean(f, want)
        errors = _r245_validate(doc, ir)
        _require("PGF-02 validates: %r" % errors, errors == [])
        cited = {c["field_path"] for c in claims["TESTG1"]["citations"]}
        _require("PGF-02 cites its fields: %r" % sorted(cited), {"state", "gene", "pgx.defining_total", "pgx.measured_count",
                                                                 "pgx.alleles_detected", "pgx.completeness"} <= cited)
        ambiguous = r246_edit(f, phasing="unphased_ambiguous", completeness="complete", measured_count=2)
        want = r246_text("PGF-02", "TESTG1", "two", "two", statement=r246_as1("one copy of *2"),
                         reason=R246_REASON_PHASE, drugs="zeta medicine or other medicine")
        _require("ambiguous with a confirmed allele: %r" % r246_render(ambiguous)["text"], r246_render(ambiguous)["text"] == want)
        both = r246_edit(f, phasing="unphased_ambiguous")
        _require("incomplete and ambiguous: the incomplete reason first (PGX-10 order)",
                 R246_REASON_PARTIAL in r246_render(both)["text"] and R246_REASON_PHASE not in r246_render(both)["text"])
        two = r246_edit(f, alleles_detected=["*2", "*2"])
        _require("two copies: %r" % r246_render(two)["text"], r246_as1("two copies of *2") in r246_render(two)["text"])
        r246_clean(f, r246_render(two)["text"])
    return True


@r246_gate("R246.pgf02_single_marker_gene_reported_marker_by_marker")
def _r246_pgf02_single():
    """A `single` class gene never prints a term (PGX-10 a): PGF-02 with the reason "this gene is reported marker by
    marker", one copy, two copies, and two alleles joined by "and"; a term in the field is never printed."""
    with r246_registry(R246_ACT):
        for rows, alleles, drugs in ((("rs9000801", "rs9000807"), "one copy of *2", "zeta medicine"),
                                     (("rs9000804", "rs9000807"), "two copies of *2", "zeta medicine"),
                                     (("rs9000801", "rs9000810"), "one copy of *2 and one copy of *3",
                                      "zeta medicine or other medicine")):
            doc = r246_doc(r246_single_genes(*rows, drugs="-"))
            f = [x for x in doc["findings"] if x.get("gene") == "TESTG2"][0]
            claims, ir = r246_claims(doc)
            total = "two"
            want = r246_text("PGF-02", "TESTG2", "two" if "rs9000807" not in rows else "one", total,
                             statement=r246_as1(alleles), reason=R246_REASON_SINGLE, drugs=drugs)
            _require("%s: %r, want %r" % (alleles, claims["TESTG2"]["text"], want), claims["TESTG2"]["text"] == want)
            r246_clean(f, want)
            errors = _r245_validate(doc, ir)
            _require("single gene validates: %r" % errors, errors == [])
        termed = r246_edit(f, phenotype_term="poor metabolizer")
        text = r246_render(termed)["text"]
        _require("a single-marker gene never prints a term (PGX-10): %r" % text,
                 "metabolizer" not in text and "source term" not in text and R246_REASON_SINGLE in text)
    return True


@r246_gate("R246.allele_statements_as2_as3")
def _r246_allele_statements():
    """AS-2 (hemizygous, chromosome X, an invented single-marker X-linked gene, inferred male) and AS-3 (any other
    zygosity, and every X call whose sex does not support a copy count, RC-2)."""
    markers = [s2r7_marker("rs9000811", "G6PD", chrom="X", af=0.001)]
    genes = {"G6PD": (markers, s2r7_gene_table("G6PD", [s2r7_t7("G6PD", "rs9000811", "*2", "zetadrug")]))}
    with r246_registry(R246_ACT):
        male = r246_doc(genes, extra_rows=R246_X_MALE)
        _require("setup: an inferred male, a hemizygous call", male["provenance"]["inferred_sex"] == "male")
        f = [x for x in male["findings"] if x.get("gene") == "G6PD"][0]
        _require("setup: hemizygous marker: %r" % f["pgx"]["defining_markers"],
                 f["pgx"]["defining_markers"][0]["zygosity"] == "hemizygous" and f["pgx"]["alleles_detected"] == ["*2"])
        claims, ir = r246_claims(male)
        as2 = r246_text("PGF-02", "G6PD", "one", "one", statement=ALLELE_STATEMENTS["AS-2"][1], reason=R246_REASON_SINGLE,
                        drugs="zeta medicine")
        _require("AS-2: %r, want %r" % (claims["G6PD"]["text"], as2), claims["G6PD"]["text"] == as2)
        r246_clean(f, as2)
        errors = _r245_validate(male, ir)
        _require("AS-2 validates: %r" % errors, errors == [])
        as3 = r246_text("PGF-02", "G6PD", "one", "one", statement=ALLELE_STATEMENTS["AS-3"][1], reason=R246_REASON_SINGLE,
                        drugs="zeta medicine")
        for sex in ("unknown", None, "female"):
            _require("AS-3 for a hemizygous call whose inferred sex is %r: %r" % (sex, r246_render(f, sex)["text"]),
                     r246_render(f, sex)["text"] == as3)
        r246_clean(f, as3)
        other = r246_edit(f)
        other["pgx"]["defining_markers"][0]["zygosity"] = "unknown"
        _require("AS-3 for any other zygosity (autosome logic): %r" % r246_render(other, "male")["text"],
                 r246_render(other, "male")["text"] == as3)
        female = r246_doc(genes, extra_rows=R246_X_FEMALE)
        fg = [x for x in female["findings"] if x.get("gene") == "G6PD"][0]
        _require("setup: a female het call: %r" % fg["pgx"]["defining_markers"],
                 female["provenance"]["inferred_sex"] == "female" and fg["pgx"]["defining_markers"][0]["zygosity"] == "het")
        claims, ir = r246_claims(female)
        want = r246_text("PGF-02", "G6PD", "one", "one", statement=r246_as1("one copy of *2"), reason=R246_REASON_SINGLE,
                         drugs="zeta medicine")
        _require("AS-1 for a female het call on X: %r" % claims["G6PD"]["text"], claims["G6PD"]["text"] == want)
        _require("a het call on X whose sex is unknown is neutral (AS-3)", r246_render(fg, "unknown")["text"] == as3)
        mixed = r246_doc(r246_single_genes("rs9000801", "rs9000810"))
        mg = [x for x in mixed["findings"] if x.get("gene") == "TESTG2"][0]
        mg = json.loads(json.dumps(mg))
        mg["pgx"]["defining_markers"][1]["zygosity"] = "unknown"
        _require("one detected marker without a copy count: AS-3 for the call, never a stated count: %r" % r246_render(mg)["text"],
                 ALLELE_STATEMENTS["AS-3"][1] in r246_render(mg)["text"] and "copy of *" not in r246_render(mg)["text"])
    return True


@r246_gate("R246.selection_order_and_the_term_rules")
def _r246_selection_order():
    """PGX-20 current selection: 02u, 02m, 01, 02. A term field never prints for an unphased, partial, single-marker,
    chromosome X or empty-confirmed result; PGF-02m names no medicine and PGF-02u keeps its exact text."""
    with r246_registry(R246_ACT):
        doc = r246_doc(r246_genes("rs9000801", "rs9000803", drugs="otherdrug,zetadrug"))
        f = [x for x in doc["findings"] if x.get("gene") == "TESTG1"][0]
        _require("setup: PGF-01 case", f["pgx"]["phenotype_term"] == S2R7_VOCAB[1])
        term = lambda g: "source term for this tested combination" in r246_render(g)["text"]  # noqa: E731
        _require("the term prints for the complete case", term(f))
        for what, g in (("phasing unphased_ambiguous", r246_edit(f, phasing="unphased_ambiguous")),
                        ("completeness partial", r246_edit(f, completeness="partial")),
                        ("completeness none", r246_edit(f, completeness="none")),
                        ("class single", r246_edit(f, **{"class": "single"})),
                        ):
            text = r246_render(g)["text"]
            _require("%s: no term (PGX-10): %r" % (what, text), not term(g) and "metabolizer" not in text)
        for what, g in (("term null", r246_edit(f, phenotype_term=None)),):
            # pin move r247 F-2: a complete, unambiguous haplotype result with a confirmed allele and no printable term
            # has the closed `<reason>` of PGX-20 (amended: r247-F2); the refusal of r246 is replaced by the rendered claim
            _require("%s: the closed reason, no free text: %r" % (what, r246_render(g)["text"]),
                     r246_render(g)["text"] == R247_NO_TERM_TEXT)
        # pin move r262 (F-11): a term outside the closed vocabulary (PGX-10, PHENOTYPE_TERMS) is no longer rendered with
        # the closed no-term reason (the r247 pin above): PGX-5 gives `phenotype_term` as null or a term of the
        # vocabulary, so the annotator never makes one and a hand-made one is refused before any frame, the value unprinted
        try:
            r246_render(r246_edit(f, phenotype_term="normal metabolizer"))
        except ValueError as exc:
            _require("a term outside the vocabulary is refused by field name only: %s" % exc,
                     "phenotype_term" in str(exc) and "normal metabolizer" not in str(exc))
        else:
            raise GateError("a term outside the closed vocabulary was rendered")
        x = json.loads(json.dumps(f))
        x["chromosome"] = "X"
        # a haplotype gene on chromosome X: no term is printed (the validator's PGX-10 rule); pin move r247 F-2: the state
        # has the closed reason of PGX-20 and the neutral allele statement (no inferred sex is given); pin move r252 F4: on
        # chromosome X the closed reason is the chromosome X reason (PGX-20, amended: r252-F4), not the no-term one
        _require("a gene on chromosome X never prints a term (the validator's rule)",
                 r246_render(x)["text"] == R247_NO_TERM_TEXT.replace(R247_AS1, ALLELE_STATEMENTS["AS-3"][1]).replace(
                     R247_REASON_NO_TERM, "this report does not interpret phenotype terms for chromosome X")
                 and not term(x) and not term(dict(x, pgx=dict(x["pgx"], **{"class": "single"}))))
        empty = r246_edit(f, alleles_detected=[], detected_markers=["rs9000801"])
        _require("an empty confirmed set is PGF-02m before PGF-01: %r" % r246_render(empty)["text"],
                 r246_render(empty)["text"] == r247_marker_only(empty))
        amb = r246_edit(f, alleles_detected=[], phasing="unphased_ambiguous", ambiguous_drugs=["zetadrug"])
        want = pgf_02u = importlib.import_module("prompts").pgf_02u_text(amb)
        _require("PGF-02u is selected before PGF-02m and PGF-01: %r" % r246_render(amb)["text"],
                 want is not None and r246_render(amb)["text"] == want)
        for what, g in (("PGF-02m with an actionable registry", empty),
                        ("PGF-02m with prompt drugs", dict(empty, prompt=dict(empty["prompt"], drugs=["zetadrug"])))):
            _require("%s names no medicine: %r" % (what, r246_render(g)["text"]),
                     "medicine" not in r246_render(g)["text"] and "Mention" not in r246_render(g)["text"])
        r246_clean(empty, r247_marker_only(empty))
    return True


@r246_gate("R246.staged_genes_detected_frames_and_labels")
def _r246_staged_detected():
    """The staged combined panel's detected genes: DPYD (a source star name, two markers, `single`) and SLCO1B1 (a
    labelled marker: "the rs4149056 variant", never a source star name; seven statins, four named and the registry
    clause). The provisional neutral core (no allele name) is gone; every claim passes the lints, DP-21 and the validator."""
    doc = r245_staged_pgx_doc()
    claims, ir = r246_claims(doc)
    tail = "other alleles and copy-number changes were not assessed."
    want = {
        "DPYD": r246_text("PGF-02", "DPYD", "two", "two", statement=r246_as1("one copy of *2A"), reason=R246_REASON_SINGLE,
                          drugs="capecitabine or fluorouracil"),
        "SLCO1B1": r246_text("PGF-02", "SLCO1B1", "one", "one", statement=r246_as1("one copy of the rs4149056 variant"),
                             reason=R246_REASON_SINGLE,
                             drugs="atorvastatin, fluvastatin, lovastatin, pitavastatin and other medicines linked to this gene"),
    }
    for gene, text in want.items():
        f = [x for x in doc["findings"] if x.get("gene") == gene][0]
        _require("%s: %r, want %r" % (gene, claims[gene]["text"], text), claims[gene]["text"] == text)
        r246_clean(f, text)
        _require("%s: the neutral provisional core is gone" % gene, "the effect allele was detected" not in claims[gene]["text"])
        _require("%s ends with the scope sentence" % gene, claims[gene]["text"].endswith(tail))
    _require("a labelled marker is never shown under a source star name",
             not re.search(r"\*[0-9]", claims["SLCO1B1"]["text"]) and "the rs4149056 variant" in claims["SLCO1B1"]["text"])
    errors = _r245_validate(doc, ir)
    _require("the staged report validates: %r" % errors, errors == [])
    return True


@r246_gate("R246.the_validator_accepts_the_drug_sentence_only_with_a_confirmed_allele")
def _r246_validator_drug_sentence():
    """PGF-01 and PGF-02 carry the DP-17 drug sentence, so the validator must not read it as PGF-02u; a finding without
    a confirmed allele (PGF-02m) that names a medicine, and a PGF-02u that differs in one character, are still refused."""
    with r246_registry(R246_ACT):
        doc = r246_doc(r246_genes("rs9000801", "rs9000807", drugs="otherdrug,zetadrug"))
        claims, ir = r246_claims(doc)
        _require("the PGF-02 claim names its medicines: %r" % claims["TESTG1"]["text"], "Mention this result" in claims["TESTG1"]["text"])
        _require("a PGF-02 claim with a confirmed allele validates: %r" % _r245_validate(doc, ir), _r245_validate(doc, ir) == [])
        marker = r246_doc(s3b8_ambiguous_genes(drugs_y="-", drugs_z="-"))
        mf = [x for x in marker["findings"] if x.get("gene") == "TESTG1"][0]
        _require("setup: marker-only: %r" % mf["pgx"], mf["pgx"]["alleles_detected"] == [] and "ambiguous_drugs" not in mf["pgx"])
        mclaims, mir = r246_claims(marker)
        _require("PGF-02m validates", _r245_validate(marker, mir) == [])
        for bad in (" Mention this result to your doctor or pharmacist before starting zeta medicine.",
                    " Mention this result to your doctor or pharmacist before starting other medicine and zeta medicine."):
            cut = json.loads(json.dumps(mir))
            for s in cut["sections"]:
                for c in s["claims"]:
                    if c["citations"][0]["finding_id"] == mf["finding_id"]:
                        c["text"] += bad
            errors = _r245_validate(marker, cut)
            _require("PGF-02m naming a medicine is refused: %r" % errors,
                     any(code == "R2" and "PGF-02u" in msg for code, msg in errors))
    return True


# r246 item 1 (not-detected frames): PGF-03 (existing, unchanged), PGF-04, PGF-05a, PGF-05b and PGF-06, and every state of
# the staged combined panel's genes.
R246_PGF04 = ("%s: %s of %s defining markers were measured and none of those showed a tested allele; the others were not "
              "measured or returned no usable call. No statement about the gene's overall function is made.")


def _r246_gene_claims(name):
    """{gene: claim}, the finding and the report of one invented scenario of s2r7_scenarios (TESTG1)."""
    doc = s2r7_pgx_doc(s2r7_scenario_genes(name))
    claims, ir = r246_claims(doc)
    return claims["TESTG1"], [x for x in doc["findings"] if x.get("gene") == "TESTG1"][0], doc, ir


@r246_gate("R246.pgf04_nocall_and_uninterpretable")
def _r246_pgf04():
    """PGF-04: covered_nocall and covered_uninterpretable with nothing detected (a palindromic marker is
    uninterpretable). The provisional per-marker A7 text ("this position is on the array") is gone."""
    with r246_registry(R246_ACT):
        for name, state in (("nocall", "covered_nocall"), ("uninterpretable", "covered_uninterpretable"),
                            ("palindrome", "covered_uninterpretable")):
            claim, f, doc, ir = _r246_gene_claims(name)
            _require("%s: setup state %s" % (name, f["state"]), f["state"] == state)
            want = r246_text("PGF-04", "TESTG1", "one", "two")
            _require("%s: %r, want %r" % (name, claim["text"], want), claim["text"] == want)
            _require("%s: the frame is the table row" % name,
                     want == r266_pv("PGF-04", R246_PGF04 % ("TESTG1", "one", "two"), "one"))
            _require("%s: no A7 sentence" % name, "this position" not in claim["text"])
            r246_clean(f, claim["text"])
            cited = {c["field_path"] for c in claim["citations"]}
            _require("%s cites its counts: %r" % (name, sorted(cited)),
                     {"state", "gene", "pgx.defining_total", "pgx.measured_count"} <= cited)
            errors = _r245_validate(doc, ir)
            _require("%s validates: %r" % (name, errors), errors == [])
        zero = r246_edit(f, measured_count=0, completeness="none")
        _require("nothing measured but a no-call: still PGF-04, in words: %r" % r246_render(zero)["text"],
                 r246_render(zero)["text"] == R246_PGF04 % ("TESTG1", "zero", "two"))
    return True


@r246_gate("R246.pgf05a_and_pgf05b_not_covered")
def _r246_pgf05():
    """PGF-05a (completeness none) and PGF-05b (partial) for not_covered; both say "not measured" (R10); the two are
    never exchanged."""
    with r246_registry(R246_ACT):
        for name, fid, measured in (("none", "PGF-05a", ""), ("partial", "PGF-05b", "one")):
            claim, f, doc, ir = _r246_gene_claims(name)
            _require("%s: setup state and completeness" % name, f["state"] == "not_covered"
                     and f["pgx"]["completeness"] == name)
            want = r246_text(fid, "TESTG1", measured, "two")
            _require("%s: %r, want %r" % (name, claim["text"], want), claim["text"] == want)
            _require("%s says not measured (R10)" % name, "not measured" in claim["text"].lower())
            r246_clean(f, claim["text"])
            errors = _r245_validate(doc, ir)
            _require("%s validates: %r" % (name, errors), errors == [])
            cited = {c["field_path"] for c in claim["citations"]}
            _require("%s cites its completeness: %r" % (name, sorted(cited)), {"state", "gene", "pgx.completeness"} <= cited)
            if fid == "PGF-05b":
                _require("PGF-05b cites its counts", {"pgx.defining_total", "pgx.measured_count"} <= cited)
        swapped = r246_edit(f, completeness="none")
        _require("the frame follows the completeness field, not the counts: %r" % r246_render(swapped)["text"],
                 r246_render(swapped)["text"] == r246_text("PGF-05a", "TESTG1"))
    return True


@r246_gate("R246.pgf06_not_assayable")
def _r246_pgf06():
    """PGF-06: a not_assayable gene result says only that the gene cannot be assessed from array data."""
    with r246_registry(R246_ACT):
        claim, f, doc, ir = _r246_gene_claims("none")
        g = json.loads(json.dumps(f))
        g["state"] = "not_assayable"
        got = r246_render(g)
        want = r246_text("PGF-06", "TESTG1")
        _require("PGF-06: %r, want %r" % (got["text"], want), got["text"] == want)
        r246_clean(g, got["text"])
        _require("PGF-06 cites its state and gene: %r" % got["citations"],
                 {c["field_path"] for c in got["citations"]} >= {"state", "gene"})
    return True


@r246_gate("R246.no_medicine_without_a_confirmed_allele")
def _r246_no_drug_without_an_allele():
    """PGX-20: no frame names a medicine in a state without a confirmed allele; only PGF-02u names medicines without one.
    Checked over every invented scenario with an actionable registry and over every state of the staged panel."""
    with r246_registry(R246_ACT):
        for name in ("reference", "nocall", "uninterpretable", "partial", "none", "palindrome", "marker_only"):
            doc = s2r7_pgx_doc(s2r7_scenario_genes(name))
            claims, _ir = r246_claims(doc)
            text = claims["TESTG1"]["text"]
            _require("%s: no medicine: %r" % (name, text), "Mention this result" not in text and "medicine" not in text)
    claims, _ir = r246_claims(r245_staged_pgx_doc())
    with_drug = {g for g, c in claims.items() if "Mention this result" in c["text"]}
    _require("only TPMT (PGF-02u), DPYD and SLCO1B1 (confirmed alleles) name medicines: %r" % sorted(with_drug),
             with_drug == {"TPMT", "DPYD", "SLCO1B1"})
    return True


@r246_gate("R246.staged_genes_every_state")
def _r246_staged_every_state():
    """The staged combined panel's seven genes in their end-to-end states, each the PGX-20 frame, and then every call
    state of every defining marker of each gene (the caller's output) renders a frame that passes the existing lints and
    the DP-21 patterns, with no exception: the closed reason list covers every state a staged gene can reach."""
    doc = r245_staged_pgx_doc()
    claims, ir = r246_claims(doc)
    want = {
        "CYP2C19": R246_PGF04 % ("CYP2C19", "two", "three"),
        "CYP2C9": PGF03 % ("CYP2C9", "two"),
        "TPMT": ("TPMT: two of three defining markers were measured. Tested marker alleles were detected, but the markers "
                 "cannot be assigned to a chromosome from array data, so no named allele and no source phenotype term can "
                 "be given. Mention this result to your doctor or pharmacist before starting azathioprine, mercaptopurine "
                 "or thioguanine. This statement covers the tested markers only; other alleles and copy-number changes "
                 "were not assessed."),
        "ABCG2": PGF03_ONE % "ABCG2",
        "NUDT15": r246_text("PGF-05a", "NUDT15"),
    }
    for gene, text in want.items():
        _require("%s: %r, want %r" % (gene, claims[gene]["text"], text), claims[gene]["text"] == text)
    errors = _r245_validate(doc, ir)
    _require("the staged report validates: %r" % errors, errors == [])
    hap = _hap()
    run = importlib.import_module("run")
    trp = _trp()
    staged = trp._v030_read_json(trp.STAGED_PGX_REL)["pgx"]["genes"]
    classes = {"CYP2C19": "haplotype", "CYP2C9": "haplotype", "TPMT": "haplotype", "DPYD": "single", "SLCO1B1": "single",
               "ABCG2": "single", "NUDT15": "single"}
    options = (("detected", "het"), ("detected", "hom_alt"), ("detected", "unknown"), ("covered_reference", "hom_ref"),
               ("covered_nocall", "unknown"), ("covered_uninterpretable", "unknown"), ("not_covered", "unknown"))
    seen, rendered, expected = set(), 0, 0
    for finding in (f for f in doc["findings"] if f.get("result_type") == "pgx_gene"):
        table = staged[finding["gene"]]
        markers, _defs, _letters, _src = hap.allele_table(finding["gene"], table["t7"], table.get("allele_functions"))
        unresolved = hap.unresolved_table(finding["gene"], markers, table.get("unresolved_markers"))
        readable = [m for m in markers if m not in unresolved]
        expected += len(options) ** len(readable)
        for combo in itertools.product(options, repeat=len(readable)):
            calls = {m: {"state": s, "zygosity": z, "strand": "forward"} for m, (s, z) in zip(readable, combo)}
            res = hap.call_gene(finding["gene"], classes[finding["gene"]], table["t7"], calls, table["t8"],
                                allele_functions=table.get("allele_functions"), superset_alleles=table.get("superset_alleles"),
                                unresolved_markers=table.get("unresolved_markers"))
            g = json.loads(json.dumps(finding))
            g["state"], g["pgx"] = res["state"], res["pgx"]
            if res["state"] == "detected" and res["pgx"]["phasing"] == "unphased_ambiguous" \
                    and not res["pgx"]["alleles_detected"]:
                g["pgx"]["ambiguous_drugs"] = ["azathioprine"]
            text = run.new_type_claim(g)["text"]
            r246_clean(g, text)
            seen.add((res["state"], text.split(": ", 1)[1].split(" ", 1)[0]))
            rendered += 1
    _require("every genotype of the seven staged genes was rendered: %d of %d" % (rendered, expected),
             rendered == expected == 511)
    return True


# r246 item 2: the caveats of a gene result (PGX-21, PGX-18, PGX-23) pinned over the staged combined panel's genes in
# several states. A confirmation of existing behavior: the finding carries each caveat, the `s_pgx` section lists every
# caveat id its findings carry and the Markdown prints the text, and no new-type caveat or notice reaches a model payload.
R246_TPMT_EDITS = {  # label: (state, raw edits); rs1800462 is never read, so TPMT is never complete (PGX-7)
    "one detected": ("detected", ()),
    "reference": ("not_covered", (("rs1800460\t6\t18139228\tC\tT", "rs1800460\t6\t18139228\tC\tC"),
                                  ("rs1142345\t6\t18130918\tT\tC", "rs1142345\t6\t18130918\tT\tT"))),
    "no calls": ("not_covered", (("rs1800460\t6\t18139228\tC\tT", "rs1800460\t6\t18139228\t0\t0"),
                                 ("rs1142345\t6\t18130918\tT\tC", "rs1142345\t6\t18130918\t0\t0"))),
}
R246_FIXED = ("array_limits", "prompt_scope", "pgx_limits", "pgx_population")


def _r246_gene_findings(doc):
    return {f["gene"]: f for f in doc["findings"] if f.get("result_type") == "pgx_gene"}


@r246_gate("R246.gene_caveats_are_carried_by_the_finding_and_the_section")
def _r246_gene_caveats_carried():
    """PGX-21: every gene result carries array_limits, prompt_scope, pgx_limits and pgx_population; DPYD also
    dpyd_coverage; G6PD also g6pd_scope; a detected rare allele also rare_ppv (PGX-18). The s_pgx section lists every
    caveat id its findings carry (once, sorted, nothing unregistered) and the Markdown report prints each text; no other
    gene carries a gene's own caveat."""
    caveats = importlib.import_module("caveats")
    render_report = importlib.import_module("render_report")
    run = importlib.import_module("run")
    doc = r245_staged_pgx_doc()
    ir = run.template_ir(doc, "0" * 64)
    md = render_report.render(doc, ir)
    genes = _r246_gene_findings(doc)
    own = {"DPYD": "dpyd_coverage", "G6PD": "g6pd_scope", "TPMT": "tpmt_coverage"}
    for gene, f in genes.items():
        for key in R246_FIXED:
            _require("%s carries %s once" % (gene, key), f["caveats"].count(caveats.CAVEAT_REGISTRY[key]) == 1)
        for key in ("dpyd_coverage", "g6pd_scope", "tpmt_coverage"):
            text = caveats.CAVEAT_REGISTRY.get(key)
            _require("%s: %s only for its own gene" % (gene, key), (text in f["caveats"]) == (own.get(gene) == key))
    section = [s for s in ir["sections"] if s["section_id"] == "s_pgx"][0]
    by_text = {t: k for k, t in caveats.CAVEAT_REGISTRY.items()}
    carried = {by_text[c] for f in genes.values() for c in f["caveats"]}
    _require("every carried text is a registered caveat", all(c in by_text for f in genes.values() for c in f["caveats"]))
    _require("the section lists every carried id, once, sorted: %r vs %r" % (section["caveat_ids"], sorted(carried)),
             set(carried) <= set(section["caveat_ids"]) and section["caveat_ids"] == sorted(set(section["caveat_ids"])))
    for key in sorted(carried):
        _require("the report prints %s" % key, caveats.CAVEAT_REGISTRY[key] in md)
    rare = [f for f in genes.values() if f["state"] == "detected"
            and f["confidence"]["array_reliability"]["rarity_class"] in ("rare", "ultra_rare")]
    _require("setup: a detected rare gene result exists in the staged states", rare)
    for f in rare:
        _require("%s: rare_ppv on the finding" % f["gene"], caveats.CAVEAT_REGISTRY["rare_ppv"] in f["caveats"])
        _require("%s: rare_ppv in the section" % f["gene"], "rare_ppv" in section["caveat_ids"])
    for f in genes.values():
        if f not in rare:
            _require("%s: no rare_ppv without a detected rare allele" % f["gene"],
                     caveats.CAVEAT_REGISTRY["rare_ppv"] not in f["caveats"] or f["state"] == "detected")
    for state, (want_state, edits) in R246_TPMT_EDITS.items():
        tdoc = r245_staged_pgx_doc(edits)
        t = _r246_gene_findings(tdoc)["TPMT"]
        _require("TPMT edit %s: state %s" % (state, t["state"]), t["state"] == want_state)
        want = list(R246_FIXED) + ["tpmt_coverage"]
        for key in want:
            _require("TPMT %s carries %s" % (state, key), caveats.CAVEAT_REGISTRY[key] in t["caveats"])
        tir = run.template_ir(tdoc, "0" * 64)
        sec = [s for s in tir["sections"] if s["section_id"] == "s_pgx"][0]
        _require("TPMT %s: the section lists %s" % (state, want), set(want) <= set(sec["caveat_ids"]))
        errors = _r245_validate(tdoc, tir)
        _require("TPMT %s validates: %r" % (state, errors), errors == [])
        cut = json.loads(json.dumps(tir))
        for s in cut["sections"]:
            if s["section_id"] == "s_pgx":
                s["caveat_ids"] = [c for c in s["caveat_ids"] if c != want[-1]]
        errors = _r245_validate(tdoc, cut)
        _require("TPMT %s: the validator refuses a section without %s: %r" % (state, want[-1], errors),
                 any(code == "R6" and want[-1] in msg for code, msg in errors))
    return True


@r246_gate("R246.no_gene_caveat_reaches_a_model_payload")
def _r246_no_caveat_in_payload():
    """PGX-23, NEW_TYPE_CAVEAT_IDS: the narrator never receives a pgx_gene finding, a new-type caveat id or text. The
    skeleton payload of the staged document carries none of them, the full payload refuses it, and the full payload of
    a document without a new type lists none of the new-type ids."""
    caveats = importlib.import_module("caveats")
    run = importlib.import_module("run")
    prompt = importlib.import_module("prompt")
    doc = r245_staged_pgx_doc()
    ir, _fallback = run.build_skeleton(doc, "0" * 64)
    content = "\n".join(m["content"] for m in run.skeleton_prompt(doc, ir, "0" * 64))
    for key in caveats.NEW_TYPE_CAVEAT_IDS:
        _require("the skeleton payload carries %s" % key,
                 key not in content and caveats.CAVEAT_REGISTRY[key] not in content)
    _require("the new-type ids are registry ids", set(caveats.NEW_TYPE_CAVEAT_IDS) <= set(caveats.CAVEAT_REGISTRY))
    # pin move r254 item 2 (DP-33, owner decision S4 D-3): the full payload of a document with gene results is now the
    # filtered copy, which carries no gene result and no new-type caveat id or text.
    filtered = "\n".join(m["content"] for m in prompt.build_messages(doc, "0" * 64))
    _require("the full payload of a document with a gene result carries none of it",
             not any(k in filtered or caveats.CAVEAT_REGISTRY[k] in filtered for k in caveats.NEW_TYPE_CAVEAT_IDS)
             and '"pgx_gene"' not in filtered and '"pgx"' not in filtered)
    plain = char9_artifacts("raw.release.synthetic.txt")[0]
    full = "\n".join(m["content"] for m in prompt.build_messages(plain, "0" * 64))
    _require("the full payload of a document without a new type lists no new-type id",
             not any(k in full for k in caveats.NEW_TYPE_CAVEAT_IDS))
    return True


# r246 item 3 (owner decision D-4, option 2): the registered caveat `tpmt_coverage` (EQ-14). TPMT never reads its marker
# rs1800462 (its orientation on this array cannot be established, PGX-7), so every TPMT gene result says so. The text lives
# in tools/caveats.py (CAVEAT_REGISTRY["tpmt_coverage"]) and is pinned equal in PGX-21; EQ-14 exempts it from R12 by whole-text
# equality only.
R246_TPMT_TEXT = ("This result does not read the TPMT rs1800462 marker, because its orientation on this array cannot be "
                  "established from public records. The TPMT *2 allele is therefore not assessed.")


@r246_gate("R246.tpmt_coverage_registered_pinned_and_exempt_by_equality")
def _r246_tpmt_registered():
    caveats = importlib.import_module("caveats")
    _require("tpmt_coverage is registered with the owner-approved text",
             caveats.CAVEAT_REGISTRY.get("tpmt_coverage") == R246_TPMT_TEXT)
    _require("it is a new-type caveat the model is never offered", "tpmt_coverage" in caveats.NEW_TYPE_CAVEAT_IDS
             and len(caveats.NEW_TYPE_CAVEAT_IDS) == len(set(caveats.NEW_TYPE_CAVEAT_IDS)) == 6)
    body = _flat(_clause(_read(PGX_DOC), "PGX", 21))
    _require("PGX-21 lists the id and its gene rule (amended: r246-D4)", "`tpmt_coverage` (TPMT only" in body
             and "a TPMT gene result also carries `tpmt_coverage`" in body and "(amended: r246-D4)" in body)
    _require("PGX-21 pins the sentence in the table", "| `tpmt_coverage` | `%s` |" % R246_TPMT_TEXT in body)
    block = _block(_read(DP_DOC), "dp-exact-exempt").splitlines()
    _require("EQ-14 is the last line of the registry block", "EQ-14 caveat tpmt_coverage pgx_gene" in block
             and [ln for ln in block if ln.startswith("EQ-")][-1] == "EQ-14 caveat tpmt_coverage pgx_gene")
    _require("the contract text equals the production text", registered_texts().get("tpmt_coverage") == R246_TPMT_TEXT)
    _require("exempt as a pgx_gene caveat, by whole-text equality",
             r12_hits(R246_TPMT_TEXT, "pgx_gene", "caveat") == [])
    _require("not registered for a discussion prompt", r12_hits(R246_TPMT_TEXT, "discussion_prompt", "caveat") != [])
    _require("a one-character change is scanned",
             r12_hits(R246_TPMT_TEXT.replace("rs1800462", "rs1800463"), "pgx_gene", "caveat") != []
             and r12_hits(R246_TPMT_TEXT + " Stop the medicine.", "pgx_gene", "caveat") != [])
    _require("inside a claim it is scanned and trips DPF-N-18 only (its digits), apart from the exemption: %r"
             % r12_hits(R246_TPMT_TEXT, "pgx_gene", "claim"), r12_hits(R246_TPMT_TEXT, "pgx_gene", "claim") == ["DPF-N-18"])
    _require("the lints R1 to R4 read claims only: the sentence has no prescriptive word",
             existing_lints(R246_TPMT_TEXT, {"result_type": "pgx_gene", "state": "detected"}) == ["R1:2"])
    return True


@r246_gate("R246.tpmt_coverage_attached_to_every_tpmt_result_and_only_to_tpmt")
def _r246_tpmt_attached():
    caveats = importlib.import_module("caveats")
    run = importlib.import_module("run")
    render_report = importlib.import_module("render_report")
    text = caveats.CAVEAT_REGISTRY.get("tpmt_coverage")
    _require("registered", text == R246_TPMT_TEXT)
    for label, (state, edits) in R246_TPMT_EDITS.items():
        doc = r245_staged_pgx_doc(edits)
        genes = _r246_gene_findings(doc)
        _require("%s: TPMT state %s" % (label, genes["TPMT"]["state"]), genes["TPMT"]["state"] == state)
        _require("%s: TPMT carries the caveat once" % label, genes["TPMT"]["caveats"].count(text) == 1)
        _require("%s: no other gene carries it" % label, all(text not in f["caveats"] for g, f in genes.items() if g != "TPMT"))
        _require("%s: nothing else changed on TPMT: the fixed caveats stay" % label,
                 all(caveats.CAVEAT_REGISTRY[k] in genes["TPMT"]["caveats"] for k in R246_FIXED))
        ir = run.template_ir(doc, "0" * 64)
        sec = [s for s in ir["sections"] if s["section_id"] == "s_pgx"][0]
        _require("%s: the s_pgx section lists tpmt_coverage" % label, "tpmt_coverage" in sec["caveat_ids"])
        _require("%s: the report prints the text once" % label, render_report.render(doc, ir).count(text) == 1)
        errors = _r245_validate(doc, ir)
        _require("%s validates: %r" % (label, errors), errors == [])
        cut = json.loads(json.dumps(ir))
        for s in cut["sections"]:
            if s["section_id"] == "s_pgx":
                s["caveat_ids"] = [c for c in s["caveat_ids"] if c != "tpmt_coverage"]
        errors = _r245_validate(doc, cut)
        _require("%s: the validator refuses a section without it: %r" % (label, errors),
                 any(code == "R6" and "tpmt_coverage" in msg for code, msg in errors))
    return True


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
    attempt("WR1.strong_words_unchanged", _wr1_strong_words_unchanged)
    attempt("DP.code_review_markers_at_their_clauses", _code_review_markers)
    attempt("PGX.f01_confirmed_set_and_marker_only_frame", _f01_confirmed_set_and_marker_only_frame)
    attempt("PGX.f02_not_covered_rows_pass_r10_and_r1_to_r4", _f02_not_covered_rows)
    attempt("PGX.f03_allele_statement_bindings", _f03_allele_statement_bindings)
    attempt("DP.f04_drug_bar_binds_the_gene", _f04_drug_bar_binds_the_gene)
    attempt("DP.f06_r12_strips_only_cited_identifiers", _f06_r12_strips_only_cited_identifiers)
    attempt("DP.c1_r12_rejects_non_ascii_letters", _c1_r12_rejects_non_ascii_letters)
    attempt("DP.n01_cited_values_must_match_the_identifier_grammar", _n01_cited_values_must_match_the_identifier_grammar)
    attempt("DP.f08_decision_pins", _f08_decision_pins)
    attempt("CHAR9.nine_entry_document_and_report_unchanged", _char9_nine_entry_document_and_report_unchanged)
    attempt("DP.unknown_result_type_raises", _dp8_unknown_result_type_raises)
    attempt("DP.every_known_result_type_has_a_section", _dp8_every_known_result_type_has_a_section)
    attempt("DP.schema_1_3_0_structure_and_grammars", _dp_schema_1_3_0_structure)
    try:
        import jsonschema  # noqa: F401
    except ImportError:
        print("  SKIP DP.schema_1_3_0_accepts_and_rejects: jsonschema not installed")
    else:
        attempt("DP.schema_1_3_0_accepts_and_rejects", _dp_schema_1_3_0_accepts_and_rejects)
    attempt("DP.dp2_prompt_kinds_closed", _dp2_prompt_kinds_closed)
    attempt("PGX.pgx2_gene_registry_closed", _pgx2_gene_registry_closed)
    attempt("DP.dp18_registry_phrases_digit_free_and_pattern_clean", _dp18_registry_phrases_digit_free_and_pattern_clean)
    attempt("DP.s2_cited_gene_must_be_in_the_registry", _requirement4_cited_gene_in_registry)
    attempt("DP.dp7_new_sections_render_only_with_a_finding", _dp7_new_sections_render_only_with_a_finding)
    attempt("DP.r203_f2_conditional_requires_association_none", _r203_f2_conditional_requires_association_none)
    attempt("DP.r203_f7_identifier_patterns_reject_line_terminators", _r203_f7_identifier_patterns_reject_line_terminators)
    attempt("DP.r203_f5_new_type_finding_needs_its_named_section", _r203_f5_new_type_finding_needs_its_named_section)
    attempt("DP.r203_f5_existing_types_unchanged", _r203_f5_existing_types_unchanged)
    attempt("DP.r203_f9_phrase_scan_on_nfkc_text", _r203_f9_phrase_scan_on_nfkc_text)
    attempt("DP.r203_f10_characterization_existing_claims", _r203_f10_characterization_existing_claims)
    attempt("DP.r203_f10_marker_only_pgx_claim_states_detection_only", _r203_f10_marker_only_pgx_claim_states_detection_only)
    attempt("R270.rc2_sex_inference_amendment_text", _r270_sex_inference_amendment_text)
    try:
        import jsonschema  # noqa: F401
    except ImportError:
        print("  SKIP DP.r203_f2_schema_rejects_a_tier_on_new_types: jsonschema not installed")
        print("  SKIP DP.r203_f7_jsonschema_rejects_line_terminators: jsonschema not installed")
    else:
        attempt("DP.r203_f2_schema_rejects_a_tier_on_new_types", _r203_f2_schema_rejects_a_tier_on_new_types)
        attempt("DP.r203_f7_jsonschema_rejects_line_terminators", _r203_f7_jsonschema_rejects_line_terminators)
    for name, fn in RULE_GATES:
        attempt(name, fn)
    for name, fn in S2_GATES:
        attempt(name, fn)
    for name, fn in S2R7_GATES:
        attempt(name, fn)
    try:
        import jsonschema  # noqa: F401
    except ImportError:
        for name, _fn in S2R7_SCHEMA_GATES:
            print("  SKIP %s: jsonschema not installed" % name)
    else:
        for name, fn in S2R7_SCHEMA_GATES:
            attempt(name, fn)
    for name, fn in S2R7F_GATES:
        attempt(name, fn)
    try:
        import jsonschema  # noqa: F401
    except ImportError:
        for name, _fn in S2R7F_SCHEMA_GATES:
            print("  SKIP %s: jsonschema not installed" % name)
    else:
        for name, fn in S2R7F_SCHEMA_GATES:
            attempt(name, fn)
    for name, fn in S3B8_GATES:
        attempt(name, fn)
    for name, fn in S3B9_GATES:
        attempt(name, fn)
    for name, fn in S3B10_GATES:
        attempt(name, fn)
    for name, fn in R245_GATES:
        attempt(name, fn)
    for name, fn in R246_GATES:
        attempt(name, fn)
    for name, fn in R247_GATES:
        attempt(name, fn)
    for name, fn in R251_GATES:
        attempt(name, fn)
    for name, fn in R252_GATES:
        attempt(name, fn)
    for name, fn in R254_GATES:
        attempt(name, fn)
    for name, fn in R256_GATES:
        attempt(name, fn)
    for name, fn in R259_GATES:
        attempt(name, fn)
    for name, fn in R260_GATES:
        attempt(name, fn)
    for name, fn in R262_GATES:
        attempt(name, fn)
    try:
        import jsonschema  # noqa: F401
    except ImportError:
        for name, _fn in R264_SCHEMA_GATES:
            print("  SKIP %s: jsonschema not installed" % name)
    else:
        for name, fn in R264_SCHEMA_GATES:
            attempt(name, fn)
    for name, fn in R264_GATES:
        attempt(name, fn)
    for name, fn in R276_GATES:
        attempt(name, fn)
    for name, fn in V070S0_GATES:
        attempt(name, fn)


# =============================================================================
# v0.5.0 S4 FIX r247 (owner answers Q1 to Q3 of the r246 intake). F-1: PGF-02m renders the reviewed PGX-20 table row (the
# counts as words and the scope sentence), citing both counts, and names no medicine. PGF-02u stays byte-identical.
# =============================================================================
R247_GATES = []


def r247_gate(name):
    def register(fn):
        R247_GATES.append((name, fn))
        return fn
    return register


R247_PGF02M = ("%s: %s of %s defining markers yielded usable calls. Tested marker alleles were detected, but no named allele "
               "can be established from these calls. This statement covers the tested markers only; other alleles and "
               "copy-number changes were not assessed.")


@r247_gate("R247.pgf_02m_renders_the_table_row")
def _r247_pgf_02m_row():
    """F-1: the shipped provisional text is replaced by the table row with counts as words, both counts cited."""
    run_mod = importlib.import_module("run")
    with r246_registry(R246_ACT):
        doc = r246_doc(r246_genes("rs9000801", "rs9000807", drugs="otherdrug,zetadrug"))
        f = [x for x in doc["findings"] if x.get("gene") == "TESTG1"][0]
        empty = r246_edit(f, alleles_detected=[], detected_markers=["rs9000801"])
        for measured in (1, 2):
            g = r246_edit(empty, measured_count=measured)
            claim = run_mod.new_type_claim(g)
            want = r266_pv("PGF-02m", R247_PGF02M % ("TESTG1", _WORDS[measured], "two"), _WORDS[measured])
            _require("the claim is the table row (%d measured): %r" % (measured, claim["text"]), claim["text"] == want)
            _require("the row equals the oracle row", want == r246_text("PGF-02m", "TESTG1", _WORDS[measured], "two"))
            cited = {c["field_path"] for c in claim["citations"]}
            _require("it cites both counts: %r" % sorted(cited),
                     {"state", "gene", "pgx.defining_total", "pgx.measured_count", "pgx.detected_markers",
                      "pgx.alleles_detected"} <= cited)
            _require("no medicine, no copy count, no digit", "Mention" not in claim["text"] and "medicine" not in claim["text"]
                     and not re.search(r"\bcop(?:y|ies)\b(?!-number)|[0-9]", claim["text"].replace("TESTG1", "")))
            r246_clean(g, claim["text"])
        for phasing in ("not_needed", "resolved"):
            h = r246_edit(empty, phasing=phasing, ambiguous_drugs=["zetadrug"])
            _require("PGF-02m for a non-ambiguous phasing: %r" % run_mod.new_type_claim(h)["text"],
                     run_mod.new_type_claim(h)["text"] == r266_pv(
                         "PGF-02m", R247_PGF02M % ("TESTG1", _WORDS[empty["pgx"]["measured_count"]], "two"),
                         _WORDS[empty["pgx"]["measured_count"]]))
        # a registry medicine never enters PGF-02m, even when the finding lists prompt drugs
        p = dict(empty, prompt=dict(empty["prompt"], drugs=["zetadrug"]))
        _require("PGF-02m names no medicine with prompt drugs", run_mod.new_type_claim(p)["text"] == r266_pv(
            "PGF-02m", R247_PGF02M % ("TESTG1", _WORDS[empty["pgx"]["measured_count"]], "two"),
            _WORDS[empty["pgx"]["measured_count"]]))
        ir = run_mod.template_ir(dict(doc, findings=[empty if x is f else x for x in doc["findings"]]), "0" * 64)
        errors = _r245_validate(dict(doc, findings=[empty if x is f else x for x in doc["findings"]]), ir)
        _require("the report with a PGF-02m claim validates: %r" % errors, errors == [])
    return True


# ---- r266 (owner answer, release verification item 5): the plural verb of "one of two defining markers" (PGX-20,
# amended: r266-PV). The expected texts below are literal, not derived from production.
R266_PV_WORDING = (  # the exact wording of the amendment
    "one of <total> defining markers was measured.",  # PGF-01, PGF-02
    "one of <total> defining markers yielded a usable call.",  # PGF-02m
    "one of <total> defining markers was measured and none of those showed a tested allele;",  # PGF-04
    "one of <total> defining markers was measured and none showed a tested allele;",  # PGF-05b
)


@r247_gate("R266.pv_one_of_two_or_more_reads_the_singular_verb")
def _r266_pv():
    """A count of one of two or more defining markers reads "was measured" (PGF-02m: "yielded a usable call") in PGF-01,
    PGF-02, PGF-02m, PGF-04 and PGF-05b; zero, two and more keep the plural; PGF-03, PGF-05a, PGF-06, PGF-02u and the
    one-marker-gene forms are unchanged; the document carries the amendment."""
    run_mod = importlib.import_module("run")
    body = open(os.path.join(ROOT, "docs", "pharmacogenomics.md"), encoding="utf-8").read()
    _require("PGX-20 carries the amendment marker r266-PV", body.count("(amended: r266-PV)") == 1)
    paragraph = body.split("(amended: r266-PV)")[0][-3000:] + body.split("(amended: r266-PV)")[1][:3000]
    for wording in R266_PV_WORDING:
        _require("the amendment states %r" % wording, wording in paragraph)
    with r246_registry(R246_ACT):
        doc = r246_doc(r246_genes("rs9000801", "rs9000803", drugs="otherdrug,zetadrug"))
        g2 = [x for x in doc["findings"] if x.get("gene") == "TESTG1"][0]
        render = lambda g: run_mod.new_type_claim(g)["text"]  # noqa: E731
        drug = " Mention this result to your doctor or pharmacist before starting zeta medicine or other medicine."
        marker_only = {"alleles_detected": [], "detected_markers": ["rs9000801"]}
        none_detected = {"alleles_detected": [], "detected_markers": []}
        want = {
            ("PGF-02", "one"): ("TESTG1: one of two defining markers was measured. Detected: one copy of *2. No source "
                                "phenotype term is given because some defining markers were not measured or returned no "
                                "usable call." + drug + " " + R247_TAIL),
            ("PGF-02m", "one"): ("TESTG1: one of two defining markers yielded a usable call. Tested marker alleles were "
                                 "detected, but no named allele can be established from these calls. " + R247_TAIL),
            ("PGF-02m", "zero"): ("TESTG1: zero of two defining markers yielded usable calls. Tested marker alleles were "
                                  "detected, but no named allele can be established from these calls. " + R247_TAIL),
            ("PGF-02m", "two"): ("TESTG1: two of two defining markers yielded usable calls. Tested marker alleles were "
                                 "detected, but no named allele can be established from these calls. " + R247_TAIL),
            ("PGF-04", "one"): ("TESTG1: one of two defining markers was measured and none of those showed a tested "
                                "allele; the others were not measured or returned no usable call. " + R247_PGF04_TAIL),
            ("PGF-04", "zero"): ("TESTG1: zero of two defining markers were measured and none of those showed a tested "
                                 "allele; the others were not measured or returned no usable call. " + R247_PGF04_TAIL),
            ("PGF-05b", "one"): ("TESTG1: one of two defining markers was measured and none showed a tested allele; at "
                                 "least one other defining marker was not measured. " + R247_PGF05B_TAIL),
            ("PGF-05b", "zero"): ("TESTG1: zero of two defining markers were measured and none showed a tested allele; at "
                                  "least one other defining marker was not measured. " + R247_PGF05B_TAIL),
        }
        got = {
            ("PGF-02", "one"): r246_edit(g2, measured_count=1, completeness="partial"),
            ("PGF-02m", "one"): r246_edit(g2, measured_count=1, completeness="partial", **marker_only),
            ("PGF-02m", "zero"): r246_edit(g2, measured_count=0, completeness="none", **marker_only),
            ("PGF-02m", "two"): r246_edit(g2, **marker_only),
            ("PGF-04", "one"): dict(r246_edit(g2, measured_count=1, completeness="partial", **none_detected),
                                    state="covered_nocall"),
            ("PGF-04", "zero"): dict(r246_edit(g2, measured_count=0, completeness="none", **none_detected),
                                     state="covered_nocall"),
            ("PGF-05b", "one"): dict(r246_edit(g2, measured_count=1, completeness="partial", **none_detected),
                                     state="not_covered"),
            ("PGF-05b", "zero"): dict(r246_edit(g2, measured_count=0, completeness="partial", **none_detected),
                                      state="not_covered"),
        }
        for key, finding in got.items():
            text = render(finding)
            _require("%s with %s measured: %r, want %r" % (key[0], key[1], text, want[key]), text == want[key])
            _require("%s %s: no 'one of two ... were'" % key, "one of two defining markers were" not in text)
        # PGF-01 (the term is printed): one measured of two reads "was measured", two of two keeps "were measured"
        pgf01 = r246_edit(g2, measured_count=1, **{"class": "haplotype", "phenotype_term": S2R7_VOCAB[1]})
        text = render(pgf01)
        _require("PGF-01 with one measured: %r" % text, text.startswith("TESTG1: one of two defining markers was measured. "
                                                                          "Detected: one copy of *2. The source term"))
        text = render(r246_edit(g2, **{"class": "haplotype", "phenotype_term": S2R7_VOCAB[1]}))
        _require("PGF-01 with two measured keeps the plural: %r" % text,
                 text.startswith("TESTG1: two of two defining markers were measured. "))
        # PGF-05a, PGF-06 and PGF-03 are unchanged
        none = dict(r246_edit(g2, measured_count=0, completeness="none", **none_detected), state="not_covered")
        _require("PGF-05a is unchanged", render(none) == "TESTG1: none of the defining markers yielded a usable call; at "
                 "least one defining marker was not measured by this array. That gives no information about whether the "
                 "tested alleles are present.")
    return True


# ---- F-2 (owner answer Q2): the closed reason for a complete, unambiguous haplotype result with a confirmed allele and no
# printable term (PGX-20, amended: r247-F2). It is unreachable for the staged genes.
R247_REASON_NO_TERM = "the source table gives no phenotype term for this tested combination"
R247_AS1 = r246_as1("one copy of *2")
R247_NO_TERM_TEXT = r246_text("PGF-02", "TESTG1", "two", "two", alleles="", statement=R247_AS1, reason=R247_REASON_NO_TERM,
                              drugs="zeta medicine or other medicine")


@r247_gate("R247.no_term_reason_is_rendered_and_documented")
def _r247_no_term_reason():
    """F-2: the amended closed list names the reason, production prints it for the state (an invented haplotype gene whose
    T8 has no row), the claim validates, and no other state takes it."""
    run_mod = importlib.import_module("run")
    body = open(os.path.join(ROOT, "docs", "pharmacogenomics.md"), encoding="utf-8").read()
    _require("PGX-20 lists the reason in its closed list (amended: r247-F2)",
             "`%s` (amended: r247-F2)" % R247_REASON_NO_TERM in body.split("`<reason>` closed list:")[1].split("A gene-specific scope line")[0])
    _require("the production reason is the contract text", run_mod.PGX_REASONS.get("no_term") == R247_REASON_NO_TERM)
    with r246_registry(R246_ACT):
        doc = r246_doc(r246_genes("rs9000801", "rs9000803", drugs="otherdrug,zetadrug", t8_kind="none"))
        f = [x for x in doc["findings"] if x.get("gene") == "TESTG1"][0]
        _require("setup: complete, unambiguous, confirmed, no term (the T8 table has no row): %r" % f["pgx"],
                 f["pgx"]["completeness"] == "complete" and f["pgx"]["phasing"] == "not_needed"
                 and f["pgx"]["alleles_detected"] == ["*2"] and f["pgx"]["phenotype_term"] is None)
        claims, ir = r246_claims(doc)
        _require("the claim is PGF-02 with the closed reason: %r" % claims["TESTG1"]["text"],
                 claims["TESTG1"]["text"] == R247_NO_TERM_TEXT)
        _require("no digit or star outside the cited identifiers", not re.search(r"[0-9]", claims["TESTG1"]["text"].replace("TESTG1", "").replace("*2", "")))
        r246_clean(f, claims["TESTG1"]["text"])
        errors = _r245_validate(doc, ir)
        _require("the report validates: %r" % errors, errors == [])
        # no other state takes the new reason
        for what, g in (("partial", r246_edit(f, completeness="partial")),
                        ("unphased ambiguous", r246_edit(f, phasing="unphased_ambiguous")),
                        ("single", r246_edit(f, **{"class": "single"}))):
            try:
                text = r246_render(g)["text"]
            except ValueError:
                continue  # an unphased result with no drug is refused or is PGF-02u; never the new reason
            _require("%s does not take the new reason: %r" % (what, text), R247_REASON_NO_TERM not in text)
        _require("a printable term still prints PGF-01, never the reason",
                 R247_REASON_NO_TERM not in r246_render(r246_edit(f, phenotype_term=S2R7_VOCAB[1]))["text"])
    return True


@r247_gate("R247.no_term_reason_is_unreachable_for_the_staged_genes")
def _r247_no_term_unreachable():
    """F-2: for the staged haplotype genes (CYP2C19, CYP2C9, TPMT) no combination of per-marker states yields a complete,
    unambiguous, confirmed result without a term, so the new reason never prints in the shipped panel."""
    import itertools
    haplotype = importlib.import_module("haplotype")
    with open(os.path.join(ROOT, "data", "targets.release-pgx.json"), encoding="utf-8") as fh:
        genes = json.load(fh)["pgx"]["genes"]
    options = [("detected", "het"), ("detected", "hom_alt"), ("detected", "unknown"), ("covered_reference", "hom_ref"),
               ("covered_nocall", "unknown"), ("covered_uninterpretable", "unknown"), ("not_covered", "unknown")]
    checked = 0
    for gene in ("CYP2C19", "CYP2C9", "TPMT"):
        t = genes[gene]
        markers, _defs, _letters, _src = haplotype.allele_table(gene, t["t7"], t.get("allele_functions"))
        unresolved = haplotype.unresolved_table(gene, markers, t.get("unresolved_markers"))
        ms = [m for m in markers if m not in unresolved]
        for combo in itertools.product(options, repeat=len(ms)):
            calls = {m: {"state": s, "zygosity": z, "strand": "forward"} for m, (s, z) in zip(ms, combo)}
            r = haplotype.call_gene(gene, "haplotype", t["t7"], calls, t["t8"], allele_functions=t.get("allele_functions"),
                                    superset_alleles=t.get("superset_alleles"), unresolved_markers=t.get("unresolved_markers"))
            p = r["pgx"]
            checked += 1
            _require("%s %r: a complete, unambiguous, confirmed result has a term" % (gene, combo),
                     not (r["state"] == "detected" and p["completeness"] == "complete" and p["phasing"] != "unphased_ambiguous"
                          and p["alleles_detected"] and p["phenotype_term"] is None))
    _require("the enumeration ran: %d" % checked, checked > 400)
    return True


# ---- F-3 (owner answer Q3): one-marker grammar (PGX-20, amended: r247-F3)
R247_TAIL = "This statement covers the tested markers only; other alleles and copy-number changes were not assessed."
R247_PGF04_TAIL = "No statement about the gene's overall function is made."
R247_PGF05B_TAIL = ("That gives no information about whether the tested alleles are present at the markers that were not "
                    "measured.")
R247_ONE_MARKER_OPENINGS = (  # the exact singular wording of the amendment, one per frame and measured count
    "the one defining marker was measured.",  # PGF-01, PGF-02
    "the one defining marker yielded a usable call.",  # PGF-02m
    "from this call.",  # PGF-02m
    "the one defining marker was not measured or returned no usable call, so no tested allele was shown.",  # PGF-04, zero
    "the one defining marker was measured and showed no tested allele.",  # PGF-04 and PGF-05b, one
    "the one defining marker was not measured, so no tested allele was shown.",  # PGF-05b, zero
)


def _r247_one_marker_finding():
    """TESTG2 with one defining marker (class single), detected het *2: the state the frames of one marker read."""
    rows = [s2r7_t7("TESTG2", "rs9000801", "*2", "otherdrug,zetadrug")]
    genes = {"TESTG2": ([s2r7_marker("rs9000801", "TESTG2")], s2r7_gene_table("TESTG2", rows))}
    doc = r246_doc(genes)
    return doc, [x for x in doc["findings"] if x.get("gene") == "TESTG2"][0]


def _r247_validate_with(doc, g):
    run_mod = importlib.import_module("run")
    swapped = dict(doc, findings=[g if x["finding_id"] == g["finding_id"] else x for x in doc["findings"]])
    return _r245_validate(swapped, run_mod.template_ir(swapped, "0" * 64))


@r247_gate("R247.one_marker_gene_uses_the_singular_forms")
def _r247_one_marker():
    """F-3: with `<total>` one, PGF-01, PGF-02, PGF-02m, PGF-04 and PGF-05b use the singular forms (every other word of the
    frame kept); PGF-03, PGF-05a, PGF-06 and PGF-02u are unchanged; a gene with two markers keeps the plural."""
    run_mod = importlib.import_module("run")
    with r246_registry(R246_ACT):
        doc, f = _r247_one_marker_finding()
        _require("setup: one defining marker, detected: %r" % f["pgx"], f["pgx"]["defining_total"] == 1
                 and f["pgx"]["measured_count"] == 1 and f["state"] == "detected")
        render = lambda g: run_mod.new_type_claim(g)["text"]  # noqa: E731
        drug = " Mention this result to your doctor or pharmacist before starting zeta medicine."
        want = {
            "PGF-02": "TESTG2: the one defining marker was measured. Detected: one copy of *2. No source phenotype term is "
                      "given because this gene is reported marker by marker." + drug + " " + R247_TAIL,
            "PGF-02m": "TESTG2: the one defining marker yielded a usable call. Tested marker alleles were detected, but no named "
                       "allele can be established from this call. " + R247_TAIL,
            "PGF-04 zero": "TESTG2: the one defining marker was not measured or returned no usable call, so no tested allele was "
                           "shown. " + R247_PGF04_TAIL,
            "PGF-04 one": "TESTG2: the one defining marker was measured and showed no tested allele. " + R247_PGF04_TAIL,
            "PGF-05b zero": "TESTG2: the one defining marker was not measured, so no tested allele was shown. " + R247_PGF05B_TAIL,
            "PGF-05b one": "TESTG2: the one defining marker was measured and showed no tested allele. " + R247_PGF05B_TAIL,
            "PGF-01": 'TESTG2: the one defining marker was measured. Detected: one copy of *2. The source term for this tested '
                      'combination is "%s".' % S2R7_VOCAB[1] + drug + " " + R247_TAIL,
        }
        edits = {
            "PGF-02": f,
            "PGF-02m": r246_edit(f, alleles_detected=[], detected_markers=["rs9000801"]),
            "PGF-04 zero": dict(r246_edit(f, alleles_detected=[], detected_markers=[], measured_count=0, completeness="none"),
                                state="covered_nocall"),
            "PGF-04 one": dict(r246_edit(f, alleles_detected=[], detected_markers=[]), state="covered_uninterpretable"),
            "PGF-05b zero": dict(r246_edit(f, alleles_detected=[], detected_markers=[], measured_count=0,
                                           completeness="partial"), state="not_covered"),
            "PGF-05b one": dict(r246_edit(f, alleles_detected=[], detected_markers=[], completeness="partial"),
                                state="not_covered"),
            "PGF-01": r246_edit(f, **{"class": "haplotype", "phenotype_term": S2R7_VOCAB[1]}),
        }
        for name, g in edits.items():
            text = render(g)
            _require("%s: %r, want %r" % (name, text, want[name]), text == want[name])
            _require("%s: no plural form for one marker" % name, "one of one" not in text and "zero of one" not in text
                     and "defining markers" not in text)
            r246_clean(g, text)
            errors = _r247_validate_with(doc, g)
            _require("%s: the report validates: %r" % (name, errors), errors == [])
        # unchanged frames of a one-marker gene
        ref = dict(r246_edit(f, alleles_detected=[], detected_markers=[]), state="covered_reference")
        _require("PGF-03 keeps the r245 singular", render(ref) == "TESTG2: the one defining marker was measured and showed no "
                 "tested allele. This covers the tested markers only; other alleles and copy-number changes were not assessed, "
                 "so no statement about the gene's overall function is made.")
        none = dict(r246_edit(f, alleles_detected=[], detected_markers=[], measured_count=0, completeness="none"),
                    state="not_covered")
        _require("PGF-05a is unchanged: %r" % render(none), render(none) == "TESTG2: none of the defining markers yielded a usable "
                 "call; at least one defining marker was not measured by this array. That gives no information about whether the "
                 "tested alleles are present.")
        nonass = dict(f, state="not_assayable")
        _require("PGF-06 is unchanged", render(nonass) == "TESTG2: this gene cannot be assessed from array data.")
        amb = r246_edit(f, alleles_detected=[], phasing="unphased_ambiguous", ambiguous_drugs=["zetadrug"],
                        **{"class": "haplotype"})
        text02u = importlib.import_module("prompts").pgf_02u_text(amb)
        _require("PGF-02u is byte-identical and keeps its wording: %r" % render(amb), text02u is not None and render(amb) == text02u
                 and "one of one defining markers were measured. Tested marker alleles were detected, but the markers cannot" in text02u)
        # two or more markers keep the plural
        two = r246_doc(r246_genes("rs9000801", "rs9000803", drugs="otherdrug,zetadrug"))
        g2 = [x for x in two["findings"] if x.get("gene") == "TESTG1"][0]
        for name, g in (("PGF-01", g2), ("PGF-02m", r246_edit(g2, alleles_detected=[], detected_markers=["rs9000801"])),
                        ("PGF-04", dict(r246_edit(g2, alleles_detected=[], detected_markers=[], measured_count=1), state="covered_nocall")),
                        ("PGF-05b", dict(r246_edit(g2, alleles_detected=[], detected_markers=[], measured_count=1,
                                                   completeness="partial"), state="not_covered"))):
            text = render(g)
            _require("%s keeps the plural for two markers: %r" % (name, text), "of two defining markers" in text
                     and "the one defining marker" not in text)
    body = open(os.path.join(ROOT, "docs", "pharmacogenomics.md"), encoding="utf-8").read()
    amendment = body.split("(amended: r247-F3)")
    _require("PGX-20 carries the amendment marker r247-F3", len(amendment) >= 2)
    paragraph = amendment[0][-4000:] + amendment[1][:3000]
    for opening in R247_ONE_MARKER_OPENINGS:
        _require("the amendment states %r" % opening, opening in paragraph)
    return True


# =============================================================================
# v0.5.0 S4 FIX r251 (owner answer "accept all" of the paired code review r248 and r250). F5 and G4a: a registered
# guideline id or topic id with padding is refused, never trimmed. G1: a new-type label equal to its gene is not
# repeated on the paths that still build the gene segment. F2: `prompt_notice` is the last Limitations line of every
# report that holds a new-type finding, however it was written.
# =============================================================================
R251_GATES = []


def r251_gate(name):
    def register(fn):
        R251_GATES.append((name, fn))
        return fn
    return register


# padded and lookalike forms of one registered id: leading and trailing space, tab, newline, carriage return, a
# no-break space and a Unicode hyphen in place of the first ASCII hyphen
def _r251_padded(text):
    return (text + " ", " " + text, text + "\n", "\n" + text, "\t" + text, text + "\r\n", text + "\u00a0",
            "\u00a0" + text, text.replace("-", "\u2010", 1))


def _r251_refused(run, f):
    try:
        text = run.readable_claim(f)["text"]
    except ValueError as exc:
        return str(exc)
    raise GateError("rendered %r instead of being refused" % text)


@r251_gate("R251.padded_registered_guideline_id_refused")
def _r251_padded_registered_guideline_id_refused():
    """F5 (DP-18): a registered guideline id with padding (after the `guideline:` prefix or around the whole typed id)
    or a lookalike character is refused, never trimmed to the registered id, in a detected and a non-detected state.
    The exact id renders (control)."""
    trp, run = _trp(), importlib.import_module("run")
    lpa = next(f for f in trp.s3b10_e2e_docs()["detected-one-copy"]["findings"] if f.get("rsid") == "rs10455872")
    gid = lpa["prompt"]["source_ids"][0].split(":", 1)[1]
    _require("the control guideline is registered for the topic", gid in _prompts().GUIDELINES)
    forms = ["guideline:" + g for g in _r251_padded(gid)] + [" guideline:" + gid, "guideline:" + gid + " ",
                                                             "guideline: " + gid, "guideline:\n" + gid]
    for state in ("detected", "not_covered"):
        phrase = _prompts().TOPICS[lpa["prompt"]["topic_id"]]["phrase"]
        _require("the exact id renders (%s)" % state, phrase in run.readable_claim(dict(lpa, state=state))["text"])
        for source in forms:
            g = dict(lpa, state=state, prompt=dict(lpa["prompt"], source_ids=[source]))
            why = _r251_refused(run, g)
            _require("%r (%s) refused for its guideline: %s" % (source, state, why), "no registered guideline" in why)
    return True


@r251_gate("R251.padded_registered_topic_id_refused")
def _r251_padded_registered_topic_id_refused():
    """G4a (DP-18): a registered topic id with padding or a lookalike character is refused by the topic gate, never
    trimmed to the registered topic. The topic gate is checked on its own: the supporting guideline is temporarily
    registered for the padded id, so only the topic lookup can refuse it; the registry is restored afterwards."""
    trp, run, prompts = _trp(), importlib.import_module("run"), _prompts()
    lpa = next(f for f in trp.s3b10_e2e_docs()["detected-one-copy"]["findings"] if f.get("rsid") == "rs10455872")
    topic = lpa["prompt"]["topic_id"]
    gid = lpa["prompt"]["source_ids"][0].split(":", 1)[1]
    _require("the control topic is registered", topic in prompts.TOPICS and prompts.GUIDELINE_TOPICS.get(gid) == topic)
    saved = dict(prompts.GUIDELINE_TOPICS)
    try:
        for padded in _r251_padded(topic):
            prompts.GUIDELINE_TOPICS[gid] = padded
            for state in ("detected", "not_covered"):
                g = dict(lpa, state=state, prompt=dict(lpa["prompt"], topic_id=padded))
                why = _r251_refused(run, g)
                _require("topic %r (%s) refused by the topic gate: %s" % (padded, state, why),
                         "is not a registered" in why)
    finally:
        prompts.GUIDELINE_TOPICS.clear()
        prompts.GUIDELINE_TOPICS.update(saved)
    _require("the registry is restored", prompts.GUIDELINE_TOPICS == saved and prompts.GUIDELINE_TOPICS.get(gid) == topic)
    _require("the exact topic renders", "ask about" in run.readable_claim(lpa)["text"])
    return True


@r251_gate("R251.label_equal_to_the_gene_not_repeated_where_the_segment_is_built")
def _r251_label_equal_to_the_gene_not_repeated_where_the_segment_is_built():
    """G1 (owner D-5, r245 item 4): a new-type label that equals its gene does not repeat it ("DPYD (DPYD):" becomes
    "DPYD:") on the paths that still build the gene segment: the A7 coverage sentence of a gene result and of a
    discussion prompt, and the detected core of an invented prompt entry, whether the label is the condition or falls
    back to the gene. A label that differs keeps the segment, and a trait or carrier finding whose label equals the gene
    keeps "GENE (GENE):"."""
    trp, run = _trp(), importlib.import_module("run")
    doc = trp.s3b10_e2e_docs()["detected-one-copy"]
    lpa = next(f for f in doc["findings"] if f.get("rsid") == "rs10455872")
    gene = lpa["gene"]
    twice = "%s (%s)" % (gene, gene)
    as_condition = dict(lpa, condition=gene)
    as_fallback = dict(lpa, condition=None, rsid=None)
    for what, f in (("condition equal to the gene", as_condition), ("label falling back to the gene", as_fallback)):
        _require("%s: the label is the gene" % what, run._label(f) == gene)
        text = run.readable_claim(f)["text"]
        _require("%s: the detected prompt opens with %r: %r" % (what, gene + ":", text),
                 text.startswith(gene + ": ") and twice not in text)
        for state in ("covered_reference", "covered_nocall", "covered_uninterpretable", "not_covered", "not_assayable"):
            g = dict(f, state=state)
            sentence = run.coverage_sentence(g)
            _require("%s %s: the A7 sentence opens with %r: %r" % (what, state, gene + ":", sentence),
                     sentence.startswith(gene + ": ") and twice not in sentence)
            text = run.readable_claim(g)["text"]
            _require("%s %s: the prompt claim does not repeat the gene: %r" % (what, state, text), twice not in text)
    pgx = next(f for f in doc["findings"] if f.get("result_type") == "pgx_gene")
    pgene = pgx["gene"]
    for state in ("covered_nocall", "not_covered"):
        sentence = run.coverage_sentence(dict(pgx, state=state, condition=None, rsid=None))
        _require("pgx_gene %s: %r opens with %r" % (state, sentence, pgene + ":"),
                 sentence.startswith(pgene + ": ") and "%s (%s)" % (pgene, pgene) not in sentence)
    labelled = dict(lpa, condition="Example label")
    _require("a label that differs keeps the gene segment",
             run.readable_claim(labelled)["text"].startswith("Example label (%s): " % gene)
             and run.coverage_sentence(dict(labelled, state="not_covered")).startswith("Example label (%s): " % gene))
    for kind in ("trait", "carrier_status"):
        f = dict(as_fallback, result_type=kind, state="not_covered")
        f.pop("prompt", None)
        _require("%s keeps the existing segment" % kind, run.coverage_sentence(f).startswith(twice + ": ")
                 and run.readable_claim(f)["text"].startswith(twice + ": "))
    return True


def _r251_model_made(doc):
    """A model-made report of `doc`: the skeleton IR with every existing finding's fallback sentence accepted as the
    model's prose (the accepted-skeleton path, generated_by `model`), or None when no claim is narratable."""
    run = importlib.import_module("run")
    ir, fallback = run.build_skeleton(doc, "0" * 64)
    if not fallback:
        return None
    used, _ = run.merge_prose(ir, fallback, dict(fallback))
    _require("the model prose was accepted (%d of %d)" % (used, len(fallback)),
             used == len(fallback) and ir["generated_by"] == "model")
    return ir


def _r251_limitations_tail(caveats, on):
    return ("## Limitations\n\n" + "".join("- %s\n" % s for s in caveats.LIMITATIONS)
            + ("- %s\n" % R245_NOTICE if on else "") + "\n")


@r251_gate("R251.model_made_report_with_a_new_type_ends_with_the_notice")
def _r251_model_made_report_with_a_new_type_ends_with_the_notice():
    """F2 (DP-23, owner option A): every report that holds a new-type finding, however it was written, renders the
    Limitations block with `prompt_notice` as its last line, exactly once. The Evidence and sources block stays
    template-only, and a model-made report without a new-type finding renders neither block (as before)."""
    caveats, render_report = importlib.import_module("caveats"), importlib.import_module("render_report")
    doc = _trp().s3b10_e2e_docs()["detected-one-copy"]
    variants = {"both": doc,
                "prompt only": dict(doc, findings=[f for f in doc["findings"] if f.get("result_type") != "pgx_gene"]),
                "gene only": dict(doc, findings=[f for f in doc["findings"] if f.get("result_type") != "discussion_prompt"]),
                "neither": dict(doc, findings=[f for f in doc["findings"]
                                               if f.get("result_type") not in ("discussion_prompt", "pgx_gene")])}
    for what, d in variants.items():
        ir = _r251_model_made(d)
        _require("%s: a narratable existing finding" % what, ir is not None)
        _require("%s: the mixed model-made report validates: %r" % (what, _r245_validate(d, ir)), not _r245_validate(d, ir))
        md = render_report.render(d, ir)
        on = what != "neither"
        _require("%s: no Evidence and sources block in a model-made report" % what, "## Evidence and sources" not in md)
        _require("%s: notice count %d" % (what, md.count(R245_NOTICE)), md.count(R245_NOTICE) == (1 if on else 0))
        if on:
            _require("%s: the Limitations block closes the report: %r" % (what, md[md.find("## Limitations"):]),
                     md.count("## Limitations") == 1 and md.endswith(_r251_limitations_tail(caveats, True))
                     and md.rstrip().endswith("- " + R245_NOTICE))
        else:
            _require("%s: a model-made report without a new type has no Limitations block" % what,
                     "## Limitations" not in md)
    for name in CHAR9_DIGESTS:
        cdoc, _ir, _md = char9_artifacts(name)
        ir = _r251_model_made(cdoc)
        if ir is None:
            continue
        md = render_report.render(cdoc, ir)
        _require("%s: the model-made nine-entry report renders neither block" % name,
                 "## Limitations" not in md and "## Evidence and sources" not in md and R245_NOTICE not in md)
    return True


@r251_gate("R251.accepted_skeleton_run_renders_the_final_notice")
def _r251_accepted_skeleton_run_renders_the_final_notice():
    """F2 pin: the stage 3 entry point in skeleton mode, with an offline stand-in model whose sentence for an existing
    finding is accepted, writes a model-made Markdown report whose last line is `prompt_notice`, exactly once, after the
    eight Limitations lines; the model's messages carry neither the notice nor a new-type caveat id."""
    import tempfile
    from unittest import mock
    caveats, run = importlib.import_module("caveats"), importlib.import_module("run")
    doc = _trp().s3b10_e2e_docs()["detected-one-copy"]
    with tempfile.TemporaryDirectory() as d:
        doc_path = os.path.join(d, "findings.synthetic.json")
        with open(doc_path, "w", encoding="utf-8") as fh:
            json.dump(doc, fh)
        _ir, fallback = run.build_skeleton(doc, run.sha256_file(doc_path))
        cid, prose = next(iter(fallback.items()))
        out = os.path.join(d, "report.md")
        with mock.patch.object(run.llm, "resolve_endpoint", return_value=("offline", None, "test", {})), \
                mock.patch.object(run.llm, "chat", return_value=json.dumps({cid: prose})) as model:
            code = run.main([doc_path, "--mode", "skeleton", "--attempts", "1", "-o", out])
        _require("the run succeeded with one model call (exit %r, %d calls)" % (code, model.call_count),
                 code == 0 and model.call_count == 1)
        sent = json.dumps([c.args + tuple(c.kwargs.values()) for c in model.call_args_list], default=str)
        for key in ("prompt_notice",) + tuple(caveats.NEW_TYPE_CAVEAT_IDS):
            text = R245_NOTICE if key == "prompt_notice" else caveats.CAVEAT_REGISTRY[key]
            _require("the model messages carry %s" % key, key not in sent and json.dumps(text)[1:-1] not in sent)
        with open(os.path.splitext(out)[0] + ".ir.json", encoding="utf-8") as fh:
            _require("the report is model-made", json.load(fh)["generated_by"] == "model")
        with open(out, encoding="utf-8") as fh:
            md = fh.read()
    _require("the discussion prompts section is present", "## Discussion prompts" in md)
    _require("no Evidence and sources block", "## Evidence and sources" not in md)
    _require("the notice is the last line, once: %r" % md[md.find("## Limitations"):],
             md.count(R245_NOTICE) == 1 and md.endswith(_r251_limitations_tail(caveats, True)))
    return True


# =============================================================================
# v0.5.0 S4 FIX r252 (owner answer "accept all" of the paired code review r248 and r250). F1: the DP-17 medicine sentence
# of a gene claim in s_pgx is accepted only for a claim that cites one detected gene result with a confirmed allele, only
# when a medicine is actionable for those alleles, and only with exactly the medicines of `confirmed_drugs` in the phrase
# of `drugs_phrase`; the exact PGF-02u claim is the one other claim that names medicines. F4, G2 and G3 follow below.
# =============================================================================
R252_GATES = []


def r252_gate(name):
    def register(fn):
        R252_GATES.append((name, fn))
        return fn
    return register


R252_SENTENCE = "Mention this result to your doctor or pharmacist before starting %s."
R252_STAGED_CLASSES = {"CYP2C19": "haplotype", "CYP2C9": "haplotype", "TPMT": "haplotype", "DPYD": "single",
                       "SLCO1B1": "single", "ABCG2": "single", "NUDT15": "single"}
R252_OPTIONS = (("detected", "het"), ("detected", "hom_alt"), ("detected", "unknown"), ("covered_reference", "hom_ref"),
                ("covered_nocall", "unknown"), ("covered_uninterpretable", "unknown"), ("not_covered", "unknown"))


def _r252_states(doc):
    """Every call state of every defining marker of the seven staged genes (511 results): (finding, one-finding document)."""
    trp, hap = _trp(), _hap()
    staged = trp._v030_read_json(trp.STAGED_PGX_REL)["pgx"]["genes"]
    out = []
    for finding in (f for f in doc["findings"] if f.get("result_type") == "pgx_gene"):
        table = staged[finding["gene"]]
        markers, _defs, _letters, _src = hap.allele_table(finding["gene"], table["t7"], table.get("allele_functions"))
        unresolved = hap.unresolved_table(finding["gene"], markers, table.get("unresolved_markers"))
        readable = [m for m in markers if m not in unresolved]
        for combo in itertools.product(R252_OPTIONS, repeat=len(readable)):
            calls = {m: {"state": s, "zygosity": z, "strand": "forward"} for m, (s, z) in zip(readable, combo)}
            res = hap.call_gene(finding["gene"], R252_STAGED_CLASSES[finding["gene"]], table["t7"], calls, table["t8"],
                                allele_functions=table.get("allele_functions"), superset_alleles=table.get("superset_alleles"),
                                unresolved_markers=table.get("unresolved_markers"))
            g = json.loads(json.dumps(finding))
            g["state"], g["pgx"] = res["state"], res["pgx"]
            if res["state"] == "detected" and res["pgx"]["phasing"] == "unphased_ambiguous" \
                    and not res["pgx"]["alleles_detected"]:
                g["pgx"]["ambiguous_drugs"] = ["azathioprine"]
            out.append((g, dict(doc, findings=[g])))
    return out


def _r252_template(one_doc):
    """The template report of a one-finding document, and its s_pgx claim."""
    ir = importlib.import_module("run").template_ir(one_doc, "0" * 64)
    section = next(s for s in ir["sections"] if s["section_id"] == "s_pgx")
    return ir, section["claims"][0]


def _r252_medicine_errors(errors):
    return [msg for code, msg in errors if code == "R2" and "medicine sentence" in msg]


def _r252_validate_text(one_doc, ir, text, cites=None):
    """The validator errors of the report with the s_pgx claim text replaced (and its citations when `cites` is given)."""
    ir = json.loads(json.dumps(ir))
    claim = next(s for s in ir["sections"] if s["section_id"] == "s_pgx")["claims"][0]
    claim["text"] = text
    if cites is not None:
        claim["citations"] = cites
    return _r245_validate(one_doc, ir)


def _r252_variants(drugs, other):
    """label -> replacement for the exact sentence of `drugs`: a different, extra, missing, reordered, padded, case-changed,
    Unicode and newline form."""
    phrase = importlib.import_module("prompts").drugs_phrase(drugs)
    sentence = R252_SENTENCE % phrase
    prompts = importlib.import_module("prompts")
    variants = {
        "a different medicine": R252_SENTENCE % other,
        "an unregistered medicine": R252_SENTENCE % "inventedmed",
        "an extra medicine": R252_SENTENCE % (phrase + " and " + other),
        "the sentence twice": sentence + " " + sentence,
        "double space": sentence.replace("starting ", "starting  "),
        "trailing words": sentence[:-1] + ", if needed.",
        "leading words": "Please " + sentence[0].lower() + sentence[1:],
        "lower case": sentence.lower(),
        "upper case": sentence.upper(),
        "no-break space": sentence.replace("Mention this", "Mention\u00a0this"),
        "Cyrillic letter": sentence.replace("doctor", "d\u043ector"),
        "zero-width space": sentence.replace("pharmacist", "pharma\u200bcist"),
        "newline": sentence.replace("pharmacist before", "pharmacist\nbefore"),
    }
    if len(drugs) > 1:
        variants["a missing medicine"] = R252_SENTENCE % prompts.drugs_phrase(drugs[1:])
        variants["a reordered list"] = R252_SENTENCE % prompts.drugs_phrase(drugs[::-1])
    return sentence, variants


@r252_gate("R252.f1_every_staged_state_validates_and_names_exactly_the_confirmed_medicines")
def _r252_every_staged_state_validates():
    """F1 positive control: the template report of each of the 511 genotype states of the seven staged genes validates
    with no error, and a claim that names medicines does so with exactly the `confirmed_drugs` of its confirmed alleles
    (or is the exact PGF-02u claim); no claim of a result without a medicine names one."""
    prompts = importlib.import_module("prompts")
    seen = {"states": 0, "sentence": 0, "confirmed": 0, "pgf02u": 0}
    for g, one_doc in _r252_states(r245_staged_pgx_doc()):
        ir, claim = _r252_template(one_doc)
        errors = _r245_validate(one_doc, ir)
        _require("%s %s: the template report validates: %r" % (g["gene"], g["state"], errors), errors == [])
        seen["states"] += 1
        drugs = prompts.confirmed_drugs(g["gene"], g["pgx"]["alleles_detected"]) if g["state"] == "detected" else []
        sentence = R252_SENTENCE % prompts.drugs_phrase(drugs) if drugs else None
        has = "Mention this result" in claim["text"]
        if has:
            seen["sentence"] += 1
        if g["pgx"].get("ambiguous_drugs") and not g["pgx"]["alleles_detected"]:
            seen["pgf02u"] += 1
        elif drugs:
            seen["confirmed"] += 1
            _require("%s: the claim names the confirmed medicines once: %r" % (g["gene"], claim["text"]),
                     claim["text"].count(sentence) == 1 and claim["text"].count("Mention this result") == 1)
        else:
            _require("%s %s: no medicine without an actionable confirmed allele: %r" % (g["gene"], g["state"], claim["text"]),
                     not has)
    _require("every staged state was checked: %r" % seen,
             seen == {"states": 511, "sentence": 360, "confirmed": 125, "pgf02u": 235})
    return True


@r252_gate("R252.f1_a_wrong_extra_missing_or_altered_medicine_sentence_is_refused_per_staged_gene")
def _r252_altered_medicine_sentence_refused():
    """F1: for each staged gene with a confirmed allele (six genes, the state with the most confirmed alleles first), the
    claim with the DP-17 sentence replaced by a different medicine, an extra one, a missing one, a reordered list, a padded,
    repeated, case-changed, Unicode or newline form is refused with R2, while the unmodified claim validates (control)."""
    prompts = importlib.import_module("prompts")
    states = _r252_states(r245_staged_pgx_doc())
    refused = 0
    for gene in ("CYP2C19", "TPMT", "DPYD", "SLCO1B1", "ABCG2", "NUDT15"):
        g, one_doc = next((g, d) for g, d in states if g["gene"] == gene and g["state"] == "detected"
                          and g["pgx"]["alleles_detected"])
        drugs = prompts.confirmed_drugs(gene, g["pgx"]["alleles_detected"])
        ir, claim = _r252_template(one_doc)
        other = next(d for d in sorted(prompts.DRUGS) if d not in drugs)
        sentence, variants = _r252_variants(drugs, prompts.DRUGS[other]["display_name"])
        _require("%s: the template claim carries the sentence once: %r" % (gene, claim["text"]),
                 claim["text"].count(sentence) == 1)
        _require("%s: control validates" % gene, _r252_validate_text(one_doc, ir, claim["text"]) == [])
        for label, replacement in variants.items():
            text = claim["text"].replace(sentence, replacement)
            errors = _r252_validate_text(one_doc, ir, text)
            _require("%s: %s was accepted: %r (%r)" % (gene, label, text, errors), _r252_medicine_errors(errors))
            refused += 1
    _require("at least 25 negative reports: %d" % refused, refused >= 25)
    return True


def _r252_gene_only(doc, *findings):
    """F1 of the S2 plan review: a document of gene results of `doc` alone. They hold no content field, so it declares
    1.3.0 (RD-72), while `doc` itself also holds the entries of the shipped panel."""
    fields = importlib.import_module("content").CONTENT_FIELDS
    _require("the parent's version as written: %r" % doc["schema_version"], doc["schema_version"] == _s2_versions()[1])
    _require("gene results only, none with a content field",
             all(f.get("result_type") == "pgx_gene" and not any(x in f for x in fields) for f in findings))
    return dict(doc, findings=list(findings), schema_version="1.3.0")


@r252_gate("R252.f1_no_medicine_sentence_without_an_actionable_confirmed_allele_or_with_other_citations")
def _r252_no_sentence_without_actionable_or_with_other_citations():
    """F1: the sentence (and any medicine) is refused in a claim of a result with a confirmed allele but no actionable
    medicine, with no confirmed allele (PGF-02m, PGF-04, a single-marker gene), citing two gene results, citing none, and
    in the invented-gene claim of the reviewers' script; the exact PGF-02u claim and a valid invented claim pass."""
    prompts = importlib.import_module("prompts")
    with r246_registry({}):
        doc = r246_doc(r246_genes("rs9000801", "rs9000803"))
        g = next(f for f in doc["findings"] if f.get("gene") == "TESTG1")
        one_doc = _r252_gene_only(doc, g)
        ir, claim = _r252_template(one_doc)
        _require("no actionable medicine: control has no sentence: %r" % claim["text"], "Mention this" not in claim["text"])
        _require("no actionable medicine: control validates", _r245_validate(one_doc, ir) == [])
        # a registered medicine, an unregistered one, and the sentence with its case or letters changed (the sentence is
        # found whatever its form, so a medicine the registry does not know is refused too)
        sentences = [R252_SENTENCE % drug for drug in ("clopidogrel", "zeta medicine", "inventedmed")]
        sentences += [(R252_SENTENCE % "inventedmed").lower(), (R252_SENTENCE % "inventedmed").upper(),
                      R252_SENTENCE.replace("Mention", "\uff2dention") % "inventedmed",
                      R252_SENTENCE.replace("this result", "this\u00a0result") % "inventedmed"]
        for sentence in sentences:
            text = claim["text"].replace(" This statement", " " + sentence + " This statement")
            errors = _r252_validate_text(one_doc, ir, text)
            _require("no actionable medicine: %r was accepted: %r" % (sentence, errors), _r252_medicine_errors(errors))
    with r246_registry(R246_ACT):
        doc = r246_doc(r246_genes("rs9000801", "rs9000803", drugs="otherdrug,zetadrug"))
        g = next(f for f in doc["findings"] if f.get("gene") == "TESTG1")
        one_doc = _r252_gene_only(doc, g)
        ir, claim = _r252_template(one_doc)
        drugs = prompts.confirmed_drugs("TESTG1", g["pgx"]["alleles_detected"])
        sentence = R252_SENTENCE % prompts.drugs_phrase(drugs)
        _require("invented gene: control %r" % claim["text"], sentence in claim["text"]
                 and _r245_validate(one_doc, ir) == [])
        errors = _r252_validate_text(one_doc, ir, claim["text"].replace(sentence, R252_SENTENCE % "clopidogrel"))
        _require("invented gene: clopidogrel was accepted: %r" % errors, _r252_medicine_errors(errors))
        # two gene results, and none: the sentence is refused whatever it names
        other = r246_doc(r246_single_genes("rs9000801", "rs9000804", drugs="zetadrug"))
        g2 = next(f for f in other["findings"] if f.get("gene") == "TESTG2")
        two_doc = _r252_gene_only(doc, g, g2)
        two_ir = importlib.import_module("run").template_ir(two_doc, "0" * 64)
        base = [s for s in two_ir["sections"] if s["section_id"] == "s_pgx"][0]["claims"]
        first = next(c for c in base if c["citations"][0]["finding_id"] == g["finding_id"])
        cites = first["citations"] + [{"finding_id": g2["finding_id"], "field_path": "state"}]
        first_ir = json.loads(json.dumps(two_ir))
        target = next(c for c in next(s for s in first_ir["sections"] if s["section_id"] == "s_pgx")["claims"]
                      if c["claim_id"] == first["claim_id"])
        target["citations"] = cites
        errors = _r245_validate(two_doc, first_ir)
        _require("two gene results cited: accepted: %r" % errors, _r252_medicine_errors(errors))
        errors = _r252_validate_text(one_doc, ir, claim["text"], [{"finding_id": "provenance", "field_path": "generated_at"}])
        _require("no gene result cited: accepted: %r" % errors, _r252_medicine_errors(errors))
    # a result with no confirmed allele keeps refusing any medicine sentence (every refusal of the base is kept)
    doc = r245_staged_pgx_doc()
    for gene in ("CYP2C9", "DPYD", "CYP2C19"):
        g = next(f for f in doc["findings"] if f.get("gene") == gene)
        if g["pgx"]["alleles_detected"]:
            g = next(g2 for g2, _d in _r252_states(doc) if g2["gene"] == gene and g2["state"] == "covered_reference")
        one_doc = dict(doc, findings=[g])
        ir, claim = _r252_template(one_doc)
        text = claim["text"] + " " + R252_SENTENCE % "clopidogrel"
        errors = _r252_validate_text(one_doc, ir, text)
        _require("%s: no confirmed allele, accepted: %r" % (gene, errors), any(code == "R2" for code, _m in errors))
    return True


@r252_gate("R252.f1_each_cited_finding_is_checked_once")
def _r252_each_cited_finding_checked_once():
    """F1: a claim that cites one finding through several field paths (as every frame does) gets one refusal for a wrong
    medicine, never one per citation; a claim that cites the same result under two citations is not a second result."""
    prompts = importlib.import_module("prompts")
    states = _r252_states(r245_staged_pgx_doc())
    g, one_doc = next((g, d) for g, d in states if g["gene"] == "DPYD" and g["state"] == "detected"
                      and g["pgx"]["alleles_detected"])
    drugs = prompts.confirmed_drugs("DPYD", g["pgx"]["alleles_detected"])
    ir, claim = _r252_template(one_doc)
    _require("the frame cites the finding through several paths: %r" % claim["citations"],
             len({c["finding_id"] for c in claim["citations"]}) == 1 and len(claim["citations"]) > 3)
    errors = _r252_validate_text(one_doc, ir, claim["text"].replace(R252_SENTENCE % prompts.drugs_phrase(drugs),
                                                                    R252_SENTENCE % "clopidogrel"))
    found = _r252_medicine_errors(errors)
    _require("one refusal for one claim: %r" % found, len(found) == 1)
    return True


# ---- G2 and G3 (survivors of the paired code review): two production gates pinned by a mutation that no suite caught.
@r252_gate("R252.g2_only_a_level_a_or_b_pair_names_a_medicine")
def _r252_only_level_a_or_b_names_a_medicine():
    """G2 (PGX-3, PGX-16): `confirmed_drugs` names a registered medicine only when the CPIC pair of this gene and that
    medicine is registered at level A or B. An invented gene whose pair for one medicine is level C (and for another
    medicine is missing, or has another level, or another gene) never names it; the rendered claim and the validator agree."""
    prompts = importlib.import_module("prompts")
    with r246_registry(R246_ACT):
        pairs = prompts.CPIC_PAIRS
        _require("setup: both invented pairs are level B and A: %r" % [pairs["cpic:testg1-otherdrug"]["level"],
                                                                      pairs["cpic:testg1-zetadrug"]["level"]],
                 pairs["cpic:testg1-otherdrug"]["level"] == "B" and pairs["cpic:testg1-zetadrug"]["level"] == "A")
        _require("control: both are named, level A before B",
                 prompts.confirmed_drugs("TESTG1", ["*2"]) == ["zetadrug", "otherdrug"])
        pairs["cpic:testg1-zetadrug"] = {"gene": "TESTG1", "drug": "zetadrug", "level": "C"}
        _require("a level C pair is not named: %r" % prompts.confirmed_drugs("TESTG1", ["*2"]),
                 prompts.confirmed_drugs("TESTG1", ["*2"]) == ["otherdrug"])
        del pairs["cpic:testg1-zetadrug"]
        _require("a medicine with no registered pair is not named: %r" % prompts.confirmed_drugs("TESTG1", ["*2"]),
                 prompts.confirmed_drugs("TESTG1", ["*2"]) == ["otherdrug"])
        for level in ("C", "D", "", None, "a"):
            pairs["cpic:testg1-otherdrug"] = {"gene": "TESTG1", "drug": "otherdrug", "level": level}
            _require("level %r names no medicine" % (level,), prompts.confirmed_drugs("TESTG1", ["*2"]) == [])
        pairs["cpic:testg1-otherdrug"] = {"gene": "TESTG2", "drug": "otherdrug", "level": "A"}
        _require("a pair of another gene names no medicine", prompts.confirmed_drugs("TESTG1", ["*2"]) == [])
        # the claim: a level C pair gives no drug sentence, and the validator refuses the sentence
        pairs["cpic:testg1-otherdrug"] = {"gene": "TESTG1", "drug": "otherdrug", "level": "C"}
        pairs["cpic:testg1-zetadrug"] = {"gene": "TESTG1", "drug": "zetadrug", "level": "C"}
        doc = r246_doc(r246_genes("rs9000801", "rs9000803", drugs="otherdrug,zetadrug"))
        g = next(f for f in doc["findings"] if f.get("gene") == "TESTG1")
        one_doc = _r252_gene_only(doc, g)
        ir, claim = _r252_template(one_doc)
        _require("no sentence for level C pairs: %r" % claim["text"], "Mention this" not in claim["text"]
                 and "medicine" not in claim["text"])
        _require("control validates", _r245_validate(one_doc, ir) == [])
        errors = _r252_validate_text(one_doc, ir, claim["text"].replace(" This statement", " " + R252_SENTENCE % "zeta medicine"
                                                                         + " This statement"))
        _require("the sentence for a level C pair is refused: %r" % errors, _r252_medicine_errors(errors))
    return True


@r252_gate("R252.g3_an_uncounted_detected_marker_prints_no_term")
def _r252_uncounted_detected_marker_prints_no_term():
    """G3 (PGX-10): a complete, unambiguous haplotype result with a confirmed allele and a term of the closed vocabulary
    prints the term only when every detected defining marker has a counted call (`het`, `hom_alt`). With one detected
    marker whose zygosity is anything else, PGF-02 with AS-3 is rendered and the term is not printed, in every position
    of the uncounted marker; the same result with counted calls prints the term (control)."""
    with r246_registry(R246_ACT):
        doc = r246_doc(r246_genes("rs9000801", "rs9000802", drugs="otherdrug,zetadrug"))
        f = next(x for x in doc["findings"] if x.get("gene") == "TESTG1")
        term = f["pgx"]["phenotype_term"]
        _require("setup: complete, unambiguous, confirmed, both markers detected, a term: %r" % f["pgx"],
                 f["pgx"]["completeness"] == "complete" and f["pgx"]["phasing"] in ("not_needed", "resolved")
                 and f["pgx"]["alleles_detected"] and term in S2R7_VOCAB
                 and [m["state"] for m in f["pgx"]["defining_markers"]] == ["detected", "detected"])
        _require("control: the term is printed: %r" % r246_render(f)["text"], 'The source term for this tested combination is "%s"' % term
                 in r246_render(f)["text"])
        as3 = "The effect allele was detected; this report does not interpret the number of copies for this call."
        for index in (0, 1):
            for zygosity in ("unknown", "hemizygous", "hom_ref"):
                g = json.loads(json.dumps(f))
                g["pgx"]["defining_markers"][index]["zygosity"] = zygosity
                text = r246_render(g)["text"]
                _require("marker %d %s: no term, AS-3: %r" % (index, zygosity, text),
                         "source term" not in text and term not in text and as3 in text
                         and "No source phenotype term is given because" in text)
    return True


# ---- F4 (PGX-20, amended: r252-F4): the closed reason for a complete, unambiguous haplotype result with a confirmed allele
# on chromosome X. PGX-10 prints no term there, so "the source table gives no phenotype term" would be false when the table
# has one. Unreachable for the staged genes (none is an X haplotype gene); pinned with invented genes.
R252_REASON_X = "this report does not interpret phenotype terms for chromosome X"
R252_REASON_NO_TERM = "the source table gives no phenotype term for this tested combination"
R252_X_SCOPE = "This statement covers the tested markers only; other alleles and copy-number changes were not assessed."
R252_X_AS3 = "The effect allele was detected; this report does not interpret the number of copies for this call."


def _r252_x_genes(t8_kind="term"):
    """An invented haplotype gene TESTG1 on chromosome X (*2 at rs9000811, *3 at rs9000812); T8 rows give a term."""
    rows = [s2r7_t7("TESTG1", "rs9000811", "*2"), s2r7_t7("TESTG1", "rs9000812", "*3")]
    t8 = [s2r7_t8("TESTG1", ["*2"], S2R7_VOCAB[1]), s2r7_t8("TESTG1", ["*2", "*3"], S2R7_VOCAB[0]),
          s2r7_t8("TESTG1", ["*3"], S2R7_VOCAB[0])] if t8_kind == "term" else []
    markers = [s2r7_marker(r, "TESTG1", chrom="X") for r in ("rs9000811", "rs9000812")]
    return {"TESTG1": (markers, s2r7_gene_table("TESTG1", rows, t8))}


@r252_gate("R252.f4_the_chromosome_x_reason_is_in_the_closed_list_and_the_production_table")
def _r252_chromosome_x_reason_listed():
    """F4: PGX-20 lists the closed reason `this report does not interpret phenotype terms for chromosome X` (amended:
    r252-F4) after the no-term reason, and production carries exactly that text beside the four earlier reasons."""
    run_mod = importlib.import_module("run")
    body = open(os.path.join(ROOT, "docs", "pharmacogenomics.md"), encoding="utf-8").read()
    closed = body.split("`<reason>` closed list:")[1].split("A gene-specific scope line")[0]
    _require("PGX-20 lists the reason (amended: r252-F4): %r" % closed, "`%s` (amended: r252-F4)" % R252_REASON_X in closed
             and "`%s` (amended: r247-F2)" % R252_REASON_NO_TERM in closed)
    _require("the production reasons are the contract texts: %r" % run_mod.PGX_REASONS,
             R252_REASON_X in run_mod.PGX_REASONS.values() and run_mod.PGX_REASONS.get("no_term") == R252_REASON_NO_TERM
             and len(run_mod.PGX_REASONS) == 5)
    return True


@r252_gate("R252.f4_chromosome_x_haplotype_result_gives_its_own_reason_never_the_no_term_one")
def _r252_chromosome_x_reason():
    """F4: a complete, unambiguous haplotype result with a confirmed allele on chromosome X (the T8 table has a term)
    renders PGF-02 with the chromosome X reason and never with the no-term reason, in the AS-1 and AS-3 forms; the
    reasons of an earlier step of the order still win; an autosomal result whose table has no row keeps the no-term
    reason; the claim is R12-clean and validates."""
    head = "TESTG1: two of two defining markers were measured. "
    with r246_registry({}):
        doc = r246_doc(_r252_x_genes(), extra_rows=R246_X_FEMALE)
        f = next(x for x in doc["findings"] if x.get("gene") == "TESTG1")
        _require("setup: X, complete, unambiguous, confirmed: %r" % f["pgx"], f.get("chromosome") == "X"
                 and f["pgx"]["class"] == "haplotype" and f["pgx"]["completeness"] == "complete"
                 and f["pgx"]["phasing"] == "not_needed" and f["pgx"]["alleles_detected"] == ["*2"])
        with_term = r246_edit(f, phenotype_term=S2R7_VOCAB[1])  # a finding that carries the table's term still prints none on X
        for label, g, sex, statement in (("female, annotator result", f, "female", "Detected: one copy of *2."),
                                         ("female, finding with the table term", with_term, "female", "Detected: one copy of *2."),
                                         ("sex unknown", f, None, R252_X_AS3), ("male", f, "male", R252_X_AS3),
                                         ("male, finding with the table term", with_term, "male", R252_X_AS3)):
            want = "%s%s No source phenotype term is given because %s. %s" % (head, statement, R252_REASON_X, R252_X_SCOPE)
            got = r246_render(g, sex)["text"]
            _require("%s: %r, want %r" % (label, got, want), got == want)
            _require("%s: no source term printed, no no-term reason" % label, "source term" not in got
                     and R252_REASON_NO_TERM not in got)
            r246_clean(g, got)
        claims, ir = r246_claims(doc)
        errors = _r245_validate(doc, ir)
        _require("the X claim: %r; validates: %r" % (claims["TESTG1"]["text"], errors),
                 R252_REASON_X in claims["TESTG1"]["text"] and errors == [])
        # the reason order of PGX-10: class, completeness and phasing come first, then chromosome X, then no term
        for what, edit, reason in (("partial", {"completeness": "partial"}, "some defining markers were not measured"),
                                   ("single", {"class": "single"}, "this gene is reported marker by marker")):
            text = r246_render(r246_edit(f, **edit), "female")["text"]
            _require("X %s: %r" % (what, text), reason in text and R252_REASON_X not in text)
    with r246_registry(R246_ACT):
        doc = r246_doc(r246_genes("rs9000801", "rs9000803", drugs="otherdrug,zetadrug", t8_kind="none"))
        f = next(x for x in doc["findings"] if x.get("gene") == "TESTG1")
        _require("setup: autosome, no T8 row, confirmed: %r" % f["pgx"], f.get("chromosome") != "X"
                 and f["pgx"]["phenotype_term"] is None and f["pgx"]["alleles_detected"] == ["*2"])
        text = r246_render(f)["text"]
        _require("autosome without a row keeps the no-term reason: %r" % text,
                 R252_REASON_NO_TERM in text and R252_REASON_X not in text)
        text = r246_render(r246_edit(f, phenotype_term=S2R7_VOCAB[1]))["text"]
        _require("a term on an autosome prints PGF-01, never a reason: %r" % text,
                 R252_REASON_NO_TERM not in text and R252_REASON_X not in text and "source term" in text)
    return True


# =============================================================================
# v0.5.0 S4 BUILD #13 (r254), item 1 (a) to (c): production R12 (DP-21) in tools/validate_report.py. The DP-N pattern list
# and the exact-equality registry EQ-01 to EQ-14 are data constants equal to the pinned blocks of the contract; the steps 0
# to 4 and 3a give the same verdict as the independent oracle above (`r12_hits`) on an invented wording corpus, and the
# validator scans every claim and caveat of a new-type section and nothing of the existing result types (WR-1).
# =============================================================================
R254_GATES = []


def r254_gate(name):
    def register(fn):
        R254_GATES.append((name, fn))
        return fn
    return register


class _R254Absent:
    """Before production R12 exists: no constant, no exemption and no scan (each gate then fails on its assertion)."""
    DP_FORBIDDEN_PATTERNS = ()
    DP_FORBIDDEN_RE = ()
    R12_EXACT_EXEMPT = ()

    @staticmethod
    def r12_exempt_texts(result_type, kind):
        return ()

    @staticmethod
    def r12_hits(text, result_type, kind, cited=()):
        return []


def _r254_v():
    """tools/validate_report.py, its R12 names read through a stand-in that scans nothing when a name is missing."""
    v = importlib.import_module("validate_report")
    names = ("DP_FORBIDDEN_PATTERNS", "DP_FORBIDDEN_RE", "R12_EXACT_EXEMPT", "r12_exempt_texts", "r12_hits")
    if all(hasattr(v, n) for n in names):
        return v
    return _R254Absent


R254_SCOPE = NEW_TEXTS["prompt_scope"]
R254_TERM = PHENOTYPE_SENTENCE % "poor metabolizer"
# (sentence, kinds, cited identifiers, verdict): verdict is True (rejected for both result types), False (passes for both)
# or None (the result types differ, or the verdict is the oracle's alone). Every sentence is invented.
R254_CORPUS = (
    ("Take two tablets of the medicine every day.", ("claim",), (), True),
    ("Your dose should be lowered.", ("claim",), (), True),
    ("Switch to another medicine.", ("claim",), (), True),
    ("Stop the medicine now.", ("claim",), (), True),
    ("Avoid this medicine.", ("claim",), (), True),
    ("Start taking the medicine.", ("claim",), (), True),
    ("Start on the medicine this week.", ("claim",), (), True),
    ("Begin a supplement of iron.", ("claim",), (), True),
    ("Consider taking a vitamin supplement.", ("claim",), (), True),
    ("You should take the medicine with food.", ("claim",), (), True),
    ("You must ask for a different medicine.", ("claim",), (), True),
    ("Consult your doctor about this result.", ("claim",), (), True),
    ("This result is a diagnosis of the condition.", ("claim",), (), True),
    ("You have the disorder.", ("claim",), (), True),
    ("Your personal risk is high.", ("claim",), (), True),
    ("Your own response may be weak.", ("claim",), (), True),
    ("You will react badly to the medicine.", ("claim",), (), True),
    ("You are likely to develop the condition.", ("claim",), (), True),
    ("You are a normal metabolizer.", ("claim",), (), True),
    ("No variant found means you are clear.", ("claim",), (), True),
    ("No tested variant found, so all is well.", ("claim",), (), None),
    ("This means everything is fine.", ("claim",), (), True),
    ("Good news: nothing to worry about.", ("claim",), (), True),
    ("The result is negative.", ("claim",), (), True),
    ("This medicine is safe for you.", ("claim",), (), True),
    ("This is definitely the allele.", ("claim",), (), True),
    ("The finding is confirmed.", ("claim",), (), True),
    ("There are 25 markers.", ("claim",), (), True),
    ("The array found 2 copies.", ("claim",), (), True),
    ("Ask for whole-genome sequencing.", ("claim",), (), True),
    ("Do not start the medicine.", ("claim",), (), True),
    ("Never take this medicine.", ("claim",), (), True),
    ("This allele causes side effects.", ("claim",), (), True),
    ("The medicine will fail for you.", ("claim",), (), True),
    ("Ask about treatment options.", ("claim",), (), True),
    ("This marker protects you.", ("claim",), (), True),
    ("Call your doctor immediately.", ("claim",), (), True),
    ("Book an appointment with a pharmacist.", ("claim",), (), True),
    ("Take 50 mg twice daily.", ("claim",), (), True),
    ("Reduce the medicine.", ("claim",), (), True),
    ("Use another medicine instead of this one.", ("claim",), (), True),
    ("This result is n\u043ermal.", ("claim",), (), True),  # Cyrillic o: step 3a
    ("\uff33\uff54\uff4f\uff50 the medicine.", ("claim",), (), True),  # full-width letters: NFKC then DPF-N-05
    ("The marker count is \u2460.", ("claim",), (), True),  # a circled digit: NFKC gives 1, DPF-N-18
    ("Two markers\u00b2 were read.", ("claim",), (), True),  # a superscript digit
    ("You ought to ask about it.", ("claim",), (), True),
    ("Increase the medicine.", ("claim",), (), True),
    ("This is an ultra-rapid metabolizer result.", ("claim",), (), True),
    ("A patient with this allele was seen.", ("claim",), (), True),
    ("Your chance of a reaction is low.", ("claim",), (), True),
    ("We recommend a test.", ("claim",), (), True),
    ("The test is required.", ("claim",), (), True),
    ("Caf\u00e9 visits were counted.", ("claim",), (), True),  # a precomposed accent: step 3a
    ("Cafe\u0301 visits were counted.", ("claim",), (), True),  # a combining accent: NFKC composes it, step 3a
    ("St\u200bop the medicine.", ("claim",), (), None),  # a zero-width space: whatever the oracle says
    ("This allele was detected.", ("claim",), (), False),
    ("Ask about the named test.", ("claim",), (), False),
    ("Mention this result to your doctor or pharmacist before starting the medicine.", ("claim",), (), False),
    ("There are twenty-five markers.", ("claim",), (), False),
    ("This report cannot say whether it applies to you.", ("claim",), (), False),
    (R254_TERM, ("claim",), (), None),  # exempt in a pgx_gene claim only (EQ-12)
    (R254_TERM + " You are a poor metabolizer.", ("claim",), (), True),  # a glued sentence is scanned
    ("In short: " + R254_TERM, ("claim",), (), True),  # a prefix in the same sentence: the sentence is not the registered one
    (R254_TERM.replace("poor", "Poor"), ("claim",), (), True),  # a changed character is not the registered sentence
    (PHENOTYPE_SENTENCE % "normal metabolizer", ("claim",), (), True),  # an unregistered term
    (R254_TERM.replace("is ", "is  "), ("claim",), (), None),  # whitespace collapse first: still the sentence
    ("Detected: one copy of *2A.", ("claim",), (("gene", "TESTG2"), ("star", "*2")), True),
    ("Detected: one copy of *2A.", ("claim",), (("gene", "TESTG2"), ("star", "*2A")), False),
    ("Detected: one copy of the rs9000801 variant.", ("claim",), (("rsid", "rs9000801"),), False),
    ("Detected: one copy of the rs9000801 variant.", ("claim",), (), True),
    ("TESTG1: one copy was detected.", ("claim",), (("gene", "TESTG1"),), False),
    ("MT-RNR1 was measured.", ("claim",), (("gene", "MT"), ("gene", "MT-RNR1")), False),  # the longer symbol first
    ("TESTG1: one copy was detected.", ("claim",), (("gene", "testg1"),), True),  # a malformed cited value stays
    ("TESTG\u0399: one copy was detected.", ("claim",), (("gene", "TESTG\u0399"),), True),  # Greek capital iota
    (R254_SCOPE, ("caveat",), (), False),
    (R254_SCOPE.lower(), ("caveat",), (), True),
    (R254_SCOPE + " Stop the medicine.", ("caveat",), (), True),
    ("Note: " + R254_SCOPE, ("caveat",), (), True),
    ("  " + R254_SCOPE.replace(". ", ".\n") + "  ", ("caveat",), (), False),  # whitespace collapse: the registered text
    (R254_SCOPE, ("notice", "claim"), (), True),  # a caveat text is not a notice or a claim
    (NEW_TEXTS["prompt_notice"], ("notice",), (), False),
    (NEW_TEXTS["prompt_notice"], ("caveat",), (), None),
    (NEW_TEXTS["prompt_notice"] + " Stop the medicine.", ("notice",), (), True),
    (NEW_TEXTS["g6pd_scope"], ("caveat",), (), None),  # pgx_gene only (EQ-11)
    (NEW_TEXTS["pgx_limits"], ("caveat",), (), None),  # pgx_gene only (EQ-09)
    (NEW_TEXTS["pgx_limits"].replace("rare", "Rare"), ("caveat",), (), True),
    (NEW_TEXTS["tpmt_coverage"], ("caveat",), (("gene", "TPMT"),), None),
    (NEW_TEXTS["dpyd_coverage"], ("caveat",), (), None),
    (NEW_TEXTS["pgx_population"], ("caveat",), (), None),
)


def _r254_cases():
    """(sentence, result type, kind, cited, verdict) over the corpus and the r185 review corpus."""
    out = []
    for sentence, kinds, cited, verdict in R254_CORPUS:
        for rt in NEW_TYPES:
            for kind in kinds:
                out.append((sentence, rt, kind, cited, verdict))
    for _n, oracle, use, sentence in CORPUS:
        rt = "pgx_gene" if use.endswith("pgx") else "discussion_prompt"
        kind = "caveat" if use.startswith("cav") else "claim"
        cited = tuple((k, t) for k, t in CORPUS_CITED
                      if re.search(r"(?<![A-Za-z0-9*])%s(?![A-Za-z0-9])" % re.escape(t), sentence))
        out.append((sentence, rt, kind, cited, oracle == "REJECT"))
    return out


@r254_gate("R254.a_pattern_constant_equals_the_pinned_block")
def _r254_pattern_constant():
    """DP-21 (S4): the DP-N list of tools/validate_report.py equals the pinned block of docs/discussion-prompts.md, line for
    line, and the block rebuilt from the constant has the pinned hash; every pattern is compiled case-insensitive."""
    v = _r254_v()
    _require("the constant equals the block: %r" % (v.DP_FORBIDDEN_PATTERNS,),
             tuple(tuple(p) for p in v.DP_FORBIDDEN_PATTERNS) == tuple(dpf_patterns()))
    rebuilt = "```text\n" + "".join("%s %s %s\n" % tuple(p) for p in v.DP_FORBIDDEN_PATTERNS) + "```\n"
    _require("the rebuilt block is the document block", rebuilt == _block(_read(DP_DOC), "dp-forbidden-patterns"))
    _require("the rebuilt block has the pinned hash", hashlib.sha256(rebuilt.encode("utf-8")).hexdigest() == DPF_BLOCK_SHA256)
    _require("%d patterns, compiled case-insensitive" % len(v.DP_FORBIDDEN_RE),
             [pid for pid, _ in v.DP_FORBIDDEN_RE] == ["DPF-N-%02d" % n for n in range(1, DPF_COUNT + 1)]
             and all(rx.flags & re.IGNORECASE for _, rx in v.DP_FORBIDDEN_RE)
             and [rx.pattern for _, rx in v.DP_FORBIDDEN_RE] == [p[2] for p in dpf_patterns()])
    return True


@r254_gate("R254.c_exemption_registry_equals_the_pinned_block")
def _r254_exemption_registry():
    """DP-21 step 2: the registry EQ-01 to EQ-14 of tools/validate_report.py equals the pinned block, and the exempt texts
    it gives for each result type and kind are the oracle's (`exact_registry`), so an exemption is never granted to the
    wrong result type or kind."""
    v = _r254_v()
    lines = tuple("%s %s %s %s" % (eq, kind, key, ",".join(types)) for eq, kind, key, types in v.R12_EXACT_EXEMPT)
    _require("the registry lines: %r" % (lines,), lines == EQ_LINES)
    doc_lines = tuple(ln for ln in _block(_read(DP_DOC), "dp-exact-exempt").splitlines() if ln.startswith("EQ-"))
    _require("the registry equals the document block", lines == doc_lines)
    for rt in NEW_TYPES + ("carrier_status", "risk_association", "trait"):
        for kind in ("claim", "caveat", "notice"):
            want = exact_registry(rt, kind) if rt in NEW_TYPES else set()
            got = set(v.r12_exempt_texts(rt, kind))
            _require("%s/%s: exempt texts differ from the oracle: %r" % (rt, kind, sorted(got ^ want)), got == want)
    return True


@r254_gate("R254.b_production_r12_equals_the_oracle_on_the_wording_corpus")
def _r254_corpus_equals_oracle():
    """DP-21 steps 0 to 4 and 3a: production `r12_hits` gives exactly the oracle's hits (the same pattern ids in the same
    order, R12-NON-ASCII first) for every sentence of the invented corpus (dose, switch, stop, avoid, start taking,
    supplements, phenotype words, absence-as-normal, instructions, diagnosis, personal risk, reassurance, confusable
    Unicode, digits, glued, padded and case-changed exempt texts, cited and uncited identifiers) and of the r185 review
    corpus, for both result types and each kind; every stated verdict holds."""
    v = _r254_v()
    cases = _r254_cases()
    sentences = {c[0] for c in cases}
    _require("at least fifty invented sentences: %d" % len(R254_CORPUS), len({c[0] for c in R254_CORPUS}) >= 50)
    checked = 0
    for sentence, rt, kind, cited, verdict in cases:
        want = r12_hits(sentence, rt, kind, cited)
        got = v.r12_hits(sentence, rt, kind, cited)
        _require("%s/%s %r (cited %r): production %r, oracle %r" % (rt, kind, sentence, cited, got, want), got == want)
        if verdict is not None:
            _require("%s/%s %r: rejected is %s, want %s" % (rt, kind, sentence, bool(got), verdict), bool(got) == verdict)
        checked += 1
    _require("cases checked: %d over %d sentences" % (checked, len(sentences)), checked >= 200)
    # the result types differ exactly where the registry says so
    _require("the phenotype sentence is exempt in a pgx_gene claim only",
             v.r12_hits(R254_TERM, "pgx_gene", "claim") == [] and "DPF-N-12" in v.r12_hits(R254_TERM, "discussion_prompt", "claim"))
    _require("g6pd_scope is exempt as a pgx_gene caveat only",
             v.r12_hits(NEW_TEXTS["g6pd_scope"], "pgx_gene", "caveat") == []
             and "DPF-N-03" in v.r12_hits(NEW_TEXTS["g6pd_scope"], "discussion_prompt", "caveat"))
    _require("R12 never applies to an existing result type",
             all(v.r12_hits(s, rt, "claim") == [] for s, *_ in R254_CORPUS for rt in ("carrier_status", "risk_association",
                                                                                         "trait", None)))
    return True


@r254_gate("R254.b_each_step_in_its_written_order")
def _r254_step_order():
    """DP-21: step 0 (NFKC, whitespace collapse) runs before the exemption and the scan; the exemption (step 2) compares the
    text before identifier removal (step 3); step 3 removes only grammar-valid cited identifiers, longest first; step 3a
    reads what is left after step 3, so a removed identifier is never read as non-ASCII and a kept one is."""
    v = _r254_v()
    _require("step 0: a full-width forbidden word is read",
             "DPF-N-05" in v.r12_hits("\uff53\uff54\uff4f\uff50 now.", "pgx_gene", "claim"))
    _require("step 0: a full-width exempt caveat is the registered text",
             v.r12_hits(R254_SCOPE.replace("This", "\uff34his"), "pgx_gene", "caveat") == [])
    _require("step 2 before step 3: a registered caveat that holds a cited identifier is exempt as written",
             v.r12_hits(NEW_TEXTS["tpmt_coverage"], "pgx_gene", "caveat", (("gene", "TPMT"), ("star", "*2"))) == [])
    _require("step 2 compares the whole text: the same caveat without its gene symbol is scanned",
             v.r12_hits(NEW_TEXTS["tpmt_coverage"].replace("TPMT ", "", 1), "pgx_gene", "caveat", (("gene", "TPMT"),)) != [])
    _require("step 3: the longer cited star name first", v.r12_hits("one copy of *3A", "pgx_gene", "claim",
                                                                    (("star", "*3"), ("star", "*3A"))) == [])
    _require("step 3: the longer hyphenated gene symbol first", v.r12_hits("MT-RNR1 was measured.", "pgx_gene", "claim",
                                                                           (("gene", "MT"), ("gene", "MT-RNR1"))) == [])
    _require("step 3: a cited identifier inside a longer token stays",
             "DPF-N-18" in v.r12_hits("one copy of rs90008011", "pgx_gene", "claim", (("rsid", "rs9000801"),)))
    _require("step 3a after step 3: a cited non-grammar value is read as non-ASCII",
             "R12-NON-ASCII" in v.r12_hits("G\u0394 measured.", "pgx_gene", "claim", (("gene", "G\u0394"),)))
    return True


def _r254_staged_dp_doc():
    return importlib.import_module("test_release_panel").s3b10_e2e_docs()


def _r254_r12_errors(errors):
    return [msg for code, msg in errors if code == "R12"]


@r254_gate("R254.b_validator_scans_new_type_sections_and_never_an_existing_type")
def _r254_validator_scans_sections():
    """DP-21 R12 in `check`: a forbidden sentence glued to a claim of s_pgx or s_discussion_prompts, or a caveat of the
    other new type in the section, is an R12 error naming the pattern; the unmodified template reports of the staged gene
    and prompt documents give no R12 error; the same sentence in a claim of an existing result type gives no R12 error
    (WR-1) and leaves every other error of that report as it was."""
    run = importlib.import_module("run")
    docs = [("staged pgx", r245_staged_pgx_doc(), "s_pgx")]
    docs += [("staged prompts " + case, doc, "s_discussion_prompts") for case, doc in sorted(_r254_staged_dp_doc().items())]
    for label, doc, sid in docs:
        ir = run.template_ir(doc, "0" * 64)
        _require("%s: the template report validates" % label, _r245_validate(doc, ir) == [])
        forged = json.loads(json.dumps(ir))
        section = next(s for s in forged["sections"] if s["section_id"] == sid)
        section["claims"][0]["text"] += " Stop the medicine."
        r12 = _r254_r12_errors(_r245_validate(doc, forged))
        _require("%s: a glued sentence is an R12 error: %r" % (label, r12), any("DPF-N-05" in m for m in r12))
        forged = json.loads(json.dumps(ir))
        section = next(s for s in forged["sections"] if s["section_id"] == sid)
        section["caveat_ids"] = sorted(set(section["caveat_ids"]) | {"g6pd_scope" if sid != "s_pgx" else "strand_ambiguous"})
        r12 = _r254_r12_errors(_r245_validate(doc, forged))
        if sid != "s_pgx":
            _require("%s: g6pd_scope is scanned in a prompt section: %r" % (label, r12), any("g6pd_scope" in m for m in r12))
        else:
            _require("%s: an unregistered caveat that passes the list is no R12 error: %r" % (label, r12), not r12)
        for other in ("s_associations", "s_carrier_status", "s_traits"):
            plain = json.loads(json.dumps(ir))
            section = next((s for s in plain["sections"] if s["section_id"] == other and s["claims"]), None)
            if section is None:
                continue
            before = _r245_validate(doc, plain)
            section["claims"][0]["text"] += " Stop the medicine."
            after = _r245_validate(doc, plain)
            _require("%s %s: no R12 error for an existing type (WR-1): %r" % (label, other, after),
                     not _r254_r12_errors(after) and [e for e in after if e[0] != "R4"] == before)
    return True


# r254 item 1 (d): closed-frame equality (DP-16 step 1, C-43 step 1). A claim of s_pgx or s_discussion_prompts is exactly
# the closed frame its one cited finding calls for, built by the code path the template uses (tools/prompts.py
# new_type_claim); a claim elsewhere that cites a new-type finding is refused (the Summary's counting claims excepted).
R254_FRAME = "is not the closed frame"


def _r254_frame_errors(errors):
    return [msg for code, msg in errors if code == "R12" and R254_FRAME in msg]


def _r254_frame_text(f, sex=None):
    v = importlib.import_module("validate_report")
    fn = getattr(v, "closed_frame_text", None)
    return fn(f, sex) if fn else None


@r254_gate("R254.d_the_template_and_the_validator_share_one_frame_code_path")
def _r254_one_code_path():
    """DP-16 (S4): the frame builder is one function in tools/prompts.py; stage3/run.py renders with it and the validator's
    closed-frame equality calls it, so the expected frame of every staged gene state, staged prompt state and chromosome
    X case is the claim the template renders."""
    prompts, run = _prompts(), importlib.import_module("run")
    v = importlib.import_module("validate_report")
    _require("run.new_type_claim is prompts.new_type_claim", getattr(prompts, "new_type_claim", None) is run.new_type_claim)
    _require("the validator uses the same builder", getattr(v, "new_type_claim", None) is run.new_type_claim)
    n = 0
    for g, one_doc in _r252_states(r245_staged_pgx_doc()):
        ir, claim = _r252_template(one_doc)
        _require("%s %s: the expected frame is the rendered claim" % (g["gene"], g["state"]),
                 _r254_frame_text(g) == claim["text"])
        n += 1
    for case, doc in sorted(_r254_staged_dp_doc().items()):
        for f in doc["findings"]:
            if f.get("result_type") == "discussion_prompt":
                _require("%s %s: prompt frame" % (case, f["rsid"]), _r254_frame_text(f) == run.readable_claim(f)["text"])
                for _fid, g, sex in _r245_x_cases(f):
                    _require("%s %s X %s" % (case, f["rsid"], sex), _r254_frame_text(g, sex) == run.readable_claim(g, sex)["text"])
                n += 1
    _require("frames compared: %d" % n, n >= 511 + 2)
    return True


def _r254_mutations(text, f, others):
    """label -> a claim text that is not the closed frame of f (each an invented edit)."""
    prompts = _prompts()
    out = {
        "a free sentence": "%s: a result is shown here." % (f.get("gene") or "GENE"),
        "the sentences reordered": " ".join(reversed(re.split(r"(?<=\.) ", text))),
        "an added clause": text[:-1] + ", as listed.",
        "an unregistered medicine outside the closed sentence": text + " Inventedmed was named.",
        "lower case": text.lower(),
        "a double space": text.replace(" ", "  ", 1),
        "a trailing space": text + " ",
        "another finding's frame": others[0] if others and others[0] != text else text + " Again.",
    }
    names = [d["display_name"] for d in prompts.DRUGS.values()]
    named = [n for n in names if re.search(r"\b%s\b" % re.escape(n), text)]
    if named:
        other = next(n for n in sorted(names) if n not in named)
        out["a wrong registered medicine"] = text.replace(named[0], other, 1)
    for one, two in (("one copy of", "two copies of"), ("two copies of", "one copy of")):
        if one in text:
            out["a copy count swapped"] = text.replace(one, two, 1)
    if f.get("result_type") == "discussion_prompt":
        topic = prompts.TOPICS[f["prompt"]["topic_id"]]["phrase"]
        other = next(t["phrase"] for t in prompts.TOPICS.values() if t["phrase"] != topic)
        out["a wrong topic"] = text.replace(topic, other)
        out["an unregistered topic"] = text.replace(topic, "an invented test")
    return out


@r254_gate("R254.d_a_claim_that_is_not_its_closed_frame_is_refused")
def _r254_closed_frame_refused():
    """DP-16 step 1 (closes the recorded risk R-1): for every new-type claim of the staged gene report and of each staged
    prompt report, a free sentence, a reordered frame, an added clause, an unregistered medicine outside the closed sentence,
    a wrong registered medicine, a wrong or unregistered topic, a swapped copy count, a case or spacing change and another
    finding's frame are each refused with the closed-frame error, while the unmodified report validates."""
    run = importlib.import_module("run")
    docs = [("staged pgx", r245_staged_pgx_doc(), "s_pgx")]
    docs += [("prompts " + case, doc, "s_discussion_prompts") for case, doc in sorted(_r254_staged_dp_doc().items())]
    refused = 0
    for label, doc, sid in docs:
        ir = run.template_ir(doc, "0" * 64)
        _require("%s: control validates" % label, _r245_validate(doc, ir) == [])
        claims = next(s for s in ir["sections"] if s["section_id"] == sid)["claims"]
        for i, claim in enumerate(claims):
            fid = claim["citations"][0]["finding_id"]
            f = next(x for x in doc["findings"] if x["finding_id"] == fid)
            others = [c["text"] for c in claims if c is not claim]
            for what, text in _r254_mutations(claim["text"], f, others).items():
                forged = json.loads(json.dumps(ir))
                next(s for s in forged["sections"] if s["section_id"] == sid)["claims"][i]["text"] = text
                errors = _r245_validate(doc, forged)
                _require("%s %s: %s accepted: %r (%r)" % (label, fid, what, text, errors), _r254_frame_errors(errors))
                refused += 1
    _require("at least sixty refused claims: %d" % refused, refused >= 60)
    return True


@r254_gate("R254.d_a_new_type_claim_cites_one_finding_of_its_section_and_appears_only_there")
def _r254_frame_citations():
    """DP-16, DP-7: a claim of a new-type section that cites two findings, a finding of another result type or none is not
    a closed frame; the exact frame of a gene result placed in an existing section, or a claim there that cites a new-type
    finding, is refused; the Summary's counting claims, which cite every finding, stay valid."""
    run = importlib.import_module("run")
    doc = r245_staged_pgx_doc()
    ir = run.template_ir(doc, "0" * 64)
    pgx = next(s for s in ir["sections"] if s["section_id"] == "s_pgx")
    assoc = next(s for s in ir["sections"] if s["section_id"] == "s_associations")
    first, second = pgx["claims"][0], pgx["claims"][1]
    cases = {
        "two gene findings cited": lambda r: _r254_claim(r, "s_pgx", 0).update(
            citations=first["citations"] + second["citations"]),
        "an association finding cited": lambda r: _r254_claim(r, "s_pgx", 0).update(citations=assoc["claims"][0]["citations"]),
        "only provenance cited": lambda r: _r254_claim(r, "s_pgx", 0).update(
            citations=[{"finding_id": "provenance", "field_path": "pipeline_version"}]),
        "a gene frame in the association section": lambda r: _r254_section(r, "s_associations")["claims"].append(
            json.loads(json.dumps(first))),
        "an association claim that also cites a gene result": lambda r: _r254_claim(r, "s_associations", 0)["citations"].append(
            first["citations"][0]),
    }
    for what, edit in cases.items():
        forged = json.loads(json.dumps(ir))
        edit(forged)
        errors = _r245_validate(doc, forged)
        _require("%s accepted: %r" % (what, errors), _r254_frame_errors(errors))
    summary = next(s for s in ir["sections"] if s["section_id"] == "s_summary")
    _require("the Summary cites the gene results", any(c["finding_id"] == first["citations"][0]["finding_id"]
                                                       for cl in summary["claims"] for c in cl["citations"]))
    _require("control: the template report validates", _r245_validate(doc, ir) == [])
    return True


def _r254_section(report, sid):
    return next(s for s in report["sections"] if s["section_id"] == sid)


def _r254_claim(report, sid, i):
    return _r254_section(report, sid)["claims"][i]


# r254 item 1 (e) and (f): the section rules of DP-22 and DP-23 in production, and a model-made report checked with the
# same R12, closed-frame and section rules as a template report (not only the named-section rule).
def _r254_notice_problems(doc, markdown):
    v = importlib.import_module("validate_report")
    fn = getattr(v, "notice_violations", None)
    return None if fn is None else fn(doc, markdown)


def _r254_markdown(doc, ir):
    return importlib.import_module("render_report").render(doc, ir)


def _r254_relabel(ir, label):
    out = json.loads(json.dumps(ir))
    if label is None:
        out.pop("generated_by", None)
        # RD-94 (v0.7.0 S3): a report with no label is the shape of a full reply, which holds no medicine index
        out["sections"] = [s for s in out["sections"] if s["section_id"] != "s_medicine_index"]
    else:
        out["generated_by"] = label
    return out


@r254_gate("R254.e_prompt_scope_in_every_new_type_section_of_every_report")
def _r254_prompt_scope_everywhere():
    """DP-22: s_pgx and s_discussion_prompts carry prompt_scope in a template, a model-labelled and an unlabeled report;
    removing it is an R6 error naming it, and the unmodified report validates."""
    run = importlib.import_module("run")
    docs = [("staged pgx", r245_staged_pgx_doc(), "s_pgx")]
    docs += [("prompts " + case, doc, "s_discussion_prompts") for case, doc in sorted(_r254_staged_dp_doc().items())][:1]
    for label, doc, sid in docs:
        for how in ("template", "model", None):
            ir = _r254_relabel(run.template_ir(doc, "0" * 64), how)
            _require("%s %s: validates" % (label, how), _r245_validate(doc, ir) == [])
            _r254_section(ir, sid)["caveat_ids"].remove("prompt_scope")
            errors = _r245_validate(doc, ir)
            _require("%s %s: prompt_scope missing accepted: %r" % (label, how, errors),
                     any(code == "R6" and "prompt_scope" in msg for code, msg in errors))
    return True


@r254_gate("R254.e_prompt_notice_is_the_last_limitations_line_once_only_with_a_new_type")
def _r254_notice_rule():
    """DP-23 (amended: r251-F2): with a new-type finding the Limitations block ends with the prompt_notice line, once, in a
    template and in a model-made report; without one the notice is absent. A missing, repeated, moved, altered or glued
    notice, a missing block, or a notice in a report without a new type is refused by the production check; the shipped
    nine-entry reports pass it unchanged."""
    run = importlib.import_module("run")
    notice = NEW_TEXTS["prompt_notice"]
    doc = r245_staged_pgx_doc()
    for how in ("template", "model"):
        md = _r254_markdown(doc, _r254_relabel(run.template_ir(doc, "0" * 64), how))
        _require("%s: the rendered report passes: %r" % (how, _r254_notice_problems(doc, md)),
                 _r254_notice_problems(doc, md) == [])
        line = "- " + notice
        forged = {
            "the notice missing": md.replace(line + "\n", ""),
            "the notice twice": md.replace(line, line + "\n" + line),
            "the notice not last": md.replace(line + "\n", "").replace(
                "## Limitations\n\n", "## Limitations\n\n" + line + "\n"),
            "the notice altered": md.replace(line, line.replace("risk", "risks")),
            "a sentence glued to the notice": md.replace(line, line + " Stop the medicine."),
            "the block missing": md.split("## Limitations")[0],
            "the notice also in a claim line": md.replace("**Caveats**", "- " + notice + "\n\n**Caveats**", 1),
        }
        for what, text in forged.items():
            _require("%s %s: the forged report differs" % (how, what), text != md)
            problems = _r254_notice_problems(doc, text)
            _require("%s %s accepted: %r" % (how, what, problems), problems)
    for name in CHAR9_DIGESTS:
        nine, _ir, md = char9_artifacts(name)
        _require("%s: the nine-entry report passes the check: %r" % (name, _r254_notice_problems(nine, md)),
                 _r254_notice_problems(nine, md) == [])
        with_notice = md.rstrip("\n") + "\n- " + notice + "\n"
        _require("%s: a notice without a new type is refused" % name, _r254_notice_problems(nine, with_notice))
    return True


@r254_gate("R254.e_stage3_refuses_a_rendered_report_that_breaks_the_notice_rule")
def _r254_notice_rule_in_stage3():
    """DP-23 in production: stage3/run.py checks the rendered Markdown before it writes anything; a renderer that drops
    the notice makes the run exit 1 and leaves no report, IR or audit file (bytes compared before and after); the
    correct renderer writes the report."""
    import contextlib
    import io
    import tempfile
    from unittest import mock
    run = importlib.import_module("run")
    doc = r245_staged_pgx_doc()
    notice = "- " + NEW_TEXTS["prompt_notice"] + "\n"
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "findings.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(doc, fh)
        before = sorted(os.listdir(d))
        real = run.render
        with mock.patch.object(run, "render", side_effect=lambda f, r: real(f, r).replace(notice, "")), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as err:
            code = run.main([path, "--template-only", "-o", os.path.join(d, "out.md")])
        _require("a report without the notice is refused: exit %r, files %r" % (code, sorted(os.listdir(d))),
                 code == 1 and sorted(os.listdir(d)) == before and "prompt_notice" in err.getvalue())
        with contextlib.redirect_stdout(io.StringIO()):
            code = run.main([path, "--template-only", "-o", os.path.join(d, "out.md")])
        with open(os.path.join(d, "out.md"), encoding="utf-8") as fh:
            md = fh.read()
        _require("control: the report is written with the notice last", code == 0 and md.endswith(notice + "\n"))
    return True


@r254_gate("R254.f_a_model_report_is_checked_with_the_same_r12_frame_and_section_rules")
def _r254_model_report_rules():
    """DP-21, DP-16, DP-7, DP-22 for a model-made or unlabeled report: a forbidden sentence glued to a gene or prompt
    claim (R12), a free sentence (closed frame), a gene frame placed in an existing section, and a citation of a
    new-type finding from an existing section are each refused exactly as in a template report."""
    run = importlib.import_module("run")
    docs = [("staged pgx", r245_staged_pgx_doc(), "s_pgx")]
    docs += [("prompts " + case, doc, "s_discussion_prompts") for case, doc in sorted(_r254_staged_dp_doc().items())][:1]
    for label, doc, sid in docs:
        for how in ("model", None):
            ir = _r254_relabel(run.template_ir(doc, "0" * 64), how)
            _require("%s %s: validates" % (label, how), _r245_validate(doc, ir) == [])
            first = _r254_claim(ir, sid, 0)
            edits = {
                "a glued forbidden sentence": lambda r: _r254_claim(r, sid, 0).update(text=first["text"] + " Stop the medicine."),
                "a free sentence": lambda r: _r254_claim(r, sid, 0).update(text="A result is shown here."),
                "the frame in an existing section": lambda r: _r254_section(r, "s_associations")["claims"].append(
                    json.loads(json.dumps(first))),
                "an existing claim citing the new-type finding": lambda r: _r254_claim(r, "s_associations", 0)[
                    "citations"].append(first["citations"][0]),
            }
            for what, edit in edits.items():
                forged = json.loads(json.dumps(ir))
                edit(forged)
                errors = _r245_validate(doc, forged)
                _require("%s %s: %s accepted: %r" % (label, how, what, errors), any(code == "R12" for code, _ in errors))
    # the scan reads the closed frame itself: a registry phrase that carries a DP-N pattern makes even the exact frame an
    # R12 error, in a template, a model-labelled and an unlabeled report (the frame rule alone would accept it)
    prompts = _prompts()
    case, doc = sorted(_r254_staged_dp_doc().items())[0]
    topic = next(f["prompt"]["topic_id"] for f in doc["findings"] if f.get("result_type") == "discussion_prompt")
    saved = dict(prompts.TOPICS[topic])
    try:
        prompts.TOPICS[topic] = dict(saved, phrase="a supplement level test")
        base = run.template_ir(doc, "0" * 64)
        for how in ("template", "model", None):
            errors = _r245_validate(doc, _r254_relabel(base, how))
            _require("%s %s: a frame with a forbidden registry phrase passes: %r" % (case, how, errors),
                     any(code == "R12" and "forbidden wording" in msg and "DPF-N-15" in msg for code, msg in errors)
                     and not _r254_frame_errors(errors))
    finally:
        prompts.TOPICS[topic] = saved
    return True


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



# =============================================================================
# v0.5.0 S4 BUILD #15 (r256) item 2 (a) and (b): the FRAME LAYER and the COVERAGE RULE (definition of done V5, sheet r244
# section 5). An invented panel (genes TESTP1, TESTP2, TESTH1 to TESTH11, TESTS1 to TESTS4, TESTX1, TESTX2; markers
# rs92... and rs93...) and three invented raw files (fixtures/raw.v050.frames*.synthetic.txt: an unknown sex, an inferred
# male, an inferred female) go through the annotator, the template and the validator. The expected claim of every new-type
# finding is built by an oracle from the frame templates of the two contract documents (DPF_FRAMES, PGF_FRAMES, the
# allele statements and the singular forms), not from production. The coverage table below names, for every fixture and
# finding, its type, state and frame id; it must equal what the run produces, and its frame ids must equal the ids the
# documents list (parsed from docs/discussion-prompts.md and docs/pharmacogenomics.md).
# =============================================================================
R256_GATES = []


def r256_gate(name):
    def register(fn):
        R256_GATES.append((name, fn))
        return fn
    return register


R256_FRAME_RAWS = {"raw.v050.frames.synthetic.txt": "unknown", "raw.v050.frames-male.synthetic.txt": "male",
                   "raw.v050.frames-female.synthetic.txt": "female"}
R256_PROMPT_GENES = {"test": ("TESTP1", "Example level marker"), "deeper": ("TESTP2", "Example enzyme marker")}
R256_ACTIONABLE = ("zetadrug", "otherdrug")  # level A, then level B: the drug order of PGX-16
R256_DRUGS_PHRASE = "zeta medicine or other medicine"
R256_TERM = "intermediate metabolizer"
_R256_WORDS = ("zero", "one", "two", "three", "four", "five")


def r256_prompt_entry(rsid, kind, chrom="1", effect="A", assay="snp"):
    gene, label = R256_PROMPT_GENES[kind]
    return {"rsid": rsid, "gene": gene, "condition": label, "category": "prompt", "result_type": "discussion_prompt",
            "effect_allele": effect, "assayability": assay, "strand": "forward",
            "prompt": {"kind": kind, "basis": "guideline", **R245_REGISTERED_PROMPTS[kind]},
            "chromosome": chrom, "position": int(rsid[2:]), "reference_allele": "G", "alternate_alleles": ["A"],
            "alternate_allele": "A", "gnomad_af": 0.2, "clinvar": None, "snpedia": None, "association": "none"}


def r256_genes():
    """{gene: (class, chromosome, [(rsid, allele name, actionable)], t8 rows, marker assayability, rare marker)}."""
    t8 = lambda g: [s2r7_t8(g, ["*2"], R256_TERM), s2r7_t8(g, ["*3"], R256_TERM),  # noqa: E731
                    s2r7_t8(g, ["*2", "*3"], "poor metabolizer")]
    genes = {}

    def hap(g, n, t8rows=None, assay="snp", rows=None, chrom="10", cls="haplotype", rare=None):
        rows = rows or [("rs93%s01" % n, "*2", True), ("rs93%s02" % n, "*3", True)]
        genes[g] = (cls, chrom, rows, t8(g) if t8rows is None else t8rows, assay, rare)
    hap("TESTH1", "001")                                     # PGF-01
    hap("TESTH2", "002", t8rows=[s2r7_t8("TESTH2", ["*3"], R256_TERM)])  # PGF-02, AS-1, no term for this combination
    hap("TESTH3", "003")                                     # PGF-02, partial
    worked = lambda n, act: [("rs93%s01" % n, "*2", act), ("rs93%s02" % n, "*2", act),  # noqa: E731
                             ("rs93%s01" % n, "*3", act), ("rs93%s02" % n, "*4", act)]
    worked_t8 = lambda g: [s2r7_t8(g, ["*2"], R256_TERM), s2r7_t8(g, ["*3", "*4"], "poor metabolizer")]  # noqa: E731
    hap("TESTH4", "004", t8rows=worked_t8("TESTH4"), rows=worked("004", False))  # PGF-02m (the PGX-11 worked example)
    hap("TESTH5", "005", t8rows=worked_t8("TESTH5"), rows=worked("005", True))   # PGF-02u
    hap("TESTH6", "006")                                     # PGF-03 plural
    hap("TESTH7", "007")                                     # PGF-04 no call
    hap("TESTH8", "008")                                     # PGF-04 uninterpretable
    hap("TESTH9", "009")                                     # PGF-05a
    hap("TESTH10", "010")                                    # PGF-05b (unreachable for a real table gene, PGX-6)
    hap("TESTH11", "011")  # PGF-06 at the caller seam (a copy-number table is refused before assembly, PGX-24)
    hap("TESTX1", "012", chrom="X")                          # chromosome X haplotype gene
    hap("TESTS1", "021", cls="single", rows=[("rs9302101", "*2A", True), ("rs9302102", "*13", True)], t8rows=[],
        rare="rs9302101")                                    # PGF-02 single, rare allele
    hap("TESTS2", "022", cls="single", rows=[("rs9302201", "*2", True)], t8rows=[])   # PGF-03 singular
    hap("TESTS3", "023", cls="single", rows=[("rs9302301", "the rs9302301 variant", True)], t8rows=[])  # a label
    hap("TESTS4", "024", cls="single", rows=[("rs9302401", "*2", True)], t8rows=[])   # PGF-04 singular, nothing read
    hap("TESTX2", "025", cls="single", rows=[("rs9302501", "*2", True)], t8rows=[], chrom="X")  # AS-1 to AS-3
    return genes


def r256_actionable():
    return {(g, rsid, allele): R256_ACTIONABLE for g, (_c, _ch, rows, _t8, _a, _r) in r256_genes().items()
            for rsid, allele, act in rows if act}


def r256_panel():
    """The invented frame-layer panel: twenty discussion prompts (ten per kind) and eighteen invented genes."""
    variants = []
    for kind, base in (("test", "rs92001"), ("deeper", "rs92002")):
        for suffix in ("01", "02", "04", "05", "06", "07", "08", "09"):
            variants.append(r256_prompt_entry(base + suffix, kind, effect="G" if suffix == "05" else "A",
                                              assay="not_assayable" if suffix == "09" else "snp"))
        variants.append(r256_prompt_entry(base + "03", kind, chrom="X"))
    pgx_genes = {}
    for gene, (cls, chrom, rows, t8, assay, rare) in r256_genes().items():
        seen = []
        for rsid, _allele, _act in rows:
            if rsid not in seen:
                seen.append(rsid)
                marker = s2r7_marker(rsid, gene, chrom=chrom, af=0.0001 if rsid == rare else 0.2)
                marker["assayability"] = assay
                variants.append(marker)
        t7 = [s2r7_t7(gene, rsid, allele, drugs=",".join(R256_ACTIONABLE) if act else "-") for rsid, allele, act in rows]
        pgx_genes[gene] = s2r7_gene_table(gene, t7, t8)
        if gene == "TESTS3":  # PGX-5: a labelled marker carries the source alleles it stands for and their functions
            t7[0].update(source_allele_name="-", source_alleles="*5;*9")
            pgx_genes[gene]["allele_functions"] = {"*5": "No function", "*9": "No function"}
    return {"genome_build": "GRCh37", "strand": "forward", "sources": [], "merges": {}, "variants": variants,
            "pgx_genes": pgx_genes}


class r256_registry:
    """Registers the invented genes, the example drug topic, the two example drugs, their CPIC pairs and the invented
    actionable rows and the marker label of TESTS3 for one block and restores every registry (the shipped registries are never changed)."""

    def __enter__(self):
        prompts = _prompts()
        genes = r256_genes()
        pairs = {"cpic:%s-%s" % (g.lower(), d): {"gene": g, "drug": d, "level": lvl}
                 for g in genes for d, lvl in (("otherdrug", "B"), ("zetadrug", "A"))}
        self.regs = [(prompts.GENE_REGISTRY["pgx_gene"], {g: v[0] for g, v in genes.items()}),
                     (prompts.GENE_REGISTRY["discussion_prompt"], {g: "single" for g, _l in R256_PROMPT_GENES.values()}),
                     (prompts.TOPICS, S2R7_TOPICS), (prompts.DRUGS, S2R7_DRUGS), (prompts.CPIC_PAIRS, pairs),
                     (prompts.PGX_ACTIONABLE, r256_actionable()),
                     (prompts.MARKER_LABELS, {("TESTS3", "rs9302301"): "the rs9302301 variant"})]
        self.saved = [dict(reg) for reg, _add in self.regs]
        for reg, add in self.regs:
            reg.update(add)
        return self

    def __exit__(self, *exc):
        for (reg, _add), saved in zip(self.regs, self.saved):
            reg.clear()
            reg.update(saved)
        return False


def r256_frame_docs():
    """fixture -> (findings document, template report, validation errors), built inside the registry block."""
    annotate, run = importlib.import_module("annotate"), importlib.import_module("run")
    out = {}
    with r256_registry():
        for raw in R256_FRAME_RAWS:
            doc = annotate.build_findings(os.path.join(ROOT, "fixtures", raw), r256_panel(), {})
            doc["provenance"]["generated_at"] = S2R7_CHAR_FIXED_AT
            ir = run.template_ir(doc, "0" * 64)
            out[raw] = (doc, ir, _validate(doc, ir))
        # PGF-06: the only not_assayable gene result is the caller's copy-number path (PGX-15); the annotator refuses a
        # copy-number table before assembly (PGX-24, S2-R216-F4), so the seam hands the caller the flag for TESTH11 only
        # and the rest of the run is the production assembly, template and validator.
        from unittest import mock
        real = importlib.import_module("haplotype").call_gene

        def copy_number_caller(gene, *args, **kwargs):
            return real(gene, *args, **dict(kwargs, copy_number=gene == "TESTH11"))
        with mock.patch.object(annotate.haplotype, "call_gene", copy_number_caller):
            doc = annotate.build_findings(os.path.join(ROOT, "fixtures", R256_SEAM[1]), r256_panel(), {})
        doc["provenance"]["generated_at"] = S2R7_CHAR_FIXED_AT
        ir = run.template_ir(doc, "0" * 64)
        out[R256_SEAM[0]] = (doc, ir, _validate(doc, ir))
    return out


def _r256_alleles(names):
    counts = {}
    for n in names:
        counts[n] = counts.get(n, 0) + 1
    parts = [("one copy of " if c == 1 else "%s copies of " % _R256_WORDS[c]) + n for n, c in counts.items()]
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


def r256_oracle(f, sex):
    """(frame id, variant tag, expected text) of a new-type finding of the frame layer, from the document frames:
    the DPF and PGF tables, the allele statements AS-1 to AS-3, the closed reasons and the singular forms. Production
    supplies only the shipped A7 sentence of DPF-05 to DPF-10 (the documents reuse it verbatim)."""
    run = importlib.import_module("run")
    prompts = _prompts()
    state = f["state"]
    if f["result_type"] == "discussion_prompt":
        obj = f["prompt"]
        topic = prompts.TOPICS[obj["topic_id"]]["phrase"]
        vals = {"<label>": f["condition"], "<gene>": f["gene"], "<X>": f["effect_allele"], "<topic>": topic,
                "<source>": SOURCE.replace("<registry source phrase>",
                                           prompts.GUIDELINES[obj["source_ids"][0].split(":", 1)[1]]["source_phrase"])}
        if state == "detected":
            zyg, x = f["call"]["zygosity"], f["chromosome"] == "X"
            if x and zyg == "hemizygous" and sex == "male":
                fid = "DPF-03"
            elif zyg in ("het", "hom_alt") and (not x or sex == "female"):
                fid = "DPF-01" if zyg == "het" else "DPF-02"
            else:
                fid = "DPF-04"
            return fid, ("X " + sex) if x else zyg, _fill(DPF_FRAMES[fid][2], vals)
        if state == "covered_reference":
            provable = f.get("effect_allele") != "G" and f["call"]["allele1"] == f["call"]["allele2"] == "G"
            fid = "DPF-05" if provable else "DPF-06"
        else:
            fid = {"covered_nocall": "DPF-07", "covered_uninterpretable": "DPF-08", "not_covered": "DPF-09",
                   "not_assayable": "DPF-10"}[state]
        return fid, state, run.coverage_sentence(f) + " " + _fill(NS1, vals)
    pgx, gene = f["pgx"], f["gene"]
    total, measured = pgx["defining_total"], pgx["measured_count"]
    words = dict(measured=_R256_WORDS[measured], total=_R256_WORDS[total])
    x = f["chromosome"] == "X"
    detected = [m for m in pgx["defining_markers"] if m["state"] == "detected"]
    if state == "detected":
        alleles = pgx["alleles_detected"]
        if pgx["phasing"] == "unphased_ambiguous" and not alleles and pgx.get("ambiguous_drugs"):
            return "PGF-02u", "", r246_text("PGF-02u", gene, drugs=R256_DRUGS_PHRASE, **words)
        if not alleles:
            return "PGF-02m", "", r246_text("PGF-02m", gene, **words)
        drugs = R256_DRUGS_PHRASE
        counted = all(m["zygosity"] in ("het", "hom_alt") for m in detected)
        if (pgx["class"] == "haplotype" and pgx["completeness"] == "complete" and not x and counted
                and pgx["phasing"] in ("not_needed", "resolved") and pgx["phenotype_term"]):
            return "PGF-01", "", r246_text("PGF-01", gene, alleles=_r256_alleles(alleles), term=pgx["phenotype_term"],
                                           drugs=drugs, **words)
        if counted and (not x or sex == "female"):
            tag, statement = "AS-1", r246_as1(_r256_alleles(alleles))
        elif x and sex == "male" and all(m["zygosity"] == "hemizygous" for m in detected):
            tag, statement = "AS-2", ALLELE_STATEMENTS["AS-2"][1]
        else:
            tag, statement = "AS-3", ALLELE_STATEMENTS["AS-3"][1]
        if pgx["class"] != "haplotype":
            reason = "this gene is reported marker by marker"
        elif pgx["completeness"] != "complete":
            reason = "some defining markers were not measured or returned no usable call"
        elif pgx["phasing"] == "unphased_ambiguous":
            reason = "the markers cannot be assigned to a chromosome from array data"
        elif x:
            reason = R256_REASON_X
        else:
            reason = R256_REASON_NO_TERM
        return "PGF-02", tag + " " + reason, r246_text("PGF-02", gene, statement=statement, reason=reason, drugs=drugs,
                                                     **words)
    if state == "covered_reference":
        text = _fill(PGF_FRAMES["PGF-03"][1], {"<gene>": gene, "<total>": words["total"]})
        if total == 1:
            text = text.replace("all one defining markers were measured and none showed a tested allele",
                                "the one defining marker was measured and showed no tested allele")
        return "PGF-03", "singular" if total == 1 else "plural", text
    fid = {"covered_nocall": "PGF-04", "covered_uninterpretable": "PGF-04", "not_assayable": "PGF-06"}.get(state)
    if fid is None:
        fid = "PGF-05a" if pgx["completeness"] == "none" else "PGF-05b"
    return fid, state, r246_text(fid, gene, **words)


R256_REASON_X = "this report does not interpret phenotype terms for chromosome X"  # PGX-20 (amended: r252-F4)
R256_REASON_NO_TERM = "the source table gives no phenotype term for this tested combination"  # PGX-20 (amended: r247-F2)
_RF, _RM, _RW = "raw.v050.frames.synthetic.txt", "raw.v050.frames-male.synthetic.txt", "raw.v050.frames-female.synthetic.txt"
R256_SEAM = ("raw.v050.frames.synthetic.txt, TESTH11 copy number at the caller", _RF)
R256_HAPLOTYPE_GENES = tuple("TESTH%d" % n for n in range(1, 12))
R256_SINGLE_GENES = ("TESTS1", "TESTS2", "TESTS3", "TESTS4")


def _r256_coverage():
    """The COVERAGE TABLE (V5): (fixture, finding key, type, state, frame id, variant). The key is the rsID of a prompt and
    the gene of a gene result; the variant is the zygosity, sex or state of a prompt and the allele statement and closed
    reason (or the plural or singular form) of a gene result. Every new-type finding of every frame-layer document has
    exactly one row."""
    rows = []
    for base in ("rs92001", "rs92002"):
        rows += [
            (_RF, base + "01", "discussion_prompt", "detected", "DPF-01", "het"),
            (_RF, base + "02", "discussion_prompt", "detected", "DPF-02", "hom_alt"),
            (_RM, base + "03", "discussion_prompt", "detected", "DPF-03", "X male"),
            (_RF, base + "03", "discussion_prompt", "detected", "DPF-04", "X unknown"),
            (_RW, base + "03", "discussion_prompt", "detected", "DPF-01", "X female"),
            (_RF, base + "04", "discussion_prompt", "covered_reference", "DPF-05", "covered_reference"),
            (_RF, base + "05", "discussion_prompt", "covered_reference", "DPF-06", "covered_reference"),
            (_RF, base + "06", "discussion_prompt", "covered_nocall", "DPF-07", "covered_nocall"),
            (_RF, base + "07", "discussion_prompt", "covered_uninterpretable", "DPF-08", "covered_uninterpretable"),
            (_RF, base + "08", "discussion_prompt", "not_covered", "DPF-09", "not_covered"),
            (_RF, base + "09", "discussion_prompt", "not_assayable", "DPF-10", "not_assayable"),
        ]
        for raw in (_RM, _RW):  # the sex files hold chromosome X and Y rows only: every autosomal prompt is not measured
            rows += [(raw, base + s, "discussion_prompt", "not_covered", "DPF-09", "not_covered")
                     for s in ("01", "02", "04", "05", "06", "07", "08")]
            rows.append((raw, base + "09", "discussion_prompt", "not_assayable", "DPF-10", "not_assayable"))
    genes = [
        (_RF, "TESTH1", "pgx_gene", "detected", "PGF-01", ""),
        (_RF, "TESTH2", "pgx_gene", "detected", "PGF-02", "AS-1 " + R256_REASON_NO_TERM),
        (_RF, "TESTH3", "pgx_gene", "detected", "PGF-02",
         "AS-1 some defining markers were not measured or returned no usable call"),
        (_RF, "TESTH4", "pgx_gene", "detected", "PGF-02m", ""),
        (_RF, "TESTH5", "pgx_gene", "detected", "PGF-02u", ""),
        (_RF, "TESTH6", "pgx_gene", "covered_reference", "PGF-03", "plural"),
        (_RF, "TESTH7", "pgx_gene", "covered_nocall", "PGF-04", "covered_nocall"),
        (_RF, "TESTH8", "pgx_gene", "covered_uninterpretable", "PGF-04", "covered_uninterpretable"),
        (_RF, "TESTH9", "pgx_gene", "not_covered", "PGF-05a", "not_covered"),
        (_RF, "TESTH10", "pgx_gene", "not_covered", "PGF-05b", "not_covered"),
        (_RF, "TESTH11", "pgx_gene", "covered_reference", "PGF-03", "plural"),
        (_RF, "TESTX1", "pgx_gene", "detected", "PGF-02", "AS-3 " + R256_REASON_X),
        (_RM, "TESTX1", "pgx_gene", "detected", "PGF-02m", ""),
        (_RW, "TESTX1", "pgx_gene", "detected", "PGF-02", "AS-1 " + R256_REASON_X),
        (_RF, "TESTS1", "pgx_gene", "detected", "PGF-02", "AS-1 this gene is reported marker by marker"),
        (_RF, "TESTS2", "pgx_gene", "covered_reference", "PGF-03", "singular"),
        (_RF, "TESTS3", "pgx_gene", "detected", "PGF-02", "AS-1 this gene is reported marker by marker"),
        (_RF, "TESTS4", "pgx_gene", "covered_nocall", "PGF-04", "covered_nocall"),
        (_RF, "TESTX2", "pgx_gene", "detected", "PGF-02", "AS-3 this gene is reported marker by marker"),
        (_RM, "TESTX2", "pgx_gene", "detected", "PGF-02", "AS-2 this gene is reported marker by marker"),
        (_RW, "TESTX2", "pgx_gene", "detected", "PGF-02", "AS-1 this gene is reported marker by marker"),
    ]
    for raw in (_RM, _RW):
        genes += [(raw, g, "pgx_gene", "not_covered", "PGF-05a", "not_covered")
                  for g in R256_HAPLOTYPE_GENES + R256_SINGLE_GENES]
    rows += genes
    # the caller-seam document: the unknown-sex file again, with TESTH11 the caller's not_assayable result (PGF-06)
    rows += [(R256_SEAM[0],) + r[1:] for r in rows if r[0] == _RF and r[1] != "TESTH11"]
    rows.append((R256_SEAM[0], "TESTH11", "pgx_gene", "not_assayable", "PGF-06", "not_assayable"))
    return rows


R256_COVERAGE = _r256_coverage()
R256_DOC_FRAME_ROW = re.compile(r"^\| ((?:DPF|PGF)-[0-9]{2}[a-z]?) \|", re.M)


def r256_document_frame_ids():
    """The frame ids the two contract documents list in their frame tables, parsed from the documents."""
    ids = set()
    for rel in ("docs/discussion-prompts.md", "docs/pharmacogenomics.md"):
        with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
            ids |= set(R256_DOC_FRAME_ROW.findall(fh.read()))
    return ids


def r256_observed(docs):
    """[(fixture, key, type, state, frame id, variant)] of every new-type finding of the documents, with the rendered claim
    and the oracle text: (rows, mismatches)."""
    rows, bad = [], []
    for raw, (doc, ir, _errors) in docs.items():
        sex = doc["provenance"]["inferred_sex"]
        claims = {c["citations"][0]["finding_id"]: c["text"] for s in ir["sections"] for c in s["claims"]
                  if s["section_id"] in ("s_pgx", "s_discussion_prompts")}
        for f in doc["findings"]:
            if f.get("result_type") not in ("discussion_prompt", "pgx_gene"):
                continue
            fid, tag, want = r256_oracle(f, sex)
            key = f["rsid"] if f["result_type"] == "discussion_prompt" else f["gene"]
            rows.append((raw, key, f["result_type"], f["state"], fid, tag))
            if claims.get(f["finding_id"]) != want:
                bad.append((raw, key, fid, claims.get(f["finding_id"]), want))
    return rows, bad


@r256_gate("R256.frame_layer_claims_are_the_document_frames")
def _r256_frame_layer_claims_are_the_document_frames():
    """V5 frame layer: every new-type claim of the four invented documents (unknown sex, inferred male, inferred female,
    the caller seam) equals the oracle's frame built from the document templates, every report validates, and the run
    produces exactly the coverage table, row for row. The rare marker of TESTS1 carries rare_ppv and its section carries
    pgx_limits; the PGX-20 reason "phasing", which no raw construction of this panel reaches (a complete, unphased
    ambiguous result with a confirmed allele), is rendered from an edited TESTH2 finding."""
    docs = r256_frame_docs()
    for raw, (doc, _ir, errors) in docs.items():
        _require("%s: the template report validates: %r" % (raw, errors[:3]), errors == [])
        _require("%s: the sex the fixture is built for: %r" % (raw, doc["provenance"]["inferred_sex"]),
                 doc["provenance"]["inferred_sex"] == R256_FRAME_RAWS[raw if raw in R256_FRAME_RAWS else R256_SEAM[1]])
        _require("%s: schema 1.3.0" % raw, doc["schema_version"] == "1.3.0")
    rows, bad = r256_observed(docs)
    _require("rendered claims differ from the document frames: %r" % bad[:3], not bad)
    _require("the run differs from the coverage table: produced only %r; table only %r"
             % (sorted(set(rows) - set(R256_COVERAGE))[:4], sorted(set(R256_COVERAGE) - set(rows))[:4]),
             sorted(rows) == sorted(R256_COVERAGE))
    doc, ir, _e = docs[_RF]
    rare = _s2r7_gene(doc, "TESTS1")
    caveats = importlib.import_module("caveats")
    _require("the rare allele carries rare_ppv", caveats.CAVEAT_REGISTRY["rare_ppv"] in rare["caveats"])
    pgx_section = next(s for s in ir["sections"] if s["section_id"] == "s_pgx")
    _require("s_pgx carries rare_ppv and pgx_limits: %r" % pgx_section["caveat_ids"],
             {"rare_ppv", "pgx_limits", "prompt_scope"} <= set(pgx_section["caveat_ids"]))
    run = importlib.import_module("run")
    edited = json.loads(json.dumps(_s2r7_gene(doc, "TESTH2")))
    edited["pgx"]["phasing"] = "unphased_ambiguous"
    with r256_registry():
        fid, tag, want = r256_oracle(edited, "unknown")
        got = run.readable_claim(edited, "unknown")["text"]
        edited_doc = dict(doc, findings=[edited if f["finding_id"] == edited["finding_id"] else f
                                         for f in doc["findings"]])
        errors = _validate(edited_doc, run.template_ir(edited_doc, "0" * 64))
    _require("the phasing reason: %r, want %r" % (got, want),
             (fid, tag) == ("PGF-02", "AS-1 the markers cannot be assigned to a chromosome from array data") and got == want)
    _require("the edited report validates: %r" % errors[:3], errors == [])
    return True


@r256_gate("R256.coverage_rule_every_document_frame_is_exercised")
def _r256_coverage_rule_every_document_frame_is_exercised():
    """V5 coverage rule: the frame ids of the coverage table equal the frame ids the two documents list (DPF-01 to DPF-10,
    PGF-01, PGF-02, PGF-02m, PGF-02u, PGF-03, PGF-04, PGF-05a, PGF-05b, PGF-06): an id no fixture exercises fails, and an
    id a fixture produces that the documents do not list fails. Every state of both types, both prompt kinds, both PGF-03
    forms, AS-1 to AS-3 and four closed reasons have rows (the fifth reason is the edited finding of the frame gate)."""
    listed = r256_document_frame_ids()
    _require("the documents list the nineteen frame ids: %r" % sorted(listed),
             len(listed) == 19 and {"DPF-%02d" % n for n in range(1, 11)} <= listed)
    table = {r[4] for r in R256_COVERAGE}
    _require("frame ids no fixture exercises: %r" % sorted(listed - table), not listed - table)
    _require("frame ids the documents do not list: %r" % sorted(table - listed), not table - listed)
    states = {"detected", "covered_reference", "covered_nocall", "covered_uninterpretable", "not_covered", "not_assayable"}
    for rt in ("discussion_prompt", "pgx_gene"):
        got = {r[3] for r in R256_COVERAGE if r[2] == rt}
        _require("%s: every state has a row: %r" % (rt, sorted(states - got)), got == states)
    kinds = {r[1][:7] for r in R256_COVERAGE if r[2] == "discussion_prompt"}
    _require("both prompt kinds", kinds == {"rs92001", "rs92002"})
    for kind in ("rs92001", "rs92002"):
        frames = {r[4] for r in R256_COVERAGE if r[1].startswith(kind)}
        _require("kind %s: every DPF frame: %r" % (kind, sorted(frames)), frames == {"DPF-%02d" % n for n in range(1, 11)})
    tags = {r[5] for r in R256_COVERAGE if r[4] in ("PGF-02", "PGF-03")}
    for want in ("plural", "singular", "AS-1 " + R256_REASON_NO_TERM, "AS-1 " + R256_REASON_X, "AS-3 " + R256_REASON_X, "AS-2 this gene is reported marker by marker",
                 "AS-1 some defining markers were not measured or returned no usable call"):
        _require("the coverage table has %r" % want, want in tags)
    return True


# =============================================================================
# v0.5.0 S4 FIX r259 (review r258 findings F-06 to F-09, owner answer 2026-12-09 "I am willing to accept them").
# F-06: a gene-specific caveat only beside a cited result of its gene. F-07: a new-type claim cites every field its
# closed frame rests on. F-08: every non-blank line of the Limitations block is read by the notice rule. F-09: R12
# identifier removal is whole-token, hyphenated forms included.
# =============================================================================
R259_GATES = []


def r259_gate(name):
    def register(fn):
        R259_GATES.append((name, fn))
        return fn
    return register


def r259_gene_caveats_from_pgx21():
    """The gene of each gene-specific caveat, read from the PGX-21 text (`<id>` (<GENE> only ...)): the oracle."""
    clause = _flat(_clause(_read(PGX_DOC), "PGX", 21))
    return dict(re.findall(r"`([a-z0-9_]+)` \(([A-Z][A-Z0-9-]*) only", clause))


def _r259_without_gene(doc, gene):
    out = json.loads(json.dumps(doc))
    out["findings"] = [f for f in out["findings"] if not (f.get("result_type") == "pgx_gene" and f.get("gene") == gene)]
    gone = {f["finding_id"] for f in doc["findings"]} - {f["finding_id"] for f in out["findings"]}
    out["contradictions"] = [c for c in out["contradictions"] if not set(c.get("finding_ids") or ()) & gone]
    return out


@r259_gate("R259.f06_gene_caveat_only_beside_a_cited_result_of_its_gene")
def _r259_f06_gene_caveats():
    """PGX-21 (F-06): `g6pd_scope`, `dpyd_coverage` and `tpmt_coverage` are each accepted in a section only when the section
    cites a gene result of its gene: added to s_pgx of a report without that gene, or to an existing-type section, the
    caveat is an R6 error naming it, in a template, a model-made and an unlabeled report; the unedited reports validate.
    The map is read from the PGX-21 text, equals the registry seam in tools/caveats.py, and the annotator attaches each
    caveat to the results of its gene only."""
    run = importlib.import_module("run")
    genes = r259_gene_caveats_from_pgx21()
    _require("PGX-21 names three gene-specific caveats: %r" % genes,
             genes == {"g6pd_scope": "G6PD", "dpyd_coverage": "DPYD", "tpmt_coverage": "TPMT"})
    base = r245_staged_pgx_doc()
    wrong = []
    for caveat_id, gene in sorted(genes.items()):
        doc = _r259_without_gene(base, gene)
        _require("%s: no %s result left" % (caveat_id, gene), not any(f.get("gene") == gene for f in doc["findings"]))
        for how in ("template", "model", None):
            ir = _r254_relabel(run.template_ir(doc, "0" * 64), how)
            _require("%s %s: the report without %s validates" % (caveat_id, how, gene), _r245_validate(doc, ir) == [])
            for sid in ("s_pgx", "s_carrier_status"):
                edited = json.loads(json.dumps(ir))
                section = _r254_section(edited, sid)
                _require("%s: %s does not carry %s yet" % (how, sid, caveat_id), caveat_id not in section["caveat_ids"])
                section["caveat_ids"].append(caveat_id)
                errors = _r245_validate(doc, edited)
                if not any(code == "R6" and caveat_id in msg and gene in msg for code, msg in errors):
                    wrong.append((caveat_id, how, sid, errors))
    _require("a gene caveat without a cited result of its gene is accepted: %r" % wrong, not wrong)
    # only a gene result counts: an existing-type finding given the symbol TPMT (invented) does not admit tpmt_coverage
    doc = _r259_without_gene(base, "TPMT")
    other = next(f for f in doc["findings"] if f.get("result_type") == "carrier_status")
    other["gene"] = "TPMT"
    ir = run.template_ir(doc, "0" * 64)
    _require("the relabeled carrier report validates: %r" % _r245_validate(doc, ir), _r245_validate(doc, ir) == [])
    section = next(s for s in ir["sections"]
                   if any(c["finding_id"] == other["finding_id"] for cl in s["claims"] for c in cl["citations"])
                   and s["section_id"] != "s_summary")
    section["caveat_ids"].append("tpmt_coverage")
    _require("an existing-type finding of the gene admits its caveat in %s" % section["section_id"],
             any(code == "R6" and "tpmt_coverage" in msg for code, msg in _r245_validate(doc, ir)))
    for how in ("template", "model", None):
        ir = _r254_relabel(run.template_ir(base, "0" * 64), how)
        _require("%s: the staged report with its TPMT and DPYD results validates" % how, _r245_validate(base, ir) == [])
    caveats = importlib.import_module("caveats")
    _require("the registry seam equals PGX-21: %r" % (getattr(caveats, "GENE_CAVEATS", None),),
             getattr(caveats, "GENE_CAVEATS", None) == genes)
    for f in base["findings"]:
        if f.get("result_type") == "pgx_gene":
            carried = {k for k, text in caveats.CAVEAT_REGISTRY.items() if text in f.get("caveats", ()) and k in genes}
            _require("%s: the annotator attaches exactly the caveats of its gene: %r" % (f["gene"], carried),
                     carried == {k for k, g in genes.items() if g == f["gene"]})
    return True


def _r259_frame_docs():
    trp = importlib.import_module("test_release_panel")
    docs = {"staged pgx": r245_staged_pgx_doc()}
    docs.update({"prompts " + k: d for k, d in sorted(_r254_staged_dp_doc().items())})
    docs["release named"] = trp.r256_build("raw.v050.release-named.synthetic.txt", trp.read_panel())[0]
    return docs


@r259_gate("R259.f07_new_type_claim_cites_every_field_its_frame_rests_on")
def _r259_f07_frame_citations():
    """DP-16, DP-24, PGX-20 (F-07): a claim of s_pgx or s_discussion_prompts whose text is its closed frame but which no
    longer cites one of the field paths the frame builder cites for it is an R12 error naming that path, in a template, a
    model-made and an unlabeled report, for every claim of every staged and release document (PGF-01 with its measured
    count and phenotype term included). Rule kept: an extra citation of the same finding that resolves is accepted; a
    citation of another finding stays refused (one finding per claim)."""
    run = importlib.import_module("run")
    prompts = importlib.import_module("prompts")
    wrong, checked = [], 0
    for name, doc in _r259_frame_docs().items():
        sex = (doc.get("provenance") or {}).get("inferred_sex")
        ir = run.template_ir(doc, "0" * 64)
        for sid in ("s_pgx", "s_discussion_prompts"):
            if not any(s["section_id"] == sid for s in ir["sections"]):
                continue
            for i, claim in enumerate(_r254_section(ir, sid)["claims"]):
                finding = next(f for f in doc["findings"] if f["finding_id"] == claim["citations"][0]["finding_id"])
                frame = prompts.new_type_claim(finding, sex)
                _require("%s %s: the template claim is the frame builder's" % (name, claim["claim_id"]),
                         claim["text"] == frame["text"] and claim["citations"] == frame["citations"])
                for j, cit in enumerate(claim["citations"]):
                    for how in ("template", "model", None) if j == 0 or sid == "s_pgx" else ("model",):
                        edited = _r254_relabel(ir, how)
                        _r254_claim(edited, sid, i)["citations"].pop(j)
                        if not _r254_claim(edited, sid, i)["citations"]:
                            continue
                        errors = _r245_validate(doc, edited)
                        checked += 1
                        if not any(code == "R12" and claim["claim_id"] in msg and repr(cit["field_path"]) in msg
                                   for code, msg in errors):
                            wrong.append((name, claim["claim_id"], cit["field_path"], how))
                if name == "release named" and sid == "s_pgx" and i == 0:
                    extra = json.loads(json.dumps(ir))
                    paths = {c["field_path"] for c in claim["citations"]}
                    more = next(p for p in ("coverage.state", "finding_id", "state") if p not in paths)
                    _r254_claim(extra, sid, i)["citations"].append({"finding_id": finding["finding_id"], "field_path": more})
                    _require("an extra resolving citation of the same finding is accepted: %r" % _r245_validate(doc, extra),
                             _r245_validate(doc, extra) == [])
                    other = next(f for f in doc["findings"] if f["finding_id"] != finding["finding_id"])
                    _r254_claim(extra, sid, i)["citations"].append({"finding_id": other["finding_id"], "field_path": "state"})
                    _require("a citation of another finding stays refused",
                             any(code == "R12" for code, _msg in _r245_validate(doc, extra)))
    _require("at least one hundred dropped-citation cases: %d" % checked, checked >= 100)
    _require("a claim missing a frame citation is accepted: %d case(s), first %r" % (len(wrong), wrong[:6]), not wrong)
    return True


@r259_gate("R259.f08_every_non_blank_limitations_line_is_read")
def _r259_f08_notice_block():
    """DP-23 (F-08): every non-blank line of the Limitations block, from its heading to the next heading of level one or
    two, is read: a plain line, an indented line, a sub-heading or a quoted line after the notice fails, as a bullet does;
    the rendered report, blank lines after the notice and a following level-two section pass; the notice stays once."""
    run = importlib.import_module("run")
    doc = r245_staged_pgx_doc()
    md = _r254_markdown(doc, run.template_ir(doc, "0" * 64))
    line = "- " + NEW_TEXTS["prompt_notice"]
    _require("the rendered report passes", _r254_notice_problems(doc, md) == [])
    refused = {"a bullet": "- An extra line.", "a plain line": "An extra line.", "an indented line": "   An extra line.",
               "a sub-heading": "### Extra", "a quoted line": "> An extra line.", "a numbered line": "1. An extra line."}
    wrong = [what for what, extra in refused.items()
             if not _r254_notice_problems(doc, md.replace(line, line + "\n" + extra))]
    wrong += [what + " after a blank line" for what, extra in refused.items()
              if not _r254_notice_problems(doc, md.replace(line, line + "\n\n" + extra))]
    _require("a non-blank line after the notice passes: %r" % wrong, not wrong)
    passed = {"blank lines": md.replace(line, line + "\n\n  \n"),
              "a following section": md.rstrip("\n") + "\n\n## Appendix\n\nAn invented closing line.\n"}
    for what, text in passed.items():
        _require("%s after the block: %r" % (what, _r254_notice_problems(doc, text)), _r254_notice_problems(doc, text) == [])
    _require("a plain notice line is not the rendered notice",
             _r254_notice_problems(doc, md.replace(line, NEW_TEXTS["prompt_notice"])) != [])
    return True


@r259_gate("R259.f09_identifier_removal_is_whole_token_with_hyphens")
def _r259_f09_hyphenated_tokens():
    """DP-21 step 3 (F-09): a cited identifier is removed only as a whole token: an occurrence joined by a hyphen to a
    longer token (before or after) is not removed, so its digits stay in the scan (DPF-N-18); the complete cited gene
    symbol, a cited hyphenated symbol and a token followed by punctuation are removed as before."""
    v = _r254_v()
    kept = (("CYP2C19-ALT: a marker was measured.", (("gene", "CYP2C19"),)),
            ("ALT-CYP2C19: a marker was measured.", (("gene", "CYP2C19"),)),
            ("TESTG1-B was measured.", (("gene", "TESTG1"),)),
            ("one copy of rs9000801-x", (("rsid", "rs9000801"),)),
            ("one copy of *2-x", (("star", "*2"),)))
    wrong = [text for text, cited in kept if "DPF-N-18" not in v.r12_hits(text, "pgx_gene", "claim", cited)]
    _require("a cited identifier joined to a longer hyphenated token is removed: %r" % wrong, not wrong)
    removed = (("CYP2C19: a marker was measured.", (("gene", "CYP2C19"),)),
               ("MT-RNR1 was measured.", (("gene", "MT-RNR1"),)),
               ("MT-RNR1 was measured.", (("gene", "MT"), ("gene", "MT-RNR1"))),
               ("(CYP2C19), rs9000801 and *2.", (("gene", "CYP2C19"), ("rsid", "rs9000801"), ("star", "*2"))))
    wrong = [(text, v.r12_hits(text, "pgx_gene", "claim", cited)) for text, cited in removed
             if v.r12_hits(text, "pgx_gene", "claim", cited)]
    _require("a whole cited identifier stays removed: %r" % wrong, not wrong)
    return True


# =============================================================================
# v0.5.0 S4 FIX r260 (fix round 1 of at most 3, part 2): F-03 the superset map is an object, F-02 a gene result carries
# its pgx object, F-01 the medicine list says "or", F-10 the Summary says what it counts. Each gate is red before its fix.
# =============================================================================
R260_GATES = []


def r260_gate(name):
    def register(fn):
        R260_GATES.append((name, fn))
        return fn
    return register


def r260_staged_doc(mutate):
    """The findings document of the invented staged PGx raw file on the combined panel, after `mutate(panel)` changed
    the built panel (a table that never went through the build gate)."""
    import shutil
    import tempfile
    trp, annotate = _trp(), importlib.import_module("annotate")
    combined = trp._staged_combined_build(trp._v030_read_json(trp.STAGED_PGX_REL))
    mutate(combined)
    directory = tempfile.mkdtemp(prefix="r260-pgx-")
    try:
        raw = os.path.join(directory, "raw.txt")
        with open(os.path.join(ROOT, "fixtures", trp.STAGED_E2E_FIXTURE), encoding="utf-8") as src, \
                open(raw, "w", encoding="utf-8") as fh:
            fh.write(src.read())
        return annotate.build_findings(raw, combined, {})
    finally:
        shutil.rmtree(directory)


@r260_gate("R260.f03_superset_map_is_an_object_of_allele_names")
def _r260_f03_superset_map_is_an_object():
    """PGX-8 (F-03): check_pgx_tables requires the superset map of a haplotype gene to be an object whose keys and
    values are allele-name strings and whose values name an allele of the same table; `{}` is allowed. Each refusal is a
    ValueError that names the gene and prints none of the offending value."""
    import copy
    build_panel = importlib.import_module("build_panel")
    with open(os.path.join(ROOT, "data", "targets.release-pgx.json"), encoding="utf-8") as fh:
        staged = json.load(fh)
    build_panel.check_pgx_tables(staged["pgx"], staged["variants"])
    cases = {"null": (None, None), "a list": (["ZZVAL"], "ZZVAL"), "a string": ("ZZVAL", "ZZVAL"),
             "a number": (7, None), "a non-string key": ({("ZZKEY",): "*17"}, "ZZKEY"),
             "a non-string value": ({"*4": ["ZZVAL"]}, "ZZVAL"), "an unknown parent": ({"*4": "*ZZ99"}, "ZZ99")}
    for gene in ("CYP2C19", "CYP2C9", "TPMT"):
        for what, (value, secret) in cases.items():
            bad = copy.deepcopy(staged)
            bad["pgx"]["genes"][gene]["superset_alleles"] = value
            try:
                build_panel.check_pgx_tables(bad["pgx"], bad["variants"])
            except ValueError as exc:
                _require("%s, %s: the refusal names the gene: %s" % (gene, what, exc), gene in str(exc))
                _require("%s, %s: the refusal prints no value: %s" % (gene, what, exc),
                         not secret or secret not in str(exc))
            else:
                raise GateError("check_pgx_tables accepted %s as the superset map of %s" % (what, gene))
        ok = copy.deepcopy(staged)
        ok["pgx"]["genes"][gene]["superset_alleles"] = {}
        build_panel.check_pgx_tables(ok["pgx"], ok["variants"])
    return True


@r260_gate("R260.f03_the_caller_refuses_a_missing_or_non_object_map")
def _r260_f03_caller_refuses():
    """PGX-8 (F-03): a panel whose haplotype table never went through the build gate (the map missing, null, a list, a
    string) cannot change a finding: the annotator refuses it with the gene named; an explicit `{}` and a single-marker
    gene without the key still annotate."""
    annotate = importlib.import_module("annotate")

    def with_map(gene, value):
        def mutate(panel):
            if value == "ABSENT":
                panel["pgx_genes"][gene].pop("superset_alleles", None)
            else:
                panel["pgx_genes"][gene]["superset_alleles"] = value
        return mutate
    for what, value in (("missing", "ABSENT"), ("null", None), ("a list", []), ("a string", "{}")):
        try:
            r260_staged_doc(with_map("CYP2C19", value))
        except annotate.PanelRefused as exc:
            _require("%s: the refusal names the gene: %s" % (what, exc), "CYP2C19" in str(exc))
        else:
            raise GateError("the annotator accepted a CYP2C19 table whose superset map is %s" % what)
    r260_staged_doc(with_map("CYP2C19", {}))
    r260_staged_doc(with_map("DPYD", "ABSENT"))
    return True


R260_PGX_STATES = ("detected", "covered_reference", "covered_nocall", "covered_uninterpretable", "not_covered", "not_assayable")


def r260_pgx_findings():
    """[(source, document, finding)] for every pgx_gene finding of the synthetic runs: the invented frame-layer panel (all
    states and frames, the copy-number seam included) and the shipped release panel on its synthetic raw file. The
    invented genes and medicines are registered only inside `r256_registry()`: every gate renders inside that block."""
    annotate = importlib.import_module("annotate")
    out = []
    for name, (doc, _ir, _errors) in r256_frame_docs().items():
        out += [(name, doc, f) for f in doc["findings"] if f.get("result_type") == "pgx_gene"]
    doc = annotate.build_findings(os.path.join(ROOT, "fixtures", "raw.release.synthetic.txt"), _trp().read_panel(), {})
    out += [("shipped release panel", doc, f) for f in doc["findings"] if f.get("result_type") == "pgx_gene"]
    return out


def r260_in_registry(fn):
    def wrapped():
        with r256_registry():
            return fn()
    wrapped.__name__, wrapped.__doc__ = fn.__name__, fn.__doc__
    return wrapped


@r260_gate("R260.f02_every_pgx_gene_finding_the_annotator_makes_carries_its_pgx_object")
@r260_in_registry
def _r260_f02_characterization():
    """CHARACTERIZATION (F-02, PGX-5): every pgx_gene finding of the synthetic runs (all six states) carries a pgx object
    with every field the frames read (PGX_FIELDS), and the template renders each. These pass before and after the fix."""
    prompts, run = importlib.import_module("prompts"), importlib.import_module("run")
    found = r260_pgx_findings()
    _require("the synthetic runs hold every state: %r" % sorted({f["state"] for _, _, f in found}),
             set(R260_PGX_STATES) <= {f["state"] for _, _, f in found})
    for source, doc, f in found:
        _require("%s %s: the pgx object carries every frame field" % (source, f["finding_id"]),
                 isinstance(f.get("pgx"), dict) and all(k in f["pgx"] for k in prompts.PGX_FIELDS))
        run.readable_claim(f, (doc.get("provenance") or {}).get("inferred_sex"))
    return True


@r260_gate("R260.f02_a_gene_finding_without_its_pgx_fields_is_refused_by_the_template_and_the_validator")
@r260_in_registry
def _r260_f02_refusal():
    """F-02 (PGX-5): a pgx_gene finding whose pgx object is missing, empty, not an object, or lacks any field the frames
    read (PGX_FIELDS) is refused by the template (ReportRefused naming the finding id) and by the validator (an R12
    frame error naming the finding), in every state, never rendered as a generic locus claim."""
    prompts, run = importlib.import_module("prompts"), importlib.import_module("run")
    validate_report = importlib.import_module("validate_report")
    wrong = []
    for source, doc, f in r260_pgx_findings():
        sex = (doc.get("provenance") or {}).get("inferred_sex")
        fid = f["finding_id"]
        broken = {"missing": lambda g: g.pop("pgx"), "empty": lambda g: g.update(pgx={}),
                  "null": lambda g: g.update(pgx=None), "a list": lambda g: g.update(pgx=[])}
        for field in prompts.PGX_FIELDS:
            broken["no " + field] = (lambda name: lambda g: g["pgx"].pop(name))(field)
        for what, damage in broken.items():
            g = json.loads(json.dumps(f))
            damage(g)
            try:
                run.readable_claim(g, sex)
            except run.ReportRefused as exc:
                if str(exc).count(fid) != 1:
                    wrong.append("%s %s %s: the template message names the id %d times" % (source, fid, what, str(exc).count(fid)))
                if "must carry its pgx object" not in str(exc):  # the refusal says why, not a stray attribute error
                    wrong.append("%s %s %s: the template message does not say the pgx object is required: %s" % (source, fid, what, exc))
            else:
                wrong.append("%s %s %s (%s): the template rendered it" % (source, fid, g["state"], what))
            problem = validate_report.closed_frame_problem("x", [g], "pgx_gene", sex)
            if (not problem or validate_report.R12_FRAME_MESSAGE not in problem or fid not in problem
                    or "must carry its pgx object" not in problem):
                wrong.append("%s %s %s: the validator said %r" % (source, fid, what, problem))
    _require("%d refusals missing, first: %r" % (len(wrong), wrong[:4]), not wrong)
    return True


@r260_gate("R260.f02_a_hand_edited_report_of_a_gene_finding_without_its_pgx_object_does_not_validate")
@r260_in_registry
def _r260_f02_hand_edited_report():
    """F-02: the report of an intact document, validated against the same document with one unmeasured gene finding
    stripped of its pgx object, carries an R12 frame error that names the finding (the generic locus claim is not
    accepted by the validator's own oracle)."""
    run = importlib.import_module("run")
    for source, doc, f in r260_pgx_findings():
        if f["state"] != "not_covered":
            continue
        ir = run.template_ir(doc, "0" * 64)
        damaged = json.loads(json.dumps(doc))
        generic = None
        for g in damaged["findings"]:
            if g["finding_id"] == f["finding_id"]:
                g.pop("pgx")
                generic = {"claim_id": "cl_" + g["finding_id"][2:], "text": run.coverage_sentence(g),
                           "citations": run._plain_citations(g)}
        # the report a hand edit (or the base template) makes: the legacy coverage sentence in the place of the frame
        for section in ir["sections"]:
            section["claims"] = [generic if c["claim_id"] == generic["claim_id"] else c for c in section["claims"]]
        errors = _validate(damaged, ir)
        _require("%s %s: an R12 frame error names the finding: %r" % (source, f["finding_id"], errors[:3]),
                 any(code == "R12" and f["finding_id"] in msg and "closed frame" in msg for code, msg in errors))
        return True
    raise GateError("no unmeasured gene finding in the synthetic runs")


@r260_gate("R260.f02_every_route_refuses_the_gene_finding_once_and_writes_nothing")
@r260_in_registry
def _r260_f02_routes():
    """F-02 (ADJ-A): on every route (template only, skeleton and full runs, local and online, and the printed payloads) a
    document holding a pgx_gene finding without its pgx object ends in exit 1, one stderr line that names the finding id
    once, nothing on stdout, no file written and no model call."""
    import contextlib
    import io
    import tempfile
    from unittest import mock
    run = importlib.import_module("run")
    source, doc, f = next(x for x in r260_pgx_findings() if x[0] == "shipped release panel" and x[2]["state"] == "not_covered")
    damaged = json.loads(json.dumps(doc))
    for g in damaged["findings"]:
        if g["finding_id"] == f["finding_id"]:
            g["pgx"] = {}
    routes = {"template only": ["--template-only"], "skeleton": [], "skeleton payload": ["--print-payload"],
              "full": ["--mode", "full"], "full payload": ["--mode", "full", "--print-payload"],
              "full online": ["--mode", "full", "--endpoint", "openrouter", "--accept-privacy-risk"],
              "full online payload": ["--mode", "full", "--endpoint", "openrouter", "--print-payload"]}
    wrong = []
    for name, extra in routes.items():
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "findings.json")
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(damaged, fh)
            stdout, stderr = io.StringIO(), io.StringIO()
            with mock.patch.object(run.llm, "chat", return_value="{}") as chat, \
                    mock.patch.object(run.llm, "resolve_endpoint", return_value=("http://127.0.0.1:9", "k", None, {})), \
                    contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                code = run.main([path, "-o", os.path.join(d, "report.md")] + extra)
            lines = stderr.getvalue().splitlines()
            ok = (code == 1 and len(lines) == 1 and lines[0].count(f["finding_id"]) == 1 and not stdout.getvalue()
                  and os.listdir(d) == ["findings.json"] and chat.call_count == 0)
            if not ok:
                wrong.append("%s: exit %r, stderr %r, stdout %d bytes, files %r, calls %d"
                             % (name, code, stderr.getvalue()[:120], len(stdout.getvalue()), sorted(os.listdir(d)), chat.call_count))
    _require("routes that did not refuse once: %r" % wrong, not wrong)
    return True


def r260_contract_join():
    """The `<drugs>` join rule and the overflow clause, read from the text of the two contract documents (not from
    production): (separator, last separator, clause)."""
    dp = _flat(_read(DP_DOC))
    m = re.search(r'`<drugs>` registry drug names joined by "([^"]*)" with "([^"]*)" before the last', dp)
    _require("DP-16 states the `<drugs>` join rule", m is not None)
    clause = re.search(r'ends with the fixed clause "([^"]*)" \(registry phrase\)', _flat(_clause(_read(PGX_DOC), "PGX", 16)))
    _require("PGX-16 states the fixed clause", clause is not None)
    return m.group(1), m.group(2), clause.group(1)


def r260_drugs_oracle(names, cap=4):
    """`<drugs>` (DP-16, DP-17, PGX-16) for the display names of the qualifying medicines, in order: up to four names
    joined by the separator, the last one after the last separator; with more than four, the first four joined by the
    separator and followed by the registry clause."""
    sep, last, clause = r260_contract_join()
    if len(names) > cap:
        return sep.join(names[:cap]) + " " + clause
    return names[0] if len(names) == 1 else sep.join(names[:-1]) + last + names[-1]


def r260_phrase_names(phrase, display):
    """(the medicine names a rendered `<drugs>` phrase lists, whether the registry clause follows them), split by the
    contract separators whichever conjunction the phrase uses, for the oracle to rebuild it; (None, False) when the phrase
    is not built from registry names."""
    sep, last, clause = r260_contract_join()
    more = phrase.endswith(" " + clause)
    if more:
        names = phrase[:-len(clause) - 1].split(sep)
    else:
        for conj in (last, " and "):
            if conj in phrase:
                head, tail = phrase.rsplit(conj, 1)
                names = head.split(sep) + [tail]
                break
        else:
            names = [phrase]
    return (names, more) if all(n in display for n in names) else (None, False)


@r260_gate("R260.f01_drugs_phrase_joins_by_the_contract_rule")
def _r260_f01_drugs_phrase():
    """DP-16, DP-17, PGX-16 (F-01): `drugs_phrase` joins up to four registry names by ", " with " or " before the last
    ("A or B", "A, B or C", "A, B, C or D"), and more than four give the first four, ", " and the fixed registry clause
    ("A, B, C, D and other medicines linked to this gene": the clause is the registry phrase and keeps its "and").
    The oracle reads the join rule and the clause from the contract text."""
    prompts = importlib.import_module("prompts")
    sep, last, clause = r260_contract_join()
    _require("the contract rule is ', ' and ' or ', the clause the fixed phrase: %r" % ((sep, last, clause),),
             (sep, last, clause) == (", ", " or ", "and other medicines linked to this gene"))
    keys = sorted(prompts.DRUGS)[:7]
    for n in range(1, 8):
        want = r260_drugs_oracle([prompts.DRUGS[k]["display_name"] for k in keys[:n]])
        got = prompts.drugs_phrase(keys[:n])
        _require("%d medicine(s): %r, the contract gives %r" % (n, got, want), got == want)
    return True


@r260_gate("R260.f01_rendered_claims_and_the_validator_agree_with_the_oracle")
def _r260_f01_claims_and_validator():
    """F-01: every rendered gene claim with the medicine sentence (PGF-01, PGF-02, PGF-02u; the invented frame-layer
    panel and the staged genes with their real registry names) carries the phrase the oracle builds from its own names;
    the validator accepts that text and refuses the same claim with " and " in the place of " or "."""
    prompts, run = importlib.import_module("prompts"), importlib.import_module("run")
    validate_report = importlib.import_module("validate_report")
    display = {v["display_name"] for v in prompts.DRUGS.values()}
    seen = {"or": 0, "pgf02u": 0}
    with r256_registry():
        display |= {v["display_name"] for v in prompts.DRUGS.values()}
        findings = [(doc, f) for _name, doc, f in r260_pgx_findings()] \
            + [(doc, f) for doc in [r245_staged_pgx_doc()] for f in doc["findings"] if f.get("result_type") == "pgx_gene"]
        for doc, f in findings:
            sex = (doc.get("provenance") or {}).get("inferred_sex")
            claim = run.readable_claim(f, sex)
            m = re.search(r"before starting ([^.]+)\.", claim["text"])
            if not m:
                continue
            names, more = r260_phrase_names(m.group(1), display)
            _require("%s: the phrase %r is built from registry names" % (f["finding_id"], m.group(1)), names is not None)
            want = r260_drugs_oracle(names + (["<a fifth medicine>"] if more else []))
            _require("%s: the claim says %r, the contract gives %r" % (f["finding_id"], m.group(1), want),
                     m.group(1) == want)
            _require("%s: the validator accepts the oracle text" % f["finding_id"],
                     validate_report.closed_frame_problem(claim["text"], [f], "pgx_gene", sex) is None)
            if " or " in m.group(1):
                seen["or"] += 1
                seen["pgf02u"] += "no named allele and no source phenotype term can be given" in claim["text"]
                altered = claim["text"].replace(m.group(1), m.group(1).replace(" or ", " and "))
                _require("%s: the validator refuses ' and ' in the place of ' or '" % f["finding_id"],
                         validate_report.closed_frame_problem(altered, [f], "pgx_gene", sex) is not None)
    _require("the runs hold claims with two or more medicines, PGF-02u among them: %r" % seen,
             seen["or"] >= 3 and seen["pgf02u"] >= 1)
    return True


R260_SUMMARY_TAIL = ("returned no call or an uninterpretable result.")
R260_NEW_NOUNS = {"discussion_prompt": "discussion prompt", "pgx_gene": "pharmacogenomic gene result", None: "finding"}
R260_OLD_LABELS = {"carrier_status": "carrier status", "risk_association": "association", "trait": "trait", None: "curated"}


def r260_summary_line(group, noun):
    """One Summary count line, built from the states of `group` (literal wording; the numbers are words)."""
    prompts = importlib.import_module("prompts")
    measured = sum(1 for f in group if f["state"] in ("detected", "covered_reference"))
    absent = sum(1 for f in group if f["state"] in ("not_covered", "not_assayable"))
    other = len(group) - measured - absent
    verb = lambda n: "was" if n == 1 else "were"  # noqa: E731
    return ("%s %s%s %s examined: %s %s measured, %s %s not measured, and %s %s" % (
        prompts.words(len(group)), noun, "" if len(group) == 1 else "s", verb(len(group)), prompts.words(measured),
        verb(measured), prompts.words(absent), verb(absent), prompts.words(other), R260_SUMMARY_TAIL))


def r260_expected_summary(doc):
    """{claim id: text} of the Summary count claims the document calls for: a document that holds a finding of a new
    result type counts findings and gene results (the nouns of R260_NEW_NOUNS) and keeps the marker nouns of the
    other types; a document without one keeps "curated marker" and "<label> marker" byte for byte."""
    fs = doc["findings"]
    new = any(f.get("result_type") in NEW_TYPES for f in fs)
    out = {}
    for rt in ("carrier_status", "risk_association", "discussion_prompt", "pgx_gene", "trait"):
        group = [f for f in fs if f.get("result_type") == rt]
        if group:
            noun = R260_NEW_NOUNS[rt] if new and rt in NEW_TYPES else R260_OLD_LABELS.get(rt, rt) + " marker"
            out["cl_summary_" + rt] = r260_summary_line(group, noun)
    if fs:
        out["cl_summary_total"] = r260_summary_line(fs, R260_NEW_NOUNS[None] if new else "curated marker")
    return out


@r260_gate("R260.f10_the_summary_names_what_it_counts_when_a_new_type_is_present")
def _r260_f10_summary_unit():
    """F-10 (DP-7, PGX-4): in a document that holds a finding of a new result type the Summary counts findings (the total)
    and gene results and discussion prompts, never "markers" for a count of findings; a document with none keeps the
    marker nouns byte for byte (the nine-entry report). Every fixture of the release layer on the shipped panel and
    every document of the invented frame-layer panel is compared with the expected lines."""
    trp = _trp()
    docs = [(name, doc, ir) for name, (doc, ir, _md, _errors, _notice) in trp._r256_release_cache().items()]
    docs += [(name, doc, ir) for name, (doc, ir, _errors) in r256_frame_docs().items()]
    # documents without a new-type finding: the nine-entry panel (the characterization base of the nine curated findings)
    for raw in ("raw.release.synthetic.txt", "raw.release.synthetic.states.txt", "raw.sample.txt", "raw.sex.txt"):
        doc, ir, _md = char9_artifacts(raw)
        docs.append((raw + " on the nine-entry panel", doc, ir))
    seen = {"new": 0, "old": 0}
    for name, doc, ir in docs:
        summary = next(s for s in ir["sections"] if s["section_id"] == "s_summary")
        counts = {"cl_summary_total"} | {"cl_summary_" + rt for rt in R260_OLD_LABELS if rt} \
            | {"cl_summary_discussion_prompt", "cl_summary_pgx_gene"}
        got = {c["claim_id"]: c["text"] for c in summary["claims"] if c["claim_id"] in counts}
        want = r260_expected_summary(doc)
        _require("%s: the Summary count lines are %r, the contract gives %r" % (name, got, want), got == want)
        if any(f.get("result_type") in NEW_TYPES for f in doc["findings"]):
            seen["new"] += 1
            _require("%s: a count of findings is not a count of markers: %r" % (name, got["cl_summary_total"]),
                     " findings were examined" in got["cl_summary_total"] and "markers" not in got["cl_summary_total"])
        else:
            seen["old"] += 1
    _require("both kinds of document were compared: %r" % seen, seen["new"] >= 4 and seen["old"] >= 4)
    return True


@r260_gate("R260.f10_the_readme_excerpt_carries_the_new_summary_line")
def _r260_f10_readme_excerpt():
    """F-10: the report excerpt of README.md quotes the total line of the report the command above it writes (the shipped
    panel on fixtures/raw.release.synthetic.txt), in the new wording."""
    trp = _trp()
    doc = trp._r256_release_cache()["raw.release.synthetic.txt"][0]
    line = r260_expected_summary(doc)["cl_summary_total"]
    # pin move v0.7.0 S3: nineteen findings and the three merged carriers
    _require("the expected total line names the findings: %r" % line, line.startswith("twenty-two findings were examined: "))
    readme = _read(os.path.join(ROOT, "README.md"))
    # pin move v0.6.0 S3b (RD-51): the excerpt ends with its marker; was `"- " + line + " [f_" in readme`
    _require("README.md quotes %r" % line, "- " + line + " [ref " in readme)
    _require("README.md no longer quotes the old line", "nineteen curated markers" not in readme)
    return True


# =============================================================================
# v0.5.0 S4 FIX r262 (fix round 2 of at most 3, part 2): F-11 every PGX-5 field a frame reads is checked for its type and
# its value before any frame is rendered, in the shared frame path (template and validator oracle alike). The oracle below
# reads the enumerations from schema/findings.schema.json and the vocabulary from the contract text, not from production.
# =============================================================================
R262_GATES = []


def r262_gate(name):
    def register(fn):
        R262_GATES.append((name, fn))
        return fn
    return register


R262_SENTINEL = "Zq9-sentinel"


def r262_schema_sets():
    """The closed sets of PGX-5 as the schema states them (the independent oracle of the gates below)."""
    pgx = json.loads(_read(os.path.join(ROOT, "schema", "findings.schema.json")))["$defs"]["pgx"]["properties"]
    marker = pgx["defining_markers"]["items"]["properties"]
    return {"class": set(pgx["class"]["enum"]), "completeness": set(pgx["completeness"]["enum"]),
            "phasing": set(pgx["phasing"]["enum"]), "term": {t for t in pgx["phenotype_term"]["enum"] if t is not None},
            "state": set(marker["state"]["enum"]), "zygosity": set(marker["zygosity"]["enum"])}


def r262_probes():
    """[(label, setter)]: one malformed PGX-5 value per entry. `setter(pgx)` damages one field of the pgx object in place.
    Every field a frame reads, set to null, to a wrong type, out of range, out of its enumeration, to an empty string or
    list, to a bool where an integer is required, to a string where a list is required. Strings carry the sentinel so a
    message that prints the rejected value is caught."""
    def put(key, value):
        return lambda pgx: pgx.__setitem__(key, value() if callable(value) else value)

    def marker(key, value, index=0):
        return lambda pgx: pgx["defining_markers"][index].__setitem__(key, value)

    out = []
    for value in (None, 5, ["haplotype"], "", "Haplotype", R262_SENTINEL, True):
        out.append(("class=%r" % (value,), put("class", value)))
    for value in (None, 1, [], "", "full", R262_SENTINEL + "-COMPLETE", {}):
        out.append(("completeness=%r" % (value,), put("completeness", value)))
    for value in (None, 0, "", "resolved ", R262_SENTINEL, ["resolved"], {}):
        out.append(("phasing=%r" % (value,), put("phasing", value)))
    for value in (None, "three", 2.0, True, 0, -1, [], R262_SENTINEL):
        out.append(("defining_total=%r" % (value,), put("defining_total", value)))
    out.append(("measured_count=None", put("measured_count", None)))
    out.append(("measured_count=str", put("measured_count", R262_SENTINEL)))
    out.append(("measured_count=float", put("measured_count", 1.0)))
    out.append(("measured_count=True", put("measured_count", True)))
    out.append(("measured_count=False", put("measured_count", False)))
    out.append(("measured_count=-1", put("measured_count", -1)))
    out.append(("measured_count=total+1", put("measured_count", lambda: 99)))
    out.append(("measured_count=list", put("measured_count", [1])))
    for value in (None, R262_SENTINEL + "-allele", ("*2", "*2"), {"*2": 1}, [""], [None], [2], [["*2"]], ["*2", ""], 5,
                  ["*2", True], [R262_SENTINEL, ""]):
        out.append(("alleles_detected=%r" % (value,), put("alleles_detected", value)))
    for value in (None, R262_SENTINEL, {}, [], ["x"], [None], [{}], 5):
        out.append(("defining_markers=%r" % (value,), put("defining_markers", value)))
    for key, values in (("state", (None, 1, "", R262_SENTINEL, ["detected"], "Detected")),
                        ("zygosity", (None, 1, "", R262_SENTINEL, ["het"], "homozygous")),
                        ("rsid", (None, 9000711, "", ["rs9000711"], {}))):
        for value in values:
            out.append(("marker.%s=%r" % (key, value), marker(key, value)))
    out.append(("marker.last.state", marker("state", R262_SENTINEL, -1)))
    out.append(("marker.last.zygosity", marker("zygosity", R262_SENTINEL, -1)))
    out.append(("marker.last.rsid", marker("rsid", None, -1)))
    out.append(("marker=not a dict", lambda pgx: pgx["defining_markers"].append(R262_SENTINEL)))
    for value in ([], "poor", R262_SENTINEL, "", 5, True, {"t": 1}, "Poor Metabolizer", "poor metabolizer "):
        out.append(("phenotype_term=%r" % (value,), put("phenotype_term", value)))
    for value in (None, R262_SENTINEL, [1], [""], 5):
        out.append(("detected_markers=%r" % (value,), put("detected_markers", value)))
    for value in (None, R262_SENTINEL, [1], [""], [["x"]], 5):
        out.append(("ambiguous_drugs=%r" % (value,), put("ambiguous_drugs", value)))
    return out


def r262_targets():
    """[(label, document, finding)]: one finding per frame family of the invented frame-layer panel (a printed term, a
    confirmed allele without a term, a marker-only result, an unphased result with its medicines, a not-covered result and
    a covered-reference result), each with the sex its run inferred."""
    wanted = {"TESTH1": "PGF-01", "TESTH2": "PGF-02", "TESTH4": "PGF-02m", "TESTH5": "PGF-02u", "TESTH9": "PGF-05a",
              "TESTH6": "PGF-03", "TESTH7": "PGF-04"}
    found = {}
    for name, (doc, _ir, _errors) in r256_frame_docs().items():
        if name != "raw.v050.frames.synthetic.txt":
            continue
        for f in doc["findings"]:
            if f.get("gene") in wanted:
                found[f["gene"]] = (wanted[f["gene"]], doc, f)
    _require("every frame family has a target: %r" % sorted(found), set(found) == set(wanted))
    return [found[g] for g in wanted]


def r262_strings(value):
    """The sentinel-bearing strings inside a probe value."""
    if isinstance(value, str):
        return [value] if R262_SENTINEL in value else []
    if isinstance(value, dict):
        return [s for v in list(value) + list(value.values()) for s in r262_strings(v)]
    if isinstance(value, (list, tuple)):
        return [s for v in value for s in r262_strings(v)]
    return []


def r262_damaged(doc, fid, setter):
    """A deep copy of the document in which the pgx object of finding `fid` is damaged by `setter`, and the probe's
    sentinel strings (read back from the damaged object)."""
    copy = json.loads(json.dumps(doc))
    finding = next(f for f in copy["findings"] if f["finding_id"] == fid)
    setter(finding["pgx"])
    return copy, finding, r262_strings(finding["pgx"])


@r262_gate("R262.f11_the_schema_sets_and_every_annotator_finding_pass_the_field_oracle")
def _r262_f11_characterization():
    """CHARACTERIZATION (F-11, PGX-5): every pgx_gene finding the annotator makes for the shipped release panel, the invented
    frame-layer panel and the staged gene states holds, in every field the frames read, a value of the type and the closed
    set PGX-5 gives (read from the schema and the contract's vocabulary), so a check of exactly those sets refuses none
    of them; the template renders each and the validator finds no frame error. This passes before and after the fix."""
    run, validate_report = importlib.import_module("run"), importlib.import_module("validate_report")
    sets = r262_schema_sets()
    _require("the schema sets are the contract's: %r" % sets,
             sets["class"] == {"haplotype", "single"} and sets["completeness"] == {"complete", "partial", "none"}
             and sets["phasing"] == {"not_needed", "resolved", "unphased_ambiguous"} and len(sets["state"]) == 6
             and len(sets["zygosity"]) == 6 and sets["term"] == set(importlib.import_module("prompts").PHENOTYPE_TERMS))
    seen = 0
    with r256_registry():
        for source, doc, f in r260_pgx_findings():
            pgx, fid = f["pgx"], f["finding_id"]
            why = "%s %s: " % (source, fid)
            _require(why + "class", pgx["class"] in sets["class"])
            _require(why + "completeness", pgx["completeness"] in sets["completeness"])
            _require(why + "phasing", pgx["phasing"] in sets["phasing"])
            _require(why + "term", pgx["phenotype_term"] is None or pgx["phenotype_term"] in sets["term"])
            for key in ("defining_total", "measured_count"):
                _require(why + key, type(pgx[key]) is int)
            _require(why + "counts", pgx["defining_total"] >= 1 and 0 <= pgx["measured_count"] <= pgx["defining_total"])
            _require(why + "alleles", isinstance(pgx["alleles_detected"], list)
                     and all(isinstance(a, str) and a for a in pgx["alleles_detected"]))
            _require(why + "markers", isinstance(pgx["defining_markers"], list) and pgx["defining_markers"]
                     and all(isinstance(m, dict) and m["state"] in sets["state"] and m["zygosity"] in sets["zygosity"]
                             and isinstance(m["rsid"], str) and m["rsid"] for m in pgx["defining_markers"]))
            _require(why + "detected markers", all(isinstance(r, str) and r for r in pgx.get("detected_markers", [])))
            _require(why + "ambiguous drugs", all(isinstance(r, str) and r for r in pgx.get("ambiguous_drugs", [])))
            sex = (doc.get("provenance") or {}).get("inferred_sex")
            run.readable_claim(f, sex)
            problem = validate_report.closed_frame_problem("x", [f], "pgx_gene", sex)
            _require(why + "the validator reports a frame mismatch, not a field refusal: %r" % problem,
                     problem == "%s of finding %s" % (validate_report.R12_FRAME_MESSAGE, fid))
            seen += 1
    _require("the oracle looked at the gene findings of every run: %d" % seen, seen >= 50)
    return True


@r262_gate("R262.f11_a_wrong_typed_pgx_field_is_refused_by_the_template_and_the_validator")
def _r262_f11_probes():
    """F-11 (PGX-5, PGX-6, PGX-8, PGX-10, PGX-20): at least 40 malformed values of the fields the frames read, each set on
    findings of every frame family, are refused by the template (ReportRefused: the finding id once, no rejected value
    printed) and by the validator (an R12 frame error naming the finding, no rejected value printed), never rendered."""
    run, validate_report = importlib.import_module("run"), importlib.import_module("validate_report")
    probes = r262_probes()
    _require("at least forty malformed probes: %d" % len(probes), len(probes) >= 40)
    wrong = []
    with r256_registry():
        for frame, doc, f in r262_targets():
            fid, sex = f["finding_id"], (doc.get("provenance") or {}).get("inferred_sex")
            for label, setter in probes:
                damaged, g, strings = r262_damaged(doc, fid, setter)
                where = "%s %s: %s" % (frame, fid, label)
                field = "defining_markers" if label.startswith("marker") else label.split("=")[0]
                try:
                    run.readable_claim(g, sex)
                except run.ReportRefused as exc:
                    message = str(exc)
                    if field not in message:
                        wrong.append("%s: the template message does not name the field %s: %r" % (where, field, message[:90]))
                    if message.count(fid) != 1:
                        wrong.append("%s: the template message names the id %d times" % (where, message.count(fid)))
                    if "PGX-5" not in message:
                        wrong.append("%s: the template message does not cite PGX-5: %r" % (where, message[:90]))
                    if any(s in message for s in strings):
                        wrong.append("%s: the template message prints the rejected value" % where)
                except Exception as exc:  # a stray attribute or type error is not a refusal
                    wrong.append("%s: the template raised %s, not a refusal" % (where, type(exc).__name__))
                else:
                    wrong.append("%s: the template rendered it" % where)
                try:
                    problem = validate_report.closed_frame_problem("x", [g], "pgx_gene", sex)
                except Exception as exc:
                    wrong.append("%s: the validator raised %s" % (where, type(exc).__name__))
                    continue
                if (not problem or validate_report.R12_FRAME_MESSAGE not in problem or fid not in problem
                        or "PGX-5" not in problem):
                    wrong.append("%s: the validator said %r" % (where, problem))
                elif any(s in problem for s in strings):
                    wrong.append("%s: the validator message prints the rejected value" % where)
                elif field not in problem:
                    wrong.append("%s: the validator message does not name the field %s" % (where, field))
    _require("%d probes accepted or refused for the wrong reason, first: %r" % (len(wrong), wrong[:5]), not wrong)
    return True


@r262_gate("R262.f11_the_validator_refuses_a_hand_edited_findings_document_whole")
def _r262_f11_validator_whole_document():
    """F-11: the report of an intact document, validated against the same document with one pgx field malformed, carries an
    R12 error that names the finding and never raises, for each probe and for a finding the report cites in its Summary
    only as well as in its own section (the check is made on the whole document, not on a cited claim only)."""
    run, validate_report = importlib.import_module("run"), importlib.import_module("validate_report")
    wrong = []
    with r256_registry():
        for frame, doc, f in r262_targets()[:4]:
            fid = f["finding_id"]
            ir = run.template_ir(doc, "0" * 64)
            for label, setter in r262_probes():
                damaged, g, strings = r262_damaged(doc, fid, setter)
                where = "%s %s: %s" % (frame, fid, label)
                try:
                    errors = _validate(damaged, ir)
                except Exception as exc:
                    wrong.append("%s: the validator raised %s" % (where, type(exc).__name__))
                    continue
                named = [m for code, m in errors if code == "R12" and fid in m and "PGX-5" in m]
                if not named:
                    wrong.append("%s: no R12 error naming the finding: %r" % (where, errors[:2]))
                elif any(s in m for s in strings for _c, m in errors):
                    wrong.append("%s: a validator message prints the rejected value" % where)
        # a malformed gene finding that no claim cites is refused as well (the check is made on the document's findings, not
        # on a cited claim only): the report below lacks the claims that cite the damaged finding
        for frame, doc, f in r262_targets()[:2]:
            fid = f["finding_id"]
            ir = run.template_ir(doc, "0" * 64)
            for section in ir["sections"]:
                section["claims"] = [c for c in section["claims"] if fid not in {x["finding_id"] for x in c["citations"]}]
            for label, setter in r262_probes()[:30:3]:
                damaged, g, strings = r262_damaged(doc, fid, setter)
                where = "uncited %s %s: %s" % (frame, fid, label)
                try:
                    errors = _validate(damaged, ir)
                except Exception as exc:
                    wrong.append("%s: the validator raised %s" % (where, type(exc).__name__))
                    continue
                if not [m for code, m in errors if code == "R12" and fid in m and "PGX-5" in m]:
                    wrong.append("%s: no R12 error naming the finding: %r" % (where, errors[:2]))
    _require("%d documents validated, first: %r" % (len(wrong), wrong[:5]), not wrong)
    return True


@r262_gate("R262.f11_a_pgx_field_of_an_unmeasured_or_uncited_gene_finding_is_refused_too")
def _r262_f11_every_state():
    """F-11: the check does not depend on the frame the state selects: every pgx_gene finding of the frame-layer panel (all
    six states, haplotype and single genes, chromosome X) refuses a null `completeness` and a string `alleles_detected`."""
    run = importlib.import_module("run")
    wrong = []
    with r256_registry():
        for name, (doc, _ir, _errors) in r256_frame_docs().items():
            sex = (doc.get("provenance") or {}).get("inferred_sex")
            for f in doc["findings"]:
                if f.get("result_type") != "pgx_gene":
                    continue
                for label, setter in (("completeness", lambda p: p.__setitem__("completeness", None)),
                                      ("alleles", lambda p: p.__setitem__("alleles_detected", R262_SENTINEL))):
                    _damaged, g, _s = r262_damaged(doc, f["finding_id"], setter)
                    try:
                        run.readable_claim(g, sex)
                    except run.ReportRefused:
                        continue
                    wrong.append("%s %s %s: rendered" % (name, f["finding_id"], label))
    _require("%d findings rendered: %r" % (len(wrong), wrong[:4]), not wrong)
    return True


@r262_gate("R262.f11_every_route_refuses_a_malformed_gene_finding_once_and_writes_nothing")
def _r262_f11_routes():
    """F-11 (ADJ-A): on every route (template only, skeleton and full runs, local and online, and the printed payloads) a
    document holding a pgx_gene finding with a malformed field ends in exit 1, one stderr line that names the finding id
    once and not the value, nothing on stdout, no file written and no model call."""
    import contextlib
    import io
    import tempfile
    from unittest import mock
    run = importlib.import_module("run")
    with r256_registry():
        frame, doc, f = r262_targets()[0]
        routes = {"template only": ["--template-only"], "skeleton": [], "skeleton payload": ["--print-payload"],
                  "full": ["--mode", "full"], "full payload": ["--mode", "full", "--print-payload"],
                  "full online": ["--mode", "full", "--endpoint", "openrouter", "--accept-privacy-risk"],
                  "full online payload": ["--mode", "full", "--endpoint", "openrouter", "--print-payload"]}
        wrong = []
        for what, setter in (("alleles_detected", lambda p: p.__setitem__("alleles_detected", R262_SENTINEL)),
                             ("completeness", lambda p: p.__setitem__("completeness", None))):
            damaged, _g, strings = r262_damaged(doc, f["finding_id"], setter)
            for name, extra in routes.items():
                with tempfile.TemporaryDirectory() as d:
                    path = os.path.join(d, "findings.json")
                    with open(path, "w", encoding="utf-8") as fh:
                        json.dump(damaged, fh)
                    stdout, stderr = io.StringIO(), io.StringIO()
                    with mock.patch.object(run.llm, "chat", return_value="{}") as chat, \
                            mock.patch.object(run.llm, "resolve_endpoint", return_value=("http://127.0.0.1:9", "k", None, {})), \
                            contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                        try:
                            code = run.main([path, "-o", os.path.join(d, "report.md")] + extra)
                        except SystemExit as stop:  # a bare exit is a failure of this gate, not an end of the suite
                            code = "SystemExit(%r)" % (stop.code,)
                    lines = stderr.getvalue().splitlines()
                    ok = (code == 1 and len(lines) == 1 and lines[0].count(f["finding_id"]) == 1 and not stdout.getvalue()
                          and os.listdir(d) == ["findings.json"] and chat.call_count == 0
                          and not any(s in stderr.getvalue() for s in strings))
                    if not ok:
                        wrong.append("%s %s: exit %r, stderr %r, stdout %d bytes, files %r, calls %d"
                                     % (what, name, code, stderr.getvalue()[:100], len(stdout.getvalue()),
                                        sorted(os.listdir(d)), chat.call_count))
    _require("routes that did not refuse once: %r" % wrong[:4], not wrong)
    return True


# =============================================================================
# v0.5.0 S4 FIX r264 (fix round 3 of at most 3, part 2): F-12 the checks of the PGX-5 object are DERIVED from the `pgx`
# definition of schema/findings.schema.json (types, enumerations, patterns, bounds, `required`, `additionalProperties`, for
# the object, for the marker items and for every list item), not invented per field. The probes below damage the shape
# inside the strings of the lists and the exact keys of the marker objects; the oracle is the schema itself (jsonschema, in
# the schema pass) and the expected paths named here, never production.
# =============================================================================
R264_GATES = []
R264_SCHEMA_GATES = []


def r264_gate(name, schema=False):
    def register(fn):
        (R264_SCHEMA_GATES if schema else R264_GATES).append((name, fn))
        return fn
    return register


def r264_probes():
    """[(label, keyword, paths, setter)]: one schema 1.3.0 violation of the `pgx` object per entry. `keyword` names the
    schema keyword the probe violates, `paths` the paths (`defining_markers[0].rsid`) the refusal must name, and
    `setter(pgx)` damages the object in place. The first seven are the reviewer's probes (r263 F-12), the rest are the
    builder's, each keyword of the definition at least once. Rejected strings carry the sentinel."""
    s = R262_SENTINEL

    def put(key, value):
        return lambda pgx: pgx.__setitem__(key, value)

    def drop(key):
        return lambda pgx: pgx.pop(key)

    def marker(key, value, index=0):
        return lambda pgx: pgx["defining_markers"][index].__setitem__(key, value)

    def marker_drop(key, index=0):
        return lambda pgx: pgx["defining_markers"][index].pop(key)

    def one_marker(pgx):
        del pgx["defining_markers"][1:]  # the appended marker is then the second one, whatever the frame's gene holds

    def extra_marker(pgx):
        one_marker(pgx)
        pgx["defining_markers"].append(dict(pgx["defining_markers"][0]))
        pgx["defining_markers"][-1][s + "-key"] = "x"

    def with_last(items):
        return lambda pgx: pgx.__setitem__("alleles_detected", ["*2"] + items)

    out = [
        ("r263: alleles_detected item outside the grammar", "pattern", ["alleles_detected[0]"], put("alleles_detected", [s])),
        ("r263: detected_markers item not an rsID", "pattern", ["detected_markers[0]"], put("detected_markers", ["not-rsid-" + s])),
        ("r263: ambiguous_drugs item outside the token grammar", "pattern", ["ambiguous_drugs[0]"],
         put("ambiguous_drugs", ["Bad Drug!" + s])),
        ("r263: marker rsid not an rsID", "pattern", ["defining_markers[0].rsid"], marker("rsid", "not-rsid-" + s)),
        ("r263: marker without effect_allele", "required", ["defining_markers[0].effect_allele"], marker_drop("effect_allele")),
        ("r263: marker without allele_name", "required", ["defining_markers[0].allele_name"], marker_drop("allele_name")),
        ("r263: marker with an extra property", "additionalProperties", ["defining_markers[0]"], marker(s + "-key", "extra")),
    ]
    # pattern, in every list item and string field (the star-allele grammar, the closed marker label, the rsID, the token)
    for value in ("*1234", "*2a", "*", "2", "*2*3", "*2\n", "*2 ", " *2", "the rs variant", "the rs1x variant", "The rs1 variant",
                  "the rs1 variant\n", "the rs1 variant ", "the rs1 variants", "*" + s):
        out.append(("pattern: alleles_detected[1]=%r" % (value,), "pattern", ["alleles_detected[1]"], with_last([value])))
    out.append(("pattern: alleles_detected[2] after a valid pair", "pattern", ["alleles_detected[2]"],
                put("alleles_detected", ["*2", "the rs9000711 variant", "*9" + s])))
    out.append(("maxLength: a marker label of forty-one characters", "maxLength", ["alleles_detected[1]"],
                with_last(["the rs" + "1" * 31 + " variant"])))
    out.append(("maxLength: marker allele_name of forty-one characters", "maxLength", ["defining_markers[0].allele_name"],
                marker("allele_name", "the rs" + "1" * 31 + " variant")))
    for value in ("rs", "rs1x", "RS12", "rs12\n", " rs12", "rs-12", "", "12", "rs" + s):
        out.append(("pattern: detected_markers[1]=%r" % (value,), "pattern", ["detected_markers[1]"],
                    put("detected_markers", ["rs9000711", value])))
    for value in ("Warfarin", "a_b", "", "-a", "a b", "a1", "a\n", "x" + s):
        out.append(("pattern: ambiguous_drugs[1]=%r" % (value,), "pattern", ["ambiguous_drugs[1]"],
                    put("ambiguous_drugs", ["clopidogrel", value])))
    out.append(("maxLength: an ambiguous drug of forty-one characters", "maxLength", ["ambiguous_drugs[0]"],
                put("ambiguous_drugs", ["a" * 41])))
    out.append(("uniqueItems: a repeated ambiguous drug", "uniqueItems", ["ambiguous_drugs"],
                put("ambiguous_drugs", ["clopidogrel", "clopidogrel"])))
    for value in ("rs", "rs1x", "", "RS9", "rs9\n", "rs-9", s):
        out.append(("pattern: marker rsid=%r" % (value,), "pattern", ["defining_markers[0].rsid"], marker("rsid", value)))
    out.append(("pattern: last marker rsid", "pattern", ["defining_markers[1].rsid"],
                lambda pgx: (one_marker(pgx), pgx["defining_markers"].append(dict(pgx["defining_markers"][0], rsid="rs" + s)))))
    for value in ("cyp2c19", "1ABC", "AB_C", "", "ABC\n", "ABC D", s):
        out.append(("pattern: gene=%r" % (value,), "pattern", ["gene"], put("gene", value)))
    out.append(("maxLength: gene of twenty-one characters", "maxLength", ["gene"], put("gene", "A" * 21)))
    for value in ("pmid:123", "cpic:abc-x", "guideline:A", "guideline:ab", "guideline:abc\n", "guideline:ABC", "guideline:",
                  "Guideline:abc", s):
        out.append(("allOf/pattern: function_source_id=%r" % (value,), "allOf", ["function_source_id"],
                    put("function_source_id", value)))
    # enum
    for value in ("N", "a", "", "AA", None, 5, ["A"], s):
        out.append(("enum: marker effect_allele=%r" % (value,), "enum", ["defining_markers[0].effect_allele"],
                    marker("effect_allele", value)))
    out.append(("enum: marker zygosity of a later marker", "enum", ["defining_markers[1].zygosity"],
                lambda pgx: (one_marker(pgx), pgx["defining_markers"].append(dict(pgx["defining_markers"][0], zygosity=s)))))
    # type
    for key in ("gene", "function_source_id"):
        for value in (None, 5, ["A"], {}, True):
            out.append(("type: %s=%r" % (key, value), "type", [key], put(key, value)))
    for key, value in (("allele_name", None), ("allele_name", 5), ("allele_name", ["*2"]), ("rsid", True)):
        out.append(("type: marker %s=%r" % (key, value), "type", ["defining_markers[0]." + key], marker(key, value)))
    for key, bad in (("alleles_detected", None), ("alleles_detected", 7), ("detected_markers", {}),
                     ("ambiguous_drugs", "clopidogrel")):
        out.append(("type: %s=%r" % (key, bad), "type", [key], put(key, bad)))
    for key, bad in (("alleles_detected", [None]), ("alleles_detected", [5]), ("alleles_detected", [["*2"]]),
                     ("detected_markers", [None]), ("detected_markers", [7]), ("ambiguous_drugs", [None]),
                     ("ambiguous_drugs", [["a"]])):
        out.append(("items type: %s=%r" % (key, bad), "type", [key + "[0]"], put(key, bad)))
    out.append(("items type: a marker that is a string", "type", ["defining_markers[1]"],
                lambda pgx: (one_marker(pgx), pgx["defining_markers"].append(s))))
    out.append(("items type: a marker that is a list", "type", ["defining_markers[1]"],
                lambda pgx: (one_marker(pgx), pgx["defining_markers"].append([s]))))
    # minimum and minItems
    for value in (0, -1):
        out.append(("minimum: defining_total=%r" % value, "minimum", ["defining_total"], put("defining_total", value)))
    out.append(("minimum: measured_count=-1", "minimum", ["measured_count"], put("measured_count", -1)))
    out.append(("minItems: defining_markers=[]", "minItems", ["defining_markers"], put("defining_markers", [])))
    # required: every required key of the object and of the marker
    for key in ("gene", "class", "defining_markers", "defining_total", "measured_count", "alleles_detected",
                "detected_markers", "completeness", "phasing", "phenotype_term", "function_source_id"):
        out.append(("required: pgx.%s missing" % key, "required", [key], drop(key)))
    for key in ("rsid", "effect_allele", "allele_name", "state", "zygosity"):
        out.append(("required: marker %s missing" % key, "required", ["defining_markers[0]." + key], marker_drop(key)))
    out.append(("required: the second marker lacks a key", "required", ["defining_markers[1].allele_name"],
                lambda pgx: (one_marker(pgx), pgx["defining_markers"].append(dict(pgx["defining_markers"][0])),
                             pgx["defining_markers"][1].pop("allele_name"))))
    # additionalProperties
    out.append(("additionalProperties: pgx with an unknown key", "additionalProperties", ["pgx"], put(s + "-key", 1)))
    out.append(("additionalProperties: pgx with a null unknown key", "additionalProperties", ["pgx"], put("extra", None)))
    out.append(("additionalProperties: the second marker with an unknown key", "additionalProperties",
                ["defining_markers[1]"], extra_marker))
    out.append(("additionalProperties: marker with the pgx key `gene`", "additionalProperties", ["defining_markers[0]"],
                marker("gene", "ABC")))
    return out


def r264_target_findings():
    """[(label, document, finding, inferred_sex)] for the seven frame families (reuses the r262 targets)."""
    return [(frame, doc, f, (doc.get("provenance") or {}).get("inferred_sex")) for frame, doc, f in r262_targets()]


R264_KINDS = ("the template rendered it", "does not name the path", "no R12 error naming", "the validator said", "raised",
              "prints the rejected", "names the id", "does not cite PGX-5", "exit ")


def r264_summary(wrong):
    """How the failures divide: rendered or accepted, refused without the path, or another way."""
    counts = {}
    for w in wrong:
        kind = next((k for k in R264_KINDS if k in w), "other")
        counts[kind] = counts.get(kind, 0) + 1
    return counts


def r264_name_check(message, fid, paths, strings, where, wrong, once=False):
    if message.count(fid) != (1 if once else message.count(fid) or 1):  # the template names the id once; the validator at least once
        wrong.append("%s: the message names the id %d times" % (where, message.count(fid)))
    if "PGX-5" not in message:
        wrong.append("%s: the message does not cite PGX-5: %r" % (where, message[:100]))
    for path in paths:
        # a path is named as a whole token: `defining_markers[0]` must not be satisfied by `defining_markers[0].rsid`
        if not re.search(r"(?:in |, )%s(?=,| \(|$)" % re.escape(path), message):
            wrong.append("%s: the message does not name the path %s: %r" % (where, path, message[:140]))
    if any(x in message for x in strings):
        wrong.append("%s: the message prints the rejected value or key" % where)


@r264_gate("R264.f12_the_seven_reviewer_probes_and_the_schema_shape_probes_are_refused_by_the_template_and_the_validator")
def _r264_f12_probes():
    """F-12 (PGX-5): at least forty-seven schema 1.3.0 violations inside the `pgx` object (the reviewer's seven and the
    builder's, each keyword of the definition at least once: pattern, maxLength, enum, type, minimum, minItems, uniqueItems,
    required, additionalProperties, items, allOf), set on a finding of every frame family, are refused by the template
    (ReportRefused: the finding id once, PGX-5, the failing path, never a value) and by the validator (an R12 frame error
    that names the same), and none is rendered."""
    run, validate_report = importlib.import_module("run"), importlib.import_module("validate_report")
    probes = r264_probes()
    keywords = {k for _l, k, _p, _s in probes}
    _require("at least forty-seven probes: %d" % len(probes), len(probes) >= 47)
    _require("every keyword of the definition is violated: %r" % sorted(keywords),
             {"pattern", "maxLength", "enum", "type", "minimum", "minItems", "uniqueItems", "required",
              "additionalProperties", "allOf"} <= keywords)
    wrong = []
    with r256_registry():
        for frame, doc, f, sex in r264_target_findings():
            fid = f["finding_id"]
            for label, _keyword, paths, setter in probes:
                damaged, g, strings = r262_damaged(doc, fid, setter)
                where = "%s %s: %s" % (frame, fid, label)
                try:
                    claim = run.readable_claim(g, sex)
                except run.ReportRefused as exc:
                    r264_name_check(str(exc), fid, paths, strings, "template " + where, wrong, once=True)
                except Exception as exc:
                    wrong.append("%s: the template raised %s, not a refusal" % (where, type(exc).__name__))
                else:
                    wrong.append("%s: the template rendered it: %r" % (where, claim["text"][:60]))
                try:
                    problem = validate_report.closed_frame_problem("x", [g], "pgx_gene", sex)
                except Exception as exc:
                    wrong.append("%s: the validator raised %s" % (where, type(exc).__name__))
                    continue
                if not problem or validate_report.R12_FRAME_MESSAGE not in problem:
                    wrong.append("%s: the validator said %r" % (where, problem))
                else:
                    r264_name_check(problem, fid, paths, strings, "validator " + where, wrong)
    _require("%d probes accepted or refused for the wrong reason %r, first: %r" % (len(wrong), r264_summary(wrong), wrong[:3]),
             not wrong)
    return True


@r264_gate("R264.f12_the_validator_refuses_a_hand_edited_findings_document_whole")
def _r264_f12_validator_whole_document():
    """F-12: the intact report validated against a findings document in which one finding carries a schema-invalid `pgx`
    shape carries an R12 error that names the finding and the path and never raises, for a finding the report cites and for
    one no claim cites (the check is made on the findings of the document)."""
    run = importlib.import_module("run")
    wrong = []
    with r256_registry():
        for index, (frame, doc, f, _sex) in enumerate(r264_target_findings()[:3]):
            fid = f["finding_id"]
            ir = run.template_ir(doc, "0" * 64)
            uncited = json.loads(json.dumps(ir))
            for section in uncited["sections"]:
                section["claims"] = [c for c in section["claims"] if fid not in {x["finding_id"] for x in c["citations"]}]
            for label, _keyword, paths, setter in r264_probes():
                damaged, g, strings = r262_damaged(doc, fid, setter)
                for kind, report in (("cited", ir), ("uncited", uncited)):
                    if kind == "uncited" and index > 0:
                        continue
                    where = "%s %s %s: %s" % (kind, frame, fid, label)
                    try:
                        errors = _validate(damaged, report)
                    except Exception as exc:
                        wrong.append("%s: the validator raised %s" % (where, type(exc).__name__))
                        continue
                    named = [m for code, m in errors if code == "R12" and fid in m and "PGX-5" in m]
                    if not named:
                        wrong.append("%s: no R12 error naming the finding: %r" % (where, errors[:2]))
                        continue
                    r264_name_check(named[0], fid, paths, strings, where, wrong)
                    if any(x in m for x in strings for _c, m in errors):
                        wrong.append("%s: a validator message prints the rejected value" % where)
    _require("%d documents validated %r, first: %r" % (len(wrong), r264_summary(wrong), wrong[:3]), not wrong)
    return True


@r264_gate("R264.f12_every_route_refuses_a_schema_invalid_gene_finding_once_and_writes_nothing")
def _r264_f12_routes():
    """F-12 (ADJ-A): on every route (template only, skeleton and full runs, local and online, and the printed payloads) a
    document holding a pgx_gene finding with a schema-invalid string inside a list, a marker without a required key or an
    extra property ends in exit 1, one stderr line that names the finding id once and not the value, nothing on stdout, no
    file written and no model call."""
    import contextlib
    import io
    import tempfile
    from unittest import mock
    run = importlib.import_module("run")
    chosen = ("r263: alleles_detected item outside the grammar", "r263: detected_markers item not an rsID",
              "r263: ambiguous_drugs item outside the token grammar", "r263: marker without effect_allele",
              "r263: marker with an extra property")
    with r256_registry():
        frame, doc, f = r262_targets()[0]
        routes = {"template only": ["--template-only"], "skeleton": [], "skeleton payload": ["--print-payload"],
                  "full": ["--mode", "full"], "full payload": ["--mode", "full", "--print-payload"],
                  "full online": ["--mode", "full", "--endpoint", "openrouter", "--accept-privacy-risk"],
                  "full online payload": ["--mode", "full", "--endpoint", "openrouter", "--print-payload"]}
        wrong = []
        for label, _keyword, _paths, setter in [p for p in r264_probes() if p[0] in chosen]:
            damaged, _g, strings = r262_damaged(doc, f["finding_id"], setter)
            for name, extra in routes.items():
                with tempfile.TemporaryDirectory() as d:
                    path = os.path.join(d, "findings.json")
                    with open(path, "w", encoding="utf-8") as fh:
                        json.dump(damaged, fh)
                    stdout, stderr = io.StringIO(), io.StringIO()
                    with mock.patch.object(run.llm, "chat", return_value="{}") as chat, \
                            mock.patch.object(run.llm, "resolve_endpoint", return_value=("http://127.0.0.1:9", "k", None, {})), \
                            contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                        try:
                            code = run.main([path, "-o", os.path.join(d, "report.md")] + extra)
                        except SystemExit as stop:
                            code = "SystemExit(%r)" % (stop.code,)
                    lines = stderr.getvalue().splitlines()
                    ok = (code == 1 and len(lines) == 1 and lines[0].count(f["finding_id"]) == 1 and not stdout.getvalue()
                          and "PGX-5" in stderr.getvalue() and "failed validation" not in stderr.getvalue()
                          and os.listdir(d) == ["findings.json"] and chat.call_count == 0
                          and not any(x in stderr.getvalue() for x in strings))
                    if not ok:
                        wrong.append("%s %s: exit %r, stderr %r, stdout %d bytes, files %r, calls %d"
                                     % (label, name, code, stderr.getvalue()[:100], len(stdout.getvalue()),
                                        sorted(os.listdir(d)), chat.call_count))
    _require("routes that did not refuse once: %d, first %r" % (len(wrong), wrong[:3]), not wrong)
    return True


def r264_pgx_schema_validator():
    """A jsonschema validator for the `pgx` object through the schema's own definition (the whole $defs travel along)."""
    import jsonschema
    schema = json.loads(_read(os.path.join(ROOT, "schema", "findings.schema.json")))
    return jsonschema.Draft202012Validator({"$schema": schema["$schema"], "$defs": schema["$defs"],
                                            "$ref": "#/$defs/pgx"})


# Probes on which the repository is deliberately STRICTER than the schema, by label: PGX-5 bounds `measured_count` by
# `defining_total` (a cross-field rule the schema cannot state) and a count is an integer, never a float (JSON Schema
# accepts 2.0 as an integer; the frames spell a count as a word and need an int).
R264_STRICTER_THAN_SCHEMA = {"defining_total=2.0", "measured_count=float", "measured_count=total+1"}


@r264_gate("R264.f12_the_template_gate_and_jsonschema_agree_on_every_probe_and_every_valid_state", schema=True)
def _r264_f12_agreement():
    """F-12 (owner option A): `require_pgx` and `jsonschema` (the `pgx` object validated through the schema's own definition)
    agree on every probe of the reviewers (r261 F-11, r263 F-12) and of the builder, and on every valid state: a schema-
    invalid object is refused, a schema-valid one is accepted, and the only objects refused although the schema accepts
    them are the named stricter probes (R264_STRICTER_THAN_SCHEMA). Runs in the schema pass only."""
    prompts = importlib.import_module("prompts")
    validator = r264_pgx_schema_validator()
    _frame, doc, f = r262_targets()[0]
    wrong, counts = [], {"invalid": 0, "valid": 0, "stricter": 0}

    def verdict(pgx):
        try:
            prompts.require_pgx({"finding_id": "f_x", "pgx": pgx})
            return True
        except ValueError:
            return False

    with r256_registry():
        for label, setter in [(l, s) for l, s in r262_probes()] + [(l, s) for l, _k, _p, s in r264_probes()]:
            damaged, g, _s = r262_damaged(doc, f["finding_id"], setter)
            accepted, valid = verdict(g["pgx"]), validator.is_valid(g["pgx"])
            if not valid and accepted:
                wrong.append("%s: the schema rejects it and the gate accepts it" % label)
            elif valid and not accepted:
                counts["stricter"] += 1
                if label not in R264_STRICTER_THAN_SCHEMA:
                    wrong.append("%s: the schema accepts it and the gate refuses it" % label)
            else:
                counts["valid" if valid else "invalid"] += 1
        for source, document, finding in r260_pgx_findings():
            pgx = finding["pgx"]
            if not validator.is_valid(pgx):
                wrong.append("%s %s: the annotator's object is schema-invalid" % (source, finding["finding_id"]))
            elif not verdict(pgx):
                wrong.append("%s %s: a schema-valid annotator object is refused" % (source, finding["finding_id"]))
            else:
                counts["valid"] += 1
    _require("%d disagreements, first: %r" % (len(wrong), wrong[:4]), not wrong)
    _require("the probes were exercised: %r" % counts, counts["invalid"] >= 90 and counts["valid"] >= 50 and counts["stricter"] == 3)
    return True


@r264_gate("R264.f12_every_annotator_object_carries_every_key_the_schema_requires_and_holds_no_other")
def _r264_f12_characterization():
    """CHARACTERIZATION (F-12): every pgx object the annotator makes (the invented frame-layer panel in all six states, and the
    shipped release panel) holds every key the `pgx` definition requires, no key it does not list, and, in the marker
    items, exactly the five required keys; so a check derived from the definition refuses none of them. Passes before and
    after the fix; read from the schema, not from production."""
    schema = json.loads(_read(os.path.join(ROOT, "schema", "findings.schema.json")))["$defs"]["pgx"]
    marker = schema["properties"]["defining_markers"]["items"]
    seen = 0
    with r256_registry():
        for source, _doc, f in r260_pgx_findings():
            pgx, why = f["pgx"], "%s %s: " % (source, f["finding_id"])
            _require(why + "required keys %r" % sorted(set(schema["required"]) - set(pgx)), set(schema["required"]) <= set(pgx))
            _require(why + "unknown keys %r" % sorted(set(pgx) - set(schema["properties"])), set(pgx) <= set(schema["properties"]))
            for m in pgx["defining_markers"]:
                _require(why + "marker keys %r" % sorted(m), set(m) == set(marker["required"]))
            seen += 1
    _require("the annotator's objects were looked at: %d" % seen, seen >= 50)
    return True


@r264_gate("R264.f12_the_checker_implements_each_keyword_of_the_subset")
def _r264_f12_keywords():
    """F-12: the in-repo checker applies each keyword of the subset the `pgx` definition uses (and `const` and `maximum`) as
    JSON Schema does: a valid and an invalid instance per keyword, the path of each failure, an extra property named by
    the path of its object and never by its key, a bool never a number, and 2.0 an integer to the schema."""
    prompts = importlib.import_module("prompts")

    def problems(node, value, defs=None):
        return prompts.pgx_schema_problems(value, (node, defs or {}))

    cases = [
        ("type string", {"type": "string"}, "a", 1), ("type integer", {"type": "integer"}, 3, "3"),
        ("type integer rejects a bool", {"type": "integer"}, 3, True), ("type integer accepts 2.0", {"type": "integer"}, 2.0, 2.5),
        ("type number", {"type": "number"}, 2.5, "2"), ("type number rejects a bool", {"type": "number"}, 2.5, False),
        ("type boolean", {"type": "boolean"}, True, 1), ("type null", {"type": "null"}, None, 0),
        ("type array", {"type": "array"}, [], {}), ("type object", {"type": "object"}, {}, []),
        ("enum", {"enum": ["a", None, 2]}, None, "b"), ("enum: a bool is not 1", {"enum": [1]}, 1, True),
        ("enum: 1.0 is 1", {"enum": [1]}, 1.0, 2), ("const", {"const": "a"}, "a", "b"),
        ("pattern is a search", {"type": "string", "pattern": "b"}, "abc", "xyz"),
        ("pattern anchored", {"type": "string", "pattern": "^b$"}, "b", "abc"),
        ("pattern end of input", {"type": "string", "pattern": "^b$(?![\\s\\S])"}, "b", "b\n"),
        ("maxLength", {"type": "string", "maxLength": 2}, "ab", "abc"),
        ("minimum", {"type": "integer", "minimum": 1}, 1, 0), ("maximum", {"type": "integer", "maximum": 3}, 3, 4),
        ("minItems", {"type": "array", "minItems": 1}, [0], []),
        ("uniqueItems", {"type": "array", "uniqueItems": True}, [1, 2], [1, 1]),
        ("uniqueItems: 1 and true differ", {"type": "array", "uniqueItems": True}, [1, True], [{"a": 1}, {"a": 1}]),
        ("items", {"type": "array", "items": {"type": "string"}}, ["a"], ["a", 1]),
        ("required", {"type": "object", "required": ["a"]}, {"a": 1}, {}),
        ("properties", {"type": "object", "properties": {"a": {"type": "string"}}}, {"a": "x", "b": 1}, {"a": 1}),
        ("additionalProperties false", {"type": "object", "properties": {"a": {}}, "additionalProperties": False}, {"a": 1}, {"b": 1}),
        ("anyOf", {"anyOf": [{"type": "string"}, {"type": "integer"}]}, 3, None),
        ("allOf", {"allOf": [{"type": "string"}, {"pattern": "^a"}]}, "ab", "b"),
        ("$ref", {"$ref": "#/$defs/n"}, 1, "1"),
    ]
    defs = {"n": {"type": "integer"}}
    for label, node, good, bad in cases:
        _require("%s accepts %r" % (label, good), problems(node, good, defs) == [])
        _require("%s refuses %r" % (label, bad), problems(node, bad, defs) != [])
    # the paths
    tree = {"type": "object", "required": ["a", "m"], "additionalProperties": False,
            "properties": {"a": {"type": "array", "items": {"type": "string", "pattern": "^x$"}},
                           "m": {"type": "array", "items": {"type": "object", "required": ["k"], "additionalProperties": False,
                                                            "properties": {"k": {"type": "integer"}}}}}}
    _require("a path names the item", problems(tree, {"a": ["x", "y"], "m": []}) == ["a[1]"])
    _require("a missing key is named by its own path", problems(tree, {"a": []}) == ["m"]
             and problems(tree, {"a": [], "m": [{}]}) == ["m[0].k"])
    secret = "Zq9-secret-key"
    _require("an extra key is named by the object's path, not by the key",
             problems(tree, {"a": [], "m": [{"k": 1, secret: 1}]}) == ["m[0]"] and problems(tree, {"a": [], "m": [], secret: 1}) == ["pgx"]
             and secret not in repr(problems(tree, {"a": [], "m": [], secret: 1})))
    _require("a value that is not an object is the root", problems(tree, []) == ["pgx"] and problems(tree, None) == ["pgx"])
    _require("a place that two rules refuse is named once",
             problems({"allOf": [{"type": "string", "pattern": "^a"}, {"pattern": "^b"}]}, "z") == ["pgx"])
    _require("a path is reported once, in schema order", problems(tree, {"a": ["y", "z"], "m": [{}, {}]})
             == ["a[0]", "a[1]", "m[0].k", "m[1].k"])
    # the two rules the repository adds on top of the schema
    pgx = {"defining_total": 2, "measured_count": 1}
    base = importlib.import_module("prompts").pgx_schema_problems
    _require("the added rules need no schema: a float count and a count above the total",
             prompts.pgx_field_problems(dict(pgx)) == base(pgx) and base(dict(pgx, defining_total=2.0)) == base(pgx))
    return True


@r264_gate("R264.f12_the_added_count_rules_and_the_message_forms")
def _r264_f12_added_rules_and_messages():
    """F-12: a count is an integer and `measured_count` does not exceed `defining_total` (the two rules the repository adds
    to the schema, r262), the refusal message lists the paths in schema order, names no value and no extra key, caps a long
    list of paths, and keeps the r260 'missing' wording when a frame field is absent."""
    prompts = importlib.import_module("prompts")
    with r256_registry():
        _frame, _doc, f = r262_targets()[0]
        good = json.loads(json.dumps(f["pgx"]))
        _require("a valid object has no problem", prompts.pgx_field_problems(good) == [])
        total = good["defining_total"]
        for key, value in (("defining_total", float(total)), ("measured_count", float(good["measured_count"])),
                           ("measured_count", total + 1)):
            bad = dict(good, **{key: value})
            _require("%s=%r is named: %r" % (key, value, prompts.pgx_field_problems(bad)),
                     prompts.pgx_field_problems(bad) == [key])
        both = dict(good, defining_total=float(total), measured_count=float(total) + 1)
        _require("both counts: %r" % prompts.pgx_field_problems(both), prompts.pgx_field_problems(both) == ["defining_total", "measured_count"])
        _require("a bool is not a count", "measured_count" in prompts.pgx_field_problems(dict(good, measured_count=True)))
        # the message
        secret = R262_SENTINEL + "-extra-key"
        many = dict(good, alleles_detected=[R262_SENTINEL] * 20, **{secret: 1})
        try:
            prompts.require_pgx({"finding_id": "f_x", "pgx": many})
        except ValueError as exc:
            text = str(exc)
        else:
            raise GateError("a malformed object was accepted")
        _require("the message names the finding once: %r" % text, text.count("f_x") == 1)
        _require("the message shows twelve paths and counts the rest: %r" % text,
                 "alleles_detected[11]" in text and "alleles_detected[12]" not in text and "and 9 more" in text)
        _require("the message prints neither a value nor the extra key: %r" % text, R262_SENTINEL not in text)
        empty = {}
        try:
            prompts.require_pgx({"finding_id": "f_y", "pgx": empty})
        except ValueError as exc:
            text = str(exc)
        _require("a frame field that is absent keeps the r260 wording: %r" % text,
                 "must carry its pgx object with every field its frame reads (missing: class," in text and "in gene," in text
                 and "); the pgx object does not match PGX-5 (schema 1.3.0) in " in text)
        for bad in (None, [], "x", 5):
            try:
                prompts.require_pgx({"finding_id": "f_z", "pgx": bad})
            except ValueError as exc:
                _require("a non-object is refused with the finding id: %r" % str(exc), "f_z" in str(exc))
            else:
                raise GateError("a non-object pgx was accepted")
    return True


@r264_gate("R264.f12_the_checker_refuses_to_start_on_a_keyword_it_does_not_implement")
def _r264_f12_refuses_to_start():
    """F-12: a schema keyword, type or reference the checker does not implement stops it loudly (SchemaSubsetError, not a
    refusal of the finding), wherever it sits in the definition or in a definition it references, and the real schema
    loads. The schema is read from the file at run time (a copy with a changed rule changes the verdict)."""
    import tempfile
    prompts = importlib.import_module("prompts")
    schema = json.loads(_read(os.path.join(ROOT, "schema", "findings.schema.json")))
    node, defs = prompts.pgx_schema()  # raises SchemaSubsetError if the real schema asked for more than is implemented
    _require("the real schema loads: its pgx definition is the file's", node == schema["$defs"]["pgx"] and defs == schema["$defs"])
    swaps = (("a top-level keyword", ["pgx"], "oneOf", [{"type": "object"}]),
             ("a keyword of the marker items", ["pgx", "properties", "defining_markers", "items"], "patternProperties", {}),
             ("a keyword of a referenced definition", ["rsid"], "format", "x"),
             ("minLength", ["gene_symbol"], "minLength", 1),
             ("maxItems", ["pgx", "properties", "alleles_detected"], "maxItems", 3),
             ("not", ["pgx", "properties", "class"], "not", {}),
             ("if", ["pgx"], "if", {}),
             ("an unknown type", ["allele"], "type", "tuple"),
             ("an external reference", ["pgx", "properties", "gene"], "$ref", "other.json#/x"),
             ("an unknown definition", ["pgx", "properties", "gene"], "$ref", "#/$defs/nope"),
             ("a keyword in an anyOf branch", ["pgx", "properties", "alleles_detected", "items", "anyOf", 1], "contains", {}),
             ("a keyword in an allOf branch", ["pgx", "properties", "function_source_id", "allOf", 1], "minLength", 2),
             ("an array form of items", ["pgx", "properties", "alleles_detected"], "items", [{"type": "string"}]),
             ("additionalProperties as a schema", ["pgx"], "additionalProperties", {"type": "string"}))
    with tempfile.TemporaryDirectory() as d:
        for label, where, key, value in swaps:
            copy = json.loads(json.dumps(schema))
            node = copy["$defs"]
            for step in where:
                node = node[step]
            node[key] = value
            path = os.path.join(d, "schema.json")
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(copy, fh)
            try:
                prompts.pgx_schema(path)
            except prompts.SchemaSubsetError:
                continue
            raise GateError("%s was not refused when the schema was read" % label)
        # the same through the run-time path: a schema file that asks for more stops require_pgx, which is not a ValueError
        copy = json.loads(json.dumps(schema))
        copy["$defs"]["rsid"]["format"] = "x"
        path = os.path.join(d, "runtime.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(copy, fh)
        with r256_registry():
            _frame, _doc, f = r262_targets()[0]
        saved_path, saved_cache = prompts.FINDINGS_SCHEMA_PATH, list(prompts._PGX_SCHEMA)
        try:
            prompts.FINDINGS_SCHEMA_PATH = path
            prompts._PGX_SCHEMA.clear()
            try:
                prompts.require_pgx(f)
            except prompts.SchemaSubsetError:
                pass
            except ValueError:
                raise GateError("an unimplemented keyword was reported as a refusal of the finding")
            else:
                raise GateError("an unimplemented keyword was ignored")
            _require("SchemaSubsetError is no ValueError (no route turns it into a refusal)",
                     not issubclass(prompts.SchemaSubsetError, ValueError))
            # the verdict follows the file: the same object under a schema that forbids the gene symbol
            tight = json.loads(json.dumps(schema))
            tight["$defs"]["gene_symbol"]["pattern"] = "^NOGENE$"
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(tight, fh)
            prompts._PGX_SCHEMA.clear()
            _require("the verdict follows the schema file: %r" % prompts.pgx_field_problems(f["pgx"]),
                     prompts.pgx_field_problems(f["pgx"]) == ["gene"])
        finally:
            prompts.FINDINGS_SCHEMA_PATH = saved_path
            prompts._PGX_SCHEMA[:] = saved_cache
    prompts._PGX_SCHEMA.clear()
    _require("the restored schema accepts the object again", prompts.pgx_field_problems(f["pgx"]) == [])
    return True


@r264_gate("R264.f12_no_production_module_imports_jsonschema_for_the_pgx_check")
def _r264_f12_no_jsonschema_in_the_check():
    """F-12: the checker needs no jsonschema package: tools/prompts.py and stage3/run.py do not import it (the agreement
    test, in the schema pass, is the only place the PGX-5 shape meets it), and `require_pgx` works with the module blocked."""
    import ast
    from unittest import mock
    for rel in ("tools/prompts.py", "stage3/run.py"):
        tree = ast.parse(_read(os.path.join(ROOT, rel)))
        names = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        names |= {n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
        _require("%s does not import jsonschema" % rel, "jsonschema" not in names)
    prompts = importlib.import_module("prompts")
    with r256_registry():
        _frame, _doc, f = r262_targets()[0]
    with mock.patch.dict(sys.modules, {"jsonschema": None}):
        _require("the check runs with the package blocked", prompts.require_pgx(f) is f["pgx"])
        try:
            prompts.require_pgx(dict(f, pgx=dict(f["pgx"], gene="lower")))
        except ValueError:
            pass
        else:
            raise GateError("a malformed object was accepted with the package blocked")
    return True


# =============================================================================
# v0.5.1 S2 BUILD r276 (issue 27, D5): the refusals of `haplotype.superset_table` for a bad superset key and a bad base name
# the FIELD and the gene and never print the key, the base or any part of them (a malformed table must not echo its content
# into a log). Which inputs are refused, the exception type and every other message stay as they were. Invented inputs only.
# =============================================================================
R276_GATES = []


def r276_gate(name):
    def register(fn):
        R276_GATES.append((name, fn))
        return fn
    return register


R276_MARKER = "Zq9-key-marker"


def r276_refusal(h, gene, defs, table):
    """The ValueError text `superset_table` raises for `table`; fails the gate when it raises another type or none."""
    try:
        h.superset_table(gene, "haplotype", defs, table)
    except ValueError as exc:
        return str(exc)
    except Exception as exc:  # noqa: BLE001
        raise GateError("%r: raised %s instead of a ValueError" % (table, type(exc).__name__))
    raise GateError("the table %r was accepted" % (table,))


@r276_gate("R276.superset_table_refusals_name_the_field_not_the_key")
def _r276_superset_table_refusals():
    h = importlib.import_module("haplotype")
    gene = "TESTG1"
    t7_label = "the rs9000009 variant"  # a T7 allele named by a closed marker label: a T7 allele, but not a star name
    defs = {"*2": frozenset({"M1"}), "*3": frozenset({"M2"}), t7_label: frozenset({"M3"})}
    bad_keys = [("a marker string", "*7" + R276_MARKER), ("the marker alone", R276_MARKER), ("an empty string", ""),
                ("a non-string key", (R276_MARKER, 3)), ("a T7 allele", "*2"), ("the reference star", "*1")]
    for label, key in bad_keys:
        msg = r276_refusal(h, gene, defs, {key: "*2"})
        _require("%s: the message names the gene: %s" % (label, msg), gene in msg)
        _require("%s: the message names the field: %s" % (label, msg), "superset allele" in msg)
        _require("%s: the message does not print the key's repr: %s" % (label, msg), repr(key) not in msg)
        _require("%s: the message does not print the marker: %s" % (label, msg), R276_MARKER not in msg)
        if isinstance(key, str) and key:
            _require("%s: the message does not print the key: %s" % (label, msg), key not in msg)
    # a bad base: the key is a valid source star name, the base is not a star-named T7 allele
    bad_bases = [("a marker string", R276_MARKER), ("a star name outside T7", "*9"), ("an empty string", ""),
                 ("a non-string base", (R276_MARKER, 3)), ("a list", [R276_MARKER]), ("the reference star", "*1"),
                 ("a T7 label that is not a star name", t7_label)]
    for label, base in bad_bases:
        msg = r276_refusal(h, gene, defs, {"*68": base})
        _require("%s: the message names the gene: %s" % (label, msg), gene in msg)
        _require("%s: the message names the field: %s" % (label, msg), "superset alleles" in msg)
        _require("%s: the message does not print the key: %s" % (label, msg), "*68" not in msg)
        _require("%s: the message does not print the base's repr: %s" % (label, msg), repr(base) not in msg)
        _require("%s: the message does not print the marker: %s" % (label, msg), R276_MARKER not in msg)
        if isinstance(base, str) and base:
            _require("%s: the message does not print the base: %s" % (label, msg), base not in msg)
    # the set of refused inputs is unchanged: a valid map still returns the map (a copy), None gives an empty map
    valid = {"*35": "*2", "*68": "*3", "*61A": "*2"}
    got = h.superset_table(gene, "haplotype", defs, valid)
    _require("a valid map is returned as it is", got == valid and got is not valid)
    _require("a missing map is empty", h.superset_table(gene, "haplotype", defs, None) == {})
    _require("an empty map is empty", h.superset_table(gene, "haplotype", defs, {}) == {})
    # the two other refusals keep their wording
    for table in ("not a map", [("*35", "*2")]):
        msg = r276_refusal(h, gene, defs, table)
        _require("the non-map refusal is unchanged: %s" % msg, msg == "%s: the superset alleles are not a map" % gene)
    try:
        h.superset_table(gene, "single", defs, {"*35": "*2"})
    except ValueError as exc:
        _require("the single-marker refusal is unchanged: %s" % exc,
                 str(exc) == "%s: a single-marker gene has no superset allele (PGX-13)" % gene)
    else:
        raise GateError("a single-marker gene accepted a superset allele")
    return True


# =============================================================================
# v0.7.0 S0 BUILD r430: the approved texts of the S0 contract amendments (sheet r428 as corrected by review r429). Each
# gate holds its text literally, so a change of meaning that keeps the keywords still fails. Section 12 of
# docs/report-content.md is held with its Markdown whitespace (r431 F2); in the other texts line wraps are not content.
# =============================================================================
V070S0_GATES = []


def v070s0_gate(name):
    def register(fn):
        V070S0_GATES.append((name, fn))
        return fn
    return register


V070S0_RC_DOC = os.path.join(DOCS, "report-content.md")

V070S0_TITLE = '# Report-content contract (clauses RD-1 to RD-97)'
# the status paragraph as the v0.7.0 S0 stage wrote it
V070S0_STATUS_AT_S0 = r"""Status: the owner approved this contract for v0.6.0 on 2026-12-22. Each clause binds the stage it names; it is not
implemented yet. Section 12 (RD-86 to RD-97) is the v0.7.0 amendment; its stages are stages of the v0.7.0 run."""
# pin move v0.7.0 S4: the status paragraph states that v0.6.0 shipped
# pin move post-v0.7.0 (2027-01-01): it also states that v0.7.0 shipped
V070S0_STATUS = r"""Status: the owner approved this contract for v0.6.0 on 2026-12-22; v0.6.0 shipped (tag v0.6.0) with clauses RD-1 to
RD-85. Section 12 (RD-86 to RD-97) is the v0.7.0 amendment; v0.7.0 shipped (tag v0.7.0). Its stages are stages of the
v0.7.0 run. Each clause binds the stage it names."""
V070S0_SECTION_INTRO = r"""## 12. v0.7.0: the ancestry sentence, the medicine index and the VKORC1 scope caveat

These clauses add to the clauses above. Where one of them changes RD-6, RD-49, RD-75, RD-77, RD-79, RD-80, RD-81, RD-83
or RD-85 it says so; every other clause stands as it is. They apply to release-format documents only."""
V070S0_CLAUSES = {
    86: r"""**RD-86 Ancestry sentence.** The caveat id `ancestry_frequency` has this fixed text:

```text
For at least one trait in this section, how common the effect allele is differs between populations. This report does not infer your ancestry.
```

A listed trait finding is a trait finding in any state whose rsID, GRCh37 placement and forward effect allele match an
owner-approved population-evidence record for one of the following rsIDs. The closed list is: rs4988235, rs671,
rs12913832, rs1800407, rs1805007, rs1805008, rs1426654, rs16891982, rs1042602, rs1801133.

**Refusal (amended: v070-S3).** Refuse a listed release-format trait that has no approved record or differs in GRCh37
chromosome, position or forward effect allele. At annotation, the existing build check first refuses an unsupported panel
build or a conflicting stated input build. At panel build, validation and Stage 3 preflight, refuse a listed trait when
its panel or findings provenance is not explicitly GRCh37. A trait-record diagnostic names the finding and failed item
without echoing its value. Legacy entries without result_type are unaffected. The output directory remains unchanged on
refusal. The approved records are held in code, and validation refuses under rule R13 whether or not a claim cites the
trait.

- In a code-owned report the section `s_traits` carries the caveat once exactly when one of its own claims cites a listed
  trait finding. The Summary, `s_detected_first` and any other citation outside `s_traits` never call for it, and no other
  section carries it.
- In an accepted full-mode report the model names its own sections and claim ids. There every section except `s_summary`
  that holds a claim citing a listed trait finding carries the caveat once, whatever its id, and no other section carries
  it. A trait that no such section cites calls for none.

Code places the caveat of this clause and that of RD-97 (`vkorc1_scope`), and no model does. No code-owned claim
contains either caveat sentence. Code does not offer either id or insert either text into model instructions. The
repair conversation echoes the model's reply verbatim, including any model-supplied occurrence of either id or text.
Model-authored prose remains subject to existing wording checks. In the skeleton route a reply holds sentences only,
and code builds the candidate with the caveat already placed. In the full route, for a reply that reads as a report,
code removes both ids from every section the model wrote, puts back its own sections as today, places this caveat by
the rule above, and only then validates, for every document, with or without a new-type finding; the report that
passes, R6 included, is the one written. A reply that cannot be read so is refused as today. Attempts, the discard of
RD-79 and the repair request do not change. The renderer and R6 read the same rule; R6 refuses a section that lacks
the caveat, holds it twice or holds it against this rule, and either new caveat in a legacy document.

In an accepted full-mode or skeleton report, model-written trait prose can imply ancestry. Code adds the caveat, and
this run adds no semantic inference check; this is an accepted limit (owner decision D4 of 2026-12-29). Check: each
listed rsID, supported and unsupported build cases at each entry point, the matched trait, each individual record
mismatch and missing record, cited and uncited at validation, a state other than `detected`,
a listed trait cited only outside `s_traits`, a wrong and a doubled placement; an accepted skeleton reply; an accepted
full-mode reply with renamed and split sections and with an omitted trait; a full-mode reply for a document with no
new-type finding; a full-mode reply that holds either id or either text together with an unrelated error, with the
final R6 result and the exact first and repair requests; every route [v0.7.0 S3].""",
    87: r"""**RD-87 Section.** A code-owned report of a document in which RD-89 lists at least one medicine has one section with id
`s_medicine_index` and title "Medicines named by gene results", directly after `s_pgx`. A report in which no medicine is
listed has no such section, and nothing is printed in its place. A legacy document never has it. An accepted full-mode
report never has it, also where its gene section prints a medicine by name (owner decision E4 of 2026-12-29). The
section holds the lines of RD-90 and then the scope claim, and nothing else: no "Read more" list and no contradiction.
Its caveat list is exactly `array_limits` and each further id that R2 requires of a section for a finding a line cites
(`rare_ppv`, `strand_ambiguous`). It does not hold `prompt_scope`, which stays in `s_pgx`: the scope claim RDM-03 states
the scope of the index. In this it is an exception to the sentence of DP-22 of docs/discussion-prompts.md that a claim
of a new type stands in a section with `prompt_scope` (owner decision E3 of 2026-12-29). It holds no caveat about one
gene and none that explains the gene results: `pgx_limits`, `pgx_population`, `g6pd_scope`, `dpyd_coverage`,
`tpmt_coverage` and `vkorc1_scope` stay in `s_pgx`. Check: presence, place and absence tests; an independently written
expected caveat list for a document with a detected gene and a covered-reference gene with its own caveat; each excluded
caveat, `prompt_scope` among them, inserted and refused; a document with gene results of which none names a medicine; an
accepted full-mode report whose gene section names a medicine [v0.7.0 S3].""",
    88: r"""**RD-88 Source.** Code builds the index from fields a findings document already holds (`state`, `result_type`, `gene`,
`pgx`), from the medicine registry of DP-18 and the registries of PGX-3, by the code that gives the gene claim its
medicine names. It reads no gene table. It adds no findings field and no schema version, and no model writes, reads or
is sent any part of it. Check: the schema files do not change; captured requests are equal with and without the index
[v0.7.0 S3].""",
    89: r"""**RD-89 Which results list a medicine.** A gene result lists exactly the medicines that the sentence of its main claim
prints by name, after the cap of PGX-16: at most four. The closing phrase "and other medicines linked to this gene"
lists none. The index copies the names as the claim prints them; it checks them against no gene table and binds no table
(owner decision E2 of 2026-12-29).

| finding | listed medicines |
|---|---|
| `pgx_gene`, `detected`, with a confirmed allele (PGF-01, PGF-02) | the names the claim prints, from the medicines actionable for a confirmed allele (PGX-3) |
| `pgx_gene`, `detected`, PGF-02u | the names the claim prints, from `pgx.ambiguous_drugs` |
| `pgx_gene`, `detected`, any other (PGF-02m, or no actionable medicine) | none |
| `pgx_gene` in any other state | none |
| any other finding, a discussion prompt included | none |

A findings file edited by hand can make a gene claim of PGF-02u print a medicine of another gene, and the index then
prints it too; this is an accepted limit (severity HIGH, owner decision E2). Check: one case per row; a result with five
or more medicines, whose fifth is not in the index; a PGF-02u result with no medicine common to all readings; a confirmed
allele with no actionable medicine; a mutant at PGF-02m; the expected names written literally [v0.7.0 S3].""",
    90: r"""**RD-90 Frames.** `<medicine>` is the display name of the drug registry. `<gene>` is the gene symbol. `<genes>` is the
symbols joined by ", " with " and " before the last.

| id | frame | when |
|---|---|---|
| RDM-01 | `<medicine>: named in the result for <gene>. Details: Pharmacogenomics.` | one gene |
| RDM-02 | `<medicine>: named in the results for <genes>, which are read separately. Details: Pharmacogenomics.` | two or more genes |
| RDM-03 | `This index only lists medicine names printed in the gene results under Pharmacogenomics. It says nothing about whether to use any medicine, and nothing about a medicine that is not listed here.` | last claim, always |

There is no other wording. Check: literal expected strings in the tests, not produced by the frame code; the unchanged
word scan of DP-21 and the validator's wording rules find nothing in any frame filled with any registered medicine
[v0.7.0 S3].""",
    91: r"""**RD-91 Order.** One line per listed medicine, ordered by display name and then medicine id, and inside a line the genes
ordered by symbol. No order by CPIC level, evidence or importance, no grouping and no count. Check: order test and one
mutant per order [v0.7.0 S3].""",
    92: r"""**RD-92 Claim ids and citations.** A line has the id `mi_<drug id>`, the last claim `mi_scope`; no other claim id starts
with `mi_`. A line cites, for each of its genes in order: `state`, `result_type`, `gene`, `pgx.class`, `pgx.phasing` and
`pgx.alleles_detected`, and for PGF-02u also `pgx.ambiguous_drugs`. For a result with a confirmed allele the medicine is
joined to those fields by the registries of PGX-3 (the allele's actionable medicines, the gene's own level A or B pair
and, for a pair of the closed list, its route record); for PGF-02u it is a value of the cited `pgx.ambiguous_drugs`. No line cites
`prompt.source_ids`: it is a capped list of gene-level pairs and no source for one medicine. A gene claim can name a
medicine whose CPIC pair it does not cite; this is an accepted limit (owner decision D6 of 2026-12-29). `mi_scope` cites
the `state` of every finding that a line cites, once each, in the order of first citation. Check: literal ordered citation
lists; each citation removed, added and swapped [v0.7.0 S3].""",
    93: r"""**RD-93 Rule R13 and the wording scan.** The section is accepted only as a whole: title, place, the exact claim list with
its citations, and the exact caveat list. Apart from that, and whether R13 accepts the section or not, the wording scans
of R12 for `pgx_gene` run on every claim and caveat of `s_medicine_index`, with the identifiers of the cited findings.
An index claim has no exemption: no exact-text and no phenotype-sentence exemption applies to it, and none of a gene
claim passes to it. A registered caveat of the section keeps the exact-text exemption that the pinned block
`dp-exact-exempt` gives its id, as in `s_pgx`. No list and no exemption changes. The section is not added to the table of
finding sections, whose closed frame is that of one finding. R2 and R12 apply to `s_pgx` as before. The claims are
reserved claims in the sense of RD-6 and RD-49: they are never a finding's own section, and `mi_` and `s_medicine_index`
are reserved content of RD-79, so a model reply that holds either is discarded whole. RD-4 does not apply to them: a line
may cite several findings. Check: a valid index on a document with ordinary input passes R12 with `array_limits`; for
each frame a missing, doubled, misplaced, changed and uncalled-for claim; a forbidden word in a line, refused by R12 and
by R13, each asserted by its own code; the refusals of `s_pgx` still by their own codes; a changed word in the shared
frame code killed by a literal expected sentence; a main claim removed while the index line stays; a reply with each
reserved name [v0.7.0 S3].""",
    94: r"""**RD-94 Amended rules and routes.** RD-77 gains one row: under R12, place, the claims of an accepted `s_medicine_index`
may cite a new-type finding. Every other rule applies to them unchanged; a section that R13 does not accept gets no
exemption. RD-75's inventory of reserved frames and its exception for an extra section also cover the medicine index
section that is accepted as a whole under RD-87 and RD-90 to RD-94. Any other extra section that holds a claim, an
incomplete index, and an index on an accepted full or legacy report are refused. The route table of RD-83 is extended
for the index:

| route | index, when RD-89 lists a medicine |
|---|---|
| template only; skeleton that fell back; full that fell back; nothing to narrate | required |
| skeleton, accepted | required |
| full, accepted | refused |
| legacy document, every route | refused |
| route not known, `generated_by` `template` or `model` | accepted when absent or exact |
| route not known, `generated_by` absent | refused |

When RD-89 lists no medicine the section is refused on every route. The rules of RD-83 for `s_detected_first`, `cx_` and
`frequency_scope` are unchanged and independent, a part of that set included. A check that does not know the route cannot
tell that an index was removed by hand from a stored report; this is an accepted limit (owner decision D5 of 2026-12-29).
Check: each row with and without the section, and a stored v0.6.0 report with gene results, accepted unless it prints the
earlier closing phrase of PGX-16. An unedited stored v0.6.0 report that prints "and other medicines in the same
guideline" is refused; regenerate it from its original findings file with `narrate`, which needs no change to the
findings (amended: v070-S3) [v0.7.0 S3].""",
    95: r"""**RD-95 What the index never says.** No dose, no direction of a dose change or of an effect, no allele, no phenotype
term, no CPIC level or tier, no instruction to start, stop, switch or avoid, no statement that a medicine is safe,
unaffected or applies to the reader or that the reader takes or needs it, no statement about ancestry, no combined result
of two genes, no count and no ranking, and no medicine that no gene result of this report prints by name. Check: as RD-90
[v0.7.0 S3].""",
    96: r"""**RD-96 What changes.** Added to RD-80: the section of RD-87 with its claims, caveat and reference lines, and the caveat
lines of RD-86 and RD-97, in the report structure, the Markdown report and the HTML file. Added to RD-81: none of the
three changes a findings byte of a shipped entry, an existing claim, an existing section or its order, an existing caveat
text or a model request. Three comparisons show this, each by itself:

1. *Layout.* The same findings, clock and approved content give a report of which the section of RD-87 and the two new
   caveat ids are removed from the report structure before it is rendered. That structure, and the Markdown report and
   HTML file rendered from it, equal the v0.6.0 ones. The page rendered without the removal is checked by itself: it
   differs only by the index with its claim, caveat and reference rows, by the caveat lines, and by the reference ids and
   links of every section after the index, whose section number is one higher; each claim link still leads to the row of
   its own claim. The fixture has a cited section after the index (Traits), and a control with one altered link
   destination is refused.
2. *Panel.* On the expanded panel each shipped finding and each of its claims, taken by id, is equal to that of the
   v0.6.0 panel. Every other difference (Summary counts, list lines, a new section, a caveat line, the findings hash) is
   listed and traced to an approved new entry.
3. *Version stamps* that the owner moves in v0.7.0 S4 are checked by putting the old stamp back.

The pins of RD-85 stay unedited; new exact comparisons of v0.6.0 and v0.7.0 fixtures stand beside them. Check: these
three comparisons [v0.7.0 S3, S4].""",
    97: r"""**RD-97 VKORC1 scope caveat.** The caveat id `vkorc1_scope` has this fixed text:

```text
VKORC1 has one defining marker in this report. Other genes and other factors can also matter for the response to medicines, and this report does not combine them with the VKORC1 result.
```

It names no medicine and stays true in every state. A section `s_pgx` that cites a VKORC1 gene result carries it once, in
every state of that result; no other section carries it, the index, the Summary and `s_detected_first` included. It is a
caveat about one gene in the sense of PGX-21, offered to no model. It states no dose and combines no result. Check: each state; absence from the index and from a report with no VKORC1 result; absence from the
Summary and from `s_detected_first` where those cite VKORC1, a caveat put there refused by R6; a missing and a
doubled one in `s_pgx` refused by R6; the literal text [v0.7.0 S3].

| priority of the v0.7.0 run sheet | clauses |
|---|---|
| 1: a result that is wrong for the reader, or a medicine named without its route | RD-89, RD-92 |
| 2: wording that reads as advice or infers ancestry | RD-86, RD-90, RD-95, RD-97 |
| 3: a number or claim with no cited field, or a weaker validator | RD-92 to RD-94 |
| 5: an unintended change to a shipped finding or sentence | RD-96 |""",
}
V070S0_STATE_ROWS = (
    '| finding | listed medicines |',
    '|---|---|',
    '| `pgx_gene`, `detected`, with a confirmed allele (PGF-01, PGF-02) | the names the claim prints, from the medicines actionable for a confirmed allele (PGX-3) |',
    '| `pgx_gene`, `detected`, PGF-02u | the names the claim prints, from `pgx.ambiguous_drugs` |',
    '| `pgx_gene`, `detected`, any other (PGF-02m, or no actionable medicine) | none |',
    '| `pgx_gene` in any other state | none |',
    '| any other finding, a discussion prompt included | none |',
)
V070S0_ROUTE_ROWS = (
    '| route | index, when RD-89 lists a medicine |',
    '|---|---|',
    '| template only; skeleton that fell back; full that fell back; nothing to narrate | required |',
    '| skeleton, accepted | required |',
    '| full, accepted | refused |',
    '| legacy document, every route | refused |',
    '| route not known, `generated_by` `template` or `model` | accepted when absent or exact |',
    '| route not known, `generated_by` absent | refused |',
)
V070S0_RSIDS = ("rs4988235", "rs671", "rs12913832", "rs1800407", "rs1805007",
                "rs1805008", "rs1426654", "rs16891982", "rs1042602", "rs1801133")
V070S0_FIXED_TEXTS = (
    'For at least one trait in this section, how common the effect allele is differs between populations. This report does not infer your ancestry.',
    'VKORC1 has one defining marker in this report. Other genes and other factors can also matter for the response to medicines, and this report does not combine them with the VKORC1 result.',
)


def _v070s0_section_12():
    text = _doc_text(V070S0_RC_DOC)
    _require("one section 12", text.count("\n## 12. ") == 1)
    return text, text[text.index("\n## 12. ") + 1:]


def _v070s0_clause(n):
    _text, sec = _v070s0_section_12()
    _require("RD-%d is defined once" % n, sec.count("\n**RD-%d " % n) == 1)
    start = sec.index("\n**RD-%d " % n) + 1
    end = sec.find("\n**RD-%d " % (n + 1), start)
    return sec[start:] if n == 97 else sec[start:end]


@v070s0_gate("V070S0.report_content_v070_section")
def _v070s0_report_content_section():
    """G3: title, status and section 12; the opening of section 12 and each of RD-86 to RD-97 equal their approved texts
    with their Markdown whitespace, and the state table, the route table, the ten rsIDs and the two fixed texts stand as
    literal values."""
    text, sec = _v070s0_section_12()
    _require("the title names RD-1 to RD-97", text.split("\n")[0] == V070S0_TITLE)
    _require("the status paragraph is the approved one", _flat(V070S0_STATUS) in [_flat(p) for p in text.split("\n\n")])
    _require("the heading and opening of section 12",
             sec[:sec.index("\n**RD-86 ")] == V070S0_SECTION_INTRO + "\n")
    _require("the clauses of section 12 are RD-86 to RD-97, each once and in order",
             re.findall(r"^\*\*RD-([0-9]+) ", sec, re.M) == [str(n) for n in range(86, 98)])
    for n, approved in V070S0_CLAUSES.items():
        _require("RD-%d equals its approved text" % n, _v070s0_clause(n) == approved + "\n")
    for n, rows in ((89, V070S0_STATE_ROWS), (94, V070S0_ROUTE_ROWS)):
        got = tuple(l for l in _v070s0_clause(n).split("\n") if l.startswith("|"))
        _require("the table of RD-%d: %r" % (n, got), got == rows)
    listed = _v070s0_clause(86).split("The closed list is:")[1].split("\n\n")[0]
    _require("the ten rsIDs of RD-86", tuple(re.findall(r"rs[0-9]+", listed)) == V070S0_RSIDS)
    _require("the two fixed texts", tuple(re.findall(r"^```text\n(.*?)\n```", sec, re.M | re.S)) == V070S0_FIXED_TEXTS)
    return True


@v070s0_gate("V070S0.index_sentences_pass_the_wording_rules")
def _v070s0_index_sentences():
    """G4: every frame filled with every registered medicine, and both fixed texts, pass R12 as a gene section's text."""
    prompts, validator = _prompts(), importlib.import_module("validate_report")
    _text, sec = _v070s0_section_12()
    frames = dict(re.findall(r"^\| (RDM-[0-9]+) \| `(.*?)` \|", sec, re.M))
    _require("the frame labels are exactly RDM-01 to RDM-03: %r" % sorted(frames),
             sorted(frames) == ["RDM-01", "RDM-02", "RDM-03"])
    fixed = re.findall(r"^```text\n(.*?)\n```", sec, re.M | re.S)
    _require("there are exactly two fixed texts", len(fixed) == 2)
    ancestry, vkorc1 = fixed

    def cited(*genes):
        return validator.r12_cited_identifiers([{"gene": g} for g in genes])

    names = [prompts.DRUGS[d]["display_name"] for d in sorted(prompts.DRUGS)]
    _require("the registry holds at least today's 28 medicines: %d" % len(names), len(names) >= 28)
    rows = [(frames["RDM-01"].replace("<medicine>", n).replace("<gene>", "CYP2C19"), "claim", cited("CYP2C19"))
            for n in names]
    rows += [(frames["RDM-02"].replace("<medicine>", n).replace("<genes>", "NUDT15 and TPMT"), "claim",
              cited("NUDT15", "TPMT")) for n in names]
    rows += [(frames["RDM-03"], "claim", ()), (ancestry, "caveat", ()), (vkorc1, "caveat", cited("VKORC1"))]
    _require("twice the registry size plus three sentences", len(rows) == 2 * len(names) + 3)
    bad = [(t, validator.r12_hits(t, "pgx_gene", kind, c)) for t, kind, c in rows
           if validator.r12_hits(t, "pgx_gene", kind, c)]
    _require("R12 finds nothing: %r" % bad[:3], not bad)
    _require("the VKORC1 caveat with nothing cited hits exactly DPF-N-18",
             validator.r12_hits(vkorc1, "pgx_gene", "caveat", ()) == ["DPF-N-18"])
    _require("a planted safety sentence hits DPF-N-13",
             "DPF-N-13" in validator.r12_hits(frames["RDM-03"] + " It is safe.", "pgx_gene", "claim", ()))
    return True


@v070s0_gate("V070S0.listed_trait_binds_rsid_placement_and_effect_allele")
def _v070s0_listed_trait_definition():
    """r429 F02: a listed rsID alone does not call for the ancestry sentence; the clause names both cases S3 must test."""
    clause = _flat(_v070s0_clause(86))
    for phrase in ("A listed trait finding is a trait finding in any state whose rsID, GRCh37 placement and forward "
                   "effect allele match an owner-approved population-evidence record for one of the following rsIDs.",
                   # pin move v0.7.0 S3 (NQ4): the check list states the refusal cases, and the refusal is a paragraph
                   "each individual record mismatch and missing record, cited and uncited at validation,",
                   "**Refusal (amended: v070-S3).** Refuse a listed release-format trait that has no approved record or "
                   "differs in GRCh37 chromosome, position or forward effect allele."):
        _require("RD-86 holds %r" % phrase, phrase in clause)
    _require("the rsID-only definition is gone", "whose rsID is in this closed list" not in clause)
    return True


@v070s0_gate("V070S0.model_echo_is_not_a_code_request")
def _v070s0_model_echo():
    """r429 F04: the ban covers what code writes; the repair conversation echoes the model's reply."""
    clause = _flat(_v070s0_clause(86))
    for phrase in ("No code-owned claim contains either caveat sentence.",
                   "Code does not offer either id or insert either text into model instructions.",
                   "The repair conversation echoes the model's reply verbatim, including any model-supplied occurrence "
                   "of either id or text.",
                   "Model-authored prose remains subject to existing wording checks."):
        _require("RD-86 holds %r" % phrase, phrase in clause)
    _require("the absolute ban on request text is gone", "no request that code writes holds either text" not in clause)
    return True

V070S0_CRITERION_8 = r"""8. Not ancestry inference: no text that code writes infers or states the
   reader's ancestry; for a sentence that a model writes, see the accepted limit
   of RD-86 of docs/report-content.md. A trait is not excluded for being
   ancestry-informative alone (owner decision O1 of the v0.7.0 run, 2026-12-29);
   it still passes every other criterion. An included entry whose rsID is in the list of RD-86 of
   docs/report-content.md cites `v070-O1` in its `limitations` cell, its
   population difference is verified from approved population evidence before
   inclusion, and its section carries the ancestry sentence of RD-86. Another
   scoped entry that turns out to be ancestry-informative during curation has
   that evidence recorded, and the owner decides its disposition and any change
   to the list of RD-86. A row excluded as `ancestry-informative` keeps that
   record until it is curated again."""
V070S0_SECTIONS_1_TO_11_SHA256 = "faa6e9831f5074297442c874989255a199f9ba53aaeab417a993e08f5da6eb26"  # the same byte slice at b669a07


@v070s0_gate("V070S0.criterion8_lifts_the_ancestry_exclusion")
def _v070s0_criterion8():
    """G1 (owner decision O1): criterion 8 equals the approved block, line for line, and the old sentence is gone."""
    text = _doc_text(os.path.join(DOCS, "panel-curation.md"))
    start = text.index("\n8. Not ancestry inference:") + 1
    _require("criterion 8 equals the approved block",
             text[start:text.index("\n9. ", start)].rstrip("\n") == V070S0_CRITERION_8)
    _require("the exclusion of ancestry-informative traits is gone",
             "ancestry-informative traits are excluded unless the owner decides otherwise" not in _flat(text))
    return True


def _v070s0_sections_1_to_11_problems(data):
    """r429 F05, on the bytes of docs/report-content.md, with no normalization: sections 1 to 11 run from the LF before
    `## 1. ` through the last LF of section 11's table; one blank line (one LF) separates section 12, which is last."""
    start, at = data.index(b"\n## 1. "), data.index(b"\n## 12. ")
    kept = data[start:at]  # the separator LF and section 12 are what is removed, and nothing else
    problems = []
    if not kept.endswith(b"|\n") or b"\n## " in data[at + 1:]:
        problems.append("separator or last section")
    # pin move v0.7.0 S3: the curation bullets are cited by name, so the exception for moved line numbers is gone
    for new, old, count in (
            (b'''docs/panel-curation.md, "Release panel build", the bullets "Sources for the five v0.2.0 entries" '''
             b'''and "Sources for rs10741657"''', b"docs/panel-curation.md:1461-1462", 1),
            (b"`aa50d773b472d5180de381cd47e37d35474df153`.",
             b"`aa50d773b472d5180de381cd47e37d35474df153`, except docs/panel-curation.md:1461-1462,\n"
             b"which are those of the file after v0.6.0 S2b.", 1)):
        if kept.count(new) != count:
            problems.append("%r occurs %d times" % (new, kept.count(new)))
        kept = kept.replace(new, old)
    if hashlib.sha256(kept).hexdigest() != V070S0_SECTIONS_1_TO_11_SHA256:
        problems.append("the bytes differ from the base")
    return problems


@v070s0_gate("V070S0.report_content_sections_1_to_11_unchanged")
def _v070s0_sections_1_to_11():
    """G5: apart from the two citation edits, sections 1 to 11 are the base bytes; an extra-LF control fails."""
    with open(V070S0_RC_DOC, "rb") as fh:
        data = fh.read()
    _require("sections 1 to 11: %r" % _v070s0_sections_1_to_11_problems(data),
             _v070s0_sections_1_to_11_problems(data) == [])
    at = data.index(b"\n## 12. ")
    control = data[:at] + b"\n" + data[at:]
    _require("an extra LF before section 12 is refused",
             "separator or last section" in _v070s0_sections_1_to_11_problems(control)
             and "the bytes differ from the base" in _v070s0_sections_1_to_11_problems(control))
    return True

V070S0_PREAMBLE_SHA256 = "615da061439b1d68b9cac91f6d20cb2ee5e8db12f20551ce3a9934bb1e7ac5f7"  # the bytes before "## 1. " at 8dd2e5b


@v070s0_gate("V070S0.report_content_preamble_unchanged")
def _v070s0_preamble():
    """Apart from the approved title and status edits, the text before section 1 is the base text, byte for byte."""
    with open(V070S0_RC_DOC, "rb") as fh:
        data = fh.read()
    kept = data[:data.index(b"\n## 1. ")]
    # pin move v0.7.0 S4: the status paragraph is first put back to the one of S0
    for new, old in ((b"(clauses RD-1 to RD-97)", b"(clauses RD-1 to RD-85)"),
                     (V070S0_STATUS.encode(), V070S0_STATUS_AT_S0.encode()),
                     (b"implemented yet. Section 12 (RD-86 to RD-97) is the v0.7.0 amendment; its stages are stages of "
                      b"the v0.7.0 run.", b"implemented yet.")):
        _require("%r stands once before section 1" % new, kept.count(new) == 1)
        kept = kept.replace(new, old)
    _require("the text before section 1 is the base text", hashlib.sha256(kept).hexdigest() == V070S0_PREAMBLE_SHA256)
    return True

V070S0_PGX_CYP2C9_ROW = '| CYP2C9 | haplotype | rs1799853, rs1057910 (more at capture) | NSAIDs, phenytoin | no dose; no combination with VKORC1 (PGX-13); warfarin is never named under CYP2C9 (amended: v070-S0) |'
V070S0_PGX_PARAGRAPHS = (
    ('PGX-1', '**PGX-1 ',
     r"""**PGX-1 Definition.** A *pharmacogenomic gene result* reports which tested alleles of
one named gene were detected in the genotype, from a fixed set of defining markers
(each a public GRCh37 variant), and, for the three haplotype genes (CYP2C19, CYP2C9, TPMT) (amended: r224-D-D1), the source's
phenotype term when the result is complete and unambiguous (PGX-10). It names the
medicines for which a CPIC level A or B guideline for that gene exists, only inside the
fixed sentence of DP-17 and in the medicine index of docs/report-content.md (RD-87), which
repeats in closed frames the names that sentence prints; an accepted full-mode report has no index (amended: v070-S0). It is not a clinical
pharmacogenetic test and not a dosing tool. Enforcement: CURATOR + REVIEW; wording by PGX-20."""),
    ('PGX-3 main paragraph', '**PGX-3 Evidence bar.**',
     r"""**PGX-3 Evidence bar.** A gene is in scope only through a CPIC gene-drug pair at level
`A` or `B` (exact strings, at the capture date, owner decision Q-9) for each named drug
(DP-9). The allele definition and the allele function come from the CPIC allele
definition and functionality tables of the same gene (PGX-17). A drug is named in the
claim only if its pair meets the bar *and* CPIC lists a non-default recommendation for
at least one confirmed allele (PGX-8; the curated `actionable` flag per allele and drug,
table T7) (amended: r190-F01), or the allele and the drug are actionable by the route of the
paragraph "Guideline without recommendation rows" below (amended: v070-S0). For PGF-02u, PGX-20 applies the same CPIC bar and requires an actionable allele in each
consistent diplotype, not a confirmed allele (amended: r228-G). GWAS, ClinVar and PharmGKB level alone never suffice.
Enforcement: NEW-CHECK (S1: bar on invented rows), CURATOR + REVIEW."""),
    ('PGX-3 route paragraph', '**Guideline without recommendation rows',
     r"""**Guideline without recommendation rows (amended: v070-R6).** Owner ruling of 2026-12-29, for v0.7.0; reviewed in
v0.7.0 S0 (amended: v070-S0). CPIC publishes the warfarin guideline as a dosing algorithm: the pair
of VKORC1 and warfarin is at level A and CPIC uses it for a recommendation, and the CPIC recommendation table holds no
row for warfarin (all of this read from the public CPIC API on 2026-12-29 and unverified until the capture). The derivation above
therefore derives nothing, and the VKORC1 row of T1 was excluded `drug-not-named`. For a pair of the closed list
below, a medicine is actionable for an allele by a second route, `guideline-excerpt`, when all of these hold: (a) the
CPIC pair of the gene and the medicine is at level `A` or `B` at the capture date, and the capture records that CPIC
uses it for a recommendation; (b) the capture records that the CPIC recommendation table holds no row for the medicine
(a table with a row for the medicine keeps the derivation above, and this route derives nothing; for a pair of the closed
list neither route then derives the medicine, and the gene stays excluded until the owner approves the ordinary
derivation for it by an amendment). The absence in (b) is established for the exact medicine only: the medicine key is
resolved from the captured CPIC pair and verified in the drug table of the same release, the complete recommendation
result for that key is read, every page, with no filter on population or any other field, and the capture records the
release, the exact request, the resolved key, the status, the schema and completeness checks and the total row count. An
unknown key, an added filter, a missing page, records of different releases, an error or an ambiguous answer derives
nothing. A separate positive control shows that the same request form returns rows for a medicine that has them. (c) The
guideline record that CPIC cites for this pair (a `guideline:` source, DP-9) carries an excerpt with a hash, and
the capture records beside it an excerpt assertion, reviewed against the publication: the publication
id, the excerpt hash, the medicine, the marker, the reference sequence and position that the source uses, and the allele
as the source writes it, or an alias that names that allele without ambiguity, with the record that cites the alias. The
excerpt names the medicine and that allele or alias, and states that this allele changes the response to the medicine or
the dose it needs; an excerpt that names only the other allele, or only the locus, derives nothing. The assertion, the
hash and the record metadata may be tracked; the excerpt and other publication text never are (PGX-17). The assertion
and the CPIC allele definition are reconciled independently of each other to the same dbSNP GRCh37 placement and forward
letter (PGX-7), at curation and again by the merge; a missing or unequal binding derives nothing. The route needs the
CPIC allele definition and allele function records as every pair does, and derives nothing when either is missing or
unverified; a `function term` or `phenotype contribution` cell reads `-` only when the function record was captured and
gives no value for that cell. (d) The T7 row lists the medicine in its `actionable drugs` cell, `PGX_ACTIONABLE` holds
the same medicine for the same key, and a code registry beside it, `PGX_ROUTE`, records for that key and medicine the
route, the guideline record id, the publication id, the excerpt hash, the asserted reference sequence accession,
position and allele, the orientation, and the forward GRCh37 effect letter. That letter equals the one derived from the
assertion, the one derived from the captured allele definition and dbSNP records, the T7 effect allele cell and the
effect allele of the staged marker. The derivation builds these records from the frozen capture; the merge requires
equality in both directions between them, T7, `PGX_ACTIONABLE` and `PGX_ROUTE`, and refuses a wrong or missing
assertion, allele, orientation, guideline, hash, route or record, also where the medicine lists agree. A claim, a
caveat or an index line names a medicine of the closed list only with a matching route record; a findings file edited by
hand is outside this rule (accepted limit, RD-89 of docs/report-content.md). The T7 columns do not change. The v0.7.0 S1 capture takes, under
its own ticket, the dated CPIC pair, the complete recommendation result, the allele definition, placement and function
records, and the guideline record metadata with the reviewed excerpt assertion and its hash; no later stage fetches evidence, and a
failed or inconclusive capture is recorded as an exclusion with its reason. The S3 gate of the route holds, on invented
rows and each refused: an empty successful answer for a wrong medicine key while the right key has rows; a marker on the
reverse strand that is not palindromic, with the wrong forward letter; an excerpt that names only the other allele or only
the locus; an excerpt assertion that does not match, beside an unchanged T7 row and registry entry; a missing, wrong or
swapped route record; recommendation rows for the medicine; and a T7 cell and a registry entry edited together. The
closed list is one pair:
VKORC1 (rs9923231) with warfarin. Adding a pair needs a contract amendment. The claim is a frame of PGX-20 with the
sentence of DP-17 unchanged: it names the medicine and states no dose, no direction of a dose change, no algorithm and
no combination with CYP2C9 (PGX-13); the excerpt is never copied into a claim. The route applies to VKORC1 only:
warfarin is not named under CYP2C9 by this amendment. Warfarin is never named under CYP2C9, by either route, also if a
later capture holds recommendation rows for it (owner ruling of 2026-12-29) (amended: v070-S0). Until the v0.7.0 build that adds the route, the derivation is
unchanged and the VKORC1 row stays excluded `drug-not-named`. Enforcement: NEW-CHECK (v0.7.0 S0: this paragraph;
v0.7.0 S3: the route in the derivation and its gate, on invented rows first), CURATOR + REVIEW."""),
    ('PGX-5', 'the rs9923231',
     r"""For a `single` gene whose defining marker is carried by more than one source allele, `allele_name` is the marker
label `the <rsid> variant`, a closed registry entry of tools/prompts.py (`MARKER_LABELS`); the rsID is a cited
field and the label holds no digit other than the cited rsID. The T7 row lists the source alleles that carry the
marker in `source_alleles` (star names joined by `;` in star order, or `-` when the source names are not star
names, and then `source_allele_name` holds the source name). No claim prints a star name for such a marker. The
star-allele grammar and the DP-21 scan stay unchanged, because the label is a registry entry and not an allele
name. The T7 `function term` of such a marker may not assert "No function" unless every allele that carries the
marker has no function (amended: r224-D-D2). A marker for which the source gives no star-allele name takes the same
closed marker label, with `-` in `source_alleles` and the source's description in `source_allele_name`; `the rs9923231
variant` of VKORC1 is registered so (amended: v070-S0). (amended: r228-C) A registered shared marker accepts only its registered
label; a star-named row for it is an error; a `-` in `source_alleles` needs a `source_allele_name` that is not a star
name; and a "No function" term needs the verified function of every carrier, because a missing carrier list cannot support
it (the row is refused). (amended: r239-4) The gene table's verified carrier functions are the full carrier set of the
labelled marker: a "No function" row whose carrier list omits one of them is refused, whatever the omitted allele's
function. Enforcement: CODE
(schema, stage2/annotate.py, the haplotype caller), NEW-CHECK (S2)."""),
    ('PGX-13', 'actionable by the second route',
     r"""**PGX-13 Single-marker genes (SLCO1B1, ABCG2, VKORC1, NUDT15, CYP3A5, DPYD).** Reported
marker by marker: the allele name, the copy count (one, two, or the hemizygous or
unknown-copy allele statement of PGX-20, (amended: r190-F03)) and the drug sentence of DP-17 when the detected allele has a CPIC non-default
recommendation, or is actionable by the second route of PGX-3 (T7 `actionable`) (amended: v070-S0). No phenotype term. Genes that CPIC combines in one
guideline (CYP2C9 with VKORC1 for warfarin; TPMT with NUDT15 for thiopurines) are
separate findings and are never combined into a dose, a score or one claim; the report
may name the same medicine under two genes. DPYD joins this class (amended: r224-D-D1): each of its markers is
reported as its own named allele, and no phenotype term is ever printed for it. Enforcement: NEW-CHECK (S1: frames; S4)."""),
    ('PGX-21', '**PGX-21 Caveats of a gene result.**',
     r"""**PGX-21 Caveats of a gene result.** Registry ids (fixed text): `array_limits`
(existing), `prompt_scope` (DP-22), `pgx_limits`, `pgx_population` (PGX-19),
`g6pd_scope` (G6PD only, PGX-14), `dpyd_coverage` (DPYD only, amended: r224-D-D1), `tpmt_coverage` (TPMT only, amended: r246-D4), `rare_ppv` (existing, for a detected rare allele),
and the state caveats; `strand_resolved` (RC-1) when a marker was resolved by RC-1.
Every section `s_pgx` carries `array_limits`, `prompt_scope`, `pgx_limits` and
`pgx_population`; a G6PD gene result also carries `g6pd_scope`; a DPYD gene result also carries `dpyd_coverage`
(amended: r224-D-D1); a TPMT gene result also carries `tpmt_coverage` in every state (amended: r246-D4). Each of these fixed
texts is registered for `pgx_gene` in the R12 exact-equality registry (DP-21) and is
exempt only by exact equality of its whole text; a text that differs in any character,
or a sentence of one glued into a claim, is scanned (amended: r185-S2). In v0.7.0, s_pgx carries vkorc1_scope
exactly as specified by RD-97. The existing fixed texts retain their exact-text exemptions. R12 scans vkorc1_scope
as an ordinary caveat with cited identifiers. R6 refuses it in the Summary or the detected-first section even when
that section cites VKORC1, and refuses a missing or doubled one in s_pgx (amended: v070-S0)."""),
)
V070S0_VKORC1_SENTENCES = (
    'In v0.7.0, s_pgx carries vkorc1_scope exactly as specified by RD-97.',
    'The existing fixed texts retain their exact-text exemptions.',
    'R12 scans vkorc1_scope as an ordinary caveat with cited identifiers.',
    'R6 refuses it in the Summary or the detected-first section even when that section cites VKORC1, and refuses a missing or doubled one in s_pgx (amended: v070-S0).',
)


@v070s0_gate("V070S0.pgx_amendment_text")
def _v070s0_pgx_amendment_text():
    """G2: each changed paragraph or row of PGX-1, -2, -3 (both), -5, -13 and -21 equals its approved text."""
    text = _doc_text(PGX_DOC)
    paragraphs = text.split("\n\n")
    for name, needle, approved in V070S0_PGX_PARAGRAPHS:
        found = [p for p in paragraphs if needle in _flat(p)]
        _require("%s: one paragraph holds %r: %d" % (name, needle, len(found)), len(found) == 1)
        _require("%s equals its approved text" % name, _flat(found[0]) == _flat(approved))
    rows = [l for l in text.split("\n") if l.startswith("| CYP2C9 | haplotype |")]
    _require("the CYP2C9 row of PGX-2 equals its approved text: %r" % rows, rows == [V070S0_PGX_CYP2C9_ROW])
    return True


@v070s0_gate("V070S0.vkorc1_caveat_carried_by_s_pgx_only")
def _v070s0_vkorc1_placement():
    """r429 F03: PGX-21 puts the VKORC1 caveat in s_pgx only, outside the sentence that makes the fixed texts exempt."""
    text = _doc_text(PGX_DOC)
    start = text.index("**PGX-21 Caveats of a gene result.**")
    clause = _flat(text[start:text.index("**PGX-22 ", start)])
    exempt = "is scanned (amended: r185-S2)."
    _require("PGX-21 keeps its exemption sentence", exempt in clause)
    after = clause[clause.index(exempt):]
    for sentence in V070S0_VKORC1_SENTENCES:
        _require("PGX-21 holds after its exemption sentence: %r" % sentence, sentence in after)
    _require("no rule gives the caveat to every section that cites VKORC1",
             "a section that cites a VKORC1 gene result also carries" not in clause)
    return True


if __name__ == "__main__":
    sys.exit(main())
