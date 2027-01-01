# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 ctkolb
"""Code-owned registries of the discussion-prompt and pharmacogenomics contracts.

Single source of truth, as tools/caveats.py is for caveats (docs/discussion-prompts.md
DP-18, owner decision Q-16). The registries are Python, not a data file, so the
guard's tracked-path allowlist is unchanged (the AL-019 precedent).

This is the S2 foundation skeleton: the closed prompt-kind vocabulary (DP-2), the
closed gene registry with each gene's class (docs/pharmacogenomics.md PGX-2), the
identifier grammars of DP-21 step 3, and the phrase registries (topics, guidelines,
CPIC pairs, drugs), which stay empty until the S3 curation fills them. Every
registry phrase is digit-free and free of the DP-21 patterns (a test scans them).
The narrator never authors or selects this text, and the model-facing prompt never
contains it (DP-25).
"""
import json
import os
import re
import unicodedata

import content
from caveats import STATE_CAVEAT

# DP-2: the three prompt kinds and the result type each belongs to. A fourth kind
# needs a new owner decision.
PROMPT_KINDS = {"test": "discussion_prompt", "drug": "pgx_gene", "deeper": "discussion_prompt"}

# DP-21 step 3: the grammars of the identifiers a new-type finding cites. The findings
# schema constrains the same fields to the same grammars (S2 requirement 3).
GENE_SYMBOL_RE = re.compile(r"[A-Z][A-Z0-9-]{0,19}")
RSID_RE = re.compile(r"rs[0-9]+")
STAR_ALLELE_RE = re.compile(r"\*[0-9]{1,3}[A-Z]?")

# PGX-5 (r224-D-D2): the closed marker labels. A `single` gene whose defining marker is carried by several source alleles
# names the marker, never one of the source star names: `the <rsid> variant`, with no digit but the cited rsID. A label is
# a registry entry, not an allele name, so the star-allele grammar and the DP-21 scan stay unchanged.
MARKER_LABEL_RE = re.compile(r"the rs[0-9]+ variant")
MARKER_LABELS = {
    ("SLCO1B1", "rs4149056"): "the rs4149056 variant",
    ("ABCG2", "rs2231142"): "the rs2231142 variant",
}

# The closed gene registry, by result type. pgx_gene: the in-scope genes of PGX-2 and
# their class (`haplotype` or `single`); G6PD is the conditional single-marker include
# of owner decision Q-7 (it needs RC-2). UGT1A1 (excluded), CYP2B6 (deferred), CYP2D6
# and the HLA tag markers (out) are not members. discussion_prompt: empty until the S3
# curation names a gene; adding one is a reviewed code change.
GENE_REGISTRY = {
    "pgx_gene": {
        "CYP2C19": "haplotype",
        "CYP2C9": "haplotype",
        "TPMT": "haplotype",
        "DPYD": "single",  # r224 D-D1: two independent markers, each its own named allele; never a phenotype
        "SLCO1B1": "single",
        "ABCG2": "single",
        "VKORC1": "single",
        "NUDT15": "single",
        "CYP3A5": "single",
        "G6PD": "single",
    },
    # S3 BUILD #10 (r233): the two genes of the staged fast-track discussion prompts (one marker each). The class word
    # is the registry's shape for every gene; a prompt gene has no phenotype caller, so `single` only names that.
    "discussion_prompt": {
        "LPA": "single",
        "SERPINA1": "single",
    },
}

