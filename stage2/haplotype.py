# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 ctkolb
"""Stage 2: the pharmacogenomic gene caller (docs/pharmacogenomics.md PGX-6 to PGX-13, PGX-15, PGX-16, PGX-22).

Pure functions, no I/O, no network. The caller takes one gene's allele-definition rows (table T7), its
diplotype-to-phenotype rows (table T8) and the per-marker call states the annotator computed, and returns the
gene state and the `pgx` object of the findings schema (PGX-5).

Rules kept here, in code and never by a model:
- PGX-9: a marker that is not measured (not covered, no call, uninterpretable, or an unresolved palindromic
  marker, PGX-7) is never read as the reference allele. The haplotype that carries no tested allele is the
  internal sentinel REFERENCE, never `*1`; a T7 row may not name `*1`, and no output holds a diplotype string.
- PGX-8: the confirmed set holds each named allele with its minimum copy count over every diplotype consistent
  with the measured markers; an allele missing from one consistent diplotype is not confirmed. (amended: r239-1) The
  consistent diplotypes include the gene's superset alleles: source alleles that carry exactly the tested letters of a
  T7 allele and other, untested positions. A diplotype with one has no recorded term, so no term is given for it.
- PGX-10, PGX-11: a phenotype term only for a complete haplotype gene with a confirmed allele whose consistent
  diplotypes map to one recorded term of the closed vocabulary; unphased het/het with two terms gives none.
- PGX-6: the gene state by the derivation table and its precedence order.
- PGX-13: a single-marker gene is reported marker by marker, with copy counts and never a term; an X marker is
  counted only and never gives a term.
"""
import itertools
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
from prompts import (GENE_SYMBOL_RE, MARKER_LABEL_RE, MARKER_LABELS, PHENOTYPE_TERMS, RSID_RE,  # noqa: E402
                     STAR_ALLELE_RE)

# The haplotype with none of the tested alleles. Internal only: never printed, never `*1`.
REFERENCE = "reference"
REFERENCE_STAR = "*1"

MARKER_STATES = ("detected", "covered_reference", "covered_nocall", "covered_uninterpretable", "not_covered",
                 "not_assayable")
MEASURED_STATES = ("detected", "covered_reference")
# PGX-6 precedence when several conditions hold.
PRECEDENCE = ("detected", "covered_uninterpretable", "covered_nocall", "not_covered", "covered_reference")
# Copies of the effect allele that an autosomal call establishes (PGX-20 AS-1: het or hom_alt only).
COPIES = {"het": 1, "hom_alt": 2}
GENE_CLASSES = ("haplotype", "single")

# T7 (PGX-22): one row per defining marker and allele. PGX-7 reconciliation tokens and the PGX-17 license flag.
T7_FIELDS = ("gene", "rsid", "allele_name", "effect_allele", "strand_reconciliation", "function_term",
             "phenotype_contribution", "actionable_drugs", "source_id", "license_confirmed", "retrieved")
# r224 D-D1, D-D2: two optional columns. `source_allele_name` is `-` or the full source name that holds the star name in
# parentheses after a variant description (or equals it); `source_alleles` is `-` or the star names a marker carries.
SOURCE_NAME_RE = re.compile(r"([^()]+) \((\*[0-9]{1,3}[A-Z]?)\)")


def _one_exact_line(text):
    """r228-J: a non-blank, unpadded text of one line (no line break of any kind, no leading or trailing space)."""
    return isinstance(text, str) and text != "" and text == text.strip() and len(text.splitlines()) == 1 \
        and text.splitlines()[0] == text
T8_FIELDS = ("gene", "alleles", "term", "source_id")
# The CPIC allele-definition record of one gene (PGX-5 `function_source_id`): a DP-12 typed id of the guideline kind
# (r217-F8), `guideline:<id>` with the DP-12 id grammar; the code token `cpic-alleles:<gene>` is retired.
FUNCTION_SOURCE_RE = re.compile(r"guideline:[a-z][a-z0-9-]{2,60}")
ORIENTATION_RE = re.compile(r"orientation:(same|reverse)")
DRUG_ID_RE = re.compile(r"[a-z][a-z-]*")
DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
CPIC_LEVELS = ("A", "B")
MAX_CLAIM_DRUGS = 4  # PGX-16, owner decision Q-13


