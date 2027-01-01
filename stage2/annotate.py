#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 ctkolb
"""Stage 2: deterministically annotate an AncestryDNA raw file into findings.json.

    python stage2/annotate.py <raw.txt> <panel.json> [-o findings.json]

AncestryDNA raw data never leaves this stage. All confidence values, coverage
states, and contradictions are computed here; the Stage 3 narrator only cites
the result.
"""
import argparse
import copy
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
from caveats import CAVEAT_REGISTRY  # noqa: E402
from references import references_for  # noqa: E402
from ancestry import parse_ancestry  # noqa: E402
import haplotype  # noqa: E402
import prompts  # noqa: E402
import content as report_content  # noqa: E402
from prompts import GENE_REGISTRY  # noqa: E402

PIPELINE_VERSION = "0.6.0"
NO_CALL = "0"

# Letters an assayability class can report; anything else cannot be interpreted.
ALPHABET = {"snp": frozenset("ACGT"), "indel": frozenset("ID")}
# Letters the findings schema allows in call.allele1/allele2.
SCHEMA_ALLELES = frozenset("ACGTID")
SUPPORTED_BUILD = "GRCh37"
BUILD_REFUSED_MESSAGE = ("error: genome build refused: only GRCh37 is supported and the raw file's "
                         "stated build must match the panel build; no output was written")


class BuildRefused(Exception):
    """The raw file's build, or the panel's, is not the supported one.

    Deliberately carries no detail: the message is fixed so nothing from the
    user's file can reach an error stream.
    """


class PanelRefused(ValueError):
    """The panel's pharmacogenomic tables are malformed or inconsistent (PGX-4, PGX-22). The message names only
    curated public values (gene, rsID, row codes), never anything from the raw file."""


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(65536), b""):
            h.update(block)
    return h.hexdigest()


def finding_id(rsid, gene, chrom, pos):
    base = rsid or f"{gene}:{chrom}:{pos}"
    return "f_" + hashlib.sha256(base.encode()).hexdigest()[:12]


def rarity_class(af):
    if af is None:
        return "unknown"
    if af >= 0.05:
        return "common"
    if af >= 0.01:
        return "low_frequency"
    if af >= 0.0001:
        return "rare"
    return "ultra_rare"


def release_rarity_class(variant, af):
    """Rarity for a release-format variant, from the effect allele's frequency.

    gnomad_af when the effect allele is the panel alternate allele; 1 - gnomad_af
    when it is the reference allele (a documented approximation when other rare
    alternates exist); "unknown" otherwise (another alternate, an indel I/D, or
    no frequency at all). Legacy variants use `rarity_class` on the raw value.

    Owner answer R2 (r245): a deletion effect allele `D` is the record alternate when the record has exactly one
    alternate allele and it is shorter than the reference allele (sequence alleles, e.g. reference TCTT and alternate
    T), so it takes gnomad_af. A record written with the I/D letters themselves (equal lengths), an insertion `I`, a
    longer alternate or several alternates stay "unknown".

    r251 F3: a malformed alternate shape stays "unknown". Only a list counts as the plural `alternate_alleles` field;
    when that field is present with any other type there is no fallback to the singular `alternate_allele`, which is
    read only when the plural field is absent. The one alternate must be a non-empty string, shorter than a string
    reference.
    """
    effect = variant.get("effect_allele")
    if af is None or not effect:
        return "unknown"
    if effect == "D":
        ref = variant.get("reference_allele")
        alts = variant["alternate_alleles"] if "alternate_alleles" in variant else [variant.get("alternate_allele")]
        if not isinstance(alts, list) or len(alts) != 1:
            return "unknown"
        alt = alts[0]
        if isinstance(ref, str) and isinstance(alt, str) and 0 < len(alt) < len(ref):
            return rarity_class(af)
        return "unknown"
    if variant.get("assayability") == "indel" or effect == "I":
        return "unknown"
    if effect == variant.get("alternate_allele"):
        return rarity_class(af)
    if effect == variant.get("reference_allele"):
        return rarity_class(1 - af)
    return "unknown"


# Release entries whose gnomad_af was taken from a gnomAD record for a different alternate
# allele than the panel's singular dbSNP alternate (R151-F2). The panel snapshot keeps only
# the AF value, so the allele of that record is held here, keyed by the locus it applies to:
# rs10741657 (NC_000011.9 11:14914878 A>C,G) takes its frequency from the 11-14914878-A-G
# answer; the A-C answer is "Variant not found" (docs/panel-curation.md, ninth entry).
GNOMAD_FREQUENCY_ALLELE = {("rs10741657", "11", 14914878, "A"): "G"}


