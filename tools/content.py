#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 ctkolb
"""The report-content fields (docs/report-content.md): what the panel build, stage 2 and the validator share, so that the
three cannot differ. Standard library only.

A content field is `direction`, `frequency` or `explanation`. Each one must equal what the approved list gives for its
entry or gene, and `frequency` is calculated from the captured record of that list with exact arithmetic. A refusal is a
ContentError; its message names a public id and the failed item, never a number or a text.
"""
import copy
import hashlib
import json
import os
import re
from decimal import Decimal, InvalidOperation
from fractions import Fraction

from caveats import CAVEAT_REGISTRY
from evidence import significance_group

CONTENT_FIELDS = ("direction", "frequency", "explanation")
# RD-23: the seven groups, in the order of the field; the genome dataset does not cover `sas` (RD-26 item 3).
GROUPS = ("afr", "amr", "asj", "eas", "fin", "nfe", "sas")
GENOME_GROUPS = tuple(code for code in GROUPS if code != "sas")
FLOOR = 500
DATASET = "gnomad_r2_1"
DATASETS = ("exome", "genome")
FREQUENCY_TYPES = ("carrier_status", "risk_association", "trait")
EXPLANATION_TYPES = FREQUENCY_TYPES + ("discussion_prompt",)
AUTOSOMES = tuple(str(n) for n in range(1, 23))
LOCUS_KEYS = ("chromosome", "position", "reference_allele", "alternate_allele", "strand")
_ALLELES = ("A", "C", "G", "T", "I", "D")
_PALINDROMIC = (frozenset("AT"), frozenset("CG"))

_LETTERS_RE = re.compile(r"[ACGT]+")
_VARIANT_RE = re.compile(r"(?:[1-9]|1[0-9]|2[0-2]|X|Y|MT)-[1-9][0-9]*-[ACGT]+-[ACGT]+")
_DECIMAL_RE = re.compile(r"[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?")
# D7: the typed public ids of the content fields; the existing typed-id definition of the schema is not widened.
_SOURCE_ID_RE = re.compile(r"guideline:[a-z][a-z0-9-]{2,60}|cpic:[a-z0-9]+-[a-z][a-z-]*|pharmgkb:[A-Za-z0-9]+|"
                           r"pmid:[0-9]+|gwas:GCST[0-9]+|genereviews:NBK[0-9]+|medgen:C[0-9]+")
_TEXT_ID_RE = re.compile(r"[a-z][a-z0-9-]{2,60}")
_SHARE_RE = re.compile(r"less than 0\.1%|0\.[1-9]%|[1-9]\.[0-9]%|[1-9][0-9]%|more than 99%")
_LEVELS_RE = re.compile(r"(?:^|\s)levels\Z")  # RD-14: the label ends in the word "levels"

# RD-37: line for line the pinned block `rd-forbidden-patterns` of docs/report-content.md (a test rebuilds the block
# from this constant). Case-insensitive; for explanation texts only.
RD_FORBIDDEN_PATTERNS = (
    ("RDX-01", "reader", r"\b(?:you|your|yours|reader|patients?)\b"),
    ("RDX-02", "risk", r"\b(?:risk|chance|odds|probab|improbab|likel|unlikel)"),
    ("RDX-03", "severity", r"\b(?:severe|severity|serious|mild|fatal|deadly|lethal|death|die[sd]?\b|dying|dangerous|harm|"
                           r"life[- ]threatening)"),
    ("RDX-04", "judgment", r"\b(?:abnormal|faulty|defective|mutat|mutant|good\b|bad\b)"),
    ("RDX-05", "how-often", r"\b(?:common|uncommon|rare|percent|frequen|infrequen|prevalen|inciden|often\b|seldom\b|usual|"
                            r"unusual|one in\b|most people|many people|few people)|%"),
    ("RDX-06", "ancestry", r"\b(?:ancestr|ethnic|descent|population|european|african|asian|hispanic|jewish|finnish)"),
    ("RDX-07", "genotype", r"\b(?:variants?|alleles?|genotypes?|cop(?:y|ies)|carriers?|carr(?:y|ies)|markers?|reference)\b"),
    ("RDX-08", "link", r"https?:|www\.|\.(?:org|gov|com)\b"),
    ("RDX-09", "advice", r"\b(?:clinicians?|doctors?|physicians?|pharmacists?|medical (?:help|care|advice)|ask|seek|"
                         r"talk to|speak to)\b"),
)
_RD_FORBIDDEN_RE = tuple((pid, re.compile(rx, re.IGNORECASE)) for pid, _category, rx in RD_FORBIDDEN_PATTERNS)
# RD-15: no text says what one copy, each copy or a further copy does.
PER_COPY_RE = re.compile(r"\b(?:each|per|every|additional|extra|second) cop(?:y|ies)\b", re.IGNORECASE)
_SLOTS = ("<label>", "<gene>")
_MARKUP_RE = re.compile(r"[<>\[\]{}*_`#|~\\^=]|&#?\w+;")
_SENTENCE_STARTS_RE = re.compile(r"(?:It|Its|The|This|These)\b")
# A sentence ends at its mark and any closing quote or parenthesis, with or without a space before the next one.
_SENTENCE_END_RE = re.compile(r"""(?<=[.!?])["')]*(?:\s+|(?=[^\s.!?"')]))""")
# A dotted abbreviation ("U.S.", "e.g."): single letters, each with its period. Those periods end no sentence; the last
# one still does where a capital letter follows, or a letter with no space between, so that both stay refused.
_ABBREVIATION_RE = re.compile(r"(?<![A-Za-z])(?:[A-Za-z]\.){2,}")
_AFTER_ABBREVIATION_RE = re.compile(r"""["')]*\s*["'(]*[A-Z]|(?!'s\b)["')(]*[A-Za-z]""")
TEXT_LIMIT = 240

