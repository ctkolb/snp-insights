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
import re
import unicodedata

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
    """The `<drugs>` phrase of a gene frame (DP-17, PGX-16): registry display names, at most four, joined by commas and
    a final "and"; when more qualify the claim ends with the fixed registry clause. `drugs` is already ordered by CPIC
    level, then name. An unregistered medicine is refused, never printed."""
    if any(drug not in DRUGS for drug in drugs):
        raise ValueError("%s contains an unregistered medicine" % who)
    names = [DRUGS[d]["display_name"] for d in drugs[:4]]
    phrase = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
    if len(drugs) > 4:
        phrase = ", ".join(names) + " and other medicines in the same guideline"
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


def pgf_02u_text(finding):
    """Return the fixed PGF-02u claim for an eligible finding, or None."""
    pgx = finding.get("pgx") or {}
    drugs = pgx.get("ambiguous_drugs")
    if (finding.get("result_type") != "pgx_gene" or finding.get("state") != "detected"
            or pgx.get("class") != "haplotype" or pgx.get("alleles_detected")
            or pgx.get("phasing") != "unphased_ambiguous" or not drugs):
        return None
    phrase = drugs_phrase(drugs, "PGF-02u")
    return (f"{finding['gene']}: {words(pgx['measured_count'])} of {words(pgx['defining_total'])} defining markers "
            f"were measured. Tested marker alleles were detected, but the markers cannot be assigned to a "
            f"chromosome from array data, so no named allele and no source phenotype term can be given. "
            f"Mention this result to your doctor or pharmacist before starting {phrase}. This statement "
            f"covers the tested markers only; other alleles and copy-number changes were not assessed.")