def star_key(name):
    """Deterministic order of star-allele names: number, then suffix (`*2` < `*2A` < `*10`)."""
    m = re.fullmatch(r"\*([0-9]+)([A-Z]?)", name)
    return (int(m.group(1)), m.group(2)) if m else (10 ** 6, name)


def _cell(row, key):
    value = row.get(key)
    return value  # r217-F5: one exact form; padding is an error, never normalized


def t7_row_problems(row):
    """PGX-22 grammar of one T7 row, PGX-7 reconciliation tokens and the PGX-17 license flag. Returns codes."""
    problems = []
    missing = [k for k in T7_FIELDS if k not in row]
    if missing:
        return ["t7-missing-%s" % k for k in missing]
    gene, rsid, name = _cell(row, "gene"), _cell(row, "rsid"), _cell(row, "allele_name")
    if not (isinstance(gene, str) and GENE_SYMBOL_RE.fullmatch(gene)):
        problems.append("t7-gene")
    if not (isinstance(rsid, str) and RSID_RE.fullmatch(rsid)):
        problems.append("t7-rsid")
    registered_label = MARKER_LABELS.get((gene, rsid)) if isinstance(gene, str) and isinstance(rsid, str) else None
    is_label = registered_label is not None and name == registered_label and MARKER_LABEL_RE.fullmatch(name) is not None
    valid_name = is_label if registered_label is not None else isinstance(name, str) and STAR_ALLELE_RE.fullmatch(name)
    if not valid_name:
        problems.append("t7-allele-name")
    elif name == REFERENCE_STAR:
        problems.append("t7-allele-name-reference")  # PGX-9: the reference allele is never a defining allele
    if _cell(row, "effect_allele") not in ("A", "C", "G", "T"):
        problems.append("t7-effect-allele")
    if "source_allele_name" in row:
        full = _cell(row, "source_allele_name")
        hit = SOURCE_NAME_RE.fullmatch(full) if isinstance(full, str) else None
        if is_label:  # D-D2: the source names of a labelled marker are free text without the table separators
            named = full == "-" or (_one_exact_line(full) and ";" not in full and "|" not in full)
        else:
            named = full == "-" or (isinstance(full, str) and full == name and STAR_ALLELE_RE.fullmatch(full)) \
                or (hit is not None and hit.group(2) == name and _one_exact_line(hit.group(1)))
        if not named:
            problems.append("t7-source-allele-name")
    carried = row.get("source_alleles") if "source_alleles" in row else None
    if is_label:
        names = carried.split(";") if isinstance(carried, str) and carried != "-" else []
        source_name = row.get("source_allele_name")
        named_nonstar = (isinstance(source_name, str) and bool(source_name.strip())
                         and source_name != "-" and not STAR_ALLELE_RE.search(source_name))
        if not ((carried == "-" and named_nonstar) or (isinstance(carried, str) and names and all(
                STAR_ALLELE_RE.fullmatch(n) for n in names) and names == sorted(set(names), key=star_key))):
            problems.append("t7-source-alleles")  # D-D2: required for a label row; star names in star order, no repeat
    elif "source_alleles" in row and carried != "-":
        problems.append("t7-source-alleles")
    source = _cell(row, "source_id")
    if not (isinstance(source, str) and FUNCTION_SOURCE_RE.fullmatch(source)):
        problems.append("t7-source-id")
    tokens = str(_cell(row, "strand_reconciliation") or "").split(";")
    orient = [t for t in tokens if ORIENTATION_RE.fullmatch(t)]
    dbsnp = [t for t in tokens if t.startswith("dbsnp:")]
    if len(orient) != 1:
        problems.append("t7-reconciliation-orientation")
    if dbsnp != ["dbsnp:%s" % rsid]:
        problems.append("t7-reconciliation-dbsnp")
    if source not in tokens:
        problems.append("t7-reconciliation-source")
    if any(t not in orient + dbsnp + [source] for t in tokens):
        problems.append("t7-reconciliation-token")
    for key in ("function_term", "phenotype_contribution"):
        text = _cell(row, key)
        if not (isinstance(text, str) and text and ";" not in text and "|" not in text):
            problems.append("t7-%s" % key.replace("_", "-"))
    drugs = _cell(row, "actionable_drugs")
    if not (drugs == "-" or (isinstance(drugs, str)
                              and all(DRUG_ID_RE.fullmatch(d) for d in drugs.split(",")))):
        problems.append("t7-actionable-drugs")
    if _cell(row, "license_confirmed") not in ("yes", "no"):
        problems.append("t7-license-flag")
    elif _cell(row, "license_confirmed") != "yes":
        problems.append("t7-license-unconfirmed")
    if not (isinstance(_cell(row, "retrieved"), str) and DATE_RE.fullmatch(_cell(row, "retrieved"))):
        problems.append("t7-retrieved")
    return problems


