# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 ctkolb
"""Candidate finder: list high-confidence pathogenic ClinVar variants for curation.

Reads the ClinVar `variant_summary` file that `fetch` already left in the cache
(`variant_summary.txt.gz`, or the plain `.txt`) and writes a DRAFT targets file
of candidates for a person to review. The list is candidates for review, not
findings: nothing here is curated, clinical or a claim about anyone.

    python -m snp_insights suggest-targets --cache ~/.cache/snp-insights \
        --array-manifest public-array-rsids.txt -o draft-candidates.json

It never fetches anything and never reads a raw DNA file or anyone's coverage.
Array relevance comes only from an optional public manifest the caller names.
The stderr summary prints counts only, never an rsID.

Filters, applied in this order; each row is counted once, at the first filter
that rejects it (the reason codes are the keys of `counts.excluded`):

    pathogenicity   ClinicalSignificance is Pathogenic, Likely pathogenic or
                    Pathogenic/Likely pathogenic (conflicting rows are out)
    review_status   review stars >= --min-stars (default 3)
    placement       single-nucleotide variant, valid rsID, GRCh37 placement
    autosomal       chromosome 1 to 22
    palindromic     A/T and C/G sites (the strand cannot be told apart)
    condition       exactly one named condition (placeholders do not count)
    condition_text  the optional --condition-contains text
    manifest        the optional --array-manifest rsID list

The output is a draft: top-level `draft` marker, `effect_allele` left blank, a
reason and provenance per record. `build-panel` refuses it until a person
removes the marker.
"""
import argparse
import csv
import gzip
import hashlib
import json
import os
import re
import sys

import evidence

review_stars = evidence.review_stars

SOURCE_NAMES = ("variant_summary.txt.gz", "variant_summary.txt")
PATHOGENIC = frozenset({"pathogenic", "likely pathogenic", "pathogenic/likely pathogenic"})
PLACEHOLDER_CONDITIONS = frozenset({"not provided", "not specified", "see cases", "none", "-", "na", "n/a"})
AUTOSOMES = frozenset(str(n) for n in range(1, 23))
PALINDROMIC = (frozenset("AT"), frozenset("CG"))
MANIFEST_COLUMNS = ("rsid", "rs_id", "rs#", "rs id", "snp", "snp_id", "snpid", "marker",
                    "markername", "name", "id")
FILTER_ORDER = ("pathogenicity", "review_status", "placement", "autosomal", "palindromic",
                "condition", "condition_text", "manifest")

NOTE = ("DRAFT list of candidates for review, from the public ClinVar variant_summary file. "
        "Not curated, not clinical, not findings. effect_allele is blank on purpose: a person "
        "must choose it, and must resolve strand, before any entry is used. build-panel refuses "
        "this file while the top-level draft marker is present.")
_RSID = re.compile(r"^rs[0-9]+$")
_DIGITS = re.compile(r"^[0-9]+$")


class InputError(Exception):
    """A problem with a named input file; the message never carries an rsID."""


# --------------------------------------------------------------------- reading

def _open_text(path):
    if path.endswith(".gz"):
        return gzip.open(path, "rt", newline="")
    return open(path, "r", newline="")


def find_source(cache):
    for name in SOURCE_NAMES:
        path = os.path.join(cache, name)
        if os.path.isfile(path) and os.path.getsize(path) > 0:
            return path
    raise InputError("no ClinVar variant_summary file in the cache; run `snp-insights fetch` "
                     "first (expected variant_summary.txt.gz)")


def _index(header):
    return {h.strip().lstrip("#").strip().lower(): i for i, h in enumerate(header)}


def _need(idx, *names):
    for n in names:
        if n.lower() in idx:
            return idx[n.lower()]
    return None


