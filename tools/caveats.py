# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 ctkolb
"""Single source of truth for caveat text.

The narrator selects caveat IDs; the renderer expands them here, so caveat
wording is never authored by the model.
"""

# RD-30: the caveat of a section that holds a frequency claim. It is never offered to a model and never stands in
# s_discussion_prompts or s_pgx.
FREQUENCY_SCOPE_TEXT = ("A frequency range describes groups of people in a public database, not the reader. Groups with "
                        "few recorded copies are left out, and not every detected result has a range. This report does "
                        "not infer ancestry, and it does not say which group applies.")
CONTENT_CAVEAT_IDS = ("frequency_scope",)

CAVEAT_REGISTRY = {
    "array_limits": "Array-based genotyping covers a small fraction of the genome (~0.02%), is chip-dependent, and is not diagnostic grade.",
    "not_covered": "This marker was not measured by the array; no genotype or confidence applies.",
    "no_call": "This position is on the array but genotyping did not return a call.",
    "not_assayable": "This locus cannot be assessed from SNP-array data.",
    "uninterpretable": "This position was measured, but the reported alleles do not match the known reference or alternate allele, so the genotype cannot be interpreted.",
    "strand_ambiguous": "Palindromic site: allele orientation cannot be resolved from array data alone.",
    "strand_resolved": ("This marker is a palindromic base pair. Its orientation was set from public frequency "
                        "and reference data, not from the array."),
    "rare_ppv": "Rare array calls can be inaccurate; a rare result should be confirmed by a clinical-grade test.",
    # DP-22 and PGX-21: the fixed caveats of a pgx_gene result (exempt from R12 only by exact equality).
    "prompt_scope": ("This is a question to bring to a doctor or pharmacist. It is not advice, a diagnosis or an "
                     "instruction, and it does not say whether the test or medicine applies to you."),
    "pgx_limits": ("This result covers only the tested markers. It is not a clinical pharmacogenetic test, it cannot "
                   "show which chromosome each marker is on, and gene copy-number changes are not assessed. A rare "
                   "result should be confirmed by a clinical-grade test."),
    "pgx_population": ("The tested alleles do not include every allele that matters in every population. A result "
                       "showing none of the tested alleles does not describe alleles that are more common in other "
                       "populations, and this report does not infer your ancestry."),
    "g6pd_scope": "G6PD deficiency has many causes, and this array tests only some of them.",
    # r224 D-D1, PGX-21: the coverage fact of the DPYD detection-only result (two of 21 no-function alleles; HapB3).
    "dpyd_coverage": ("This result covers two of the twenty-one DPYD alleles that CPIC lists as having no function. "
                      "The common decreased-function haplotype HapB3 is not tested."),
    # r246 D-4, PGX-21, EQ-14: TPMT never reads its marker rs1800462 (its orientation on this array cannot be
    # established, PGX-7), so every TPMT gene result says so. This is the one place the text is written.
    "tpmt_coverage": ("This result does not read the TPMT rs1800462 marker, because its orientation on this array "
                      "cannot be established from public records. The TPMT *2 allele is therefore not assessed."),
    "frequency_scope": FREQUENCY_SCOPE_TEXT,
    # D-F02 (v0.7.0 S3): a detected copy of an approved carrier with no held frequency (tools/content.py).
    "array_confirm": "Array calls can be inaccurate; this result should be confirmed by a clinical-grade test.",
    # RD-86 and RD-97 (v0.7.0 S3): placed by code from what a section cites (tools/content.py).
    "ancestry_frequency": ("For at least one trait in this section, how common the effect allele is differs between "
                           "populations. This report does not infer your ancestry."),
    "vkorc1_scope": ("VKORC1 has one defining marker in this report. Other genes and other factors can also matter for "
                     "the response to medicines, and this report does not combine them with the VKORC1 result."),
}