def label_function_problems(row, allele_functions):
    """PGX-5 (r224-D-D2): the T7 `function term` of a labelled marker asserts "No function" only when every allele that
    carries the marker has that function. `allele_functions` maps a source star name to its function term (the CPIC allele
    function table). Returns codes; a star-named row is not judged. (amended: r239-4) `allele_functions` is the verified
    carrier set of the gene's labelled marker: a carrier list that omits one of its alleles is refused
    (`t7-label-function-carriers`) whatever that allele's function, so unanimity is never judged over a shortened list."""
    name = row.get("allele_name")
    carried = row.get("source_alleles")
    if not (isinstance(name, str) and MARKER_LABEL_RE.fullmatch(name) and row.get("function_term") == "No function"):
        return []
    if not isinstance(carried, str) or carried in ("", "-"):
        return ["t7-label-function-unknown"]
    names = carried.split(";")
    if any(n not in allele_functions for n in names):
        return ["t7-label-function-unknown"]
    if any(n not in names for n in allele_functions):
        return ["t7-label-function-carriers"]
    if any(allele_functions[n] != "No function" for n in names):
        return ["t7-label-function-no-function"]
    return []


def t8_row_problems(row):
    """PGX-22 grammar of one T8 row: at most two named alleles (the rest of the diplotype is the reference
    haplotype, never named), a term of the closed vocabulary (PGX-10) and the gene's allele-definition source."""
    problems = []
    if any(k not in row for k in T8_FIELDS):
        return ["t8-missing-field"]
    alleles = row["alleles"]
    if not (isinstance(alleles, (list, tuple)) and len(alleles) <= 2
            and all(isinstance(a, str) and STAR_ALLELE_RE.fullmatch(a) and a != REFERENCE_STAR for a in alleles)):
        problems.append("t8-alleles")
    if row["term"] not in PHENOTYPE_TERMS:
        problems.append("t8-term-vocabulary")
    if not (isinstance(row["source_id"], str) and FUNCTION_SOURCE_RE.fullmatch(row["source_id"])):
        problems.append("t8-source-id")
    return problems


def allele_table(gene, t7_rows, allele_functions=None):
    """(markers in table order, {allele: frozenset(markers)}, {marker: effect letter}, source id) of one gene.

    `allele_functions` maps a source star name to its CPIC function term (r228-C): a labelled marker asserts "No function"
    only when this evidence lists every carrier as No function; without it such a row is an error.
    Raises ValueError on a malformed or inconsistent table (PGX-22, PGX-7)."""
    rows = list(t7_rows)
    if not rows:
        raise ValueError("%s: no T7 rows" % gene)
    markers, defs, letters, sources, keys = [], {}, {}, set(), set()
    for row in rows:
        if not isinstance(row, dict) or row.get("gene") != gene:
            # PGX-4, PGX-22 (r217-F2): a row of another gene, or of none, is an error, never skipped.
            raise ValueError("%s: a T7 row belongs to another gene or to none" % gene)
        key = (row.get("rsid"), row.get("allele_name"))
        if key in keys:
            raise ValueError("%s %s %s: a second T7 row for this marker and allele" % (gene, key[0], key[1]))
        keys.add(key)
        problems = t7_row_problems(row) + label_function_problems(row, allele_functions or {})
        if problems:
            # r239-4: the carrier-set refusal says what it means in words, not only by its code
            why = " (No function rests on an unverified carrier list)" if "t7-label-function-carriers" in problems else ""
            raise ValueError("%s %s %s: %s%s" % (gene, row.get("rsid"), row.get("allele_name"), ", ".join(problems), why))
        rsid, name, letter = row["rsid"], row["allele_name"], row["effect_allele"]
        if rsid not in letters:
            markers.append(rsid)
        elif letters[rsid] != letter:
            raise ValueError("%s %s: two effect letters in T7" % (gene, rsid))
        letters[rsid] = letter
        defs.setdefault(name, set()).add(rsid)
        sources.add(row["source_id"])
    if len(sources) != 1:
        raise ValueError("%s: one allele-definition source per gene" % gene)
    return markers, {k: frozenset(v) for k, v in defs.items()}, letters, sources.pop()


