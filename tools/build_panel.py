# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 ctkolb
"""ETL: build an enriched panel snapshot from curated targets + public sources.

Curation (which variants to report, and their gene/condition) lives in the
targets file. Coordinates/alleles come from dbSNP, evidence from ClinVar and
gnomAD, trait evidence from GWAS Catalog, and an optional SNPedia signal. All
joins happen at build time, so Stage 2 needs no network.

    python tools/build_panel.py \
        --targets data/targets.sample.json \
        --clinvar fixtures/sources/clinvar.sample.tsv \
        --gnomad  fixtures/sources/gnomad.sample.vcf \
        -o data/panel.sample.json

With --dbsnp, targets need not carry coordinates/alleles at all:

    python tools/build_panel.py --targets data/targets.traits.json \
        --dbsnp dbsnp.vcf.gz --gwas gwas.tsv --clinvar variant_summary.txt.gz \
        -o data/panel.traits.json

Association strength (option C) is taken from the target when given, otherwise
derived: ClinVar review stars for medical findings, GWAS study count for traits.

Real inputs (see README for current URLs):
    ClinVar  variant_summary.txt.gz          (GRCh37 rows)
    gnomAD   exomes/genomes VCF (GRCh37)
    dbSNP    GRCh37 VCF (GCF_000001405.25) or a normalized TSV
    dbSNP    RsMergeArch (old->new rsID map)
    GWAS     associations TSV
    SNPedia  rsid<TAB>magnitude
"""
import argparse
import gzip
import json
import os
import re
import sys
from collections import defaultdict

import content as report_content
import evidence
import prompts

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "stage2"))
import haplotype  # noqa: E402  (the pure T7/T8 grammar and caller of stage2; no I/O)


# Ticket 2D: the result_type vocabulary and the only allowed (category,
# result_type) pairs (INV-06). Shared with tests/test_release_panel.py's checkers.
RESULT_TYPES = ("trait", "carrier_status", "risk_association", "discussion_prompt", "pgx_gene")
VALID_RESULT_PAIRS = (("trait", "trait"), ("carrier", "carrier_status"),
                      ("carrier", "risk_association"),
                      # DP-3: the two new pairs, and no other.
                      ("prompt", "discussion_prompt"), ("pgx", "pgx_gene"))
CATEGORIES = tuple(dict.fromkeys(c for c, _rt in VALID_RESULT_PAIRS))
# DP-3/DP-5: the result types whose evidence is a named guideline or a CPIC pair, never a tier.
NEW_RESULT_TYPES = ("discussion_prompt", "pgx_gene")
# The categories of the new pairs; an entry of one always declares its result_type.
NEW_CATEGORIES = tuple(c for c, rt in VALID_RESULT_PAIRS if rt in NEW_RESULT_TYPES)


def open_any(path):
    # utf-8-sig strips a leading byte-order mark so the first header name is
    # never corrupted; it is a no-op for files without a BOM.
    if path.endswith(".gz"):
        return gzip.open(path, "rt", encoding="utf-8-sig")
    return open(path, encoding="utf-8-sig")


def norm(name):
    return name.strip().lower()


def normalize_chromosome(value):
    v = (value or "").strip()
    if v.lower().startswith("chr"):
        v = v[3:]
    return {"23": "X", "24": "Y", "25": "PAR", "26": "MT", "M": "MT"}.get(v, v)


# Star/significance/condition logic lives in tools/evidence.py. The public names
# are the same objects there, so identity holds across the modules.
review_stars = evidence.review_stars
norm_cond = evidence.norm_cond
condition_matches = evidence.condition_matches
sig_rank = evidence.sig_rank


def _col(row, idx, *names):
    for n in names:
        i = idx.get(norm(n))
        if i is not None and i < len(row):
            return row[i]
    return ""


def load_clinvar(path, release, conditions=None, aliases=None):
    """Return {rsid: {significance, review_stars, review_status_text,
    source_version, phenotype}}.

    Keeps every GRCh37 row per rsID and picks one with evidence.select_clinvar,
    using conditions[rsid] (a {rsid: condition} map) when given. Old files with
    no PhenotypeList column still load (phenotype "").
    """
    if aliases is None:
        aliases = evidence.load_aliases()
    conditions = conditions or {}
    rows_by_rsid = defaultdict(list)
    with open_any(path) as fh:
        header = fh.readline().rstrip("\n").lstrip("#").split("\t")
        idx = {norm(name): i for i, name in enumerate(header)}
        for line in fh:
            if not line.strip() or line.startswith("#"):
                continue
            row = line.rstrip("\n").split("\t")
            rs = _col(row, idx, "RS# (dbSNP)", "RS#(dbSNP)", "RS#")
            if not rs or rs in ("-1", "."):
                continue
            rsid = rs if rs.startswith("rs") else f"rs{rs}"
            assembly = _col(row, idx, "Assembly")
            if assembly and not assembly.startswith("GRCh37"):
                continue
            status = _col(row, idx, "ReviewStatus", "Review Status")
            rows_by_rsid[rsid].append({
                "sig": _col(row, idx, "ClinicalSignificance", "Clinical Significance"),
                "review": status,
                "phenotype": _col(row, idx, "PhenotypeList"),
            })
    out = {}
    for rsid, rows in rows_by_rsid.items():
        best = evidence.select_clinvar(rows, conditions.get(rsid), aliases)
        if not best:
            continue
        out[rsid] = {
            "significance": best["sig"],
            "review_stars": evidence.review_stars(best["review"]),
            "review_status_text": best["review"],
            "source_version": f"ClinVar {release}",
            "phenotype": best.get("phenotype") or "",
        }
    return out


def _af_text(info):
    """The first AF value of an INFO field as written, or None."""
    for kv in info.split(";"):
        if kv.startswith("AF=") or kv.startswith("AF:"):
            val = kv.split("=", 1)[-1] if "=" in kv else kv.split(":", 1)[-1]
            return val.split(",")[0]
    return None


def parse_af(info):
    val = _af_text(info)
    if val is None:
        return None
    try:
        return float(val)
    except ValueError:
        return None


def _info_dataset(info):
    """The dataset that a row of the gnomAD input names (INFO key DATASET: exome or genome), or None. A row that
    writes the key more than once names no single dataset (D11)."""
    attributes = (part.partition("=") for part in info.split(";"))
    values = [value if separator else None for key, separator, value in attributes if key == "DATASET"]
    return values[0] if len(values) == 1 else None


def load_gnomad(path):
    out = {}
    with open_any(path) as fh:
        for line in fh:
            if line.startswith("##") or line.startswith("#CHROM"):
                continue
            parts = line.rstrip("\n").split("\t")
            if len(parts) < 8:
                continue
            vid, alt = parts[2], parts[4]
            if vid in (".", "") or alt in (".", ""):
                continue
            # "af" goes into the panel; the rest is held for the check of RD-28 and is written nowhere
            out[vid] = {"af": parse_af(parts[7]), "af_text": _af_text(parts[7]),
                        "variant": "%s-%s-%s-%s" % (parts[0], parts[1], parts[3], alt.split(",")[0]),
                        "dataset": _info_dataset(parts[7])}
    return out


