#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 ctkolb
"""v0.5.0 S0 gates: the candidate finder (`snp-insights suggest-targets`).

Run standalone:  python tests/test_suggest_targets.py

Every input is a small synthetic file in the real ClinVar `variant_summary`
format (the real column names; invented rsIDs, genes and conditions). Nothing
here touches the network, a raw DNA file or a real cache. Every gate is isolated:
a missing module, a missing function, or any exception fails only that check.
"""
import ast
import contextlib
import gzip
import hashlib
import io
import json
import os
import re
import sys
import tempfile
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _d in ("", "tools", "stage2", "stage3", "scripts", "tests"):
    _p = os.path.join(ROOT, _d)
    if _p not in sys.path:
        sys.path.insert(0, _p)

DOCS = os.path.join(ROOT, "docs")
REFERENCE_DATA = os.path.join(DOCS, "reference-data.md")
TOOL = os.path.join(ROOT, "tools", "suggest_targets.py")

# The real `variant_summary.txt` header (names confirmed against the cached
# public file's first line; the leading '#' is part of the real file).
HEADER = [
    "AlleleID", "Type", "Name", "GeneID", "GeneSymbol", "HGNC_ID", "ClinicalSignificance",
    "ClinSigSimple", "LastEvaluated", "RS# (dbSNP)", "nsv/esv (dbVar)", "RCVaccession",
    "PhenotypeIDS", "PhenotypeList", "Origin", "OriginSimple", "Assembly",
    "ChromosomeAccession", "Chromosome", "Start", "Stop", "ReferenceAllele",
    "AlternateAllele", "Cytogenetic", "ReviewStatus", "NumberSubmitters", "Guidelines",
    "TestedInGTR", "OtherIDs", "SubmitterCategories", "VariationID", "PositionVCF",
    "ReferenceAlleleVCF", "AlternateAlleleVCF",
]
ALIAS = {"type": "Type", "gene": "GeneSymbol", "sig": "ClinicalSignificance",
         "rs": "RS# (dbSNP)", "cond": "PhenotypeList", "asm": "Assembly",
         "chrom": "Chromosome", "pos": "PositionVCF", "start": "Start",
         "ref": "ReferenceAlleleVCF", "alt": "AlternateAlleleVCF",
         "review": "ReviewStatus"}
EXPERT = "reviewed by expert panel"
GUIDELINE = "practice guideline"
MULTI = "criteria provided, multiple submitters, no conflicts"
SINGLE = "criteria provided, single submitter"
NOASSERT = "no assertion criteria provided"
SNV = "single nucleotide variant"

FILTERS = ("pathogenicity", "review_status", "placement", "autosomal", "palindromic",
           "condition", "condition_text", "manifest")


def row(rsid, **over):
    """One synthetic variant_summary row that passes every filter, with overrides."""
    base = {"type": SNV, "gene": "TESTA", "sig": "Pathogenic", "rs": str(rsid),
            "cond": "Example condition one", "asm": "GRCh37", "chrom": "7",
            "pos": "1000", "start": "1000", "ref": "A", "alt": "G", "review": EXPERT}
    base.update(over)
    cells = {name: "-" for name in HEADER}
    cells["AlleleID"] = str(zlib.crc32((str(rsid) + str(sorted(over.items()))).encode()) % 10**7)
    cells["Name"] = "synthetic variant"
    for key, val in base.items():
        cells[ALIAS[key]] = val
    cells["ReferenceAllele"] = base["ref"]
    cells["AlternateAllele"] = base["alt"]
    cells["Stop"] = base["start"]
    return [cells[name] for name in HEADER]


def write_summary(directory, rows, name="variant_summary.txt.gz", header=None):
    header = HEADER if header is None else header
    text = "#" + "\t".join(header) + "\n" + "".join("\t".join(r) + "\n" for r in rows)
    path = os.path.join(directory, name)
    if name.endswith(".gz"):
        with gzip.open(path, "wt") as fh:
            fh.write(text)
    else:
        with open(path, "w") as fh:
            fh.write(text)
    return path


def _read(path):
    with open(path, "rb") as fh:
        return fh.read()


def _write(path, text):
    with open(path, "w") as fh:
        fh.write(text)


@contextlib.contextmanager
def _network_banned(hits):
    import socket
    import urllib.request
    saved = (socket.socket.connect, socket.create_connection, socket.getaddrinfo,
             urllib.request.urlopen)

    def boom(*a, **k):
        hits.append(1)
        raise AssertionError("network call attempted")

    socket.socket.connect = boom
    socket.create_connection = boom
    socket.getaddrinfo = boom
    urllib.request.urlopen = boom
    try:
        yield
    finally:
        (socket.socket.connect, socket.create_connection, socket.getaddrinfo,
         urllib.request.urlopen) = saved


def _invoke(argv, via_cli=False):
    """Run the tool (or the CLI) and return (exit code, stdout, stderr)."""
    out, err, hits = io.StringIO(), io.StringIO(), []
    if via_cli:
        import snp_insights.cli as cli
        main = cli.main
    else:
        import suggest_targets
        main = suggest_targets.main
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), _network_banned(hits):
        try:
            code = main(list(argv))
        except SystemExit as exc:
            code = exc.code if isinstance(exc.code, int) else (0 if exc.code is None else 1)
    if hits:
        raise AssertionError("the finder tried to use the network")
    return (0 if code is None else code), out.getvalue(), err.getvalue()


def _cache_with(rows):
    d = tempfile.mkdtemp()
    write_summary(d, rows)
    return d