def marker_allele_name(rsid, defs):
    """The source allele a defining marker is shown under: the allele with the fewest defining markers that
    contains it, ties in star order."""
    owners = [name for name in defs if rsid in defs[name]]
    return sorted(owners, key=lambda n: (len(defs[n]), star_key(n)))[0]


def completeness(states):
    measured = sum(1 for s in states if s in MEASURED_STATES)
    return "complete" if measured == len(states) else ("none" if measured == 0 else "partial")


def gene_state(states, copy_number=False):
    """PGX-6: the state of a gene result from its per-marker states, in precedence order."""
    if copy_number:
        return "not_assayable"  # PGX-15: copy number and hybrid alleles are not assessed
    comp = completeness(states)
    if "detected" in states:
        return "detected"
    if "covered_uninterpretable" in states:
        return "covered_uninterpretable"
    if "covered_nocall" in states and "not_covered" not in states:
        return "covered_nocall"
    if comp == "none" or "not_covered" in states:
        return "not_covered"
    if comp == "complete":
        return "covered_reference"
    # Only a per-marker not_assayable state reaches here: that marker is not measured, so the result is
    # partial with nothing detected, which is never covered_reference (PGX-6).
    return "not_covered"


def superset_table(gene, gene_class, defs, superset_alleles):
    """PGX-8 (amended: r239-1): the gene's superset alleles, {source star name: the T7 allele whose tested letters it
    carries}. A source allele that carries exactly the tested letters of a T7 allele plus untested positions fits every
    call that allele fits; it may have another function, so it is a consistent reading of its own. A name is a star
    name of the grammar, never `*1` and never a T7 allele; the T7 allele is a star-named allele of the table. A
    single-marker gene reports marker by marker (PGX-13), so its map is empty (a shared marker takes a label, PGX-5).
    Raises ValueError on a malformed map."""
    if superset_alleles is None:
        return {}
    if not isinstance(superset_alleles, dict):
        raise ValueError("%s: the superset alleles are not a map" % gene)
    if gene_class == "single" and superset_alleles:
        raise ValueError("%s: a single-marker gene has no superset allele (PGX-13)" % gene)
    for name, base in superset_alleles.items():
        if not (isinstance(name, str) and STAR_ALLELE_RE.fullmatch(name)) or name == REFERENCE_STAR or name in defs:
            raise ValueError("%s: superset allele %r is not a source star name outside T7" % (gene, name))
        if not (isinstance(base, str) and STAR_ALLELE_RE.fullmatch(base) and base in defs):
            raise ValueError("%s: superset allele %s names %r, not a star-named T7 allele" % (gene, name, base))
    return dict(superset_alleles)


def consistent_pairs(defs, counts, superset=None):
    """PGX-8, PGX-11: the unordered haplotype pairs whose summed effect-allele copies equal the measured counts.

    `counts` holds only measured markers: an unmeasured marker constrains nothing (PGX-9). `superset` maps a superset
    allele to the T7 allele whose tested letters it carries (amended: r239-1); it is a haplotype of its own."""
    superset = superset or {}
    names = [REFERENCE] + sorted(set(defs) | set(superset), key=star_key)
    haps = dict(defs, **{REFERENCE: frozenset()}, **{n: defs[b] for n, b in superset.items()})
    return [(a, b) for a, b in itertools.combinations_with_replacement(names, 2)
            if all((m in haps[a]) + (m in haps[b]) == n for m, n in counts.items())]


def _t8_key(pair):
    return tuple(sorted((a for a in pair if a != REFERENCE), key=star_key))


