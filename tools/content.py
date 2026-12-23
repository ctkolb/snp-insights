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
import json
import re
from decimal import Decimal, InvalidOperation
from fractions import Fraction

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
TEXT_LIMIT = 240

# The registry of explanation texts: {text_id: {"kind": "condition" | "measure" | "gene", "text": "...",
# "applies_to": [{"rsid": ..., "label": ...} or {"gene": ...}]}}. It ships empty: no text is approved.
TEXTS = {}


class ContentError(ValueError):
    """A refusal. The message is `<public id>: <failed item>`."""


def _refuse(name, item):
    return ContentError("%s: %s" % (name, item))


def _closed(value, keys):
    return isinstance(value, dict) and set(value) == set(keys)


def _whole(value):
    """A whole number from 0 that is not a boolean."""
    return type(value) is int and value >= 0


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
    """Whether `value` has the closed keys and the types of the content field, without the schema package."""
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
                    and _whole(group["count"]) and _whole(group["total"]) for group, code in zip(groups, GROUPS))
            and _whole(value["groups_counted"]) and 2 <= value["groups_counted"] <= len(GROUPS)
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
    sentences = re.split(r"(?<=[.!?])\s+", text.strip())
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