def load_merges(path, direction="high-to-low"):
    """Parse dbSNP RsMergeArch into {old_rsid: new_rsid}."""
    merges = {}
    with open_any(path) as fh:
        for line in fh:
            if not line.strip() or line.startswith("#"):
                continue
            parts = line.rstrip("\n").split("\t")
            if len(parts) < 2:
                continue
            a, b = parts[0].strip(), parts[1].strip()
            try:
                a, b = int(a), int(b)
            except ValueError:
                continue
            old, new = (a, b) if direction == "high-to-low" else (b, a)
            merges[f"rs{old}"] = f"rs{new}"
    return merges


def load_dbsnp(path, wanted):
    """Return {rsid: {chromosome, position, reference_allele, alternate_allele}}.

    Accepts a dbSNP VCF (GRCh37) or a normalized TSV. Only rsIDs in `wanted`
    are retained, so a multi-GB VCF can be streamed cheaply.
    """
    out = {}
    vcf = ".vcf" in path
    with open_any(path) as fh:
        first = fh.readline()
        if vcf:
            for line in _vcf_lines(first, fh):
                parts = line.rstrip("\n").split("\t")
                if len(parts) < 5:
                    continue
                chrom, pos, ids, ref, alt = parts[0], parts[1], parts[2], parts[3], parts[4]
                if ids in (".", ""):
                    continue
                for rid in ids.split(";"):
                    if rid in wanted:
                        alts = alt.split(",")
                        out[rid] = {"chromosome": normalize_chromosome(chrom), "position": int(pos),
                                    "reference_allele": ref, "alternate_allele": alts[0],
                                    "alternate_alleles": alts}
        else:
            header = first.rstrip("\n").lstrip("#").split("\t")
            idx = {norm(n): i for i, n in enumerate(header)}
            for line in fh:
                if not line.strip() or line.startswith("#"):
                    continue
                row = line.rstrip("\n").split("\t")
                rsid = _col(row, idx, "rsid", "rs#", "id")
                if not rsid or (wanted and rsid not in wanted):
                    continue
                pos = _col(row, idx, "position", "pos")
                singular = _col(row, idx, "alternate_allele", "alt")
                listed = _col(row, idx, "alternate_alleles")
                if listed:
                    alts = [a for a in listed.split(",") if a]
                else:
                    alts = [singular] if singular else []
                out[rsid] = {
                    "chromosome": normalize_chromosome(_col(row, idx, "chromosome", "chrom", "chr")),
                    "position": int(pos) if pos.isdigit() else None,
                    "reference_allele": _col(row, idx, "reference_allele", "ref"),
                    "alternate_allele": singular,
                    "alternate_alleles": alts,
                }
    return out


def _vcf_lines(first, fh):
    if first.startswith("#"):
        yield from fh
    else:
        yield first
        yield from fh


GWAS_SNP_COLS = ("SNPS", "SNP", "SNP_ID_CURRENT", "SNP_ID")
GWAS_STUDY_COLS = ("PUBMEDID", "STUDY ACCESSION", "STUDY_ID")


def load_gwas(path, wanted):
    """Return {rsid: distinct_study_count} from a GWAS Catalog associations TSV."""
    studies = defaultdict(set)
    with open_any(path) as fh:
        header = fh.readline().rstrip("\n").lstrip("#").split("\t")
        idx = {norm(n): i for i, n in enumerate(header)}
        for rownum, line in enumerate(fh):
            if not line.strip():
                continue
            row = line.rstrip("\n").split("\t")
            snps = _col(row, idx, *GWAS_SNP_COLS)
            if not snps:
                continue
            study = _col(row, idx, *GWAS_STUDY_COLS) or f"row{rownum}"
            for rsid in (s.strip() for s in snps.replace(";", " ").replace(" x ", " ").split()):
                if rsid and (not wanted or rsid in wanted):
                    studies[rsid].add(study)
    return {rsid: len(s) for rsid, s in studies.items()}


def load_gwas_studies(path, wanted):
    """Return {rsid: [(study_id, trait_text), ...]}.

    Deduplicated on the pair, in file order. The trait comes from the
    DISEASE/TRAIT column (case-insensitive; "" when absent); the study id uses
    the existing GWAS_STUDY_COLS fallback.
    """
    out = {}
    seen = defaultdict(set)
    with open_any(path) as fh:
        header = fh.readline().rstrip("\n").lstrip("#").split("\t")
        idx = {norm(n): i for i, n in enumerate(header)}
        for rownum, line in enumerate(fh):
            if not line.strip():
                continue
            row = line.rstrip("\n").split("\t")
            snps = _col(row, idx, *GWAS_SNP_COLS)
            if not snps:
                continue
            study = _col(row, idx, *GWAS_STUDY_COLS) or f"row{rownum}"
            trait = _col(row, idx, "DISEASE/TRAIT")
            for rsid in (s.strip() for s in snps.replace(";", " ").replace(" x ", " ").split()):
                if rsid and (not wanted or rsid in wanted):
                    pair = (study, trait)
                    if pair not in seen[rsid]:
                        seen[rsid].add(pair)
                        out.setdefault(rsid, []).append(pair)
    return out


def load_snpedia(path):
    """Return {rsid: {"magnitude": m}}. Accepts TSV (rsid<TAB>magnitude) or JSON."""
    out = {}
    if path.endswith(".json"):
        with open(path) as fh:
            obj = json.load(fh)
        for rsid, val in obj.items():
            if rsid.startswith("_"):
                continue
            mag = val.get("magnitude") if isinstance(val, dict) else val
            out[rsid] = {"magnitude": mag}
        return out
    with open_any(path) as fh:
        for line in fh:
            if not line.strip() or line.startswith("#"):
                continue
            parts = line.rstrip("\n").split("\t")
            if len(parts) < 2:
                continue
            try:
                mag = int(float(parts[1]))
            except ValueError:
                continue
            out[parts[0].strip()] = {"magnitude": mag}
    return out


def assoc_from_clinvar(cv):
    """Thin wrapper over evidence.clinvar_tier taking a ClinVar record dict."""
    if not cv:
        return None
    return evidence.clinvar_tier(cv.get("significance"), cv.get("review_stars"))


def assoc_from_gwas(n):
    """Thin wrapper over evidence.gwas_tier."""
    return evidence.gwas_tier(n)