def _suggest(rows, extra=(), name="variant_summary.txt.gz"):
    """Write a synthetic cache and run the finder to stdout. Returns (code, doc, err)."""
    d = tempfile.mkdtemp()
    write_summary(d, rows, name=name)
    code, out, err = _invoke(["--cache", d] + list(extra))
    doc = json.loads(out) if out.strip() else None
    return code, doc, err


def _rsids(doc):
    return [v["rsid"] for v in doc["variants"]]


def _counts(err):
    found = dict(re.findall(r"excluded (\w+): (\d+)", err))
    return {k: int(v) for k, v in found.items()}


def _check_exclusion(filter_name, bad_rows, good=None, extra=(), want=None):
    """One passing row plus rows that fail only `filter_name`: the bad rows are
    absent, the good one stays, and the stderr and output counts say so."""
    good = good or row(900001)
    code, doc, err = _suggest([good] + bad_rows, extra)
    if code != 0 or doc is None:
        return False
    want = len(bad_rows) if want is None else want
    ok = _rsids(doc) == ["rs900001"]
    ok = ok and _counts(err).get(filter_name) == want
    ok = ok and doc["counts"]["excluded"].get(filter_name) == want
    for name, n in _counts(err).items():
        if name != filter_name and n != 0:
            ok = False
    return ok