def _columns(header):
    idx = _index(header)
    cols = {
        "sig": _need(idx, "ClinicalSignificance"),
        "review": _need(idx, "ReviewStatus"),
        "type": _need(idx, "Type"),
        "rs": _need(idx, "RS# (dbSNP)", "RS#(dbSNP)", "RS#"),
        "asm": _need(idx, "Assembly"),
        "chrom": _need(idx, "Chromosome"),
        "cond": _need(idx, "PhenotypeList"),
        "gene": _need(idx, "GeneSymbol"),
        "pos": _need(idx, "PositionVCF"),
        "start": _need(idx, "Start"),
        "ref_vcf": _need(idx, "ReferenceAlleleVCF"),
        "alt_vcf": _need(idx, "AlternateAlleleVCF"),
        "ref": _need(idx, "ReferenceAllele"),
        "alt": _need(idx, "AlternateAllele"),
    }
    missing = [name for name, key in (
        ("ClinicalSignificance", "sig"), ("ReviewStatus", "review"), ("Type", "type"),
        ("RS# (dbSNP)", "rs"), ("Assembly", "asm"), ("Chromosome", "chrom"),
        ("PhenotypeList", "cond")) if cols[key] is None]
    if cols["pos"] is None and cols["start"] is None:
        missing.append("PositionVCF or Start")
    if (cols["ref_vcf"] is None or cols["alt_vcf"] is None) and (cols["ref"] is None or cols["alt"] is None):
        missing.append("ReferenceAlleleVCF/AlternateAlleleVCF or ReferenceAllele/AlternateAllele")
    if missing:
        raise InputError("the ClinVar file lacks required column(s): " + ", ".join(missing))
    return cols


def _cell(row, i):
    if i is None or i >= len(row):
        return ""
    return row[i].strip()


def _alleles(row, cols):
    for ref_key, alt_key in (("ref_vcf", "alt_vcf"), ("ref", "alt")):
        ref, alt = _cell(row, cols[ref_key]), _cell(row, cols[alt_key])
        if ref and alt and ref not in ("-", "na") and alt not in ("-", "na"):
            return ref.upper(), alt.upper()
    return "", ""


def _position(row, cols):
    for key in ("pos", "start"):
        value = _cell(row, cols[key])
        if _DIGITS.fullmatch(value) and int(value) > 0:
            return int(value)
    return None


def _conditions(cell):
    """The distinct named conditions of a PhenotypeList cell (case-insensitive)."""
    seen, named = set(), []
    for part in cell.split("|"):
        name = part.strip()
        key = name.lower()
        if not name or key in PLACEHOLDER_CONDITIONS or key in seen:
            continue
        seen.add(key)
        named.append(name)
    return named


# -------------------------------------------------------------------- manifest
#
# Manifest contract. A public array manifest is either an rsID-only list (one rsID
# per line, blank lines and '#' comments ignored; an optional single header line
# naming the rsID column), or a CSV/TSV table with a header row in which the only
# column the finder uses is an rsID column. The finder must never let a person's
# own raw DNA file act as a manifest, so it refuses any input that looks like one,
# by three independent signals (any one refuses):
#   1. a '#' comment line that names a consumer-genetics vendor or a raw data file;
#   2. a header column whose name is a genotype or allele-call name;
#   3. a genotype-looking value (an allele pair or call such as AG, A/G, [A/G], --,
#      00, DI) in any cell that is not an rsID, on any row.
# A table with no header row (its first row already holds an rsID) is refused too.
# The checks run row by row and stop at the first hit, so a raw file is refused from
# its header or first rows, before the rest is read; the file is hashed only after
# it has passed, in a second pass.

RAW_COMMENT = re.compile(r"ancestry|23andme|myheritage|living\s*dna|family\s*tree|raw\s+data|"
                         r"genotype|data\s+file\s+generated|genome\s+build|array\s+version", re.I)
RAW_HEADER_PARTS = ("allele", "genotype", "zygosity", "diplotype", "call")
RAW_HEADER_NAMES = frozenset({"gt", "a1", "a2", "result", "results", "base", "bases"})
GENOTYPE_VALUE = re.compile(r"^\[?[ACGTDI0-]?[/|,;]?[ACGTDI0-]\]?$|^[ACGTDI]$", re.I)
_RAW_LIKE = "the array manifest looks like a raw DNA file ({why}); give a public array content list instead"