def gnomad_link_allele(variant, release_format):
    """The alternate allele the gnomAD link names: the allele of the record that supplied
    gnomad_af when it is a declared alternate, else the panel's singular alternate."""
    alt = variant.get("alternate_allele")
    if not release_format:
        return alt
    if variant.get("gnomad_af") is None:
        # D-Q6: a release finding that holds no frequency has no gnomAD link (tools/references.py needs an allele)
        return None if "result_type" in variant else alt
    key = (variant.get("rsid"), variant.get("chromosome"), variant.get("position"),
           variant.get("reference_allele"))
    allele = GNOMAD_FREQUENCY_ALLELE.get(key)
    return allele if allele and allele in (variant.get("alternate_alleles") or ()) else alt


def classify(alleles, ref, alt):
    """Return (zygosity, is_variant). is_variant is None when uninterpretable."""
    if ref is None or alt is None:
        return "unknown", None
    s = set(alleles)
    if s == {ref}:
        return "hom_ref", False
    if s == {alt}:
        return "hom_alt", True
    if ref in s and alt in s:
        return "het", True
    return "unknown", None


def classify_effect(alleles, effect, ref, alt, assayability, alternate_alleles=None):
    """Return (zygosity, is_variant) for an entry curated by its effect allele.

    is_variant is None when the call cannot be interpreted: a letter outside the
    assayability alphabet, a letter outside the declared allele set, or no
    effect allele and no declared non-effect allele to call it reference by.
    Indels are biallelic (I/D), so their non-effect allele is the other letter
    and the sequence alternate list is ignored; for a SNP the declared set is
    {ref} plus every alternate allele (the singular `alt` plus the complete
    `alternate_alleles` list, so a present-but-empty list falls back to `alt`)
    plus the effect allele.
    """
    alphabet = ALPHABET.get(assayability, ALPHABET["snp"])
    if effect not in alphabet or any(a not in alphabet for a in alleles):
        return "unknown", None
    if assayability == "indel":
        declared = alphabet
        non_effect = alphabet - {effect}
    else:
        extra = [alternate_alleles] if isinstance(alternate_alleles, str) else list(alternate_alleles or ())
        declared = {a for a in (ref, alt) if a} | set(extra) | {effect}
        non_effect = declared - {effect}
        if non_effect and any(a not in declared for a in alleles):
            return "unknown", None
    if effect in alleles:
        return ("hom_alt" if alleles[0] == alleles[1] else "het"), True
    if non_effect and all(a in non_effect for a in alleles):
        return "hom_ref", False
    return "unknown", None


def uninterpretable_alleles(a1, a2):
    """The call's allele fields for an uninterpretable call: both letters, or neither.

    Raw letters outside the schema's allele enum are never echoed into the document.
    """
    if a1 in SCHEMA_ALLELES and a2 in SCHEMA_ALLELES:
        return {"allele1": a1, "allele2": a2}
    return {}


def is_no_call(a1, a2):
    return a1 == NO_CALL or a2 == NO_CALL


def infer_sex(raw):
    """Infer sex from Y calls and X heterozygosity. Returns male/female/unknown.

    With a Y call, heterozygous X calls are conflicting evidence only when they are material: at least
    20 X calls and more than 5% of them heterozygous, or, with fewer than 20 X calls, any heterozygous
    X call. The result is then `unknown`, so no X call is read as hemizygous; a few heterozygous X calls
    in a large file are tolerated, as real male files carry some (RC-2.3, S2 FIX r211 F1, amended
    r270-SX)."""
    y_calls = x_calls = x_het = 0
    for r in raw["rows"].values():
        a1, a2 = r["allele1"], r["allele2"]
        if a1 == NO_CALL or a2 == NO_CALL:
            continue
        if r["chromosome"] == "Y":
            y_calls += 1
        elif r["chromosome"] == "X":
            x_calls += 1
            if a1 != a2:
                x_het += 1
    if y_calls >= 1:
        material = (x_het / x_calls) > 0.05 if x_calls >= 20 else x_het > 0
        return "unknown" if material else "male"
    if x_calls >= 20:
        return "female" if (x_het / x_calls) > 0.05 else "male"
    if x_calls > 0 and x_het > 0:
        return "female"
    return "unknown"


def adjust_zygosity(zygosity, chrom, sex):
    """X/Y are haploid in males; MT is haploid (homoplasmic)."""
    if chrom == "MT":
        return "homoplasmic"
    if chrom == "Y":
        return "hemizygous" if sex == "male" else "unknown"
    if chrom == "X" and sex == "male":
        return "hemizygous"
    return zygosity