# DP-18 phrase registries. Shapes:
#   TOPICS      topic id -> {"kind": a PROMPT_KINDS key, "phrase": str}
#   GUIDELINES  guideline id -> {"source_phrase", "body", "title", "year", "identifier", "excerpt_sha256", "record_sha256"}
#   CPIC_PAIRS  pair id -> {"gene": str, "drug": a DRUGS key, "level": "A" or "B"}
#   DRUGS       drug id -> {"display_name": str}
# S3 BUILD #9 (r231): one drug topic per included pharmacogenomics gene; the CPIC level A or B pairs with a
# guideline id and recommendation rows (table T6 of docs/panel-curation.md; pairs keyed with CYP2D6 or HLA-B are out
# of scope, owner ruling D2); their drugs by generic name (the capture's derived drug names). The entries they serve
# are staged in data/targets.release-pgx.json and reach a shipped panel only in S4 (owner ruling D1).
TOPICS = {
    "cpic-cyp2c19-medicines": {"kind": "drug", "phrase": "medicines with a CPIC guideline for this gene"},
    "cpic-cyp2c9-medicines": {"kind": "drug", "phrase": "medicines with a CPIC guideline for this gene"},
    "cpic-tpmt-medicines": {"kind": "drug", "phrase": "medicines with a CPIC guideline for this gene"},
    "cpic-dpyd-medicines": {"kind": "drug", "phrase": "medicines with a CPIC guideline for this gene"},
    "cpic-slco1b1-medicines": {"kind": "drug", "phrase": "medicines with a CPIC guideline for this gene"},
    "cpic-abcg2-medicines": {"kind": "drug", "phrase": "medicines with a CPIC guideline for this gene"},
    "cpic-nudt15-medicines": {"kind": "drug", "phrase": "medicines with a CPIC guideline for this gene"},
    # S3 BUILD #10 (r233): the two staged discussion prompts. The Lp(a) topic names the blood test only; the guideline
    # does not advise genetic testing for it, so no Lp(a) prompt text names one (DP-15).
    "lpa-blood-test": {"kind": "test", "phrase": "a one-time lipoprotein(a) blood test"},
    "serpina1-independent-test": {
        "kind": "deeper", "phrase": "a more detailed test that checks this gene result by an independent method"},
}
# S3 BUILD #10 (r233): the guideline records of the two staged prompts, from the frozen supplement-2 records (no
# guideline text is stored: body, title, year, typed identifier, and the hashes of the class excerpt and of the pack
# record file). The staged entries cite them as `guideline:<id>`; only the source phrase is shown to a reader.
# r240 item 2 (review finding Sol F4, DP-9, DP-12, DP-18): the prompt topic each registered guideline supports. A staged
# prompt may cite a guideline only when this map resolves the guideline to the prompt's own topic; being registered
# establishes neither the topic nor the kind (tools/build_panel.py check_prompt_entry).
GUIDELINE_TOPICS = {
    "lpa-acc-aha-2026": "lpa-blood-test",
    "serpina1-alpha1-foundation-2016": "serpina1-independent-test",
}
GUIDELINES = {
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
# r240 item 3 (review finding Sol F5, PGX-2, DP-18): the gene each drug topic belongs to. A staged PGx table cites the
# drug topic of its own gene only (tools/build_panel.py merge_staged_pgx).
DRUG_TOPIC_GENES = {
    "cpic-cyp2c19-medicines": "CYP2C19",
    "cpic-cyp2c9-medicines": "CYP2C9",
    "cpic-tpmt-medicines": "TPMT",
    "cpic-dpyd-medicines": "DPYD",
    "cpic-slco1b1-medicines": "SLCO1B1",
    "cpic-abcg2-medicines": "ABCG2",
    "cpic-nudt15-medicines": "NUDT15",
}
# PGX-3, PGX-22 (r239 item 2, review finding F1): the medicines CPIC's recommendation key for each T7 allele's result
# supports, derived at curation from the frozen capture by `actionable_derived` (stage2/haplotype.py, ruling D3) with the
# partner gene at `No Result`. A gene-level pair alone never makes a medicine actionable for an allele: the staged merge
# requires every T7 row's `actionable drugs` cell to equal its entry here, in order (tools/build_panel.py).
PGX_ACTIONABLE = {
    ("CYP2C19", "rs4244285", "*2"):
        ("citalopram", "clopidogrel", "dexlansoprazole", "escitalopram", "lansoprazole", "omeprazole", "pantoprazole",
         "sertraline"),
    ("CYP2C19", "rs4986893", "*3"):
        ("citalopram", "clopidogrel", "dexlansoprazole", "escitalopram", "lansoprazole", "omeprazole", "pantoprazole",
         "sertraline"),
    ("CYP2C19", "rs12248560", "*17"): ("citalopram", "escitalopram", "sertraline", "voriconazole"),
    ("CYP2C9", "rs1799853", "*2"): ("fluvastatin", "meloxicam"),
    ("CYP2C9", "rs1057910", "*3"):
        ("celecoxib", "flurbiprofen", "fluvastatin", "ibuprofen", "lornoxicam", "meloxicam", "piroxicam", "tenoxicam"),
    ("TPMT", "rs1800462", "*2"): ("azathioprine", "mercaptopurine", "thioguanine"),
    ("TPMT", "rs1800460", "*3A"): ("azathioprine", "mercaptopurine", "thioguanine"),
    ("TPMT", "rs1142345", "*3A"): ("azathioprine", "mercaptopurine", "thioguanine"),
    ("TPMT", "rs1800460", "*3B"): ("azathioprine", "mercaptopurine", "thioguanine"),
    ("TPMT", "rs1142345", "*3C"): ("azathioprine", "mercaptopurine", "thioguanine"),
    ("DPYD", "rs3918290", "*2A"): ("capecitabine", "fluorouracil"),
    ("DPYD", "rs55886062", "*13"): ("capecitabine", "fluorouracil"),
    ("SLCO1B1", "rs4149056", "the rs4149056 variant"):
        ("atorvastatin", "fluvastatin", "lovastatin", "pitavastatin", "pravastatin", "rosuvastatin", "simvastatin"),
    ("ABCG2", "rs2231142", "the rs2231142 variant"): ("rosuvastatin",),
    ("NUDT15", "rs116855232", "*3"): ("azathioprine", "mercaptopurine", "thioguanine"),
}
CPIC_PAIRS = {
    "cpic:cyp2c19-citalopram": {"gene": "CYP2C19", "drug": "citalopram", "level": "A"},
    "cpic:cyp2c19-clopidogrel": {"gene": "CYP2C19", "drug": "clopidogrel", "level": "A"},
    "cpic:cyp2c19-dexlansoprazole": {"gene": "CYP2C19", "drug": "dexlansoprazole", "level": "B"},
    "cpic:cyp2c19-escitalopram": {"gene": "CYP2C19", "drug": "escitalopram", "level": "A"},
    "cpic:cyp2c19-lansoprazole": {"gene": "CYP2C19", "drug": "lansoprazole", "level": "A"},
    "cpic:cyp2c19-omeprazole": {"gene": "CYP2C19", "drug": "omeprazole", "level": "A"},
    "cpic:cyp2c19-pantoprazole": {"gene": "CYP2C19", "drug": "pantoprazole", "level": "A"},
    "cpic:cyp2c19-sertraline": {"gene": "CYP2C19", "drug": "sertraline", "level": "A"},
    "cpic:cyp2c19-voriconazole": {"gene": "CYP2C19", "drug": "voriconazole", "level": "A"},
    "cpic:cyp2c9-celecoxib": {"gene": "CYP2C9", "drug": "celecoxib", "level": "A"},
    "cpic:cyp2c9-flurbiprofen": {"gene": "CYP2C9", "drug": "flurbiprofen", "level": "A"},
    "cpic:cyp2c9-fluvastatin": {"gene": "CYP2C9", "drug": "fluvastatin", "level": "A"},
    "cpic:cyp2c9-ibuprofen": {"gene": "CYP2C9", "drug": "ibuprofen", "level": "A"},
    "cpic:cyp2c9-lornoxicam": {"gene": "CYP2C9", "drug": "lornoxicam", "level": "A"},
    "cpic:cyp2c9-meloxicam": {"gene": "CYP2C9", "drug": "meloxicam", "level": "A"},
    "cpic:cyp2c9-piroxicam": {"gene": "CYP2C9", "drug": "piroxicam", "level": "A"},
    "cpic:cyp2c9-tenoxicam": {"gene": "CYP2C9", "drug": "tenoxicam", "level": "A"},
    "cpic:tpmt-azathioprine": {"gene": "TPMT", "drug": "azathioprine", "level": "A"},
    "cpic:tpmt-mercaptopurine": {"gene": "TPMT", "drug": "mercaptopurine", "level": "A"},
    "cpic:tpmt-thioguanine": {"gene": "TPMT", "drug": "thioguanine", "level": "A"},
    "cpic:dpyd-capecitabine": {"gene": "DPYD", "drug": "capecitabine", "level": "A"},
    "cpic:dpyd-fluorouracil": {"gene": "DPYD", "drug": "fluorouracil", "level": "A"},
    "cpic:slco1b1-atorvastatin": {"gene": "SLCO1B1", "drug": "atorvastatin", "level": "A"},
    "cpic:slco1b1-fluvastatin": {"gene": "SLCO1B1", "drug": "fluvastatin", "level": "A"},
    "cpic:slco1b1-lovastatin": {"gene": "SLCO1B1", "drug": "lovastatin", "level": "A"},
    "cpic:slco1b1-pitavastatin": {"gene": "SLCO1B1", "drug": "pitavastatin", "level": "A"},
    "cpic:slco1b1-pravastatin": {"gene": "SLCO1B1", "drug": "pravastatin", "level": "A"},
    "cpic:slco1b1-rosuvastatin": {"gene": "SLCO1B1", "drug": "rosuvastatin", "level": "A"},
    "cpic:slco1b1-simvastatin": {"gene": "SLCO1B1", "drug": "simvastatin", "level": "A"},
    "cpic:abcg2-rosuvastatin": {"gene": "ABCG2", "drug": "rosuvastatin", "level": "A"},
    "cpic:nudt15-azathioprine": {"gene": "NUDT15", "drug": "azathioprine", "level": "A"},
    "cpic:nudt15-mercaptopurine": {"gene": "NUDT15", "drug": "mercaptopurine", "level": "A"},
    "cpic:nudt15-thioguanine": {"gene": "NUDT15", "drug": "thioguanine", "level": "A"},
}
DRUGS = {
    "atorvastatin": {"display_name": "atorvastatin"},
    "azathioprine": {"display_name": "azathioprine"},
    "capecitabine": {"display_name": "capecitabine"},
    "celecoxib": {"display_name": "celecoxib"},
    "citalopram": {"display_name": "citalopram"},
    "clopidogrel": {"display_name": "clopidogrel"},
    "dexlansoprazole": {"display_name": "dexlansoprazole"},
    "escitalopram": {"display_name": "escitalopram"},
    "fluorouracil": {"display_name": "fluorouracil"},
    "flurbiprofen": {"display_name": "flurbiprofen"},
    "fluvastatin": {"display_name": "fluvastatin"},
    "ibuprofen": {"display_name": "ibuprofen"},
    "lansoprazole": {"display_name": "lansoprazole"},
    "lornoxicam": {"display_name": "lornoxicam"},
    "lovastatin": {"display_name": "lovastatin"},
    "meloxicam": {"display_name": "meloxicam"},
    "mercaptopurine": {"display_name": "mercaptopurine"},
    "omeprazole": {"display_name": "omeprazole"},
    "pantoprazole": {"display_name": "pantoprazole"},
    "piroxicam": {"display_name": "piroxicam"},
    "pitavastatin": {"display_name": "pitavastatin"},
    "pravastatin": {"display_name": "pravastatin"},
    "rosuvastatin": {"display_name": "rosuvastatin"},
    "sertraline": {"display_name": "sertraline"},
    "simvastatin": {"display_name": "simvastatin"},
    "tenoxicam": {"display_name": "tenoxicam"},
    "thioguanine": {"display_name": "thioguanine"},
    "voriconazole": {"display_name": "voriconazole"},
}

# PGX-10: the closed vocabulary of source phenotype terms (the pgx-phenotype-terms block of
# docs/pharmacogenomics.md, starting points until the S3 capture replaces them by an owner decision). The
# haplotype caller prints no other term.
PHENOTYPE_TERMS = (
    "poor metabolizer",
    "intermediate metabolizer",
    "possible intermediate metabolizer",
    "rapid metabolizer",
    "ultrarapid metabolizer",
)

DIGIT_RE = re.compile(r"[0-9]")


def identifier_ok(kind, value):
    """True when `value` matches the DP-21 step 3 grammar of its kind."""
    pattern = {"rsid": RSID_RE, "gene": GENE_SYMBOL_RE, "star": STAR_ALLELE_RE}[kind]
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def gene_in_registry(gene, result_type, registry=None):
    """S2 requirement 4 (AL-056): a cited gene of a new-type finding must match the
    gene-symbol grammar *and* be a member of the closed gene registry of its type."""
    registry = GENE_REGISTRY if registry is None else registry
    return identifier_ok("gene", gene) and gene in registry.get(result_type, {})


def registry_phrases():
    """Every reader-facing phrase of the registries, as (registry, id, phrase)."""
    out = []
    for key, row in TOPICS.items():
        out.append(("topic", key, row["phrase"]))
    for key, row in GUIDELINES.items():
        out.append(("guideline", key, row["source_phrase"]))
    for key, row in DRUGS.items():
        out.append(("drug", key, row["display_name"]))
    return out


def phrase_problems(phrase, patterns):
    """DP-18/IV-8: a registry phrase is digit-free and matches none of `patterns`
    (the DP-21 list, compiled case-insensitive). Returns the problems found.

    The scan runs on the reader-text normal form of DP-21 step 0 (Unicode NFKC, then
    whitespace collapsed to single spaces), so a superscript digit or a full-width
    forbidden word is caught as the reader would see it."""
    phrase = " ".join(unicodedata.normalize("NFKC", phrase).split())
    problems = []
    if DIGIT_RE.search(phrase):
        problems.append("digit")
    problems += ["pattern %s" % p.pattern for p in patterns if p.search(phrase)]
    return problems


NUMBER_WORDS = ["zero", "one", "two", "three", "four", "five", "six", "seven",
                "eight", "nine", "ten", "eleven", "twelve", "thirteen", "fourteen",
                "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"]
TENS_WORDS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy",
              "eighty", "ninety"]