def refuse_draft(targets):
    """A targets file carrying a top-level `draft` marker is a candidate list for review
    (see tools/suggest_targets.py), not a curated file: refuse it until a person removes
    the marker. The refusal is the key's presence, whatever its value."""
    if "draft" in targets:
        raise ValueError("the targets file is marked draft (a candidate list for review); a person "
                         "must curate it and remove the draft marker before build-panel will use it")


# RC-1.2 (v0.5.0 S2 BUILD #5): the strand of a release-format entry. `ambiguous` is never built; `resolved` marks a
# palindromic marker whose orientation the curation document resolved (its evidence side and data side are checked
# against the strand resolution table of docs/panel-curation.md, which the build does not read); the build refuses
# what it can see: a non-SNP, a chromosome outside 1 to 22, a disease association, a pair that is not palindromic
# or that does not hold the effect allele, or no dbSNP record.
ENTRY_STRANDS = ("forward", "resolved")
_AUTOSOMES = tuple(str(n) for n in range(1, 23))
_PALINDROMIC_PAIRS = (frozenset("AT"), frozenset("CG"))


def refuse_nested_key_values(target_list):
    """`condition` and `effect_allele` identify an entry: a list or an object is refused before anything is read."""
    for t in target_list:
        for part in ("condition", "effect_allele"):
            if isinstance(t.get(part), (list, dict)):
                raise ValueError(f"{t.get('rsid') or t.get('gene')}: {part} is a list or an object")


def refuse_entry_route(t, label):
    """RC-6.2: the optional evidence route of a trait entry. `route` is `gwas` or `non_gwas`; `non_gwas` carries the
    number of independent non-GWAS groups of the T6 checker as `non_gwas_groups`; nothing else carries it."""
    route, groups = t.get("route"), t.get("non_gwas_groups")
    if route is None:
        if "route" in t or "non_gwas_groups" in t:
            raise ValueError(f"{label}: route and non_gwas_groups need a route of 'gwas' or 'non_gwas'")
        return
    if route not in evidence.ROUTES:
        raise ValueError(f"route {route!r} of {label} is not 'gwas' or 'non_gwas'")
    if t.get("category") != "trait" or t.get("result_type") != "trait":
        raise ValueError(f"the {route} route of {label} is for a trait entry")
    if route == "non_gwas":
        if isinstance(groups, bool) or not isinstance(groups, int) or groups < 0:
            raise ValueError(f"the non_gwas route of {label} needs a non_gwas_groups count of zero or more")
    elif "non_gwas_groups" in t:
        raise ValueError(f"non_gwas_groups of {label} belongs to the non_gwas route")


def refuse_entry_strand(t, v, label):
    strand = t.get("strand", "forward")
    if strand not in ENTRY_STRANDS:
        raise ValueError(f"strand {strand!r} of {label} is not 'forward' or 'resolved'")
    # S2 FIX r211 F3 (RC-1.2, RC-1.3, Q-8): the pair the entry reads at its dbSNP placement (the reference letter with
    # the alternate the entry reads) decides; a palindromic pair builds only as `resolved`, whose evidence side and
    # data side the curation checker verifies in the Strand resolution table.
    read_pair = frozenset((v.get("reference_allele"), v.get("alternate_allele")))
    if strand == "forward" and read_pair in _PALINDROMIC_PAIRS:
        raise ValueError(f"palindromic placement {'/'.join(sorted(read_pair))} of {label} builds only with strand "
                         f"'resolved' and a strand resolution row recording both RC-1 gates, not 'forward'")
    if strand == "resolved":
        ref, alts = v.get("reference_allele"), v.get("alternate_alleles") or []
        pair = frozenset((ref, alts[0])) if ref and len(alts) == 1 else None
        if (t.get("assayability") != "snp" or t.get("result_type") == "disease_association"
                or v.get("chromosome") not in _AUTOSOMES or pair not in _PALINDROMIC_PAIRS
                or t.get("effect_allele") not in pair):
            raise ValueError(f"resolved strand of {label} requires a palindromic SNP on chromosome 1 to 22 whose "
                             f"dbSNP alleles hold the effect allele")


def _check_superset_map(gene, value, defs):
    """F-03 (PGX-8): the superset map of a PGx table is an object of allele-name strings; each value names an allele of
    the same table (`defs`). `{}` is allowed. The messages name the gene and never print the offending value."""
    if not isinstance(value, dict):
        raise ValueError(f"{gene}: superset_alleles must be an object (an explicit empty object is allowed)")
    for name, base in value.items():
        if not isinstance(name, str) or not isinstance(base, str):
            raise ValueError(f"{gene}: superset_alleles maps allele-name strings to allele-name strings")
        if base not in defs:
            raise ValueError(f"{gene}: a superset allele names a parent that is not an allele of this table")