def unresolved_table(gene, markers, unresolved_markers):
    """PGX-7 (amended: r239-7): the defining markers of a gene that are palindromic and that RC-1 does not resolve, as a
    frozenset. Such a marker stays a defining marker of its T7 rows, has no panel entry and is never read: the caller
    gives it the state `not_covered` whatever call it is handed, so the gene result is never `complete`. Raises
    ValueError unless the value is a list of distinct T7 defining markers."""
    if unresolved_markers is None:
        return frozenset()
    if not isinstance(unresolved_markers, list) or len(set(map(str, unresolved_markers))) != len(unresolved_markers) \
            or any(not isinstance(m, str) or m not in markers for m in unresolved_markers):
        raise ValueError("%s: the unresolved markers are not distinct T7 defining markers" % gene)
    return frozenset(unresolved_markers)


def call_gene(gene, gene_class, t7_rows, marker_calls, t8_rows=(), chromosome=None, copy_number=False,
              allele_functions=None, superset_alleles=None, unresolved_markers=None):
    """Call one gene. Returns {"state", "pgx", "consistent_count", "consistent_terms"}.

    `marker_calls` maps a defining rsID to {"state", "zygosity", "strand"} as the annotator computed it; an
    absent rsID is not covered. `pgx` is exactly the PGX-5 object; the two other keys are the PGX-8 outputs
    (the number of consistent diplotypes and their terms) and are not part of the finding. `superset_alleles` is the
    gene's superset map (`superset_table`, amended: r239-1): an allele or a term is given only when every consistent
    diplotype, superset readings included, agrees on it. `unresolved_markers` lists the defining markers whose strand
    RC-1 does not resolve (`unresolved_table`, amended: r239-7): they are never read."""
    if gene_class not in GENE_CLASSES:
        raise ValueError("%s: unknown gene class %r" % (gene, gene_class))
    markers, defs, letters, source = allele_table(gene, t7_rows, allele_functions)
    if gene_class == "single" and (len(markers) != len(defs) or any(len(m) != 1 for m in defs.values())):
        # PGX-2 (r224-D-D1): independent markers, each defining one named allele on its own and no marker in two alleles.
        raise ValueError("%s: a single-marker gene has independent markers, each defining one allele (PGX-13)" % gene)
    superset = superset_table(gene, gene_class, defs, superset_alleles)
    unresolved = unresolved_table(gene, markers, unresolved_markers)
    t8 = {}
    for row in t8_rows:
        if not isinstance(row, dict) or row.get("gene") != gene:
            raise ValueError("%s: a T8 row belongs to another gene or to none" % gene)  # r217-F2
        problems = t8_row_problems(row)
        if problems or row["source_id"] != source:
            raise ValueError("%s T8 %r: %s" % (gene, row.get("alleles"), ", ".join(problems) or "t8-source-id"))
        key = tuple(sorted(row["alleles"], key=star_key))
        if key in t8 or any(a not in defs for a in key):
            raise ValueError("%s T8 %r: duplicate or unknown allele" % (gene, key))
        t8[key] = row["term"]

    per_marker = []
    for rsid in markers:
        # r239-7 (PGX-7): an unresolved palindromic defining marker is never read, whatever call is handed in
        call = {} if rsid in unresolved else (marker_calls.get(rsid) or {})
        state = call.get("state", "not_covered")
        if state not in MARKER_STATES:
            raise ValueError("%s %s: unknown marker state %r" % (gene, rsid, state))
        zygosity = call.get("zygosity") or "unknown"
        if state in MEASURED_STATES and call.get("strand") == "ambiguous":
            # PGX-7: an unresolved palindromic marker cannot be measured; it is never read as either letter.
            state, zygosity = "covered_uninterpretable", "unknown"
        if state == "covered_reference":
            zygosity = "hom_ref"
        elif state != "detected":
            zygosity = "unknown"
        per_marker.append({"rsid": rsid, "effect_allele": letters[rsid], "allele_name": marker_allele_name(rsid, defs),
                           "state": state, "zygosity": zygosity})

    states = [m["state"] for m in per_marker]
    comp = completeness(states)
    state = gene_state(states, copy_number)
    detected = [m for m in per_marker if m["state"] == "detected"]

    counts, uncounted = {}, False
    for m in per_marker:
        if m["state"] == "covered_reference":
            counts[m["rsid"]] = 0
        elif m["state"] == "detected":
            if m["zygosity"] in COPIES:
                counts[m["rsid"]] = COPIES[m["zygosity"]]
            else:
                uncounted = True

    if gene_class == "single":
        # PGX-13: marker by marker; hom_alt is two copies, any other detected call one copy whose number the
        # report does not interpret (AS-2, AS-3). No phasing question and never a term.
        confirmed = {}
        for m in detected:
            confirmed[m["allele_name"]] = 2 if m["zygosity"] == "hom_alt" else 1
        # The source terms of the marker's copies are looked up as for any gene (PGX-8); PGX-10 (a) alone keeps
        # them from being printed for a single-marker gene.
        pairs, phasing = [], "not_needed"
        terms = sorted({t8[(name,) * n] for name, n in confirmed.items() if (name,) * n in t8})
    else:
        pairs = consistent_pairs(defs, counts, superset)
        confirmed = {}
        if pairs and not uncounted:
            for name in defs:
                low = min((a == name) + (b == name) for a, b in pairs)
                if low:
                    confirmed[name] = low
        dips = {frozenset(p) for p in pairs}
        terms_found = [t8.get(_t8_key(p)) for p in pairs]
        carrying = sum(1 for n in counts.values() if n > 0)
        # r239-1: a superset reading carries no named allele of the table and no recorded term, so the readings disagree
        superset_read = any(a in superset or b in superset for a, b in pairs)
        if not pairs or (len(dips) > 1 and (len(set(terms_found)) > 1 or superset_read)):
            phasing = "unphased_ambiguous"
        else:
            phasing = "not_needed" if carrying <= 1 else "resolved"
        terms = sorted({t for t in terms_found if t is not None})

    if copy_number:
        confirmed = {}  # PGX-15: a not_assayable gene reports no allele and no term
    term = None
    if (not copy_number and gene_class == "haplotype" and comp == "complete" and confirmed and chromosome != "X"
            and phasing in ("not_needed", "resolved") and len(terms) == 1
            and all(t8.get(_t8_key(p)) == terms[0] for p in pairs) and terms[0] in PHENOTYPE_TERMS):
        term = terms[0]

    alleles = [name for name in sorted(confirmed, key=star_key) for _ in range(confirmed[name])]
    pgx = {
        "gene": gene,
        "class": gene_class,
        "defining_markers": per_marker,
        "defining_total": len(per_marker),
        "measured_count": sum(1 for s in states if s in MEASURED_STATES),
        "alleles_detected": alleles,
        "detected_markers": [m["rsid"] for m in detected],
        "completeness": comp,
        "phasing": phasing,
        "phenotype_term": term,
        "function_source_id": source,
    }
    return {"state": state, "pgx": pgx, "consistent_count": len({frozenset(p) for p in pairs}),
            "consistent_terms": terms,
            "consistent_diplotypes": sorted({_t8_key(p) for p in pairs}, key=lambda t: [star_key(a) for a in t])}