def words(n):
    """Spell a non-negative integer in English (no digits appear in claim text)."""
    if n < 20:
        return NUMBER_WORDS[n]
    if n < 100:
        tens, ones = divmod(n, 10)
        return TENS_WORDS[tens] + (f"-{NUMBER_WORDS[ones]}" if ones else "")
    if n < 1000:
        hundreds, rest = divmod(n, 100)
        return NUMBER_WORDS[hundreds] + " hundred" + (f" {words(rest)}" if rest else "")
    thousands, rest = divmod(n, 1000)
    return words(thousands) + " thousand" + (f" {words(rest)}" if rest else "")


# DP-17, PGX-20: the closed medicine sentence of the gene frames PGF-01 and PGF-02 (`<drugs>` is `drugs_phrase`).
PGX_DRUG_SENTENCE = "Mention this result to your doctor or pharmacist before starting {drugs}."


def drugs_phrase(drugs, who="a PGX-20 frame"):
    """The `<drugs>` phrase of a gene frame (DP-16, DP-17, PGX-16): registry display names, at most four, joined by ", "
    with " or " before the last ("A or B", "A, B or C": no serial comma, the medicines are alternatives, r260 F-01);
    when more qualify the first four are joined by ", " and followed by the fixed registry clause "and other medicines
    linked to this gene", whose "and" is the registry phrase's own. `drugs` is already ordered by CPIC level, then
    name. An unregistered medicine is refused, never printed."""
    if any(drug not in DRUGS for drug in drugs):
        raise ValueError("%s contains an unregistered medicine" % who)
    names = [DRUGS[d]["display_name"] for d in drugs[:4]]
    phrase = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " or " + names[-1]
    if len(drugs) > 4:
        phrase = ", ".join(names) + " and other medicines linked to this gene"
    return phrase