def build_basis_note(raw, panel_build=SUPPORTED_BUILD):
    """Say what was checked about the build: a stated match, or an assumption."""
    if raw["meta"].get("genome_build"):
        return f"file build {raw['meta']['genome_build']} matches panel build {panel_build}"
    return f"build not stated in file; assumed to match panel build {panel_build}"


def locate(variant, raw, merges=None, panel_build=SUPPORTED_BUILD):
    """Return (row, covered, mapping_level, basis)."""
    merges = merges or {}
    rsid, chrom, pos = variant["rsid"], variant["chromosome"], variant["position"]
    other_chromosome = []
    if rsid:
        canon = merges.get(rsid, rsid)
        row = raw["rows"].get(rsid) or raw.get("by_canon", {}).get(canon)
        if row and row["chromosome"] != chrom:
            # the same rsID on another chromosome is not this locus
            other_chromosome = ["rsID present in file on a different chromosome; not matched"]
        elif row:
            same_position = row["position"] == pos
            agreed = "rsID, chromosome and position" if same_position else "rsID and chromosome"
            basis = [f"{agreed} agree with dbSNP snapshot", build_basis_note(raw, panel_build)]
            if canon != rsid:
                basis = basis + [f"dbSNP merge map applied ({rsid}->{canon})"]
            if not same_position:
                return row, True, "medium", basis + ["position differs from snapshot"]
            return row, True, "high", basis
    if (chrom, pos) in raw["by_position"]:
        other = raw["by_position"][(chrom, pos)]
        return (raw["rows"][other], True, "medium",
                other_chromosome + ["matched by position; rsID absent from file"])
    return (None, False, "high",
            other_chromosome + ["panel locus (rsID+position) not present in file manifest"])