def check_pgx_tables(pgx, target_list):
    """docs/pharmacogenomics.md PGX-22, PGX-2, PGX-3, PGX-13 (build r230): the curated PGx tables file against the
    release targets, so a curation error fails at build time. `pgx` is {"genes": {gene: table}}; a table holds
    `topic_id`, `copy_number`, `pairs`, `t7`, `t8`, `allele_functions`, `superset_alleles` (r239-1; required for a haplotype gene, r255, an explicit `{}` is allowed) and, optionally,
    `unresolved_markers` (r239-7: defining markers with no entry, PGX-7).
    Every pgx_gene entry's gene has a table and every table has entries; the T7 rows pass the table reader (grammar,
    orientation tokens, license, label and source-name rules, verified carrier functions); the entries are exactly the
    T7 markers that are not unresolved, with the T7 letters; a single-class gene has no T8 row and its markers are independent; every pair, topic
    and actionable drug is a registered one of this gene. Raises ValueError with curated public values only."""
    genes = (pgx or {}).get("genes")
    if not isinstance(genes, dict):
        raise ValueError("the PGx tables file has no genes map")
    entries = {}
    for t in target_list:
        if t.get("result_type") == "pgx_gene":
            entries.setdefault(t.get("gene"), []).append(t)
    for gene in entries:
        if gene not in genes:
            raise ValueError(f"the pgx_gene entries of {gene}: the gene has no table in the PGx tables file")
    for gene, table in genes.items():
        if gene not in entries:
            raise ValueError(f"the PGx table of {gene} has no pgx_gene entry")
        if not prompts.gene_in_registry(gene, "pgx_gene"):
            raise ValueError(f"{gene} is not in the pgx_gene gene registry")
        if not isinstance(table, dict):
            raise ValueError(f"{gene}: the PGx table must be a JSON object")
        for key, name in (("t7", "T7"), ("t8", "T8"), ("pairs", "pairs")):
            rows = table.get(key)
            if rows is not None and (not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows)):
                raise ValueError(f"{gene}: the {name} rows must be a list of objects")
        if table.get("copy_number") is not False:
            raise ValueError(f"{gene}: a copy-number or hybrid-allele gene is out of scope (copy_number must be false)")
        cls = prompts.GENE_REGISTRY["pgx_gene"][gene]
        try:
            markers, defs, letters, _source = haplotype.allele_table(gene, table.get("t7") or [],
                                                                      table.get("allele_functions"))
            if cls == "single" and table.get("t8"):
                raise ValueError(f"{gene}: a single-marker gene has no T8 row (PGX-13)")
            # r255 (sheet 3(e), F12): a haplotype gene states its superset map (an explicit `{}` is allowed), so a table that
            # forgets it is refused here and not called as if no source allele carries the tested letters plus untested ones
            if cls == "haplotype" and "superset_alleles" not in table:
                raise ValueError(f"{gene}: a haplotype gene table states superset_alleles (an explicit empty map is allowed)")
            # r260 (F-03): a stated map is an object of allele-name strings whose values name an allele of the same table
            # (null, a list or a string is not an empty map); the messages name the gene and print no value
            if "superset_alleles" in table:
                _check_superset_map(gene, table["superset_alleles"], defs)
            # the caller's own checks of the class and the T8 rows, on no calls
            haplotype.call_gene(gene, cls, table.get("t7") or [], {}, table.get("t8") or [],
                                allele_functions=table.get("allele_functions"),
                                superset_alleles=table.get("superset_alleles"),
                                unresolved_markers=table.get("unresolved_markers"))
            # r239-7 (PGX-7): an unresolved palindromic defining marker has no entry
            unresolved = haplotype.unresolved_table(gene, markers, table.get("unresolved_markers"))
        except ValueError as exc:
            raise ValueError(f"PGx table of {gene}: {exc}") from None
        rsids = [t.get("rsid") for t in entries[gene]]
        if sorted(rsids) != sorted(m for m in markers if m not in unresolved) or len(set(rsids)) != len(rsids):
            raise ValueError(f"{gene}: the pgx_gene entries are not the T7 defining markers")
        for t in entries[gene]:
            if t.get("effect_allele") != letters[t["rsid"]]:
                raise ValueError(f"{gene} {t['rsid']}: the entry effect allele differs from T7")
        topic_id = table.get("topic_id")
        topic = prompts.TOPICS.get(topic_id) if isinstance(topic_id, str) else None
        if not isinstance(topic, dict) or topic.get("kind") != "drug":
            raise ValueError(f"{gene}: the topic of the table is not a registered drug topic")
        seen = set()
        for p in table.get("pairs") or []:
            source, drug, level = p.get("source_id"), p.get("drug"), p.get("level")
            if (source in seen or source != f"cpic:{gene.lower()}-{drug}" or drug not in prompts.DRUGS
                    or level not in haplotype.CPIC_LEVELS
                    or prompts.CPIC_PAIRS.get(source) != {"gene": gene, "drug": drug, "level": level}):
                raise ValueError(f"{gene}: the pair {source} is not a registered CPIC level A or B pair of this gene")
            seen.add(source)
        paired = {p["drug"] for p in table.get("pairs") or []}
        for row in table.get("t7") or []:
            drugs = row.get("actionable_drugs")
            listed = [] if drugs == "-" else str(drugs).split(",")
            if len(set(listed)) != len(listed):
                raise ValueError(f"{gene} {row.get('rsid')}: a T7 row lists unique actionable drugs only (a medicine "
                                 f"is repeated)")
            for drug in listed:
                if drug not in prompts.DRUGS or drug not in paired:
                    raise ValueError(f"{gene} {row.get('rsid')}: actionable drug {drug!r} is not a registered drug "
                                     f"of a pair of this gene")


STAGED_ENTRY_KEYS = ("rsid", "gene", "condition", "category", "result_type", "effect_allele", "assayability", "strand")
_STAGED_ALLELES = {"snp": ("A", "C", "G", "T"), "indel": ("I", "D")}
_STAGED_EVIDENCE_RECORD_RE = re.compile(r"clinvar:rcv:RCV[0-9]{9}")


def _check_staged_rsid(entry, what):
    """r240 item 3 (review findings Sol F5, Luna F1): the `rsid` of a staged entry has the exact identifier grammar of
    the repository (`rs` and ASCII digits, no padding, no newline, a string). The refusal names the field and does not
    print the rejected value. Runs before the value is hashed or compared."""
    if "rsid" in entry and not prompts.identifier_ok("rsid", entry["rsid"]):
        raise ValueError(f"{what} has an invalid rsID in its rsid field (rs and digits only)")


def _check_staged_entry_fields(entry):
    """r240 item 3: the assayability, effect allele and strand of a staged entry, after its keys are known to be
    present. The effect allele is a base for `snp` and `I` or `D` for `indel`; the strand is `forward` or `resolved`.
    Refusals name the field, never print the rejected value."""
    label = entry["rsid"]
    assay = entry["assayability"]
    if not isinstance(assay, str) or assay not in _STAGED_ALLELES:
        raise ValueError(f"{label}: the assayability of a staged entry is 'snp' or 'indel'")
    allele = entry["effect_allele"]
    if not isinstance(allele, str) or allele not in _STAGED_ALLELES[assay]:
        raise ValueError(f"{label}: the effect allele of a staged entry is not valid for its assayability")
    strand = entry["strand"]
    if not isinstance(strand, str) or strand not in ENTRY_STRANDS:
        raise ValueError(f"{label}: the strand of a staged entry is 'forward' or 'resolved'")


STAGED_PGX_KEYS = ("note", "variants", "pgx", "build_inputs", "provenance")