def confirmed_drugs(gene, alleles):
    """PGX-3, PGX-16, PGX-20 (r246 item 1): the registry medicines a frame may name for the confirmed alleles of one gene
    result: a medicine whose T7 row marks it actionable for a confirmed allele (PGX_ACTIONABLE, keyed by gene, marker and
    allele name; the allele name of a labelled marker is its label) and whose CPIC level A or B pair of this gene is
    registered. Ordered by level, then name, not capped (`drugs_phrase` caps). No confirmed allele gives none."""
    confirmed = set(alleles)
    actionable = set()
    for (row_gene, _rsid, allele), drugs in PGX_ACTIONABLE.items():
        if row_gene == gene and allele in confirmed:
            actionable.update(drugs)
    level = {}
    for drug in actionable:
        pair = CPIC_PAIRS.get("cpic:%s-%s" % (gene.lower(), drug))
        if pair and pair["gene"] == gene and pair["drug"] == drug and pair["level"] in ("A", "B") and drug in DRUGS:
            level[drug] = pair["level"]
    return sorted(level, key=lambda d: (level[d], d))


def _pgf_02u_eligible(finding):
    """True for a result whose main claim is PGF-02u."""
    pgx = finding.get("pgx") or {}
    return (finding.get("result_type") == "pgx_gene" and finding.get("state") == "detected"
            and pgx.get("class") == "haplotype" and not pgx.get("alleles_detected")
            and pgx.get("phasing") == "unphased_ambiguous" and bool(pgx.get("ambiguous_drugs")))


def claim_medicines(finding):
    """The ordered medicine ids that the sentence of a finding's main claim is built from, before its cap: the
    `pgx.ambiguous_drugs` of PGF-02u, the medicines of the confirmed alleles of PGF-01 and PGF-02, and none for every
    other finding (PGF-02m, another state, another result type)."""
    if _pgf_02u_eligible(finding):
        return list(finding["pgx"]["ambiguous_drugs"])
    if finding.get("result_type") != "pgx_gene" or finding.get("state") != "detected":
        return []
    return confirmed_drugs(finding["gene"], require_pgx(finding)["alleles_detected"])


def printed_drugs(finding):
    """RD-88, RD-89: the medicines the main claim prints by name, at most four (the closing clause lists none)."""
    return claim_medicines(finding)[:4]


def pgf_02u_text(finding):
    """Return the fixed PGF-02u claim for an eligible finding, or None."""
    if not _pgf_02u_eligible(finding):
        return None
    pgx = finding["pgx"]
    phrase = drugs_phrase(claim_medicines(finding), "PGF-02u")
    return (f"{finding['gene']}: {words(pgx['measured_count'])} of {words(pgx['defining_total'])} defining markers "
            f"were measured. Tested marker alleles were detected, but the markers cannot be assigned to a "
            f"chromosome from array data, so no named allele and no source phenotype term can be given. "
            f"Mention this result to your doctor or pharmacist before starting {phrase}. This statement "
            f"covers the tested markers only; other alleles and copy-number changes were not assessed.")


# --- DP-16, PGX-20: the closed frames of the two new result types (moved from stage3/run.py, r254 item 1 d) ---------------
# The template (stage3/run.py, which imports these names) and the validator's closed-frame equality
# (tools/validate_report.py) build a claim by this one code path. The A7 sentences and the detected core of the existing
# result types stay here with them because DPF-05 to DPF-10 reuse the shipped A7 sentences verbatim; every text is
# unchanged.
# The result types of the discussion-prompt and pharmacogenomics contracts (DP-3); stage3/run.py keeps the same tuple.
NEW_RESULT_TYPES = ("discussion_prompt", "pgx_gene")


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


def _detected_citations(f):
    # RD-42: without a zygosity the call object is cited; a citation of an absent field does not resolve
    call_path = "call.zygosity" if "zygosity" in (f.get("call") or {}) else "call"
    paths = ["state", call_path, "result_type"]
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


# PGX-5 (r264 F-12): the shape of the `pgx` object is a fact of schema/findings.schema.json (the `pgx` definition and the
# definitions it references), not a list of per-field checks: the checker below READS that file at run time (the repository
# already reads its schemas this way, as tools/prompt.py does for the report schema) and applies the definition. It is a
# small checker for the subset of JSON Schema the definition uses and needs no jsonschema package, so it runs on every
# route and in the validator. A keyword it does not implement makes it refuse to start (SchemaSubsetError), never be ignored.
FINDINGS_SCHEMA_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "schema", "findings.schema.json")
PGX_ROOT = "pgx"  # the name of the object itself in a problem path (a missing or extra key of the object, a non-object)
PGX_SCHEMA_KEYWORDS = frozenset({
    "type", "enum", "const", "pattern", "maxLength", "minimum", "maximum", "minItems", "uniqueItems", "items", "required",
    "properties", "additionalProperties", "anyOf", "allOf", "$ref",
    "description"})  # `description` is an annotation: it states the rule in words and constrains nothing
PGX_SCHEMA_TYPES = ("object", "array", "string", "integer", "number", "boolean", "null")
PGX_PROBLEMS_SHOWN = 12


class SchemaSubsetError(RuntimeError):
    """The schema uses a keyword, a type or a reference the in-repo checker does not implement. Never a refusal of a
    finding: a loud stop, so that a schema change cannot be ignored silently."""


def _load_findings_schema(path=None):
    with open(path or FINDINGS_SCHEMA_PATH, encoding="utf-8") as fh:
        return json.load(fh)


def _schema_ref(ref):
    prefix = "#/$defs/"
    if not (isinstance(ref, str) and ref.startswith(prefix) and "/" not in ref[len(prefix):]):
        raise SchemaSubsetError("$ref %r is not a local #/$defs/<name> reference" % (ref,))
    return ref[len(prefix):]