def annotate_variant(variant, raw, merges=None, sex="unknown", panel_build=SUPPORTED_BUILD,
                     release_format=False):
    chrom, pos = variant["chromosome"], variant["position"]
    ref, alt = variant["reference_allele"], variant["alternate_allele"]
    row, covered, level, basis = locate(variant, raw, merges, panel_build)
    manifest_source = "raw file manifest"
    if raw["meta"].get("array_version"):
        manifest_source = f"AncestryDNA {raw['meta']['array_version']} file manifest"

    strand = variant.get("strand", "forward")
    if strand == "ambiguous":
        basis = basis + ["curator-flagged strand-ambiguous site"]

    if variant["assayability"] == "not_assayable":
        state = "not_assayable"
        coverage = {"state": "covered" if covered else "not_covered", "source": manifest_source}
        call = {"state": "not_applicable"}
    elif not covered:
        state = "not_covered"
        coverage = {"state": "not_covered", "source": manifest_source}
        call = {"state": "not_applicable"}
    elif row["rsid"] in raw.get("conflicting_rsids", ()):
        # repeated rows for this rsID disagree: no one genotype can be reported
        basis = basis + ["conflicting duplicate rows for this rsID in the file"]
        state = "covered_uninterpretable"
        coverage = {"state": "covered", "source": manifest_source}
        call = {"state": "uninterpretable", "zygosity": "unknown", "strand": strand}
    elif is_no_call(row["allele1"], row["allele2"]):
        state = "covered_nocall"
        coverage = {"state": "covered", "source": manifest_source}
        call = {"state": "no_call", "zygosity": "unknown", "strand": strand}
    else:
        alleles = [row["allele1"], row["allele2"]]
        effect = variant.get("effect_allele")
        if effect:
            # Detection is keyed on the curated effect allele, not dbSNP's alt
            # (which is assembly-oriented and can be the common allele). Zygosity
            # is relative to the effect allele: hom_ref = no effect copies, and
            # only when every called allele is a declared non-effect allele.
            zygosity, is_variant = classify_effect(alleles, effect, ref, alt, variant["assayability"],
                                                   variant.get("alternate_alleles"))
        else:
            zygosity, is_variant = classify(alleles, ref, alt)
        coverage = {"state": "covered", "source": manifest_source}
        if chrom == "Y" and sex == "female":
            # a Y call in an inferred female is contradictory
            state = "covered_uninterpretable"
            call = {"state": "uninterpretable", **uninterpretable_alleles(row["allele1"], row["allele2"]),
                    "zygosity": "unknown", "strand": strand}
        else:
            zygosity = adjust_zygosity(zygosity, chrom, sex)
            call = {"state": "called", "allele1": row["allele1"], "allele2": row["allele2"],
                    "zygosity": zygosity, "strand": strand}
            if is_variant is True:
                state = "detected"
            elif is_variant is False:
                state = "covered_reference"
            else:
                state = "covered_uninterpretable"  # measured, alleles match neither ref nor alt
                call = {"state": "uninterpretable", **uninterpretable_alleles(row["allele1"], row["allele2"]),
                        "zygosity": zygosity, "strand": strand}

    sig = (variant.get("clinvar") or {}).get("significance")
    af = variant.get("gnomad_af")
    # Release format (ticket 2E): a variant that carries result_type derives its
    # rarity from the effect allele's frequency; legacy variants keep today's
    # rarity (rarity_class of the raw gnomad_af).
    if "result_type" in variant:
        rc = release_rarity_class(variant, af)
    else:
        rc = rarity_class(af)
    ppv = None
    from evidence import significance_group  # the shared G-1 rule (S-3)
    if (state == "detected" and call.get("zygosity") in ("het", "hom_alt")
            and significance_group(sig) == "P" and rc in ("rare", "ultra_rare")):
        ppv = CAVEAT_REGISTRY["rare_ppv"]

    caveat_keys = ["array_limits"]
    if state == "not_covered":
        caveat_keys.append("not_covered")
    if state == "covered_nocall":
        caveat_keys.append("no_call")
    if state == "covered_uninterpretable":
        caveat_keys.append("uninterpretable")
    if state == "not_assayable":
        caveat_keys.append("not_assayable")
    if strand == "ambiguous":
        caveat_keys.append("strand_ambiguous")
    if ppv:
        caveat_keys.append("rare_ppv")

    finding = {
        "finding_id": finding_id(variant["rsid"], variant["gene"], chrom, pos),
        "rsid": variant["rsid"],
        "probe_id": None,
        "chromosome": chrom,
        "position": pos,
        "gene": variant["gene"],
        "condition": variant["condition"],
        "assayability": variant["assayability"],
        "coverage": coverage,
        "call": call,
        "confidence": {
            "annotation_mapping": {"level": level, "basis": basis},
            "array_reliability": {"rarity_class": rc, "ppv_note": ppv},
        },
        "evidence": {
            "clinvar": variant.get("clinvar"),
            "snpedia": variant.get("snpedia"),
            "association": variant.get("association") or "none",
        },
        "state": state,
        "caveats": [CAVEAT_REGISTRY[k] for k in caveat_keys],
        "references": references_for(variant["rsid"], variant["gene"], variant["condition"],
                                     chrom, pos, ref, gnomad_link_allele(variant, release_format),
                                     variant["assayability"]),
    }
    # RC-6.2 (r212 F6): the evidence route of the panel variant, only when the variant carries one; an entry without a
    # route emits no route key, so every existing finding is byte-identical.
    if variant.get("route") is not None:
        finding["evidence"]["route"] = variant["route"]
    # Release format (ticket 2D): copy the curated report fields the panel
    # variant carries. Absent in the panel -> absent in the finding (no null, no
    # default); legacy panels carry none of them, so their output is unchanged.
    if release_format:
        for key in ("result_type", "effect_allele", "cls"):
            value = variant.get(key)
            if value:
                finding[key] = value
        # Present and true only when the effect allele is the reference allele, so a
        # report never calls a genotype without the effect allele "the reference
        # genotype" for such an entry. Absent otherwise (no null), and absent when
        # either allele is unknown.
        if variant.get("result_type") == "discussion_prompt" and isinstance(variant.get("prompt"), dict):
            # DP-5, DP-6 (r217-F8): a discussion prompt carries its required prompt object, copied from the entry.
            finding["prompt"] = json.loads(json.dumps(variant["prompt"]))
        effect, reference = variant.get("effect_allele"), variant.get("reference_allele")
        if effect and reference and effect == reference:
            finding["effect_allele_is_reference"] = True
        # RD-71: the content fields are copied in every state; nothing is derived from the genotype. The panel's were
        # checked against the approved list before any finding was made (`check_panel_content`).
        for field in report_content.CONTENT_FIELDS:
            if field in variant:
                finding[field] = copy.deepcopy(variant[field])
    if report_content.unheld_carrier(finding):
        # D-F02, D-Q4: attached by rule to a detected copy of an approved carrier with no held frequency
        finding["caveats"].append(CAVEAT_REGISTRY["array_confirm"])
        finding["confidence"]["array_reliability"]["ppv_note"] = CAVEAT_REGISTRY["array_confirm"]
    return finding