def _genotype_looking(value):
    v = value.strip().strip('"').strip()
    if len(v) < 1 or len(v) > 5:
        return False
    if v.upper() in ("0", "-"):
        return False
    return bool(GENOTYPE_VALUE.match(v)) and any(ch.upper() in "ACGTDI0-" for ch in v)


def _raw_header(name):
    key = re.sub(r"[^a-z0-9]", "", name.lower())
    return key in RAW_HEADER_NAMES or any(part in key for part in RAW_HEADER_PARTS)


def _manifest_lines(fh, counter):
    """Decoded, non-blank lines of a binary file object; every '#' comment line is
    checked for raw-file wording and dropped."""
    first = True
    for raw in fh:
        counter[0] += len(raw)
        line = raw.decode("utf-8-sig" if first else "utf-8", errors="replace").rstrip("\r\n")
        first = False
        if not line.strip():
            continue
        if line.lstrip().startswith("#"):
            if RAW_COMMENT.search(line):
                raise InputError(_RAW_LIKE.format(why="its comment header names a raw data file"))
            continue
        yield line


def _scan_manifest(path):
    found, size = set(), [0]
    with open(path, "rb") as fh:
        lines = _manifest_lines(fh, size)
        first = next(lines, None)
        if first is None:
            raise InputError("the array manifest names no rsID")
        delim = "\t" if "\t" in first else ("," if "," in first else None)
        if delim is None:
            head = first.strip().lower()
            if _RSID.fullmatch(head):
                found.add(head)
            elif head not in MANIFEST_COLUMNS:
                raise InputError("the array manifest has a line that is not an rsID (line 1 of "
                                 "the non-comment lines)")
            for n, line in enumerate(lines, 2):
                value = line.strip().lower()
                if not _RSID.fullmatch(value):
                    raise InputError("the array manifest has a line that is not an rsID (line %d "
                                     "of the non-comment lines)" % n)
                found.add(value)
        else:
            header = next(csv.reader([first], delimiter=delim))
            if any(_RSID.fullmatch(c.strip().lower()) for c in header):
                raise InputError("the array manifest is a table without a header row; give an "
                                 "rsID-only list, or a table with a header that names an rsID column")
            if any(_raw_header(c) for c in header):
                raise InputError(_RAW_LIKE.format(why="it has genotype or allele-call columns"))
            names = [c.strip().lower() for c in header]
            col = next((i for i, c in enumerate(names) if c in MANIFEST_COLUMNS), None)
            if col is None:
                raise InputError("the array manifest has no rsID column (expected a header such "
                                 "as rsid, snp, or name)")
            for rec in csv.reader(lines, delimiter=delim):
                for i, cell in enumerate(rec):
                    value = cell.strip().lower()
                    if i == col and _RSID.fullmatch(value):
                        found.add(value)
                    elif not _RSID.fullmatch(value) and _genotype_looking(cell):
                        raise InputError(_RAW_LIKE.format(why="it has genotype-looking values"))
    if not found:
        raise InputError("the array manifest names no rsID")
    return found, size[0]


def read_manifest(path):
    """Return ({'rs123', ...}, sha256 of the file bytes) for a public array rsID list.

    See the contract above: raw-DNA-like input is refused row by row, and the file
    is hashed only after it passed."""
    try:
        found, size = _scan_manifest(path)
        digest = hashlib.sha256()
        total = 0
        with open(path, "rb") as fh:
            for block in iter(lambda: fh.read(65536), b""):
                total += len(block)
                digest.update(block)
    except OSError as exc:
        raise InputError("cannot read the array manifest: %s" % exc.strerror)
    if total != size:
        raise InputError("the array manifest changed while it was being read")
    return found, digest.hexdigest()