def check_schema_subset(node, defs, where="pgx", _seen=None):
    """Walk a schema node and every subschema and definition it reaches; raise SchemaSubsetError for a keyword outside
    PGX_SCHEMA_KEYWORDS, a type outside PGX_SCHEMA_TYPES, a reference to an unknown definition or a keyword whose value has a
    shape the checker does not read."""
    _seen = set() if _seen is None else _seen
    if not isinstance(node, dict):
        raise SchemaSubsetError("%s: a schema node must be an object" % where)
    unknown = sorted(set(node) - PGX_SCHEMA_KEYWORDS)
    if unknown:
        raise SchemaSubsetError("%s: the schema keyword %s is not implemented by the PGX-5 checker" % (where, ", ".join(unknown)))
    if "type" in node and node["type"] not in PGX_SCHEMA_TYPES:
        raise SchemaSubsetError("%s: the schema type %r is not implemented" % (where, node["type"]))
    if "$ref" in node:
        name = _schema_ref(node["$ref"])
        if name not in defs:
            raise SchemaSubsetError("%s: $ref to the unknown definition %s" % (where, name))
        if name not in _seen:
            _seen.add(name)
            check_schema_subset(defs[name], defs, "$defs/" + name, _seen)
    for key in ("enum", "required", "anyOf", "allOf"):
        if key in node and not isinstance(node[key], list):
            raise SchemaSubsetError("%s: %s must be an array" % (where, key))
    if "properties" in node:
        if not isinstance(node["properties"], dict):
            raise SchemaSubsetError("%s: properties must be an object" % where)
        for name, sub in node["properties"].items():
            check_schema_subset(sub, defs, "%s.%s" % (where, name), _seen)
    if "items" in node:
        check_schema_subset(node["items"], defs, where + "[]", _seen)
    if "additionalProperties" in node and not isinstance(node["additionalProperties"], bool):
        raise SchemaSubsetError("%s: additionalProperties must be a boolean" % where)
    for key in ("anyOf", "allOf"):
        for i, sub in enumerate(node.get(key, [])):
            check_schema_subset(sub, defs, "%s.%s[%d]" % (where, key, i), _seen)


def _json_equal(a, b):
    """JSON equality as the schema vocabulary means it: a bool is never a number, 1 equals 1.0."""
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_json_equal(x, y) for x, y in zip(a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return set(a) == set(b) and all(_json_equal(a[k], b[k]) for k in a)
    return type(a) is type(b) and a == b


def _json_type(value, name):
    if name == "object":
        return isinstance(value, dict)
    if name == "array":
        return isinstance(value, list)
    if name == "string":
        return isinstance(value, str)
    if name == "boolean":
        return isinstance(value, bool)
    if name == "null":
        return value is None
    if name == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    # a float with no fractional part is an integer to the schema (2.0); PGX-5 counts add their own rule below
    return (isinstance(value, int) and not isinstance(value, bool)) or (isinstance(value, float) and value.is_integer())


def _schema_problems(value, node, defs, path, out):
    """Append to `out` the path of each place where `value` violates `node` (a path names a position, never a value; an extra
    property is named by the path of its object, a missing one by the path of the key). A type mismatch ends the checks of
    the node, as every other keyword is moot for a value of another type."""
    if "$ref" in node:
        _schema_problems(value, defs[_schema_ref(node["$ref"])], defs, path, out)
    shown = path or PGX_ROOT
    if "type" in node and not _json_type(value, node["type"]):
        out.append(shown)
        return
    if "enum" in node and not any(_json_equal(value, member) for member in node["enum"]):
        out.append(shown)
    if "const" in node and not _json_equal(value, node["const"]):
        out.append(shown)
    if isinstance(value, str):
        if "pattern" in node and not re.search(node["pattern"], value):
            out.append(shown)
        if "maxLength" in node and len(value) > node["maxLength"]:
            out.append(shown)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in node and value < node["minimum"]:
            out.append(shown)
        if "maximum" in node and value > node["maximum"]:
            out.append(shown)
    if isinstance(value, list):
        if "minItems" in node and len(value) < node["minItems"]:
            out.append(shown)
        if node.get("uniqueItems") and any(_json_equal(a, b) for i, a in enumerate(value) for b in value[i + 1:]):
            out.append(shown)
        if "items" in node:
            for i, item in enumerate(value):
                _schema_problems(item, node["items"], defs, "%s[%d]" % (path, i), out)
    if isinstance(value, dict):
        for key in node.get("required", ()):
            if key not in value:
                out.append("%s.%s" % (path, key) if path else key)
        properties = node.get("properties", {})
        for key, sub in properties.items():
            if key in value:
                _schema_problems(value[key], sub, defs, "%s.%s" % (path, key) if path else key, out)
        if node.get("additionalProperties") is False and set(value) - set(properties):
            out.append(shown)
    if "anyOf" in node:
        branches = []
        for sub in node["anyOf"]:
            found = []
            _schema_problems(value, sub, defs, path, found)
            branches.append(found)
        if node["anyOf"] and all(branches):
            out.append(shown)
    for sub in node.get("allOf", ()):
        _schema_problems(value, sub, defs, path, out)


_PGX_SCHEMA = []  # [(pgx definition, definitions)] once read and checked (one element)


def pgx_schema(path=None):
    """The `pgx` definition and the definitions of schema/findings.schema.json, read at run time and checked against the
    implemented subset on first use (SchemaSubsetError when the schema asks for more than the checker does)."""
    if path is not None:
        schema = _load_findings_schema(path)
        defs = schema["$defs"]
        check_schema_subset(defs["pgx"], defs)
        return defs["pgx"], defs
    if not _PGX_SCHEMA:
        schema = _load_findings_schema()
        defs = schema["$defs"]
        check_schema_subset(defs["pgx"], defs)
        _PGX_SCHEMA.append((defs["pgx"], defs))
    return _PGX_SCHEMA[0]


def pgx_schema_problems(pgx, schema=None):
    """The paths (`defining_markers[0].rsid`, in schema order, each once) at which a `pgx` value violates the `pgx` definition
    of schema/findings.schema.json: type, enum, pattern, length, bounds, `required`, `additionalProperties` and the shape of
    every item; [] for a valid one. `schema` is an optional (definition, definitions) pair for tests. Only names are
    returned: a rejected value, and the name of an extra key, is never printed."""
    node, defs = schema or pgx_schema()
    out = []
    _schema_problems(pgx, node, defs, "", out)
    return list(dict.fromkeys(out))


def pgx_field_problems(pgx):
    """PGX-5 (r262 F-11, r264 F-12): the paths of the places where a `pgx` value does not match its schema definition
    (pgx_schema_problems), then the two rules the repository adds that the schema cannot state or states more widely: a count
    is an integer, never a float (the frames spell a count as a word), and `measured_count` does not exceed
    `defining_total`. [] for a well-formed object. Only names are returned."""
    found = pgx_schema_problems(pgx)
    if isinstance(pgx, dict):
        total, measured = pgx.get("defining_total"), pgx.get("measured_count")
        for key in ("defining_total", "measured_count"):
            if isinstance(pgx.get(key), float):
                found.append(key)
        number = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)  # noqa: E731
        if number(total) and number(measured) and measured > total:
            found.append("measured_count")
    return list(dict.fromkeys(found))