def merge_staged_pgx(targets, evidence_file, staged):
    """Owner ruling D1 (build r231): the one S4 merge of the staged PGx data file. The staged file holds the curated
    pgx_gene entries (`variants`, targets format), their tables (`pgx`, the block this build reads from the curated
    evidence file), the per-marker build inputs and the provenance; the shipped release build does not read it (DP-33).
    Returns new (targets, evidence file) objects: the staged entries appended after the release entries, and the staged
    tables as the evidence file's `pgx` block, checked against the merged entries and the registries
    (`check_pgx_tables`). The inputs are not changed. Raises ValueError with curated public values only."""
    if not isinstance(staged, dict) or not isinstance(targets, dict) or not isinstance(evidence_file, dict):
        raise ValueError("the staged PGx file, the targets and the evidence file must be JSON objects")
    unknown = sorted(set(staged) - set(STAGED_PGX_KEYS))
    if unknown:
        raise ValueError(f"the staged PGx file has unknown keys: {', '.join(unknown)}")
    entries = staged.get("variants")
    if not isinstance(entries, list) or not entries:
        raise ValueError("the staged PGx file has no entries")
    pgx = staged.get("pgx")
    if not isinstance(pgx, dict) or not isinstance(pgx.get("genes"), dict):
        raise ValueError("the staged PGx file has no pgx tables block with a genes map")
    if "pgx" in evidence_file:
        raise ValueError("the evidence file already has a pgx block")
    shipped = {v.get("rsid") for v in targets.get("variants") or []}
    for e in entries:
        if not isinstance(e, dict) or e.get("result_type") != "pgx_gene" or e.get("category") != "pgx":
            raise ValueError("a staged entry is not a pgx_gene entry of category pgx")
        _check_staged_rsid(e, "a staged PGx entry")
        unknown = sorted(str(k) for k in set(e) - set(STAGED_ENTRY_KEYS))
        if unknown:
            raise ValueError(f"{e.get('rsid')}: unknown entry key: {', '.join(unknown)}")
        if any(k not in e for k in STAGED_ENTRY_KEYS):
            raise ValueError(f"{e.get('rsid')}: a staged PGx entry has exactly the keys {', '.join(STAGED_ENTRY_KEYS)}")
        _check_staged_entry_fields(e)
        if e.get("rsid") in shipped:
            raise ValueError(f"{e.get('rsid')} is already in the release targets")
    merged_targets = json.loads(json.dumps(targets))
    merged_targets["variants"] = merged_targets.get("variants", []) + json.loads(json.dumps(entries))
    merged_evidence = json.loads(json.dumps(evidence_file))
    merged_evidence["pgx"] = json.loads(json.dumps(pgx))
    check_pgx_tables(merged_evidence["pgx"], merged_targets["variants"])
    # r240 item 3 (review finding Sol F5): a table cites the drug topic of its own gene only
    for gene, table in merged_evidence["pgx"]["genes"].items():
        if prompts.DRUG_TOPIC_GENES.get(table.get("topic_id")) != gene:
            raise ValueError(f"{gene}: the drug topic of the table does not match the gene (topic does not match)")
    # r239 item 2 (review finding F1, PGX-3): a medicine is actionable for an allele only when the curated derivation
    # for that allele's result key supports it (tools/prompts.py PGX_ACTIONABLE); the gene-level pair is not enough
    for gene, table in merged_evidence["pgx"]["genes"].items():
        for row in table.get("t7") or []:
            key = (gene, row.get("rsid"), row.get("allele_name"))
            cell = row.get("actionable_drugs")
            drugs = () if cell == "-" else tuple(str(cell).split(","))
            if key not in prompts.PGX_ACTIONABLE or prompts.PGX_ACTIONABLE[key] != drugs:
                raise ValueError(f"{gene} {row.get('rsid')} {row.get('allele_name')}: the actionable drugs differ from "
                                 f"the actionable recommendation recorded for this allele's result key")
    return merged_targets, merged_evidence


STAGED_FAST_TRACK_KEYS = ("note", "variants", "evidence", "build_inputs", "provenance")
FAST_TRACK_TYPES = {"discussion_prompt": "prompt", "carrier_status": "carrier"}
FAST_TRACK_ENTRY_KEYS = STAGED_ENTRY_KEYS
PROMPT_OBJECT_KEYS = ("kind", "topic_id", "basis", "source_ids")
FAST_TRACK_EVIDENCE_KEYS = ("rsid", "condition", "clinvar_record", "significance", "review_status", "review_stars")


def check_prompt_entry(e):
    """DP-2, DP-5, DP-9, DP-12, DP-18 on one staged discussion_prompt entry (build r233): its gene is in the prompt gene
    registry, its `prompt` object has exactly the keys kind, topic_id, basis and source_ids, the kind is a discussion-
    prompt kind (`test` or `deeper`), the topic is registered with that same kind, the basis is `guideline`, and every
    source id is `guideline:<id>` of a registered guideline record. Raises ValueError with curated public values only."""
    label = e.get("rsid")
    if not prompts.gene_in_registry(e.get("gene"), "discussion_prompt"):
        raise ValueError(f"gene {e.get('gene')!r} of {label} is not in the discussion_prompt gene registry")
    obj = e.get("prompt")
    if not isinstance(obj, dict) or sorted(obj) != sorted(PROMPT_OBJECT_KEYS):
        raise ValueError(f"{label}: a discussion_prompt entry has a prompt object with exactly the keys "
                         f"{', '.join(PROMPT_OBJECT_KEYS)}")
    kind = obj.get("kind")
    if not isinstance(kind, str) or kind not in prompts.PROMPT_KINDS or prompts.PROMPT_KINDS[kind] != "discussion_prompt":
        raise ValueError(f"{label}: the prompt kind is not a discussion_prompt kind")
    topic_id = obj.get("topic_id")
    topic = prompts.TOPICS.get(topic_id) if isinstance(topic_id, str) else None
    if not isinstance(topic, dict):
        raise ValueError(f"{label}: the topic of the prompt is not a registered topic")
    if topic.get("kind") != kind:
        raise ValueError(f"{label}: the topic {topic_id!r} is a {topic.get('kind')!r} topic, not {kind!r}")
    if obj.get("basis") != "guideline":
        raise ValueError(f"{label}: the basis of a {kind} prompt is 'guideline'")
    ids = obj.get("source_ids")
    if not isinstance(ids, list) or not ids:
        raise ValueError(f"{label}: a prompt cites at least one distinct guideline id")
    for sid in ids:
        if not isinstance(sid, str) or not sid.startswith("guideline:") or sid[len("guideline:"):] not in prompts.GUIDELINES:
            raise ValueError(f"{label}: a source id of the prompt is not a registered guideline id")
        # r240 item 2 (review finding Sol F4): the guideline must support this prompt's own topic
        if prompts.GUIDELINE_TOPICS.get(sid[len("guideline:"):]) != topic_id:
            raise ValueError(f"{label}: the guideline does not match the prompt topic")
    if len(set(ids)) != len(ids):
        raise ValueError(f"{label}: a prompt cites at least one distinct guideline id")