# The registry of explanation texts: {text_id: {"kind": "condition" | "measure" | "gene", "text": "...",
# "applies_to": [{"rsid": ..., "label": ...} or {"gene": ...}]}}. Each text is approved in its exact wording
# (table T10 of docs/panel-curation.md binds it to its hash).
TEXTS = {
    "iron-uptake": {
        "kind": "condition",
        "text": "<label> is an inherited condition in which the gut takes up more iron.",
        "applies_to": [{"rsid": "rs1800562", "label": "Hereditary hemochromatosis"}]},
    "vein-clot-tendency": {
        "kind": "condition",
        "text": "<label> is an inherited tendency to form blood clots in the veins.",
        "applies_to": [{"rsid": "rs1799963", "label": "Prothrombin thrombophilia"},
                       {"rsid": "rs6025", "label": "Factor V Leiden thrombophilia"}]},
    "oxalate-stones": {
        "kind": "condition",
        "text": "<label> is a condition in which stones made of calcium oxalate form.",
        "applies_to": [{"rsid": "rs121908529", "label": "Primary hyperoxaluria, type I"},
                       {"rsid": "rs185803104", "label": "Primary hyperoxaluria type 3"},
                       {"rsid": "rs180177314", "label": "Primary hyperoxaluria, type II"}]},
    "ldl-cholesterol": {
        "kind": "measure",
        "text": "<label> are a measure of the cholesterol that LDL particles hold.",
        "applies_to": [{"rsid": "rs11591147", "label": "LDL cholesterol levels"}]},
    "hormone-precursor-form": {
        "kind": "measure",
        "text": "<label> are a measure of a hormone precursor in its main circulating form.",
        "applies_to": [{"rsid": "rs10741657", "label": "25-hydroxyvitamin D levels"}]},
    "lpa-particle": {
        "kind": "measure",
        "text": "<label> are a measure of a particle that is similar to LDL and has one added protein strand. Its "
                "amount is set mostly by the LPA gene.",
        "applies_to": [{"rsid": "rs10455872", "label": "Lipoprotein(a) levels"}]},
    "aat-protein": {
        "kind": "measure",
        "text": "<label> concerns alpha-one antitrypsin, a protein that circulates in the blood and blocks some "
                "enzymes.",
        "applies_to": [{"rsid": "rs28929474", "label": "Alpha-one antitrypsin PiZ marker"}]},
    "cf-organs": {
        "kind": "condition",
        "text": "<label> is a condition that affects several organ systems, among them the airways, the pancreas, "
                "the intestine and the sweat glands.",
        "applies_to": [{"rsid": "rs113993960", "label": "Cystic fibrosis"}]},
    "phenylalanine-buildup": {
        "kind": "condition",
        "text": "<label> is an inherited condition in which the amino acid phenylalanine builds up in the blood.",
        "applies_to": [{"rsid": "rs1801152", "label": "Phenylketonuria"}]},
    "creatine-making": {
        "kind": "condition",
        "text": "<label> is an inherited condition that disturbs how the body makes creatine.",
        "applies_to": [{"rsid": "rs80338737", "label": "Arginine:glycine amidinotransferase deficiency"}]},
    "retina-degeneration": {
        "kind": "condition",
        "text": "<label> is an inherited condition in which the retina of the eye degenerates over time.",
        "applies_to": [{"rsid": "rs62653012", "label": "RPE65-related recessive retinopathy"}]},
    "gene-enzyme-medicines": {
        "kind": "gene",
        "text": "<gene> is a gene for an enzyme that helps the body process some medicines.",
        "applies_to": [{"gene": "CYP2C19"},
                       {"gene": "CYP2C9"},
                       {"gene": "TPMT"}]},
    "gene-transport-medicines": {
        "kind": "gene",
        "text": "<gene> is a gene for a protein that transports some medicines.",
        "applies_to": [{"gene": "SLCO1B1"}]},
    "gene-medicine-effect": {
        "kind": "gene",
        "text": "<gene> is a gene that influences what some medicines do in the body.",
        "applies_to": [{"gene": "DPYD"},
                       {"gene": "NUDT15"},
                       {"gene": "ABCG2"}]},
}

SCHEMA_VERSION = "1.4.0"  # RD-72: the version of a findings document exactly when a finding holds a content field
# D9: the one list the commands read. No command option or environment value names another file.
LIST_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "targets.release-content.json")
KEY_PARTS = ("rsid", "effect_allele", "result_type", "label")
_ROW_KEYS = ("source", "release", "retrieved_at", "license")
_RECORD_PARTS = ("direction", "explanation", "frequency_record")
_HASH_RE = re.compile(r"[0-9a-f]{64}")


class ContentError(ValueError):
    """A refusal. The message is `<public id>: <failed item>`."""


def _refuse(name, item):
    return ContentError("%s: %s" % (name, item))


def _closed(value, keys):
    return isinstance(value, dict) and set(value) == set(keys)


def _whole(value):
    """A whole number from 0 that is not a boolean."""
    return type(value) is int and value >= 0


def _integral(value):
    """A whole number from 0 as the schema's `integer` reads it: 5.0 is one, a boolean is not."""
    return _whole(value) or (type(value) is float and value >= 0 and value.is_integer())


def _holds_float(value):
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, list):
        return any(map(_holds_float, value))
    return type(value) is float


def _same(first, second):
    """Equality of two JSON values as written: order of a list counts, and 1, 1.0 and true differ."""
    return json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)