def require_pgx(f):
    """PGX-5 (r260 F-02, r262 F-11, r264 F-12): a pgx_gene finding carries its `pgx` object with every field the frames read
    (PGX_FIELDS) and the object matches the `pgx` definition of the findings schema (pgx_field_problems). A missing, empty,
    partial or malformed object is refused with the finding id (a ValueError naming it once) and the paths of the failing
    places, never a value; it is never rendered as a generic locus claim and never taken as the validator's oracle.
    Returns the object."""
    pgx = f.get("pgx")
    missing = [k for k in PGX_FIELDS if not isinstance(pgx, dict) or k not in pgx]
    invalid = pgx_field_problems(pgx) if isinstance(pgx, dict) else []
    if missing or invalid:
        text = f"finding {f.get('finding_id')!r}: "
        if missing:
            text += ("a pgx_gene finding must carry its pgx object with every field its frame reads "
                     f"(missing: {', '.join(missing)})")
        if invalid:
            shown = ", ".join(invalid[:PGX_PROBLEMS_SHOWN]) + (
                f" and {len(invalid) - PGX_PROBLEMS_SHOWN} more" if len(invalid) > PGX_PROBLEMS_SHOWN else "")
            text += ("; " if missing else "") + (
                f"the pgx object does not match PGX-5 (schema 1.3.0) in {shown} "
                "(a wrong type, a value outside its closed set, pattern or range, a missing key or an unknown key)")
        raise ValueError(text)
    return pgx


def _was_were(count):
    """PGX-20 (amended: r266-PV): a count of one reads "was measured", every other count (zero included) "were measured"."""
    return "was" if count == 1 else "were"


def pgx_gene_claim(f, inferred_sex=None):
    """The PGX-20 frame of a pgx_gene finding: PGF-01 and PGF-02 (AS-1 to AS-3) for a detected result with a confirmed
    allele, in the selection order 02u, 02m, 01, 02. The frames PGF-02m and PGF-02u are the existing texts."""
    pgx, gene = f["pgx"], f["gene"]
    claim_id = "cl_" + f["finding_id"][2:]
    cite = lambda paths: [_citation(f["finding_id"], p) for p in paths]  # noqa: E731
    one = pgx["defining_total"] == 1  # PGX-20 (amended: r247-F3): a gene with one defining marker reads in the singular
    counts = ("the one defining marker was measured." if one else
              f"{words(pgx['measured_count'])} of {words(pgx['defining_total'])} defining markers "
              f"{_was_were(pgx['measured_count'])} measured.")
    rule = ("pgx.class", "pgx.completeness", "pgx.phasing")
    base = ("state", "gene", "pgx.defining_total", "pgx.measured_count", "pgx.alleles_detected") + rule
    drugs = claim_medicines(f)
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
            text = (f"{gene}: {counts[0]} of {counts[1]} defining markers {_was_were(pgx['measured_count'])} measured and none "
                    f"of those showed a tested "
                    f"allele; the others were not measured or returned no usable call. No statement about the gene's "
                    f"overall function is made.")
        paths = ("state", "gene", "pgx.defining_total", "pgx.measured_count")
    elif state == "not_covered" and pgx["completeness"] == "none":
        text = (f"{gene}: none of the defining markers yielded a usable call; at least one defining marker was not "
                f"measured by this array. That gives no information about whether the tested alleles are present.")
        paths = ("state", "gene", "pgx.completeness")
    elif state == "not_covered":
        opening = (head_one if one else f"{counts[0]} of {counts[1]} defining markers {_was_were(pgx['measured_count'])} "
                                        f"measured and none showed a tested allele; at least one other defining marker "
                                        f"was not measured")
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
    pgx = require_pgx(f) if f.get("result_type") == "pgx_gene" else (f.get("pgx") or {})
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
                    f"{words(pgx['measured_count'])} of {words(pgx['defining_total'])} defining markers yielded "
                    + ("a usable call." if pgx["measured_count"] == 1 else "usable calls.")),
                    PGX_MARKER_ONLY_ONE if pgx["defining_total"] == 1 else PGX_MARKER_ONLY, PGX_SCOPE]),
                "citations": [_citation(f["finding_id"], p) for p in
                              ("state", "result_type", "gene", "pgx.defining_total", "pgx.measured_count",
                               "pgx.detected_markers", "pgx.alleles_detected")]}
    if f["state"] == "detected" and f.get("result_type") == "pgx_gene":
        return pgx_gene_claim(f, inferred_sex)  # PGF-01, PGF-02 (r246 item 1)
    if f.get("result_type") == "pgx_gene" and f["state"] not in ("detected", "covered_reference"):
        return pgx_missing_claim(f)  # PGF-04, PGF-05a, PGF-05b, PGF-06 (r246 item 1)
    if f["state"] == "detected":
        core = _x_detected_core(f, inferred_sex) if f.get("chromosome") == "X" else _detected_core(f)
        return {"claim_id": "cl_" + f["finding_id"][2:], "text": core, "citations": _detected_citations(f)}
    if f["state"] == "covered_reference" and f.get("result_type") == "pgx_gene":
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


# --- docs/report-content.md, RD-87 to RD-92 (v0.7.0 S3): the medicine index --------------------------------------------
# One builder for the template and rule R13. It reads finding fields and the medicine registry only (RD-88).
INDEX_SECTION_ID = "s_medicine_index"
INDEX_SECTION_TITLE = "Medicines named by gene results"
INDEX_CLAIM_PREFIX = "mi_"
RDM_01 = "{medicine}: named in the result for {genes}. Details: Pharmacogenomics."
RDM_02 = "{medicine}: named in the results for {genes}, which are read separately. Details: Pharmacogenomics."
RDM_03 = ("This index only lists medicine names printed in the gene results under Pharmacogenomics. It says nothing "
          "about whether to use any medicine, and nothing about a medicine that is not listed here.")
_INDEX_PATHS = ("state", "result_type", "gene", "pgx.class", "pgx.phasing", "pgx.alleles_detected")


def _index_caveats(findings_cited):
    """RD-87: `array_limits` and what R2 requires of a section for a finding that a line cites."""
    keys = {"array_limits"}
    for f in findings_cited:
        if (f.get("call") or {}).get("strand") == "ambiguous":
            keys.add("strand_ambiguous")
        rarity = ((f.get("confidence") or {}).get("array_reliability") or {}).get("rarity_class")
        if rarity in ("rare", "ultra_rare") and f.get("state") == "detected":
            keys.add("rare_ppv")
    return sorted(keys)