def merge_staged_fast_track(targets, evidence_file, staged):
    """Owner ruling D1 (build r233, like `merge_staged_pgx`): the one S4 merge of the staged fast-track file. The file
    holds the curated discussion_prompt entries and any carrier_status entry that passed every curation gate
    (`variants`, targets format, a prompt entry with its `prompt` object), the curated ClinVar evidence entry of each
    carrier (`evidence`, the shape of `data/targets.release-evidence.json`), the per-marker build inputs and the
    provenance; the shipped release build does not read it (DP-33). Returns new (targets, evidence file) objects: the
    staged entries appended after the targets already there, the staged evidence appended to the `entries` of the
    evidence file. The inputs are not changed. Refused: a non-object input, an unknown key, no entry, an entry that is
    not a discussion_prompt of category prompt or a carrier_status of category carrier, an unknown entry key, a repeated
    or already shipped rsID, a prompt entry that fails `check_prompt_entry`, a carrier without its evidence entry (or
    evidence without its carrier, or for a shipped rsID). Raises ValueError with curated public values only."""
    if not isinstance(staged, dict) or not isinstance(targets, dict) or not isinstance(evidence_file, dict):
        raise ValueError("the staged fast-track file, the targets and the evidence file must be JSON objects")
    unknown = sorted(set(staged) - set(STAGED_FAST_TRACK_KEYS))
    if unknown:
        raise ValueError(f"the staged fast-track file has unknown keys: {', '.join(unknown)}")
    entries, evidence = staged.get("variants"), staged.get("evidence")
    if not isinstance(entries, list) or not entries:
        raise ValueError("the staged fast-track file has no entries")
    if not isinstance(evidence, list):
        raise ValueError("the staged fast-track file has no evidence list")
    shipped = {v.get("rsid") for v in targets.get("variants") or []}
    seen = set()
    for e in entries:
        result_type = e.get("result_type") if isinstance(e, dict) else None
        if (not isinstance(result_type, str) or result_type not in FAST_TRACK_TYPES
                or FAST_TRACK_TYPES[result_type] != e.get("category")):
            raise ValueError("a staged entry is not a discussion_prompt entry of category prompt or a carrier_status "
                             "entry of category carrier")
        _check_staged_rsid(e, "a staged fast-track entry")
        label = e.get("rsid")
        extra = sorted(set(e) - set(FAST_TRACK_ENTRY_KEYS) - {"prompt"})
        if extra or any(k not in e for k in FAST_TRACK_ENTRY_KEYS):
            raise ValueError(f"{label}: a staged entry has exactly the keys {', '.join(FAST_TRACK_ENTRY_KEYS)}"
                             f"{' and prompt' if e['result_type'] == 'discussion_prompt' else ''}")
        _check_staged_entry_fields(e)
        if label in shipped:
            raise ValueError(f"{label} is already in the release targets")
        if label in seen:
            raise ValueError(f"{label} is repeated in the staged fast-track file")
        seen.add(label)
        if e["result_type"] == "discussion_prompt":
            check_prompt_entry(e)
        elif "prompt" in e:
            raise ValueError(f"{label}: a carrier_status entry has no prompt object")
    carriers = {e["rsid"]: e for e in entries if e["result_type"] == "carrier_status"}
    have = {x.get("rsid") for x in (evidence_file.get("entries") or [])}
    ev_ids = []
    for x in evidence:
        if not isinstance(x, dict) or sorted(str(k) for k in x) != sorted(FAST_TRACK_EVIDENCE_KEYS):
            raise ValueError(f"a staged evidence entry has exactly the keys {', '.join(FAST_TRACK_EVIDENCE_KEYS)}")
        _check_staged_rsid(x, "a staged evidence entry")
        rs = x["rsid"]
        ev_ids.append(rs)
        if rs not in carriers:
            raise ValueError(f"the staged evidence for {rs} has no staged carrier_status entry")
        if rs in have:
            raise ValueError(f"the evidence file already has an entry for {rs}")
        if x["condition"] != carriers[rs]["condition"]:
            raise ValueError(f"the staged evidence condition of {rs} differs from its entry")
        stars = x["review_stars"]
        if isinstance(stars, bool) or not isinstance(stars, int) or not 0 <= stars <= 4:
            raise ValueError(f"the review stars of the staged evidence for {rs} are an integer from 0 to 4")
        for key in ("significance", "review_status"):
            if not isinstance(x[key], str) or not x[key].strip():
                raise ValueError(f"the {key} of the staged evidence for {rs} is a non-blank string")
        if not isinstance(x["clinvar_record"], str) or _STAGED_EVIDENCE_RECORD_RE.fullmatch(x["clinvar_record"]) is None:
            raise ValueError(f"the clinvar_record of the staged evidence for {rs} is clinvar:rcv:RCV and nine digits")
    if sorted(ev_ids) != sorted(carriers) or len(set(ev_ids)) != len(ev_ids):
        raise ValueError("every staged carrier_status entry has exactly one staged evidence entry")
    merged_targets = json.loads(json.dumps(targets))
    merged_targets["variants"] = merged_targets.get("variants", []) + json.loads(json.dumps(entries))
    merged_evidence = json.loads(json.dumps(evidence_file))
    merged_evidence["entries"] = list(merged_evidence.get("entries") or []) + json.loads(json.dumps(evidence))
    return merged_targets, merged_evidence


def apply_content(variants, genes, content, merges, gnomad):
    """RD-71, RD-84: check what the input already carries, then set on each built entry and gene table the fields that
    the approved list `content` gives. A record that matches no entry, that does not fit its entry or whose recorded
    frequency differs from the build's own gnomAD input (RD-28) raises ContentError, and so does content on a marker
    that the merge map renames (R316-1). Returns the gene tables; a changed table is a copy."""
    report_content.check_preloaded(variants, genes, content)
    records, tables = {}, genes
    if content is not None:
        for record in content["entries"]:
            key = tuple(record["key"][part] for part in report_content.KEY_PARTS)
            if key in records:
                raise report_content.ContentError("%s: doubled record" % key[0])
            records[key] = record
        unused = dict(records)
        for v in variants:
            key = tuple(v.get(part) for part in ("rsid", "effect_allele", "result_type", "condition"))
            record = records.get(key)
            if record is None:
                continue
            unused.pop(key, None)
            fields = report_content.check_entry(v, record, content["capture"])
            if "frequency_record" in record:
                report_content.cross_check(record, gnomad.get(v["rsid"]), v["gnomad_af"])
            v.update(fields)
        if unused:
            raise report_content.ContentError("%s: the key of a record matches no entry" % next(iter(unused))[0])
        tables = dict(genes)
        for gene, record in content["genes"].items():
            if gene not in tables:
                raise report_content.ContentError("%s: the key of a record matches no gene table" % gene)
            tables[gene] = dict(tables[gene], **report_content.check_gene(gene, tables[gene], record))
    report_content._refuse_renamed(variants, merges)  # R316-1
    return tables


def _is_release_format(targets):
    """Whether the targets are release format: an entry declares `result_type`."""
    return any("result_type" in t for t in targets)