def normalize_condition(condition, aliases):
    """Map a condition label to a canonical key for grouping."""
    if not condition:
        return None
    key = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", condition.strip().lower())).strip()
    for canonical, variants in aliases.items():
        if canonical.startswith("_"):
            continue
        norm_variants = {re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", v.lower())).strip() for v in variants}
        if key == canonical or key in norm_variants:
            return canonical
    return key


def load_aliases(path):
    if path and os.path.exists(path):
        with open(path) as fh:
            return json.load(fh)
    return {}


def compute_contradictions(findings, aliases=None):
    aliases = aliases or {}
    groups = {}
    display = {}
    for f in findings:
        key = normalize_condition(f["condition"], aliases)
        if key:
            groups.setdefault(key, []).append(f)
            display.setdefault(key, f["condition"])
    contradictions = []
    for key, fs in groups.items():
        if len(fs) < 2:
            continue
        stars = {(f["evidence"]["clinvar"] or {}).get("review_stars") for f in fs}
        assocs = {f["evidence"]["association"] for f in fs}
        sigs = {(f["evidence"]["clinvar"] or {}).get("significance") for f in fs}
        if len(stars) > 1 or len(assocs) > 1 or len(sigs) > 1:
            parts = []
            for f in fs:
                cv = f["evidence"]["clinvar"]
                if cv:
                    parts.append(f"{f['rsid']} carries a {cv['review_stars']}-star {cv['significance'].lower()} classification")
                else:
                    parts.append(f"{f['rsid']} has no ClinVar classification")
            contradictions.append({
                "contradiction_id": "c_" + hashlib.sha256(key.encode()).hexdigest()[:12],
                "finding_ids": [f["finding_id"] for f in fs],
                "kind": "overlapping_condition_mixed_evidence",
                "description": (f"Multiple variants are reported for the same condition ({display[key]}) with "
                                f"differing evidence: " + "; ".join(parts) + ". Both are reported as-is; they are not reconciled."),
            })
    return contradictions


def check_builds(panel, raw):
    """Refuse (BuildRefused) unless the panel is GRCh37 and any stated file build matches it.

    Returns (panel_build, input_build, build_basis).
    """
    panel_build = panel.get("genome_build") or SUPPORTED_BUILD
    file_build = raw["meta"].get("genome_build")
    if panel_build != SUPPORTED_BUILD or (file_build and file_build != panel_build):
        raise BuildRefused()
    if file_build:
        return panel_build, file_build, "file_statement"
    return panel_build, "unknown", "not_stated"


NEW_RESULT_TYPES = ("discussion_prompt", "pgx_gene")
RARE_CLASSES = ("ultra_rare", "rare")
RARITY_ORDER = ("ultra_rare", "rare", "low_frequency", "common", "unknown")
# PGX-21: the fixed caveats every gene result carries, after its state and strand caveats and rare_ppv.
PGX_FIXED_CAVEATS = ("prompt_scope", "pgx_limits", "pgx_population")


def pgx_tables(panel, pgx_variants):
    """PGX-4, DP-4: check the bijection between the pgx_gene marker entries and the gene tables of the panel.

    Every defining marker of a gene's T7 rows is exactly one panel entry of result type pgx_gene and that gene, a
    gene result owns its markers (no other entry carries one of its rsIDs) and the gene is in the closed registry
    (PGX-2). Raises ValueError otherwise; the panel is curated public data, so the message holds no private value."""
    tables = panel.get("pgx_genes") or {}
    by_gene = {}
    for v in pgx_variants:
        by_gene.setdefault(v["gene"], []).append(v)
    if set(by_gene) != set(tables):
        raise ValueError("pgx_gene entries and pgx_genes tables name different genes")
    other = {v["rsid"] for v in panel["variants"] if v.get("result_type") != "pgx_gene"}
    seen = {}
    for gene, variants in by_gene.items():
        if gene not in GENE_REGISTRY["pgx_gene"]:
            raise ValueError("%s: not a member of the pgx_gene registry" % gene)
        if tables[gene].get("copy_number"):
            # PGX-15, PGX-24 (r217-F4): a gene whose function depends on copy number or hybrid alleles is out of
            # scope; it is refused before assembly, never emitted as not_assayable over a measured result.
            raise ValueError("%s: a copy-number or hybrid-allele gene is out of scope and is refused" % gene)
        for row in tables[gene].get("t8") or []:
            if not isinstance(row, dict) or row.get("gene") != gene:
                raise ValueError("%s: a T8 row belongs to another gene or to none" % gene)  # r217-F2
        # r228 adjacent finding 1: the gene table's verified carrier functions (`allele_functions`, star name to the CPIC
        # function term) let a labelled marker assert No function only when every carrier has it (PGX-5, r228-C).
        markers, _defs, letters, _source = haplotype.allele_table(gene, tables[gene].get("t7") or [],
                                                                  tables[gene].get("allele_functions"))
        # r239-7 (PGX-7): an unresolved palindromic defining marker has no entry; every other T7 marker has exactly one
        unresolved = haplotype.unresolved_table(gene, markers, tables[gene].get("unresolved_markers"))
        rsids = [v["rsid"] for v in variants]
        if sorted(rsids) != sorted(m for m in markers if m not in unresolved) or len(set(rsids)) != len(rsids):
            raise ValueError("%s: the pgx_gene entries are not the T7 defining markers" % gene)
        for v in variants:
            if v["rsid"] in other or v["rsid"] in seen:
                raise ValueError("%s: defining marker %s belongs to another entry" % (gene, v["rsid"]))
            seen[v["rsid"]] = gene
            if v.get("effect_allele") != letters[v["rsid"]]:
                raise ValueError("%s %s: entry effect allele differs from T7" % (gene, v["rsid"]))
        if len({v["chromosome"] for v in variants}) != 1:
            raise ValueError("%s: defining markers on more than one chromosome" % gene)
    return tables, by_gene


def pgx_prompt(gene, table):
    """DP-5: the drug prompt of a gene result. The topic is a drug topic of the registry, and every pair row is a
    registered CPIC pair of this gene whose drug is registered and whose level A or B equals the registry row
    (DP-12, DP-18, PGX-3, Q-9; r217-F3); a duplicate row is an error. The drugs are ordered by level then name and
    capped at four (PGX-16), and cpic_level is the best level of the named drugs."""
    topic = prompts.TOPICS.get(table.get("topic_id"))
    if not isinstance(topic, dict) or topic.get("kind") != "drug":
        raise ValueError("%s: the topic is not a registered drug topic" % gene)
    pairs, seen = [], set()
    for p in table.get("pairs") or []:
        source, drug, level = p.get("source_id"), p.get("drug"), p.get("level")
        if source in seen:
            raise ValueError("%s: a second row for the pair %s" % (gene, source))
        seen.add(source)
        if (source != "cpic:%s-%s" % (gene.lower(), drug) or drug not in prompts.DRUGS or level not in haplotype.CPIC_LEVELS
                or prompts.CPIC_PAIRS.get(source) != {"gene": gene, "drug": drug, "level": level}):
            raise ValueError("%s: the pair %s is not a registered CPIC level A or B pair of this gene" % (gene, source))
        pairs.append(p)
    drugs, _more = haplotype.ordered_drugs(pairs)
    if not drugs:
        raise ValueError("%s: no CPIC level A or B pair names a drug" % gene)
    levels = sorted({p["level"] for p in pairs if p.get("drug") in drugs})
    return {"kind": "drug", "topic_id": table["topic_id"], "basis": "cpic",
            "source_ids": sorted({p["source_id"] for p in pairs if p.get("drug") in drugs}),
            "cpic_level": levels[0], "drugs": drugs}


def assemble_pgx_gene(gene, variants, marker_findings, table, manifest_source):
    """One pgx_gene finding (PGX-4, PGX-5) from the annotated defining markers of one gene."""
    calls = {}
    for v, mf in zip(variants, marker_findings):
        calls[v["rsid"]] = {"state": mf["state"], "zygosity": mf["call"].get("zygosity"),
                            "strand": mf["call"].get("strand", v.get("strand", "forward"))}
    chrom = variants[0]["chromosome"]
    # r260 (F-03, PGX-8): a haplotype gene states its superset map as an object (`{}` is allowed): a table that never
    # went through the build gate cannot change a finding by a missing, null or non-object map
    if GENE_REGISTRY["pgx_gene"][gene] == "haplotype" and not isinstance(table.get("superset_alleles"), dict):
        raise ValueError("%s: a haplotype gene table states superset_alleles as an object" % gene)
    result = haplotype.call_gene(gene, GENE_REGISTRY["pgx_gene"][gene], table.get("t7") or [], calls,
                                 table.get("t8") or [], chromosome=chrom, allele_functions=table.get("allele_functions"),
                                 superset_alleles=table.get("superset_alleles"),
                                 unresolved_markers=table.get("unresolved_markers"))
    state, pgx = result["state"], result["pgx"]
    if state == "detected" and pgx["phasing"] == "unphased_ambiguous" and not pgx["alleles_detected"]:
        # PGX-20 PGF-02u (r224-D-D3): the drugs actionable in every consistent reading, only when there are some.
        drugs = haplotype.ambiguous_drugs(gene, table.get("t7") or [], result["consistent_diplotypes"],
                                          table.get("pairs") or [])
        if drugs:
            pgx["ambiguous_drugs"] = drugs
    detected = {m["rsid"] for m in pgx["defining_markers"] if m["state"] == "detected"}
    rarities = [mf["confidence"]["array_reliability"]["rarity_class"]
                for v, mf in zip(variants, marker_findings) if v["rsid"] in detected]
    rc = min(rarities, key=RARITY_ORDER.index) if rarities else "unknown"
    # PGX-18: a detected rare or ultra-rare allele of the new type carries rare_ppv without a ClinVar record.
    ppv = CAVEAT_REGISTRY["rare_ppv"] if state == "detected" and rc in RARE_CLASSES else None
    unresolved = any(m["state"] == "covered_uninterpretable" and calls[m["rsid"]]["strand"] == "ambiguous"
                     for m in pgx["defining_markers"])
    caveat_keys = ["array_limits"]
    if state in ("not_covered", "covered_nocall", "covered_uninterpretable", "not_assayable"):
        caveat_keys.append({"not_covered": "not_covered", "covered_nocall": "no_call",
                            "covered_uninterpretable": "uninterpretable", "not_assayable": "not_assayable"}[state])
    if unresolved:
        caveat_keys.append("strand_ambiguous")
    if any(calls[r]["strand"] == "resolved" for r in calls):
        caveat_keys.append("strand_resolved")
    if ppv:
        caveat_keys.append("rare_ppv")
    caveat_keys += list(PGX_FIXED_CAVEATS)
    if gene == "G6PD":
        caveat_keys.append("g6pd_scope")
    if gene == "DPYD":
        caveat_keys.append("dpyd_coverage")  # r224 D-D1: the coverage fact of a detection-only gene
    if gene == "TPMT":
        caveat_keys.append("tpmt_coverage")  # r246 D-4: the unread marker rs1800462, in every state
    levels = [mf["confidence"]["annotation_mapping"]["level"] for mf in marker_findings
              if mf["coverage"]["state"] == "covered"]
    basis = ["%s: %s" % (v["rsid"], b) for v, mf in zip(variants, marker_findings)
             for b in mf["confidence"]["annotation_mapping"]["basis"]]
    references = []
    for mf in marker_findings:
        for ref in mf["references"]:
            if ref not in references:
                references.append(ref)
    position = min(v["position"] for v in variants)
    finding = {
        "finding_id": finding_id(None, gene, chrom, position),
        "rsid": None,
        "probe_id": None,
        "chromosome": chrom,
        "position": position,
        "gene": gene,
        "condition": None,
        "assayability": "not_assayable" if state == "not_assayable" else "snp",
        "coverage": {"state": "covered" if any(mf["coverage"]["state"] == "covered" for mf in marker_findings)
                     else "not_covered", "source": manifest_source},
        "call": {"state": "not_applicable"},
        "confidence": {
            "annotation_mapping": {"level": "medium" if "medium" in levels else "high", "basis": basis},
            "array_reliability": {"rarity_class": rc, "ppv_note": ppv},
        },
        "evidence": {"clinvar": None, "snpedia": None, "association": "none"},
        "state": state,
        "caveats": [CAVEAT_REGISTRY[k] for k in caveat_keys],
        "references": references,
        "result_type": "pgx_gene",
        "prompt": pgx_prompt(gene, table),
        "pgx": pgx,
    }
    if "explanation" in table:  # RD-34, RD-71: the gene's own explanation, in every state
        finding["explanation"] = copy.deepcopy(table["explanation"])
    return finding


def check_panel_content(panel, merges, approved=None):
    """RD-71, RD-84: the content of the panel in use, checked again, because stage 2 makes its calls from the panel's own
    locus and a panel can be changed after its build. Every carried field equals what the approved list gives for that
    entry at that locus, or PanelRefused. `approved` is the loaded list; None reads the shipped one, only when the panel
    carries content. A panel that lacks a field the list gives is accepted."""
    variants, tables = panel["variants"], panel.get("pgx_genes") or {}
    carried = report_content.CONTENT_FIELDS
    if not report_content._field_inside([variants, tables]):
        return
    try:
        report_content._refuse_renamed(variants, merges)  # R316-1
        if approved is None:
            approved = report_content.load_list()
        parts = [([v], {}, v) for v in variants]
        parts += [([], {gene: table}, table) for gene, table in tables.items() if isinstance(table, dict)]
        for entries, genes, carrier in parts:
            try:
                report_content.check_preloaded(entries, genes, approved)
            except report_content.ContentError as exc:
                fields = ", ".join(field for field in carried if field in carrier)
                raise report_content.ContentError("%s (content: %s)" % (exc, fields or "in a row")) from None
    except report_content.ContentError as exc:
        raise PanelRefused("%s; build the panel again" % exc) from None


def build_findings(raw_path, panel, aliases=None, approved=None):
    merges = panel.get("merges", {}) or {}
    raw = parse_ancestry(raw_path)
    panel_build, input_build, build_basis = check_builds(panel, raw)
    check_panel_content(panel, merges, approved)
    for v in panel["variants"]:
        # RD-86: a listed trait without its approved population record is refused before any finding is made
        problem = report_content.population_record_problem(v, panel_build)
        if problem:
            raise PanelRefused(report_content.population_record_message("trait %s" % v["rsid"], problem))
    raw["by_canon"] = {}
    for r in raw["rows"].values():
        raw["by_canon"].setdefault(merges.get(r["rsid"], r["rsid"]), r)
    sex = infer_sex(raw)
    # Ticket 2D: a panel is in release format when any variant carries
    # result_type. Release documents are schema_version 1.2.0 and copy the
    # curated report fields; legacy panels stay 1.1.0 and byte-identical.
    release_format = any("result_type" in v for v in panel["variants"])
    pgx_variants = [v for v in panel["variants"] if v.get("result_type") == "pgx_gene"]
    if pgx_variants or panel.get("pgx_genes"):
        # PGX-4: the defining markers of one gene become one gene result, in the place of its first marker.
        manifest_source = "raw file manifest"
        if raw["meta"].get("array_version"):
            manifest_source = f"AncestryDNA {raw['meta']['array_version']} file manifest"
        try:
            tables, by_gene = pgx_tables(panel, pgx_variants)
            findings = []
            for v in panel["variants"]:
                if v.get("result_type") != "pgx_gene":
                    findings.append(annotate_variant(v, raw, merges, sex, panel_build, release_format))
                elif v is by_gene[v["gene"]][0]:
                    markers = by_gene[v["gene"]]
                    marker_findings = [annotate_variant(m, raw, merges, sex, panel_build, release_format)
                                       for m in markers]
                    findings.append(assemble_pgx_gene(v["gene"], markers, marker_findings, tables[v["gene"]],
                                                      manifest_source))
        except PanelRefused:
            raise
        except ValueError as exc:
            # the caller's and the table checks' messages name curated public values only
            raise PanelRefused(str(exc)) from None
    else:
        findings = [annotate_variant(v, raw, merges, sex, panel_build, release_format)
                    for v in panel["variants"]]
    provenance = {
        "input_hash": sha256_file(raw_path),
        "array_version": raw["meta"].get("array_version") or "unknown",
        "converter_version": raw["meta"].get("converter_version"),
        "genome_build": panel_build,
        "input_build": input_build,
        "build_basis": build_basis,
        "strand": "forward",
        "inferred_sex": sex,
        "manifest_row_count": raw["row_count"],
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "pipeline_version": PIPELINE_VERSION,
        "annotation_snapshots": panel.get("sources", []),
    }
    # DP-6: a document that carries a finding of a new result type declares 1.3.0; every other document keeps
    # its version byte for byte.
    # RD-72: 1.4.0 exactly when a finding holds a content field
    if any(field in f for f in findings for field in report_content.CONTENT_FIELDS):
        version = report_content.SCHEMA_VERSION
    elif any(f.get("result_type") in NEW_RESULT_TYPES for f in findings):
        version = "1.3.0"
    else:
        version = "1.2.0" if release_format else "1.1.0"
    return {
        "schema_version": version,
        "provenance": provenance,
        "findings": findings,
        "contradictions": compute_contradictions(findings, aliases),
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description="Annotate an AncestryDNA raw file into findings.json.")
    ap.add_argument("raw")
    ap.add_argument("panel")
    ap.add_argument("-o", "--out", help="output path (default: stdout)")
    ap.add_argument("--aliases", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "condition_aliases.json"))
    args = ap.parse_args(argv)

    with open(args.panel) as fh:
        panel = json.load(fh)
    try:
        doc = build_findings(args.raw, panel, load_aliases(args.aliases))
    except BuildRefused:
        print(BUILD_REFUSED_MESSAGE, file=sys.stderr)
        return 2
    except PanelRefused as exc:
        print(f"error: panel refused: {exc}; no output was written", file=sys.stderr)
        return 2
    text = json.dumps(doc, indent=2)

    try:
        import jsonschema
        schema_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "schema", "findings.schema.json")
        with open(schema_path) as fh:
            schema = json.load(fh)
        jsonschema.Draft202012Validator(schema).validate(doc)
        print("findings.json validates against schema", file=sys.stderr)
    except ImportError:
        pass
    except Exception as exc:  # noqa: BLE001
        print(f"WARNING: findings.json failed schema validation: {exc}", file=sys.stderr)

    if args.out:
        with open(args.out, "w") as fh:
            fh.write(text + "\n")
        print(f"wrote {args.out}")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