# PGX-3 (amended: r224-C-7): the value of a partner gene in a two-gene CPIC recommendation key when the report has no
# result for it. The report never combines genes, so the partner is never read as a normal result.
PARTNER_UNKNOWN = "No Result"


def actionable_derived(gene, allele_result, default_result, recommendations, *, partner_gene=None):
    """PGX-3, PGX-22 (amended: r228-B): is a medicine actionable for a result of `gene`? True when the CPIC
    recommendation text for `allele_result` differs from the text for `default_result`. The text of a result is read only
    from the row whose key is exactly `{gene: result}` or, when the recommendation names a partner gene, exactly
    `{gene: result, partner_gene: PARTNER_UNKNOWN}`: `partner_gene` is the declared partner (None for a one-gene
    recommendation). A row with a missing partner, a different partner or an extra gene is never read. `recommendations` is
    an iterable of {"genes": {gene: result}, "text": str}, the shape of a CPIC recommendation key. Owner ruling D3
    (r231): the allele's key may hold several texts (CPIC rows per population or indication); the medicine is actionable
    when every one of them differs from the normal text, and not actionable when the key's only text equals it. None,
    nothing derived: the normal key does not hold exactly one text, the allele's key has no text, or the key's texts
    differ among themselves and one of them equals the normal text. (amended: r239-3) Every text of both keys must be a
    non-blank string; a missing, null, blank, whitespace-only or non-string text derives nothing."""
    rows = [r for r in recommendations if isinstance(r, dict) and isinstance(r.get("genes"), dict)]

    def texts(result):
        """The texts of the exact key, or None when one of them is not a usable text (r239-3): every text must be a
        non-blank string; a missing, null, blank, whitespace-only or non-string text makes the key derive nothing."""
        key = {gene: result}
        if partner_gene is not None:
            key[partner_gene] = PARTNER_UNKNOWN
        found = set()
        for r in rows:
            if r["genes"] != key:
                continue
            text = r.get("text")
            if not isinstance(text, str) or not text.strip():
                return None
            found.add(text)
        return found

    allele_texts, default_texts = texts(allele_result), texts(default_result)
    if allele_texts is None or default_texts is None or len(default_texts) != 1 or not allele_texts:
        return None
    normal = next(iter(default_texts))
    if normal not in allele_texts:
        return True
    return False if len(allele_texts) == 1 else None