# ---------------------------------------------------------------------------------------------------------------
# Frequency (RD-23 to RD-29)
# ---------------------------------------------------------------------------------------------------------------
def printed_share(count, total):
    """The printed string of count/total (RD-29): exact arithmetic, a tie rounds up."""
    if not (_whole(count) and _whole(total) and total > 0 and count <= total):
        raise _refuse("printed share", "share")
    if count * 1000 < total:
        return "less than 0.1%"
    if count * 100 > total * 99:
        return "more than 99%"
    tenths = (2000 * count + total) // (2 * total)  # tenths of a percent, rounded half up
    if tenths < 100:
        return "%d.%d%%" % (tenths // 10, tenths % 10)
    return "%d%%" % ((200 * count + total) // (2 * total))  # a whole percent, rounded half up


def counted_groups(groups):
    """The groups of a field whose total is at least the floor."""
    return [group for group in groups if group["total"] >= FLOOR]


def _bounds(groups):
    """`groups_counted`, `low` and `high` of a list of groups with at least one counted group."""
    shares = [Fraction(group["count"], group["total"]) for group in counted_groups(groups)]
    low, high = min(shares), max(shares)
    return {"groups_counted": len(shares), "low": printed_share(low.numerator, low.denominator),
            "high": printed_share(high.numerator, high.denominator)}


def record_problems(record):
    """The names of what is malformed in a frequency record; empty for a well-formed one. Missing data is not
    malformed."""
    if not _closed(record, ("variant_id", "historical_dataset") + DATASETS):
        return ["keys"]
    problems = []
    variant = record["variant_id"]
    if not (isinstance(variant, str) and _VARIANT_RE.fullmatch(variant)):
        problems.append("variant_id")
    if record["historical_dataset"] not in DATASETS:
        problems.append("historical_dataset")
    for dataset in DATASETS:
        side = record[dataset]
        if _closed(side, ("found",)) and side["found"] is False:
            continue
        if not (_closed(side, ("found", "filters", "ac", "an", "af", "groups")) and side["found"] is True):
            problems.append(dataset)
            continue
        if not (isinstance(side["filters"], list) and all(isinstance(flag, str) for flag in side["filters"])):
            problems.append(dataset + ".filters")
        if not (_whole(side["ac"]) and _whole(side["an"])):
            problems.append(dataset + ".numbers")
        if not (isinstance(side["af"], str) and _DECIMAL_RE.fullmatch(side["af"])):
            problems.append(dataset + ".af")
        groups = side["groups"]
        if not (isinstance(groups, dict) and all(
                code in GROUPS and _closed(group, ("ac", "an")) and _whole(group["ac"]) and _whole(group["an"])
                for code, group in groups.items())):
            problems.append(dataset + ".groups")
    return problems


def frequency_field(record, effect_allele, capture):
    """The whole `frequency` field of a captured record, or None when the data are not comparable enough (RD-25,
    RD-26). A malformed record raises ContentError. `capture` is the capture object of the approved list: without its
    statement that the two datasets hold different people there is no field."""
    if record_problems(record):
        raise _refuse("frequency record", "record")
    sides = [record[dataset] for dataset in DATASETS]
    if not all(side["found"] for side in sides):  # condition 1
        return None
    if any(side["filters"] for side in sides):  # condition 2
        return None
    for side, codes in zip(sides, (GROUPS, GENOME_GROUPS)):
        groups = side["groups"].values()
        if set(side["groups"]) != set(codes) or any(group["ac"] > group["an"] for group in groups):  # condition 3
            return None
        if sum(g["ac"] for g in groups) > side["ac"] or sum(g["an"] for g in groups) > side["an"]:  # condition 4
            return None
    if not (isinstance(capture, dict) and isinstance(capture.get("disjoint_samples"), dict)):  # condition 5
        return None
    groups = []
    for code in GROUPS:
        parts = [side["groups"][code] for side in sides if code in side["groups"]]
        groups.append({"group": code, "count": sum(p["ac"] for p in parts), "total": sum(p["an"] for p in parts)})
    if len(counted_groups(groups)) < 2:  # RD-25
        return None
    return dict({"dataset": DATASET, "variant_id": record["variant_id"], "effect_allele": effect_allele,
                 "groups": groups}, **_bounds(groups))


# ---------------------------------------------------------------------------------------------------------------
# Allele identity (RD-27) and the cross-check with the recorded frequency (RD-28)
# ---------------------------------------------------------------------------------------------------------------
def _pure_deletion(reference, alternate):
    """Letters are only removed: the alternate is a proper prefix or a proper suffix of the reference."""
    return len(alternate) < len(reference) and (reference.startswith(alternate) or reference.endswith(alternate))


def _same_deletion(first, second):
    """Whether two (position, reference, alternate) writings are one deletion."""
    if not (_pure_deletion(first[1], first[2]) and _pure_deletion(second[1], second[2])):
        return False
    start = min(first[0], second[0])
    end = max(first[0] + len(first[1]), second[0] + len(second[1]))
    if max(first[0], second[0]) > min(first[0] + len(first[1]), second[0] + len(second[1])):
        return False  # the two reference strings do not cover one unbroken stretch
    stretch = [None] * (end - start)
    for position, reference, _alternate in (first, second):
        for index, letter in enumerate(reference):
            at = position - start + index
            if stretch[at] is not None and stretch[at] != letter:
                return False  # they disagree where they overlap
            stretch[at] = letter
    sequence = "".join(stretch)

    def applied(position, reference, alternate):
        offset = position - start
        return sequence[:offset] + alternate + sequence[offset + len(reference):]
    return applied(*first) == applied(*second)


def same_allele(variant_id, locus, effect_allele):
    """Whether the GRCh37 variant id `<chromosome>-<position>-<ref>-<alt>` describes the effect allele of the panel
    locus (RD-27 items 1 to 3): a one-letter allele written identically, or one pure deletion."""
    if not (isinstance(variant_id, str) and _VARIANT_RE.fullmatch(variant_id) and isinstance(locus, dict)):
        return False
    chromosome, position, reference, alternate = variant_id.split("-")
    position = int(position)
    at, ref, alt = locus.get("position"), locus.get("reference_allele"), locus.get("alternate_allele")
    if type(at) is not int or not all(isinstance(x, str) and _LETTERS_RE.fullmatch(x) for x in (ref, alt)):
        return False
    if chromosome != locus.get("chromosome"):
        return False
    if effect_allele in ("A", "C", "G", "T"):
        if (position, reference, alternate) != (at, ref, alt) or len(reference) != 1:
            return False
        if alternate != effect_allele:
            return False
        return frozenset((reference, alternate)) not in _PALINDROMIC
    if effect_allele == "D":
        return _same_deletion((position, reference, alternate), (at, ref, alt))
    return False


def cross_check(record, gnomad_row, gnomad_af):
    """RD-28 for one approved entry (its key, locus and frequency record) against the row of the build's own gnomAD
    input: {"af": number, "af_text": the AF value as written, "variant": its variant id, "dataset": the dataset the
    row names, or None}. `gnomad_af` is the built value. Every difference and every missing piece of historical
    evidence raises ContentError; True otherwise. Nothing is changed."""
    name, frequency = record["key"]["rsid"], record["frequency_record"]
    if record_problems(frequency):
        raise _refuse(name, "record")
    if not gnomad_row or gnomad_row.get("af_text") is None:
        raise _refuse(name, "gnomad-row")
    if not same_allele(gnomad_row.get("variant"), record["locus"], record["key"]["effect_allele"]):
        raise _refuse(name, "alternate")
    if gnomad_row.get("dataset") != frequency["historical_dataset"]:
        raise _refuse(name, "dataset")
    side = frequency[frequency["historical_dataset"]]
    if not side["found"]:
        raise _refuse(name, "historical-record")
    try:
        text = gnomad_row["af_text"]
        equal = Decimal(side["af"]) == Decimal(text) and gnomad_af is not None and float(text) == gnomad_af
    except (InvalidOperation, TypeError, ValueError):
        equal = False
    if not equal:
        raise _refuse(name, "frequency")
    return True


# ---------------------------------------------------------------------------------------------------------------
# Shape (RD-70) and scope (RD-10, RD-14, RD-16, RD-31)
# ---------------------------------------------------------------------------------------------------------------
def _source_ids(value):
    return (isinstance(value, list) and bool(value)
            and all(isinstance(x, str) and _SOURCE_ID_RE.fullmatch(x) for x in value) and len(set(value)) == len(value))


def check_shape(field_name, value):
    """Whether `value` has the closed keys and the types of the content field, without the schema package. It reads
    numbers as the findings schema does; rule R13 also refuses a number written with a fraction part."""
    if field_name == "direction":
        return (_closed(value, ("value", "source_ids")) and value["value"] in ("higher", "lower")
                and _source_ids(value["source_ids"]))
    if field_name == "explanation":
        return (_closed(value, ("text_id", "source_ids")) and isinstance(value["text_id"], str)
                and _TEXT_ID_RE.fullmatch(value["text_id"]) is not None and _source_ids(value["source_ids"]))
    if field_name != "frequency" or not _closed(
            value, ("dataset", "variant_id", "effect_allele", "groups", "groups_counted", "low", "high")):
        return False
    groups = value["groups"]
    return (value["dataset"] == DATASET and isinstance(value["variant_id"], str) and value["effect_allele"] in _ALLELES
            and isinstance(groups, list) and len(groups) == len(GROUPS)
            and all(_closed(group, ("group", "count", "total")) and group["group"] == code
                    and _integral(group["count"]) and _integral(group["total"]) for group, code in zip(groups, GROUPS))
            and _integral(value["groups_counted"]) and 2 <= value["groups_counted"] <= len(GROUPS)
            and all(isinstance(value[end], str) and _SHARE_RE.fullmatch(value[end]) for end in ("low", "high")))


def check_scope(field_name, carrier):
    """Whether a panel entry or a finding (`carrier`) may carry the content field."""
    result_type = carrier.get("result_type")
    if field_name == "direction":
        condition = carrier.get("condition")
        return result_type == "trait" and isinstance(condition, str) and _LEVELS_RE.search(condition) is not None
    if field_name == "explanation":
        if result_type == "pgx_gene":
            return carrier.get("rsid") is None  # a gene result, never one of its markers (RD-34)
        return result_type in EXPLANATION_TYPES
    if field_name != "frequency" or result_type not in FREQUENCY_TYPES:
        return False
    rsid, effect = carrier.get("rsid"), carrier.get("effect_allele")
    if not (isinstance(rsid, str) and rsid and carrier.get("chromosome") in AUTOSOMES
            and isinstance(effect, str) and effect):
        return False
    if "effect_allele_is_reference" in carrier or effect == carrier.get("reference_allele"):
        return False
    if "call" not in carrier:  # a panel entry states its strand
        return carrier.get("strand") == "forward"
    call = carrier["call"]
    if not isinstance(call, dict):
        return False
    if call.get("state") == "not_applicable":
        return call.get("strand", "forward") == "forward"
    return call.get("strand") == "forward"


# ---------------------------------------------------------------------------------------------------------------
# Explanation texts (RD-33 to RD-38)
# ---------------------------------------------------------------------------------------------------------------
def _banned(body):
    """The names of the existing lists (RD-36) and new patterns (RD-37) that `body` meets."""
    import validate_report as rules  # inside the function: validate_report imports this module
    low = body.lower()
    found = [name for name, words in (("STRONG_WORDS", rules.STRONG_WORDS), ("PRESCRIPTIVE", rules.PRESCRIPTIVE))
             if any(word in low for word in words)]
    found += [name for name in ("GLOBAL_BANS", "NOT_DETECTED_PAT", "CARRIES_PAT", "UNMEASURED_PAT", "ABSOLUTE_PAT")
              if getattr(rules, name).search(body)]
    found += [pid for pid, pattern in rules.DP_FORBIDDEN_RE if pattern.search(body)]
    if rules.PHENOTYPE_RE.search(body):
        found.append("phenotype-term")
    if rules.STAR_NAME_RE.search(body):
        found.append("star-allele")
    names = {name for key, row in rules.DRUGS.items() for name in (key, row.get("display_name", key))}
    if any(re.search(r"(?<!\w)%s(?!\w)" % re.escape(name.casefold()), body.casefold()) for name in names):
        found.append("medicine")
    found += [pid for pid, pattern in _RD_FORBIDDEN_RE if pattern.search(body)]
    if PER_COPY_RE.search(body):
        found.append("per-copy")
    return found


def _without_abbreviation_periods(text):
    """`text` with the periods of its dotted abbreviations taken out, except one that ends a sentence."""
    def joined(match):
        ends = _AFTER_ABBREVIATION_RE.match(match.string, match.end())
        return match.group().replace(".", "") + ("." if ends else "")
    return _ABBREVIATION_RE.sub(joined, text)


def text_problems(text):
    """What is wrong with one explanation text; empty when it passes the form rules and every ban. A text starts with
    its one slot; the slot is the only part that no scan reads, and nothing is exempt."""
    slot = next((s for s in _SLOTS if text.startswith(s)), None)
    body = text[len(slot):] if slot else text
    problems = []
    if slot is None or any(s in body for s in _SLOTS):
        problems.append("slot")
    if len(body) > TEXT_LIMIT:
        problems.append("length")
    if any(not " " <= character <= "~" for character in text):
        problems.append("ascii")
    if re.search(r"[0-9]", body):
        problems.append("digits")
    if "://" in body or "www." in body.lower():
        problems.append("link")
    if _MARKUP_RE.search(body):
        problems.append("markup")
    if not text.endswith("."):
        problems.append("period")
    sentences = _SENTENCE_END_RE.split(_without_abbreviation_periods(text.strip()))
    if len(sentences) > 2:
        problems.append("sentences")
    if not all(_SENTENCE_STARTS_RE.match(sentence) for sentence in sentences[1:]):
        problems.append("second-sentence")
    return problems + _banned(body)


def check_registry(texts):
    """The (text_id, problem) pairs of a text registry: id, row shape, kind, the text itself, its slot, and ownership:
    every item of `applies_to` belongs to at most one text."""
    problems, owned = [], set()
    for text_id, row in texts.items():
        if not (isinstance(text_id, str) and _TEXT_ID_RE.fullmatch(text_id)):
            problems.append((text_id, "text-id"))
        if not (_closed(row, ("kind", "text", "applies_to")) and isinstance(row["text"], str)):
            problems.append((text_id, "shape"))
            continue
        kind = row["kind"]
        if kind not in ("condition", "measure", "gene"):
            problems.append((text_id, "kind"))
            continue
        problems += [(text_id, problem) for problem in text_problems(row["text"])]
        if not row["text"].startswith("<gene>" if kind == "gene" else "<label>"):
            problems.append((text_id, "slot"))
        keys = ("gene",) if kind == "gene" else ("rsid", "label")
        items = row["applies_to"]
        if not (isinstance(items, list) and items and all(
                _closed(item, keys) and all(isinstance(v, str) and v for v in item.values()) for item in items)):
            problems.append((text_id, "applies-to"))
            continue
        for item in items:
            owner = tuple(item[key] for key in keys)
            if owner in owned:
                problems.append((text_id, "owned-twice"))
            owned.add(owner)
    return problems


# ---------------------------------------------------------------------------------------------------------------
# Approved content (RD-84): binding a record of the list to a panel entry or a gene table
# ---------------------------------------------------------------------------------------------------------------
def _owns(text_id, rsid=None, label=None, gene=None):
    """Whether the registered text belongs to this marker and label, or to this gene (RD-34)."""
    row = TEXTS.get(text_id)
    if row is None:
        return False
    if gene is not None:
        return row["kind"] == "gene" and {"gene": gene} in row["applies_to"]
    return row["kind"] in ("condition", "measure") and {"rsid": rsid, "label": label} in row["applies_to"]


def _require_carried(name, carrier, allowed):
    """A content field already on the entry or gene table equals the approved one."""
    for field in CONTENT_FIELDS:
        if field in carrier and (field not in allowed or not _same(carrier[field], allowed[field])):
            raise _refuse(name, field)


def check_entry(entry, record, capture):
    """Everything that binds one record of the list to one panel entry: the key, the locus, the scope, the allele
    identity and the frequency calculated from the record. Returns the content fields the entry may carry (no
    `frequency` where the data are not comparable enough); a field the entry already carries must equal its one."""
    name, key = entry.get("rsid"), record["key"]
    if (name, entry.get("effect_allele"), entry.get("result_type"), entry.get("condition")) \
            != (key["rsid"], key["effect_allele"], key["result_type"], key["label"]):
        raise _refuse(name, "key")
    if entry.get("result_type") == "pgx_gene":
        raise _refuse(name, "marker")
    if any(not _same(entry.get(part), record["locus"].get(part)) for part in LOCUS_KEYS):
        raise _refuse(name, "locus")
    allowed = {}
    for field in ("direction", "explanation"):
        if field not in record:
            continue
        value = record[field]
        if not (check_shape(field, value) and check_scope(field, entry)):
            raise _refuse(name, field)
        if field == "explanation" and not _owns(value["text_id"], rsid=name, label=entry.get("condition")):
            raise _refuse(name, field)
        allowed[field] = copy.deepcopy(value)
    if "frequency_record" in record:
        frequency = record["frequency_record"]
        if record_problems(frequency):
            raise _refuse(name, "record")
        if not check_scope("frequency", entry):
            raise _refuse(name, "scope")
        if not same_allele(frequency["variant_id"], record["locus"], entry["effect_allele"]):
            raise _refuse(name, "allele")
        value = frequency_field(frequency, entry["effect_allele"], capture)
        if value is not None:
            allowed["frequency"] = value
    _require_carried(name, entry, allowed)
    return allowed


def check_gene(gene, table, record):
    """The same for the table of a gene result, whose record holds an explanation only and has no locus."""
    allowed = {}
    if "explanation" in record:
        value = record["explanation"]
        if not (check_shape("explanation", value) and _owns(value["text_id"], gene=gene)):
            raise _refuse(gene, "explanation")
        allowed["explanation"] = copy.deepcopy(value)
    _require_carried(gene, table, allowed)
    return allowed


def _field_inside(value):
    """The first content field that stands anywhere inside `value`, or None."""
    if isinstance(value, dict):
        found = next((field for field in CONTENT_FIELDS if field in value), None)
        if found:
            return found
        value = list(value.values())
    if not isinstance(value, list):
        return None
    return next(filter(None, map(_field_inside, value)), None)


def check_preloaded(variants, genes, approved):
    """Content that a build input already carries, on a panel entry or a gene table, is refused unless the approved
    list holds the same for it. `approved` may be None: then every carried field is refused. Nothing is written."""
    records = {} if approved is None else {tuple(r["key"][part] for part in KEY_PARTS): r for r in approved["entries"]}
    for entry in variants:
        carried = [field for field in CONTENT_FIELDS if field in entry]
        if not carried:
            continue
        name = entry.get("rsid") or entry.get("gene")
        key = tuple(entry.get(part) for part in ("rsid", "effect_allele", "result_type", "condition"))
        record = next((r for listed, r in records.items() if listed == key), None)
        if record is None:
            raise _refuse(name, carried[0])
        check_entry(entry, record, approved["capture"])
    for gene, table in genes.items():
        rows = [value for value in table.values() if isinstance(value, list)]
        nested = _field_inside(rows)
        if nested:
            raise _refuse(gene, nested)  # a row is a marker of the gene result or a fact of it (RD-34)
        carried = [field for field in CONTENT_FIELDS if field in table]
        if not carried:
            continue
        record = None if approved is None else approved["genes"].get(gene)
        if record is None:
            raise _refuse(gene, carried[0])
        check_gene(gene, table, record)


def _refuse_renamed(variants, merges):
    """R316-1: no content field on a marker that the panel's merge map renames, in either direction (the marker's rsID
    is renamed, or another rsID is renamed to it): the call could then come from another marker's row."""
    carrying = [(entry, [f for f in CONTENT_FIELDS if f in entry]) for entry in variants]
    carrying = [(entry, fields) for entry, fields in carrying if fields]
    if not carrying:
        return  # a merge map is large: it is read only when a marker carries content
    renamed = {rsid for old, new in merges.items() if old != new for rsid in (old, new)}
    for entry, fields in carrying:
        if entry.get("rsid") in renamed:
            raise _refuse(entry["rsid"], "merged (%s)" % ", ".join(fields))


# ---------------------------------------------------------------------------------------------------------------
# The approved list (RD-84) and the capture it names (D5)
# ---------------------------------------------------------------------------------------------------------------
def _parse(data, name, bad="json"):
    """One JSON value; a key that is written twice is refused."""
    def members(pairs):
        if len({key for key, _value in pairs}) != len(pairs):
            raise _refuse(name, "doubled-key")
        return dict(pairs)
    try:
        return json.loads(data, object_pairs_hook=members)
    except ContentError:
        raise
    except ValueError:
        raise _refuse(name, bad) from None


def _is_hash(value):
    return isinstance(value, str) and _HASH_RE.fullmatch(value) is not None


def _file_ref(value):
    """`disjoint_samples`: None, or the path and hash of the statement file."""
    return value is None or (_closed(value, ("path", "sha256")) and isinstance(value["path"], str)
                             and bool(value["path"]) and _is_hash(value["sha256"]))


def _capture_ok(capture):
    return (_closed(capture, ("dataset", "manifest_sha256", "disjoint_samples")) and capture["dataset"] == DATASET
            and _is_hash(capture["manifest_sha256"]) and _file_ref(capture["disjoint_samples"]))


def _entry_problem(entry):
    if not (isinstance(entry, dict) and {"key", "locus"} <= set(entry) <= {"key", "locus"} | set(_RECORD_PARTS)):
        return "entry"
    key, locus = entry["key"], entry["locus"]
    if not (_closed(key, KEY_PARTS) and all(isinstance(value, str) and value for value in key.values())):
        return "key"
    if key["result_type"] not in EXPLANATION_TYPES:
        return "marker"  # a marker of a gene result carries no content (RD-34)
    if not (_closed(locus, LOCUS_KEYS) and _whole(locus["position"]) and locus["position"] > 0
            and all(isinstance(locus[part], str) and locus[part] for part in LOCUS_KEYS if part != "position")):
        return "locus"
    for field in ("direction", "explanation"):
        if field in entry and not check_shape(field, entry[field]):
            return field
    if "frequency_record" in entry and record_problems(entry["frequency_record"]):
        return "frequency_record"
    return None


def _list_problem(approved):
    """The failed item of a list that is not well-formed, or None."""
    if not _closed(approved, ("content_version", "capture", "source_rows", "entries", "genes")):
        return "keys"
    if not (_whole(approved["content_version"]) and approved["content_version"] == 1):
        return "content_version"
    entries, genes, capture = approved["entries"], approved["genes"], approved["capture"]
    if not isinstance(entries, list):
        return "entry"
    if not isinstance(genes, dict):
        return "genes"
    if not ((not entries and not genes) if capture is None else _capture_ok(capture)):
        return "capture"
    rows = approved["source_rows"]
    if not (isinstance(rows, list) and all(
            _closed(row, _ROW_KEYS) and all(isinstance(value, str) for value in row.values()) for row in rows)):
        return "source_rows"
    seen = set()
    for entry in entries:
        problem = _entry_problem(entry)
        if problem:
            return problem
        key = tuple(entry["key"][part] for part in KEY_PARTS)
        if key in seen:
            return "doubled-entry"
        seen.add(key)
    for symbol, record in genes.items():
        if not (symbol and _closed(record, ("explanation",)) and check_shape("explanation", record["explanation"])):
            return "genes"
    return None


def load_list(path=None):
    """The approved list, from the fixed file when no path is given. A missing, unreadable or malformed list is a
    ContentError, never an empty list."""
    try:
        with open(LIST_PATH if path is None else path, "rb") as fh:
            data = fh.read()
    except OSError:
        raise _refuse("content list", "unreadable") from None
    approved = _parse(data, "content list")
    problem = _list_problem(approved)
    if problem:
        raise _refuse("content list", problem)
    return approved


def verify_capture(capture, manifest, files):
    """D5: the capture object of the list, the bytes of its manifest and {path: bytes} of every captured file, the
    statement among them. The manifest is {"files": {path: sha256}, "disjoint_samples": {"path", "sha256"} or null};
    its hash is the one the list holds, it names the same statement as the list, and it names every file given and
    no other. True, or a ContentError."""
    if not _capture_ok(capture):
        raise _refuse("capture", "shape")
    if hashlib.sha256(manifest).hexdigest() != capture["manifest_sha256"]:
        raise _refuse("capture", "manifest-hash")
    listed = _parse(manifest, "capture", bad="manifest")
    if not (_closed(listed, ("files", "disjoint_samples")) and isinstance(listed["files"], dict)
            and all(_is_hash(value) for value in listed["files"].values()) and _file_ref(listed["disjoint_samples"])):
        raise _refuse("capture", "manifest")
    statement = listed["disjoint_samples"]
    if not _same(statement, capture["disjoint_samples"]):
        raise _refuse("capture", "statement")
    expected = dict(listed["files"])
    if statement is not None:
        if expected.setdefault(statement["path"], statement["sha256"]) != statement["sha256"]:
            raise _refuse("capture", "manifest")
    if set(files) != set(expected):
        raise _refuse("capture", "files")
    if any(hashlib.sha256(files[path]).hexdigest() != digest for path, digest in expected.items()):
        raise _refuse("capture", "file-hash")
    return True


# ---------------------------------------------------------------------------------------------------------------
# A finding against the approved list (RD-74)
# ---------------------------------------------------------------------------------------------------------------
def _finding_key(finding):
    """The gene symbol of a gene result, the entry key of a single marker, or None for a gene that is no text."""
    if finding.get("result_type") == "pgx_gene" and finding.get("rsid") is None:
        gene = finding.get("gene")
        return gene if isinstance(gene, str) else None
    return tuple(finding.get(part) for part in ("rsid", "effect_allele", "result_type", "condition"))


def _record_of(key, approved):
    """The entry of a single marker; a gene result has no locus and no record here."""
    if approved is None or not isinstance(key, tuple):
        return None
    return next((r for r in approved["entries"] if tuple(r["key"][part] for part in KEY_PARTS) == key), None)


def approved_fields(key, approved):
    """The content fields the list gives for a gene symbol or an entry key (rsid, effect_allele, result_type, label),
    `frequency` calculated from the captured record. A gene explanation whose text is not registered to the gene is a
    ContentError; a marker explanation whose text is not registered to the marker is not among the fields (RD-34)."""
    if isinstance(key, str):
        return check_gene(key, {}, approved["genes"].get(key, {}))
    record = _record_of(key, approved)
    if record is None:
        return {}
    fields = {name: copy.deepcopy(record[name]) for name in ("direction", "explanation") if name in record}
    text = fields.get("explanation")
    if check_shape("explanation", text) and not _owns(text["text_id"], rsid=key[0], label=key[3]):
        del fields["explanation"]  # RD-34, as `check_entry`: the text is not registered to this marker and label
    if "frequency_record" in record:
        value = frequency_field(record["frequency_record"], key[1], approved["capture"])
        if value is not None:
            fields["frequency"] = value
    return fields


def _frequency_problems(value, finding):
    """What the field itself shows to be wrong: its groups, its bounds and its effect allele."""
    if not isinstance(value, dict):
        return []  # the shape item says so
    problems, groups = [], value.get("groups")
    if not (isinstance(groups, list) and len(groups) == len(GROUPS)
            and all(_closed(group, ("group", "count", "total")) and group["group"] == code
                    and _whole(group["count"]) and _whole(group["total"]) and group["count"] <= group["total"]
                    for group, code in zip(groups, GROUPS))
            and len(counted_groups(groups)) >= 2):
        problems.append("groups")
    elif not _same({part: value.get(part) for part in ("groups_counted", "low", "high")}, _bounds(groups)):
        problems.append("bounds")
    if value.get("effect_allele") != finding.get("effect_allele"):
        problems.append("effect_allele")
    return problems


def _elsewhere(field_name, finding, record):
    """Whether the finding is at another place than the approved record, or, for `frequency`, the record's variant id
    is not the effect allele of a forward locus."""
    locus = record["locus"]
    if finding.get("chromosome") != locus["chromosome"] or finding.get("position") != locus["position"]:
        return True
    if field_name != "frequency":
        return False
    if locus["strand"] != "forward":
        return True
    frequency = record.get("frequency_record")
    return frequency is not None and not same_allele(frequency["variant_id"], locus, finding.get("effect_allele"))


def field_problems(finding, approved):
    """The (field, item) pairs of what rule R13 refuses in one finding. `approved` is the loaded list, or None when it
    could not be read: then no field is approved. A malformed value is reported, never raised."""
    carried = [field for field in CONTENT_FIELDS if field in finding]
    if not carried:
        return []
    key = _finding_key(finding)
    record = _record_of(key, approved)
    try:
        allowed = approved_fields(key, approved) if approved is not None and key is not None else {}
    except ContentError:
        allowed = {}
    problems = []
    for field in carried:
        value = finding[field]
        if not check_shape(field, value) or _holds_float(value):
            problems.append((field, "shape"))
        # a finding states the strand of its call; only a panel entry states it on itself
        if not check_scope(field, finding) or (field == "frequency" and "call" not in finding):
            problems.append((field, "scope"))
        if field == "frequency":
            problems += [(field, item) for item in _frequency_problems(value, finding)]
        if field not in allowed or not _same(value, allowed[field]):
            problems.append((field, "approved"))
        if record is not None and _elsewhere(field, finding, record):
            problems.append((field, "locus"))
    return problems


def document_problems(document):
    """The (field, item) pairs that hold for the findings document as a whole, asked once (R316-3): its version is
    1.4.0 exactly when a finding holds a content field, and such a document states its input build."""
    holds = any(field in finding for finding in document["findings"] for field in CONTENT_FIELDS)
    provenance = document.get("provenance")
    built = isinstance(provenance, dict) and "input_build" in provenance and "build_basis" in provenance
    wrong = (document.get("schema_version") != SCHEMA_VERSION or not built) if holds \
        else document.get("schema_version") == SCHEMA_VERSION
    return [("schema_version", "version")] if wrong else []


# --- D-F02, D-Q4 (v0.7.0 S3): the caution of a detected copy that holds no frequency ---------------------------------
# The three approved carriers whose panel entries hold no gnomAD frequency. They are the boundary: annotation, the
# template preflight and validation judge a finding by the one rule below, and a finding of any other entry is unchanged.
UNHELD_FREQUENCY_CARRIERS = {
    # rsID: (GRCh37 chromosome, position, forward effect allele)
    "rs1801152": ("12", 103234251, "T"),
    "rs80338737": ("15", 45661562, "T"),
    "rs62653012": ("1", 68903895, "C"),
}


def _approved_carrier(finding):
    """True when the finding is one of the three carriers by rsID, chromosome, position and effect allele."""
    rsid = finding.get("rsid")
    record = UNHELD_FREQUENCY_CARRIERS.get(rsid) if isinstance(rsid, str) else None
    return record is not None and record == (finding.get("chromosome"), finding.get("position"),
                                             finding.get("effect_allele"))


def _reliability(finding):
    return (finding.get("confidence") or {}).get("array_reliability") or {}


def unheld_carrier(finding):
    """True for a detected copy (het or hom_alt, ClinVar group P) of an approved carrier whose finding holds no frequency
    (rarity "unknown"). It reads the finding's identity, call and rarity, never its warning."""
    clinvar = (finding.get("evidence") or {}).get("clinvar") or {}
    return (_approved_carrier(finding) and finding.get("result_type") == "carrier_status"
            and finding.get("state") == "detected" and (finding.get("call") or {}).get("zygosity") in ("het", "hom_alt")
            and _reliability(finding).get("rarity_class") == "unknown"
            and significance_group(clinvar.get("significance")) == "P")


def unheld_caution_problem(finding):
    """The message for a finding of an approved carrier whose warning fields do not agree with the rule, or None. A
    matching finding holds `array_confirm` in its caveats and its ppv_note and no rare caution; any other finding of the
    three holds it in neither. The message names the finding and no value."""
    if not _approved_carrier(finding):
        return None
    text = CAVEAT_REGISTRY["array_confirm"]
    caveats = finding.get("caveats") or ()
    held = (text in caveats, _reliability(finding).get("ppv_note") == text)
    if unheld_carrier(finding):
        if all(held) and CAVEAT_REGISTRY["rare_ppv"] not in caveats:
            return None
        return ("finding %s: a detected copy with no held frequency holds the array_confirm caution in its caveats and "
                "its ppv_note, and no rare caution" % finding.get("finding_id"))
    if any(held):
        return ("finding %s: it holds the array_confirm caution, which its state and rarity do not call for"
                % finding.get("finding_id"))
    return None


def section_findings(section, findings):
    """The findings one report section cites, by the citations of its claims and by its contradiction ids. The section
    can be a model's: a part of another shape cites nothing."""
    listed = lambda value: value if isinstance(value, list) else []  # noqa: E731
    by_id = {f["finding_id"]: f for f in findings["findings"]}
    ids = [citation.get("finding_id") for claim in listed(section.get("claims")) if isinstance(claim, dict)
           for citation in listed(claim.get("citations")) if isinstance(citation, dict)]
    reported = [i for i in listed(section.get("contradiction_ids")) if isinstance(i, str)]
    for contradiction in findings.get("contradictions", []):
        if contradiction.get("contradiction_id") in reported:
            ids += contradiction.get("finding_ids") or []
    return [by_id[i] for i in ids if isinstance(i, str) and i in by_id]


def needs_array_confirm(finding):
    """True when a section that cites the finding carries the `array_confirm` caveat."""
    return unheld_carrier(finding) or CAVEAT_REGISTRY["array_confirm"] in (finding.get("caveats") or ())


def section_cautions(section, findings):
    """(the section carries `array_confirm`, the section may not hold `rare_ppv`) from what it cites. A section that
    cites a result with no held frequency holds the rare caution only when it also cites a detected rare or ultra_rare
    result (F02)."""
    cited = section_findings(section, findings)
    rare = any(f.get("state") == "detected" and _reliability(f).get("rarity_class") in ("rare", "ultra_rare")
               for f in cited)
    return any(needs_array_confirm(f) for f in cited), not rare and any(unheld_carrier(f) for f in cited)


# --- RD-86 (v0.7.0 S3, D-F06, NQ4): the listed traits and the approved population-evidence records ---------------------
# The closed list of RD-86 of docs/report-content.md.
ANCESTRY_TRAIT_RSIDS = ("rs4988235", "rs671", "rs12913832", "rs1800407", "rs1805007", "rs1805008", "rs1426654",
                        "rs16891982", "rs1042602", "rs1801133")
# The owner-approved records; the figures of each stand in docs/loop-spec.md.
POPULATION_RECORDS = {
    # rsID: (GRCh37 chromosome, position, reference allele, forward effect allele)
    "rs1801133": ("1", 11856378, "G", "A"),
}


def listed_trait(item):
    """True for a release-format trait (a panel entry or a finding, in any state) whose rsID is in the closed list."""
    return item.get("result_type") == "trait" and item.get("rsid") in ANCESTRY_TRAIT_RSIDS


def population_record_problem(item, build):
    """The failed item of a listed trait (`genome_build`, `record`, `chromosome`, `position` or `effect_allele`), or None.
    `build` is the build the panel or the findings document states. Anything that is no listed trait has no problem."""
    if not listed_trait(item):
        return None
    if build != "GRCh37":
        return "genome_build"
    record = POPULATION_RECORDS.get(item["rsid"])
    if record is None:
        return "record"
    chromosome, position, _reference, effect = record
    for name, approved in (("chromosome", chromosome), ("position", position), ("effect_allele", effect)):
        if item.get(name) != approved:
            return name
    return None


def population_record_message(name, problem):
    """The diagnostic of a refusal: what is refused and the failed item, never a value."""
    return "%s: no matching approved population-evidence record for this listed trait; failed item: %s" % (name, problem)


# --- RD-86, RD-97: the two caveats that follow what a section cites ----------------------------------------------------
SCOPE_CAVEAT_IDS = ("ancestry_frequency", "vkorc1_scope")


def section_scope_caveats(section, findings, full):
    """The ids of RD-86 and RD-97 that one report section carries, once each, by the citations of its claims. `full` is
    true for a full-mode report, whose sections the model names: there every section but the Summary that cites a listed
    trait carries the ancestry caveat, and in a code-owned report only `s_traits` does."""
    cited = section_findings({"claims": section.get("claims")}, findings)
    sid = section.get("section_id")
    due = []
    if (sid != "s_summary" if full else sid == "s_traits") and any(listed_trait(f) for f in cited):
        due.append("ancestry_frequency")
    if sid == "s_pgx" and any(f.get("result_type") == "pgx_gene" and f.get("gene") == "VKORC1" for f in cited):
        due.append("vkorc1_scope")
    return due