def run(check):
    def attempt(name, fn):
        try:
            result = fn()
        except Exception:  # noqa: BLE001
            check(name, False)
            return
        check(name, bool(result))

    # ---------------------------------------------------------- module shape
    def module_has_no_network_imports():
        with open(TOOL) as fh:
            tree = ast.parse(fh.read())
        banned = {"urllib", "socket", "http", "requests", "ftplib", "fetch_reference"}
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [a.name.split(".")[0] for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [(node.module or "").split(".")[0]]
            else:
                continue
            if banned & set(names):
                return False
        return True
    attempt("S0.module_has_no_network_imports", module_has_no_network_imports)

    def cli_registers_subcommand():
        import snp_insights.cli as cli
        return cli._SUBCOMMAND_MODULES.get("suggest-targets") == "suggest_targets" and \
            any(name == "suggest-targets" for name, _ in cli._SUBCOMMAND_HELP)
    attempt("S0.cli_registers_subcommand", cli_registers_subcommand)

    def help_lists_every_flag():
        code, out, _ = _invoke(["suggest-targets", "--help"], via_cli=True)
        return code == 0 and all(f in out for f in (
            "--cache", "--min-stars", "--condition-contains", "--array-manifest", "-o", "--force"))
    attempt("S0.help_lists_every_flag", help_lists_every_flag)

    def no_raw_option():
        code, out, _ = _invoke(["suggest-targets", "--help"], via_cli=True)
        if code != 0 or "--cache" not in out:
            return False
        for argv in (["suggest-targets", "--raw", "x.txt"], ["suggest-targets", "x.txt"]):
            code, _, _ = _invoke(argv, via_cli=True)
            if code != 2:
                return False
        code, out, _ = _invoke(["suggest-targets", "--help"], via_cli=True)
        return "--raw" not in out
    attempt("S0.D_S0_1_no_raw_option", no_raw_option)

    # ------------------------------------------------------------ basic path
    def basic_candidate_and_output_shape():
        code, doc, err = _suggest([row(900001, gene="TESTA")])
        if code != 0 or doc is None:
            return False
        rec = doc["variants"][0]
        return (doc["draft"] is True and isinstance(doc["_note"], str)
                and "not curated" in doc["_note"].lower() and "not clinical" in doc["_note"].lower()
                and doc["genome_build"] == "GRCh37"
                and rec["rsid"] == "rs900001" and rec["gene"] == "TESTA"
                and rec["condition"] == "Example condition one"
                and rec["assayability"] == "snp" and rec["cls"] == "pathogenic"
                and rec["category"] == "carrier"
                and isinstance(rec["reason"], str) and rec["reason"]
                and rec["provenance"]["review_stars"] == 3
                and rec["provenance"]["clinical_significance"] == "Pathogenic"
                and rec["provenance"]["review_status"] == EXPERT
                and rec["provenance"]["assembly"] == "GRCh37")
    attempt("S0.basic_candidate_and_output_shape", basic_candidate_and_output_shape)

    def effect_allele_is_blank_never_guessed():
        rows = [row(900001, ref="A", alt="G"), row(900002, ref="C", alt="T", chrom="8"),
                row(900003, ref="G", alt="A", chrom="9")]
        code, doc, _ = _suggest(rows)
        return (code == 0 and len(doc["variants"]) == 3
                and all(v["effect_allele"] == "" for v in doc["variants"]))
    attempt("S0.effect_allele_is_blank_never_guessed", effect_allele_is_blank_never_guessed)

    def draft_marker_is_present_even_for_no_candidates():
        code, doc, _ = _suggest([row(900001, sig="Benign")])
        return code == 0 and doc["draft"] is True and doc["variants"] == []
    attempt("S0.draft_marker_present_with_no_candidates", draft_marker_is_present_even_for_no_candidates)

    # --------------------------------------------- filter 1: pathogenicity
    def filter_pathogenicity():
        keep = [row(900002, sig="Likely pathogenic", chrom="8"),
                row(900003, sig="Pathogenic/Likely pathogenic", chrom="9")]
        code, doc, _ = _suggest([row(900001)] + keep)
        if code != 0 or sorted(_rsids(doc)) != ["rs900001", "rs900002", "rs900003"]:
            return False
        bad = [row(900010, sig="Uncertain significance"), row(900011, sig="Benign"),
               row(900012, sig="Conflicting classifications of pathogenicity"),
               row(900013, sig="Conflicting interpretations of pathogenicity"),
               row(900014, sig="Pathogenic, risk factor"), row(900015, sig="risk factor"),
               row(900016, sig="-")]
        return _check_exclusion("pathogenicity", bad)
    attempt("S0.filter_pathogenicity", filter_pathogenicity)

    # ---------------------------------------------- filter 2: review status
    def stars_mapping_is_pinned():
        import suggest_targets
        table = {GUIDELINE: 4, EXPERT: 3, MULTI: 2, SINGLE: 1,
                 "criteria provided, conflicting classifications": 1,
                 "criteria provided, conflicting interpretations": 1,
                 NOASSERT: 0, "no classification provided": None, "": 0}
        return all(suggest_targets.review_stars(s) == n for s, n in table.items())
    attempt("S0.stars_mapping_is_pinned", stars_mapping_is_pinned)

    def filter_review_status_default_threshold():
        keep = [row(900002, review=GUIDELINE, chrom="8"), row(900003, review=EXPERT, chrom="9")]
        code, doc, _ = _suggest([row(900001)] + keep)
        if code != 0 or sorted(_rsids(doc)) != ["rs900001", "rs900002", "rs900003"]:
            return False
        stars = {v["rsid"]: v["provenance"]["review_stars"] for v in doc["variants"]}
        if stars != {"rs900001": 3, "rs900002": 4, "rs900003": 3}:
            return False
        bad = [row(900010, review=MULTI), row(900011, review=SINGLE), row(900012, review=NOASSERT),
               row(900013, review="not a known status")]
        return _check_exclusion("review_status", bad)
    attempt("S0.filter_review_status_default_threshold", filter_review_status_default_threshold)

    def min_stars_is_configurable_and_exact():
        rows = [row(900001, review=GUIDELINE), row(900002, review=EXPERT, chrom="8"),
                row(900003, review=MULTI, chrom="9"), row(900004, review=SINGLE, chrom="10"),
                row(900005, review=NOASSERT, chrom="11")]
        want = {"4": ["rs900001"], "3": ["rs900001", "rs900002"],
                "2": ["rs900001", "rs900002", "rs900003"],
                "1": ["rs900001", "rs900002", "rs900003", "rs900004"],
                "0": ["rs900001", "rs900002", "rs900003", "rs900004", "rs900005"]}
        for n, rsids in want.items():
            code, doc, err = _suggest(rows, ["--min-stars", n])
            if code != 0 or sorted(_rsids(doc)) != rsids:
                return False
            if _counts(err).get("review_status") != 5 - len(rsids):
                return False
        code, doc, _ = _suggest(rows)
        return sorted(_rsids(doc)) == want["3"]
    attempt("S0.min_stars_is_configurable_and_exact", min_stars_is_configurable_and_exact)

    def min_stars_rejects_bad_values():
        d = tempfile.mkdtemp()
        write_summary(d, [row(900001)])
        for bad in ("5", "-1", "x", "2.5"):
            code, _, _ = _invoke(["--cache", d, "--min-stars", bad])
            if code != 2:
                return False
        return True
    attempt("S0.min_stars_rejects_bad_values", min_stars_rejects_bad_values)

    # ------------------------------------------------ filter 3: placement
    def filter_placement():
        bad = [row(900010, type="Deletion"), row(900011, type="Indel"),
               row(900012, rs="-1"), row(900013, rs="-"), row(900014, rs=""),
               row(900015, asm="GRCh38"), row(900016, asm="-"),
               row(900017, ref="AT", alt="G"), row(900018, ref="A", alt="GG"),
               row(900019, ref="A", alt="N"), row(900020, pos="-1", start="-1")]
        # the bad rsID rows are named by a placeholder rsID, not by their own value
        code, doc, err = _suggest([row(900001)] + bad)
        if code != 0 or _rsids(doc) != ["rs900001"]:
            return False
        return _counts(err).get("placement") == len(bad) and all(
            n == 0 for k, n in _counts(err).items() if k != "placement")
    attempt("S0.filter_placement", filter_placement)

    def placement_accepts_grch37_patch_label_and_plain_alleles():
        d = tempfile.mkdtemp()
        header = ["Type", "GeneSymbol", "ClinicalSignificance", "RS# (dbSNP)", "PhenotypeList",
                  "Assembly", "Chromosome", "Start", "ReferenceAllele", "AlternateAllele",
                  "ReviewStatus"]
        line = [SNV, "TESTA", "Pathogenic", "900001", "Example condition one", "GRCh37.p13",
                "7", "1000", "A", "G", EXPERT]
        write_summary(d, [line], header=header)
        code, out, _ = _invoke(["--cache", d])
        return code == 0 and [v["rsid"] for v in json.loads(out)["variants"]] == ["rs900001"]
    attempt("S0.placement_accepts_patch_label_and_plain_alleles",
            placement_accepts_grch37_patch_label_and_plain_alleles)

    # ------------------------------------------------ filter 4: autosomal
    def filter_autosomal():
        bad = [row(900010, chrom="X"), row(900011, chrom="Y"), row(900012, chrom="MT"),
               row(900013, chrom="23"), row(900014, chrom="0"), row(900015, chrom="Un"),
               row(900016, chrom="")]
        code, doc, err = _suggest([row(900001, chrom="1"), row(900002, chrom="22")] + bad)
        if code != 0 or sorted(_rsids(doc)) != ["rs900001", "rs900002"]:
            return False
        return _counts(err).get("autosomal") == len(bad)
    attempt("S0.filter_autosomal", filter_autosomal)

    # ------------------------------------------------ filter 5: palindromic
    def filter_palindromic():
        bad = [row(900010, ref="A", alt="T"), row(900011, ref="T", alt="A"),
               row(900012, ref="C", alt="G"), row(900013, ref="G", alt="C")]
        keep = [row(900002, ref="A", alt="C", chrom="8"), row(900003, ref="C", alt="T", chrom="9"),
                row(900004, ref="G", alt="T", chrom="10"), row(900005, ref="T", alt="C", chrom="11")]
        code, doc, err = _suggest([row(900001)] + keep + bad)
        if code != 0 or len(doc["variants"]) != 5:
            return False
        return _counts(err).get("palindromic") == 4 and doc["counts"]["excluded"]["palindromic"] == 4
    attempt("S0.filter_palindromic", filter_palindromic)

    # --------------------------------------------------- filter 6: condition
    def filter_condition():
        bad = [row(900010, cond="not provided"), row(900011, cond="not specified"),
               row(900012, cond="Condition A|Condition B"), row(900013, cond=""),
               row(900014, cond="-"), row(900015, cond="not provided|not specified"),
               row(900016, cond="Condition A|condition a|Condition B")]
        code, doc, err = _suggest([row(900001)] + bad)
        if code != 0 or _rsids(doc) != ["rs900001"]:
            return False
        return _counts(err).get("condition") == len(bad)
    attempt("S0.filter_condition", filter_condition)

    def condition_one_named_plus_placeholder_is_kept():
        code, doc, _ = _suggest([row(900001, cond="Example condition one|not provided"),
                                 row(900002, cond="Example condition one|Example Condition One",
                                     chrom="8")])
        return (code == 0 and sorted(_rsids(doc)) == ["rs900001", "rs900002"]
                and all(v["condition"] == "Example condition one" for v in doc["variants"]))
    attempt("S0.condition_one_named_plus_placeholder_is_kept",
            condition_one_named_plus_placeholder_is_kept)

    def condition_contains_filters_and_counts():
        rows = [row(900001, cond="Example condition one"),
                row(900002, cond="Other thing entirely", chrom="8")]
        code, doc, err = _suggest(rows, ["--condition-contains", "CONDITION ONE"])
        return (code == 0 and _rsids(doc) == ["rs900001"]
                and _counts(err).get("condition_text") == 1
                and doc["filters"]["condition_filter"] is True
                and "condition_contains" not in doc["filters"])
    attempt("S0.condition_contains_filters_and_counts", condition_contains_filters_and_counts)

    def condition_filter_text_is_never_serialized():
        # F2: a path-like filter text must not land in the output document.
        marker = "/private/tmp/synthetic-private/coverage.tsv"
        rows = [row(900001, cond="Example condition one")]
        code, doc, err = _suggest(rows, ["--condition-contains", marker])
        code2, doc2, _ = _suggest(rows)
        code3, out3, err3 = _invoke(["--cache", _cache_with(rows), "--condition-contains", marker])
        return (code == 0 and marker not in json.dumps(doc) and marker not in err
                and marker not in out3 and marker not in err3
                and doc["filters"]["condition_filter"] is True
                and doc["counts"]["excluded"]["condition_text"] == 1
                and code2 == 0 and doc2["filters"]["condition_filter"] is False
                and "condition_contains" not in doc2["filters"])
    attempt("S0.F2_condition_filter_text_is_never_serialized",
            condition_filter_text_is_never_serialized)

    # ------------------------------------------------ filter 7: manifest
    def manifest_dir(name, text):
        d = tempfile.mkdtemp()
        path = os.path.join(d, name)
        _write(path, text)
        return path

    def manifest_lines_intersection_and_label():
        rows = [row(900001), row(900002, chrom="8"), row(900003, chrom="9")]
        path = manifest_dir("array.txt", "# public content list\nrs900001\n\nRS900003\nrs111\n")
        code, doc, err = _suggest(rows, ["--array-manifest", path])
        want = hashlib.sha256(_read(path)).hexdigest()
        return (code == 0 and sorted(_rsids(doc)) == ["rs900001", "rs900003"]
                and _counts(err).get("manifest") == 1
                and doc["array_content"] == "manifest" and doc["array_manifest_sha256"] == want
                and path not in json.dumps(doc) and os.path.basename(path) not in json.dumps(doc))
    attempt("S0.filter_manifest_lines_intersection_and_label", manifest_lines_intersection_and_label)

    def manifest_csv_and_tsv_columns():
        rows = [row(900001), row(900002, chrom="8")]
        csv_ = manifest_dir("m.csv", "Illumina,Name,Chr\nx,rs900002,8\ny,exm123,1\n")
        tsv = manifest_dir("m.tsv", "SNP\tchr\nrs900001\t7\n")
        c1, d1, _ = _suggest(rows, ["--array-manifest", csv_])
        c2, d2, _ = _suggest(rows, ["--array-manifest", tsv])
        return (c1 == 0 and _rsids(d1) == ["rs900002"] and c2 == 0 and _rsids(d2) == ["rs900001"])
    attempt("S0.manifest_csv_and_tsv_columns", manifest_csv_and_tsv_columns)

    def manifest_unverified_label_without_it():
        code, doc, _ = _suggest([row(900001)])
        return (code == 0 and doc["array_content"] == "unverified"
                and "array_manifest_sha256" not in doc
                and _counts(_suggest([row(900001)])[2]).get("manifest") == 0)
    attempt("S0.manifest_unverified_label_without_it", manifest_unverified_label_without_it)

    def manifest_refuses_raw_dna_files_and_bad_files():
        d = tempfile.mkdtemp()
        write_summary(d, [row(900001)])
        bad = {
            "raw1.txt": "#AncestryDNA raw data download\nrsid\tchromosome\tposition\tallele1\tallele2\n"
                        "rs900001\t7\t1000\tA\tG\n",
            "raw2.txt": "rsid\tchromosome\tposition\tallele1\tallele2\nrs900001\t7\t1000\tA\tG\n",
            "nocol.csv": "foo,bar\n1,2\n",
            "junk.txt": "rs900001\nnot an rsid line\n",
            "empty.txt": "# nothing\n",
        }
        for name, text in bad.items():
            path = os.path.join(tempfile.mkdtemp(), name)
            _write(path, text)
            code, out, err = _invoke(["--cache", d, "--array-manifest", path])
            if code == 0 or out.strip():
                return False
        code, _, _ = _invoke(["--cache", d, "--array-manifest", os.path.join(d, "missing.txt")])
        return code != 0
    attempt("S0.manifest_refuses_raw_dna_files_and_bad_files", manifest_refuses_raw_dna_files_and_bad_files)

    # ---- F1: a raw genotype file must never act as an array manifest ----
    def _refused(name, text):
        d = _cache_with([row(900001), row(900002, chrom="8")])
        path = manifest_dir(name, text)
        code, out, err = _invoke(["--cache", d, "--array-manifest", path])
        return code == 1 and not out.strip() and "array_content" not in err and "rs9000" not in err

    def manifest_refuses_genotype_header_spellings():
        headers = ["rsid\tchromosome\tposition\tgenotype_call", "rsid\tchromosome\tposition\tGenotype",
                   "rsid\tchromosome\tposition\tGT", "rsid,chromosome,position,Allele 1,Allele 2",
                   "rsid\tchr\tpos\ta1\ta2", "rsid\tchr\tpos\tResult", "rsid\tchr\tpos\tZygosity",
                   "rsid,chr,pos,Call", "rsid,chr,pos,SNP Call", "rsid\tchr\tpos\tallele_1\tallele_2",
                   "rs#,chr,pos,diplotype", "rsid,chromosome,position,Base", "rsid,chr,pos,genotypes"]
        for i, header in enumerate(headers):
            delim = "," if "," in header else "\t"
            line = delim.join(["rs900001", "7", "1000", "AG"])
            if not _refused("raw%d.txt" % i, header + "\n" + line + "\n"):
                return False
        return True
    attempt("S0.F1_manifest_refuses_genotype_header_spellings", manifest_refuses_genotype_header_spellings)

    def manifest_refuses_genotype_looking_values_under_innocent_headers():
        rows_ = ["rs900001\t7\t1000\tAG", "rs900001\t7\t1000\tA\tG", "rs900001\t7\t1000\tA/G",
                 "rs900001\t7\t1000\t[A/G]", "rs900001\t7\t1000\t--", "rs900001\t7\t1000\t00",
                 "rs900001\t7\t1000\tDI", "rs900001\t7\t1000\tII", "rs900001\t7\t1000\ta",
                 "rs900001\t7\t1000\tag"]
        for i, line in enumerate(rows_):
            ncols = len(line.split("\t"))
            header = "\t".join(["rsid", "chromosome", "position", "x", "y"][:ncols])
            if not _refused("vals%d.tsv" % i, header + "\n" + line + "\n"):
                return False
        # the same values in a CSV, and a genotype-looking value on a later row only
        if not _refused("vals-csv.csv", "name,chr,pos,thing\nrs900001,7,1000,AG\n"):
            return False
        return _refused("late.tsv", "rsid\tchromosome\tposition\tx\nrs900001\t7\t1000\t1\n"
                                    "rs900002\t8\t2000\t2\nrs900003\t9\t3000\tCT\n")
    attempt("S0.F1_manifest_refuses_genotype_looking_values", manifest_refuses_genotype_looking_values_under_innocent_headers)

    def manifest_refuses_headerless_tables():
        shapes = ["rs900001\t7\t1000\tAG\n", "rs900001,7,1000,AG\n", "rs900001\t7\t1000\tA\tG\n",
                  "rs900001\t7\t1000\n", "rs900001,7\n", "rs900001 7 1000 AG\n"]
        return all(_refused("headerless%d.txt" % i, text) for i, text in enumerate(shapes))
    attempt("S0.F1_manifest_refuses_headerless_tables", manifest_refuses_headerless_tables)

    def manifest_refuses_raw_file_comment_headers():
        good_body = "rs900001\n"
        heads = ["#AncestryDNA raw data download", "# This data file generated by 23andMe at: Mon",
                 "# MyHeritage DNA raw data", "#Living DNA raw data", "## FamilyTreeDNA export",
                 "# raw data file", "# genotype export", "#Genome Build: build 37.1\n#AncestryDNA array version: V2.0"]
        return all(_refused("comment%d.txt" % i, h + "\n" + good_body) for i, h in enumerate(heads))
    attempt("S0.F1_manifest_refuses_raw_file_comment_headers", manifest_refuses_raw_file_comment_headers)

    def manifest_header_name_alone_refuses():
        # No genotype-looking value anywhere: only the header names a call column.
        for i, header in enumerate(["rsid\tchromosome\tposition\tgenotype", "rsid\tchr\tpos\tAllele1",
                                    "rsid,chr,pos,Call", "rsid\tchr\tpos\tGT"]):
            delim = "," if "," in header else "\t"
            if not _refused("hdr%d.txt" % i, header + "\n" + delim.join(["rs900001", "7", "1000", "x1"]) + "\n"):
                return False
        return True
    attempt("S0.F1_manifest_header_name_alone_refuses", manifest_header_name_alone_refuses)

    def manifest_headerless_table_message_names_the_header_row():
        d = _cache_with([row(900001)])
        for i, text in enumerate(["rs900001\t7\t1000\n", "rs900001,7\n"]):
            path = manifest_dir("hl%d.txt" % i, text)
            code, out, err = _invoke(["--cache", d, "--array-manifest", path])
            if code != 1 or out.strip() or "header row" not in err:
                return False
        return True
    attempt("S0.F1_manifest_headerless_table_message", manifest_headerless_table_message_names_the_header_row)

    def manifest_refusal_does_not_read_the_whole_file():
        # A raw-like file is refused at its header or first rows: the finder reads a
        # small head of it, never the whole file.
        import builtins
        d = _cache_with([row(900001)])
        body = "".join("rs%d\t7\t%d\tAG\n" % (900000 + n, n) for n in range(1, 120000))
        path = manifest_dir("big-raw.tsv", "rsid\tchromosome\tposition\tgenotype\n" + body)
        size = os.path.getsize(path)
        seen = []
        real_open = builtins.open

        class Counting:
            def __init__(self, fh):
                self.fh = fh

            def __enter__(self):
                return self

            def __exit__(self, *a):
                self.fh.close()

            def __iter__(self):
                for line in self.fh:
                    seen.append(len(line))
                    yield line

            def read(self, *a):
                data = self.fh.read(*a)
                seen.append(len(data))
                return data

            def readline(self, *a):
                data = self.fh.readline(*a)
                seen.append(len(data))
                return data

        def spy(file, mode="r", *a, **k):
            fh = real_open(file, mode, *a, **k)
            return Counting(fh) if str(file) == path else fh

        builtins.open = spy
        try:
            code, out, _ = _invoke(["--cache", d, "--array-manifest", path])
        finally:
            builtins.open = real_open
        return size > 2_000_000 and code == 1 and not out.strip() and 0 < sum(seen) < 65536
    attempt("S0.F1_manifest_refusal_does_not_read_the_whole_file", manifest_refusal_does_not_read_the_whole_file)

    def manifest_refusal_computes_no_hash():
        import suggest_targets
        d = _cache_with([row(900001)])
        path = manifest_dir("raw-hash.tsv", "rsid\tchromosome\tposition\tgenotype\nrs900001\t7\t1000\tAG\n")
        calls, real = [], suggest_targets.hashlib.sha256
        suggest_targets.hashlib.sha256 = lambda *a, **k: calls.append(1) or real(*a, **k)
        try:
            code, _, _ = _invoke(["--cache", d, "--array-manifest", path])
            refused_calls = len(calls)
            ok_path = manifest_dir("ok-hash.txt", "rs900001\n")
            code2, _, _ = _invoke(["--cache", d, "--array-manifest", ok_path])
        finally:
            suggest_targets.hashlib.sha256 = real
        return code == 1 and refused_calls == 0 and code2 == 0 and len(calls) >= 1
    attempt("S0.F1_manifest_refusal_computes_no_hash", manifest_refusal_computes_no_hash)

    def manifest_accepts_legitimate_public_formats():
        d = _cache_with([row(900001), row(900002, chrom="8"), row(900003, chrom="9")])
        files = {
            "plain.txt": "# public array content list\nrs900001\n\nRS900002\n",
            "onecol.csv": "rsid\nrs900001\nrs900002\n",
            "onecol-snp.tsv": "SNP\nrs900001\nrs900002\n",
            "map.tsv": "IlmnID\tName\tIlmnStrand\tChr\tMapInfo\n1\trs900001\tTOP\t7\t1000\n"
                       "2\trs900002\tBOT\t8\t2000\n3\texm1234\tTOP\tX\t5\n",
            "map.csv": "Name,Chr,MapInfo\nrs900001,7,1000\nrs900002,8,2000\n",
        }
        for name, text in files.items():
            path = manifest_dir(name, text)
            code, out, _ = _invoke(["--cache", d, "--array-manifest", path])
            if code != 0:
                return False
            doc = json.loads(out)
            if sorted(_rsids(doc)) != ["rs900001", "rs900002"] or doc["array_content"] != "manifest":
                return False
            if doc["array_manifest_sha256"] != hashlib.sha256(_read(path)).hexdigest():
                return False
        return True
    attempt("S0.F1_manifest_accepts_legitimate_public_formats", manifest_accepts_legitimate_public_formats)

    # ------------------------------------------------ duplicates / ambiguity
    def duplicate_rows_merge_and_ambiguous_rsids_drop():
        rows = [row(900001), row(900001, gene="TESTA"),
                row(900002, alt="C", chrom="8"), row(900002, alt="G", chrom="8"),
                row(900003, cond="Condition A", chrom="9"), row(900003, cond="Condition B", chrom="9")]
        code, doc, err = _suggest(rows)
        return (code == 0 and _rsids(doc) == ["rs900001"]
                and doc["counts"]["merged_duplicate_rows"] == 1
                and doc["counts"]["ambiguous_rsids"] == 2
                and "ambiguous_rsids: 2" in err and "merged_duplicate_rows: 1" in err)
    attempt("S0.duplicate_rows_merge_and_ambiguous_rsids_drop",
            duplicate_rows_merge_and_ambiguous_rsids_drop)

    # ------------------------------------------------ determinism and order
    def output_is_deterministic_and_sorted():
        rows = [row(900005, chrom="10", pos="50", start="50"), row(900002, chrom="2", pos="900", start="900"),
                row(900004, chrom="2", pos="100", start="100"), row(900003, chrom="2", pos="100", start="100"),
                row(900001, chrom="1", pos="5", start="5"), row(900006, chrom="22", pos="1", start="1")]
        outs = []
        for ordered in (rows, list(reversed(rows)), rows[3:] + rows[:3]):
            d = tempfile.mkdtemp()
            write_summary(d, ordered)
            code, out, err = _invoke(["--cache", d])
            if code != 0:
                return False
            outs.append(out)
        doc = json.loads(outs[0])
        order = [v["rsid"] for v in doc["variants"]]
        return (outs[0] == outs[1] == outs[2]
                and order == ["rs900001", "rs900003", "rs900004", "rs900002", "rs900005", "rs900006"]
                and outs[0].endswith("\n"))
    attempt("S0.output_is_deterministic_and_sorted", output_is_deterministic_and_sorted)

    def plain_and_gz_cache_files_give_the_same_output():
        rows = [row(900001), row(900002, chrom="8")]
        a, b = tempfile.mkdtemp(), tempfile.mkdtemp()
        write_summary(a, rows)
        write_summary(b, rows, name="variant_summary.txt")
        ca, oa, _ = _invoke(["--cache", a])
        cb, ob, _ = _invoke(["--cache", b])
        da, db = json.loads(oa), json.loads(ob)
        same = da["variants"] == db["variants"] and da["counts"] == db["counts"]
        return (ca == 0 and cb == 0 and same and len(da["variants"]) == 2
                and da["source"]["file"] == "variant_summary.txt.gz"
                and db["source"]["file"] == "variant_summary.txt")
    attempt("S0.plain_and_gz_cache_files_give_the_same_output", plain_and_gz_cache_files_give_the_same_output)

    # ------------------------------------------------ cache and privacy
    def missing_cache_file_fails_clearly():
        d = tempfile.mkdtemp()
        _write(os.path.join(d, "clinvar.tsv"), "RS# (dbSNP)\tAssembly\n")  # the small subset is not the source
        code, out, err = _invoke(["--cache", d])
        return code == 1 and not out.strip() and "variant_summary" in err and "fetch" in err
    attempt("S0.missing_cache_file_fails_clearly", missing_cache_file_fails_clearly)

    def missing_required_column_fails():
        d = tempfile.mkdtemp()
        write_summary(d, [row(900001)], header=[h for h in HEADER if h != "ReviewStatus"])
        code, out, err = _invoke(["--cache", d])
        return code == 1 and not out.strip() and "ReviewStatus" in err
    attempt("S0.missing_required_column_fails", missing_required_column_fails)

    def summary_prints_counts_only_never_an_rsid():
        rows = [row(900001), row(900002, sig="Benign", chrom="8"), row(900003, chrom="X"),
                row(900004, ref="A", alt="T", chrom="9")]
        code, doc, err = _suggest(rows)
        return (code == 0 and "rows read: 4" in err and "candidates: 1" in err
                and not re.search(r"rs\d", err) and "9000" not in err)
    attempt("S0.summary_prints_counts_only_never_an_rsid", summary_prints_counts_only_never_an_rsid)

    def error_messages_carry_no_rsid():
        d = tempfile.mkdtemp()
        write_summary(d, [row(900001)])
        path = os.path.join(tempfile.mkdtemp(), "bad.txt")
        _write(path, "rs900001\nnot an rsid line\n")
        _, _, err = _invoke(["--cache", d, "--array-manifest", path])
        return err.strip() != "" and "rs900001" not in err
    attempt("S0.error_messages_carry_no_rsid", error_messages_carry_no_rsid)

    def never_imports_raw_file_readers():
        # D-S0-1: the finder cannot read a raw file because it imports nothing
        # that parses one (the parser, the annotator, the raw-file inspector).
        with open(TOOL) as fh:
            tree = ast.parse(fh.read())
        banned = {"ancestry", "annotate", "check_raw", "stage2", "snp_insights"}
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [a.name.split(".")[0] for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [(node.module or "").split(".")[0]]
            else:
                continue
            if banned & set(names):
                return False
        return True
    attempt("S0.D_S0_1_never_imports_raw_file_readers", never_imports_raw_file_readers)

    # ------------------------------------------------ draft refusal
    def draft_file_is_refused_by_build_panel():
        import build_panel
        d = tempfile.mkdtemp()
        draft = os.path.join(d, "draft.json")
        out = os.path.join(d, "panel.json")
        with open(os.path.join(ROOT, "data", "targets.sample.json")) as fh:
            targets = json.load(fh)
        targets["draft"] = True
        _write(draft, json.dumps(targets))
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            code = build_panel.main(["--targets", draft, "--clinvar",
                                     os.path.join(ROOT, "fixtures", "sources", "clinvar.sample.tsv"),
                                     "-o", out])
        refused = code == 1 and not os.path.lexists(out) and "draft" in err.getvalue()
        # the same file without the marker builds, so the refusal is the marker alone
        del targets["draft"]
        ok_path = os.path.join(d, "ok.json")
        _write(ok_path, json.dumps(targets))
        with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
            code2 = build_panel.main(["--targets", ok_path, "--clinvar",
                                      os.path.join(ROOT, "fixtures", "sources", "clinvar.sample.tsv"),
                                      "-o", out])
        return refused and code2 == 0 and os.path.isfile(out)
    attempt("S0.draft_file_is_refused_by_build_panel", draft_file_is_refused_by_build_panel)

    def draft_marker_value_does_not_matter_and_build_function_refuses():
        import build_panel
        with open(os.path.join(ROOT, "data", "targets.sample.json")) as fh:
            targets = json.load(fh)
        for value in (True, False, "yes", 1, None):
            targets["draft"] = value
            try:
                build_panel.build(targets, [])
            except ValueError as exc:
                if "draft" not in str(exc):
                    return False
            else:
                return False
        return True
    attempt("S0.draft_marker_any_value_refused_by_build", draft_marker_value_does_not_matter_and_build_function_refuses)

    def finder_output_is_refused_by_build_panel_as_written():
        d = tempfile.mkdtemp()
        write_summary(d, [row(900001)])
        out = os.path.join(d, "draft.json")
        code, _, _ = _invoke(["suggest-targets", "--cache", d, "-o", out], via_cli=True)
        if code != 0:
            return False
        import build_panel
        panel = os.path.join(d, "panel.json")
        with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
            code = build_panel.main(["--targets", out, "-o", panel])
        return code == 1 and not os.path.lexists(panel)
    attempt("S0.finder_output_is_refused_by_build_panel_as_written",
            finder_output_is_refused_by_build_panel_as_written)

    # ------------------------------------------------ output guard (CLI)
    def output_guard_no_clobber_and_force():
        d = tempfile.mkdtemp()
        write_summary(d, [row(900001)])
        out = os.path.join(d, "out.json")
        _write(out, "keep me")
        before = _read(out)
        code, _, err = _invoke(["suggest-targets", "--cache", d, "-o", out], via_cli=True)
        if code != 1 or _read(out) != before or "--force" not in err:
            return False
        code, _, _ = _invoke(["suggest-targets", "--cache", d, "-o", out, "--force"], via_cli=True)
        return code == 0 and json.loads(_read(out))["draft"] is True
    attempt("S0.output_guard_no_clobber_and_force", output_guard_no_clobber_and_force)

    def output_guard_symlink_refused():
        d = tempfile.mkdtemp()
        write_summary(d, [row(900001)])
        target = os.path.join(d, "target.json")
        _write(target, "keep me")
        link = os.path.join(d, "link.json")
        os.symlink(target, link)
        before = _read(target)
        for extra in ([], ["--force"]):
            code, _, err = _invoke(["suggest-targets", "--cache", d, "-o", link] + extra, via_cli=True)
            if code != 1 or _read(target) != before or not os.path.islink(link):
                return False
        return True
    attempt("S0.output_guard_symlink_refused", output_guard_symlink_refused)

    def output_guard_inside_repository_refused_without_force():
        d = tempfile.mkdtemp()
        write_summary(d, [row(900001)])
        inside = os.path.join(ROOT, "suggest-targets-guard-test-output.json")
        if os.path.lexists(inside):
            return False
        code, _, err = _invoke(["suggest-targets", "--cache", d, "-o", inside], via_cli=True)
        return code == 1 and not os.path.lexists(inside) and "repository" in err
    attempt("S0.output_guard_inside_repository_refused_without_force",
            output_guard_inside_repository_refused_without_force)

    def output_is_private_mode_and_umask_restored():
        d = tempfile.mkdtemp()
        write_summary(d, [row(900001)])
        out = os.path.join(d, "out.json")
        before = os.umask(0o022)
        os.umask(before)
        code, _, _ = _invoke(["suggest-targets", "--cache", d, "-o", out], via_cli=True)
        after = os.umask(0o022)
        os.umask(after)
        return code == 0 and (os.stat(out).st_mode & 0o777) == 0o600 and after == before
    attempt("S0.output_is_private_mode_and_umask_restored", output_is_private_mode_and_umask_restored)

    def cli_forwards_arguments_verbatim():
        import importlib
        mod = importlib.import_module("suggest_targets")
        orig, seen = mod.main, []
        mod.main = lambda argv: seen.append(list(argv)) or 0
        try:
            d = tempfile.mkdtemp()
            out = os.path.join(d, "o.json")
            args = ["--cache", d, "--min-stars", "2", "-o", out]
            code, _, _ = _invoke(["suggest-targets"] + args, via_cli=True)
        finally:
            mod.main = orig
        return code == 0 and seen == [args]
    attempt("S0.cli_forwards_arguments_verbatim", cli_forwards_arguments_verbatim)

    # ------------------------------------------------ docs
    def doc_section():
        with open(REFERENCE_DATA) as fh:
            text = fh.read()
        m = re.search(r"^## Candidate finder.*?(?=^## |\Z)", text, re.S | re.M)
        return m.group(0) if m else None

    def docs_section_states_the_contract():
        sec = doc_section()
        if sec is None:
            return False
        flat = " ".join(sec.split()).lower()
        for phrase in ("candidates for review, not findings", "never reads a raw file",
                       "array_content: unverified", "array_content: manifest", "sha256",
                       "draft", "`build-panel` refuses a targets file that carries the `draft` key", "palindromic", "effect_allele",
                       "no assayability claim", "never fetches", "autosomal",
                       "likely pathogenic", "conflicting", "not provided", "min-stars",
                       "no option that takes a raw file", "uncovered-candidate",
                       "rsid-only list", "genotype-looking", "before it reads the rest",
                       "condition_filter"):
            if phrase not in flat:
                return False
        return "--raw" not in sec
    attempt("S0.docs_section_states_the_contract", docs_section_states_the_contract)

    def docs_stars_table_matches_the_code():
        import suggest_targets
        sec = doc_section()
        if sec is None:
            return False
        rows_ = re.findall(r"^\|\s*`([^`]+)`\s*\|\s*(\d)\s*\|\s*$", sec, re.M)
        if len(rows_) < 5:
            return False
        return all(suggest_targets.review_stars(s) == int(n) for s, n in rows_)
    attempt("S0.docs_stars_table_matches_the_code", docs_stars_table_matches_the_code)

    def docs_name_every_filter_reason_code():
        sec = doc_section()
        if sec is None:
            return False
        return all(code in sec for code in FILTERS)
    attempt("S0.docs_name_every_filter_reason_code", docs_name_every_filter_reason_code)


def main():
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    import runtmp
    runtmp.activate(tool="test_suggest_targets")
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