def medicine_index_section(findings_list):
    """RD-87 to RD-92: the index section of these findings, or None when no main claim prints a medicine."""
    listed = {}
    for f in findings_list:
        for drug in printed_drugs(f):
            listed.setdefault(drug, []).append(f)
    if not listed:
        return None
    claims, cited = [], {}
    for drug in sorted(listed, key=lambda d: (DRUGS[d]["display_name"], d)):
        results = sorted(listed[drug], key=lambda f: (f["gene"], f["finding_id"]))
        genes = sorted({f["gene"] for f in results})
        names = genes[0] if len(genes) == 1 else ", ".join(genes[:-1]) + " and " + genes[-1]
        citations = []
        for f in results:
            paths = _INDEX_PATHS + (("pgx.ambiguous_drugs",) if _pgf_02u_eligible(f) else ())
            citations += [_citation(f["finding_id"], path) for path in paths]
            cited.setdefault(f["finding_id"], f)
        frame = RDM_01 if len(genes) == 1 else RDM_02
        claims.append({"claim_id": INDEX_CLAIM_PREFIX + drug,
                       "text": frame.format(medicine=DRUGS[drug]["display_name"], genes=names),
                       "citations": citations})
    claims.append({"claim_id": INDEX_CLAIM_PREFIX + "scope", "text": RDM_03,
                   "citations": [_citation(fid, "state") for fid in cited]})
    return {"section_id": INDEX_SECTION_ID, "title": INDEX_SECTION_TITLE, "claims": claims,
            "caveat_ids": _index_caveats(cited.values())}


# --- docs/report-content.md, v0.6.0 S3: the detected-first section and the cx_ claims (RD-2, RD-13, RD-20, RD-21,
# RD-31, RD-40 to RD-49). The template (stage3/run.py) and rule R13 (tools/validate_report.py) build them by this one
# code path; the tests hold the expected texts and citations as literals of their own (RD-76).

# Result type first, state second (C-2). The two types of DP-7 stand after the associations and before the traits.
RESULT_TYPE_SECTIONS = (
    ("carrier_status", "Health-related: carrier status", "s_carrier_status"),
    ("risk_association", "Health-related: associations", "s_associations"),
    ("discussion_prompt", "Discussion prompts", "s_discussion_prompts"),
    ("pgx_gene", "Pharmacogenomics", "s_pgx"),
    ("trait", "Traits", "s_traits"),
)
# Order claims deterministically inside a result-type section.
STATE_ORDER = ("detected", "covered_reference", "covered_nocall",
               "covered_uninterpretable", "not_covered", "not_assayable")
LEGACY_DETECTED_TITLE = "Detected variants"  # the section of an untyped detected finding
DETECTED_SECTION_ID = "s_detected_first"
DETECTED_SECTION_TITLE = "Results with a detected allele"
CX_KINDS = ("about", "direction", "frequency")  # RD-3: the order of the cx_ claims after a main claim
DL_EMPTY = "No line is listed, because no result in this report has a detected tested allele."
DL_SCOPE = ("This list only says which tested alleles were detected. A result left out of this list is not a "
            "reassurance.")
DIRECTION_FRAME = ("In published studies, the effect allele {allele} is associated with {value} {condition}, on average "
                   "across the people studied. This is not a measurement or a prediction of your own value.")
_FREQUENCY_HEAD = "In the gnomAD database, the effect allele {allele} makes up "
RDF_12 = (_FREQUENCY_HEAD + "from {low} to {high} of the recorded copies at this position, depending on the population "
          "group. These shares are rounded, and {counted} population groups were counted.")
RDF_13 = (_FREQUENCY_HEAD + "about {low} of the recorded copies at this position in each population group that was "
          "counted. This share is rounded, and {counted} population groups were counted.")
RDF_15 = (_FREQUENCY_HEAD + "{low} of the recorded copies at this position in each population group that was counted. "
          "In all, {counted} population groups were counted.")
FREQUENCY_LIMITS = ("less than 0.1%", "more than 99%")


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
        if content.needs_array_confirm(f):
            keys.add("array_confirm")  # D-F02: no held frequency
    return sorted(keys)


def _reserved_claim(claim_id, text, finding_id, paths):
    return {"claim_id": claim_id, "text": text, "citations": [_citation(finding_id, p) for p in paths]}


def about_claim(f):
    """RDF-14: the registered text of `explanation.text_id` with its one slot filled, in every call state."""
    field, slot = ("gene", "<gene>") if f.get("result_type") == "pgx_gene" else ("condition", "<label>")
    text = content.TEXTS[f["explanation"]["text_id"]]["text"].replace(slot, f[field], 1)
    return _reserved_claim("cx_about_" + f["finding_id"][2:], text, f["finding_id"],
                           (field, "explanation.text_id", "explanation.source_ids"))


def direction_claim(f):
    """RDF-11."""
    text = DIRECTION_FRAME.format(allele=f["effect_allele"], value=f["direction"]["value"], condition=f.get("condition"))
    return _reserved_claim("cx_direction_" + f["finding_id"][2:], text, f["finding_id"],
                           ("state", "direction.value", "direction.source_ids", "effect_allele", "condition"))


def frequency_claim(f):
    """RDF-12 for bounds that print differently, RDF-15 for two equal limits, RDF-13 for another equal pair."""
    value = f["frequency"]
    low, high = value["low"], value["high"]
    frame = RDF_12 if low != high else RDF_15 if low in FREQUENCY_LIMITS else RDF_13
    text = frame.format(allele=f["effect_allele"], low=low, high=high, counted=words(value["groups_counted"]))
    return _reserved_claim("cx_frequency_" + f["finding_id"][2:], text, f["finding_id"],
                           ("state", "effect_allele", "frequency.low", "frequency.high", "frequency.groups_counted"))


def resolved_list(findings, approved):
    """The list rule R13 and the template ask (D9): the argument, else the shipped list, read only when a finding holds
    a content field; a list that cannot be read approves nothing."""
    if approved is None and any(field in f for f in findings["findings"] for field in content.CONTENT_FIELDS):
        try:
            return content.load_list()
        except content.ContentError:
            return None
    return approved


def cx_claims(f, approved):
    """The cx_ claims of one finding, in the order of RD-3. A claim is built from a content field only when rule R13
    accepts every content field of the finding, so no frame is built from a refused one (RD-74). `approved` is a resolved
    list (`resolved_list`); direction and frequency appear for a detected finding only (RD-10, RD-16)."""
    if content.field_problems(f, approved):
        return []
    claims = [about_claim(f)] if "explanation" in f else []
    if f.get("state") == "detected":
        claims += [build(f) for field, build in (("direction", direction_claim), ("frequency", frequency_claim))
                   if field in f]
    return claims