# -------------------------------------------------------------------- finding

def _reject_reason(row, cols, min_stars):
    """The first filter that rejects the row, else None; plus the parsed fields."""
    sig = _cell(row, cols["sig"])
    if sig.lower() not in PATHOGENIC:
        return "pathogenicity", None
    review = _cell(row, cols["review"])
    stars = review_stars(review)
    if stars is None or stars < min_stars:
        return "review_status", None
    rs = _cell(row, cols["rs"])
    ref, alt = _alleles(row, cols)
    position = _position(row, cols)
    asm = _cell(row, cols["asm"])
    if (_cell(row, cols["type"]).lower() != "single nucleotide variant"
            or not _DIGITS.fullmatch(rs) or int(rs) <= 0
            or not asm.startswith("GRCh37") or position is None
            or len(ref) != 1 or len(alt) != 1 or ref not in "ACGT" or alt not in "ACGT"
            or ref == alt):
        return "placement", None
    chrom = _cell(row, cols["chrom"])
    if chrom not in AUTOSOMES:
        return "autosomal", None
    if {ref, alt} in PALINDROMIC:
        return "palindromic", None
    named = _conditions(_cell(row, cols["cond"]))
    if len(named) != 1:
        return "condition", None
    fields = {"rsid": "rs" + str(int(rs)), "gene": _cell(row, cols["gene"]), "condition": named[0],
              "chrom": chrom, "position": position, "ref": ref, "alt": alt,
              "sig": sig, "review": review, "stars": stars, "asm": asm}
    return None, fields


def suggest(path, min_stars=3, condition_contains=None, manifest=None):
    """Return (records, counts) for a variant_summary file; see the module docstring."""
    excluded = {name: 0 for name in FILTER_ORDER}
    rows_read = 0
    kept = {}
    merged = 0
    needle = condition_contains.lower() if condition_contains else None
    with _open_text(path) as fh:
        header = fh.readline().rstrip("\r\n").split("\t")
        cols = _columns(header)
        for line in fh:
            if not line.strip() or line.startswith("#"):
                continue
            rows_read += 1
            row = line.rstrip("\r\n").split("\t")
            reason, fields = _reject_reason(row, cols, min_stars)
            if reason is None and needle is not None and needle not in fields["condition"].lower():
                reason = "condition_text"
            if reason is None and manifest is not None and fields["rsid"] not in manifest:
                reason = "manifest"
            if reason is not None:
                excluded[reason] += 1
                continue
            key = (fields["alt"], fields["condition"].lower())
            slot = kept.setdefault(fields["rsid"], {})
            if key in slot:
                merged += 1
                if fields["stars"] > slot[key]["stars"]:
                    slot[key] = fields
            else:
                slot[key] = fields
    records, ambiguous = [], 0
    for rsid, slot in kept.items():
        if len(slot) > 1:
            ambiguous += 1
            continue
        records.append(_record(next(iter(slot.values()))))
    records.sort(key=lambda r: (int(r["provenance"]["clinvar_chromosome"]),
                                r["provenance"]["clinvar_position"], r["rsid"]))
    counts = {"rows_read": rows_read, "excluded": excluded,
              "merged_duplicate_rows": merged, "ambiguous_rsids": ambiguous,
              "candidates": len(records)}
    return records, counts


def _record(f):
    reason = ("ClinVar %s, %d review stars (%s), one named condition, GRCh37 autosomal "
              "single-nucleotide variant, not palindromic; effect allele and strand not set"
              % (f["sig"], f["stars"], f["review"] or "no review status"))
    return {
        "rsid": f["rsid"], "gene": f["gene"], "condition": f["condition"],
        "assayability": "snp", "cls": "pathogenic", "effect_allele": "", "category": "carrier",
        "reason": reason,
        "provenance": {
            "source": "ClinVar variant_summary", "assembly": f["asm"],
            "clinical_significance": f["sig"], "review_status": f["review"],
            "review_stars": f["stars"], "clinvar_chromosome": f["chrom"],
            "clinvar_position": f["position"], "clinvar_reference_allele": f["ref"],
            "clinvar_alternate_allele": f["alt"],
        },
    }