# The ids registered for the two new result types only (DP-22, PGX-21). They are never offered to a model: the
# full-mode payload lists the other ids, as before the new types (r218 B-2).
NEW_TYPE_CAVEAT_IDS = ("prompt_scope", "pgx_limits", "pgx_population", "g6pd_scope", "dpyd_coverage", "tpmt_coverage")

# D-F02, RD-86, RD-97: the ids that code places by rule. They are never offered to a model: the full-mode payload omits
# the id and the text, and code adds the id to each section that cites a finding that needs it.
PLACED_CAVEAT_IDS = ("array_confirm", "ancestry_frequency", "vkorc1_scope")

# PGX-21 (r259 F-06): the gene-specific caveats and the gene each belongs to. The validator accepts one in a section only
# when the section cites a gene result of that gene. A new gene-specific caveat is added here; the annotator
# (stage2/annotate.py) attaches it, and tests/test_contracts.py R259.f06 checks the two agree.
GENE_CAVEATS = {"g6pd_scope": "G6PD", "dpyd_coverage": "DPYD", "tpmt_coverage": "TPMT"}

# DP-23: report notices (exempt from R12 only by exact equality of the whole text, EQ-08). A notice is not a caveat id:
# it is never selected for a section and never offered to a model. `prompt_notice` is the last Limitations line, rendered
# only when the document holds a finding of a new type, so a report without one is byte-identical to before.
REPORT_NOTICES = {
    "prompt_notice": ("Discussion prompts name a question and a source; they do not describe your own result, need "
                      "or risk."),
}
# The result types whose presence renders `prompt_notice` (DP-3, DP-23).
NOTICE_RESULT_TYPES = ("discussion_prompt", "pgx_gene")


def limitations_for(findings):
    """The Limitations lines of a template release report: LIMITATIONS, then `prompt_notice` when a new type is present."""
    lines = list(LIMITATIONS)
    if any(f.get("result_type") in NOTICE_RESULT_TYPES for f in findings.get("findings", ())):
        lines.append(REPORT_NOTICES["prompt_notice"])
    return lines


# finding.state -> required caveat id
STATE_CAVEAT = {
    "not_covered": "not_covered",
    "covered_nocall": "no_call",
    "covered_uninterpretable": "uninterpretable",
    "not_assayable": "not_assayable",
}

STANDING_NOTICE = (
    "This report was synthesized from a raw DNA file by an external language "
    "model from structured findings produced locally. It is a research and "
    "curiosity tool, not medical advice or a diagnostic test."
)

# Used instead of STANDING_NOTICE when the report text was written entirely by
# fixed templates (report IR generated_by == "template").
TEMPLATE_NOTICE = (
    "This report was generated by fixed templates on this machine from structured "
    "findings; no language model was used to write it. It is a research and "
    "curiosity tool, not medical advice or a diagnostic test."
)

# What each evidence tier rests on; keys are the tier words used in claim text.
TIER_DEFINITIONS = {
    "established": "ClinVar lists the record with three or four review stars (an expert panel or a practice guideline).",
    "replicated": (
        "ClinVar lists the record with two review stars (multiple submitters, no conflicts), or two or "
        "more matching GWAS Catalog studies. This does not by itself mean "
        "independent replication studies."
    ),
    "single study": "ClinVar lists the record with one review star, or one matching GWAS Catalog study.",
    "conflicting": "ClinVar lists conflicting classifications for the record.",
    "unknown": "No evidence tier could be derived for this marker.",
}

# Fixed reader-facing limitations, rendered for template-generated release reports.
LIMITATIONS = [
    "The array covers about 0.02% of the genome.",
    "Genotypes are reported on the forward-strand against build GRCh37.",
    "The release uses a small public panel; the Summary counts its markers by kind.",
    "This report is not medical advice, and no result is a diagnosis.",
    "A rare array call should be confirmed by a clinical-grade test.",
    "Only template-only narration is verified in this release.",
    "No marker's presence on the array was verified, because no public array manifest is available.",
    "Whether the panel covers enough is the owner's aggregate judgment.",
]