def ambiguous_drugs(gene, t7_rows, diplotypes, pairs):
    """PGX-20 PGF-02u (r224-D-D3): the registry drugs actionable in every consistent diplotype, ordered by CPIC level then
    name, not capped (the claim applies the cap of PGX-16). `diplotypes` are the tuples of named alleles that
    `call_gene` returns; a drug is actionable for a diplotype when the T7 row of one of its alleles marks it, and only a
    drug of this gene's CPIC level A or B pair counts. No diplotype, or one with no actionable drug, gives none."""
    by_allele = {}
    for row in t7_rows:
        if not isinstance(row, dict) or row.get("gene") != gene:
            raise ValueError("%s: a T7 row belongs to another gene or to none" % gene)
        if row.get("actionable_drugs") != "-":
            by_allele.setdefault(row.get("allele_name"), set()).update(str(row.get("actionable_drugs")).split(","))
    if not diplotypes:
        return []
    common = None
    for dip in diplotypes:
        drugs = set().union(*(by_allele.get(a, set()) for a in dip)) if dip else set()
        common = drugs if common is None else common & drugs
    own = [p for p in pairs if p.get("source_id") == "cpic:%s-%s" % (gene.lower(), p.get("drug"))
           and p.get("drug") in common]
    best = {}
    for p in own:
        if p.get("level") in CPIC_LEVELS and isinstance(p.get("drug"), str) and DRUG_ID_RE.fullmatch(p["drug"]):
            best[p["drug"]] = min(CPIC_LEVELS.index(p["level"]), best.get(p["drug"], 9))
    return sorted(best, key=lambda d: (best[d], d))


def ordered_drugs(pairs):
    """PGX-16: the qualifying pairs' drugs ordered by CPIC level (A before B), then alphabetically, capped at
    four. Returns (drugs, more) where `more` says the claim ends with the registry clause for other medicines.

    `pairs` is an iterable of {"drug", "level"}; a level outside A and B never qualifies (Q-9)."""
    best = {}
    for p in pairs:
        if p.get("level") in CPIC_LEVELS and isinstance(p.get("drug"), str) and DRUG_ID_RE.fullmatch(p["drug"]):
            level = CPIC_LEVELS.index(p["level"])
            best[p["drug"]] = min(level, best.get(p["drug"], level))
    ranked = sorted(best, key=lambda d: (best[d], d))
    return ranked[:MAX_CLAIM_DRUGS], len(ranked) > MAX_CLAIM_DRUGS


def claim_drugs(gene, t7_rows, alleles_detected, pairs):
    """PGX-3, PGX-16: the drugs a gene claim may name: a CPIC level A or B pair of this gene whose drug the T7 row
    of a confirmed allele marks actionable; ordered and capped by `ordered_drugs`. No confirmed allele, no drug."""
    confirmed = set(alleles_detected)
    actionable = set()
    for row in t7_rows:
        if not isinstance(row, dict) or row.get("gene") != gene:
            raise ValueError("%s: a T7 row belongs to another gene or to none" % gene)  # r217-F2
        if row.get("allele_name") in confirmed and row.get("actionable_drugs") != "-":
            actionable |= set(str(row.get("actionable_drugs")).split(","))
    own = [p for p in pairs if p.get("source_id") == "cpic:%s-%s" % (gene.lower(), p.get("drug"))
           and p.get("drug") in actionable]
    return ordered_drugs(own)