def build(targets, sources, clinvar=None, gnomad=None, dbsnp=None, gwas=None, snpedia=None, merges=None, aliases=None, curated=None,
          pgx=None, content=None):
    refuse_draft(targets)
    clinvar = clinvar or {}
    gnomad = gnomad or {}
    gwas = gwas or {}
    snpedia = snpedia or {}
    merges = merges or {}
    has_curated = curated is not None
    curated = curated or {}
    target_list = targets["variants"]
    refuse_nested_key_values(target_list)
    release_format = _is_release_format(target_list)
    for t in target_list:
        category = t.get("category")
        if category is not None and category not in CATEGORIES:
            label = t.get("rsid") or t.get("gene")
            raise ValueError(f"invalid category {category!r} for {label}")
        result_type = t.get("result_type")
        if "result_type" not in t and category in NEW_CATEGORIES:
            # DP-3/AL-056: the legacy missing-key path is for the three historical
            # categories only; a new category must declare its paired result type, so
            # the pair and gene-registry checks below always run for it.
            label = t.get("rsid") or t.get("gene")
            raise ValueError(f"category {category!r} of {label} requires its result_type")
        if "result_type" in t:
            label = t.get("rsid") or t.get("gene")
            if result_type not in RESULT_TYPES:
                raise ValueError(f"invalid result_type {result_type!r} for {label}")
            if (category, result_type) not in VALID_RESULT_PAIRS:
                raise ValueError(
                    f"invalid (category, result_type) pair ({category!r}, {result_type!r}) for {label}")
            if result_type in NEW_RESULT_TYPES:
                # S2 requirement 4 (AL-056): the cited gene is a member of the closed gene
                # registry of its type, not only a string that matches the gene-symbol grammar.
                if not prompts.gene_in_registry(t.get("gene"), result_type):
                    raise ValueError(f"gene {t.get('gene')!r} of {label} is not in the {result_type} "
                                     f"gene registry")
                if t.get("association") not in (None, "none"):
                    raise ValueError(f"{label}: a {result_type} entry has no association tier")
    # A-2: a release-format file (an entry declares result_type) with a carrier
    # entry refuses to build without the curated evidence file. Data-free message.
    if not has_curated and release_format \
            and any(t.get("category") == "carrier" for t in target_list):
        raise ValueError("release-format targets with a carrier entry require --curated-evidence")
    # r230 item 1: with the curated PGx tables the tables are checked against the entries (the CLI refuses pgx_gene
    # entries without them; the annotator refuses entries whose gene has no table).
    if pgx is not None:
        check_pgx_tables(pgx, target_list)
    if has_curated:
        by_rsid = {t.get("rsid"): t for t in target_list if t.get("rsid")}
        for t in target_list:
            rsid = t.get("rsid")
            entry = curated.get(rsid)
            if t.get("category") == "carrier":
                if entry is None:
                    raise ValueError(f"curated evidence missing for carrier target {rsid}")
                if entry.get("condition") != t.get("condition"):
                    raise ValueError(f"curated evidence condition mismatch for {rsid}")
            elif entry is not None:
                raise ValueError(f"curated evidence provided for non-carrier target {rsid}")
        for rsid in curated:
            if rsid not in by_rsid:
                raise ValueError(f"curated evidence names an unknown target {rsid}")
    variants = []
    for t in target_list:
        v = dict(t)
        rsid = t.get("rsid")
        canon = merges.get(rsid, rsid) if rsid else None

        if dbsnp is not None:
            rec = dbsnp.get(rsid) or (dbsnp.get(canon) if canon else None)
            v["chromosome"] = rec["chromosome"] if rec else None
            v["position"] = rec["position"] if rec else None
            v["reference_allele"] = rec["reference_allele"] if rec else None
            alts = list(rec.get("alternate_alleles") or []) if rec else []
            if not alts and rec and rec.get("alternate_allele"):
                alts = [rec["alternate_allele"]]
            v["alternate_alleles"] = alts
            effect = t.get("effect_allele")
            if effect and effect in alts:
                v["alternate_allele"] = effect
            elif alts:
                v["alternate_allele"] = alts[0]
            else:
                v["alternate_allele"] = rec["alternate_allele"] if rec else None

        # RD-86: a listed trait without its approved population record, or in targets that do not state GRCh37, is
        # refused before anything is written, and before any warning can print the rejected allele
        problem = report_content.population_record_problem(v, targets.get("genome_build"))
        if problem:
            raise ValueError(report_content.population_record_message("trait %s" % rsid, problem))

        if "result_type" in t:
            refuse_entry_strand(t, v, rsid or t.get("gene"))
        refuse_entry_route(t, rsid or t.get("gene"))
        v.pop("non_gwas_groups", None)  # the count feeds the tier only; the panel keeps the route

        entry = curated.get(rsid) if rsid else None
        if entry is not None:
            cv = {"significance": entry["significance"], "review_stars": entry["review_stars"],
                  "review_status_text": entry["review_status"],
                  "source_version": f"curated {entry['clinvar_record']}"}
            cv_matched = True
        else:
            # r230 item 1: a pgx_gene marker carries no ClinVar block; the gene result's evidence is CPIC (DP-5 item 4)
            cv = clinvar.get(rsid) if rsid and t.get("result_type") != "pgx_gene" else None
            cv_matched = bool(cv and not (release_format and t.get("category") == "trait")
                              and cv.get("phenotype") and t.get("condition")
                              and evidence.condition_matches(cv.get("phenotype"), t.get("condition"), aliases))
        v["gnomad_af"] = gnomad.get(rsid, {}).get("af") if rsid else None
        v["clinvar"] = (
            {k: cv[k] for k in ("significance", "review_stars", "review_status_text", "source_version")}
            if cv else None
        )
        v["snpedia"] = snpedia.get(rsid) if (rsid and snpedia) else None

        effect = v.get("effect_allele")
        ref, alt = v.get("reference_allele"), v.get("alternate_allele")
        if effect and effect not in ("I", "D") and ref and alt and effect not in (ref, alt):
            print(f"  warning: {rsid}: effect_allele {effect!r} not in ref/alt ({ref}/{alt}); "
                  f"possible strand mismatch", file=sys.stderr)

        assoc = t.get("association")
        if t.get("result_type") in NEW_RESULT_TYPES:
            assoc = "none"  # DP-5 item 4: no tier word for the new types
        elif t.get("route") == "non_gwas":
            # RC-6.2, Q-11: the tier of a non-GWAS entry is the one its checked group count derives; an asserted
            # tier is validated against it, never an override (one group is single_study, whatever the target says)
            derived = evidence.derive_association("trait", None, None, False, t.get("result_type"),
                                                  "non_gwas", t.get("non_gwas_groups"))
            if assoc and assoc != derived:
                raise ValueError(f"association {assoc!r} of {rsid or v.get('gene')} contradicts the tier {derived!r} that its "
                                 f"{t.get('non_gwas_groups')} non_gwas group(s) derive; drop the association or fix the count")
            assoc = derived
        elif not assoc:
            # gwas is either {rsid: int} (legacy, used as is) or
            # {rsid: [(study, trait)]}; the pair form counts matching studies.
            g = gwas.get(rsid) if rsid else None
            if isinstance(g, list):
                n = evidence.count_matching_studies(g, t.get("condition"), aliases)
            else:
                n = g
            category = t.get("category")
            # 'none' means assessed with no known link; 'unknown' means not assessed.
            assoc = evidence.derive_association(category, cv, n, cv_matched, t.get("result_type"),
                                                 t.get("route"), t.get("non_gwas_groups"))
            if category is None:
                print(f"  warning: {rsid or v.get('gene')}: no category; derived association "
                      f"with the legacy rule", file=sys.stderr)
        v["association"] = assoc
        variants.append(v)

    # `content` is the approved list; None approves nothing, so a content field already in the input is refused
    gene_tables = apply_content(variants, pgx["genes"] if pgx is not None else {}, content, merges, gnomad)
    panel = {
        "panel_version": targets.get("panel_version", "0.1.0"),
        "genome_build": targets.get("genome_build", "GRCh37"),
        "strand": targets.get("strand", "forward"),
        "sources": sources,
        "merges": merges,
        "variants": variants,
    }
    if pgx is not None:
        panel["pgx_genes"] = gene_tables  # the map stage2/annotate.py reads (PGX-4, PGX-22)
    return panel