def build_document(records, counts, min_stars, condition_contains, manifest_sha, source_name):
    doc = {
        "_note": NOTE,
        "draft": True,
        "genome_build": "GRCh37",
        "array_content": "manifest" if manifest_sha else "unverified",
    }
    if manifest_sha:
        doc["array_manifest_sha256"] = manifest_sha
    doc["source"] = {"name": "ClinVar variant_summary", "file": source_name}
    doc["filters"] = {"min_stars": min_stars, "condition_filter": bool(condition_contains)}
    doc["counts"] = counts
    doc["variants"] = records
    return doc


def summary_lines(counts):
    """The stderr summary: counts only, never an rsID."""
    lines = ["rows read: %d" % counts["rows_read"]]
    lines += ["excluded %s: %d" % (name, counts["excluded"][name]) for name in FILTER_ORDER]
    lines += ["merged_duplicate_rows: %d" % counts["merged_duplicate_rows"],
              "ambiguous_rsids: %d" % counts["ambiguous_rsids"],
              "candidates: %d" % counts["candidates"]]
    return ["suggest-targets: " + ln for ln in lines]


# ------------------------------------------------------------------------ main

def _stars(value):
    try:
        n = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("must be a whole number from 0 to 4")
    if not 0 <= n <= 4:
        raise argparse.ArgumentTypeError("must be a whole number from 0 to 4")
    return n


def build_parser():
    ap = argparse.ArgumentParser(
        prog="snp-insights suggest-targets",
        description="List high-confidence pathogenic ClinVar variants as a DRAFT targets file "
                    "of candidates for review (not findings). Reads the cached "
                    "variant_summary file; never fetches and never reads a raw DNA file.")
    ap.add_argument("--cache", default=os.path.expanduser("~/.cache/snp-insights"),
                    help="cache directory from fetch (default ~/.cache/snp-insights)")
    ap.add_argument("--min-stars", type=_stars, default=3,
                    help="minimum ClinVar review stars, 0 to 4 (default 3)")
    ap.add_argument("--condition-contains", metavar="TEXT",
                    help="keep only candidates whose condition contains TEXT (case-insensitive)")
    ap.add_argument("--array-manifest", metavar="FILE",
                    help="public array rsID list (one per line, or a CSV/TSV with an rsID "
                         "column); keeps only rsIDs it names")
    ap.add_argument("-o", "--out", metavar="OUT", help="output file (default: stdout)")
    ap.add_argument("--force", action="store_true",
                    help="overwrite OUT; the snp-insights command enforces the output guard")
    return ap


def parse_args(argv):
    """Parse exactly as `main` does; the CLI uses it to see -o and --force before running."""
    return build_parser().parse_args(argv)


def main(argv=None):
    args = parse_args(argv)

    try:
        source = find_source(args.cache)
        manifest, manifest_sha = (None, None)
        if args.array_manifest:
            manifest, manifest_sha = read_manifest(args.array_manifest)
        records, counts = suggest(source, min_stars=args.min_stars,
                                  condition_contains=args.condition_contains, manifest=manifest)
    except InputError as exc:
        print("suggest-targets: " + str(exc), file=sys.stderr)
        return 1
    except (OSError, UnicodeError, EOFError) as exc:
        print("suggest-targets: cannot read the ClinVar file: %s" % type(exc).__name__,
              file=sys.stderr)
        return 1

    doc = build_document(records, counts, args.min_stars, args.condition_contains,
                         manifest_sha, os.path.basename(source))
    text = json.dumps(doc, indent=2) + "\n"
    for line in summary_lines(counts):
        print(line, file=sys.stderr)
    if args.out:
        with open(args.out, "w") as fh:
            fh.write(text)
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