def detected_line(f):
    """RDF-01 to RDF-04: the line of a detected single-marker finding. A finding without chromosome is refused (owner
    decision P2); a count is stated only on an autosome, so no line rests on the inferred sex (RD-42)."""
    fid = f.get("finding_id")
    if not f.get("chromosome"):
        raise ValueError(f"finding {fid!r}: a detected single-marker finding needs its chromosome")
    typed = "result_type" in f
    gene = f.get("gene")
    if typed:
        titles = {result_type: title for result_type, title, _sid in RESULT_TYPE_SECTIONS}
        if f["result_type"] not in titles:
            raise ValueError(f"finding {fid!r}: its result_type has no report section")
        label, segment, title = _label(f), _gene_seg(f), titles[f["result_type"]]
    else:
        label, segment = f.get("rsid") or gene or "locus", f" ({gene})" if gene else ""
        title = LEGACY_DETECTED_TITLE
    allele, call = f.get("effect_allele"), f.get("call") or {}
    if not allele:
        body, paths = "a tested allele was detected", ["state"]
    else:
        count = call.get("zygosity") if f["chromosome"] in content.AUTOSOMES else None
        body = {"het": f"one copy of the effect allele {allele} was detected",
                "hom_alt": f"two copies of the effect allele {allele} were detected"}.get(
                    count, f"the effect allele {allele} was detected")
        paths = ["state", "call.zygosity" if "zygosity" in call else "call", "chromosome", "effect_allele"]
    paths += [key for key in (("condition",) if typed else ()) + ("rsid", "gene") if f.get(key)][:1]
    if segment and "gene" not in paths:
        paths.append("gene")
    if typed:
        paths.append("result_type")
    return _reserved_claim("dl_" + fid[2:], f"{label}{segment}: {body}. Details: {title}.", fid, paths)


def gene_line(f):
    """RDF-05 to RDF-07: the line of a detected gene result. Its two marker lists must agree (RD-43)."""
    fid, pgx = f.get("finding_id"), f.get("pgx") or {}
    markers = [m for m in pgx.get("defining_markers") or () if m.get("state") == "detected"]
    listed = pgx.get("detected_markers")
    if not listed or listed != [m.get("rsid") for m in markers]:
        raise ValueError(f"finding {fid!r}: pgx.detected_markers does not list the detected defining markers")
    paths = ["state", "gene", "pgx.alleles_detected", "pgx.detected_markers", "pgx.defining_markers", "result_type"]
    alleles = pgx.get("alleles_detected")
    if not alleles:
        body = "tested marker alleles were detected, but no named allele can be given"
    else:
        if not f.get("chromosome"):
            raise ValueError(f"finding {fid!r}: a detected gene result needs its chromosome")
        paths.insert(2, "chromosome")
        counted = f["chromosome"] in content.AUTOSOMES and all(m.get("zygosity") in ("het", "hom_alt") for m in markers)
        body = f"tested alleles detected: {_pgx_alleles(alleles)}" if counted else "a tested allele was detected"
    return _reserved_claim("dl_" + fid[2:], f"{f.get('gene')}: {body}. Details: Pharmacogenomics.", fid, paths)


def _every_state(claim_id, text, fs):
    return {"claim_id": claim_id, "text": text, "citations": [_citation(f["finding_id"], "state") for f in fs]}


def counts_claim(fs):
    """RDF-08: the results that are not listed, by report state; the four counts are never merged."""
    states = [f.get("state") for f in fs]
    left = sum(1 for state in states if state != "detected")
    counts = [words(sum(states.count(state) for state in group)) for group in
              (("covered_reference",), ("not_covered",), ("covered_nocall", "covered_uninterpretable"),
               ("not_assayable",))]
    first = "The one result in this report is not in this list." if len(fs) == 1 else (
        f"{words(left).capitalize()} of the {words(len(fs))} results in this report "
        f"{'is' if left == 1 else 'are'} not in this list.")
    text = ("%s Each result is counted once by its report state. The counts are %s classified as fully measured with no "
            "tested allele detected, %s classified as having a marker that was not measured, %s classified as having a "
            "marker with no call or with a call that could not be interpreted, and %s classified as not assessable by "
            "array data. A gene can also have other missing or unusable markers." % ((first,) + tuple(counts)))
    return _every_state("dl_counts", text, fs)


def empty_claim(fs):
    """RDF-09."""
    return _every_state("dl_empty", DL_EMPTY, fs)


def scope_claim(fs):
    """RDF-10."""
    return _every_state("dl_scope", DL_SCOPE, fs)


def detected_first_claims(fs):
    """RD-40, RD-41: one line per detected finding, in section order and inside a type in document order (untyped
    findings last), then the counts of the rest when there is one, then the scope sentence."""
    order = [result_type for result_type, _title, _sid in RESULT_TYPE_SECTIONS] + [None]
    detected = sorted((f for f in fs if f.get("state") == "detected"), key=lambda f: order.index(f.get("result_type")))
    claims = [gene_line(f) if f.get("result_type") == "pgx_gene" else detected_line(f) for f in detected]
    claims = claims or [empty_claim(fs)]
    if len(detected) < len(fs):
        claims.append(counts_claim(fs))
    return claims + [scope_claim(fs)]


def detected_first_section(fs):
    """RD-40, RD-48: the whole section; its caveat list is the Summary's."""
    return {"section_id": DETECTED_SECTION_ID, "title": DETECTED_SECTION_TITLE, "claims": detected_first_claims(fs),
            "caveat_ids": required_caveats(fs)}


def expected_reserved(findings, approved):
    """(the expected `s_detected_first` section, {finding id: its expected cx_ claims}) of a release-format document;
    (None, {}) for a legacy one. The template and rule R13 ask this one function (RD-75)."""
    fs = findings["findings"]
    if not any("result_type" in f for f in fs):
        return None, {}
    approved = resolved_list(findings, approved)
    extra = {f["finding_id"]: cx_claims(f, approved) for f in fs}
    return detected_first_section(fs), extra


# RD-8: the frame table. Each id names the function that builds its frame.
FRAME_IDS = dict(
    [("RDF-%02d" % n, detected_line) for n in (1, 2, 3, 4)] + [("RDF-%02d" % n, gene_line) for n in (5, 6, 7)]
    + [("RDF-08", counts_claim), ("RDF-09", empty_claim), ("RDF-10", scope_claim), ("RDF-11", direction_claim),
       ("RDF-14", about_claim)] + [("RDF-%02d" % n, frequency_claim) for n in (12, 13, 15)])