def main(argv=None):
    ap = argparse.ArgumentParser(description="Build an enriched panel snapshot.")
    ap.add_argument("--targets", required=True)
    ap.add_argument("--clinvar")
    ap.add_argument("--gnomad")
    ap.add_argument("--dbsnp", help="dbSNP VCF (GRCh37) or normalized TSV; fills coordinates/alleles")
    ap.add_argument("--gwas", help="GWAS Catalog associations TSV; drives trait association tier")
    ap.add_argument("--snpedia", help="rsid<TAB>magnitude, or JSON; optional")
    ap.add_argument("--dbsnp-merge", help="dbSNP RsMergeArch file (old->new rsID map)")
    ap.add_argument("--curated-evidence", help="curated ClinVar evidence file for release targets")
    ap.add_argument("--cache", help="directory from fetch_reference.py; fills unset source paths")
    ap.add_argument("--merge-direction", choices=["high-to-low", "low-to-high"], default="high-to-low")
    ap.add_argument("--dbsnp-release", default="b156")
    ap.add_argument("--clinvar-release", default="2026-09")
    ap.add_argument("--gnomad-release", default="v4.0")
    ap.add_argument("--gwas-release", default="2026-10")
    ap.add_argument("--snpedia-release", default="2026-10")
    ap.add_argument("--retrieved-at", default="2026-10-01T00:00:00Z")
    ap.add_argument("-o", "--out", help="output path (default: stdout)")
    args = ap.parse_args(argv)

    with open(args.targets) as fh:
        targets = json.load(fh)
    try:
        refuse_draft(targets)
        refuse_nested_key_values(targets["variants"])
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 1
    # A build of legacy-format targets carries no content and does not open the list; a content field that its input
    # already carries is still refused, since no list approves it.
    approved = None
    if _is_release_format(targets["variants"]):
        try:
            approved = report_content.load_list()
        except report_content.ContentError as exc:
            print(exc, file=sys.stderr)
            return 1

    curated = None
    pgx = None
    if args.curated_evidence:
        with open(args.curated_evidence) as fh:
            evidence_file = json.load(fh)
        curated = {e["rsid"]: e for e in evidence_file.get("entries", [])}
        # r230 item 1: the curated PGx tables are the `pgx` block of the curated evidence file ({"release": label,
        # "genes": {gene: table}}), read with the same flag, so the build keeps one curated input per release.
        pgx = evidence_file.get("pgx")
    if pgx is None and any(v.get("result_type") == "pgx_gene" for v in targets["variants"]):
        print("release-format targets with a pgx_gene entry require the pgx block of the curated evidence file "
              "(--curated-evidence)", file=sys.stderr)
        return 1

    if args.cache:
        def resolve(explicit, *names):
            if explicit:
                return explicit
            for n in names:
                p = os.path.join(args.cache, n)
                if os.path.exists(p):
                    return p
            return None
        args.clinvar = resolve(args.clinvar, "clinvar.tsv", "variant_summary.txt.gz")
        args.dbsnp = resolve(args.dbsnp, "dbsnp.tsv", "GCF_000001405.25.gz")
        args.gnomad = resolve(args.gnomad, "gnomad.small.vcf", "gnomad.exomes.r2.1.1.sites.vcf.bgz")
        args.gwas = resolve(args.gwas, "gwas.tsv", "gwas-catalog-download-associations-alt-full.tsv")
        args.snpedia = resolve(args.snpedia, "snpedia.tsv")
        args.dbsnp_merge = resolve(args.dbsnp_merge, "RsMergeArch.bcp.gz")

    merges = load_merges(args.dbsnp_merge, args.merge_direction) if args.dbsnp_merge else {}
    wanted = {v["rsid"] for v in targets["variants"] if v.get("rsid")} | set(merges.values())
    aliases = evidence.load_aliases()
    conditions = {v["rsid"]: v.get("condition") for v in targets["variants"] if v.get("rsid")}

    clinvar = load_clinvar(args.clinvar, args.clinvar_release,
                           conditions=conditions, aliases=aliases) if args.clinvar else {}
    gnomad = load_gnomad(args.gnomad) if args.gnomad else {}
    dbsnp = load_dbsnp(args.dbsnp, wanted) if args.dbsnp else None
    gwas = load_gwas_studies(args.gwas, wanted) if args.gwas else {}
    snpedia = load_snpedia(args.snpedia) if args.snpedia else {}

    def snap(source, release, license_):
        return {"source": source, "release": release, "retrieved_at": args.retrieved_at, "license": license_}

    sources = [snap("dbSNP", args.dbsnp_release, "public domain (NCBI)")]
    if args.dbsnp_merge:
        sources.append(snap("dbSNP RsMergeArch", args.dbsnp_release, "public domain (NCBI)"))
    sources.append(snap("ClinVar", args.clinvar_release, "public domain (NCBI)"))
    sources.append(snap("gnomAD", args.gnomad_release, "free (Broad)"))
    if args.gwas:
        sources.append(snap("GWAS Catalog", args.gwas_release, "free (EMBL-EBI)"))
    if args.snpedia:
        sources.append(snap("SNPedia", args.snpedia_release, "CC BY-NC-SA 3.0"))
    if pgx is not None:
        # PGX-17, owner decision OD-S3-LIC-1: CPIC curated content under CC0 1.0
        sources.append(snap("CPIC", str(pgx.get("release")), "CC0 1.0 (CPIC curated content)"))

    try:
        panel = build(targets, sources, clinvar=clinvar, gnomad=gnomad, dbsnp=dbsnp,
                      gwas=gwas, snpedia=snpedia, merges=merges, aliases=aliases, curated=curated,
                      pgx=pgx, content=approved)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 1
    # RD-71, RD-85: the list's source rows follow the build's own, only when the panel holds a field of the list
    carriers = panel["variants"] + list(panel.get("pgx_genes", {}).values())
    if any(field in carrier for carrier in carriers for field in report_content.CONTENT_FIELDS):
        panel["sources"] = panel["sources"] + approved["source_rows"]
    text = json.dumps(panel, indent=2)
    if args.out:
        with open(args.out, "w") as fh:
            fh.write(text + "\n")
        print(f"wrote {args.out}")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
