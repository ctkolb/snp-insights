#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 ctkolb
"""Tests of the report-content data fields (docs/report-content.md, v0.6.0 S1). No framework; run with:

    python3 -B tests/test_report_content.py

Every rsID, gene symbol, label, count and frequency in this module is invented. Panels are built in memory; files are
written only under temporary folders that the gate which makes them removes.
"""
import ast
import contextlib
import copy
import functools
import hashlib
import importlib
import importlib.util
import inspect
import json
import os
import pathlib
import re
import shutil
import sys
import tempfile
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _sub in ("tools", "stage2", "stage3", "scripts", "tests"):
    if os.path.join(ROOT, _sub) not in sys.path:
        sys.path.insert(0, os.path.join(ROOT, _sub))

FIXED_AT = "2026-01-01T00:00:00Z"
ZERO_HASH = "0" * 64
MADE_FOLDERS = []
GATES = []


def _mod(name):
    return importlib.import_module(name)


def gate(name):
    def deco(fn):
        GATES.append((name, fn))
        return fn
    return deco


class GateError(AssertionError):
    pass


def _require(msg, cond):
    if not cond:
        raise GateError(msg)


@contextlib.contextmanager
def _tmp():
    folder = tempfile.mkdtemp(prefix="report-content-")
    MADE_FOLDERS.append(folder)
    try:
        yield folder
    finally:
        shutil.rmtree(folder)


def _canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def _sha(obj):
    data = obj if isinstance(obj, str) else _canon(obj)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def _read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
        return fh.read()


# ---------------------------------------------------------------------------------------------------------------
# Invented panels and raw files
# ---------------------------------------------------------------------------------------------------------------
PROMPT_GENE = "TESTG3"
INVENTED_SOURCES = [{"source": "Example source", "release": "example-1", "retrieved_at": FIXED_AT, "license": "none"}]


def _entry(rsid, gene, condition, category, result_type, effect, **extra):
    entry = {"rsid": rsid, "gene": gene, "condition": condition, "category": category, "result_type": result_type,
             "effect_allele": effect, "assayability": "snp", "strand": "forward", "chromosome": "1",
             "position": int(rsid[2:]), "reference_allele": "G", "alternate_alleles": [effect],
             "alternate_allele": effect, "gnomad_af": 0.2, "clinvar": None, "snpedia": None,
             "association": "replicated"}
    entry.update(extra)
    return entry


def _panel(variants):
    return {"panel_version": "0.0.0", "genome_build": "GRCh37", "strand": "forward",
            "sources": copy.deepcopy(INVENTED_SOURCES), "merges": {}, "variants": variants}


def new_type_panel():
    """One carrier, one trait and one discussion prompt (a new result type), all invented."""
    prompt = {"kind": "test", "topic_id": "lpa-blood-test", "basis": "guideline",
              "source_ids": ["guideline:lpa-acc-aha-2026"]}
    return _panel([
        _entry("rs9000001", "TESTG1", "Example condition one", "carrier", "carrier_status", "A"),
        _entry("rs9000002", "TESTG2", "Example measure levels", "trait", "trait", "T"),
        _entry("rs9000003", PROMPT_GENE, "Example marker levels", "prompt", "discussion_prompt", "A",
               prompt=prompt, association="none")])


def trait_panel():
    return _panel([
        _entry("rs9000004", "TESTG4", "Example other levels", "trait", "trait", "A"),
        _entry("rs9000005", "TESTG5", "Example further levels", "trait", "trait", "T")])


PANELS = (("new_type", new_type_panel), ("trait", trait_panel))
RAW_CASES = ("detected", "not_covered", "no_call")


@contextlib.contextmanager
def _registered():
    """The invented prompt gene in the closed gene registry for one block; the registry is restored afterwards."""
    registry = _mod("prompts").GENE_REGISTRY["discussion_prompt"]
    saved = dict(registry)
    registry[PROMPT_GENE] = "single"
    try:
        yield
    finally:
        registry.clear()
        registry.update(saved)


def _raw_text(panel, case):
    lines = ["#Invented synthetic raw data for the report-content tests; not a real person.",
             "#Data was collected using AncestryDNA array version: TESTARRAY-1",
             "#Data is formatted using AncestryDNA converter version: TESTCONVERTER-1",
             "#using human reference build 37.1 coordinates.",
             "rsid\tchromosome\tposition\tallele1\tallele2"]
    if case == "not_covered":
        lines.append("rs9000999\t2\t9000999\tA\tA")
    else:
        for v in panel["variants"]:
            alleles = (v["reference_allele"], v["effect_allele"]) if case == "detected" else ("0", "0")
            lines.append("%s\t%s\t%s\t%s\t%s" % ((v["rsid"], v["chromosome"], v["position"]) + alleles))
    return "\n".join(lines) + "\n"


def annotated(panel, case="detected", **kwargs):
    """The real annotator output of an invented panel and raw file, with the clock and the version stamp fixed."""
    with _tmp() as folder:
        raw = os.path.join(folder, "raw.txt")
        with open(raw, "w", encoding="utf-8") as fh:
            fh.write(_raw_text(panel, case))
        doc = _mod("annotate").build_findings(raw, panel, {}, **kwargs)
    doc["provenance"]["generated_at"] = FIXED_AT
    doc["provenance"]["pipeline_version"] = "0.0.0"
    return doc


def _template(doc, approved=None):
    return _mod("run").template_ir(doc, ZERO_HASH, approved)


def _validate(doc, report, **kwargs):
    """validate_report.check with the report bound to a findings file written for the call."""
    with _tmp() as folder:
        path = os.path.join(folder, "findings.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, indent=2)
        report = dict(report, findings_hash=_mod("run").sha256_file(path))
        errors, _warnings = _mod("validate_report").check(path, report, findings=doc, **kwargs)
    return errors


# ---------------------------------------------------------------------------------------------------------------
# The two removal functions. Their logic is complete here and is not edited by a later step (CH-5, CH-6).
# ---------------------------------------------------------------------------------------------------------------
SCHEMA_1_4_0 = "1.4.0"
CONTENT_DEFS = ("carries_content", "content_source_id", "direction", "explanation", "frequency")
CONTENT_PROPERTIES = ("direction", "frequency", "explanation")


def strip_1_4_0(schema):
    """The findings schema without exactly the 1.4.0 additions of the content fields: the version in the two enums, the
    five definitions, the three finding properties, every conditional whose description starts with `RD-`, and the
    consequence of the new-type conditional set back to the constant 1.3.0."""
    out = copy.deepcopy(schema)

    def ours(conditional):
        return str(conditional.get("description", "")).startswith("RD-")

    def drop(values):
        if SCHEMA_1_4_0 in values:
            values.remove(SCHEMA_1_4_0)

    drop(out["properties"]["schema_version"]["enum"])
    out["allOf"] = [c for c in out["allOf"] if not ours(c)]
    for conditional in out["allOf"]:
        condition = conditional.get("if", {}).get("properties", {}).get("schema_version", {})
        if "enum" in condition:
            drop(condition["enum"])
        result = conditional.get("then", {}).get("properties", {}).get("schema_version", {})
        if result.get("enum") == ["1.3.0", SCHEMA_1_4_0]:
            del result["enum"]
            result["const"] = "1.3.0"
    for name in CONTENT_DEFS:
        out["$defs"].pop(name, None)
    finding = out["$defs"]["finding"]
    for name in CONTENT_PROPERTIES:
        finding["properties"].pop(name, None)
    finding["allOf"] = [c for c in finding["allOf"] if not ours(c)]
    return out


RD82_BEGIN = "<!-- rd-82:begin -->"
RD82_END = "<!-- rd-82:end -->"
RD82_SENTENCES = {
    "version": "A document in which a finding carries a content field of docs/report-content.md declares 1.4.0 in "
               "place of 1.3.0 or 1.2.0.",
    "preservation": "For v0.6.0 release-format output, the byte guarantees of this clause apply after the base "
                    "projection RD-85 of docs/report-content.md, with only the differences of its RD-80 permitted.",
    # v0.6.0 S3b: the rows of RD-82 marked "layout" and "explanation" (D3, D6).
    "layout_detected_section": "The section `s_detected_first` of docs/report-content.md stands before the Summary and "
                               "holds one line for each detected finding of every type.",
    "layout_no_second_home": "A citation in `s_detected_first` or by a `cx_` claim does not count as the finding's "
                             "section.",
    "layout_detected_line": "A detected finding also has one line in `s_detected_first`, which is a closed frame of "
                            "docs/report-content.md; it states the detected allele and nothing else, and it changes no "
                            "frame of this clause.",
    "layout_line_caveats": "A line in `s_detected_first` carries the caveats of the Summary; `prompt_scope` stands in "
                           "the finding's own section, which the line names.",
    "explanation_ceiling": "The report may also say, in one or two general sentences of docs/report-content.md, what "
                           "the measure or condition is.",
    "explanation_claim": "One explanation claim of docs/report-content.md may follow the main claim; R12 scans it in "
                         "full, and it names no medicine, allele or phenotype term.",
}
# The clauses that receive a marked sentence, in the order of their document.
RD82_PLACES = {
    "docs/discussion-prompts.md": (("DP-6", ("version", "preservation")),
                                   ("DP-7", ("preservation", "layout_detected_section")),
                                   ("DP-8", ("layout_no_second_home",)), ("DP-15", ("explanation_ceiling",)),
                                   ("DP-16", ("layout_detected_line", "explanation_claim")),
                                   ("DP-22", ("layout_line_caveats",)),
                                   ("DP-23", ("preservation",)), ("DP-30", ("preservation",))),
    "docs/disease-associations.md": (("C-42", ("preservation",)),),
    "docs/pharmacogenomics.md": (("PGX-20", ("layout_detected_line", "explanation_claim")),),
}


def rd82_block(sentence):
    """One marked paragraph as it is inserted: a blank line, the begin line, the sentence, the end line."""
    return "\n%s\n%s\n%s\n" % (RD82_BEGIN, sentence, RD82_END)


def remove_rd82(text, rel):
    """`text` of the document `rel` without its marked RD-82 sentences. A text with no marker is returned unchanged.
    Otherwise the number of pairs, the sentence in each pair, the clause each pair stands after and the blank lines are
    checked first; any difference raises ValueError and nothing is removed."""
    if RD82_BEGIN not in text and RD82_END not in text:
        return text
    places = RD82_PLACES[rel]
    want = [RD82_SENTENCES[kind] for _clause, kinds in places for kind in kinds]
    found = re.findall(re.escape(RD82_BEGIN) + r"\n(.*?)\n" + re.escape(RD82_END), text, re.S)
    if len(found) != len(want) or text.count(RD82_BEGIN) != len(want) or text.count(RD82_END) != len(want):
        raise ValueError("%s: %d marker pairs, %d expected" % (rel, len(found), len(want)))
    if found != want:
        raise ValueError("%s: the text between two markers is not the sentence of its place" % rel)
    removals, taken = [], 0
    for clause, kinds in places:
        heads = [m.start() for m in re.finditer(r"(?m)^\*\*%s " % re.escape(clause), text)]
        if len(heads) != 1:
            raise ValueError("%s: clause %s occurs %d times" % (rel, clause, len(heads)))
        prefix = clause.split("-")[0]
        following = re.compile(r"(?m)^(?:\*\*%s-[0-9]+ |#)" % prefix).search(text, heads[0] + 2)
        block = text[heads[0]:following.start() if following else len(text)]
        mine = "".join(rd82_block(s) for s in found[taken:taken + len(kinds)])
        taken += len(kinds)
        before = block[:-len(mine + "\n")]
        if not block.endswith(mine + "\n") or not before.endswith("\n") or before.endswith("\n\n") \
                or RD82_BEGIN in before:
            raise ValueError("%s: the sentences of %s do not stand directly after its clause" % (rel, clause))
        removals.append((heads[0] + len(before), heads[0] + len(before) + len(mine)))
    for start, end in sorted(removals, reverse=True):
        text = text[:start] + text[end:]
    return text


def with_rd82(text, rel):
    """The document with the marked sentences in their places, for the tests of the remover."""
    for clause, kinds in RD82_PLACES[rel]:
        head = re.search(r"(?m)^\*\*%s " % re.escape(clause), text).start()
        prefix = clause.split("-")[0]
        following = re.compile(r"(?m)^(?:\*\*%s-[0-9]+ |#)" % prefix).search(text, head + 2)
        end = following.start() if following else len(text)
        mine = "".join(rd82_block(RD82_SENTENCES[k]) for k in kinds)
        text = text[:end - 1] + mine + text[end - 1:]
    return text


# ---------------------------------------------------------------------------------------------------------------
# The base projection (RD-85). The historical scans and digests of the other test modules read their input through
# these three functions, looked up on this module at call time. The request comparisons never read them.
# ---------------------------------------------------------------------------------------------------------------
PROJECTED_FIELDS = ("direction", "frequency", "explanation")


def list_source_rows():
    """The source rows of the shipped approved list; none while the list does not exist."""
    path = os.path.join(ROOT, "data", "targets.release-content.json")
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)["source_rows"]


# RD-81 (v0.6.0 S5): the historical pins hold the version stamp of v0.5.1. The projection puts it back where a
# document states the stamp of v0.6.0; a document with any other stamp keeps it.
STAMP_OF_060 = "0.6.0"
STAMP_BEFORE_060 = "0.5.1"


# v0.7.0 S4: the same for the move to 0.7.0, a distinct and exact step before that one.
STAMP_OF_070 = "0.7.0"


def restore_stamp_060(doc):
    """A copy with the pipeline version of v0.6.0 when the document states that of v0.7.0; the document otherwise."""
    if doc["provenance"].get("pipeline_version") != STAMP_OF_070:
        return doc
    out = copy.deepcopy(doc)
    out["provenance"]["pipeline_version"] = STAMP_OF_060
    return out


def restore_stamp(doc):
    """A copy with the pipeline version of v0.5.1 when the document states that of v0.6.0 or, through that of v0.6.0,
    of v0.7.0; the document otherwise."""
    doc = restore_stamp_060(doc)
    if doc["provenance"].get("pipeline_version") != STAMP_OF_060:
        return doc
    out = copy.deepcopy(doc)
    out["provenance"]["pipeline_version"] = STAMP_BEFORE_060
    return out


def project_findings(doc, rows=None):
    """The findings part. The version stamp is put back first (restore_stamp). A document in which no finding then
    carries a content field is returned as it is, schema version included. Otherwise a copy without the three fields, with the version of today's rule (stage2/annotate.py) and
    without the source rows of the list."""
    doc = restore_stamp(doc)
    if not any(field in finding for finding in doc["findings"] for field in PROJECTED_FIELDS):
        return doc
    out = copy.deepcopy(doc)
    for finding in out["findings"]:
        for field in PROJECTED_FIELDS:
            finding.pop(field, None)
    types = [finding.get("result_type") for finding in out["findings"]]
    if any(t in ("discussion_prompt", "pgx_gene") for t in types):
        out["schema_version"] = "1.3.0"
    else:
        out["schema_version"] = "1.2.0" if any(types) else "1.1.0"
    snapshots = out["provenance"]["annotation_snapshots"]
    for row in (list_source_rows() if rows is None else rows):
        for index in range(len(snapshots) - 1, -1, -1):
            if snapshots[index] == row:
                del snapshots[index]
                break
    return out


def project_index(report):
    """RD-96 comparison 1 (v0.7.0 S3): a copy without the medicine index section, which is removed from the structure
    before it is compared or rendered; the pins of RD-85 stay unedited."""
    out = copy.deepcopy(report)
    out["sections"] = [s for s in out["sections"] if s["section_id"] != "s_medicine_index"]
    return out


def project_structure(report):
    """The report-structure part: a copy without `s_detected_first`, `s_medicine_index`, every `cx_` claim and
    `frequency_scope`, with
    `findings_hash` set to one constant. A `dl_` claim outside that section is an error, so that a stray line cannot
    vanish in a comparison."""
    out = project_index(strip_reserved(report))
    stray = [c["claim_id"] for s in out["sections"] for c in s["claims"] if c["claim_id"].startswith("dl_")]
    _require("a dl_ claim outside s_detected_first: %r" % stray, not stray)
    out["findings_hash"] = ZERO_HASH
    return out


def project_markdown(doc, report):
    """The Markdown part: the projected structure rendered with the inline layout."""
    return _mod("render_report").render(doc, project_structure(report), layout="inline")


# ---------------------------------------------------------------------------------------------------------------
# A0: characterization CH-1 to CH-6. Taken at the base commit; not edited by any later step.
# ---------------------------------------------------------------------------------------------------------------
CH1_REQUESTS = {
    ("new_type", "local"): "92481dca353fca46825cd702f258dda9af0c6463d332baead62560c0fe4fd397",
    ("new_type", "online"): "f8655ae529abc6dd4532ee1dd011ea7fc82cc72408138591636ab66458ce0e6a",
    ("new_type", "skeleton"): "2ca861d0f19b88cf1166d581811c88f21317a225555f3fb9fb35152c3614190b",
    ("trait", "local"): "451dcff80ed01b47b997ab1be69a0af9f07495b90d38a93bd159dec0f2eb8864",
    ("trait", "online"): "7c4558d9dfc21a4161dc19dd5e79a2dc399522994d40f7b66cfe7d9f6cc8ad03",
    ("trait", "skeleton"): "31af41e7471416dbb2698279899f3c0113983b55d39610af09ee7f5dcfdf4433",
}
CH2_FINDINGS = {
    ("new_type", "detected"): "b1be1a8d9b19c9c1850480238f915b636195d9b497b710eca7159de7b9811246",
    ("new_type", "not_covered"): "d577fb2cb325ce4674c3ac318636391a1d9a7bdf55ea9c2bbbd79786d7157148",
    ("new_type", "no_call"): "1470f2006cbb20da848e0e5d2728b377740f1d5178a0dfb969e2229350c131b6",
    ("trait", "detected"): "3f05b06f18d76fdcbe2a4385394e01fafdb019d5eb72704f8dce6be27dbdf005",
    ("trait", "not_covered"): "cca48841b6e63cc8bb4a89fbb39ddb08a55bde5b01b5f1b65221008e47d7e1d0",
    ("trait", "no_call"): "2d1f97eff69f8b66868528d0f22cd5eeb69dcef9277146cee84bd9e543f99603",
}
CH3_PANELS = {
    "build": "39b6480d6b74f778640f4a5968653926c0e10e8357ce0a101a27bfcd33ec6edc",
    "main": "f71f79760452dbcef1b1f58ba9a38abb2003920071666a976826e7acb3c7387c",
}
CH4_ERRORS = {
    ("new_type", "clean"): ([],
                            "4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945"),
    ("new_type", "caveat"): (["R6"],
                             "a5fa12508683472279725ab30989f47056a5324c8c2263d413fc0014e5a3ba8a"),
    ("new_type", "number"): (["R1"],
                             "e832ca4bf7f59bfa27acb19ea637f74ac1b55c423392f3c44b2ee33b918cbaeb"),
    ("new_type", "claim"): (["R7"],
                            "3a9e494fbf033937b4c3f682030bd0c13798f2f8d193a66fdd7dd305b42782ca"),
    ("trait", "clean"): ([],
                         "4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945"),
    ("trait", "caveat"): (["R6"],
                          "a5fa12508683472279725ab30989f47056a5324c8c2263d413fc0014e5a3ba8a"),
    ("trait", "number"): (["R1"],
                          "0e94c09dfb7af3fd923f44801f7ce6f36ac8eff9374171c1ae1e71bf0e1db948"),
    ("trait", "claim"): (["R7"],
                         "eb22d88361723d086c1fca8181607bdf7b69ba650a839b16fd4c4bef7b1999ea"),
}
# The same with the schema package in use, taken from commit ac95bdf with jsonschema 4.26.0: the four cases
# above and three reports that break the report schema.
CH4_SCHEMA_ERRORS = {
    ("new_type", "clean"): ([],
        "4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945"),
    ("new_type", "caveat"): (["R6", "schema"],
        "d77743a7d974019951ab34d4f419192f31dfb23bb07537b5e04c7460be3e7547"),
    ("new_type", "number"): (["R1"],
        "e832ca4bf7f59bfa27acb19ea637f74ac1b55c423392f3c44b2ee33b918cbaeb"),
    ("new_type", "claim"): (["R7"],
        "3a9e494fbf033937b4c3f682030bd0c13798f2f8d193a66fdd7dd305b42782ca"),
    ("new_type", "extra"): (["schema"],
        "9c307726e1e51562dcf716e7169e45e80620052e44edbc5d980768faa371e204"),
    ("new_type", "version"): (["schema"],
        "8103b8b34d01d1376fff87258daeb43212de77bea2b7ca10ab406e8baa21a3a8"),
    ("new_type", "claim_key"): (["schema"],
        "fb78c64c3d086c21cf49f3c345e60ba1e4316a40267df9ed591a5a3195cf8c35"),
    ("trait", "clean"): ([],
        "4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945"),
    ("trait", "caveat"): (["R6", "schema"],
        "d77743a7d974019951ab34d4f419192f31dfb23bb07537b5e04c7460be3e7547"),
    ("trait", "number"): (["R1"],
        "0e94c09dfb7af3fd923f44801f7ce6f36ac8eff9374171c1ae1e71bf0e1db948"),
    ("trait", "claim"): (["R7"],
        "eb22d88361723d086c1fca8181607bdf7b69ba650a839b16fd4c4bef7b1999ea"),
    ("trait", "extra"): (["schema"],
        "9c307726e1e51562dcf716e7169e45e80620052e44edbc5d980768faa371e204"),
    ("trait", "version"): (["schema"],
        "8103b8b34d01d1376fff87258daeb43212de77bea2b7ca10ab406e8baa21a3a8"),
    ("trait", "claim_key"): (["schema"],
        "fb78c64c3d086c21cf49f3c345e60ba1e4316a40267df9ed591a5a3195cf8c35"),
}
CH5_DOCUMENTS = {
    "docs/disease-associations.md": "614ed330e3747795ccb8f75d147efd197d19bde4b4bfe4c9e02971d4d0d8cfa7",
    "docs/discussion-prompts.md": "9d6135acc6a7bc24e31749d21a447ac568344131ff3fe21c945a8a64dbf50f4e",
    # pin move v070-R6 (owner ruling of 2026-12-29): PGX-3 gains the paragraph "Guideline without recommendation rows";
    # the value before it was 917ab96356ed5a2a166717922850becf9a39d976a9312f4e4cb7ff0e5107e616
    # pin move v0.7.0 S0: the S0 amendments of PGX-1, -2, -3, -5, -13 and -21; the value before it was
    # 0a64a0582115a11ca22ec0b243b6abe47469d6894267f41dd30db0bd051c8340
    # pin move v0.7.0 S3 (D-F03): the closing clause of PGX-16; the value before it was
    # e878646fee33dbd4c7a6418da5b24d8a8c270022141c876948d48a7ae94bb571
    "docs/pharmacogenomics.md": "6a236b45448bee060e043040675ac815c29da51bb7f883a6a31dd570fecf7bc9",
}
CH6_BASE_SCHEMA = "e9ec14452b94d8230a0f20bd75758d6b55acb30f9619d7d6f5f78fa031baecf5"


def ch1_requests():
    prompt, stage3 = _mod("prompt"), _mod("run")
    out = {}
    with _registered():
        for name, panel in PANELS:
            doc = annotated(panel())
            skeleton = stage3.build_skeleton(doc, ZERO_HASH)[0]
            out[name, "local"] = _sha(prompt.build_messages(doc, ZERO_HASH))
            out[name, "online"] = _sha(prompt.build_messages(doc, ZERO_HASH, redact_alleles=True, omit_input_hash=True))
            out[name, "skeleton"] = _sha(stage3.skeleton_prompt(doc, skeleton, ZERO_HASH))
    return out


def ch2_findings():
    with _registered():
        return {(name, case): _sha(annotated(panel(), case)) for name, panel in PANELS for case in RAW_CASES}


def _ch3_inputs():
    targets = {"panel_version": "0.0.0", "variants": [
        {"rsid": "rs9000001", "gene": "TESTG1", "condition": "Example condition one", "category": "carrier",
         "result_type": "carrier_status", "effect_allele": "A", "assayability": "snp", "strand": "forward"},
        {"rsid": "rs9000002", "gene": "TESTG2", "condition": "Example measure levels", "category": "trait",
         "result_type": "trait", "effect_allele": "T", "assayability": "snp", "strand": "forward"}]}
    curated = {"entries": [{"rsid": "rs9000001", "condition": "Example condition one", "significance": "Pathogenic",
                            "review_stars": 2, "review_status": "criteria provided, multiple submitters, no conflicts",
                            "clinvar_record": "clinvar:rcv:RCV000000001"}]}
    dbsnp = ("rsid\tchromosome\tposition\treference_allele\talternate_allele\n"
             "rs9000001\t1\t9000001\tG\tA\nrs9000002\t1\t9000002\tG\tT\n")
    gnomad = ("##fileformat=VCFv4.2\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\n"
              "1\t9000001\trs9000001\tG\tA\t.\tPASS\tAF=0.25;DATASET=exome\n"
              "1\t9000002\trs9000002\tG\tT\t.\tPASS\tAF=0.5;DATASET=genome\n")
    return targets, curated, dbsnp, gnomad


def _ch3_build(**kwargs):
    build_panel = _mod("build_panel")
    targets, curated, _dbsnp, _gnomad = _ch3_inputs()
    dbsnp = {"rs%d" % n: {"chromosome": "1", "position": n, "reference_allele": "G", "alternate_allele": alt,
                          "alternate_alleles": [alt]} for n, alt in ((9000001, "A"), (9000002, "T"))}
    return build_panel.build(targets, copy.deepcopy(INVENTED_SOURCES), gnomad={"rs9000001": {"af": 0.25},
                             "rs9000002": {"af": 0.5}}, dbsnp=dbsnp,
                             curated={e["rsid"]: e for e in curated["entries"]}, **kwargs)


def write_build_inputs(folder, targets=None, curated=None):
    """The files of the invented build for `build_panel.main`; returns the argument list without -o."""
    d_targets, d_curated, dbsnp, gnomad = _ch3_inputs()
    files = {"targets.json": json.dumps(targets or d_targets), "evidence.json": json.dumps(curated or d_curated),
             "dbsnp.tsv": dbsnp, "gnomad.vcf": gnomad}
    for name, text in files.items():
        with open(os.path.join(folder, name), "w", encoding="utf-8") as fh:
            fh.write(text)
    return ["--targets", os.path.join(folder, "targets.json"), "--curated-evidence",
            os.path.join(folder, "evidence.json"), "--dbsnp", os.path.join(folder, "dbsnp.tsv"),
            "--gnomad", os.path.join(folder, "gnomad.vcf")]


def run_build_main(argv):
    """(exit code, standard error) of `build_panel.main`, with its messages captured."""
    import io
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = _mod("build_panel").main(argv)
    return code, err.getvalue()


def ch3_panels():
    with _tmp() as folder:
        argv = write_build_inputs(folder)
        out = os.path.join(folder, "panel.json")
        with _fixed_list(json.loads(EMPTY_LIST_TEXT)):  # the invented targets are no entry of the shipped list
            code, err = run_build_main(argv + ["-o", out])
        _require("the clean build ends with 0: %r %r" % (code, err), code == 0)
        with open(out, "rb") as fh:
            written = hashlib.sha256(fh.read()).hexdigest()
    return {"build": _sha(json.dumps(_ch3_build())), "main": written}


def ch4_errors(hidden=True, more=lambda report: ()):
    """Errors of the template report of one document and of three changed reports, as (codes, digest of the list).
    The schema package is hidden: the pins are of the validator's own rules and hold with and without it."""
    out = {}
    schema_package = patch.dict(sys.modules, {"jsonschema": None}) if hidden else contextlib.nullcontext()
    with _registered(), schema_package:
        for name, panel in PANELS:
            doc = annotated(panel())
            report = project_structure(_template(doc))  # RD-85 projection point: the report of the stored digests
            caveat = copy.deepcopy(report)
            caveat["sections"][0]["caveat_ids"].remove("array_limits")
            number = copy.deepcopy(report)
            number["sections"][0]["claims"][0]["text"] += " 4711."
            claim = copy.deepcopy(report)
            claim["sections"][-1]["claims"].pop()
            for case, changed in (("clean", report), ("caveat", caveat), ("number", number),
                                  ("claim", claim)) + tuple(more(report)):
                errors = _validate(doc, changed)
                out[name, case] = (sorted({code for code, _msg in errors}), _sha([list(e) for e in errors]))
    return out


SCHEMA_CASES = ("extra", "version", "claim_key")


def ch4_schema_cases(report):
    """Reports that break the report schema, so that a change in a schema error shows."""
    extra = dict(copy.deepcopy(report), extra=1)
    version = dict(copy.deepcopy(report), ir_version="9.9.9")
    claim_key = copy.deepcopy(report)
    claim_key["sections"][0]["claims"][0]["extra"] = 1
    return tuple(zip(SCHEMA_CASES, (extra, version, claim_key)))


@gate("V060S1.module_has_no_network_imports")
def _no_network_imports():
    tree = ast.parse(_read("tests/test_report_content.py"))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            names.add((node.module or "").split(".")[0])
    _require("a network module is imported: %r" % sorted(names),
             not names & {"socket", "urllib", "http", "requests", "ftplib", "smtplib"})


@gate("V060S1.CH-1.requests_of_documents_without_content")
def _ch1():
    got = ch1_requests()
    _require("a request changed: %r" % got, got == CH1_REQUESTS)


@gate("V060S1.CH-2.findings_of_panels_without_content")
def _ch2():
    got = ch2_findings()
    _require("a findings document changed: %r" % got, got == CH2_FINDINGS)
    with _registered():
        for case, state in (("detected", "detected"), ("not_covered", "not_covered"), ("no_call", "covered_nocall")):
            states = {f["state"] for _name, panel in PANELS for f in annotated(panel(), case)["findings"]}
            _require("%s: the raw file gives its state: %r" % (case, sorted(states)), states == {state})


@gate("V060S1.CH-3.built_panel_without_content_keys")
def _ch3():
    got = ch3_panels()
    _require("the built panel changed: %r" % got, got == CH3_PANELS)


@gate("V060S1.CH-4.validator_errors_of_documents_without_content")
def _ch4():
    got = ch4_errors()
    _require("the errors changed: %r" % got, got == CH4_ERRORS)
    _require("each changed report is refused and the unchanged one is not",
             all(bool(codes) == (case != "clean") for (_name, case), (codes, _digest) in got.items()))


if importlib.util.find_spec("jsonschema") is not None:  # the schema pass; the pins above hold without the package
    @gate("V060S1.CH-4.validator_errors_with_the_schema_package")
    def _ch4_schema():
        got = ch4_errors(hidden=False, more=ch4_schema_cases)
        _require("the errors changed: %r" % got, got == CH4_SCHEMA_ERRORS)
        _require("each case that breaks the schema has a schema error",
                 all("schema" in codes for (_name, case), (codes, _digest) in got.items()
                     if case in SCHEMA_CASES))
        _require("every schema case ran", set(SCHEMA_CASES) <= {case for _name, case in got})


@gate("V060S1.CH-5.documents_without_their_marked_sentences")
def _ch5():
    for rel, want in CH5_DOCUMENTS.items():
        _require("%s changed outside the marked sentences" % rel, _sha(remove_rd82(_read(rel), rel)) == want)


@gate("V060S1.CH-5.the_remover_removes_exactly_the_marked_sentences")
def _ch5_remover():
    for rel, want in CH5_DOCUMENTS.items():
        base = remove_rd82(_read(rel), rel)
        _require("%s: the inserted sentences are removed again" % rel,
                 _sha(remove_rd82(with_rd82(base, rel), rel)) == want)
        _require("%s: the sentences were inserted" % rel, with_rd82(base, rel) != base)


@gate("V060S1.CH-6.schema_without_the_1_4_0_additions")
def _ch6():
    schema = json.loads(_read("schema/findings.schema.json"))
    _require("the schema changed outside the 1.4.0 additions", _sha(strip_1_4_0(schema)) == CH6_BASE_SCHEMA)


@gate("V060S1.CH-6.the_remover_removes_the_enumerated_additions")
def _ch6_remover():
    base = strip_1_4_0(json.loads(_read("schema/findings.schema.json")))
    grown = copy.deepcopy(base)
    grown["properties"]["schema_version"]["enum"].append("1.4.0")
    grown["allOf"][0]["if"]["properties"]["schema_version"]["enum"].append("1.4.0")
    grown["allOf"][1]["then"]["properties"]["schema_version"] = {"enum": ["1.3.0", "1.4.0"]}
    grown["allOf"] += [{"description": "RD-72: content needs 1.4.0."}, {"description": "RD-72: and the converse."}]
    for name in CONTENT_DEFS:
        grown["$defs"][name] = {"type": "object"}
    for name in CONTENT_PROPERTIES:
        grown["$defs"]["finding"]["properties"][name] = {"$ref": "#/$defs/%s" % name}
    grown["$defs"]["finding"]["allOf"] += [{"description": "RD-10: scope."}, {"description": "RD-16: scope."},
                                           {"description": "RD-31: scope."}]
    _require("the additions are removed and nothing else", _canon(strip_1_4_0(grown)) == _canon(base))
    other = copy.deepcopy(grown)
    other["$defs"]["finding"]["properties"]["another"] = {"type": "string"}
    _require("another addition is not removed", _canon(strip_1_4_0(other)) != _canon(base))


# ---------------------------------------------------------------------------------------------------------------
# T-PROJ (A1): the findings part of the base projection (RD-85) and every projection point.
# ---------------------------------------------------------------------------------------------------------------
SENTINEL_ROW = {"source": "Sentinel source", "release": "sentinel-1", "retrieved_at": FIXED_AT, "license": "none"}
SENTINEL_FIELDS = {
    "direction": {"value": "higher", "source_ids": ["pmid:990000001"]},
    "frequency": {"variant_id": "1-990000002-G-T", "groups_counted": 7},
    "explanation": {"text_id": "sentinel-text", "source_ids": ["pmid:990000003"]},
}


def add_content(doc):
    """An invented content field of each kind on every typed finding, version 1.4.0 and one more source row."""
    for finding in doc["findings"]:
        if "result_type" in finding:
            finding.update(copy.deepcopy(SENTINEL_FIELDS))
    doc["schema_version"] = "1.4.0"
    provenance = doc["provenance"]
    provenance["annotation_snapshots"] = list(provenance["annotation_snapshots"]) + [dict(SENTINEL_ROW)]
    return doc


def _helper():
    """The module object that the historical readers use; it differs from this one when this file runs as a script."""
    helper = _mod("test_report_content")
    for name in ("project_findings", "project_structure", "project_markdown", "list_source_rows"):
        _require("the projection helper provides %s" % name, callable(getattr(helper, name, None)))
    return helper


@contextlib.contextmanager
def _patched(obj, name, value):
    real = getattr(obj, name)
    setattr(obj, name, value)
    try:
        yield
    finally:
        setattr(obj, name, real)


@contextlib.contextmanager
def _sentinel_annotator():
    """Every release-format document the real annotator returns inside the block carries the sentinel content."""
    annotate, helper = _mod("annotate"), _helper()
    real, rows = annotate.build_findings, helper.list_source_rows

    def build_findings(*args, **kwargs):
        doc = real(*args, **kwargs)
        return add_content(doc) if any("result_type" in f for f in doc["findings"]) else doc
    with _patched(annotate, "build_findings", build_findings), \
            _patched(helper, "list_source_rows", lambda: rows() + [SENTINEL_ROW]):
        yield helper


def _sentinel_proof(label, read, want):
    """`read()` through the reader's own path gives the stored base value although the document carries content, and
    the same call gives something else (or fails) with the helper replaced by the identity."""
    with _sentinel_annotator() as helper:
        got = read()
        _require("%s: the base value with the helper: %r" % (label, got), got == want)
        with _patched(helper, "project_findings", lambda doc, rows=None: doc):
            try:
                other = read()
            except AssertionError:
                return
        _require("%s: the reader does not use the helper" % label, other != want)


def _spy_structure(ir):
    out = copy.deepcopy(ir)
    for section in out["sections"]:
        for claim in section["claims"]:
            claim["text"] += " SPY"
    return out


def _spy_markdown():
    """`project_markdown` with a mark added; made before the helper is patched."""
    real = _helper().project_markdown
    return lambda doc, report: real(doc, report) + "SPY"


def _spy_proof(label, name, spy, read):
    """An identity part of the helper: the reader's value changes when the part changes what it returns."""
    helper = _helper()
    before = read()
    with _patched(helper, name, spy):
        _require("%s: the reader does not use %s" % (label, name), read() != before)


@gate("V060S1.T-PROJ.content_document_projects_to_the_original")
def _tproj_document():
    helper = _helper()
    with _registered():
        for name, panel in PANELS:
            original = annotated(panel())
            grown = add_content(copy.deepcopy(original))
            got = helper.project_findings(grown, rows=[SENTINEL_ROW])
            _require("%s: not the original bytes" % name, json.dumps(got) == json.dumps(original))
            _require("%s: the input is not changed" % name, grown["schema_version"] == "1.4.0")
            for field in SENTINEL_FIELDS:
                one = copy.deepcopy(original)
                one["findings"][0][field] = copy.deepcopy(SENTINEL_FIELDS[field])
                one["schema_version"] = "1.4.0"
                _require("%s: %s alone is removed" % (name, field),
                         json.dumps(helper.project_findings(one, rows=[])) == json.dumps(original))
            moved = copy.deepcopy(grown)
            moved["findings"][0]["position"] += 1
            _require("%s: a changed finding value is caught" % name,
                     helper.project_findings(moved, rows=[SENTINEL_ROW]) != original)
            kept = helper.project_findings(grown, rows=[])
            _require("%s: only the rows of the list are removed" % name,
                     kept["provenance"]["annotation_snapshots"][-1] == SENTINEL_ROW)


@gate("V060S1.T-PROJ.document_without_content_is_returned_unchanged")
def _tproj_no_content():
    helper = _helper()
    with _registered():
        documents = [annotated(panel()) for _name, panel in PANELS]
    with open(os.path.join(ROOT, "data", "panel.sample.json"), encoding="utf-8") as fh:
        legacy = _mod("annotate").build_findings(os.path.join(ROOT, "fixtures", "raw.sample.txt"), json.load(fh))
    # v0.6.0 S5 (RD-81, correction F4): the stamp of this release is mapped before the return (its own gate
    # V060RV.projection_puts_back_only_the_stamp_of_this_release), so the legacy document states the fixed test stamp
    legacy["provenance"]["pipeline_version"] = "0.0.0"
    documents.append(legacy)
    _require("the legacy document is 1.1.0", legacy["schema_version"] == "1.1.0")
    for doc in documents:
        for version in (doc["schema_version"], "1.4.0", "9.9.9"):
            drifted = dict(doc, schema_version=version)
            want = json.dumps(drifted)
            got = helper.project_findings(drifted, rows=list(drifted["provenance"]["annotation_snapshots"]))
            _require("a document without content is changed (%s)" % version, json.dumps(got) == want)


@gate("V060S1.T-PROJ.point.char9_artifacts")
def _tproj_char9():
    tc = _mod("test_contracts")
    for name, want in tc.CHAR9_DIGESTS.items():
        def read(name=name):
            doc, ir, md = tc.char9_artifacts(name)
            return {"doc": tc._canon_sha(doc), "ir": tc._canon_sha(ir),
                    "md": hashlib.sha256(md.encode("utf-8")).hexdigest()}
        _sentinel_proof("char9_artifacts %s" % name, read, want)
        _spy_proof("char9_artifacts", "project_structure", _spy_structure, read)
        _spy_proof("char9_artifacts", "project_markdown", _spy_markdown(), read)


@gate("V060S1.T-PROJ.point.raw_sex_release_branch")
def _tproj_raw_sex():
    tc = _mod("test_contracts")
    _sentinel_proof("s2c5_raw_sex_artifacts", tc.s2c5_raw_sex_artifacts, tc.S2C5_RAW_SEX_DIGESTS)
    _spy_proof("s2c5_raw_sex_artifacts", "project_structure", _spy_structure, tc.s2c5_raw_sex_artifacts)
    _spy_proof("s2c5_raw_sex_artifacts", "project_markdown", _spy_markdown(), tc.s2c5_raw_sex_artifacts)


@gate("V060S1.T-PROJ.point.s2r7_annotator_digest_gate")
def _tproj_s2r7():
    tc = _mod("test_contracts")
    _sentinel_proof("the s2r7 digest gate", tc._s2r7_char_annotator_outputs_unchanged, True)


@gate("V060S1.T-PROJ.point.r255_nine_hashes")
def _tproj_r255():
    trp = _mod("test_release_panel")
    panel = trp.read_panel()
    for fixture, want in trp.R255_GOLDEN.items():
        def read(fixture=fixture):
            return trp.r255_nine_hashes(fixture, panel)[:2]
        _sentinel_proof("r255_nine_hashes %s" % fixture, read, want)
        _spy_proof("r255_nine_hashes", "project_structure", _spy_structure, read)


@gate("V060S1.T-PROJ.point.r256_build_and_release_cache")
def _tproj_r256():
    trp = _mod("test_release_panel")
    panel = trp.read_panel()

    def cached():
        saved = dict(trp._R256_CACHE)
        trp._R256_CACHE.clear()
        try:
            return {fixture: (trp.r256_digest(doc), trp.r256_digest(md))
                    for fixture, (doc, _ir, md, _errors, _notice) in trp._r256_release_cache().items()}
        finally:
            trp._R256_CACHE.clear()
            trp._R256_CACHE.update(saved)
    _sentinel_proof("_r256_release_cache", cached, trp.R256_RELEASE_PINS)
    fixture = "raw.release.synthetic.txt"
    nine = trp.r256_drop(panel, ("pgx", "prompt", "fast-track"))

    def dropped():
        doc, ir, md, _errors, _notice = trp.r256_build(fixture, nine)
        return doc["schema_version"], trp.r256_digest(doc), trp.r256_digest(ir), trp.r256_digest(md)
    base = dropped()
    _require("the dropped panel gives 1.2.0", base[0] == "1.2.0")
    with _sentinel_annotator() as helper:
        doc, _ir, md, _errors, _notice = trp.r256_build(fixture, nine)
        _require("the direct build is projected", (doc["schema_version"], trp.r256_digest(doc), trp.r256_digest(md))
                 == (base[0], base[1], base[3]))
        with _patched(helper, "project_findings", lambda d, rows=None: d):
            _require("the direct build does not use the helper", dropped()[:2] != base[:2])
    _spy_proof("r256_build", "project_structure", _spy_structure, dropped)
    _spy_proof("r256_build", "project_markdown", _spy_markdown(), dropped)


@gate("V060S1.T-PROJ.point.shipped_panel_direct_build")
def _tproj_merged():
    trp = _mod("test_release_panel")
    name = "R255.the_shipped_build_reads_the_merged_panel"

    def read():
        results = []

        def attempt(gate_name, fn):
            if gate_name == name:
                results.append(fn())
        trp._run_r255_merge(attempt)
        return results
    _sentinel_proof(name, read, [True])


@gate("V060S1.T-PROJ.point.s3_claims")
def _tproj_s3_claims():
    trp = _mod("test_release_panel")
    with tempfile.TemporaryDirectory() as folder:
        MADE_FOLDERS.append(folder)
        raw = os.path.join(folder, "raw.txt")
        panel = trait_panel()
        with open(raw, "w", encoding="utf-8") as fh:
            fh.write(_raw_text(panel, "detected"))
        doc = _mod("annotate").build_findings(raw, panel, {})
    ir = _template(doc)
    _spy_proof("_s3_claims", "project_structure", _spy_structure, lambda: trp._s3_claims(doc, ir))


# ---------------------------------------------------------------------------------------------------------------
# A2: tools/content.py, the calculation and the allele identity (RD-23 to RD-29), shape, scope and entry binding.
# Every expected value is a literal of this file; none is produced by the code under test.
# ---------------------------------------------------------------------------------------------------------------
def _content(*names):
    """tools/content.py with the named attributes; a missing module or name fails on a named assertion."""
    try:
        module = _mod("content")
    except ImportError:
        module = None
    for name in names:
        _require("tools/content.py provides %s" % name, hasattr(module, name))
    return module


def _refused(label, call, item):
    """`call()` raises content.ContentError and the message names `item`."""
    content = _content("ContentError")
    try:
        got = call()
    except content.ContentError as exc:
        _require("%s: the message names %s: %s" % (label, item, exc), str(exc).endswith(": %s" % item))
        return str(exc)
    raise GateError("%s: not refused: %r" % (label, got))


EXOME_GROUPS = {"afr": (10, 1000), "amr": (20, 2000), "asj": (1, 200), "eas": (0, 600), "fin": (5, 300),
                "nfe": (100, 8000), "sas": (7, 900)}
GENOME_GROUPS = {"afr": (5, 800), "amr": (3, 100), "asj": (2, 300), "eas": (0, 400), "fin": (1, 199),
                 "nfe": (50, 3000)}
CAPTURE = {"dataset": "gnomad_r2_1", "manifest_sha256": "a" * 64,
           "disjoint_samples": {"path": "statement.txt", "sha256": "b" * 64}}
# The complete field of the two records above: exome plus genome, `sas` from the exome alone; `fin` holds 499 copies
# and is not counted, `asj` holds exactly 500 and is, `eas` is counted with a count of zero.
FIELD_GROUPS = [{"group": "afr", "count": 15, "total": 1800}, {"group": "amr", "count": 23, "total": 2100},
                {"group": "asj", "count": 3, "total": 500}, {"group": "eas", "count": 0, "total": 1000},
                {"group": "fin", "count": 6, "total": 499}, {"group": "nfe", "count": 150, "total": 11000},
                {"group": "sas", "count": 7, "total": 900}]
VARIANT = "1-9000002-G-T"
FIELD = {"dataset": "gnomad_r2_1", "variant_id": VARIANT, "effect_allele": "T", "groups": FIELD_GROUPS,
         "groups_counted": 6, "low": "less than 0.1%", "high": "1.4%"}


def _side(groups, ac, an, af):
    return {"found": True, "filters": [], "ac": ac, "an": an, "af": af,
            "groups": {code: {"ac": a, "an": n} for code, (a, n) in groups.items()}}


def frequency_record(**changes):
    record = {"variant_id": VARIANT, "historical_dataset": "genome",
              "exome": _side(EXOME_GROUPS, 150, 13100, "0.01145"),
              "genome": _side(GENOME_GROUPS, 61, 4800, "0.25")}
    record.update(changes)
    return record


def _changed(record, *path_and_value):
    """A copy of `record` with the value at the path set, or removed when the value is `REMOVE`."""
    out = copy.deepcopy(record)
    *path, value = path_and_value
    node = out
    for step in path[:-1]:
        node = node[step]
    if value is REMOVE:
        del node[path[-1]]
    else:
        node[path[-1]] = value
    return out


REMOVE = object()
ROUNDING = (
    (0, 500, "less than 0.1%"), (1, 1001, "less than 0.1%"), (1, 1000, "0.1%"), (994, 10000, "9.9%"),
    (995, 10000, "10%"), (996, 10000, "10%"), (1004, 10000, "10%"), (199, 2000, "10%"), (21, 200, "11%"),
    (989, 1000, "99%"), (990, 1000, "99%"), (991, 1000, "more than 99%"), (1, 2000, "less than 0.1%"),
    (500, 500, "more than 99%"), (1, 2, "50%"), (3, 200, "1.5%"), (5, 10000, "less than 0.1%"), (15, 10000, "0.2%"))


@gate("V060S1.T-ROUND.printed_values")
def _tround():
    content = _content("printed_share")
    for count, total, want in ROUNDING:
        got = content.printed_share(count, total)
        _require("%d/%d printed %r, want %r" % (count, total, got, want), got == want)


def _expected_share(count):
    """The printed share of count/2000, written apart from the code under test (tenths of a percent, ties up)."""
    if count < 2:
        return "less than 0.1%"
    if count > 1980:
        return "more than 99%"
    tenths = (count + 1) // 2
    if tenths < 100:
        return "%d.%d%%" % divmod(tenths, 10)
    return "%d%%" % ((count + 10) // 20)


@gate("V060S1.T-ROUND.every_count_of_two_thousand")
def _tround_all():
    content = _content("printed_share")
    allowed = re.compile(r"less than 0\.1%|0\.[1-9]%|[1-9]\.[0-9]%|[1-9][0-9]%|more than 99%")
    for count in range(2001):
        got = content.printed_share(count, 2000)
        _require("%d/2000: %r" % (count, got), allowed.fullmatch(got) is not None and got == _expected_share(count))


@gate("V060S1.T-ROUND.no_total_and_count_above_total_stop")
def _tround_stop():
    content = _content("printed_share", "ContentError")
    for count, total in ((0, 0), (2, 1), (-1, 5), (True, 5), (1, 5.0)):
        _refused("%r/%r" % (count, total), lambda: content.printed_share(count, total), "share")


def _field(record=None, capture=CAPTURE, effect="T"):
    return _content("frequency_field").frequency_field(record or frequency_record(), effect, capture)


@gate("V060S1.T-FREQ.complete_case_with_literal_sums")
def _tfreq_complete():
    content = _content("frequency_field", "GROUPS", "FLOOR", "counted_groups")
    _require("seven groups in order", content.GROUPS == ("afr", "amr", "asj", "eas", "fin", "nfe", "sas"))
    _require("the floor is 500", content.FLOOR == 500)
    got = _field()
    _require("the field: %r" % got, got == FIELD)
    _require("six groups counted", [g["group"] for g in content.counted_groups(got["groups"])]
             == ["afr", "amr", "asj", "eas", "nfe", "sas"])


def _two_groups(first, second):
    """Records whose only data are the exome totals of afr and amr."""
    empty = {code: (0, 0) for code in EXOME_GROUPS}
    exome = dict(empty, afr=(1, first), amr=(2, second))
    return frequency_record(exome=_side(exome, 3, first + second, "0.1"),
                            genome=_side({code: (0, 0) for code in GENOME_GROUPS}, 0, 0, "0.25"))


@gate("V060S1.T-FREQ.floor_is_inclusive_at_500")
def _tfreq_floor():
    _require("499 and 500: one counted group gives no field", _field(_two_groups(500, 499)) is None)
    _require("499 and 499 give no field", _field(_two_groups(499, 499)) is None)
    got = _field(_two_groups(500, 500))
    _require("500 and 500 give a field: %r" % got, got is not None and got["groups_counted"] == 2)


@gate("V060S1.T-FREQ.groups_without_data_small_groups_and_zero_counts")
def _tfreq_rd24():
    got = _field(_two_groups(500, 500))
    by = {g["group"]: g for g in got["groups"]}
    _require("a group without data is 0 of 0 and not counted", by["eas"] == {"group": "eas", "count": 0, "total": 0}
             and got["groups_counted"] == 2 and got["low"] == "0.2%" and got["high"] == "0.4%")
    by = {g["group"]: g for g in _field()["groups"]}
    _require("a small group keeps its numbers", by["fin"] == {"group": "fin", "count": 6, "total": 499})
    _require("a counted group with count 0 counts", by["eas"]["count"] == 0 and _field()["low"] == "less than 0.1%")


@gate("V060S1.T-FREQ.condition_1_both_datasets_hold_the_variant")
def _tfreq_c1():
    for dataset in ("exome", "genome"):
        _require("%s not found gives no field" % dataset,
                 _field(frequency_record(**{dataset: {"found": False}})) is None)


@gate("V060S1.T-FREQ.condition_2_no_filter_flag")
def _tfreq_c2():
    for dataset in ("exome", "genome"):
        _require("a filtered %s record gives no field" % dataset,
                 _field(_changed(frequency_record(), dataset, "filters", ["RF"])) is None)


@gate("V060S1.T-FREQ.condition_3_group_sets_and_counts")
def _tfreq_c3():
    base = frequency_record()
    one = {"ac": 1, "an": 600}
    cases = {"sas in the genome record": _changed(base, "genome", "groups", "sas", one),
             "a group missing in the exome record": _changed(base, "exome", "groups", "asj", REMOVE),
             "a group missing in the genome record": _changed(base, "genome", "groups", "asj", REMOVE),
             "a count above its total": _changed(base, "exome", "groups", "eas", {"ac": 601, "an": 600})}
    for label, record in cases.items():
        _require("%s gives no field" % label, _field(record) is None)


@gate("V060S1.T-FREQ.condition_4_group_sums_within_the_overall_numbers")
def _tfreq_c4():
    for dataset, ac, an in (("exome", 143, 13000), ("genome", 61, 4799)):
        base = frequency_record()
        exact = _changed(_changed(base, dataset, "ac", ac), dataset, "an", an)
        _require("%s: sums equal to the overall numbers are accepted" % dataset, _field(exact) == FIELD)
        _require("%s: an allele sum above the overall count" % dataset,
                 _field(_changed(exact, dataset, "ac", ac - 1)) is None)
        _require("%s: a total sum above the overall total" % dataset,
                 _field(_changed(exact, dataset, "an", an - 1)) is None)


@gate("V060S1.T-FREQ.condition_5_capture_statement")
def _tfreq_c5():
    _require("with the statement there is a field", _field(capture=CAPTURE) == FIELD)
    for label, capture in (("no capture", None), ("no statement", dict(CAPTURE, disjoint_samples=None))):
        _require("%s gives no field" % label, _field(capture=capture) is None)


def _malformed_records():
    base = frequency_record()
    return {
        "not an object": [1], "an unknown key": dict(base, extra=1), "no variant id": _changed(base, "variant_id", REMOVE),
        "a variant id of another form": dict(base, variant_id="1:9000002:G:T"),
        "an unknown dataset name": dict(base, historical_dataset="both"),
        "a negative overall count": _changed(base, "exome", "ac", -1),
        "a boolean as a number": _changed(base, "exome", "groups", "afr", "ac", True),
        "a float as a number": _changed(base, "genome", "an", 4800.0),
        "an unknown group code": _changed(base, "exome", "groups", "oth", {"ac": 1, "an": 600}),
        "an unknown key of a group": _changed(base, "exome", "groups", "afr", "hom", 1),
        "a number as af": _changed(base, "genome", "af", 0.25),
        "a text that is no decimal": _changed(base, "genome", "af", "0,25"),
        "found is not a boolean": _changed(base, "genome", "found", 1),
        "a not-found record with numbers": dict(base, genome={"found": False, "ac": 1}),
        "a filter that is no text": _changed(base, "genome", "filters", [1]),
        "no groups": _changed(base, "genome", "groups", REMOVE),
    }


@gate("V060S1.T-FREQ.a_malformed_record_stops")
def _tfreq_malformed():
    content = _content("record_problems", "frequency_field")
    _require("the complete record has no problem", content.record_problems(frequency_record()) == [])
    for label, record in _malformed_records().items():
        _require("%s is a problem" % label, content.record_problems(record) != [])
        _refused(label, lambda: _field(record), "record")


@gate("V060S1.T-FREQ.precedence_malformed_before_incomplete")
def _tfreq_precedence_shape():
    record = _changed(frequency_record(genome={"found": False}), "exome", "ac", -1)
    _refused("malformed and incomplete", lambda: _field(record, capture=None), "record")


def _locus(position=9000002, ref="G", alt="T", chromosome="1", strand="forward"):
    return {"chromosome": chromosome, "position": position, "reference_allele": ref, "alternate_allele": alt,
            "strand": strand}


def _record(**changes):
    record = {"key": {"rsid": "rs9000002", "effect_allele": "T", "result_type": "trait",
                      "label": "Example measure levels"},
              "locus": _locus(), "frequency_record": frequency_record()}
    record.update(changes)
    return record


def _built_entry(**changes):
    entry = _entry("rs9000002", "TESTG2", "Example measure levels", "trait", "trait", "T")
    entry.update(changes)
    return entry


ROW = {"af": 0.25, "af_text": "0.25", "variant": VARIANT, "dataset": "genome"}


@gate("V060S1.T-FREQ.historical_evidence_is_checked_exactly")
def _tfreq_cross_check():
    content = _content("cross_check")
    _require("the matching row is accepted", content.cross_check(_record(), dict(ROW), 0.25) is True)
    _require("other digits of one decimal are equal",
             content.cross_check(_record(), dict(ROW, af_text="2.5e-1"), 0.25) is True)
    cases = (("no row", None, 0.25, "gnomad-row"),
             ("a wrong alternate", dict(ROW, variant="1-9000002-G-C"), 0.25, "alternate"),
             ("the wrong dataset", dict(ROW, dataset="exome"), 0.25, "dataset"),
             ("no dataset", dict(ROW, dataset=None), 0.25, "dataset"),
             ("a changed value", dict(ROW, af=0.3, af_text="0.3"), 0.3, "frequency"),
             ("a text that differs but is the same binary number",
              dict(ROW, af_text="0.25000000000000000000001"), 0.25, "frequency"),
             ("a panel value that is not the row's", dict(ROW), 0.26, "frequency"))
    for label, row, built, item in cases:
        _refused(label, lambda: content.cross_check(_record(), row, built), item)


@gate("V060S1.T-FREQ.precedence_missing_historical_record_stops_before_no_field")
def _tfreq_precedence_history():
    content = _content("cross_check")
    record = _record(frequency_record=frequency_record(genome={"found": False}))
    _require("frequency_field alone gives no field", _field(record["frequency_record"]) is None)
    _refused("missing historical evidence", lambda: content.cross_check(record, dict(ROW), 0.25), "historical-record")


@gate("V060S1.T-FREQ.precedence_contradiction_stops_before_no_field")
def _tfreq_precedence_contradiction():
    content = _content("check_entry")
    record = _record(frequency_record=frequency_record(exome={"found": False}))
    _require("the matching entry gets no field", content.check_entry(_built_entry(), record, CAPTURE) == {})
    cases = (("an excluded result type", {"result_type": "discussion_prompt"}, "scope"),
             ("a reference effect allele", {"reference_allele": "T"}, "scope"),
             ("a chromosome outside 1 to 22", {"chromosome": "X"}, "scope"),
             ("a resolved strand", {"strand": "resolved"}, "scope"))
    for label, change, item in cases:
        entry = _built_entry(**change)
        here = dict(record, key=dict(record["key"], result_type=entry["result_type"]),
                    locus=_locus(ref=entry["reference_allele"], chromosome=entry["chromosome"],
                                 strand=entry["strand"]))
        _refused(label, lambda: content.check_entry(entry, here, CAPTURE), item)
    other = dict(record, frequency_record=dict(record["frequency_record"], variant_id="1-9000002-G-C"))
    _refused("a failed identity", lambda: content.check_entry(_built_entry(), other, CAPTURE), "allele")


DELETION_ID = "7-117199644-ATCT-A"


def _deletion_locus(position=117199645, ref="TCTT", alt="T", chromosome="7"):
    return _locus(position, ref, alt, chromosome)


@gate("V060S1.T-ALLELE.one_letter_identity")
def _tallele_snp():
    content = _content("same_allele")
    _require("the matching variant", content.same_allele(VARIANT, _locus(), "T") is True)
    cases = (("another chromosome", "2-9000002-G-T", _locus(), "T"),
             ("another position", "1-9000003-G-T", _locus(), "T"),
             ("another reference", "1-9000002-C-T", _locus(), "T"),
             ("a wrong alternate", "1-9000002-G-C", _locus(), "T"),
             ("an alternate that is not the effect allele", VARIANT, _locus(), "A"),
             ("a complement letter", VARIANT, _locus(), "A"),
             ("a reference effect allele", VARIANT, _locus(), "G"),
             ("an A/T pair", "1-9000002-A-T", _locus(ref="A"), "T"),
             ("a C/G pair", "1-9000002-C-G", _locus(ref="C", alt="G"), "G"),
             ("an insertion", "1-9000002-G-GT", _locus(alt="GT"), "I"),
             ("a text that is no variant id", "rs9000002", _locus(), "T"))
    for label, variant, locus, effect in cases:
        _require("%s is refused" % label, content.same_allele(variant, locus, effect) is False)


@gate("V060S1.T-ALLELE.deletion_identity")
def _tallele_deletion():
    content = _content("same_allele")
    _require("the worked case", content.same_allele(DELETION_ID, _deletion_locus(), "D") is True)
    _require("the same writing", content.same_allele("7-117199645-TCTT-T", _deletion_locus(), "D") is True)
    _require("a suffix form of one deletion",
             content.same_allele("1-100-GA-A", _locus(100, "GA", "A"), "D") is True)
    cases = (("another chromosome", "8-117199644-ATCT-A", _deletion_locus()),
             ("a substitution with a deletion", "7-117199644-ATCT-G", _deletion_locus()),
             ("a substitution with a deletion on both sides", "1-100-AT-G", _locus(100, "AT", "G")),
             ("a deletion of other letters", "1-100-AT-A", _locus(100, "AG", "A")),
             ("another length", "7-117199644-ATCTT-A", _deletion_locus()),
             ("an insertion", "7-117199644-A-ATCT", _deletion_locus()),
             ("an insertion on both sides", "1-100-A-AT", _locus(100, "A", "AT")),
             ("stretches that do not touch", "7-117199700-ATCT-A", _deletion_locus()))
    for label, variant, locus in cases:
        _require("%s is refused" % label, content.same_allele(variant, locus, "D") is False)


def shape_table():
    """(accept, reject) cases of one field value each: the one table that `check_shape` and the findings schema are
    both asked."""
    direction = {"value": "higher", "source_ids": ["pmid:990000001", "gwas:GCST000001"]}
    explanation = {"text_id": "example-text", "source_ids": ["genereviews:NBK000001", "medgen:C000001"]}
    accept = (("direction", direction), ("direction", dict(direction, value="lower")),
              ("explanation", explanation),
              ("explanation", dict(explanation, source_ids=["guideline:example-guide", "cpic:testg1-exampledrug",
                                                            "pharmgkb:PA1"])),
              ("frequency", FIELD))
    reject = [("direction", "higher"), ("direction", dict(direction, value="raises")),
              ("direction", dict(direction, size=1)), ("direction", {"value": "higher"}),
              ("direction", dict(direction, source_ids=[])),
              ("direction", dict(direction, source_ids=["pmid:1", "pmid:1"])),
              ("direction", dict(direction, source_ids="pmid:1")),
              ("explanation", dict(explanation, text_id="ab")),
              ("explanation", dict(explanation, text_id="Example-text")),
              ("explanation", dict(explanation, text_id="example-text\n")),
              ("explanation", dict(explanation, text="x")),
              ("explanation", dict(explanation, source_ids=["omim:1"])),
              ("explanation", dict(explanation, source_ids=["gwas:GCSTx"])),
              ("explanation", dict(explanation, source_ids=["pmid:1\n"])),
              ("frequency", dict(FIELD, overall=1)), ("frequency", _changed(FIELD, "low", REMOVE)),
              ("frequency", dict(FIELD, dataset="gnomad_r4")), ("frequency", dict(FIELD, variant_id=1)),
              ("frequency", dict(FIELD, effect_allele="N")), ("frequency", dict(FIELD, low="0%")),
              ("frequency", dict(FIELD, high="100%")), ("frequency", dict(FIELD, high="10.0%")),
              ("frequency", dict(FIELD, groups_counted=1)), ("frequency", dict(FIELD, groups_counted=8)),
              ("frequency", dict(FIELD, groups_counted=True)),
              ("frequency", dict(FIELD, groups=FIELD_GROUPS[:6])),
              ("frequency", dict(FIELD, groups=list(reversed(FIELD_GROUPS)))),
              ("frequency", _changed(FIELD, "groups", 0, "hom", 1)),
              ("frequency", _changed(FIELD, "groups", 0, "count", -1)),
              ("frequency", _changed(FIELD, "groups", 0, "total", True)),
              ("another", direction)]
    # A whole number written with a fraction part is an integer of JSON Schema, so both accept it; rule R13 still
    # refuses it in a finding, where the field must equal the approved one as written.
    accept += (("frequency", _changed(FIELD, "groups", 0, "total", 1800.0)),
               ("frequency", dict(FIELD, groups_counted=6.0)))
    reject += [("frequency", _changed(FIELD, "groups", 0, "total", 1800.5)),
               ("frequency", _changed(FIELD, "groups", 0, "count", "15")),
               ("frequency", _changed(FIELD, "groups", 0, "count", -1.0)),
               ("frequency", dict(FIELD, groups_counted=6.5)),
               ("frequency", dict(FIELD, groups=FIELD_GROUPS + [FIELD_GROUPS[0]]))]
    return accept, reject


@gate("V060S1.T-SHAPE.closed_keys_and_types")
def _tshape():
    content = _content("check_shape")
    accept, reject = shape_table()
    for name, value in accept:
        _require("%s accepted: %r" % (name, value), content.check_shape(name, value) is True)
    for name, value in reject:
        _require("%s refused: %r" % (name, value), content.check_shape(name, value) is False)


def _finding(**changes):
    finding = {"finding_id": "f_000000000001", "rsid": "rs9000002", "result_type": "trait", "chromosome": "1",
               "position": 9000002, "gene": "TESTG2", "condition": "Example measure levels", "effect_allele": "T",
               "call": {"state": "called", "strand": "forward"}}
    finding.update(changes)
    return finding


@gate("V060S1.T-SHAPE.scope_of_each_field")
def _tscope():
    content = _content("check_scope")
    ok = content.check_scope
    for kind in ("trait", "carrier_status", "risk_association", "discussion_prompt", "pgx_gene"):
        _require("direction on %s" % kind, ok("direction", _finding(result_type=kind)) is (kind == "trait"))
        _require("frequency on %s" % kind, ok("frequency", _finding(result_type=kind))
                 is (kind in ("trait", "carrier_status", "risk_association")))
    for label, want in (("levels", True), ("Example levels", True), ("Example level", False),
                        ("Example levels marker", False), ("Exampleslevels", False), ("levels\n", False)):
        _require("direction on the label %r" % label, ok("direction", _finding(condition=label)) is want)
    _require("explanation on a finding without result type",
             ok("explanation", _changed(_finding(), "result_type", REMOVE)) is False)
    for kind in ("trait", "carrier_status", "risk_association", "discussion_prompt"):
        _require("explanation on %s" % kind, ok("explanation", _finding(result_type=kind)) is True)
    _require("explanation on a gene result", ok("explanation", _finding(result_type="pgx_gene", rsid=None)) is True)
    _require("explanation on a marker of a gene result", ok("explanation", _built_entry(result_type="pgx_gene")) is False)
    for label, change in (("no rsid", {"rsid": None}), ("chromosome X", {"chromosome": "X"}),
                          ("chromosome 23", {"chromosome": "23"}), ("no effect allele", {"effect_allele": None}),
                          ("reference effect allele", {"effect_allele_is_reference": True})):
        _require("frequency with %s" % label, ok("frequency", _finding(**change)) is False)
    _require("frequency on chromosome 22", ok("frequency", _finding(chromosome="22")) is True)
    for state in ("called", "no_call", "uninterpretable"):
        for strand, want in (("forward", True), ("resolved", False), ("ambiguous", False), (None, False)):
            call = {"state": state} if strand is None else {"state": state, "strand": strand}
            _require("frequency, %s call with strand %r" % (state, strand),
                     ok("frequency", _finding(call=call)) is want)
    for strand, want in (("forward", True), ("resolved", False), ("ambiguous", False), (None, True)):
        call = {"state": "not_applicable"} if strand is None else {"state": "not_applicable", "strand": strand}
        _require("frequency, no call to read, strand %r" % strand, ok("frequency", _finding(call=call)) is want)
    _require("frequency on a panel entry", ok("frequency", _built_entry()) is True)
    _require("frequency on an entry without a strand",
             ok("frequency", _changed(_built_entry(), "strand", REMOVE)) is False)
    _require("an unknown field", ok("another", _finding()) is False)


@gate("V060S1.T-SHAPE.entry_binding_to_its_record")
def _tentry():
    content = _content("check_entry")
    record = _record(direction={"value": "higher", "source_ids": ["pmid:990000001"]})
    want = {"direction": record["direction"], "frequency": FIELD}
    got = content.check_entry(_built_entry(), record, CAPTURE)
    _require("the approved fields: %r" % got, got == want)
    carrying = _built_entry(**copy.deepcopy(want))
    _require("an entry that already carries them", content.check_entry(carrying, record, CAPTURE) == want)
    for key, value in (("rsid", "rs9000008"), ("effect_allele", "A"), ("result_type", "carrier_status"),
                       ("condition", "Example other levels")):
        _refused("another %s" % key, lambda: content.check_entry(_built_entry(**{key: value}), record, CAPTURE), "key")
    for key, value in (("chromosome", "2"), ("position", 9000003), ("reference_allele", "C"),
                       ("alternate_allele", "A"), ("strand", "ambiguous")):
        _refused("a changed %s" % key,
                 lambda: content.check_entry(_built_entry(**{key: value}), record, CAPTURE), "locus")
    moved = dict(carrying, direction={"value": "lower", "source_ids": ["pmid:990000001"]})
    _refused("a flipped direction", lambda: content.check_entry(moved, record, CAPTURE), "direction")
    extra = dict(carrying, explanation={"text_id": "example-text", "source_ids": ["pmid:990000001"]})
    _refused("a field the record does not have", lambda: content.check_entry(extra, record, CAPTURE), "explanation")
    shaped = dict(record, direction={"value": "raises", "source_ids": ["pmid:990000001"]})
    _refused("a record value of another shape", lambda: content.check_entry(_built_entry(), shaped, CAPTURE),
             "direction")
    unscoped = dict(record, key=dict(record["key"], label="Example measure"))
    _refused("direction on a label without the word",
             lambda: content.check_entry(_built_entry(condition="Example measure"), unscoped, CAPTURE), "direction")


# ---------------------------------------------------------------------------------------------------------------
# A3: the checks of explanation texts (RD-33 to RD-39) and the empty registry. All texts here are invented.
# ---------------------------------------------------------------------------------------------------------------
RD_BLOCK_SHA256 = "d059743e22d4e5151c2f8039db97cb150901b7d9fd5d349140baddbf00e88bed"
CLEAN = "<label> is a state of the body."


def _problems(text):
    return _content("text_problems").text_problems(text)


def _has(text, problem):
    got = _problems(text)
    _require("%r: %s is not reported: %r" % (text, problem, got), problem in got)


@gate("V060S1.T-TEXT.form")
def _ttext_form():
    _require("a clean text: %r" % _problems(CLEAN), _problems(CLEAN) == [])
    for second in ("It", "Its", "The", "This", "These"):
        text = "<gene> is a gene. %s product works in the liver." % second
        _require("two sentences starting %s: %r" % (second, _problems(text)), _problems(text) == [])
    edge = "<label> " + "a" * 238 + "."
    _require("240 characters without the slot: %r" % _problems(edge), _problems(edge) == [])
    _has("<label> " + "a" * 239 + ".", "length")
    for text, problem in (("Seek medical help.", "slot"), ("Have a clinician review this.", "slot"),
                          ("<label> is a state. Seek medical help.", "second-sentence"),
                          ("<label> is a state. Have a clinician review this.", "second-sentence"),
                          ("The <label> is a state.", "slot"), ("<label> is <label>.", "slot"),
                          ("<label> is like <gene>.", "slot"), ("<name> is a state.", "slot"),
                          ("<label> is a st%ste." % chr(228), "ascii"), ("<label> is a\nstate.", "ascii"),
                          ("<label> is a\tstate.", "ascii"), ("<label> is state 5.", "digits"),
                          ("<label> is at www.example of the body.", "link"),
                          ("<label> is at https://example of the body.", "link"),
                          ("<label> is a state [c_a].", "markup"), ("<label> is a **state**.", "markup"),
                          ("<label> is a _state_.", "markup"), ("<label> is a `state`.", "markup"),
                          ("<label> is a <b>state</b>.", "markup"), ("<label> is a state &amp; more.", "markup"),
                          ("<label> # is a state.", "markup"), ("<label> is a state | more.", "markup"),
                          ("<label> is a state", "period"), ("<label> is a state!", "period"),
                          ("<label> is a state. It is one. It is two.", "sentences"),
                          ("<label> is a state? A state.", "second-sentence")):
        _has(text, problem)
    _require("the named sentences are refused", all(_problems(text) for text in
                                                     ("Seek medical help.", "Have a clinician review this.")))


@gate("V060S1.T-TEXT.a_sentence_end_that_no_space_follows")
def _ttext_sentence_ends():
    _require("the two-sentence twin", _problems("<label> is a measure. It is a reading.") == [])
    for text, problem in (
            ("<label> is a measure.It is a reading.It is a value.", "sentences"),
            ("<label> is a measure.A reading follows.", "second-sentence"),
            ("<label> is a measure of the blood.those are kept low.", "second-sentence"),
            ('<label> is a "measure." Those are kept low. It is one.', "sentences"),
            ("<label> is a measure (of blood.) Those vary. It is one.", "sentences"),
            ("<label> is a measure of the blood.(It is low.) It is one.", "sentences")):
        _has(text, problem)


@gate("V060S1.T-TEXT.a_period_inside_a_dotted_abbreviation_ends_no_sentence")
def _ttext_abbreviations():
    for text in ("<label> is a measure used in the U.S. today.",
                 "<label> is a measure used in the U.S.",
                 "<label> is a U.S.-based measure of the blood.",
                 "<label> is a measure (in the U.S.) of the blood.",
                 "<label> is a measure in the U.S., and abroad.",
                 "<label> is one of the U.S.'s measures.",
                 "<label> is a measure of the blood, e.g. of its plasma.",
                 "<label> is a measure in the U.S.A. and abroad.",
                 "<label> is a measure the U.S. records. It is a reading.",
                 "<label> is a measure used in the U.S. It is a reading.",
                 "<label> is a measure used in the U.S.A. Its value varies."):
        _require("%r is accepted: %r" % (text, _problems(text)), _problems(text) == [])
    # A capital letter, or a letter with no space, after the abbreviation begins a sentence: the earlier refusals stay.
    for text, problem in (
            ("<label> is kept in the U.S.those are low.", "second-sentence"),
            ("<label> is kept in the U.S.A reading follows.", "second-sentence"),
            ("<label> is kept in the U.S. Those are low.", "second-sentence"),
            ('<label> is a measure "in the U.S." Those are kept low.', "second-sentence"),
            ("<label> is a measure in the U.S.(It is low.)", "second-sentence"),
            ("<label> is a measure in the U.S. Food data hold it.", "second-sentence"),
            ("<label> is a measure in the U.S. It is one. It is two.", "sentences"),
            ("<label> is a measure (in the U.S.) Those vary. It is one.", "sentences"),
            ("<label> is a measure.U.S. data hold it. It is one.", "sentences")):
        _has(text, problem)


DPF_EXAMPLES = (
    "a diagnosis.", "what you have.", "a disorder.", "about a tablet.", "a reason to stop.", "a way to lower it.",
    "when to start taking it.", "something one must know.", "an appointment.", "about your blood level.",
    "a side effect.", "a slow metaboli.", "normal.", "always there.", "about vitamin use.", "a cure.",
    "of diagnostic grade.", "in 2 parts.", "when to never begin.")


@gate("V060S1.T-TEXT.one_rejected_example_per_existing_list")
def _ttext_lists():
    drug = sorted(_mod("prompts").DRUGS)[0]
    for text, problem in (("<label> is a proven state.", "STRONG_WORDS"),
                          ("<label> is where you should rest.", "PRESCRIPTIVE"),
                          ("<label> is found by sequencing.", "GLOBAL_BANS"),
                          ("<label> is a variant found in the blood.", "NOT_DETECTED_PAT"),
                          ("<label> is when the body has a variant.", "CARRIES_PAT"),
                          ("<label> is when an enzyme is absent.", "UNMEASURED_PAT"),
                          ("<label> is a state that will cause trouble.", "ABSOLUTE_PAT"),
                          ("<gene> is a gene of the Intermediate Metabolizer.", "phenotype-term"),
                          ("<gene> is a gene with *2 forms.", "star-allele"),
                          ("<gene> is a gene that handles %s." % drug.capitalize(), "medicine")):
        _has(text, problem)
    _require("nineteen discussion-prompt examples", len(DPF_EXAMPLES) == 19)
    for number, rest in enumerate(DPF_EXAMPLES, 1):
        _has("<label> is " + rest, "DPF-N-%02d" % number)


# (pattern, rejected example, allowed near-miss): the table of RD-37.
RDX_TABLE = (
    ("RDX-01", "This affects your blood.", "This affects the blood."),
    ("RDX-02", "It raises the chance of clots.", "It is a tendency to form clots."),
    ("RDX-03", "It is a serious condition.", "It is an inherited condition."),
    ("RDX-04", "It comes from a faulty gene.", "It is a gene for a liver enzyme."),
    ("RDX-05", "Its prevalence varies.", "Its amount varies."),
    ("RDX-05", "It occurs frequently.", "It occurs in the liver."),
    ("RDX-06", "It is seen in European groups.", "It is seen in the blood."),
    ("RDX-07", "One copy makes a carrier.", "The body makes the protein in the liver."),
    ("RDX-08", "See www.example.org.", "The source is listed below."),
    ("RDX-09", "The next step is medical help.", "The enzyme is made in the liver."),
)


@gate("V060S1.T-TEXT.new_patterns_reject_their_examples_only")
def _ttext_patterns():
    content = _content("RD_FORBIDDEN_PATTERNS", "text_problems")
    patterns = {pid: re.compile(rx, re.IGNORECASE) for pid, _category, rx in content.RD_FORBIDDEN_PATTERNS}
    for pid, bad, good in RDX_TABLE:
        _require("%s matches %r" % (pid, bad), patterns[pid].search(bad) is not None)
        _require("%s does not match %r" % (pid, good), patterns[pid].search(good) is None)
        _has("<label> is a state. " + bad, pid)
        _require("%s is not reported for %r" % (pid, good), pid not in _problems("<label> is a state. " + good))
    for word in ("prevalent", "frequent", "commonly", "rarely"):
        _has("<label> is a %s state." % word, "RDX-05")


@gate("V060S1.T-TEXT.whole_text_without_its_slot_is_scanned")
def _ttext_slot():
    _has("<label> risk is a state.", "RDX-02")
    _has("<gene> carriers are a group.", "RDX-07")
    _has("<label> is the Example risk marker.", "RDX-02")
    _require("the slot itself is not scanned", _problems("<gene> is a gene for a liver enzyme.") == [])


@gate("V060S1.T-TEXT.no_per_copy_claim")
def _ttext_per_copy():
    content = _content("PER_COPY_RE", "text_problems")
    for phrase in ("each copy", "Per copy", "every copy", "additional copies", "extra copy", "second copy"):
        _require("the pattern finds %r" % phrase, content.PER_COPY_RE.search(phrase) is not None)
        _has("<label> is a state where %s matters." % phrase, "per-copy")
    _require("another phrase", content.PER_COPY_RE.search("one copy") is None)


@gate("V060S1.T-TEXT.shape_examples_of_the_contract")
def _ttext_examples():
    contract = _read("docs/report-content.md")
    block = contract.split("**RD-39 ", 1)[1].split("```text\n", 1)[1].split("```", 1)[0]
    examples = block.strip().split("\n")
    _require("three examples", len(examples) == 3)
    for text in examples:
        _require("%r: %r" % (text, _problems(text)), _problems(text) == [])


@gate("V060S1.T-TEXT.pattern_block_equals_the_contract_and_its_hash")
def _ttext_block():
    content = _content("RD_FORBIDDEN_PATTERNS")
    built = "```text\n" + "".join("%s %s %s\n" % row for row in content.RD_FORBIDDEN_PATTERNS) + "```\n"
    block = _read("docs/report-content.md").split("<!-- rd-forbidden-patterns:begin -->\n", 1)[1]
    block = block.split("<!-- rd-forbidden-patterns:end -->", 1)[0]
    _require("the constant differs from the block", built == block)
    _require("the block changed", _sha(block) == RD_BLOCK_SHA256)


@gate("V060S1.T-TEXT.frequency_frames_have_no_overall_slot")
def _ttext_frames():
    contract = _read("docs/report-content.md")
    frames = []
    for clause in ("RD-20", "RD-21"):
        block = contract.split("**%s " % clause, 1)[1].split("```text\n", 1)[1].split("```", 1)[0]
        frames += block.strip().split("\n")
    slots = {s.replace(" in words", "") for frame in frames for s in re.findall(r"<([^>]+)>", frame)}
    _require("three frames", len(frames) == 3)
    _require("the slots: %r" % sorted(slots), bool(slots) and slots <= {
        "effect_allele", "frequency.low", "frequency.high", "frequency.groups_counted"})


@contextlib.contextmanager
def _texts(rows):
    """The given registry rows in the text registry for one block; the registry is restored afterwards."""
    content = _content("TEXTS")
    with _patched(content, "TEXTS", rows):
        yield content


def _text_row(kind, text, *items):
    return {"kind": kind, "text": text, "applies_to": [dict(item) for item in items]}


MARKER_ITEM = {"rsid": "rs9000002", "label": "Example measure levels"}
GENE_ITEM = {"gene": "TESTG1"}


def good_texts():
    return {"example-measure": _text_row("measure", "<label> is a measure of the blood.", MARKER_ITEM),
            "example-gene": _text_row("gene", "<gene> is a gene for a liver enzyme.", GENE_ITEM)}


def _explanation(text_id):
    return {"text_id": text_id, "source_ids": ["pmid:990000001"]}


# owner decision E4: the sha256 of each approved text with its slot
SHIPPED_TEXT_SHA256 = {
    "iron-uptake": "385686f230f047d26aff26d4531eaa4bc6340acc832000f23230c508defb1d83",
    "vein-clot-tendency": "1c892b7d23cb6ec90998b7e0d85c87e2f9e2a54c101386d2a88bba5212e39370",
    "oxalate-stones": "6edc089966ce05ec45ede6e9a1b54438788d01e742b6b7a80a45c364796d6211",
    "ldl-cholesterol": "870b3982cb621844eeb522d07a1d3476a96c429337256cd7cb523d32f63815b8",
    "hormone-precursor-form": "780bb83c269cb6599cecbd090d3f65591e3fb2067f3387c52232285fd526c9bd",
    "lpa-particle": "81590bf4809f6314ba7c009db101f4a1c45bca0df9dd7d223e503b90e4ca8c2c",
    "aat-protein": "e355df0f5252ec4fdd71dd8d0b957edf1ef380eb4bff56ce8434f872ad860be3",
    "cf-organs": "d28a54bca252c2a91749ae4e38a5574a915ad65dbc8c48e9fa1328fe5f468bf1",
    "gene-enzyme-medicines": "5fb377d52e9edd634dcd9137f6ac2585536d92d400d32ea4b0832d0a74cb441c",
    "gene-transport-medicines": "84840d798ae9dde09360f0d76dea81bb54d9753b55510728ed3302eede872adc",
    "gene-medicine-effect": "7703a9a6b56001d4cfe4da005dfded6e3de645eaa3948435bb5e748042b27d02",
    # pin move v0.7.0 S3: the three approved texts of the new carriers
    "phenylalanine-buildup": "5d82d968876e63fad872e2ce566c16102dcf7b55af77343f46b5a95063c62149",
    "creatine-making": "c062c5e1efa38d275a54fa7f0fb967f2dea94ba8172a74cc1346b573bc4b4317",
    "retina-degeneration": "b9d81e651be63c39513bb93d558173486b6c67246f4db9b4765bd3ea233438a7",
}


@gate("V060S1.T-TEXT.registry_self_test")
def _ttext_registry():
    content = _content("check_registry", "TEXTS")
    _require("the shipped registry holds exactly the fourteen approved ids, each with its sha256",
             {text_id: hashlib.sha256(row["text"].encode("utf-8")).hexdigest()
              for text_id, row in content.TEXTS.items()} == SHIPPED_TEXT_SHA256)
    _require("the shipped registry passes", content.check_registry(content.TEXTS) == [])
    _require("the empty registry passes", content.check_registry({}) == [])
    good = good_texts()
    _require("invented rows pass: %r" % content.check_registry(good), content.check_registry(good) == [])
    measure = good["example-measure"]
    cases = (("text-id", {"Bad id": measure}),
             ("shape", {"example-measure": dict(measure, extra=1)}),
             ("kind", {"example-measure": dict(measure, kind="drug")}),
             ("RDX-02", {"example-measure": dict(measure, text="<label> is a risk.")}),
             ("slot", {"example-measure": dict(measure, text="<gene> is a measure of the blood.")}),
             ("slot", {"example-gene": dict(good["example-gene"], text="<label> is a gene.")}),
             ("applies-to", {"example-measure": dict(measure, applies_to=[])}),
             ("applies-to", {"example-measure": dict(measure, applies_to=[GENE_ITEM])}),
             ("applies-to", {"example-gene": dict(good["example-gene"], applies_to=[MARKER_ITEM])}),
             ("owned-twice", dict(good, **{"example-second": measure})))
    for item, rows in cases:
        got = [problem for _text_id, problem in content.check_registry(rows)]
        _require("%s is not reported: %r" % (item, got), item in got)


@gate("V060S1.T-TEXT.a_text_belongs_to_its_marker_label_or_gene")
def _ttext_ownership():
    content = _content("check_entry", "check_gene", "TEXTS")
    record = {"key": _record()["key"], "locus": _locus(), "explanation": _explanation("example-measure")}
    gene_record = {"explanation": _explanation("example-gene")}
    _refused("no registered text", lambda: content.check_entry(_built_entry(), record, CAPTURE), "explanation")
    with _texts(good_texts()):
        _require("the owner", content.check_entry(_built_entry(), record, CAPTURE)
                 == {"explanation": record["explanation"]})
        _require("the gene", content.check_gene("TESTG1", {}, gene_record) == gene_record)
        _require("the gene table already carries it",
                 content.check_gene("TESTG1", copy.deepcopy(gene_record), gene_record) == gene_record)
        _refused("another gene", lambda: content.check_gene("TESTG2", {}, gene_record), "explanation")
        _refused("a gene text on a marker", lambda: content.check_entry(
            _built_entry(), dict(record, explanation=_explanation("example-gene")), CAPTURE), "explanation")
        _refused("a marker text on a gene", lambda: content.check_gene(
            "TESTG1", {}, {"explanation": _explanation("example-measure")}), "explanation")
        _refused("a gene record with another explanation on the table", lambda: content.check_gene(
            "TESTG1", {"explanation": _explanation("example-measure")}, gene_record), "explanation")
        _refused("another content key on the table", lambda: content.check_gene(
            "TESTG1", {"direction": {"value": "higher", "source_ids": ["pmid:990000001"]}}, gene_record),
            "direction")
    for item in ({"rsid": "rs9000008", "label": "Example measure levels"},
                 {"rsid": "rs9000002", "label": "Example other levels"}):
        with _texts({"example-measure": _text_row("measure", "<label> is a measure of the blood.", item)}):
            _refused("the text of %r" % item, lambda: content.check_entry(_built_entry(), record, CAPTURE),
                     "explanation")


@gate("V060S1.T-TEXT.content_and_validator_import_in_both_orders")
def _ttext_imports():
    import subprocess
    _content("text_problems")
    tools = os.path.join(ROOT, "tools")
    for first, second in (("content", "validate_report"), ("validate_report", "content")):
        code = ("import sys; sys.path.insert(0, %r); import %s, %s, content; "
                "assert content.text_problems('<label> is a risk.')" % (tools, first, second))
        done = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True)
        _require("%s then %s: %s" % (first, second, done.stderr[-300:]), done.returncode == 0)


# ---------------------------------------------------------------------------------------------------------------
# A4: no model request holds a content field (RD-79). The documents are hand-made: the real annotator's output of an
# invented panel with fields added whose values occur nowhere else. S1-INV-13 (T-CUT), payload half.
# ---------------------------------------------------------------------------------------------------------------
PAYLOAD_ROW = {"source": "Example added dataset", "release": "example-added-release", "retrieved_at": FIXED_AT,
               "license": "none"}
MARKS = ("pmid:98760", "zz-sentinel", "genereviews:NBK98760", "-98760", "987600", "987700")


def sentinel_fields(number):
    """Values for one finding that no other place of a findings document, request or report holds."""
    groups = [{"group": code, "count": 987600 + 10 * number + i, "total": 987700 + 10 * number + i}
              for i, code in enumerate(("afr", "amr", "asj", "eas", "fin", "nfe", "sas"))]
    return {
        "direction": {"value": "higher", "source_ids": ["pmid:98760%d" % number]},
        "explanation": {"text_id": "zz-sentinel-%d" % number, "source_ids": ["genereviews:NBK98760%d" % number]},
        "frequency": {"dataset": "gnomad_r2_1", "variant_id": "1-98760%d-G-T" % number, "effect_allele": "T",
                      "groups": groups, "groups_counted": 7, "low": "12%", "high": "34%"}}


def content_pair(panel=None):
    """(twin without content, the same document with content and the one source row of the list)."""
    with _registered():
        twin = annotated((panel or new_type_panel)())
    doc = copy.deepcopy(twin)
    for number, finding in enumerate(doc["findings"]):
        finding.update(sentinel_fields(number))
    doc["schema_version"] = "1.4.0"
    doc["provenance"]["annotation_snapshots"].append(dict(PAYLOAD_ROW))
    return twin, doc


def stage3_run(doc, extra, replies='{"sections": []}', approved=None):
    """`run.main` on `doc` with a stub model client. Returns a dict: exit code, captured requests, standard output,
    the files written beside the findings file and the findings hash. `replies` is the reply text or a function of the
    findings hash that gives it; `approved` is passed to `main` when it takes one."""
    import io
    llm, stage3 = _mod("llm"), _mod("run")
    with _tmp() as folder:
        path = os.path.join(folder, "findings.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, indent=2)
        digest = stage3.sha256_file(path)
        requests = []

        def chat(messages, **_kwargs):
            requests.append(copy.deepcopy(messages))
            return replies(digest) if callable(replies) else replies
        out, err = io.StringIO(), io.StringIO()
        takes = approved is not None and "approved" in inspect.signature(stage3.main).parameters
        kwargs = {"approved": approved} if takes else {}
        with _patched(llm, "chat", chat), \
                _patched(llm, "resolve_endpoint", lambda _e: ("http://127.0.0.1:9/v1", "invented", None, {})), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = stage3.main([path, "-o", os.path.join(folder, "report.md")] + extra, **kwargs)
            except SystemExit as exc:
                code = exc.code
        written = sorted(name for name in os.listdir(folder) if name != "findings.json")
        files = {}
        for name in written:
            with open(os.path.join(folder, name), encoding="utf-8") as fh:
                files[name] = fh.read()
    return {"code": code, "requests": requests, "stdout": out.getvalue(), "stderr": err.getvalue(),
            "written": written, "hash": digest, "files": files}


ENDPOINTS = (("local", ["--endpoint", "ollama"]),
             ("online", ["--endpoint", "openrouter", "--accept-privacy-risk"]))


def _payload_view(text):
    """The findings view inside a full-mode user message (the last line)."""
    return json.loads(text.rstrip("\n").split("\n")[-1])


def _no_content(label, texts):
    for text in texts:
        for mark in MARKS:
            _require("%s: a content value reaches a request: %r" % (label, mark), mark not in text)


def _no_content_field(label, view):
    findings = view["findings"]
    _require("%s: the view holds findings" % label, bool(findings))
    left = sorted({key for f in findings for key in f if key in ("direction", "frequency", "explanation")})
    _require("%s: a content field is in the view: %r" % (label, left), not left)


def _messages_text(run):
    return [message["content"] for request in run["requests"] for message in request]


def normalized(text, run, has_content, row=None):
    """A request text with exactly the three places of RD-79 set to fixed values: the findings hash, the schema version
    value and the added source row (which must be exactly the list's row; `row`, by default the invented one)."""
    text = text.replace(run["hash"], "<HASH>")
    compact = json.dumps(PAYLOAD_ROW if row is None else row, separators=(",", ":"))
    text = text.replace('"schema_version":"%s"' % ("1.4.0" if has_content else "1.3.0"), '"schema_version":"<V>"')
    if has_content and '"annotation_snapshots":' in text:
        _require("the added row is the list's row, once", text.count("," + compact) == 1)
        text = text.replace("," + compact, "")
    return text


R13_LINE = re.compile(r"- \[R13\] (?:(?:finding f_[0-9a-f]+|findings document): [a-z_]+ [a-z_]+"
                      r"(?:; run the annotation again)?|a code-owned section failed validation; do not write "
                      r"discussion-prompt or pharmacogenomic text)")


def without_r13(text):
    """The text without the lines of rule R13, each of which must be of the fixed form that holds no value."""
    kept = []
    for line in text.split("\n"):
        if line.startswith("- [R13]"):
            _require("an R13 line of another form: %r" % line, R13_LINE.fullmatch(line) is not None)
        else:
            kept.append(line)
    return "\n".join(kept)


@gate("V060S1.T-PAYLOAD.model_view_and_build_messages_drop_the_fields")
def _tpayload_view():
    prompt = _mod("prompt")
    twin, doc = content_pair()
    for field in ("direction", "frequency", "explanation"):
        _require("the document holds %s" % field, all(field in f for f in doc["findings"]))
    for label, kwargs in (("local", {}), ("online", {"redact_alleles": True, "omit_input_hash": True})):
        view = prompt.model_view(doc, **kwargs)
        _no_content_field(label, view)
        message = prompt.build_messages(doc, ZERO_HASH, **kwargs)[1]["content"]
        _no_content_field(label, _payload_view(message))
        _no_content(label, [message])
    _require("the input keeps its fields", "frequency" in doc["findings"][0])


@gate("V060S1.T-PAYLOAD.full_mode_first_and_repair_requests")
def _tpayload_full():
    twin, doc = content_pair()
    for label, extra in ENDPOINTS:
        mine = stage3_run(doc, ["--mode", "full"] + extra)
        base = stage3_run(twin, ["--mode", "full"] + extra)
        _require("%s: a first and at least one repair request: %d and %d"
                 % (label, len(mine["requests"]), len(base["requests"])),
                 len(mine["requests"]) == len(base["requests"]) and len(mine["requests"]) > 1
                 and len(mine["requests"][-1]) > 2)
        _no_content(label, _messages_text(mine))
        _no_content_field(label, _payload_view(mine["requests"][0][1]["content"]))
        for index, (request, other) in enumerate(zip(mine["requests"], base["requests"])):
            _require("%s request %d: another number of messages" % (label, index), len(request) == len(other))
            for place, (message, twin_message) in enumerate(zip(request, other)):
                got = without_r13(normalized(message["content"], mine, True))
                want = normalized(twin_message["content"], base, False)
                _require("%s request %d message %d differs outside the three places" % (label, index, place),
                         got == want and message["role"] == twin_message["role"])


@gate("V060S1.T-PAYLOAD.skeleton_requests_never_change")
def _tpayload_skeleton():
    twin, doc = content_pair()
    for label, extra in ENDPOINTS:
        mine = stage3_run(doc, ["--mode", "skeleton"] + extra, replies="{}")
        base = stage3_run(twin, ["--mode", "skeleton"] + extra, replies="{}")
        _require("%s: requests were made" % label, bool(mine["requests"]) and bool(base["requests"]))
        _require("%s: a skeleton request changed" % label,
                 all(request == base["requests"][0] for request in mine["requests"] + base["requests"]))
        _no_content(label, _messages_text(mine))


@gate("V060S1.T-PAYLOAD.printed_payloads")
def _tpayload_printed():
    twin, doc = content_pair()
    for label, extra in ENDPOINTS:
        for mode in ("full", "skeleton"):
            mine = stage3_run(doc, ["--mode", mode, "--print-payload"] + extra)
            base = stage3_run(twin, ["--mode", mode, "--print-payload"] + extra)
            name = "%s %s" % (label, mode)
            _require("%s: exit 0, no request, no file" % name,
                     (mine["code"], mine["requests"], mine["written"]) == (0, [], []))
            _no_content(name, [mine["stdout"]])
            if mode == "full":
                _no_content_field(name, _payload_view(mine["stdout"]))
                _require("%s differs outside the three places" % name,
                         normalized(mine["stdout"], mine, True) == normalized(base["stdout"], base, False))
            else:
                _require("%s changed" % name, mine["stdout"] == base["stdout"])


@gate("V060S1.T-CUT.no_request_holds_a_field_of_a_findings_file_given_directly")
def _tcut_payload():
    _twin, doc = content_pair(trait_panel)
    for label, extra in ENDPOINTS:
        for flags in (["--mode", "full"], ["--mode", "skeleton"], ["--mode", "full", "--print-payload"],
                      ["--mode", "skeleton", "--print-payload"]):
            got = stage3_run(doc, flags + extra)
            texts = _messages_text(got) + [got["stdout"] if "--print-payload" in flags else ""]
            _require("%s %s: something was built" % (label, flags), any(texts))
            _no_content("%s %s" % (label, " ".join(flags)), texts)


def shipped_pair(fixture):
    """(the document of one shipped raw fixture on the shipped panel, its twin on that panel without the verified
    additions), with the clock fixed. The panel is taken without the three carriers of the v0.7.0 merge (S3), whose
    differences V070S3.merged_differences pins; the base pins are not moved."""
    trp, annotate = _mod("test_release_panel"), _mod("annotate")
    out = []
    for panel in (trp.v070s3_pre_merge_panel(), trp.s2_without_additions(trp.v070s3_pre_merge_panel())):
        doc = annotate.build_findings(os.path.join(ROOT, "fixtures", fixture), panel,
                                      annotate.load_aliases(os.path.join(ROOT, "data", "condition_aliases.json")))
        doc["provenance"]["generated_at"] = FIXED_AT
        out.append(doc)
    return tuple(out)


@gate("V060S2.T-REQ.shipped_fixture_requests_differ_in_three_places_only")
def _treq_shipped():
    trp = _mod("test_release_panel")
    row = trp.S2_ADDED_SOURCE_ROWS[0] if trp.S2_ADDED_SOURCE_ROWS else None
    for fixture in ("raw.release.synthetic.txt", "raw.release.synthetic.states.txt"):
        doc, twin = shipped_pair(fixture)
        has_content = bool(trp.S2_ADDED_FIELDS)
        _require("%s: the versions as written %r and %r" % (fixture, doc["schema_version"], twin["schema_version"]),
                 (doc["schema_version"], twin["schema_version"]) == ("1.4.0" if has_content else "1.3.0", "1.3.0"))
        seeded = copy.deepcopy(doc)
        seeded["provenance"]["manifest_row_count"] += 1
        for label, extra in ENDPOINTS:
            for flags in (["--mode", "full"], ["--mode", "full", "--print-payload"], ["--mode", "skeleton"],
                          ["--mode", "skeleton", "--print-payload"]):
                name = "%s %s %s" % (fixture, label, " ".join(flags))
                runs = [stage3_run(d, flags + extra) for d in (doc, twin, seeded)]
                texts = [_messages_text(run) + [run["stdout"] if "--print-payload" in flags else ""] for run in runs]
                _require("%s: something was built" % name, any(texts[0]) and len(texts[0]) == len(texts[1]))
                if flags == ["--mode", "full"]:
                    _require("%s: a first and a repair request" % name,
                             len(runs[0]["requests"]) > 1 and len(runs[0]["requests"][-1]) > 2)
                    _no_content_field(name, _payload_view(runs[0]["requests"][0][1]["content"]))
                mine = [normalized(t, runs[0], has_content, row) for t in texts[0]]
                base = [normalized(t, runs[1], False) for t in texts[1]]
                _require("%s differs outside the three places" % name, mine == base)
                if "full" in flags:  # the skeleton requests hold no provenance
                    _require("%s: a fourth difference is not seen" % name,
                             [normalized(t, runs[2], has_content, row) for t in texts[2]] != mine)


# ---------------------------------------------------------------------------------------------------------------
# A5: the empty list, its loader, the capture check (D5), rule R13 (RD-74), the build's refusal of preloaded content
# (R316-2). Each refusal stands beside the accepted case of the same input with the test's own list.
# ---------------------------------------------------------------------------------------------------------------
EMPTY_LIST_TEXT = ('{\n  "content_version": 1,\n  "capture": null,\n  "source_rows": [],\n  "entries": [],\n'
                   '  "genes": {}\n}\n')
DIRECTION = {"value": "higher", "source_ids": ["pmid:990000001", "gwas:GCST000001"]}
CARRIER_VARIANT = "1-9000001-G-A"
CARRIER_GROUPS = [{"group": "afr", "count": 35, "total": 1800}] + FIELD_GROUPS[1:]
CARRIER_FIELD = dict(FIELD, variant_id=CARRIER_VARIANT, effect_allele="A", groups=CARRIER_GROUPS, high="1.9%")


def carrier_record():
    record = frequency_record(variant_id=CARRIER_VARIANT)
    record["exome"] = _side(dict(EXOME_GROUPS, afr=(30, 1000)), 200, 13100, "0.015")
    return {"key": {"rsid": "rs9000001", "effect_allele": "A", "result_type": "carrier_status",
                    "label": "Example condition one"},
            "locus": _locus(9000001, alt="A"), "explanation": _explanation("example-condition"),
            "frequency_record": record}


def trait_record():
    return _record(direction=copy.deepcopy(DIRECTION), explanation=_explanation("example-measure"))


def approved_list(**changes):
    approved = {"content_version": 1, "capture": copy.deepcopy(CAPTURE), "source_rows": [dict(PAYLOAD_ROW)],
                "entries": [carrier_record(), trait_record()],
                "genes": {"TESTG1": {"explanation": _explanation("example-gene")}}}
    approved.update(changes)
    return approved


def approved_pair():
    """(twin without content, the document whose content is exactly what `approved_list` approves). The values are
    literals of this file, not calculated by the code under test."""
    with _registered():
        twin = annotated(new_type_panel())
    doc = copy.deepcopy(twin)
    carrier, trait = doc["findings"][0], doc["findings"][1]
    carrier.update(explanation=_explanation("example-condition"), frequency=copy.deepcopy(CARRIER_FIELD))
    trait.update(direction=copy.deepcopy(DIRECTION), explanation=_explanation("example-measure"),
                 frequency=copy.deepcopy(FIELD))
    doc["schema_version"] = "1.4.0"
    doc["provenance"]["annotation_snapshots"].append(dict(PAYLOAD_ROW))
    return twin, doc


def gene_finding(**changes):
    finding = {"finding_id": "f_00000000a001", "rsid": None, "gene": "TESTG1", "result_type": "pgx_gene",
               "condition": None, "chromosome": "1", "position": 1, "state": "not_covered",
               "call": {"state": "not_applicable"}, "explanation": _explanation("example-gene")}
    finding.update(changes)
    return finding


def list_texts():
    """The registry rows that the explanations of `approved_list` need: each one registered to its marker or gene."""
    rows = good_texts()
    rows["example-condition"] = _text_row("condition", "<label> is a state of the body.",
                                          {"rsid": "rs9000001", "label": "Example condition one"})
    return rows


def _with_list_texts(fn):
    """The gate runs with the texts of `approved_list` in the registry (D15: rule R13 asks for the owner of a text)."""
    @functools.wraps(fn)
    def run_gate():
        with _texts(list_texts()):
            fn()
    return run_gate


R13_MESSAGE = re.compile(r"(?:finding (f_[0-9a-f]+)|findings document): ([a-z_]+) ([a-z_]+)"
                         r"(; run the annotation again)?")


def _checks_approved():
    """rule R13 is reachable through `check` with a list of the test's own."""
    check = _mod("validate_report").check
    _require("check accepts an approved list", "approved" in inspect.signature(check).parameters)


def _r13(doc, approved, hide_schema_package=False):
    """The R13 errors of `doc` as a sorted list of (finding id or "document", field, item); every message has the form
    that holds no value. The report cites nothing."""
    report = {"sections": [], "omitted_findings": []}
    kwargs = {} if approved is None else {"approved": approved}
    hidden = {"jsonschema": None} if hide_schema_package else {}
    with patch.dict(sys.modules, hidden):
        errors = _validate(doc, report, **kwargs)
    found = []
    for code, message in errors:
        if code != "R13":
            continue
        match = R13_MESSAGE.fullmatch(message)
        _require("an R13 message of another form: %r" % message, match is not None)
        _require("only `approved` says to run the annotation again: %r" % message,
                 (match.group(4) is not None) == (match.group(3) == "approved"))
        found.append((match.group(1) or "document", match.group(2), match.group(3)))
    return sorted(found)


def _expect(label, doc, approved, want):
    """R13 gives exactly `want` ((finding index, field, item) or ("document", field, item)), with the schema package
    hidden and not."""
    want = sorted((doc["findings"][i]["finding_id"] if isinstance(i, int) else i, field, item)
                  for i, field, item in want)
    for hidden in (False, True):
        got = _r13(doc, approved, hide_schema_package=hidden)
        _require("%s%s: %r, want %r" % (label, " without the schema package" if hidden else "", got, want),
                 got == want)


def _items(index, field, *items):
    return [(index, field, item) for item in items]


@gate("V060S1.T-R13.a_content_field_without_a_record_is_refused_through_check")
def _tr13_base():
    _twin, doc = approved_pair()
    report = {"sections": [], "omitted_findings": []}
    errors = _validate(doc, report)
    _require("the validator reports rule R13: %r" % sorted({c for c, _ in errors}),
             any(code == "R13" for code, _message in errors))


@gate("V060S1.T-R13.the_approved_document_passes")
@_with_list_texts
def _tr13_accept():
    _checks_approved()
    twin, doc = approved_pair()
    _expect("the approved document", doc, approved_list(), [])
    _expect("its twin", twin, approved_list(), [])
    with _registered():
        report = _template(doc, approved=approved_list())
    errors = _validate(doc, report, approved=approved_list())
    _require("the template report of the approved document validates: %r" % errors[:3], errors == [])


@gate("V060S1.T-R13.shape_and_scope")
@_with_list_texts
def _tr13_shape():
    _checks_approved()
    for field, bad in (("direction", dict(DIRECTION, value="raises")), ("direction", dict(DIRECTION, size=1)),
                       ("explanation", {"text_id": "X", "source_ids": ["pmid:1"]})):
        _twin, doc = approved_pair()
        doc["findings"][1][field] = bad
        approved = approved_list()
        approved["entries"][1][field] = copy.deepcopy(bad)
        _expect("shape alone of %s %r" % (field, bad), doc, approved, _items(1, field, "shape"))
    _twin, doc = approved_pair()
    doc["findings"][0]["direction"] = copy.deepcopy(DIRECTION)
    approved = approved_list()
    approved["entries"][0]["direction"] = copy.deepcopy(DIRECTION)
    _expect("scope alone: direction on a carrier finding", doc, approved, _items(0, "direction", "scope"))


def _with_frequency(change):
    _twin, doc = approved_pair()
    change(doc["findings"][1])
    return doc


@gate("V060S1.T-R13.groups")
@_with_list_texts
def _tr13_groups():
    _checks_approved()

    def group(index, **values):
        return lambda f: f["frequency"]["groups"][index].update(values)

    def doubled(f):
        f["frequency"]["groups"][1] = dict(f["frequency"]["groups"][0])

    def one_counted(f):
        for g in f["frequency"]["groups"][1:]:
            g.update(count=0, total=10)

    def six(f):
        f["frequency"]["groups"].pop()
    for label, change, shape in (("501 of 500", group(2, count=501), False), ("a doubled group", doubled, True),
                                 ("true as a count", group(0, count=True), True),
                                 ("a float total", group(0, total=1800.0), True),
                                 ("a negative count", group(0, count=-1), True), ("one counted group", one_counted, False),
                                 ("six groups", six, True)):
        want = _items(1, "frequency", "approved", "groups") + (_items(1, "frequency", "shape") if shape else [])
        _expect(label, _with_frequency(change), approved_list(), want)


@gate("V060S1.T-R13.bounds_and_effect_allele")
@_with_list_texts
def _tr13_bounds():
    _checks_approved()
    for label, values in (("another high", {"high": "1.5%"}), ("another low", {"low": "0.1%"}),
                          ("another number of groups", {"groups_counted": 5})):
        _expect(label, _with_frequency(lambda f, v=values: f["frequency"].update(v)), approved_list(),
                _items(1, "frequency", "approved", "bounds"))
    _expect("another effect allele in the field", _with_frequency(lambda f: f["frequency"].update(effect_allele="A")),
            approved_list(), _items(1, "frequency", "approved", "effect_allele"))


@gate("V060S1.T-R13.locus")
@_with_list_texts
def _tr13_locus():
    _checks_approved()
    for label, values in (("another position", {"position": 9000003}), ("another chromosome", {"chromosome": "2"})):
        _expect(label, _with_frequency(lambda f, v=values: f.update(v)), approved_list(),
                [(1, field, "locus") for field in ("direction", "explanation", "frequency")])
    for label, change in (("a variant id of another allele", ("frequency_record", "variant_id", "1-9000002-G-C")),
                          ("a locus on a resolved strand", ("locus", "strand", "resolved"))):
        approved = approved_list()
        approved["entries"][1] = _changed(approved["entries"][1], *change)
        doc = _with_frequency(lambda f: f["frequency"].update(
            variant_id=approved["entries"][1]["frequency_record"]["variant_id"]))
        _expect(label, doc, approved, _items(1, "frequency", "locus"))
    # The shifted writing of one deletion: the finding's position is the panel's, the variant id's is one before it.
    approved = approved_list()
    record = approved["entries"][1]
    record["key"]["effect_allele"] = "D"
    record["locus"] = _locus(117199645, "TCTT", "T", "7")
    record["frequency_record"]["variant_id"] = DELETION_ID
    doc = _with_frequency(lambda f: (f.update(chromosome="7", position=117199645, effect_allele="D"),
                                     f["frequency"].update(variant_id=DELETION_ID, effect_allele="D")))
    _expect("the shifted deletion", doc, approved, [])


@gate("V060S1.T-R13.strand_in_every_call_state")
@_with_list_texts
def _tr13_strand():
    _checks_approved()
    refused = _items(1, "frequency", "scope")
    for state in ("called", "no_call", "uninterpretable", "not_applicable"):
        for strand in ("forward", "resolved", "ambiguous", None):
            call = {"state": state} if strand is None else {"state": state, "strand": strand}
            accepted = strand == "forward" or (strand is None and state == "not_applicable")
            _expect("%s with strand %r" % (state, strand), _with_frequency(lambda f, c=call: f.update(call=c)),
                    approved_list(), [] if accepted else refused)


@gate("V060S1.T-R13.capture_evidence_and_the_shipped_list")
@_with_list_texts
def _tr13_capture():
    _checks_approved()
    content = _content("LIST_PATH")
    _twin, doc = approved_pair()
    both = _items(0, "frequency", "approved") + _items(1, "frequency", "approved")
    for label, capture in (("no statement", dict(CAPTURE, disjoint_samples=None)), ("no capture", None)):
        _expect(label, doc, approved_list(capture=capture), both)
    everything = [(i, field, "approved") for i, fields in ((0, ("explanation", "frequency")),
                  (1, ("direction", "explanation", "frequency"))) for field in fields]
    _require("the shipped list is read when none is given",
             _r13(doc, None) == sorted((doc["findings"][i]["finding_id"], f, item) for i, f, item in everything))
    with _tmp() as folder:
        for label, path in (("a missing list", os.path.join(folder, "none.json")), ("a folder as the list", folder)):
            with _patched(content, "LIST_PATH", path):
                _require("%s refuses every field" % label, len(_r13(doc, None)) == len(everything))
                twin, _doc = approved_pair()
                _require("%s does not touch a document without content" % label, _r13(twin, None) == [])


def _gene_texts(owner="TESTG1"):
    return _texts({"example-gene": _text_row("gene", "<gene> is a gene.", {"gene": owner})})


@gate("V060S1.T-R13.a_finding_without_a_call_and_other_writings")
@_with_list_texts
def _tr13_no_call():
    _checks_approved()
    content = _content("same_allele", "record_problems")
    doc = _with_frequency(lambda f: (f.pop("call"), f.update(strand="forward")))
    _expect("no call, a strand on the finding itself", doc, approved_list(), _items(1, "frequency", "scope"))
    _require("a zero-padded position is no variant id",
             content.same_allele("1-09000002-G-T", _locus(), "T") is False
             and content.record_problems(frequency_record(variant_id="1-09000002-G-T")) == ["variant_id"])
    _require("the unpadded twin is accepted",
             content.same_allele("1-9000002-G-T", _locus(), "T") is True
             and content.record_problems(frequency_record(variant_id="1-9000002-G-T")) == [])
    _require("two adjacent reference strings cover one stretch",
             content.same_allele("1-100-CA-C", _locus(102, "AA", "A"), "D") is True)


@gate("V060S1.T-R13.the_gene_branch")
def _tr13_gene():
    with _gene_texts():
        _tr13_gene_cases()


def _tr13_gene_cases():
    _checks_approved()
    _twin, doc = approved_pair()
    doc["findings"] = [gene_finding()]
    _expect("the approved gene explanation, with no locus check", doc, approved_list(), [])
    for label, finding, want in (
            ("another text", gene_finding(explanation=_explanation("example-measure")), ("explanation",)),
            ("another gene", gene_finding(gene="TESTG2"), ("explanation",)),
            ("a gene that is no text", gene_finding(gene=["TESTG1"]), ("explanation",))):
        doc["findings"] = [finding]
        _expect(label, doc, approved_list(), [(0, field, "approved") for field in want])
    doc["findings"] = [gene_finding(direction=copy.deepcopy(DIRECTION))]
    _expect("direction on a gene result", doc, approved_list(),
            _items(0, "direction", "scope", "approved"))


@gate("V060S1.T-R13.a_gene_text_is_registered_to_the_gene")
def _tr13_gene_owner():
    _checks_approved()
    _twin, doc = approved_pair()
    doc["findings"] = [gene_finding()]
    refused = _items(0, "explanation", "approved")
    with _gene_texts():
        _expect("the text is registered to the gene", doc, approved_list(), [])
    with _gene_texts("TESTG2"):
        _expect("the text is registered to another gene", doc, approved_list(), refused)
    with _texts({}):
        _expect("the text is not registered", doc, approved_list(), refused)
    with _texts({"example-gene": _text_row("measure", "<label> is a measure.", {"gene": "TESTG1"})}):
        _expect("the text is not of the gene kind", doc, approved_list(), refused)


@gate("V060S1.T-R13.an_invalid_finding_id_is_not_printed")
@_with_list_texts
def _tr13_finding_id():
    _checks_approved()
    _twin, doc = approved_pair()
    doc["findings"][1]["direction"] = dict(DIRECTION, value="lower")
    report = {"sections": [], "omitted_findings": []}

    def messages(finding_id):
        changed = copy.deepcopy(doc)
        changed["findings"][1]["finding_id"] = finding_id
        return [m for code, m in _validate(changed, report, approved=approved_list()) if code == "R13"]

    tail = ": direction approved; run the annotation again"
    for valid in ("f_00000000beef", "f_0123456789abcdef"):
        _require("a valid id is named: %r" % messages(valid), messages(valid) == ["finding " + valid + tail])
    for invalid in ("SENTINEL 0.25", "f_00000000beef\n", "f_00000000bee", "f_00000000BEEF", "f_sentinel0000",
                    "x f_00000000beef", ""):
        got = messages(invalid)
        _require("an invalid id %r is replaced by the number of the finding: %r" % (invalid, got),
                 got == ["finding number 2" + tail])
    # an identifier that is no text stops a later rule that sorts identifiers, so rule R13 is asked alone
    for invalid in (None, 990000001, ("f_00000000beef",)):
        changed = copy.deepcopy(doc)
        changed["findings"][1]["finding_id"] = invalid
        got = _mod("validate_report")._content_errors(changed, approved_list())
        _require("an identifier that is no text, %r: %r" % (invalid, got), got == ["finding number 2" + tail])


@gate("V060S1.T-R13.the_version_once_for_the_document")
@_with_list_texts
def _tr13_version():
    _checks_approved()
    version = [("document", "schema_version", "version")]
    twin, doc = approved_pair()
    for value in ("1.0.0", "1.1.0", "1.2.0", "1.3.0", "9.9.9", None, REMOVE):
        _expect("content in version %r" % (value if value is not REMOVE else "missing"),
                _changed(doc, "schema_version", value), approved_list(), version)
    for label, keys in (("input_build", ("input_build",)), ("build_basis", ("build_basis",)),
                        ("both build fields", ("input_build", "build_basis"))):
        bare = copy.deepcopy(doc)
        for key in keys:
            del bare["provenance"][key]
        _expect("1.4.0 without %s" % label, bare, approved_list(), version)
    _expect("1.4.0 without content", dict(twin, schema_version="1.4.0"), approved_list(), version)
    _expect("1.4.0 with no finding at all", dict(doc, findings=[]), approved_list(), version)
    _expect("1.3.0 with no finding at all", dict(doc, findings=[], schema_version="1.3.0"), approved_list(), [])
    _require("the mixed document holds findings with and without content",
             [("frequency" in f) for f in doc["findings"]] == [True, True, False])
    _expect("a mixed document in 1.4.0", doc, approved_list(), [])
    for value in ("1.0.0", "1.2.0", "9.9.9", REMOVE):
        _expect("no content, version %r" % (value if value is not REMOVE else "missing"),
                _changed(twin, "schema_version", value), approved_list(), [])


@gate("V060S1.T-R13.an_uncited_finding_beside_a_malformed_gene_object")
@_with_list_texts
def _tr13_malformed_pgx():
    _checks_approved()
    _twin, doc = approved_pair()
    doc["findings"].append(gene_finding(finding_id="f_00000000a002", pgx={}, explanation=_explanation("example-gene")))
    doc["findings"][1]["direction"] = dict(DIRECTION, value="lower")
    errors = _validate(doc, {"sections": [], "omitted_findings": []}, approved=approved_list())
    codes = {code for code, _message in errors}
    _require("the malformed gene object is reported and so is the content error: %r" % sorted(codes),
             {"R12", "R13"} <= codes)


@gate("V060S1.T-R13.a_marker_text_is_registered_to_its_marker")
def _tr13_marker_owner():
    _checks_approved()
    _twin, doc = approved_pair()
    refused = _items(1, "explanation", "approved")
    with _texts(list_texts()):
        _expect("the text is registered to the marker", doc, approved_list(), [])
    measure = "<label> is a measure of the blood."
    for label, row in (
            ("to another rsID", _text_row("measure", measure, {"rsid": "rs9000008", "label": "Example measure levels"})),
            ("under another label", _text_row("measure", measure, {"rsid": "rs9000002",
                                                                   "label": "Example other levels"})),
            ("as a gene text", _text_row("gene", "<gene> is a gene.", MARKER_ITEM))):
        with _texts(dict(list_texts(), **{"example-measure": row})):
            _expect("the text is registered %s" % label, doc, approved_list(), refused)
    rows = list_texts()
    del rows["example-measure"]
    with _texts(rows):
        _expect("the text is not registered", doc, approved_list(), refused)


@gate("V060S1.T-APPROVED.validator_five_cases")
@_with_list_texts
def _tapproved_r13():
    _checks_approved()
    _twin, doc = approved_pair()
    _expect("the accepted twin", doc, approved_list(), [])
    _expect("a flipped direction", _with_frequency(lambda f: f["direction"].update(value="lower")), approved_list(),
            _items(1, "direction", "approved"))
    _expect("the source ids of another entry",
            _with_frequency(lambda f: f["explanation"].update(source_ids=["pmid:990000009"])), approved_list(),
            _items(1, "explanation", "approved"))
    _expect("the source ids in another order",
            _with_frequency(lambda f: f["direction"].update(source_ids=list(reversed(DIRECTION["source_ids"])))),
            approved_list(), _items(1, "direction", "approved"))
    _expect("the group numbers of another entry with correct bounds",
            _with_frequency(lambda f: f["frequency"].update(groups=copy.deepcopy(CARRIER_GROUPS), high="1.9%")),
            approved_list(), _items(1, "frequency", "approved"))
    _expect("another count of a group, with the same bounds",
            _with_frequency(lambda f: f["frequency"]["groups"][0].update(count=16)), approved_list(),
            _items(1, "frequency", "approved"))
    fields = ("direction", "explanation", "frequency")
    _expect("an unapproved rsID", _with_frequency(lambda f: f.update(rsid="rs9000008")), approved_list(),
            [(1, field, "approved") for field in fields])
    _expect("content under another label", _with_frequency(lambda f: f.update(condition="Another measure levels")),
            approved_list(), [(1, field, "approved") for field in fields])


def _list_file(folder, approved_or_text):
    path = os.path.join(folder, "list.json")
    text = approved_or_text if isinstance(approved_or_text, str) else json.dumps(approved_or_text)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    return path


# pin move v0.6.0 S2b (E6): the explanations (was c19ae471b80b8c193315106cab2f714f6eebe555bf7fe77a3f1f6b08f756ba5c)
# pin move v0.7.0 S3: three explanation records and the capture of the successor manifest (was
# 9852ab5070d84386bb9478f1aed58b39c8ff8325ff9966cbe9b1108286da6271)
SHIPPED_LIST_SHA256 = "4990f1ac9489683223d5e701815b4837a8db92210e96c68bf72d70edc1531d3e"
SHIPPED_LIST_KEYS = ["rs1800562", "rs1799963", "rs6025", "rs1799807", "rs121908529", "rs185803104", "rs180177314",
                     "rs11591147", "rs10741657", "rs10455872", "rs28929474", "rs113993960",
                     "rs1801152", "rs80338737", "rs62653012"]  # pin move v0.7.0 S3
SHIPPED_LIST_GENES = ["ABCG2", "CYP2C19", "CYP2C9", "DPYD", "NUDT15", "SLCO1B1", "TPMT"]


@gate("V060S1.T-CAPTURE.the_shipped_list_is_the_approved_inventory")
def _tcapture_shipped_inventory():
    content = _content("load_list", "LIST_PATH")
    path = os.path.join(ROOT, "data", "targets.release-content.json")
    _require("the fixed path", os.path.realpath(content.LIST_PATH) == os.path.realpath(path))
    text = _read("data/targets.release-content.json")
    _require("the shipped bytes", hashlib.sha256(text.encode("utf-8")).hexdigest() == SHIPPED_LIST_SHA256)
    approved = content.load_list()
    _require("fifteen entries in panel order and seven gene records",
             [e["key"]["rsid"] for e in approved["entries"]] == SHIPPED_LIST_KEYS
             and sorted(approved["genes"]) == SHIPPED_LIST_GENES)
    with _tmp() as folder:
        _require("the empty list still loads as the empty list",
                 content.load_list(_list_file(folder, EMPTY_LIST_TEXT)) == json.loads(EMPTY_LIST_TEXT))


@gate("V060S1.T-CAPTURE.list_shape")
def _tcapture_shape():
    content = _content("load_list")
    good = approved_list()
    empty = json.loads(EMPTY_LIST_TEXT)
    bare = {"key": trait_record()["key"], "locus": _locus()}
    with _tmp() as folder:
        for label, approved in (("the approved list", good), ("the empty list", empty),
                                ("an entry with a key and a locus only", approved_list(entries=[bare])),
                                ("no statement", approved_list(capture=dict(CAPTURE, disjoint_samples=None)))):
            _require("%s is accepted" % label, content.load_list(_list_file(folder, approved)) == approved)
        entry = good["entries"][1]

        def one(changed):
            return approved_list(entries=[changed])
        cases = (
            ("keys", dict(good, extra=1)), ("keys", _changed(good, "genes", REMOVE)),
            ("content_version", dict(good, content_version=2)), ("content_version", dict(good, content_version=True)),
            ("capture", dict(empty, entries=[bare])), ("capture", dict(empty, genes=good["genes"])),
            ("capture", approved_list(capture=dict(CAPTURE, dataset="gnomad_r4"))),
            ("capture", approved_list(capture=dict(CAPTURE, manifest_sha256="a" * 63))),
            ("capture", approved_list(capture=dict(CAPTURE, extra=1))),
            ("capture", approved_list(capture=dict(CAPTURE, disjoint_samples={"path": "s"}))),
            ("source_rows", approved_list(source_rows=[{"source": "x"}])),
            ("entry", one(dict(entry, extra=1))), ("entry", one(_changed(entry, "locus", REMOVE))),
            ("key", one(_changed(entry, "key", "extra", "x"))), ("key", one(_changed(entry, "key", "label", None))),
            ("marker", one(_changed(entry, "key", "result_type", "pgx_gene"))),
            ("locus", one(_changed(entry, "locus", "extra", "x"))),
            ("locus", one(_changed(entry, "locus", "position", "9000002"))),
            ("direction", one(_changed(entry, "direction", "value", "raises"))),
            ("explanation", one(_changed(entry, "explanation", "extra", "x"))),
            ("frequency_record", one(_changed(entry, "frequency_record", "extra", 1))),
            ("doubled-entry", approved_list(entries=[entry, copy.deepcopy(entry)])),
            ("genes", approved_list(genes={"TESTG1": {"direction": DIRECTION}})),
            ("genes", approved_list(genes={"TESTG1": {}})),
            ("doubled-key", EMPTY_LIST_TEXT.replace('"genes": {}', '"genes": {},\n  "genes": {}')),
            ("json", "{"))
        for item, approved in cases:
            path = _list_file(folder, approved)
            _refused("%s: %s" % (item, str(approved)[:80]), lambda: content.load_list(path), item)
        _refused("a missing file", lambda: content.load_list(os.path.join(folder, "none.json")), "unreadable")
        _refused("a folder", lambda: content.load_list(folder), "unreadable")


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _capture_bytes():
    """(capture object, manifest bytes, files) of an invented capture."""
    files = {"exome.json": b"invented exome answer\n", "genome.json": b"invented genome answer\n",
             "statement.txt": b"invented statement\n"}
    statement = {"path": "statement.txt", "sha256": _digest(files["statement.txt"])}
    manifest = json.dumps({"files": {n: _digest(files[n]) for n in ("exome.json", "genome.json")},
                           "disjoint_samples": statement}).encode("utf-8")
    capture = {"dataset": "gnomad_r2_1", "manifest_sha256": _digest(manifest), "disjoint_samples": statement}
    return capture, manifest, files


@gate("V060S1.T-CAPTURE.the_manifest_binds_every_file")
def _tcapture_verify():
    content = _content("verify_capture")
    capture, manifest, files = _capture_bytes()
    _require("the capture verifies", content.verify_capture(capture, manifest, files) is True)

    def with_manifest(obj, **changes):
        data = obj if isinstance(obj, bytes) else json.dumps(obj).encode("utf-8")
        return dict(capture, manifest_sha256=_digest(data), **changes), data
    parsed = json.loads(manifest)
    bare = dict(parsed, disjoint_samples=None)
    without = {n: data for n, data in files.items() if n != "statement.txt"}
    alone, data = with_manifest(bare, disjoint_samples=None)
    _require("a capture without a statement verifies", content.verify_capture(alone, data, without) is True)
    cases = [("file-hash", capture, manifest, dict(files, **{"exome.json": b"invented exome answeR\n"})),
             ("file-hash", capture, manifest, dict(files, **{"statement.txt": b"another\n"})),
             ("manifest-hash", capture, manifest + b" ", files),
             ("files", capture, manifest, dict(files, **{"extra.json": b"x"})),
             ("files", capture, manifest, without),
             ("files", capture, manifest, {n: d for n, d in files.items() if n != "genome.json"})]
    stated, data = with_manifest(bare)
    cases += [("statement", stated, data, files), ("statement", stated, data, without)]
    other = dict(parsed, disjoint_samples={"path": "statement.txt", "sha256": "c" * 64})
    cases.append(("statement",) + with_manifest(other) + (files,))
    cases.append(("manifest",) + with_manifest(b"{") + (files,))
    cases.append(("manifest",) + with_manifest(dict(parsed, extra=1)) + (files,))
    doubled = manifest.replace(b'"files":', b'"files": {}, "files":')
    cases.append(("doubled-key",) + with_manifest(doubled) + (files,))
    for item, stored, data, given in cases:
        _refused("%s %r" % (item, sorted(given)), lambda: content.verify_capture(stored, data, given), item)


@contextlib.contextmanager
def _fixed_list(approved):
    """The fixed loader gives the test's list: `load_list()` only; a call with a path reads the path."""
    content = _content("load_list")
    real = content.load_list
    with _patched(content, "load_list",
                  lambda path=None: copy.deepcopy(approved) if path is None else real(path)):
        yield


REPORT_FILES = ["report.ir.json", "report.md", "report.run.json"]


def _validator_command(doc):
    """(exit code, output) of the validator's command on the findings file and its template report."""
    import io
    with _tmp() as folder, _registered():
        path, report_path = os.path.join(folder, "findings.json"), os.path.join(folder, "report.ir.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, indent=2)
        report = _mod("run").template_ir(doc, _mod("run").sha256_file(path))
        with open(report_path, "w", encoding="utf-8") as fh:
            json.dump(report, fh)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = _mod("validate_report").main(["validate_report.py", path, report_path])
    return code, out.getvalue()


@gate("V060S1.T-CUT.a_findings_file_with_unlisted_content_gives_no_report")
def _tcut_refused():
    _twin, sentinel = content_pair(trait_panel)
    _twin, plausible = approved_pair()
    for name, doc in (("invented values", sentinel), ("well-formed unlisted content", plausible)):
        code, out = _validator_command(doc)
        _require("%s: the validator command: %r %s" % (name, code, out[-300:]), code == 1 and "[R13]" in out)
        for label, extra in ENDPOINTS:
            for flags in (["--template-only"], ["--mode", "skeleton"], ["--mode", "full"]):
                with _registered():
                    got = stage3_run(doc, flags + extra)
                what = "%s, %s %s" % (name, label, " ".join(flags))
                _require("%s: an error and no report file: %r %r" % (what, got["code"], got["written"]),
                         got["code"] not in (0, None) and got["written"] == [])
                _require("%s: no field in a request" % what, all(
                    '"direction":' not in t and '"frequency":' not in t and '"explanation":' not in t
                    for t in _messages_text(got)))


@gate("V060S1.T-CUT.the_accepted_twin_gives_a_report")
@_with_list_texts
def _tcut_accepted():
    _twin, doc = approved_pair()
    with _fixed_list(approved_list()):
        code, out = _validator_command(doc)
        _require("the validator command accepts the approved document: %r %s" % (code, out[-600:]), code == 0)
        with _registered():
            got = stage3_run(doc, ["--template-only", "--endpoint", "ollama"])
        _require("the run writes its report: %r %s" % (got["code"], got["stderr"][-300:]),
                 got["code"] == 0 and got["written"] == REPORT_FILES)


@gate("V060S1.T-PAYLOAD.the_approved_document_repairs_with_the_twins_messages")
@_with_list_texts
def _tpayload_approved():
    twin, doc = approved_pair()
    for label, extra in ENDPOINTS:
        with _fixed_list(approved_list()), _registered():
            mine = stage3_run(doc, ["--mode", "full"] + extra)
            base = stage3_run(twin, ["--mode", "full"] + extra)
        _require("%s: the invalid reply is repaired: %d and %d" % (label, len(mine["requests"]), len(base["requests"])),
                 len(mine["requests"]) == len(base["requests"]) and len(mine["requests"]) > 1)
        _require("%s: the run ends like the twin's" % label, (mine["code"], mine["written"]) == (0, REPORT_FILES))
        _require("%s: no R13 line for approved content" % label,
                 all("[R13]" not in t for t in _messages_text(mine)))
        got = [[(m["role"], normalized(m["content"], mine, True)) for m in r] for r in mine["requests"]]
        want = [[(m["role"], normalized(m["content"], base, False)) for m in r] for r in base["requests"]]
        _require("%s: a request differs outside the three places" % label, got == want)


# The build (R316-2): content that an input already carries is refused unless the list holds it. S1a writes no field.
GENE_RSID = "rs9000903"


def _gene_inputs():
    """(targets, pgx block) of one invented single-marker gene; to be used inside `_gene_registry`."""
    tc = _mod("test_contracts")
    table = tc.s2r7_gene_table("TESTG2", [tc.s2r7_t7("TESTG2", GENE_RSID, "*2")])
    table["copy_number"] = False
    targets = {"panel_version": "0.0.0", "variants": [
        {"rsid": GENE_RSID, "gene": "TESTG2", "condition": None, "category": "pgx", "result_type": "pgx_gene",
         "effect_allele": "A", "assayability": "snp", "strand": "forward"}]}
    return targets, {"release": "example-1", "genes": {"TESTG2": table}}


def _gene_registry():
    return _mod("test_contracts").s2r7_registry()


def build_records():
    """The two records of `approved_list` with the historical values of the gnomAD rows of CH-3 (RD-28)."""
    carrier, trait = carrier_record(), trait_record()
    carrier["frequency_record"]["historical_dataset"] = "exome"
    carrier["frequency_record"]["exome"]["af"] = "0.25"
    trait["frequency_record"]["genome"]["af"] = "0.5"
    return [carrier, trait]


def _build_list(**changes):
    """The approved list for the invented build of CH-3: every record has its entry there."""
    approved = approved_list(entries=build_records(), genes={})
    approved.update(changes)
    return approved


def _gene_list():
    """The approved list for the invented build of the gene TESTG2."""
    return approved_list(entries=[], genes={"TESTG2": {"explanation": _explanation("example-gene")}})


# The fields the build of CH-3 writes with `_build_list`, as literals of this file.
BUILT = {"rs9000001": {"explanation": _explanation("example-condition"), "frequency": CARRIER_FIELD},
         "rs9000002": {"direction": DIRECTION, "explanation": _explanation("example-measure"), "frequency": FIELD}}


def _content_of(panel):
    return {v["rsid"]: {f: v[f] for f in ("direction", "frequency", "explanation") if f in v}
            for v in panel["variants"]}


def _without_content(panel):
    out = copy.deepcopy(panel)
    for v in out["variants"]:
        for field in ("direction", "frequency", "explanation"):
            v.pop(field, None)
    return out


def _build_texts():
    return _texts(_build_texts_rows())


def _build_texts_rows():
    rows = good_texts()
    rows["example-condition"] = _text_row("condition", "<label> is a state of the body.",
                                          {"rsid": "rs9000001", "label": "Example condition one"})
    rows["example-gene"] = _text_row("gene", "<gene> is a gene for a liver enzyme.", {"gene": "TESTG2"})
    return rows


def _preloaded(index, field, value):
    targets = _ch3_inputs()[0]
    targets["variants"][index][field] = value
    return targets


PRELOADED = ((0, "explanation", _explanation("example-condition")), (0, "frequency", CARRIER_FIELD),
             (1, "direction", DIRECTION), (1, "explanation", _explanation("example-measure")),
             (1, "frequency", FIELD))


def _build(targets, **kwargs):
    """`_ch3_build_of` with extra arguments for `build`."""
    build_panel = _mod("build_panel")
    with _patched(build_panel, "build", functools.partial(build_panel.build, **kwargs)):
        return _ch3_build_of(targets)


def _gnomad_rows(text=None):
    """The build's gnomAD input as `load_gnomad` reads it; the rows of CH-3 when no text is given."""
    with _tmp() as folder:
        path = os.path.join(folder, "gnomad.vcf")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(_ch3_inputs()[3] if text is None else text)
        return _mod("build_panel").load_gnomad(path)


def _ch3_build_of(targets):
    _targets, curated, _dbsnp, _gnomad = _ch3_inputs()
    dbsnp = {"rs%d" % n: {"chromosome": "1", "position": n, "reference_allele": "G", "alternate_allele": alt,
                          "alternate_alleles": [alt]} for n, alt in ((9000001, "A"), (9000002, "T"))}
    return _mod("build_panel").build(targets, copy.deepcopy(INVENTED_SOURCES), gnomad=_gnomad_rows(), dbsnp=dbsnp,
                                     curated={e["rsid"]: e for e in curated["entries"]})


def _build_refused(label, call, name, field):
    try:
        call()
    except ValueError as exc:
        _require("%s: the message names %s and %s: %s" % (label, name, field, exc),
                 name in str(exc) and field in str(exc))
        return
    raise GateError("%s: preloaded content is built without a refusal" % label)


@gate("V060S1.T-BUILD.preloaded_content_is_refused_without_a_record")
def _tbuild_preloaded():
    for index, field, value in PRELOADED:
        targets = _preloaded(index, field, copy.deepcopy(value))
        _build_refused("entry %d %s" % (index, field), lambda: _ch3_build_of(targets),
                       targets["variants"][index]["rsid"], field)
    for field in ("direction", "frequency", "explanation"):
        _build_refused("an empty %s" % field, lambda: _ch3_build_of(_preloaded(1, field, None)), "rs9000002", field)
    with _gene_registry():
        targets, pgx = _gene_inputs()
        clean = _mod("build_panel").build(targets, [], pgx=pgx)
        _require("the clean gene build passes", sorted(clean["pgx_genes"]) == ["TESTG2"])
        for field in ("explanation", "direction", "frequency"):
            targets, pgx = _gene_inputs()
            pgx["genes"]["TESTG2"][field] = _explanation("example-gene")
            _build_refused("the gene table with %s" % field, lambda: _mod("build_panel").build(targets, [], pgx=pgx),
                           "TESTG2", field)
        targets, pgx = _gene_inputs()
        targets["variants"][0]["explanation"] = _explanation("example-gene")
        _build_refused("a marker of a gene result", lambda: _mod("build_panel").build(targets, [], pgx=pgx),
                       GENE_RSID, "explanation")


@gate("V060S1.T-BUILD.content_inside_the_rows_of_a_gene_table_is_refused")
def _tbuild_gene_rows():
    _takes_content()
    build_panel = _mod("build_panel")
    with _gene_registry(), _build_texts():
        targets, pgx = _gene_inputs()
        pgx["genes"]["TESTG2"]["explanation"] = _explanation("example-gene")
        _require("the approved explanation on the table itself is accepted",
                 build_panel.build(targets, [], pgx=pgx, content=_gene_list()) is not None)
        for rows in ("t7", "pairs"):
            for field in ("explanation", "direction", "frequency"):
                for approved in (None, _gene_list()):
                    targets, pgx = _gene_inputs()
                    pgx["genes"]["TESTG2"][rows][0][field] = _explanation("example-gene")
                    _build_refused("a %s row with %s" % (rows, field),
                                   lambda: build_panel.build(targets, [], pgx=pgx, content=approved), "TESTG2", field)
    content = _content("check_preloaded")
    content.check_preloaded([], {"TESTG2": {"t8": [{"name": "value"}], "topic_id": "explanation"}}, None)
    for label, table in (("a t8 row", {"t8": [{"frequency": None}]}),
                         ("a mapping inside a row", {"t7": [{}, {"note": {"explanation": "x"}}]}),
                         ("a list inside a row", {"pairs": [{"note": [[{"direction": "x"}]]}]})):
        field = next(f for f in ("direction", "frequency", "explanation") if '"%s"' % f in _canon(table))
        _build_refused(label, lambda: content.check_preloaded([], {"TESTG2": table}, None), "TESTG2", field)


def _takes_content():
    build = _mod("build_panel").build
    _require("build accepts an approved list", "content" in inspect.signature(build).parameters)


@gate("V060S1.T-BUILD.preloaded_content_that_the_list_holds_is_accepted")
def _tbuild_accepted():
    _takes_content()
    with _build_texts():
        for index, field, value in PRELOADED:
            targets = _preloaded(index, field, copy.deepcopy(value))
            panel = _build(targets, content=_build_list())
            _require("entry %d keeps its %s" % (index, field), panel["variants"][index][field] == value)
            _require("the other approved fields are written: %r" % _content_of(panel), _content_of(panel) == BUILT)
            _build_refused("the same with an empty list", lambda: _build(targets, content=None),
                           targets["variants"][index]["rsid"], field)
        clean = _build(_ch3_inputs()[0], content=_build_list())
        _require("the clean input gets the approved fields: %r" % _content_of(clean), _content_of(clean) == BUILT)
        with _gene_registry():
            targets, pgx = _gene_inputs()
            pgx["genes"]["TESTG2"]["explanation"] = _explanation("example-gene")
            panel = _mod("build_panel").build(targets, [], pgx=pgx, content=_gene_list())
            _require("the gene table keeps its explanation",
                     panel["pgx_genes"]["TESTG2"]["explanation"] == _explanation("example-gene"))


@gate("V060S1.T-BUILD.preloaded_content_that_differs_from_the_list_is_refused")
def _tbuild_differs():
    _takes_content()
    with _build_texts():
        flipped = _preloaded(1, "direction", dict(DIRECTION, value="lower"))
        _build_refused("a flipped direction", lambda: _build(flipped, content=_build_list()), "rs9000002", "direction")
        other = _preloaded(1, "frequency", copy.deepcopy(CARRIER_FIELD))
        _build_refused("the numbers of another entry", lambda: _build(other, content=_build_list()), "rs9000002",
                       "frequency")
        moved = _build_list()
        moved["entries"][1]["locus"]["position"] += 1
        targets = _preloaded(1, "direction", copy.deepcopy(DIRECTION))
        _require("the unmoved record is accepted", _build(targets, content=_build_list()) is not None)
        _build_refused("a record for another locus", lambda: _build(targets, content=moved), "rs9000002", "locus")
    _build_refused("an unregistered text", lambda: _build(
        _preloaded(1, "explanation", _explanation("example-measure")), content=_build_list()),
        "rs9000002", "explanation")


def _main_on(folder, targets, existing, gnomad=None):
    """(exit code, standard error, the output file's bytes or None) of `build_panel.main`."""
    argv = write_build_inputs(folder, targets=targets)
    if gnomad is not None:
        with open(os.path.join(folder, "gnomad.vcf"), "w", encoding="utf-8") as fh:
            fh.write(gnomad)
    out = os.path.join(folder, "panel.json")
    if os.path.exists(out):
        os.remove(out)
    if existing is not None:
        with open(out, "wb") as fh:
            fh.write(existing)
    code, err = run_build_main(argv + ["-o", out])
    if not os.path.exists(out):
        return code, err, None
    with open(out, "rb") as fh:
        return code, err, fh.read()


@gate("V060S1.T-BUILD.every_preloaded_entry_is_checked")
def _tbuild_every_entry():
    _takes_content()
    with _build_texts():
        targets = _preloaded(0, "explanation", _explanation("example-condition"))
        targets["variants"][1]["direction"] = copy.deepcopy(DIRECTION)
        _require("two approved entries are accepted", _build(targets, content=_build_list()) is not None)
        targets["variants"][1]["direction"]["value"] = "lower"
        _build_refused("the second entry", lambda: _build(targets, content=_build_list()), "rs9000002", "direction")
        targets["variants"][1]["direction"]["value"] = "higher"
        first_only = _build_list(entries=build_records()[:1])
        _build_refused("a second entry without a record", lambda: _build(targets, content=first_only),
                       "rs9000002", "direction")


@gate("V060S1.T-BUILD.the_command_reads_the_shipped_list_only")
def _tbuild_command():
    targets = _preloaded(1, "direction", copy.deepcopy(DIRECTION))
    with _tmp() as folder:
        for existing in (None, b"an older panel\n"):
            code, err, data = _main_on(folder, targets, existing)
            _require("the command refuses and writes nothing: %r %r" % (code, err),
                     code == 1 and data == existing and "direction" in err)
        with _fixed_list(_build_list()), _build_texts():
            code, err, data = _main_on(folder, targets, None)
        _require("with the fixed loader giving the test's list the same input is built: %r %r" % (code, err),
                 code == 0 and json.loads(data)["variants"][1]["direction"] == DIRECTION)


@gate("V060S1.T-BUILD.a_missing_or_unreadable_list_stops_a_clean_build")
def _tbuild_list_file():
    content = _content("LIST_PATH")
    with _tmp() as folder:
        broken = _list_file(folder, "{")
        for label, path in (("missing", os.path.join(folder, "none.json")), ("a folder", folder),
                            ("not JSON", broken)):
            for existing in (None, b"an older panel\n"):
                with _patched(content, "LIST_PATH", path):
                    code, err, data = _main_on(folder, _ch3_inputs()[0], existing)
                _require("%s: exit 1 and nothing written: %r %r" % (label, code, err),
                         code == 1 and data == existing and "content list" in err)
        with _fixed_list(json.loads(EMPTY_LIST_TEXT)):
            code, err, data = _main_on(folder, _ch3_inputs()[0], None)
        _require("the clean build with the empty list gives the bytes of CH-3: %r %r" % (code, err),
                 code == 0 and hashlib.sha256(data).hexdigest() == CH3_PANELS["main"])


# ---------------------------------------------------------------------------------------------------------------
# R316-1: content is refused for a marker that the panel's merge map renames, in either direction. Calls do not change.
# ---------------------------------------------------------------------------------------------------------------
RENAMES = (("the marker is renamed", {"rs9000002": "rs9000008"}),
           ("another rsID is renamed to the marker", {"rs9000008": "rs9000002"}))
NO_RENAME = (("no merge", {}), ("a merge of other rsIDs", {"rs9000008": "rs9000009"}),
             ("a marker merged to itself", {"rs9000002": "rs9000002"}))


def direction_list():
    """An approved list whose one record gives a direction to the trait entry rs9000002."""
    record = {"key": _record()["key"], "locus": _locus(), "direction": copy.deepcopy(DIRECTION)}
    return approved_list(entries=[record], genes={})


@gate("V060S1.T-BUILD.a_renamed_marker_gets_no_content")
def _tbuild_renamed():
    targets = _preloaded(1, "direction", copy.deepcopy(DIRECTION))
    for label, merges in NO_RENAME:
        panel = _build(targets, content=direction_list(), merges=merges)
        _require("%s: the content is built" % label, panel["variants"][1]["direction"] == DIRECTION)
    for label, merges in RENAMES:
        _build_refused(label, lambda: _build(targets, content=direction_list(), merges=merges), "rs9000002", "merged")
        clean = _build(_ch3_inputs()[0], content=None, merges=merges)
        _require("%s: an input without content is built" % label, clean["merges"] == merges)


def _stage2(panel, approved, case="detected"):
    """Stage 2 on an invented panel with the fixed loader giving `approved`."""
    with _fixed_list(approved), _registered():
        return annotated(panel, case)


def _panel_refused(label, call, *items):
    """`call` raises PanelRefused and its message names every item."""
    refused = _mod("annotate").PanelRefused
    try:
        call()
    except refused as exc:
        _require("%s: the message names %r: %s" % (label, items, exc), all(item in str(exc) for item in items))
        return str(exc)
    raise GateError("%s: the panel is accepted" % label)


@gate("V060S1.T-STAGE2.a_renamed_marker_with_content_is_refused")
def _tstage2_renamed():
    for label, merges in NO_RENAME:
        panel = new_type_panel()
        panel["variants"][1]["direction"] = copy.deepcopy(DIRECTION)
        panel["merges"] = merges
        _require("%s: accepted" % label, _stage2(panel, direction_list())["findings"][1]["rsid"] == "rs9000002")
    for label, merges in RENAMES:
        panel = new_type_panel()
        panel["variants"][1]["direction"] = copy.deepcopy(DIRECTION)
        panel["merges"] = merges
        _panel_refused(label, lambda: _stage2(panel, direction_list()), "rs9000002", "direction", "merged")
        bare = new_type_panel()
        bare["merges"] = merges
        plain = _stage2(new_type_panel(), direction_list())
        calls = [(f["rsid"], f["state"], f["call"]) for f in _stage2(bare, direction_list())["findings"]]
        _require("%s: calls do not change for a panel without content" % label,
                 calls == [(f["rsid"], f["state"], f["call"]) for f in plain["findings"]])


def _no_socket():
    """`socket.socket` replaced by a function that fails (sheet 6.1, T-BUILD); the module is taken by name only to
    block it, so this file still imports no network module."""
    def refuse(*_args, **_kwargs):
        raise GateError("the build opens a connection")
    return _patched(_mod("socket"), "socket", refuse)


@gate("V060S1.T-BUILD.the_list_gives_its_fields_to_their_entries")
def _tbuild_fields():
    with _build_texts(), _no_socket():
        clean = _build(_ch3_inputs()[0], content=_build_list(entries=[]))
        _require("a list without a record writes nothing", _content_of(clean) == {"rs9000001": {}, "rs9000002": {}})
        panel = _build(_ch3_inputs()[0], content=_build_list())
        _require("the fields: %r" % _content_of(panel), _content_of(panel) == BUILT)
        _require("nothing else moves", _without_content(panel) == clean)
        with _tmp() as folder, _fixed_list(_build_list()):
            code, err, data = _main_on(folder, _ch3_inputs()[0], None)
        _require("the command builds them: %r %r" % (code, err), code == 0 and _content_of(json.loads(data)) == BUILT)
        sources = json.loads(data)["sources"]
        _require("the list's row follows the rows of the build", sources[-1] == PAYLOAD_ROW and len(sources) > 1
                 and PAYLOAD_ROW not in sources[:-1])
        with _tmp() as folder, _fixed_list(_build_list(entries=[])):
            code, err, data = _main_on(folder, _ch3_inputs()[0], None)
        _require("a list that gives no field adds no row: %r %r" % (code, err),
                 code == 0 and hashlib.sha256(data).hexdigest() == CH3_PANELS["main"])
        _require("the list's row is appended and no row of the build is dropped or changed",
                 sources == json.loads(data)["sources"] + _build_list()["source_rows"])


@gate("V060S1.T-BUILD.a_gene_explanation_stands_in_a_copy_of_its_table")
def _tbuild_gene_explanation():
    build_panel = _mod("build_panel")
    with _gene_registry(), _build_texts():
        targets, pgx = _gene_inputs()
        before = copy.deepcopy(pgx)
        panel = build_panel.build(targets, [], pgx=pgx, content=_gene_list())
        _require("the table holds the explanation",
                 panel["pgx_genes"]["TESTG2"].get("explanation") == _explanation("example-gene"))
        _require("the input is not changed", pgx == before)
        _require("no marker holds a field", not any(_content_of(panel).values()))
        for label, texts in (("unregistered", {}), ("registered to another gene", {
                "example-gene": _text_row("gene", "<gene> is a gene.", {"gene": "TESTG1"})})):
            with _texts(texts):
                _build_refused("a gene text that is %s" % label,
                               lambda: build_panel.build(targets, [], pgx=pgx, content=_gene_list()),
                               "TESTG2", "explanation")
        marker = {"key": {"rsid": GENE_RSID, "effect_allele": "A", "result_type": "pgx_gene", "label": None},
                  "locus": _locus(), "direction": copy.deepcopy(DIRECTION)}
        _build_refused("a record for a marker of a gene result", lambda: build_panel.build(
            targets, [], pgx=pgx, content=approved_list(entries=[marker], genes={})), GENE_RSID, "marker")
    with _build_texts():
        _build_refused("a gene record without its table",
                       lambda: _build(_ch3_inputs()[0], content=_build_list(genes=_gene_list()["genes"])),
                       "TESTG2", "key")


def _command_refused(label, approved, items, targets=None, gnomad=None):
    """`build_panel.main` with the fixed loader giving `approved` ends with 1, names every item and writes nothing."""
    with _tmp() as folder:
        for existing in (None, b"an older panel\n"):
            with _fixed_list(approved):
                code, err, data = _main_on(folder, targets or _ch3_inputs()[0], existing, gnomad=gnomad)
            _require("%s: exit 1, nothing written, names %r: %r %r" % (label, items, code, err),
                     code == 1 and data == existing and all(item in err for item in items))


def _record_changed(index, *path_and_value):
    records = build_records()
    records[index] = _changed(records[index], *path_and_value)
    return _build_list(entries=records)


@gate("V060S1.T-BUILD.a_record_that_does_not_fit_its_entry_stops_the_build")
def _tbuild_unfit():
    with _build_texts():
        records = build_records()
        _command_refused("an unapproved rsID", _record_changed(1, "key", "rsid", "rs9000008"), ("rs9000008", "key"))
        _command_refused("content under another label", _record_changed(1, "key", "label", "Another measure levels"),
                         ("rs9000002", "key"))
        _command_refused("two records for one entry", _build_list(entries=records + [records[1]]),
                         ("rs9000002", "doubled"))
        for part, value in (("position", 9000003), ("reference_allele", "C"), ("alternate_allele", "A"),
                            ("chromosome", "2"), ("strand", "ambiguous")):
            _command_refused("a record for another %s" % part, _record_changed(1, "locus", part, value),
                             ("rs9000002", "locus"))
        _command_refused("direction on a carrier", _record_changed(0, "direction", copy.deepcopy(DIRECTION)),
                         ("rs9000001", "direction"))
        unlevel = build_records()
        del unlevel[1]["explanation"]
        unlevel[1]["key"]["label"] = "Example measure"
        targets = _ch3_inputs()[0]
        targets["variants"][1]["condition"] = "Example measure"
        _command_refused("direction on a label without the word", _build_list(entries=unlevel),
                         ("rs9000002", "direction"), targets=targets)
        _command_refused("a variant id of another allele",
                         _record_changed(1, "frequency_record", "variant_id", "1-9000002-G-C"),
                         ("rs9000002", "allele"))
        reference = build_records()
        reference[1]["key"]["effect_allele"] = "G"
        del reference[1]["direction"], reference[1]["explanation"]
        targets = _ch3_inputs()[0]
        targets["variants"][1]["effect_allele"] = "G"
        _command_refused("a frequency record for a reference effect allele", _build_list(entries=reference),
                         ("rs9000002", "scope"), targets=targets)
        for label, texts in (("unregistered", {}),
                             ("registered to another marker", {"example-measure": _text_row(
                                 "measure", "<label> is a measure.", {"rsid": "rs9000008",
                                                                      "label": "Example measure levels"})})):
            with _texts(dict({k: v for k, v in _build_texts_rows().items() if k != "example-measure"}, **texts)):
                _command_refused("an explanation text that is %s" % label, _build_list(), ("rs9000002", "explanation"))


@gate("V060S1.T-BUILD.the_recorded_frequency_is_checked_against_the_build_input")
def _tbuild_cross_check():
    rows = _ch3_inputs()[3]
    second = "1\t9000002\trs9000002\tG\tT\t.\tPASS\tAF=0.5;DATASET=genome\n"
    _require("the second row of CH-3", rows.endswith(second))

    def row(alt="T", info="AF=0.5;DATASET=genome"):
        return rows.replace(second, "1\t9000002\trs9000002\tG\t%s\t.\tPASS\t%s\n" % (alt, info))
    swapped = _record_changed(1, "frequency_record", "historical_dataset", "exome")
    swapped["entries"][1]["frequency_record"]["exome"]["af"] = "0.5"
    with _build_texts():
        for label, approved, gnomad, item in (
                ("no row for the entry", _build_list(), rows.replace(second, ""), "gnomad-row"),
                ("a row without a frequency", _build_list(), row(info="DATASET=genome"), "gnomad-row"),
                ("a wrong alternate", _build_list(), row(alt="C"), "alternate"),
                ("the wrong dataset", _build_list(), row(info="AF=0.5;DATASET=exome"), "dataset"),
                ("a row that names no dataset", _build_list(), row(info="AF=0.5"), "dataset"),
                ("an unknown dataset name", _build_list(), row(info="AF=0.5;DATASET=both"), "dataset"),
                ("swapped datasets with equal text", swapped, None, "dataset"),
                ("a changed value", _build_list(), row(info="AF=0.4;DATASET=genome"), "frequency"),
                ("two decimal texts of one binary number", _build_list(),
                 row(info="AF=0.50000000000000000000001;DATASET=genome"), "frequency"),
                ("no historical record", _record_changed(1, "frequency_record", "genome", {"found": False}), None,
                 "historical-record")):
            _command_refused(label, approved, ("rs9000002", item), gnomad=gnomad)
        with _tmp() as folder, _fixed_list(_build_list()):
            code, err, data = _main_on(folder, _ch3_inputs()[0], None,
                                       gnomad=row(info="AF=5e-1;DATASET=genome"))
        _require("other digits of one decimal are equal: %r %r" % (code, err), code == 0)
        _require("the built value is today's number",
                 [v["gnomad_af"] for v in json.loads(data)["variants"]] == [0.25, 0.5])


@gate("V060S1.T-BUILD.a_row_with_two_dataset_keys_is_refused")
def _tbuild_two_dataset_keys():
    rows = _ch3_inputs()[3]
    single = "AF=0.5;DATASET=genome"
    _require("the historical row names one dataset", rows.count(single) == 1)
    with _build_texts():
        with _tmp() as folder, _fixed_list(_build_list()):
            code, err, data = _main_on(folder, _ch3_inputs()[0], None, gnomad=rows)
        _require("one key is accepted: %r %r" % (code, err),
                 code == 0 and "frequency" in json.loads(data)["variants"][1])
        for label, info in (("the other dataset second", single + ";DATASET=exome"),
                            ("the other dataset first", "DATASET=exome;" + single),
                            ("the same dataset twice", single + ";DATASET=genome"),
                            ("a bare key first", "DATASET;" + single),
                            ("a bare key second", single + ";DATASET"),
                            ("an empty value alone", "AF=0.5;DATASET=")):
            _command_refused(label, _build_list(), ("rs9000002", "dataset"), gnomad=rows.replace(single, info))
        # neighbors of the key: only a key that is exactly DATASET names a dataset
        for label, info in (("a longer key", single + ";DATASETS=exome"),
                            ("a key with a prefix", "XDATASET=exome;" + single),
                            ("another case", single + ";dataset=exome")):
            with _tmp() as folder, _fixed_list(_build_list()):
                code, err, data = _main_on(folder, _ch3_inputs()[0], None, gnomad=rows.replace(single, info))
            _require("%s beside the key is accepted: %r %r" % (label, code, err),
                     code == 0 and "frequency" in json.loads(data)["variants"][1])


@gate("V060S1.T-BUILD.a_list_or_object_as_label_or_effect_allele_is_refused")
def _tbuild_nested_key_value():
    with _build_texts():
        for part in ("condition", "effect_allele"):
            for value in (["Example"], {"name": "Example"}):
                targets = _ch3_inputs()[0]
                targets["variants"][1][part] = value
                _command_refused("%s as %s" % (part, type(value).__name__), _build_list(), ("rs9000002", part),
                                 targets=targets)
                _build_refused("%s as %s, the library call" % (part, type(value).__name__),
                               lambda: _build(targets, content=_build_list()), "rs9000002", part)
                with _tmp() as folder, _fixed_list(_build_list()):  # a ClinVar file is read before the build
                    clinvar = os.path.join(folder, "clinvar.tsv")
                    with open(clinvar, "w", encoding="utf-8") as fh:
                        fh.write("RS# (dbSNP)\tAssembly\tClinicalSignificance\tReviewStatus\tPhenotypeList\n"
                                 "9000002\tGRCh37\tBenign\tcriteria provided, single submitter\tExample\n")
                    out = os.path.join(folder, "panel.json")
                    code, err = run_build_main(write_build_inputs(folder, targets=targets)
                                               + ["--clinvar", clinvar, "-o", out])
                    _require("with ClinVar: exit 1, nothing written: %r %r" % (code, err),
                             code == 1 and not os.path.exists(out) and "rs9000002" in err and part in err)


@contextlib.contextmanager
def _list_watch(path):
    """The fixed list is the file at `path`. Yields what the block did with it: the calls of the fixed loader and
    every open of the fixed path, through `open` or through `io.open` (which pathlib uses)."""
    import builtins
    import io
    content = _content("load_list", "LIST_PATH")
    real_load, real_open, real_io_open = content.load_list, builtins.open, io.open
    seen, fixed = [], os.path.realpath(path)

    def load_list(path=None):
        if path is None:
            seen.append("load")
        return real_load(path)

    def watched(opener):
        def opened(file, *args, **kwargs):
            if isinstance(file, (str, os.PathLike)) and os.path.realpath(file) == fixed:
                seen.append("open")
            return opener(file, *args, **kwargs)
        return opened
    with _patched(content, "LIST_PATH", path), _patched(content, "load_list", load_list), \
            _patched(builtins, "open", watched(real_open)), _patched(io, "open", watched(real_io_open)):
        yield seen


def _legacy_targets():
    """The invented targets without any `result_type`: the format before the result types."""
    targets = _ch3_inputs()[0]
    for target in targets["variants"]:
        del target["result_type"]
    return targets


@gate("V060S2.T-Q8.a_legacy_build_never_opens_the_list")
def _tq8_legacy():
    with _build_texts(), _tmp() as folder:
        empty, filled = os.path.join(folder, "empty.json"), os.path.join(folder, "filled.json")
        for path, text in ((empty, EMPTY_LIST_TEXT), (filled, json.dumps(_build_list()))):
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(text)
        broken = os.path.join(folder, "broken.json")
        with open(broken, "w", encoding="utf-8") as fh:
            fh.write("{")
        with _patched(_content("LIST_PATH"), "LIST_PATH", empty):
            code, err, expected = _main_on(folder, _legacy_targets(), None)
        _require("the legacy build with the empty list: %r %r" % (code, err), code == 0)
        # the control of the watcher: a read through pathlib is seen, once
        with _list_watch(filled) as seen:
            pathlib.Path(filled).read_bytes()
        _require("the watcher misses a read through pathlib: %r" % seen, seen == ["open"])
        for label, path in (("a filled list", filled), ("the empty list", empty),
                            ("no list file", os.path.join(folder, "none.json")), ("a folder", folder),
                            ("a broken list", broken)):
            for existing in (None, b"an older panel\n"):
                with _list_watch(path) as seen:
                    code, err, data = _main_on(folder, _legacy_targets(), existing)
                _require("%s: exit 0 and the same bytes: %r %r" % (label, code, err), code == 0 and data == expected)
                _require("%s: the list is not read and not opened: %r" % (label, seen), seen == [])
        targets = _legacy_targets()
        targets["variants"][1]["direction"] = copy.deepcopy(DIRECTION)
        for existing in (None, b"an older panel\n"):
            with _list_watch(filled) as seen:
                code, err, data = _main_on(folder, targets, existing)
            _require("a carried field is refused and nothing is written: %r %r" % (code, err),
                     code == 1 and data == existing and "rs9000002: direction" in err)
            _require("the list is not read for the refusal: %r" % seen, seen == [])


@gate("V060S2.T-Q8.a_release_build_reads_the_list_and_refuses_an_unmatched_record")
def _tq8_release():
    mixed = _ch3_inputs()[0]
    del mixed["variants"][0]["result_type"]  # the second target alone declares a result type
    fewer = _ch3_inputs()[0]
    del fewer["variants"][1]
    with _build_texts(), _tmp() as folder:
        filled = os.path.join(folder, "filled.json")
        with open(filled, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(_build_list()))
        for label, targets, name in (("a mixed file", mixed, "rs9000001"),
                                     ("targets that lack an entry", fewer, "rs9000002")):
            for existing in (None, b"an older panel\n"):
                with _list_watch(filled) as seen:
                    code, err, data = _main_on(folder, targets, existing)
                _require("%s: refused and nothing written: %r %r" % (label, code, err),
                         code == 1 and data == existing and "%s: the key of a record matches no entry" % name in err)
                _require("%s: the list is read once: %r" % (label, seen), seen == ["load", "open"])


@gate("V060S1.T-BUILD.too_little_comparable_data_gives_no_field_and_no_error")
def _tbuild_no_field():
    def one_group():
        empty = {code: {"ac": 0, "an": 0} for code in EXOME_GROUPS}
        records = build_records()
        record = records[1]["frequency_record"]
        record["exome"]["groups"] = dict(empty, afr={"ac": 1, "an": 600})
        record["genome"]["groups"] = {code: {"ac": 0, "an": 0} for code in GENOME_GROUPS}
        return _build_list(entries=records)
    base = build_records()[1]["frequency_record"]
    cases = (("one counted group", one_group()),
             ("the other dataset without the variant",
              _record_changed(1, "frequency_record", "exome", {"found": False})),
             ("a filter", _record_changed(1, "frequency_record", "exome", "filters", ["RF"])),
             ("another group set", _record_changed(1, "frequency_record", "genome", "groups", "sas",
                                                   {"ac": 1, "an": 600})),
             ("group sums above the overall number", _record_changed(1, "frequency_record", "genome", "an",
                                                                     base["genome"]["an"] - 100)))
    with _build_texts():
        for label, approved in cases:
            got = _content_of(_build(_ch3_inputs()[0], content=approved))
            _require("%s: %r" % (label, sorted(got["rs9000002"])),
                     sorted(got["rs9000002"]) == ["direction", "explanation"] and got["rs9000001"] == BUILT["rs9000001"])
        got = _content_of(_build(_ch3_inputs()[0], content=_build_list(capture=dict(CAPTURE, disjoint_samples=None))))
        _require("without the capture statement no entry gets a frequency",
                 sorted(got["rs9000001"]) == ["explanation"]
                 and sorted(got["rs9000002"]) == ["direction", "explanation"])


# ---------------------------------------------------------------------------------------------------------------
# B1: schema 1.4.0 (RD-70, RD-72, RD-73). These gates need the schema package; without it each is reported as a skip.
# ---------------------------------------------------------------------------------------------------------------
S1_SCHEMA_ADDITIONS_SHA256 = "f0516a611c4c003676b021b9770c2a1e2f9440a4da901efb42704dd7042f8170"
SCHEMA_GATES = []


def schema_gate(name):
    def deco(fn):
        SCHEMA_GATES.append((name, fn))
        return fn
    return deco


def _findings_schema():
    return json.loads(_read("schema/findings.schema.json"))


def _schema_errors(doc):
    import jsonschema
    schema = _findings_schema()
    jsonschema.Draft202012Validator.check_schema(schema)
    return [error.message for error in jsonschema.Draft202012Validator(schema).iter_errors(doc)]


def _valid(label, doc, want=True):
    errors = _schema_errors(doc)
    _require("%s: %s: %r" % (label, "refused" if want else "accepted", errors[:2]), (errors == []) is want)


def additions_1_4_0(schema):
    """Exactly what `strip_1_4_0` removes, so that the older digests and this pin together cover the whole schema."""
    finding = schema["$defs"]["finding"]

    def ours(conditionals):
        return [c for c in conditionals if str(c.get("description", "")).startswith("RD-")]
    return {"schema_version": schema["properties"]["schema_version"],
            "build_field_versions": schema["allOf"][0]["if"]["properties"]["schema_version"],
            "new_type_consequence": schema["allOf"][1]["then"],
            "document_conditionals": ours(schema["allOf"]),
            "defs": {name: schema["$defs"].get(name) for name in CONTENT_DEFS},
            "finding_properties": {name: finding["properties"].get(name) for name in CONTENT_PROPERTIES},
            "finding_conditionals": ours(finding["allOf"])}


@gate("V060S1.T-SCHEMA.the_additions_are_pinned")
def _tschema_pin():
    got = _sha(additions_1_4_0(_findings_schema()))
    _require("the 1.4.0 additions: %s" % got, got == S1_SCHEMA_ADDITIONS_SHA256)
    _require("without them the schema is the base one", _sha(strip_1_4_0(_findings_schema())) == CH6_BASE_SCHEMA)


@schema_gate("V060S1.T-SCHEMA.one_shape_table_for_the_schema_and_check_shape")
def _tschema_shape():
    content = _content("check_shape")
    accept, reject = shape_table()
    _twin, base = approved_pair()
    _valid("the approved document", base)
    for want, cases in ((True, accept), (False, reject)):
        for name, value in cases:
            doc = copy.deepcopy(base)
            doc["findings"][1][name] = copy.deepcopy(value)
            _valid("schema, %s %r" % (name, value), doc, want)
            _require("check_shape, %s %r" % (name, value), content.check_shape(name, value) is want)


@schema_gate("V060S1.T-SCHEMA.the_version_matrix")
def _tschema_version():
    twin, doc = approved_pair()
    _valid("content in 1.4.0", doc)
    _valid("a new type without content in 1.3.0", twin)
    for value in ("1.0.0", "1.1.0", "1.2.0", "1.3.0", "9.9.9", REMOVE):
        _valid("content in version %r" % (value if value is not REMOVE else "missing"),
               _changed(doc, "schema_version", value), False)
    for field in SENTINEL_FIELDS:
        one = copy.deepcopy(twin)
        one["findings"][1][field] = copy.deepcopy(doc["findings"][1][field])
        _valid("%s alone in 1.3.0" % field, one, False)
        _valid("%s alone in 1.4.0" % field, dict(one, schema_version="1.4.0"))
    for keys in (("input_build",), ("build_basis",), ("input_build", "build_basis")):
        bare = copy.deepcopy(doc)
        for key in keys:
            del bare["provenance"][key]
        _valid("1.4.0 without %s" % ", ".join(keys), bare, False)
    _valid("1.4.0 without content", dict(twin, schema_version="1.4.0"), False)
    _valid("1.4.0 with no finding", dict(doc, findings=[]), False)
    _valid("1.3.0 with no finding", dict(doc, findings=[], schema_version="1.3.0"), False)
    _valid("1.2.0 with no finding", dict(doc, findings=[], schema_version="1.2.0"))
    old = dict(twin, schema_version="1.2.0", findings=[f for f in twin["findings"]
                                                        if f["result_type"] != "discussion_prompt"])
    _valid("no new type and no content in 1.2.0", old)
    plain = copy.deepcopy(old)
    plain["schema_version"] = "1.0.0"
    del plain["provenance"]["input_build"], plain["provenance"]["build_basis"]
    _valid("1.0.0 without the build fields", plain)
    carrying = dict(old, schema_version="1.4.0", findings=copy.deepcopy(old["findings"]))
    carrying["findings"][1]["direction"] = copy.deepcopy(DIRECTION)
    _valid("content without a new type in 1.4.0", carrying)


@schema_gate("V060S1.T-SCHEMA.scope_of_each_field")
def _tschema_scope():
    _twin, doc = approved_pair()
    frequency = doc["findings"][1]["frequency"]

    def finding(index, **changes):
        out = copy.deepcopy(doc)
        for key, value in changes.items():
            if value is REMOVE:
                out["findings"][index].pop(key, None)
            else:
                out["findings"][index][key] = value
        return out
    _valid("direction on a carrier finding", finding(0, direction=copy.deepcopy(DIRECTION)), False)
    _valid("an explanation on a finding without a result type",
           finding(1, result_type=REMOVE, direction=REMOVE, frequency=REMOVE), False)
    for label, changes in (("no rsid", {"rsid": None}), ("chromosome X", {"chromosome": "X"}),
                           ("chromosome PAR", {"chromosome": "PAR"}), ("no effect allele", {"effect_allele": REMOVE}),
                           ("the reference effect allele", {"effect_allele_is_reference": True}),
                           ("no result type", {"result_type": REMOVE, "direction": REMOVE,
                                               "explanation": REMOVE})):
        _valid("frequency with %s" % label, finding(1, **changes), False)
    for kind in ("carrier_status", "risk_association"):
        _valid("frequency on %s" % kind, finding(1, result_type=kind, direction=REMOVE))
    _valid("frequency on chromosome 22", finding(1, chromosome="22"))
    prompt = finding(2, frequency=copy.deepcopy(frequency))
    _valid("frequency on a discussion prompt", prompt, False)
    _valid("an explanation on a discussion prompt", finding(2, explanation=_explanation("example-measure")))


@schema_gate("V060S1.T-SCHEMA.the_strand_of_a_frequency_in_every_call_state")
def _tschema_strand():
    for state in ("called", "no_call", "uninterpretable", "not_applicable"):
        for strand in ("forward", "resolved", "ambiguous", None):
            call = {"state": state} if strand is None else {"state": state, "strand": strand}
            accepted = strand == "forward" or (strand is None and state == "not_applicable")
            doc = _with_frequency(lambda f, c=call: f.update(call=c))
            _valid("%s with strand %r" % (state, strand), doc, accepted)
            doc["findings"][1].pop("frequency")
            _valid("%s with strand %r and no frequency" % (state, strand), doc)


# ---------------------------------------------------------------------------------------------------------------
# B3: stage 2 checks the content of the panel it reads, copies it into the findings and declares 1.4.0.
# ---------------------------------------------------------------------------------------------------------------
def content_panel():
    """`new_type_panel` with the fields `approved_list` gives, and the list's source row, as a build writes them."""
    panel = new_type_panel()
    for v in panel["variants"]:
        v.update(copy.deepcopy(BUILT.get(v["rsid"], {})))
    panel["sources"].append(dict(PAYLOAD_ROW))
    return panel


def _with_texts_and_list(approved=None):
    """A context: the texts of the list in the registry and the fixed loader giving the list."""
    @contextlib.contextmanager
    def both():
        with _texts(list_texts()), _fixed_list(approved or approved_list()), _registered():
            yield
    return both()


def _fields_of(finding):
    return {f: finding[f] for f in ("direction", "frequency", "explanation") if f in finding}


def _raw_with(panel, alleles, rows=()):
    """A raw file with the given allele pair per rsID of the panel (no row where an rsID is absent) and more rows."""
    lines = _raw_text(panel, "not_covered").split("\n")[:5]
    for v in panel["variants"]:
        if v["rsid"] in alleles:
            lines.append("%s\t%s\t%s\t%s\t%s" % ((v["rsid"], v["chromosome"], v["position"]) + alleles[v["rsid"]]))
    lines += ["%s\t%s\t%s\t%s\t%s" % row for row in rows]
    lines.append("rs9000999\t2\t9000999\tA\tA")
    return "\n".join(lines) + "\n"


def _annotate_text(panel, text, **kwargs):
    with _tmp() as folder:
        raw = os.path.join(folder, "raw.txt")
        with open(raw, "w", encoding="utf-8") as fh:
            fh.write(text)
        return _mod("annotate").build_findings(raw, panel, {}, **kwargs)


def _takes_approved():
    build_findings = _mod("annotate").build_findings
    _require("build_findings accepts an approved list", "approved" in inspect.signature(build_findings).parameters)


CARRIER_AND_TRAIT = [BUILT["rs9000001"], BUILT["rs9000002"], {}]


@gate("V060S1.T-STAGE2.every_state_and_genotype_carries_the_same_fields")
def _tstage2_states():
    panel = content_panel()
    ref_alt = {v["rsid"]: (v["reference_allele"], v["effect_allele"]) for v in panel["variants"]}
    cases = (("detected", ref_alt, "detected"),
             ("other genotype", {r: (a, a) for r, (_g, a) in ref_alt.items()}, "detected"),
             ("reference", {r: ("G", "G") for r in ref_alt}, "covered_reference"),
             ("no call", {r: ("0", "0") for r in ref_alt}, "covered_nocall"),
             ("other letters", {r: ("C", "C") for r in ref_alt}, "covered_uninterpretable"),
             ("absent", {}, "not_covered"))
    with _with_texts_and_list():
        for label, alleles, state in cases:
            doc = _annotate_text(content_panel(), _raw_with(panel, alleles))
            _require("%s: state %s" % (label, doc["findings"][1]["state"]), doc["findings"][1]["state"] == state)
            _require("%s: %r" % (label, [_fields_of(f) for f in doc["findings"]]),
                     [_fields_of(f) for f in doc["findings"]] == CARRIER_AND_TRAIT)
            _require("%s: version %s" % (label, doc["schema_version"]), doc["schema_version"] == "1.4.0")
        unmeasurable = content_panel()
        unmeasurable["variants"][1]["assayability"] = "not_assayable"
        doc = _annotate_text(unmeasurable, _raw_with(panel, ref_alt))
        _require("not assayable", doc["findings"][1]["state"] == "not_assayable"
                 and _fields_of(doc["findings"][1]) == BUILT["rs9000002"])
        matched = _annotate_text(content_panel(), _raw_with(panel, {}, rows=[("rs9000777", "1", 9000002, "G", "T")]))
        trait = matched["findings"][1]
        _require("matched by position: the fields of the locus", trait["state"] == "detected"
                 and _fields_of(trait) == BUILT["rs9000002"]
                 and (trait["chromosome"], trait["position"]) == ("1", 9000002))
        source = content_panel()
        doc = _annotate_text(source, _raw_with(panel, ref_alt))
        doc["findings"][1]["direction"]["source_ids"].append("pmid:1")
        _require("the finding holds a copy", source["variants"][1]["direction"] == DIRECTION)
    for index, finding in enumerate(doc["findings"]):
        _require("the sources hold the list's row", doc["provenance"]["annotation_snapshots"][-1] == PAYLOAD_ROW)


@schema_gate("V060S1.T-STAGE2.the_output_is_schema_valid_and_passes_rule_r13")
def _tstage2_schema():
    with _with_texts_and_list():
        for case in RAW_CASES:
            doc = annotated(content_panel(), case)
            _require("%s: the document holds content" % case, doc["schema_version"] == "1.4.0")
            _valid("the %s document" % case, doc)
            report = _template(doc, approved=approved_list())
            errors = _validate(doc, report, approved=approved_list())
            _require("%s: the validator: %r" % (case, errors[:3]), errors == [])


@gate("V060S1.T-STAGE2.version_of_documents_without_content")
def _tstage2_versions():
    with _with_texts_and_list():
        for label, panel, version in (("a new type", new_type_panel(), "1.3.0"), ("release format", trait_panel(), "1.2.0")):
            doc = annotated(panel)
            _require("%s: %s" % (label, doc["schema_version"]), doc["schema_version"] == version)
            _require("%s: no field" % label, not any(map(_fields_of, doc["findings"])))
        with open(os.path.join(ROOT, "data", "panel.sample.json"), encoding="utf-8") as fh:
            legacy = _mod("annotate").build_findings(os.path.join(ROOT, "fixtures", "raw.sample.txt"), json.load(fh))
        _require("legacy 1.1.0", legacy["schema_version"] == "1.1.0")


@gate("V060S1.T-STAGE2.a_gene_result_carries_its_explanation_in_every_state")
def _tstage2_gene():
    tc = _mod("test_contracts")
    markers = [tc.s2r7_marker("rs9000801", "TESTG1"), tc.s2r7_marker("rs9000803", "TESTG1")]
    table = tc.s2r7_gene_table("TESTG1", [tc.s2r7_t7("TESTG1", "rs9000801", "*2"),
                                          tc.s2r7_t7("TESTG1", "rs9000803", "*3")])
    table["explanation"] = _explanation("example-gene")
    cases = (("detected", {m["rsid"]: ("G", "A") for m in markers}), ("reference", {m["rsid"]: ("G", "G") for m in markers}),
             ("no call", {m["rsid"]: ("0", "0") for m in markers}),
             ("other letters", {m["rsid"]: ("C", "C") for m in markers}), ("absent", {}))
    states = set()
    with _with_texts_and_list(), tc.s2r7_registry():
        for order in (markers, list(reversed(markers))):
            panel = {"variants": copy.deepcopy(order), "genome_build": "GRCh37", "sources": [],
                     "pgx_genes": {"TESTG1": copy.deepcopy(table)}}
            for label, alleles in cases:
                doc = _annotate_text(copy.deepcopy(panel), _raw_with(panel, alleles))
                (finding,) = doc["findings"]
                states.add(finding["state"])
                _require("%s: %r" % (label, _fields_of(finding)),
                         _fields_of(finding) == {"explanation": _explanation("example-gene")})
                _require("%s: version %s" % (label, doc["schema_version"]), doc["schema_version"] == "1.4.0")
        del panel["pgx_genes"]["TESTG1"]["explanation"]
        doc = _annotate_text(panel, _raw_with(panel, cases[0][1]))
        _require("without it 1.3.0", doc["schema_version"] == "1.3.0" and not _fields_of(doc["findings"][0]))
        _require("five states were read: %r" % sorted(states), len(states) >= 4 and "detected" in states
                 and "not_covered" in states)
        for label, place in (("a marker of the gene result", lambda p: p["variants"][0]),
                             ("a row of the gene table", lambda p: p["pgx_genes"]["TESTG1"]["t7"][0])):
            bad = {"variants": copy.deepcopy(markers), "genome_build": "GRCh37", "sources": [],
                   "pgx_genes": {"TESTG1": copy.deepcopy(table)}}
            place(bad)["explanation"] = _explanation("example-gene")
            _panel_refused(label, lambda: _annotate_text(bad, _raw_with(bad, {})), "explanation")
        only_row = {"variants": copy.deepcopy(markers), "genome_build": "GRCh37", "sources": [],
                    "pgx_genes": {"TESTG1": {k: copy.deepcopy(v) for k, v in table.items() if k != "explanation"}}}
        only_row["pgx_genes"]["TESTG1"]["t7"][0]["explanation"] = _explanation("example-gene")
        _panel_refused("a field in a row and nowhere else", lambda: _annotate_text(only_row, _raw_with(only_row, {})),
                       "TESTG1", "explanation", "in a row")
        flawed = {"variants": copy.deepcopy(markers), "genome_build": "GRCh37", "sources": [],
                  "pgx_genes": {"TESTG1": dict(copy.deepcopy(table), explanation=_explanation("example-measure"))}}
        _panel_refused("another text on the table", lambda: _annotate_text(flawed, _raw_with(flawed, {})),
                       "TESTG1", "explanation")


def _stage2_main(panel, existing):
    """(exit code, standard error, output bytes or None) of `annotate.main` on the panel and a detected raw file."""
    with _tmp() as folder:
        raw, path, out = (os.path.join(folder, n) for n in ("raw.txt", "panel.json", "findings.json"))
        with open(raw, "w", encoding="utf-8") as fh:
            fh.write(_raw_text(new_type_panel(), "detected"))
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(panel, fh)
        if existing is not None:
            with open(out, "wb") as fh:
                fh.write(existing)
        import io
        stdout, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(err):
            code = _mod("annotate").main([raw, path, "-o", out])
        data = None
        if os.path.exists(out):
            with open(out, "rb") as fh:
                data = fh.read()
    return code, err.getvalue(), data


@gate("V060S1.T-STAGE2.a_panel_changed_after_the_build_is_refused")
def _tstage2_same_key():
    with _with_texts_and_list():
        code, err, data = _stage2_main(content_panel(), None)
        _require("the unchanged panel: %r %r" % (code, err), code == 0 and data is not None)
        for key, value in (("position", 9000003), ("alternate_allele", "A"), ("reference_allele", "C"),
                           ("strand", "ambiguous"), ("chromosome", "2")):
            panel = content_panel()
            panel["variants"][1][key] = value
            for existing in (None, b"older findings\n"):
                code, err, data = _stage2_main(panel, existing)
                _require("a changed %s: exit 2, nothing written: %r %r" % (key, code, err),
                         code == 2 and data == existing and all(s in err for s in (
                             "rs9000002", "direction", "locus", "build the panel again")))


@gate("V060S1.T-STAGE2.the_shipped_list_is_read_and_only_when_content_is_there")
def _tstage2_shipped():
    content = _content("LIST_PATH")
    with _texts(list_texts()), _registered():
        for existing in (None, b"older findings\n"):
            code, err, data = _stage2_main(content_panel(), existing)
            _require("the empty shipped list refuses the content: %r %r" % (code, err),
                     code == 2 and data == existing and "rs9000001" in err)
        with _tmp() as folder:
            with _patched(content, "LIST_PATH", os.path.join(folder, "none.json")):
                code, err, data = _stage2_main(content_panel(), None)
                _require("a missing list refuses: %r %r" % (code, err), code == 2 and data is None
                         and "content list" in err)
                code, _err, data = _stage2_main(new_type_panel(), None)
                _require("a panel without content does not read the list", code == 0 and data is not None)


@gate("V060S1.T-STAGE2.a_panel_with_fewer_fields_than_the_list_is_accepted")
def _tstage2_older_panel():
    _takes_approved()
    with _texts(list_texts()), _registered():
        panel = content_panel()
        del panel["variants"][1]["frequency"], panel["variants"][0]["explanation"]
        doc = annotated(panel, approved=approved_list())
        _require("the fields of the panel only: %r" % [sorted(_fields_of(f)) for f in doc["findings"]],
                 [sorted(_fields_of(f)) for f in doc["findings"]]
                 == [["frequency"], ["direction", "explanation"], []])
        _panel_refused("the list given as an argument is the one asked",
                       lambda: annotated(panel, approved=approved_list(entries=[])), "rs9000001", "frequency")


@gate("V060S1.T-APPROVED.stage_2_five_cases")
def _tapproved_stage2():
    with _with_texts_and_list():
        _require("the accepted twin", annotated(content_panel())["schema_version"] == "1.4.0")
        flipped = content_panel()
        flipped["variants"][1]["direction"]["value"] = "lower"
        other_sources = content_panel()
        other_sources["variants"][1]["explanation"]["source_ids"] = ["pmid:990000009"]
        other_numbers = content_panel()
        other_numbers["variants"][1]["frequency"].update(groups=copy.deepcopy(CARRIER_GROUPS), high="1.9%")
        unapproved = content_panel()
        unapproved["variants"][1]["rsid"] = "rs9000008"
        relabeled = content_panel()
        relabeled["variants"][1]["condition"] = "Another measure levels"
        for label, panel, items in (("a flipped direction", flipped, ("rs9000002", "direction")),
                                    ("the source ids of another entry", other_sources, ("rs9000002", "explanation")),
                                    ("the group numbers of another entry", other_numbers, ("rs9000002", "frequency")),
                                    ("an unapproved rsID", unapproved, ("rs9000008", "direction")),
                                    ("content under another label", relabeled, ("rs9000002", "direction"))):
            message = _panel_refused(label, lambda: annotated(panel), *items)
            _require("%s: the message holds a value: %s" % (label, message),
                     not re.search(r"pmid|gnomad|1\.4%|1800|levels", message))


@gate("V060RV.projection_puts_back_only_the_stamp_of_this_release")
def _v060rv_projection_stamp():
    helper = _helper()
    _require("the two stamps", (helper.STAMP_OF_060, helper.STAMP_BEFORE_060) == ("0.6.0", "0.5.1"))
    with _with_texts_and_list():
        for label, panel in (("content", content_panel()), ("no content", new_type_panel())):
            doc = annotated(panel)
            for stamp, want in (("0.6.0", "0.5.1"), ("0.5.1", "0.5.1"), ("0.0.0", "0.0.0"), ("9.9.9", "9.9.9")):
                doc["provenance"]["pipeline_version"] = stamp
                before = copy.deepcopy(doc)
                got = helper.project_findings(doc, rows=[PAYLOAD_ROW])
                _require("%s %s: the projected stamp" % (label, stamp), got["provenance"]["pipeline_version"] == want)
                _require("%s %s: the input is not changed" % (label, stamp), doc == before)
                restored = helper.restore_stamp(doc)
                _require("%s %s: restore_stamp changes the stamp only" % (label, stamp),
                         restored == dict(before, provenance=dict(before["provenance"], pipeline_version=want))
                         and doc == before)


@gate("V060S1.T-PROJ.real_annotator_output_projects_to_the_twin")
def _tproj_real():
    helper = _helper()
    with _with_texts_and_list():
        for case in RAW_CASES:
            doc = annotated(content_panel(), case)
            twin = annotated(new_type_panel(), case)
            _require("%s: the document holds content" % case, doc["schema_version"] == "1.4.0")
            got = helper.project_findings(doc, rows=[PAYLOAD_ROW])
            _require("%s: not the twin's bytes" % case, json.dumps(got) == json.dumps(twin))


@gate("V060S1.T-PAYLOAD.real_annotator_output")
def _tpayload_real():
    with _with_texts_and_list():
        doc, twin = annotated(content_panel()), annotated(new_type_panel())
        _require("the document holds content", doc["schema_version"] == "1.4.0")
        for label, extra in ENDPOINTS:
            mine, base = stage3_run(doc, ["--mode", "full"] + extra), stage3_run(twin, ["--mode", "full"] + extra)
            _require("%s: requests" % label, len(mine["requests"]) == len(base["requests"]) > 1)
            got = [[(m["role"], normalized(m["content"], mine, True)) for m in r] for r in mine["requests"]]
            want = [[(m["role"], normalized(m["content"], base, False)) for m in r] for r in base["requests"]]
            _require("%s: a request differs outside the three places" % label, got == want)


# ---------------------------------------------------------------------------------------------------------------
# Gaps found by the S1b code reviews: each case fails when the named part of a check is taken out.
# ---------------------------------------------------------------------------------------------------------------
def _one_part(part):
    """The trait record with one of its three parts."""
    return {k: v for k, v in build_records()[1].items() if k in ("key", "locus", part)}


PARTS = (("direction", "direction"), ("explanation", "explanation"), ("frequency", "frequency_record"))


@gate("V060S1.T-BUILD.a_renamed_marker_gets_no_field_from_the_list")
def _tbuild_renamed_from_list():
    with _build_texts():
        for field, part in PARTS:
            approved = _build_list(entries=[_one_part(part)])
            for label, merges in NO_RENAME:
                got = _content_of(_build(_ch3_inputs()[0], content=approved, merges=merges))
                _require("%s, %s: built" % (field, label), got["rs9000002"] == {field: BUILT["rs9000002"][field]})
            for label, merges in RENAMES:  # the input holds no field: the list alone gives it
                _build_refused("%s, %s" % (field, label),
                               lambda: _build(_ch3_inputs()[0], content=approved, merges=merges), "rs9000002", "merged")


@gate("V060S1.T-STAGE2.a_renamed_marker_is_refused_for_each_field")
def _tstage2_renamed_each_field():
    with _with_texts_and_list():
        for field, _part in PARTS:
            panel = new_type_panel()
            panel["variants"][1][field] = copy.deepcopy(BUILT["rs9000002"][field])
            _require("%s: accepted" % field, _fields_of(annotated(panel)["findings"][1]) == {
                field: BUILT["rs9000002"][field]})
            for label, merges in RENAMES:
                panel["merges"] = merges
                _panel_refused("%s, %s" % (field, label), lambda: annotated(panel), "rs9000002", field, "merged")


@gate("V060S1.T-STAGE2.content_on_a_later_entry_alone_declares_1_4_0")
def _tstage2_version_later():
    with _with_texts_and_list():
        panel = new_type_panel()
        panel["variants"][1]["direction"] = copy.deepcopy(DIRECTION)
        _require("1.4.0", annotated(panel)["schema_version"] == "1.4.0")


@gate("V060S1.T-STAGE2.a_registered_gene_text_without_a_record_is_refused")
def _tstage2_gene_without_record():
    tc = _mod("test_contracts")
    table = tc.s2r7_gene_table("TESTG1", [tc.s2r7_t7("TESTG1", "rs9000801", "*2")])
    table["explanation"] = _explanation("example-gene")
    panel = {"variants": [tc.s2r7_marker("rs9000801", "TESTG1")], "genome_build": "GRCh37", "sources": [],
             "pgx_genes": {"TESTG1": table}}
    raw = _raw_with(panel, {})
    with _with_texts_and_list(), tc.s2r7_registry():
        _require("with its record", _annotate_text(panel, raw)["schema_version"] == "1.4.0")
    with _with_texts_and_list(approved_list(genes={})), tc.s2r7_registry():
        _panel_refused("without its record", lambda: _annotate_text(panel, raw), "TESTG1", "explanation")


@gate("V060S1.T-BUILD.the_frequency_and_the_alternate_are_the_first_of_a_row")
def _tbuild_first_alternate():
    rows = _ch3_inputs()[3]
    second = "1\t9000002\trs9000002\tG\tT\t.\tPASS\tAF=0.5;DATASET=genome\n"

    def row(alt, info):
        return rows.replace(second, "1\t9000002\trs9000002\tG\t%s\t.\tPASS\t%s\n" % (alt, info))
    with _build_texts():
        with _tmp() as folder, _fixed_list(_build_list()):
            code, err, _data = _main_on(folder, _ch3_inputs()[0], None,
                                        gnomad=row("T,C", "AF=0.5,0.1;OLD_DATASET=exome;DATASET=genome"))
        _require("the first alternate is the effect allele: %r %r" % (code, err), code == 0)
        _command_refused("the first frequency is that of another alternate", _build_list(), ("rs9000002", "alternate"),
                         gnomad=row("C,T", "AF=0.5,0.1;DATASET=genome"))


@gate("V060S1.T-TEXT.one_letter_with_a_period_is_no_abbreviation")
def _ttext_one_letter():
    _has("<label> is a measure of type B. those are kept low.", "second-sentence")
    _require("the next sentence form is accepted",
             _problems("<label> is a measure of type B. It is a reading.") == [])


# ---------------------------------------------------------------------------------------------------------------
# B4: the sentences of RD-82 that S1 adds (D6): the version sentence and the preservation sentences.
# ---------------------------------------------------------------------------------------------------------------
@gate("V060S1.T-DOCS.each_sentence_stands_marked_after_its_clause")
def _tdocs_present():
    for rel, places in RD82_PLACES.items():
        text = _read(rel)
        wanted = sum(len(kinds) for _clause, kinds in places)
        _require("%s: %d marked sentences" % (rel, text.count(RD82_BEGIN)), text.count(RD82_BEGIN) == wanted)
        rest = remove_rd82(text, rel)
        _require("%s: with them removed it is the base document" % rel, _sha(rest) == CH5_DOCUMENTS[rel])
        _require("%s: the marks are in the fixed form" % rel, with_rd82(rest, rel) == text)


@gate("V060S1.T-DOCS.a_wrong_mark_is_not_removed")
def _tdocs_malformed():
    rel = "docs/discussion-prompts.md"
    rest = remove_rd82(_read(rel), rel)
    good = with_rd82(rest, rel)
    _require("the good text is accepted", remove_rd82(good, rel) == rest)
    version, preservation = RD82_SENTENCES["version"], RD82_SENTENCES["preservation"]
    first, last = rd82_block(version), rd82_block(preservation)
    cases = (("a changed character", good.replace(version, version.replace("1.4.0", "1.4.1"))),
             ("other text between the marks", good.replace(preservation + "\n", preservation + "\nMore.\n", 1)),
             ("a pair is missing", good.replace(first, "", 1)),
             ("a pair too many", good + last),
             ("a stray begin mark", good + RD82_BEGIN + "\n"),
             ("a stray end mark", good + RD82_END + "\n"),
             ("the two sentences of DP-6 in the other order", good.replace(first + last, last + first, 1)),
             ("a pair in another place", good.replace(first, "", 1) + first),
             ("no blank line before", good.replace("\n" + RD82_BEGIN, RD82_BEGIN, 1)),
             ("two blank lines before", good.replace("\n" + RD82_BEGIN, "\n\n" + RD82_BEGIN, 1)))
    for label, text in cases:
        _require("%s: the case differs from the good text" % label, text != good)
        try:
            remove_rd82(text, rel)
        except ValueError:
            continue
        raise GateError("%s is removed without an error" % label)


# ---------------------------------------------------------------------------------------------------------------
# v0.6.0 S3 (template and layout). a0: characterization, green at the base commit; no later step edits these.
# ---------------------------------------------------------------------------------------------------------------
S3_REPORT_SCHEMA_SHA256 = "23d9d820d556dba804e3950a5e252e5dfa5b4d8fd402fff4c452fe9de36ec406"


def _legacy_doc():
    with open(os.path.join(ROOT, "data", "panel.sample.json"), encoding="utf-8") as fh:
        return _mod("annotate").build_findings(os.path.join(ROOT, "fixtures", "raw.sample.txt"), json.load(fh))


def _inline_line(claim):
    """A claim as the inline layout prints it: the sentence, then every citation tag."""
    return "- %s %s" % (claim["text"], " ".join("[%s \u00b7 %s]" % (c["finding_id"], c["field_path"])
                                              for c in claim["citations"]))


@gate("V060S3.T-MD.legacy_layout_is_inline")
def _s3_legacy_inline():
    doc = _legacy_doc()
    report = _template(doc)
    lines = _mod("render_report").render(doc, report).split("\n")
    claims = [cl for section in report["sections"] for cl in section["claims"]]
    _require("the legacy report has claims", len(claims) > 3)
    for cl in claims:
        _require("an inline line is missing: %s" % cl["claim_id"], _inline_line(cl) in lines)
    _require("no marker and no reference list", not any("[ref " in line or line == "**References**" for line in lines))
    _require("no reserved section", "s_detected_first" not in [s["section_id"] for s in report["sections"]])


@gate("V060S3.T-IR.schema_file_unchanged")
def _s3_ir_schema():
    with open(os.path.join(ROOT, "schema", "report_ir.schema.json"), "rb") as fh:
        got = hashlib.sha256(fh.read()).hexdigest()
    _require("RD-50: the report schema changed: %s" % got, got == S3_REPORT_SCHEMA_SHA256)


@gate("V060S3.T-REQUESTS.first_requests_of_every_route_are_as_at_base")
def _s3_requests_base():
    got = ch1_requests()
    _require("RD-79: the requests of the S1 fixtures: %r" % got, got == CH1_REQUESTS)


# ---------------------------------------------------------------------------------------------------------------
# a1: the closed frames, called by id (RD-7, RD-8). Every expected text and citation list is a literal of this
# file; none is produced by the frame code (RD-76).
# ---------------------------------------------------------------------------------------------------------------
def _builder(frame_id):
    builder = getattr(_mod("prompts"), "FRAME_IDS", {}).get(frame_id)
    _require("no builder for %s" % frame_id, callable(builder))
    return builder


def _frame(name, *args):
    function = getattr(_mod("prompts"), name, None)
    _require("tools/prompts.py provides %s" % name, callable(function))
    return function(*args)


def _s3f(number=1, **changes):
    """One invented typed single-marker finding; a change to None drops the key."""
    finding = {"finding_id": "f_%012x" % number, "rsid": "rs9100001", "gene": "TESTG1",
               "condition": "Example condition one", "result_type": "carrier_status", "effect_allele": "A",
               "chromosome": "1", "state": "detected", "call": {"zygosity": "het"}}
    finding.update(changes)
    return {key: value for key, value in finding.items() if value is not None}


def _s3g(number=2, alleles=("*2", "*3"), zygosity="het", chromosome="10", detected=None):
    """One invented detected gene result."""
    markers = [{"rsid": "rs9100002", "state": "detected", "zygosity": zygosity},
               {"rsid": "rs9100003", "state": "covered_reference", "zygosity": "hom_ref"}]
    return {"finding_id": "f_%012x" % number, "rsid": None, "gene": "TESTG1", "condition": None,
            "result_type": "pgx_gene", "chromosome": chromosome, "state": "detected",
            "call": {"state": "not_applicable"},
            "pgx": {"alleles_detected": list(alleles), "defining_markers": markers,
                    "detected_markers": ["rs9100002"] if detected is None else detected}}


def _paths(claim, finding_id):
    _require("%s cites one finding" % claim["claim_id"],
             {c["finding_id"] for c in claim["citations"]} == {finding_id})
    return [c["field_path"] for c in claim["citations"]]


S3_LINE = "state call.zygosity chromosome effect_allele condition gene result_type"
S3_LINES = {
    "one copy": ("RDF-01", {}, "Example condition one (TESTG1): one copy of the effect allele A was detected. Details: "
                 "Health-related: carrier status.", S3_LINE),
    "two copies": ("RDF-02", {"call": {"zygosity": "hom_alt"}, "result_type": "risk_association", "chromosome": "22"},
                   "Example condition one (TESTG1): two copies of the effect allele A were detected. Details: "
                   "Health-related: associations.", S3_LINE),
    "X with het": ("RDF-03", {"chromosome": "X", "result_type": "trait"},
                   "Example condition one (TESTG1): the effect allele A was detected. Details: Traits.", S3_LINE),
    "X with hom_alt": ("RDF-03", {"chromosome": "X", "call": {"zygosity": "hom_alt"}},
                       "Example condition one (TESTG1): the effect allele A was detected. Details: Health-related: "
                       "carrier status.", S3_LINE),
    "no zygosity": ("RDF-03", {"call": {"state": "called"}, "result_type": "discussion_prompt"},
                    "Example condition one (TESTG1): the effect allele A was detected. Details: Discussion prompts.",
                    "state call chromosome effect_allele condition gene result_type"),
    "no effect allele": ("RDF-04", {"effect_allele": None},
                         "Example condition one (TESTG1): a tested allele was detected. Details: Health-related: "
                         "carrier status.", "state condition gene result_type"),
    "label from the rsid": ("RDF-01", {"condition": None},
                            "rs9100001 (TESTG1): one copy of the effect allele A was detected. Details: Health-related: "
                            "carrier status.", "state call.zygosity chromosome effect_allele rsid gene result_type"),
    "label from the gene": ("RDF-01", {"condition": None, "rsid": None, "result_type": "discussion_prompt"},
                            "TESTG1: one copy of the effect allele A was detected. Details: Discussion prompts.",
                            "state call.zygosity chromosome effect_allele gene result_type"),
    "no label field": ("RDF-01", {"condition": None, "rsid": None, "gene": None},
                       "locus: one copy of the effect allele A was detected. Details: Health-related: carrier status.",
                       "state call.zygosity chromosome effect_allele result_type"),
    "untyped": ("RDF-01", {"result_type": None},
                "rs9100001 (TESTG1): one copy of the effect allele A was detected. Details: Detected variants.",
                "state call.zygosity chromosome effect_allele rsid gene"),
    "untyped, gene label": ("RDF-01", {"result_type": None, "rsid": None},
                            "TESTG1 (TESTG1): one copy of the effect allele A was detected. Details: Detected "
                            "variants.", "state call.zygosity chromosome effect_allele gene"),
}
S3_GENE_LINES = {
    "named": ("RDF-05", {}, "TESTG1: tested alleles detected: one copy of *2 and one copy of *3. Details: "
              "Pharmacogenomics.", "state gene chromosome pgx.alleles_detected pgx.detected_markers "
              "pgx.defining_markers result_type"),
    "hemizygous": ("RDF-06", {"zygosity": "hemizygous"}, "TESTG1: a tested allele was detected. Details: "
                   "Pharmacogenomics.", "state gene chromosome pgx.alleles_detected pgx.detected_markers "
                   "pgx.defining_markers result_type"),
    "chromosome X": ("RDF-06", {"chromosome": "X"}, "TESTG1: a tested allele was detected. Details: Pharmacogenomics.",
                     "state gene chromosome pgx.alleles_detected pgx.detected_markers pgx.defining_markers result_type"),
    "no named allele": ("RDF-07", {"alleles": ()}, "TESTG1: tested marker alleles were detected, but no named allele "
                        "can be given. Details: Pharmacogenomics.", "state gene pgx.alleles_detected "
                        "pgx.detected_markers pgx.defining_markers result_type"),
}
S3_DIRECTION = {
    "higher": "In published studies, the effect allele A is associated with higher Example measure levels, on average "
              "across the people studied. This is not a measurement or a prediction of your own value.",
    "lower": "In published studies, the effect allele A is associated with lower Example measure levels, on average "
             "across the people studied. This is not a measurement or a prediction of your own value.",
}
S3_FREQUENCY = {
    ("less than 0.1%", "4.3%", 7): ("RDF-12", "In the gnomAD database, the effect allele A makes up from less than "
        "0.1% to 4.3% of the recorded copies at this position, depending on the population group. These shares are "
        "rounded, and seven population groups were counted."),
    ("11%", "more than 99%", 2): ("RDF-12", "In the gnomAD database, the effect allele A makes up from 11% to more "
        "than 99% of the recorded copies at this position, depending on the population group. These shares are "
        "rounded, and two population groups were counted."),
    ("10%", "10%", 2): ("RDF-13", "In the gnomAD database, the effect allele A makes up about 10% of the recorded "
        "copies at this position in each population group that was counted. This share is rounded, and two population "
        "groups were counted."),
    ("less than 0.1%", "less than 0.1%", 6): ("RDF-15", "In the gnomAD database, the effect allele A makes up less "
        "than 0.1% of the recorded copies at this position in each population group that was counted. In all, six "
        "population groups were counted."),
    ("more than 99%", "more than 99%", 3): ("RDF-15", "In the gnomAD database, the effect allele A makes up more than "
        "99% of the recorded copies at this position in each population group that was counted. In all, three "
        "population groups were counted."),
}
S3_FREQUENCY_PATHS = "state effect_allele frequency.low frequency.high frequency.groups_counted"
S3_SCOPE_SENTENCE = ("This list only says which tested alleles were detected. A result left out of this list is not a "
                     "reassurance.")
S3_EMPTY_SENTENCE = "No line is listed, because no result in this report has a detected tested allele."
S3_COUNTS_PREFIX = "Each result is counted once by its report state. The counts are "
S3_COUNTS_SUFFIX = " classified as not assessable by array data. A gene can also have other missing or unusable markers."
S3_GROUP_WORDS = ("afr", "amr", "asj", "eas", "fin", "nfe", "sas", "african", "american", "ashkenazi", "jewish",
                  "asian", "finnish", "european", "latino")


def _s3_frequency_claim(case):
    low, high, counted = case
    finding = _s3f(frequency={"low": low, "high": high, "groups_counted": counted})
    return finding, _builder(S3_FREQUENCY[case][0])(finding)


def _s3_counts(states):
    """RDF-08 for one result per state."""
    return _builder("RDF-08")([_s3f(number, state=state) for number, state in enumerate(states, 1)])


def _counts_text(first, counts):
    return ("%s %s%s classified as fully measured with no tested allele detected, %s classified as having a marker "
            "that was not measured, %s classified as having a marker with no call or with a call that could not be "
            "interpreted, and %s%s" % ((first, S3_COUNTS_PREFIX) + tuple(counts) + (S3_COUNTS_SUFFIX,)))


@gate("V060S3.T-FRAME.inventory")
def _s3_inventory():
    got = sorted(getattr(_mod("prompts"), "FRAME_IDS", {}))
    _require("RD-8: the frame table: %r" % got, got == ["RDF-%02d" % n for n in range(1, 16)])


@gate("V060S3.T-DL.single_marker_lines")
def _s3_lines():
    for label, (frame_id, changes, text, paths) in S3_LINES.items():
        finding = _s3f(**changes)
        claim = _builder(frame_id)(finding)
        _require("%s: %r" % (label, claim["text"]), claim["text"] == text)
        _require("%s: id %s" % (label, claim["claim_id"]), claim["claim_id"] == "dl_000000000001")
        _require("%s: citations %r" % (label, _paths(claim, finding["finding_id"])),
                 _paths(claim, finding["finding_id"]) == paths.split())
    for label, changes in (("with an effect allele", {}), ("without one", {"effect_allele": None})):
        finding = _s3f(chromosome=None, **changes)
        try:
            _builder("RDF-01")(finding)
        except ValueError as exc:
            _require("%s: the refusal names the finding and the field: %s" % (label, exc),
                     finding["finding_id"] in str(exc) and "chromosome" in str(exc))
        else:
            raise GateError("%s: a finding without chromosome is not refused" % label)


@gate("V060S3.T-DL.gene_lines")
def _s3_gene_lines():
    for label, (frame_id, changes, text, paths) in S3_GENE_LINES.items():
        finding = _s3g(**changes)
        claim = _builder(frame_id)(finding)
        _require("%s: %r" % (label, claim["text"]), claim["text"] == text)
        _require("%s: citations" % label, _paths(claim, finding["finding_id"]) == paths.split())
    for label, detected in (("an empty marker list", []), ("another marker", ["rs9100003"]),
                            ("one marker too many", ["rs9100002", "rs9100003"])):
        try:
            _builder("RDF-05")(_s3g(detected=detected))
        except ValueError as exc:
            _require("%s: the refusal names the finding: %s" % (label, exc), "f_000000000002" in str(exc))
        else:
            raise GateError("%s: not refused" % label)


@gate("V060S3.T-FRAME.direction")
def _s3_direction():
    for value, text in S3_DIRECTION.items():
        finding = _s3f(result_type="trait", condition="Example measure levels",
                       direction={"value": value, "source_ids": ["pmid:1"]})
        claim = _builder("RDF-11")(finding)
        _require("%s: %r" % (value, claim["text"]), claim["text"] == text)
        _require("%s: id" % value, claim["claim_id"] == "cx_direction_000000000001")
        _require("%s: citations" % value, _paths(claim, finding["finding_id"])
                 == ["state", "direction.value", "direction.source_ids", "effect_allele", "condition"])


@gate("V060S3.T-FRAME.frequency_range")
def _s3_range():
    for case, (frame_id, text) in S3_FREQUENCY.items():
        finding, claim = _s3_frequency_claim(case)
        _require("%r: %r" % (case, claim["text"]), claim["text"] == text)
        _require("%r: id" % (case,), claim["claim_id"] == "cx_frequency_000000000001")
        _require("%r: citations" % (case,), _paths(claim, finding["finding_id"]) == S3_FREQUENCY_PATHS.split())


@gate("V060S3.T-FRAME.frequency_alike")
def _s3_alike():
    content = _content("frequency_field", "printed_share")
    for counts, share in (((996, 1004), "10%"), ((0, 5), "less than 0.1%")):
        totals = (10000, 10000) if counts[0] else (500, 2000)
        printed = [content.printed_share(count, total) for count, total in zip(counts, totals)]
        if not counts[0]:
            printed = [content.printed_share(0, 500), content.printed_share(1, 2000)]
        _require("both print %s: %r" % (share, printed), printed == [share, share])
        finding = _s3f(frequency={"low": printed[0], "high": printed[1], "groups_counted": 2})
        claim = _builder("RDF-13" if counts[0] else "RDF-15")(finding)
        want = ("about %s of" % share) if counts[0] else ("makes up %s of" % share)
        _require("%r: %r" % (counts, claim["text"]), want in claim["text"] and "from" not in claim["text"])


@gate("V060S3.T-FRAME.frequency_unit")
def _s3_unit():
    for case in S3_FREQUENCY:
        text = _s3_frequency_claim(case)[1]["text"]
        for word in ("people", "carriers", "patients", "one in"):
            _require("RD-22: %r in %r" % (word, text), word not in text.lower())
        _require("recorded copies", "recorded copies at this position" in text)


@gate("V060S3.T-FRAME.explanation_every_state")
@_with_list_texts
def _s3_about():
    for state in ("detected", "covered_reference", "covered_nocall", "covered_uninterpretable", "not_covered",
                  "not_assayable"):
        finding = _s3f(rsid="rs9000001", state=state, explanation=_explanation("example-condition"))
        claim = _builder("RDF-14")(finding)
        _require("%s: %r" % (state, claim["text"]), claim["text"] == "Example condition one is a state of the body.")
        _require("%s: id" % state, claim["claim_id"] == "cx_about_000000000001")
        _require("%s: citations" % state, _paths(claim, finding["finding_id"])
                 == ["condition", "explanation.text_id", "explanation.source_ids"])
    gene = dict(_s3g(), explanation=_explanation("example-gene"))
    claim = _builder("RDF-14")(gene)
    want = _mod("content").TEXTS["example-gene"]["text"].replace("<gene>", "TESTG1")
    _require("a gene result uses gene: %r" % claim["text"], claim["text"] == want and want.startswith("TESTG1 "))
    _require("gene citations", _paths(claim, gene["finding_id"])
             == ["gene", "explanation.text_id", "explanation.source_ids"])


@gate("V060S3.T-FRAME.literals_do_not_call_the_frame_code")
def _s3_literals_are_literals():
    names = ("S3_LINES", "S3_GENE_LINES", "S3_DIRECTION", "S3_FREQUENCY")
    found = {}
    for node in ast.parse(_read("tests/test_report_content.py")).body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", None) in names:
            calls = [n for n in ast.walk(node.value) if isinstance(n, ast.Call)]
            found[node.targets[0].id] = calls
    _require("the literal tables are defined: %r" % sorted(found), sorted(found) == sorted(names))
    _require("a literal table calls a function: %r" % [k for k, v in found.items() if v], not any(found.values()))


def _s3_every_frame_text():
    """One claim text of each of the fifteen frames."""
    texts = [_builder(frame_id)(_s3f(**changes))["text"] for frame_id, changes, _t, _p in S3_LINES.values()]
    texts += [_builder(frame_id)(_s3g(**changes))["text"] for frame_id, changes, _t, _p in S3_GENE_LINES.values()]
    texts += [_s3_frequency_claim(case)[1]["text"] for case in S3_FREQUENCY]
    trait = _s3f(result_type="trait", condition="Example measure levels", direction={"value": "lower"})
    texts.append(_builder("RDF-11")(trait)["text"])
    with _texts(list_texts()):
        texts.append(_builder("RDF-14")(_s3f(explanation=_explanation("example-condition")))["text"])
    results = [_s3f(1, state="covered_reference"), _s3f(2, state="not_covered")]
    texts += [_builder(frame_id)(results)["text"] for frame_id in ("RDF-08", "RDF-09", "RDF-10")]
    scope = getattr(_mod("caveats"), "FREQUENCY_SCOPE_TEXT", None)
    _require("tools/caveats.py provides FREQUENCY_SCOPE_TEXT", isinstance(scope, str))
    return texts + [scope]


@gate("V060S3.T-FRAME.no_per_copy_claim")
def _s3_no_per_copy():
    pattern = _content("PER_COPY_RE").PER_COPY_RE
    for text in _s3_every_frame_text():
        _require("RD-15: %r" % text, not pattern.search(text))


@gate("V060S3.T-FRAME.no_group_named")
def _s3_no_group():
    for text in _s3_every_frame_text():
        hits = [word for word in S3_GROUP_WORDS if re.search(r"(?i)\b%s\b" % word, text)]
        _require("RD-18: %r in %r" % (hits, text), not hits)


@gate("V060S3.T-DL.membership_and_order")
def _s3_membership():
    states = ("detected", "covered_reference", "covered_nocall", "covered_uninterpretable", "not_covered",
              "not_assayable")
    types = ("trait", None, "pgx_gene", "discussion_prompt", "risk_association", "carrier_status")
    findings, number = [], 0
    for result_type in types:  # document order: the reverse of the section order
        for state in states + ("detected",):
            number += 1
            if result_type == "pgx_gene":
                findings.append(dict(_s3g(number), state=state))
            else:
                findings.append(_s3f(number, result_type=result_type, state=state))
    claims = _frame("detected_first_claims", findings)
    got = [cl["claim_id"] for cl in claims]
    # carrier, association, prompt, gene, trait, untyped; inside a type the document order (detected first and last)
    want = ["dl_%012x" % n for n in (36, 42, 29, 35, 22, 28, 15, 21, 1, 7, 8, 14)] + ["dl_counts", "dl_scope"]
    _require("RD-41: %r" % got, got == want)


@gate("V060S3.T-DL.empty_list")
def _s3_empty():
    for states in (("covered_reference", "covered_nocall"), ("not_covered", "not_assayable")):
        findings = [_s3f(n, state=state) for n, state in enumerate(states, 1)]
        claims = _frame("detected_first_claims", findings)
        _require("RD-45: %r" % [c["claim_id"] for c in claims],
                 [c["claim_id"] for c in claims] == ["dl_empty", "dl_counts", "dl_scope"])
        _require("RD-45: the sentence", claims[0]["text"] == S3_EMPTY_SENTENCE)
        _require("cites every state", [(c["finding_id"], c["field_path"]) for c in claims[0]["citations"]]
                 == [(f["finding_id"], "state") for f in findings])


@gate("V060S3.T-DL.scope_sentence")
def _s3_scope():
    for states in (("detected", "covered_reference"), ("not_covered",)):
        findings = [_s3f(n, state=state) for n, state in enumerate(states, 1)]
        last = _frame("detected_first_claims", findings)[-1]
        _require("RD-47: %r" % last["text"], last["claim_id"] == "dl_scope" and last["text"] == S3_SCOPE_SENTENCE)
        _require("cites every state", [(c["finding_id"], c["field_path"]) for c in last["citations"]]
                 == [(f["finding_id"], "state") for f in findings])
    every = [_s3f(1), _s3f(2)]
    ids = [c["claim_id"] for c in _frame("detected_first_claims", every)]
    _require("no counts with every result listed: %r" % ids, ids == ["dl_000000000001", "dl_000000000002", "dl_scope"])


def _s3_gene_result(first, second):
    """The annotator's gene result of two invented markers; an allele pair per marker, None for a marker not on the
    array."""
    tc = _mod("test_contracts")
    markers = [tc.s2r7_marker("rs9000801", "TESTG1"), tc.s2r7_marker("rs9000803", "TESTG1")]
    table = tc.s2r7_gene_table("TESTG1", [tc.s2r7_t7("TESTG1", "rs9000801", "*2"),
                                          tc.s2r7_t7("TESTG1", "rs9000803", "*3")])
    panel = {"variants": markers, "genome_build": "GRCh37", "sources": [], "pgx_genes": {"TESTG1": table}}
    alleles = {m["rsid"]: pair for m, pair in zip(markers, (first, second)) if pair}
    with tc.s2r7_registry():
        return _annotate_text(panel, _raw_with(panel, alleles))["findings"][0]


@gate("V060S3.T-DL.counts")
def _s3_counts_gate():
    states = ["detected"] * 12 + ["covered_reference"] * 4 + ["not_covered"] * 2 + ["covered_nocall"]
    claim = _s3_counts(states)
    want = _counts_text("Seven of the nineteen results in this report are not in this list.",
                        ("four", "two", "one", "zero"))
    _require("RD-46: %r" % claim["text"], claim["text"] == want and claim["claim_id"] == "dl_counts")
    _require("RD-46: every state is cited", [c["field_path"] for c in claim["citations"]] == ["state"] * 19)
    for label, mixed, first, counts in (
            ("singular", ["detected", "not_assayable"], "One of the two results in this report is not in this list.",
             ("zero", "zero", "zero", "one")),
            ("one result", ["covered_uninterpretable"], "The one result in this report is not in this list.",
             ("zero", "zero", "one", "zero")),
            ("nothing measured", ["not_covered", "covered_nocall"],
             "Two of the two results in this report are not in this list.", ("zero", "one", "one", "zero"))):
        got = _s3_counts(mixed)["text"]
        _require("%s: %r" % (label, got), got == _counts_text(first, counts))
    reference, nocall, other, absent = ("G", "G"), ("0", "0"), ("C", "C"), None
    one = "The one result in this report is not in this list."
    for label, pair, state, counts in (
            ("reference and no call", (reference, nocall), "covered_nocall", ("zero", "zero", "one", "zero")),
            ("reference and not covered", (reference, absent), "not_covered", ("zero", "one", "zero", "zero")),
            ("uninterpretable and not covered", (other, absent), "covered_uninterpretable",
             ("zero", "zero", "one", "zero")),
            ("no call and not covered", (nocall, absent), "not_covered", ("zero", "one", "zero", "zero"))):
        finding = _s3_gene_result(*pair)
        _require("%s: the annotator's state %s" % (label, finding["state"]), finding["state"] == state)
        got = _builder("RDF-08")([finding])["text"]
        _require("%s: %r" % (label, got), got == _counts_text(one, counts))


# ---------------------------------------------------------------------------------------------------------------
# a3: rule R13 for claims, sections and routes (RD-2 to RD-5, RD-40, RD-75, RD-83). Every gate gives the rule one
# report that it accepts and reports that differ from it in one place.
# ---------------------------------------------------------------------------------------------------------------
def strip_reserved(report):
    """A copy of the report structure without what S3 adds: `s_detected_first`, every `cx_` claim and every
    `frequency_scope`. Nothing else is removed or changed; the findings hash stays. The full-mode replies of the tests
    are made with it (a model writes none of the reserved content)."""
    out = copy.deepcopy(report)
    out["sections"] = [s for s in out["sections"] if s["section_id"] != "s_detected_first"]
    for section in out["sections"]:
        section["claims"] = [c for c in section["claims"] if not c["claim_id"].startswith("cx_")]
        section["caveat_ids"] = [c for c in section["caveat_ids"] if c != "frequency_scope"]
    return out


@contextlib.contextmanager
def _s3_case(case="detected"):
    """(document with approved content, its list) with the texts, the registry and the fixed loader in place."""
    with _with_texts_and_list():
        yield annotated(content_panel(), case), approved_list()


def _assembled(doc, approved, generated_by="template"):
    """The complete report of `doc`, put together from the frame functions."""
    expected = getattr(_mod("prompts"), "expected_reserved", None)
    _require("tools/prompts.py provides expected_reserved", callable(expected))
    report = strip_reserved(_template(doc))
    section, extra = expected(doc, approved)
    for sec in report["sections"]:
        claims = []
        for claim in sec["claims"]:
            claims.append(claim)
            if sec["section_id"] not in ("s_summary", "s_medicine_index"):  # the index is nobody's own section
                claims += copy.deepcopy(extra.get(claim["citations"][0]["finding_id"], []))
        sec["claims"] = claims
        if any(c["claim_id"].startswith("cx_frequency_") for c in claims):
            sec["caveat_ids"] = sorted(set(sec["caveat_ids"]) | {"frequency_scope"})
    report["sections"].insert(0, copy.deepcopy(section))
    if generated_by is None:
        del report["generated_by"]
    else:
        report["generated_by"] = generated_by
    return report


_THROUGH_CHECK = []  # set: `_reserved` asks `check` itself and returns its R13 messages (step a5)


def _reserved(doc, report, approved, route=None):
    """The messages of `validate_report.reserved_errors`, all of them R13."""
    if _THROUGH_CHECK:
        return [message for code, message in _s3_errors(doc, report, approved, route) if code == "R13"]
    function = getattr(_mod("validate_report"), "reserved_errors", None)
    _require("tools/validate_report.py provides reserved_errors", callable(function))
    errors = function(doc, report, approved, route).errors
    _require("every code is R13: %r" % errors, all(code == "R13" for code, _message in errors))
    return [message for _code, message in errors]


def _sec(report, section_id):
    found = [s for s in report["sections"] if s["section_id"] == section_id]
    _require("one section %s" % section_id, len(found) == 1)
    return found[0]


def _claim(report, claim_id):
    found = [c for s in report["sections"] for c in s["claims"] if c["claim_id"] == claim_id]
    _require("one claim %s" % claim_id, len(found) == 1)
    return found[0]


def _changed_report(report, edit):
    out = copy.deepcopy(report)
    edit(out)
    _require("the case changes the report", out != report)
    return out


def _says(label, messages, *parts):
    """One message holds every part."""
    _require("%s: want %r in %r" % (label, parts, messages), any(all(p in m for p in parts) for m in messages))


def _ids(doc):
    """(carrier, trait, prompt) hex ids of the documents of `content_panel`."""
    return [f["finding_id"][2:] for f in doc["findings"]]


def _cite(finding_id, path):
    return {"finding_id": finding_id, "field_path": path}


def _insert(report, section_id, after, claim):
    claims = _sec(report, section_id)["claims"]
    index = next((i for i, c in enumerate(claims) if c["claim_id"] == after), len(claims) - 1)
    claims.insert(index + 1, claim)


def _drop(report, claim_id):
    for section in report["sections"]:
        section["claims"] = [c for c in section["claims"] if c["claim_id"] != claim_id]


@gate("V060S3.T-R13.the_complete_set_is_accepted")
def _s3_accepted():
    for case in ("detected", "no_call"):
        with _s3_case(case) as (doc, approved):
            for generated_by, route in (("template", "template"), ("model", "skeleton"), ("template", None),
                                        ("model", None), (None, None)):
                got = _reserved(doc, _assembled(doc, approved, generated_by), approved, route)
                _require("%s, %s/%s: accepted: %r" % (case, generated_by, route, got), got == [])
            report = _assembled(doc, approved)
            ids = [c["claim_id"] for s in report["sections"] for c in s["claims"] if c["claim_id"].startswith("cx_")]
            carrier, trait, _prompt = _ids(doc)
            want = ["cx_about_" + carrier, "cx_frequency_" + carrier, "cx_about_" + trait, "cx_direction_" + trait,
                    "cx_frequency_" + trait] if case == "detected" else ["cx_about_" + carrier, "cx_about_" + trait]
            _require("%s: the claims the gates change: %r" % (case, ids), ids == want)


@gate("V060S3.T-R13.unknown_reserved_id")
def _s3_unknown_id():
    with _s3_case() as (doc, approved):
        carrier, _trait, _prompt = _ids(doc)
        good = _assembled(doc, approved)
        finding = doc["findings"][0]["finding_id"]
        for bad in ("cx_other_" + carrier, "cx_about_000000000000", "dl_other", "dl_scope"):
            claim = {"claim_id": bad, "text": "The array reported this marker.", "citations": [_cite(finding, "state")]}
            report = _changed_report(good, lambda r: _insert(r, "s_carrier_status", "cx_frequency_" + carrier, claim))
            for route in ("template", None):
                _says("%s on %s" % (bad, route), _reserved(doc, report, approved, route), "s_carrier_status", bad)


@gate("V060S3.T-R13.cx_cites_one_finding")
def _s3_one_finding():
    with _s3_case() as (doc, approved):
        carrier, _trait, _prompt = _ids(doc)
        cid = "cx_about_" + carrier
        report = _changed_report(_assembled(doc, approved), lambda r: _claim(r, cid)["citations"].append(
            _cite(doc["findings"][1]["finding_id"], "condition")))
        _says("a second finding", _reserved(doc, report, approved, "template"), cid, "another finding")


S3_CONTENT_PATHS = ("direction", "direction.value", "direction.source_ids[0]", "frequency", "frequency.low",
                    "frequency.groups[0].count", "explanation", "explanation.text_id", "explanation.source_ids[0]")


@gate("V060S3.T-R13.content_field_citations")
def _s3_content_citations():
    with _s3_case() as (doc, approved):
        _carrier, trait, _prompt = _ids(doc)
        finding = doc["findings"][1]["finding_id"]
        for path in S3_CONTENT_PATHS:
            other = "cx_about_" if not path.startswith("explanation") else "cx_direction_"
            right = {"d": "cx_direction_", "f": "cx_frequency_", "e": "cx_about_"}[path[0]]
            places = (("ordinary", "cl_" + trait), ("Summary", "cl_summary_total"), ("dl", "dl_" + trait),
                      ("another kind", other + trait), ("the right kind", right + trait))
            for place, cid in places:
                for route, generated_by in (("template", "template"), ("skeleton", "model"), ("full", None),
                                            (None, "template")):
                    good = _assembled(doc, approved, generated_by)
                    if route == "full":
                        good = strip_reserved(good)
                        if cid.startswith(("cx_", "dl_")):
                            continue  # a full report holds no reserved claim
                    cite = _cite(finding, path)
                    if cite in _claim(good, cid)["citations"]:
                        continue  # the claim's own citation
                    report = _changed_report(good, lambda r: _claim(r, cid)["citations"].append(cite))
                    _says("%s in %s on %s" % (path, place, route), _reserved(doc, report, approved, route), cid,
                          "content field citation")


@gate("V060S3.T-R13.numbers_and_slots")
def _s3_numbers():
    with _s3_case() as (doc, approved):
        carrier, trait, _prompt = _ids(doc)
        good = _assembled(doc, approved)
        cases = (("cx_frequency_" + trait, "1.4%", "1.5%"), ("cx_frequency_" + trait, "1.4%", "less than 0.1%"),
                 ("cx_frequency_" + trait, "from less than 0.1% to 1.4%", "from 1.4% to less than 0.1%"),
                 ("cx_frequency_" + trait, "less than 0.1%", "more than 0.1%"),
                 ("cx_direction_" + trait, "higher", "lower"), ("cx_about_" + carrier, "a state", "a part"),
                 ("cx_about_" + carrier, ".", ""))
        for cid, old, new in cases:
            text = _claim(good, cid)["text"]
            _require("%r holds %r" % (text, old), old in text)
            report = _changed_report(good, lambda r: _claim(r, cid).update(text=text.replace(old, new, 1)))
            _says("%s %r" % (cid, new), _reserved(doc, report, approved, "template"), cid, "text")
        cid = "cx_direction_" + trait
        for label, edit in (("a citation dropped", lambda c: c.pop()), ("two swapped", lambda c: c.reverse()),
                            ("one more", lambda c: c.append(dict(c[0])))):
            report = _changed_report(good, lambda r: edit(_claim(r, cid)["citations"]))
            _says(label, _reserved(doc, report, approved, "template"), cid, "citations")


@gate("V060S3.T-DL.a_line_holds_nothing_else")
def _s3_line_only():
    with _s3_case() as (doc, approved):
        trait = _ids(doc)[1]
        good = _assembled(doc, approved)
        line = _claim(good, "dl_" + trait)["text"]
        for extra in (" Evidence tier: replicated.", " " + _claim(good, "cx_frequency_" + trait)["text"],
                      " " + _claim(good, "cx_direction_" + trait)["text"],
                      " " + _claim(good, "cx_about_" + trait)["text"],
                      " " + _mod("caveats").CAVEAT_REGISTRY["array_limits"]):
            report = _changed_report(good, lambda r: _claim(r, "dl_" + trait).update(text=line + extra))
            _says(extra[:30], _reserved(doc, report, approved, "template"), "s_detected_first", "claims")


@gate("V060S3.T-R13.section_is_the_expected_object")
def _s3_section_object():
    with _s3_case() as (doc, approved):
        first, second = doc["findings"][0]["finding_id"], doc["findings"][1]["finding_id"]
        doc["contradictions"] = [{"contradiction_id": "c_00000000aa01", "finding_ids": [first, second],
                                  "kind": "other", "description": "Invented: two records disagree."}]
        good = _assembled(doc, approved)
        sid = "s_detected_first"
        _require("the contradiction is reported in its own section",
                 _sec(good, "s_c_00000000aa01")["contradiction_ids"] == ["c_00000000aa01"])
        _require("accepted with a contradiction", _reserved(doc, good, approved, "template") == [])

        def move(r):
            r["sections"].insert(1, r["sections"].pop(0))
        cases = (
            ("title", lambda r: _sec(r, sid).update(title="Results"), "title"),
            ("a real contradiction id", lambda r: _sec(r, sid).update(contradiction_ids=["c_00000000aa01"]), "keys"),
            ("an empty contradiction list", lambda r: _sec(r, sid).update(contradiction_ids=[]), "keys"),
            ("another key", lambda r: _sec(r, sid).update(note="x"), "keys"),
            ("a doubled caveat", lambda r: _sec(r, sid)["caveat_ids"].append("array_limits"), "caveat_ids"),
            ("an extra caveat", lambda r: _sec(r, sid)["caveat_ids"].append("rare_ppv"), "caveat_ids"),
            ("a missing caveat", lambda r: _sec(r, sid)["caveat_ids"].pop(), "caveat_ids"),
            ("an ordinary claim inside", lambda r: _sec(r, sid)["claims"].append(
                {"claim_id": "cl_extra", "text": "The array reported this marker.",
                 "citations": [_cite(first, "state")]}), "claims"),
            ("lines swapped", lambda r: _sec(r, sid)["claims"].reverse(), "claims"),
            ("after the Summary", move, "place"),
            ("twice", lambda r: r["sections"].insert(0, copy.deepcopy(r["sections"][0])), "more than once"))
        for label, edit, item in cases:
            report = _changed_report(good, edit)
            _says(label, _reserved(doc, report, approved, "template"), sid, item)


def _result_cases(doc, good):
    """(label, edit, message part) for the claim and section rules of RD-75."""
    carrier, trait, prompt = _ids(doc)
    first = doc["findings"][0]["finding_id"]
    plain = {"claim_id": "cl_extra", "text": "The array reported this marker.", "citations": [_cite(first, "state")]}
    about, freq, direction = "cx_about_" + carrier, "cx_frequency_" + carrier, "cx_direction_" + trait

    def moved(claim_id, section_id, after):
        def edit(r):
            claim = copy.deepcopy(_claim(r, claim_id))
            _drop(r, claim_id)
            _insert(r, section_id, after, claim)
        return edit
    def before_main(claim_id, section_id, main):
        def edit(r):
            claim = copy.deepcopy(_claim(r, claim_id))
            _drop(r, claim_id)
            claims = _sec(r, section_id)["claims"]
            claims.insert([c["claim_id"] for c in claims].index(main), claim)
        return edit
    cases = []
    for claim_id, section_id in ((about, "s_carrier_status"), (freq, "s_carrier_status"), (direction, "s_traits")):
        cases += [
            ("%s missing" % claim_id, lambda r, c=claim_id: _drop(r, c), section_id),
            ("%s doubled" % claim_id, lambda r, c=claim_id, s=section_id: _insert(r, s, c, copy.deepcopy(_claim(r, c))),
             claim_id),
            ("%s in another section" % claim_id, moved(claim_id, "s_summary", "cl_summary_total"), claim_id),
            ("%s before its main claim" % claim_id,
             before_main(claim_id, section_id, "cl_" + claim_id.split("_")[-1]), section_id)]
    cases += [
        ("swapped kinds", moved(about, "s_carrier_status", freq), about),
        ("a claim after the last cx_", lambda r: _insert(r, "s_carrier_status", freq, plain), "s_carrier_status"),
        ("a claim between two findings", lambda r: _insert(r, "s_traits", "cx_frequency_" + trait, plain), "s_traits"),
        ("an extra section with a claim", lambda r: r["sections"].append(
            {"section_id": "s_extra", "title": "Extra", "claims": [plain], "caveat_ids": ["array_limits"]}), "s_extra"),
        ("a main claim missing", lambda r: _drop(r, "cl_" + prompt), "s_discussion_prompts"),
        ("a main claim of another finding", lambda r: _claim(r, "cl_" + carrier)["citations"].append(
            _cite(doc["findings"][1]["finding_id"], "state")), "s_carrier_status"),
        ("a result section twice", lambda r: r["sections"].append(copy.deepcopy(_sec(r, "s_traits"))), "s_traits"),
        ("frequency_scope twice", lambda r: _sec(r, "s_traits")["caveat_ids"].append("frequency_scope"), "s_traits")]
    return cases


@gate("V060S3.T-R13.claims_and_sections")
def _s3_claims_and_sections():
    with _s3_case() as (doc, approved):
        for route, generated_by in (("template", "template"), ("skeleton", "model")):
            good = _assembled(doc, approved, generated_by)
            for label, edit, part in _result_cases(doc, good):
                report = _changed_report(good, edit)
                _says("%s on %s" % (label, route), _reserved(doc, report, approved, route), part)
    with _registered():
        twin = annotated(trait_panel())
    good = _assembled(twin, None)
    _require("a document without content is accepted", _reserved(twin, good, None, "template") == [])
    report = _changed_report(good, lambda r: _sec(r, "s_traits")["claims"].reverse())
    _says("two findings swapped", _reserved(twin, report, None, "template"), "s_traits", "claim list")


@gate("V060S3.T-R13.skeleton_prose_is_free_and_order_is_not")
def _s3_prose():
    with _s3_case() as (doc, approved):
        carrier, trait, _prompt = _ids(doc)
        for route in ("skeleton", None):
            good = _assembled(doc, approved, "model")
            _claim(good, "cl_" + trait)["text"] = "The array reported this marker."
            _require("a narrated main claim is accepted on %s" % route, _reserved(doc, good, approved, route) == [])
            report = _changed_report(good, lambda r: _sec(r, "s_traits")["claims"].append(
                _sec(r, "s_traits")["claims"].pop(0)))
            _says("the wrong order", _reserved(doc, report, approved, route), "s_traits", "claim list")
            report = _changed_report(good, lambda r: _claim(r, "cl_" + trait).update(
                citations=[_cite(doc["findings"][0]["finding_id"], "state")]))
            _says("the wrong finding", _reserved(doc, report, approved, route), "s_traits", "claim list")


@gate("V060S3.T-ROUTE.table")
def _s3_routes():
    with _s3_case() as (doc, approved):
        twin = annotated(new_type_panel())
        legacy = _legacy_doc()

        def partial(r):
            r["sections"] = [s for s in r["sections"] if s["section_id"] != "s_detected_first"]

        def reports(document, generated_by):
            complete = _assembled(document, approved, generated_by)
            return {"complete": complete, "part": _changed_report(complete, partial),
                    "none": strip_reserved(complete)}
        rows = (  # route, generated_by, the sets that are accepted, for a 1.4.0 document and for a 1.3.0 document
            ("template", "template", "complete", "complete"), ("skeleton", "model", "complete", "complete"),
            ("full", None, "none", "none"), (None, "template", "complete", "complete none"),
            (None, "model", "complete", "complete none"), (None, None, "complete none", "complete none"))
        for route, generated_by, new, old in rows:
            for document, accepted in ((doc, new), (twin, old)):
                made = reports(document, generated_by)
                if made["part"] == made["none"]:
                    del made["part"]  # without a cx_ claim the section is the whole set
                for name, report in made.items():
                    got = _reserved(document, report, approved, route)
                    _require("%s %s/%s %s: %r" % (document["schema_version"], route, generated_by, name, got),
                             (got == []) == (name in accepted.split()))
        for route, generated_by in (("template", "model"), ("skeleton", "template"), ("full", "template"),
                                    ("full", "model"), ("template", None)):
            report = reports(doc, generated_by)["none" if route == "full" else "complete"]
            _says("%s with generated_by %s" % (route, generated_by), _reserved(doc, report, approved, route), "route")
        plain = strip_reserved(_template(legacy))
        for route, generated_by in (("template", "template"), ("skeleton", "model"), ("full", None), (None, "template")):
            report = dict(plain, generated_by=generated_by) if generated_by else dict(plain)
            if not generated_by:
                del report["generated_by"]
            _require("legacy %s: none" % route, _reserved(legacy, report, None, route) == [])
            with_section = dict(report, sections=report["sections"] + [_assembled(twin, None)["sections"][0]])
            _says("legacy %s with a section" % route, _reserved(legacy, with_section, None, route), "s_detected_first")


@gate("V060S3.T-CAVEAT.frequency_scope")
def _s3_caveat():
    text = getattr(_mod("caveats"), "FREQUENCY_SCOPE_TEXT", None)
    _require("RD-30: the text: %r" % text, text == (
        "A frequency range describes groups of people in a public database, not the reader. Groups with few recorded "
        "copies are left out, and not every detected result has a range. This report does not infer ancestry, and it "
        "does not say which group applies."))
    _require("the content caveat ids", _mod("caveats").CONTENT_CAVEAT_IDS == ("frequency_scope",))
    with _s3_case() as (doc, approved):
        carrier, trait, _prompt = _ids(doc)
        good = _assembled(doc, approved)
        _require("one in each section with a frequency claim and none else",
                 {s["section_id"]: s["caveat_ids"].count("frequency_scope") for s in good["sections"]}
                 == {"s_detected_first": 0, "s_summary": 0, "s_carrier_status": 1, "s_discussion_prompts": 0,
                     "s_traits": 1})
        report = _changed_report(good, lambda r: _sec(r, "s_traits")["caveat_ids"].remove("frequency_scope"))
        _says("missing", _reserved(doc, report, approved, "template"), "s_traits", "frequency_scope")
        for sid in ("s_summary", "s_discussion_prompts"):
            report = _changed_report(good, lambda r: _sec(r, sid)["caveat_ids"].append("frequency_scope"))
            _says("uncalled for", _reserved(doc, report, approved, "template"), sid, "frequency_scope")
        report = _changed_report(good, lambda r: _claim(r, "cx_frequency_" + trait).update(text="A range."))
        _says("beside a refused claim", _reserved(doc, report, approved, "template"), "s_traits", "frequency_scope")


@gate("V060S3.T-CAVEAT.two_copies_refused")
def _s3_two_copies():
    with _s3_case() as (doc, approved):
        good = _assembled(doc, approved)
        report = _changed_report(good, lambda r: _sec(r, "s_carrier_status")["caveat_ids"].append("frequency_scope"))
        for hidden in (False, True):
            with patch.dict(sys.modules, {"jsonschema": None} if hidden else {}):
                _says("two copies", _reserved(doc, report, approved, "template"), "s_carrier_status",
                      "frequency_scope")


# ---------------------------------------------------------------------------------------------------------------
# S3a, step a5: the new section, claims and rules as `check`, the renderer and stage 3 give them (behavioral red
# until step a6c).
# ---------------------------------------------------------------------------------------------------------------
def _s3_errors(doc, report, approved, route=None):
    """(code, message) of `validate_report.check`. The route is passed when `check` takes one."""
    kwargs = {"approved": approved}
    if route is not None and "route" in inspect.signature(_mod("validate_report").check).parameters:
        kwargs["route"] = route
    return _validate(doc, report, **kwargs)


def _s3_codes(doc, report, approved, code):
    return [message for got, message in _s3_errors(doc, report, approved) if got == code]


S3_PROMPT_ITEM = {"rsid": "rs9000003", "label": "Example marker levels"}
S3_BCHE = "Deficiency of butyrylcholinesterase"


@contextlib.contextmanager
def _s3_prompt_case(text="<label> is a measure of the blood."):
    """A discussion prompt that has its own approved explanation beside the content of `content_panel`."""
    approved = approved_list()
    approved["entries"].append({"key": {"rsid": "rs9000003", "effect_allele": "A", "result_type": "discussion_prompt",
                                        "label": S3_PROMPT_ITEM["label"]},
                                "locus": _locus(9000003, alt="A"), "explanation": _explanation("example-prompt")})
    rows = list_texts()
    rows["example-prompt"] = _text_row("measure", text, S3_PROMPT_ITEM)
    with _texts(rows), _fixed_list(approved), _registered():
        panel = content_panel()
        panel["variants"][2]["explanation"] = _explanation("example-prompt")
        yield annotated(panel), approved


@contextlib.contextmanager
def _s3_gene_case(text="<gene> is a gene for a liver enzyme."):
    """A gene result with an approved explanation that calls for the PGF-02u claim (synthetic registry of the gene
    tests)."""
    tc = _mod("test_contracts")
    rows, approved = list_texts(), approved_list()
    rows["example-gene"] = _text_row("gene", text, GENE_ITEM)
    with tc.s2r7_registry():
        doc = tc.s2r7_pgx_doc(tc.s3b8_ambiguous_genes(), False)
        genes = [f for f in doc["findings"] if f.get("result_type") == "pgx_gene"]
        _require("one gene result", len(genes) == 1)
        genes[0]["explanation"] = _explanation("example-gene")
        doc["schema_version"] = "1.4.0"
        with _texts(rows), _fixed_list(approved):
            yield doc, approved


def _s3_run(doc, flags, replies="{}", approved=None):
    """One stage 3 run that must succeed; adds the report structure, the Markdown and the run record."""
    got = stage3_run(doc, flags, replies, approved=approved)
    _require("%r ends with 0: %r %r" % (flags, got["code"], got["stderr"][-300:]), got["code"] == 0)
    if "report.ir.json" in got["files"]:
        got["report"] = json.loads(got["files"]["report.ir.json"])
        got["markdown"] = got["files"]["report.md"]
        got["record"] = json.loads(got["files"]["report.run.json"])
    return got


def _no_model(_digest):
    raise RuntimeError("no model in this run")


def _full_reply(digest):
    """A full-mode reply that is accepted: the template report without the reserved content and without its label."""
    report = strip_reserved(_mod("run").template_ir(_s3_reply_doc[-1], digest))
    del report["generated_by"]
    return json.dumps(report)


_s3_reply_doc = []  # the findings document `_full_reply` answers for


def _claim_ids(report, section_id):
    return [c["claim_id"] for c in _sec(report, section_id)["claims"]]


def _cx_ids(report, kind=""):
    return {c["claim_id"] for s in report["sections"] for c in s["claims"] if c["claim_id"].startswith("cx_" + kind)}


def _holds_the_set(label, report):
    _require("%s: the report holds the new section" % label,
             "s_detected_first" in [s["section_id"] for s in report["sections"]])


@gate("V060S3.T-CX.order_after_the_main_claim")
def _s3_cx_order():
    with _s3_case() as (doc, approved):
        carrier, trait, prompt = _ids(doc)
        report = _s3_run(doc, ["--template-only"])["report"]
        want = {"s_carrier_status": ["cl_" + carrier, "cx_about_" + carrier, "cx_frequency_" + carrier],
                "s_traits": ["cl_" + trait, "cx_about_" + trait, "cx_direction_" + trait, "cx_frequency_" + trait],
                "s_discussion_prompts": ["cl_" + prompt]}
        for section_id, ids in want.items():
            _require("%s: %r" % (section_id, _claim_ids(report, section_id)), _claim_ids(report, section_id) == ids)
        _require("accepted", _s3_errors(doc, report, approved, "template") == [])


def _s3_by_state(kind):
    """{state: the cx_ ids of `kind` in the template report of the content document with every finding in that
    state}."""
    out = {}
    with _s3_case() as (doc, _approved):
        for state in _mod("prompts").STATE_ORDER:
            changed = copy.deepcopy(doc)
            for finding in changed["findings"]:
                finding["state"] = state
            report = _template(changed)
            carrier, trait, _prompt = _ids(doc)
            _require("%s: the explanation claims stand in every state: %r" % (state, _cx_ids(report, "about_")),
                     _cx_ids(report, "about_") == {"cx_about_" + carrier, "cx_about_" + trait})
            out[state] = _cx_ids(report, kind)
        return out, _ids(doc)


@gate("V060S3.T-CX.direction_only_when_detected")
def _s3_cx_direction():
    got, (_carrier, trait, _prompt) = _s3_by_state("direction_")
    for state, ids in got.items():
        _require("%s: %r" % (state, ids), ids == ({"cx_direction_" + trait} if state == "detected" else set()))


@gate("V060S3.T-CX.frequency_only_when_detected")
def _s3_cx_frequency():
    got, (carrier, trait, _prompt) = _s3_by_state("frequency_")
    for state, ids in got.items():
        want = {"cx_frequency_" + carrier, "cx_frequency_" + trait} if state == "detected" else set()
        _require("%s: %r" % (state, ids), ids == want)


@gate("V060S3.T-DL.section_place_and_content")
def _s3_section_place():
    for case in ("detected", "not_covered"):
        with _s3_case(case) as (doc, _approved):
            carrier, trait, prompt = _ids(doc)
            report = _s3_run(doc, ["--template-only"])["report"]
            order = [s["section_id"] for s in report["sections"]]
            _require("%s: first, directly before the Summary: %r" % (case, order),
                     order[:2] == ["s_detected_first", "s_summary"])
            section = report["sections"][0]
            _require("%s: the keys" % case, sorted(section) == ["caveat_ids", "claims", "section_id", "title"])
            _require("%s: the title" % case, section["title"] == "Results with a detected allele")
            want = (["dl_" + carrier, "dl_" + prompt, "dl_" + trait, "dl_scope"] if case == "detected"
                    else ["dl_empty", "dl_counts", "dl_scope"])
            _require("%s: the lines: %r" % (case, _claim_ids(report, "s_detected_first")),
                     _claim_ids(report, "s_detected_first") == want)
    legacy = _s3_run(_legacy_doc(), ["--template-only"])["report"]
    _require("a legacy report has no such section",
             "s_detected_first" not in [s["section_id"] for s in legacy["sections"]])


def _printed_section(markdown, title):
    lines = markdown.split("\n")
    _require("one printed section %r" % title, lines.count("## " + title) == 1)
    start = lines.index("## " + title) + 1
    end = next((i for i in range(start, len(lines)) if lines[i].startswith("## ")), len(lines))
    return "\n".join(lines[start:end])


@gate("V060S3.T-DL.refusals_through_stage_3")
def _s3_line_refusals():
    """RD-42, RD-43 through stage 3: exit 1, the finding named, nothing written and no request, on every route."""
    def no_chromosome(finding):
        del finding["chromosome"]

    def no_markers(finding):
        finding["pgx"]["detected_markers"] = []

    def other_markers(finding):
        finding["pgx"]["detected_markers"] = finding["pgx"]["detected_markers"][:1] + ["rs9000999"]
    for case, index, edit in ((_s3_case, 0, no_chromosome), (_s3_gene_case, 0, no_markers),
                              (_s3_gene_case, 0, other_markers)):
        with case() as (doc, _approved):
            changed = copy.deepcopy(doc)
            finding = changed["findings"][index]
            _require("the finding is detected", finding["state"] == "detected")
            edit(finding)
            for hidden in (False, True):
                with patch.dict(sys.modules, {"jsonschema": None} if hidden else {}):
                    for flags in (["--template-only"], ["--mode", "full"], ["--mode", "skeleton"],
                                  ["--mode", "full", "--print-payload"], ["--mode", "skeleton", "--print-payload"]):
                        got = stage3_run(changed, flags)
                        label = "%s %r" % (edit.__name__, flags)
                        _require("%s: exit 1: %r %r" % (label, got["code"], got["stderr"][-300:]), got["code"] == 1)
                        _require("%s: nothing written, no request" % label,
                                 not got["written"] and not got["requests"] and not got["stdout"])
                        _require("%s: the finding is named: %r" % (label, got["stderr"]),
                                 "the report cannot be written" in got["stderr"]
                                 and finding["finding_id"] in got["stderr"])


@gate("V060S3.T-DL.caveats_and_no_read_more")
def _s3_section_caveats():
    with _s3_case() as (doc, _approved):
        doc["findings"][1]["confidence"]["array_reliability"]["rarity_class"] = "rare"
        got = _s3_run(doc, ["--template-only"])
        printed = _printed_section(got["markdown"], "Results with a detected allele")
        caveats = _sec(got["report"], "s_detected_first")["caveat_ids"]
        _require("the caveats of the Summary", caveats == _sec(got["report"], "s_summary")["caveat_ids"])
        _require("a rare detected result: %r" % caveats, "rare_ppv" in caveats)
        _require("the printed caveat", _mod("caveats").CAVEAT_REGISTRY["rare_ppv"] in printed)
        _require("no Read more in the printed section", "**Read more**" not in printed)
        _require("other sections keep it",
                 "**Read more**" in _printed_section(got["markdown"], "Traits"))
        # step b1: the reference layout ends the section with its list, and neither layout prints "Read more" there
        _require("the reference layout: the list of the section", S3_REFERENCES in printed)
        inline = _printed_section(_mod("render_report").render(doc, got["report"], layout="inline"),
                                  "Results with a detected allele")
        _require("the inline layout: no Read more and no list",
                 "**Read more**" not in inline and S3_REFERENCES not in inline)


@gate("V060S3.T-R13.check_reports_the_rule")
def _s3_check_reports():
    """Every case of the tables of rule R13 again, through `check`, with and without the schema package."""
    _THROUGH_CHECK.append(True)
    try:
        for hidden in (False, True):
            with patch.dict(sys.modules, {"jsonschema": None} if hidden else {}):
                for table in (_s3_accepted, _s3_unknown_id, _s3_one_finding, _s3_content_citations, _s3_numbers,
                              _s3_line_only, _s3_section_object, _s3_claims_and_sections, _s3_prose, _s3_routes,
                              _s3_caveat, _s3_two_copies):
                    table()
    finally:
        _THROUGH_CHECK.pop()
    for case in ("detected", "no_call"):
        with _s3_case(case) as (doc, approved):
            for generated_by, route in (("template", "template"), ("model", "skeleton")):
                got = _s3_errors(doc, _assembled(doc, approved, generated_by), approved, route)
                _require("%s %s: the complete report passes every rule: %r" % (case, route, got), got == [])
    with _s3_case() as (doc, approved):
        first, second = doc["findings"][0]["finding_id"], doc["findings"][1]["finding_id"]
        doc["contradictions"] = [{"contradiction_id": "c_00000000aa01", "finding_ids": [first, second],
                                  "kind": "other", "description": "Invented: two records disagree."}]
        good = _assembled(doc, approved)
        _require("accepted with its own contradiction section", _s3_errors(doc, good, approved, "template") == [])

        def only_forbidden(r):
            r["sections"].remove(_sec(r, "s_c_00000000aa01"))
            _sec(r, "s_detected_first").update(contradiction_ids=["c_00000000aa01"])
        got = _s3_errors(doc, _changed_report(good, only_forbidden), approved, "template")
        _require("named only in the list section: R13: %r" % got,
                 any(code == "R13" and "s_detected_first" in message for code, message in got))
        nowhere = _changed_report(good, lambda r: r["sections"].remove(_sec(r, "s_c_00000000aa01")))
        codes = [code for code, _message in _s3_errors(doc, nowhere, approved, "template")]
        _require("named nowhere: rule R5 alone: %r" % codes, codes == ["R5"])


@gate("V060S3.T-R13.part_1")
def _s3_part_1():
    for case in (_s3_case, _s3_prompt_case, _s3_gene_case):
        with case() as (doc, approved):
            good = _assembled(doc, approved)
            claims = [c for s in good["sections"] for c in s["claims"] if c["claim_id"].startswith(("cx_", "dl_"))]
            _require("there are reserved claims", len(claims) > 1)
            for claim in claims:
                cid = claim["claim_id"]
                where = "s_detected_first" if cid.startswith("dl_") else cid
                changed = _changed_report(good, lambda r: _claim(r, cid).update(text=claim["text"][:-1] + "!"))
                _says("%s with one changed character" % cid, _s3_codes(doc, changed, approved, "R13"), where)

                def move(r):
                    moved = copy.deepcopy(_claim(r, cid))
                    _drop(r, cid)
                    _sec(r, "s_summary")["claims"].append(moved)
                _says("%s in a wrong place" % cid,
                      _s3_codes(doc, _changed_report(good, move), approved, "R13"), cid)


@gate("V060S3.T-R13.no_second_home_own_section")
def _s3_own_section():
    message = "is cited only by the Summary, not by a result section"
    with _s3_case() as (doc, approved):
        trait, finding = _ids(doc)[1], doc["findings"][1]["finding_id"]
        good = _assembled(doc, approved)
        for label, kinds in (("while the list line stays",
                              ("cl_", "cx_about_", "cx_direction_", "cx_frequency_")),
                             ("while cx_about stays", ("cl_", "cx_direction_", "cx_frequency_"))):
            report = _changed_report(good, lambda r: [_drop(r, kind + trait) for kind in kinds])
            _says(label, _s3_codes(doc, report, approved, "R7"), finding, message)
    with _s3_prompt_case() as (doc, approved):
        prompt, finding = _ids(doc)[2], doc["findings"][2]["finding_id"]
        good = _assembled(doc, approved, "model")
        _require("the explanation claim stays", "cx_about_" + prompt in _cx_ids(good))
        report = _changed_report(good, lambda r: _drop(r, "cl_" + prompt))
        _says("a new type", _s3_codes(doc, report, approved, "R7"), finding, "is not cited by its section")


@gate("V060S3.T-R13.no_second_home_cited_at_all")
def _s3_cited_at_all():
    with _s3_case() as (doc, approved):
        finding = doc["findings"][1]["finding_id"]

        def remove(r):
            for section in r["sections"]:
                kept = []
                for claim in section["claims"]:
                    if not claim["claim_id"].startswith(("cx_", "dl_")):
                        claim["citations"] = [c for c in claim["citations"] if c["finding_id"] != finding]
                    if claim["citations"]:
                        kept.append(claim)
                section["claims"] = kept
        report = _changed_report(_assembled(doc, approved), remove)
        _require("only reserved citations are left",
                 {c["claim_id"][:3] for s in report["sections"] for c in s["claims"]
                  if any(x["finding_id"] == finding for x in c["citations"])} == {"dl_", "cx_"})
        _says("cited by no ordinary claim", _s3_codes(doc, report, approved, "R7"), finding,
              "is neither cited nor listed in omitted_findings")


def _s3_retitled(report):
    """The report with an `s_detected_first` that rule R13 does not accept."""
    return _changed_report(report, lambda r: _sec(r, "s_detected_first").update(title="Other title"))


@gate("V060S3.T-RULES.r9")
def _s3_r9():
    with _s3_case() as (doc, approved):
        carrier = _ids(doc)[0]
        good = _assembled(doc, approved)
        _require("accepted section: %r" % _s3_codes(doc, good, approved, "R9"),
                 _s3_codes(doc, good, approved, "R9") == [])

        def mix(r):
            claim = dict(copy.deepcopy(_claim(r, "cl_" + carrier)), claim_id="cl_mixed")
            _sec(r, "s_traits")["claims"].append(claim)
        _says("a mixed result section", _s3_codes(doc, _changed_report(good, mix), approved, "R9"), "s_traits")
        _says("a refused list section", _s3_codes(doc, _s3_retitled(good), approved, "R9"), "s_detected_first")


@gate("V060S3.T-RULES.r10")
def _s3_r10():
    with _s3_case("not_covered") as (doc, approved):
        carrier = _ids(doc)[0]
        good = _assembled(doc, approved)
        _require("accepted section and explanation claims: %r" % _s3_codes(doc, good, approved, "R10"),
                 _s3_codes(doc, good, approved, "R10") == [])
        for claim_id in ("cl_" + carrier, "cx_about_" + carrier):
            report = _changed_report(good, lambda r: _claim(r, claim_id).update(text="This marker is listed here."))
            _says(claim_id, _s3_codes(doc, report, approved, "R10"), claim_id)
        _says("a refused list section", _s3_codes(doc, _s3_retitled(good), approved, "R10"), "s_detected_first")


@gate("V060S3.T-RULES.r12_frame")
def _s3_r12_frame():
    with _s3_prompt_case() as (doc, approved):
        prompt = _ids(doc)[2]
        good = _assembled(doc, approved)
        _require("accepted: %r" % _s3_codes(doc, good, approved, "R12"), _s3_codes(doc, good, approved, "R12") == [])
        for claim_id in ("cl_" + prompt, "cx_about_" + prompt):
            report = _changed_report(good, lambda r: _claim(r, claim_id).update(text="A changed sentence."))
            _says(claim_id, _s3_codes(doc, report, approved, "R12"), claim_id, "not the closed frame")


@gate("V060S3.T-RULES.r12_place")
def _s3_r12_place():
    with _s3_prompt_case() as (doc, approved):
        prompt = _ids(doc)[2]
        good = _assembled(doc, approved)
        _require("accepted: %r" % _s3_codes(doc, good, approved, "R12"), _s3_codes(doc, good, approved, "R12") == [])
        _says("a refused list section", _s3_codes(doc, _s3_retitled(good), approved, "R12"),
              "s_detected_first/dl_" + prompt, "a claim outside")


@gate("V060S3.T-RULES.r2_pgf02u")
def _s3_r2_pgf():
    with _s3_gene_case() as (doc, approved):
        gene = doc["findings"][0]["finding_id"][2:]
        good = _assembled(doc, approved)
        said = lambda report: [m for m in _s3_codes(doc, report, approved, "R2") if "PGF-02u" in m]
        _require("accepted: %r" % said(good), said(good) == [])
        for claim_id in ("cl_" + gene, "cx_about_" + gene):
            report = _changed_report(good, lambda r: _claim(r, claim_id).update(text="A changed sentence."))
            _says(claim_id, said(report), claim_id)


@gate("V060S3.T-RULES.own_section")
def _s3_rules_own():
    with _s3_case() as (doc, approved):
        carrier, finding = _ids(doc)[0], doc["findings"][0]["finding_id"]
        good = _assembled(doc, approved)
        _require("accepted: %r" % _s3_codes(doc, good, approved, "R7"), _s3_codes(doc, good, approved, "R7") == [])
        report = _changed_report(good, lambda r: _drop(r, "cl_" + carrier))
        _says("the main claim missing", _s3_codes(doc, report, approved, "R7"), finding)


S3_SCAN_CASES = (
    (_s3_prompt_case, "discussion_prompt", "<label> is a diagnosis of the blood."),
    (_s3_prompt_case, "discussion_prompt", "<label> shows your marker levels."),
    (_s3_gene_case, "pgx_gene", "<gene> is a diagnosis for a liver enzyme."),
    (_s3_gene_case, "pgx_gene", "<gene> is normal for a liver enzyme."))


def _s3_scanned(doc, approved, report_of):
    """The R12 and R13 messages of the complete report of one scan case, those of the explanation claim for R12."""
    report = _assembled(doc, approved)
    claim_id = "cx_about_" + report_of
    _require("the explanation claim is there", claim_id in _cx_ids(report))
    errors = _s3_errors(doc, report, approved)
    return claim_id, [m for c, m in errors if c == "R13"], [m for c, m in errors if c == "R12" and claim_id in m]


@gate("V060S3.T-R12.explanation_claim_is_scanned")
def _s3_r12_scanned():
    for case, result_type, text in S3_SCAN_CASES:
        with case(text) as (doc, approved):
            found = [f for f in doc["findings"] if f.get("result_type") == result_type]
            claim_id, r13, r12 = _s3_scanned(doc, approved, found[0]["finding_id"][2:])
            _require("%r: rule R13 accepts the claim: %r" % (text, r13), r13 == [])
            _says(text, r12, claim_id, "forbidden wording for %s" % result_type)
            _require("%r: the word scan is the only refusal: %r" % (text, r12),
                     all("forbidden wording for %s" % result_type in m for m in r12))


@gate("V060S3.T-R12.refusal_is_the_word_scan")
def _s3_r12_control():
    for case, result_type, text in S3_SCAN_CASES:
        with case(text) as (doc, approved):
            found = [f for f in doc["findings"] if f.get("result_type") == result_type]
            with _patched(_mod("validate_report"), "r12_hits", lambda *_args, **_kwargs: []):
                _claim_id, _r13, r12 = _s3_scanned(doc, approved, found[0]["finding_id"][2:])
            _require("%r: without the word scan there is no R12: %r" % (text, r12), r12 == [])


def _s3_route_runs(doc, prompt_only):
    """(label, document, flags, replies, the route of the last check of the run) for every way stage 3 ends."""
    trait = _ids(doc)[1]
    return (("template only", doc, ["--template-only"], "{}", "template"),
            ("skeleton fallback", doc, ["--mode", "skeleton"], _no_model, "template"),
            ("full fallback", doc, ["--mode", "full"], _no_model, "template"),
            ("nothing to narrate", prompt_only, ["--mode", "full"], _no_model, "template"),
            ("skeleton without prose", doc, ["--mode", "skeleton"], "{}", "template"),
            ("skeleton with prose", doc, ["--mode", "skeleton"],
             json.dumps({"cl_" + trait: "The array reported this marker."}), "skeleton"),
            ("full accepted", doc, ["--mode", "full"], _full_reply, "full"))


@gate("V060S3.T-ROUTE.fallbacks_name_the_template_route")
def _s3_fallback_routes():
    validator = _mod("validate_report")
    real = validator.check
    with _s3_case() as (doc, _approved):
        prompt_only = annotated(_panel([new_type_panel()["variants"][2]]))
        _s3_reply_doc.append(doc)
        try:
            for label, document, flags, replies, route in _s3_route_runs(doc, prompt_only):
                routes = []

                def spy(*args, **kwargs):
                    routes.append(kwargs.get("route"))
                    return real(*args, **kwargs)
                with _patched(validator, "check", spy):
                    _s3_run(document, flags, replies)
                _require("%s: the routes of the checks: %r" % (label, routes), bool(routes) and routes[-1] == route)
                _require("%s: no check leaves the route open: %r" % (label, routes), None not in routes)
        finally:
            _s3_reply_doc.pop()


RESERVED_IN_REQUEST = re.compile(r"cx_|dl_|s_detected_first|frequency_scope|"
                                 r"\"field_path\"\s*:\s*\"(?:direction|frequency|explanation)")


@gate("V060S3.T-ROUTE.requests_hold_no_reserved_content")
def _s3_requests_clean():
    with _s3_case() as (doc, _approved):
        for label, extra in ENDPOINTS:
            for mode, replies in (("full", '{"sections": []}'), ("skeleton", "{}")):
                got = _s3_run(doc, ["--mode", mode] + extra, replies)
                _holds_the_set("%s %s" % (mode, label), got["report"])
                _require("%s: the written report holds claims" % label, len(_cx_ids(got["report"])) == 5)
                printed = _s3_run(doc, ["--mode", mode, "--print-payload"] + extra)["stdout"]
                texts = _messages_text(got) + [printed]
                _require("%s %s: something was built" % (mode, label), bool(got["requests"]) and bool(printed))
                for text in texts:
                    hit = RESERVED_IN_REQUEST.search(text)
                    _require("%s %s: reserved content in a request: %r" % (mode, label, hit), hit is None)


@gate("V060S3.T-ROUTE.requests_differ_in_three_places_only")
def _s3_requests_same():
    with _s3_case():
        twin, doc = approved_pair()
        for label, extra in ENDPOINTS:
            for mode, replies in (("full", '{"sections": []}'), ("skeleton", "{}")):
                mine, base = (_s3_run(d, ["--mode", mode] + extra, replies) for d in (doc, twin))
                _holds_the_set("%s %s" % (mode, label), mine["report"])
                _require("the content document has its claims", bool(_cx_ids(mine["report"])))
                _require("%s %s: requests differ outside the three places" % (mode, label),
                         [normalized(t, mine, True) for t in _messages_text(mine)]
                         == [normalized(t, base, False) for t in _messages_text(base)])


def _escaped(value):
    return "\\u%04x%s" % (ord(value[0]), value[1:])


S3_RESERVED_KINDS = (  # (key, value, the value is a list)
    ("claim_id", "cx_about_000000000000", False), ("claim_id", "dl_scope", False),
    ("section_id", "s_detected_first", False), ("caveat_ids", "frequency_scope", True),
    ("field_path", "direction.value", False), ("field_path", "frequency", False),
    ("field_path", "explanation.text_id", False))


def _reserved_replies(key, value, listed):
    """(label, reply text) for one kind of reserved content in every place of RD-79."""
    def part(v):
        return ('"%s":["%s"]' if listed else '"%s":"%s"') % (key, v)
    plain, hidden = part(value), part(_escaped(value))
    _require("the escaped form hides the value", value not in hidden)
    doubled = '{"sections":[{"claims":[{%s,"%s":"x"}]}]}' % (hidden, key)
    return (
        ("in the Summary", '{"sections":[{"section_id":"s_summary","claims":[{%s}]}]}' % plain),
        ("in a dropped section", '{"sections":[{"section_id":"s_discussion_prompts","claims":[{%s}]}]}' % plain),
        ("in invalid JSON", '{"sections":[{%s}' % plain),
        ("under a doubled key", doubled),
        ("escaped", '{"sections":[{%s}]}' % hidden),
        ("escaped in invalid JSON", '{"sections":[{%s}' % hidden),
        ("escaped in a code fence", '```json\n{"sections":[{%s}]}\n```' % hidden))


@gate("V060S3.T-REPLY.discarded_whole")
def _s3_discarded():
    with _s3_case() as (doc, _approved):
        for key, value, listed in S3_RESERVED_KINDS:
            for place, reply in _reserved_replies(key, value, listed):
                for mode in ("full", "skeleton"):
                    label = "%s %r %s, %s mode" % (key, value, place, mode)
                    got = _s3_run(doc, ["--mode", mode, "--attempts", "3"], reply)
                    _require("%s: no later request: %d" % (label, len(got["requests"])), len(got["requests"]) == 1)
                    built_in = _mod("run").template_ir(doc, got["hash"])
                    _require("%s: the built-in report" % label, got["report"] == built_in)
                    _holds_the_set(label, got["report"])
                    _require("%s: the record: %r" % (label, got["record"]["attempt_violations"]),
                             got["record"]["attempt_violations"] == [["R13"]] and got["record"]["used_fallback"])


@gate("V060S3.T-REPLY.other_replies_are_not_discarded")
def _s3_not_discarded():
    near = json.dumps({"sections": [{"claims": [{"citations": [{"field_path": "directions.x"}],
                                                 "text": "acx_1 xdl_2 the direction and frequency explanation"}]}]})
    with _s3_case() as (doc, _approved):
        trait = _ids(doc)[1]
        got = _s3_run(doc, ["--mode", "full", "--attempts", "3"], near)
        _require("near words get the repair requests: %d" % len(got["requests"]), len(got["requests"]) == 3)
        got = _s3_run(doc, ["--mode", "skeleton"], json.dumps({"cl_" + trait: "The array reported this marker."}))
        _require("plain prose is accepted", got["report"]["generated_by"] == "model" and len(got["requests"]) == 1)
        _holds_the_set("narrated", got["report"])
        _s3_reply_doc.append(doc)
        try:
            got = _s3_run(doc, ["--mode", "full"], _full_reply)
        finally:
            _s3_reply_doc.pop()
        _require("an accepted full reply: %r" % got["record"], len(got["requests"]) == 1
                 and not got["record"]["used_fallback"])
        _require("it holds no reserved content", not _cx_ids(got["report"])
                 and "s_detected_first" not in [s["section_id"] for s in got["report"]["sections"]])


@gate("V060S3.T-CAVEAT.registry_and_requests")
def _s3_caveat_registry():
    caveats = _mod("caveats")
    _require("the caveat is registered with its text",
             caveats.CAVEAT_REGISTRY.get("frequency_scope") == getattr(caveats, "FREQUENCY_SCOPE_TEXT", ""))
    for case in (_s3_case, _s3_prompt_case, _s3_gene_case):
        with case() as (doc, _approved):
            got = _s3_run(doc, ["--template-only"])
            for section in got["report"]["sections"]:
                if section["section_id"] in ("s_discussion_prompts", "s_pgx"):
                    _require("never in %s" % section["section_id"], "frequency_scope" not in section["caveat_ids"])
            for label, extra in ENDPOINTS:
                for mode in ("full", "skeleton"):
                    text = _s3_run(doc, ["--mode", mode, "--print-payload"] + extra)["stdout"]
                    if mode == "full" and text:
                        _require("%s: the caveat ids are offered" % label, "array_limits" in text)
                    _require("%s %s: never offered to a model" % (mode, label),
                             "frequency_scope" not in text and caveats.FREQUENCY_SCOPE_TEXT not in text)


@gate("V060S3.T-APPROVED.stage_3_entry")
def _s3_approved_entry():
    """`run.main(argv, approved=...)` without the fixed loader: every route and both checks take the given list."""
    approved = approved_list()
    with _texts(list_texts()), _registered():
        with _fixed_list(approved):  # the annotator only; stage 3 gets the list as its argument
            doc = annotated(content_panel())
        trait = _ids(doc)[1]
        _s3_reply_doc.append(doc)
        try:
            for flags, replies in ((["--template-only"], "{}"), (["--mode", "skeleton"], "{}"),
                                   (["--mode", "skeleton"], _no_model), (["--mode", "full"], _full_reply),
                                   (["--mode", "full"], _no_model)):
                got = _s3_run(doc, flags, replies, approved=approved)
                if replies != _full_reply:
                    _require("%r: the claims of the given list: %r" % (flags, _cx_ids(got["report"])),
                             "cx_direction_" + trait in _cx_ids(got["report"]))
                else:
                    _require("an accepted full reply", not got["record"]["used_fallback"])
            for mode in ("full", "skeleton"):
                _require("the payload is printed", bool(_s3_run(doc, ["--mode", mode, "--print-payload"],
                                                               approved=approved)["stdout"]))
        finally:
            _s3_reply_doc.pop()


# The base projections (RD-85) of the template reports, taken at the commit before the template changed:
# (sha256 of the report structure, sha256 of its Markdown in the inline layout).
S3_BASE_PINS = {
    ("new_type", "detected"): ("b9e7909535b7b3d270e2d600735cc435d69c54232c9147c027aa8deeb10e5279",
                               "47e4feb12736c0d6589a68989a28bcadf0d99ab53666b1835c3a7fa9281dc7b3"),
    ("new_type", "not_covered"): ("18a678fc6701a06e8ebf3fe0f676fc2425f79c14617e45b1440be6bb07fab7af",
                                  "956d44fec7c14079c23a2e6b202d2ad56f3724e2e0b41165f1372f0e4816fbfb"),
    ("new_type", "no_call"): ("7a7f9c33dd91c8cc442538f7f0babbda37b0a1867c2bf4f5241f611aa559f110",
                              "9e0500769373a004a9dd73333525dd65dea759dbf0b3d6bfa4f62ab1d7d589e0"),
    ("trait", "detected"): ("af75ff35d26658c2175812e0a1d9a3d86e1f9fa7fdb20079264aedbae9a0808b",
                            "fb1ec54309eb421cf252d5873f018b11837da5657d714808bfb472a20ffaaddd"),
    ("trait", "not_covered"): ("77ecdc481a5a8d6da8937b3ae3517ffe1c30f218554553aad58f22a5fdac725f",
                               "112ad93262ba0fedaf963bffb567973915ce55478f309b9588bef7c13b9a6a0a"),
    ("trait", "no_call"): ("96e4264e7da07d1f3310a91a2a9fc8d94884dae5a63119b6b62e07a17d56f6ca",
                           "8bda22a82305167895ebbcd83cfc20593bcd724d26fcdc586bdc348ccd3cfe94")}
S3_ONE_TRAIT_PIN = ("a35b1a1d059558338822abe009dddf7d0fe6c87ca9a8ee048845e005b92fa414",
                    "b3da92cfb3bf64012f4a4763828d94156ef81f15fdab941c398ff677d4c27cc9")
S3_SHIPPED_PINS = {
    "raw.release.synthetic.txt": ("4c57cfc826d5fcbefe8b4f891330216b4db80130b19ac8cd62a7460aa6443198",
                                  "f68251920fbc163845d5b5cebf478548b9505ed87ba7a8c0778f7960cd2fdd7a"),
    "raw.release.synthetic.states.txt": ("158a395b8b2d6e1ab0e1dc0d5b2b8533619e1c8e9ea6a13f5cb57d232f99b7c4",
                                         "0622dc5913257e30dd1a9c76e17d6ed32b9ce5fec0141ae35304f80c9bc3a6ce")}


def _base_projection(doc, report, rows):
    """The two digests of the base projection of one document and its report."""
    return (_sha(project_structure(report)), _sha(project_markdown(project_findings(doc, rows), report)))


@gate("V060S3.T-PROJ.structure_of_every_pinned_fixture")
def _s3_proj_every():
    with _registered():
        for name, panel in PANELS:
            for case in RAW_CASES:
                doc = annotated(panel(), case)
                report = _template(doc)
                _holds_the_set("%s %s" % (name, case), report)
                got = _base_projection(doc, report, [])
                _require("%s %s: the base: %r" % (name, case, got), got == S3_BASE_PINS[name, case])
    for case in RAW_CASES:
        with _s3_case(case) as (doc, _approved):
            report = _template(doc)
            _holds_the_set("content %s" % case, report)
            _require("content %s: it has claims" % case, bool(_cx_ids(report)))
            got = _base_projection(doc, report, [PAYLOAD_ROW])
            _require("content %s: the base of the same panel without content: %r" % (case, got),
                     got == S3_BASE_PINS["new_type", case])
            changed = _changed_report(report, lambda r: _claim(r, "cl_" + _ids(doc)[1]).update(text="Other."))
            _require("a changed existing claim is caught",
                     _base_projection(doc, changed, [PAYLOAD_ROW])[0] != got[0])
            other = copy.deepcopy(doc)
            other["provenance"]["manifest_row_count"] += 1
            _require("a changed finding value is caught",
                     _base_projection(other, report, [PAYLOAD_ROW])[1] != got[1])


def _swap_main_claims(claims):
    first, second = [i for i, c in enumerate(claims) if not c["claim_id"].startswith("cx_")][:2]
    claims[first], claims[second] = claims[second], claims[first]


@gate("V060S3.T-PROJ.shipped_panel_differs_only_as_permitted")
def _s3_proj_shipped():
    claims_seen = set()
    for fixture, pin in sorted(S3_SHIPPED_PINS.items()):
        doc, twin = shipped_pair(fixture)
        for document, rows in ((doc, list_source_rows()), (twin, [])):
            document["provenance"]["pipeline_version"] = "0.0.0"
            report = _template(document)
            _holds_the_set(fixture, report)
            got = _base_projection(document, report, rows)
            _require("%s: the base: %r" % (fixture, got), got == pin)
        report = _template(doc)
        claims_seen |= _cx_ids(report)
        section = next(s["section_id"] for s in report["sections"][2:]
                       if len([c for c in s["claims"] if not c["claim_id"].startswith("cx_")]) > 1)
        for label, edit in (
                ("the text of a claim", lambda r: _sec(r, section)["claims"][0].update(text="Other.")),
                ("the order of claims", lambda r: _swap_main_claims(_sec(r, section)["claims"])),
                ("the order of citations", lambda r: _sec(r, section)["claims"][0]["citations"].reverse()),
                ("a title", lambda r: _sec(r, section).update(title="Other")),
                ("the order of sections", lambda r: r["sections"].append(r["sections"].pop(-2))),
                ("a caveat", lambda r: _sec(r, section)["caveat_ids"].pop()),
                ("the Summary", lambda r: _sec(r, "s_summary")["claims"].pop())):
            changed = _changed_report(report, edit)
            _require("%s: %s is not seen" % (fixture, label),
                     _base_projection(doc, changed, list_source_rows()) != pin)
        for label, edit in (("a provenance value", lambda d: d["provenance"].update(manifest_row_count=1)),
                            ("a source row that was there",
                             lambda d: d["provenance"]["annotation_snapshots"].pop(0))):
            other = copy.deepcopy(doc)
            edit(other)
            _require("%s: %s is not seen" % (fixture, label),
                     _base_projection(other, report, list_source_rows()) != pin)
    _require("the shipped content gives claims", bool(claims_seen))


@gate("V060S3.T-PROJ.trait_only_panel")
def _s3_proj_trait():
    with _with_texts_and_list():
        panel = _panel([content_panel()["variants"][1]])
        panel["sources"].append(dict(PAYLOAD_ROW))
        doc = annotated(panel)
        twin = annotated(_panel([new_type_panel()["variants"][1]]))
        for document, rows in ((doc, [PAYLOAD_ROW]), (twin, [])):
            report = _template(document)
            _holds_the_set("one trait", report)
            got = _base_projection(document, report, rows)
            _require("one trait: the base: %r" % (got,), got == S3_ONE_TRAIT_PIN)
        _require("the content document has its claims", len(_cx_ids(_template(doc))) == 3)


@gate("V060S3.T-PROJ.stray_dl_claim_is_an_error")
def _s3_proj_stray():
    with _s3_case() as (doc, _approved):
        report = _template(doc)
        _holds_the_set("content", report)
        line = copy.deepcopy(_sec(report, "s_detected_first")["claims"][0])
        for section_id in ("s_summary", "s_traits"):
            stray = _changed_report(report, lambda r: _sec(r, section_id)["claims"].append(line))
            before = copy.deepcopy(stray)
            try:
                project_structure(stray)
            except AssertionError:
                pass
            else:
                _require("a dl_ claim in %s is an error of the helper" % section_id, False)
            _require("the helper changes nothing", stray == before)


def _cited_condition(doc, claim):
    """The label of the one finding a claim cites, or the empty string."""
    cited = {c["finding_id"] for c in claim["citations"]}
    labels = [f.get("condition") or "" for f in doc["findings"] if f["finding_id"] in cited]
    return labels[0] if len(labels) == 1 else ""


def _historical_hits(doc, claims):
    """The hits of the historical word scan of the release-panel tests over the texts of `claims`."""
    scan = _mod("test_release_panel")._s3_scan
    return [hit for claim in claims for hit in scan(claim["text"], _cited_condition(doc, claim))]


@gate("V060S3.T-PROJ.bche_fixture")
def _s3_proj_bche():
    approved = approved_list()
    approved["entries"][0]["key"]["label"] = S3_BCHE
    rows = list_texts()
    rows["example-condition"]["applies_to"][0]["label"] = S3_BCHE
    with _texts(rows), _fixed_list(approved), _registered():
        panel = content_panel()
        panel["variants"][0].update(gene="BCHE", condition=S3_BCHE)
        doc = annotated(panel)
        got = _s3_run(doc, ["--template-only"])
        report = got["report"]
        _holds_the_set("BCHE", report)
        carrier = _ids(doc)[0]
        _require("the frequency claim prints a percentage",
                 "%" in _claim(report, "cx_frequency_" + carrier)["text"])
        _require("the explanation starts with the label",
                 _claim(report, "cx_about_" + carrier)["text"].startswith(S3_BCHE + " "))
        # pin move v0.6.0 S3b (RD-51): was `_inline_line(claim) in printed` for every claim; the printed line is now
        # the claim text with its marker, checked per section and in order (the sheet's row RD-85)
        _check_markers(got["markdown"], report)
        projected = [c for s in project_structure(report)["sections"] for c in s["claims"]]
        listed = _sec(report, "s_detected_first")["claims"]
        _require("the projected scan: %r" % _historical_hits(doc, projected), not _historical_hits(doc, projected))
        _require("the list scan: %r" % _historical_hits(doc, listed), not _historical_hits(doc, listed))
        _require("the new claims pass their frames", _s3_errors(doc, report, approved, "template") == [])
        content = _mod("content")
        for claim in (c for s in report["sections"] for c in s["claims"] if c["claim_id"].startswith("cx_")):
            _require("%s: no per-copy claim" % claim["claim_id"], not content.PER_COPY_RE.search(claim["text"]))

        def with_word(claim_id):
            return _changed_report(report, lambda r: _claim(r, claim_id).update(
                text=_claim(r, claim_id)["text"] + " You should treat it."))
        changed = with_word("cl_" + carrier)
        _require("a word in an existing claim is caught", _historical_hits(
            doc, [c for s in project_structure(changed)["sections"] for c in s["claims"]]))
        changed = with_word("dl_" + carrier)
        _require("a word in a list line is caught",
                 _historical_hits(doc, _sec(changed, "s_detected_first")["claims"]))
        _says("a word in a cx_ claim is caught",
              _s3_codes(doc, with_word("cx_about_" + carrier), approved, "R13"), "cx_about_" + carrier)


# ---------------------------------------------------------------------------------------------------------------
# S3a, after the mutant run: each gate here states one rule that no earlier gate told apart from its removal.
# ---------------------------------------------------------------------------------------------------------------
def _s3_refused(label, build, finding, *parts):
    try:
        build(finding)
    except ValueError as exc:
        _require("%s: the refusal names %r: %s" % (label, parts, exc),
                 all(part in str(exc) for part in (finding["finding_id"],) + parts))
    else:
        raise GateError("%s: not refused" % label)


@gate("V060S3.T-DL.builder_refusals")
def _s3_builder_refusals():
    _s3_refused("a result type without a section", _builder("RDF-01"), _s3f(result_type="other_type"),
                "result_type")
    _s3_refused("a gene result with alleles and no chromosome", _builder("RDF-05"), _s3g(chromosome=None),
                "chromosome")
    nothing = _s3g(detected=[])
    for marker in nothing["pgx"]["defining_markers"]:
        marker["state"] = "covered_reference"
    _s3_refused("a detected gene result with no detected marker", _builder("RDF-05"), nothing,
                "pgx.detected_markers")


@gate("V060S3.T-R13.failed_items_are_named")
def _s3_named_items():
    with _s3_case() as (doc, approved):
        carrier, _trait, _prompt = _ids(doc)
        good = _assembled(doc, approved)
        about = "cx_about_" + carrier

        def says(label, edit, *parts):
            report = _changed_report(good, edit)
            _says(label, _reserved(doc, report, approved, "template"), *parts)

        says("one more key", lambda r: _claim(r, about).update(note="x"), about, "keys differ")
        says("a finding's claims twice in its section", lambda r: _sec(r, "s_carrier_status")["claims"].extend(
            copy.deepcopy(_sec(r, "s_carrier_status")["claims"])), about, "stands more than once")
        says("a claim missing", lambda r: _drop(r, about), about, "is missing")
        says("a result section twice", lambda r: r["sections"].append(copy.deepcopy(_sec(r, "s_traits"))),
             "s_traits", "claim list expected once")
        for label, value in (("a string", "frequency_scope"), ("a mapping", {"frequency_scope": True})):
            says("caveat_ids as %s" % label, lambda r: _sec(r, "s_summary").update(caveat_ids=value),
                 "s_summary", "frequency_scope")


@gate("V060S3.T-R13.unbuildable_section")
def _s3_unbuildable():
    """A list section beside a finding that no frame accepts is refused, and no amendment is granted to it."""
    with _s3_case() as (doc, approved):
        good = _assembled(doc, approved)
        broken = copy.deepcopy(doc)
        del broken["findings"][0]["chromosome"]
        got = _reserved(broken, good, approved, "template")
        _says("the failed frame is named", got, "s_detected_first", "cannot be built",
              broken["findings"][0]["finding_id"])
        _says("the section is not accepted", got, "s_detected_first", "presence")
        result = _mod("validate_report").reserved_errors(broken, good, approved, "template")
        _require("no section is accepted", result.section is None)


@gate("V060S3.T-ROUTE.routes_without_the_set")
def _s3_none_routes():
    with _s3_case() as (doc, approved):
        complete = _assembled(doc, approved, None)
        about = "cx_about_" + _ids(doc)[0]
        one = strip_reserved(complete)
        _insert(one, "s_carrier_status", "cl_" + _ids(doc)[0], copy.deepcopy(_claim(complete, about)))
        _says("one true cx_ claim", _reserved(doc, one, approved, "full"), about, "route that has none")
        empty = strip_reserved(complete)
        empty["sections"].insert(0, dict(_sec(complete, "s_detected_first"), claims=[]))
        _says("an empty list section", _reserved(doc, empty, approved, "full"), "s_detected_first",
              "route that has none")
    legacy = _legacy_doc()
    report = _template(legacy)
    finding = legacy["findings"][0]["finding_id"]
    _require("the legacy template report", _reserved(legacy, report, None, "template") == [])
    extra = _changed_report(report, lambda r: r["sections"].append(
        {"section_id": "s_extra", "title": "Extra", "caveat_ids": ["array_limits"],
         "claims": [{"claim_id": "cl_extra", "text": "The array reported this marker.",
                     "citations": [_cite(finding, "state")]}]}))
    got = _reserved(legacy, extra, None, "template")
    _require("a legacy document has no expected claim list: %r" % got, got == [])
    reserved = _changed_report(extra, lambda r: _claim(r, "cl_extra").update(claim_id="cx_about_000000000000"))
    _says("a reserved claim for a legacy document", _reserved(legacy, reserved, None), "cx_about_000000000000",
          "route that has none")


@gate("V060S3.T-RULES.only_what_r13_accepted_is_exempt")
def _s3_exempt_only_accepted():
    validator = _mod("validate_report")
    with _s3_case() as (doc, approved):
        trait, finding = _ids(doc)[1], doc["findings"][1]["finding_id"]
        for kind, exempt in (("about", True), ("direction", False), ("frequency", False)):
            claim = {"claim_id": "cx_%s_%s" % (kind, trait)}
            accepted = validator.Reserved([], None, {id(claim)})
            _require("accepted %s claim: exempt %s" % (kind, exempt),
                     validator.accepted_about(claim, accepted) is exempt)
        good = _assembled(doc, approved)
        plain = {"claim_id": "cl_extra", "text": "The array reported this marker.",
                 "citations": [_cite(finding, "state")]}

        def only_in_the_list(r):
            _sec(r, "s_traits")["claims"] = []
            _sec(r, "s_detected_first")["claims"].append(copy.deepcopy(plain))
        report = _changed_report(good, only_in_the_list)
        _says("an ordinary claim in the list section is no own section", _s3_codes(doc, report, approved, "R7"),
              finding, "is cited only by the Summary")

        def nowhere_else(r):
            only_in_the_list(r)
            for section in r["sections"]:
                if section["section_id"] != "s_detected_first":
                    for claim in section["claims"]:
                        claim["citations"] = [c for c in claim["citations"] if c["finding_id"] != finding]
                    section["claims"] = [c for c in section["claims"] if c["citations"]]
        report = _changed_report(good, nowhere_else)
        _says("nor a citation at all", _s3_codes(doc, report, approved, "R7"), finding, "neither cited nor listed")
        # R5 is as it was: an id named in the refused list section counts as reported, and R13 refuses the key
        first, second = doc["findings"][0]["finding_id"], finding
        doc["contradictions"] = [{"contradiction_id": "c_00000000aa01", "finding_ids": [first, second],
                                  "kind": "other", "description": "Invented: two records disagree."}]
        good = _assembled(doc, approved)

        def moved(r):
            r["sections"] = [s for s in r["sections"] if s["section_id"] != "s_c_00000000aa01"]
            _sec(r, "s_detected_first")["contradiction_ids"] = ["c_00000000aa01"]
        report = _changed_report(good, moved)
        _says("the key", _s3_codes(doc, report, approved, "R13"), "s_detected_first", "keys")
        got = _s3_codes(doc, report, approved, "R5")
        _require("R5 is unchanged: %r" % got, got == [])


@gate("V060S3.T-REPLY.decoded_and_before_any_use")
def _s3_decoded_replies():
    """RD-79: a reserved word behind a JSON escape shows only in the decoded text; a discarded reply reaches no
    later function."""
    hidden = "a\ncx_about_000000000000"
    value = json.dumps(hidden)
    replies = (("a value", '{"title":%s}' % value), ("a key", '{%s:1}' % value),
               ("a list item", '{"x":[["y"],[%s]]}' % value),
               ("under a doubled key", '{"title":%s,"title":"y"}' % value),
               ("in a code fence", '```json\n{"title":%s}\n```' % value))
    run = _mod("run")
    with _s3_case() as (doc, _approved):
        for place, reply in replies:
            _require("%s: the word stands behind an escape" % place, "\\ncx_" in reply)
            for mode in ("full", "skeleton"):
                used = []

                def seen(name):
                    real = getattr(run, name)

                    def call(*args, **kwargs):
                        used.append(name)
                        return real(*args, **kwargs)
                    return call
                names = ("parse_object", "merge_prose", "parse_and_check", "restore_code_owned")
                with contextlib.ExitStack() as stack:
                    for name in names:
                        stack.enter_context(_patched(run, name, seen(name)))
                    got = _s3_run(doc, ["--mode", mode, "--attempts", "3"], reply)
                label = "%s, %s mode" % (place, mode)
                _require("%s: discarded at once: %r" % (label, got["record"]["attempt_violations"]),
                         got["record"]["attempt_violations"] == [["R13"]] and len(got["requests"]) == 1)
                _require("%s: the reply reached %r" % (label, used), used == [])


@gate("V060S3.T-DL.detected_without_zygosity_renders")
def _s3_without_zygosity():
    """RD-42, RDF-03: a detected single-marker finding without `call.zygosity` renders; no copy count is guessed and
    the main claim cites the call object in the place of the absent field."""
    uncounted = "was detected; this report does not interpret the number of copies for this call."
    with _s3_case() as (doc, _approved):
        older = project_findings(doc)
        older["findings"] = [f for f in older["findings"] if f.get("result_type") == "trait"]
        older["contradictions"] = []
        older["schema_version"] = "1.2.0"
        for label, document in (("with content", doc), ("older format", older)):
            counted = _s3_run(document, ["--template-only"])
            bare = copy.deepcopy(document)
            for finding in bare["findings"]:
                _require("%s: the case is detected, with a zygosity" % label,
                         finding["state"] == "detected" and "zygosity" in finding["call"])
                del finding["call"]["zygosity"]
            got = _s3_run(bare, ["--template-only"])
            for finding in bare["findings"]:
                cid = "cl_" + finding["finding_id"][2:]
                where = "%s, %s" % (label, finding["result_type"])
                claim = _claim(got["report"], cid)
                paths = [c["field_path"] for c in claim["citations"]]
                _require("%s: no copy count is guessed: %r" % (where, claim["text"]),
                         uncounted in claim["text"] and "copy of" not in claim["text"]
                         and "copies of" not in claim["text"])
                _require("%s: the call object is cited: %r" % (where, paths),
                         paths[:3] == ["state", "call", "result_type"] and "call.zygosity" not in paths)
                with_it = [c["field_path"] for c in _claim(counted["report"], cid)["citations"]]
                _require("%s: with a zygosity the citation stays: %r" % (where, with_it),
                         with_it == ["state", "call.zygosity"] + paths[2:])


@gate("V060S3.T-R13.main_claim_stands_once")
def _s3_main_claim_once():
    """RD-49, RD-75: a main claim id stands exactly once, in its result section."""
    with _s3_case() as (doc, approved):
        first, second = doc["findings"][0]["finding_id"], doc["findings"][1]["finding_id"]
        doc["contradictions"] = [{"contradiction_id": "c_00000000aa01", "finding_ids": [first, second],
                                  "kind": "other", "description": "Invented: two records disagree."}]
        for hex_id in _ids(doc):
            cid = "cl_" + hex_id
            for route, author in (("template", "template"), ("skeleton", "model"), (None, "model")):
                good = _assembled(doc, approved, author)
                _require("the control passes on %s" % route, not _s3_errors(doc, good, approved, route))
                for sid in ("s_summary", "s_c_00000000aa01", "s_detected_first"):
                    bad = _changed_report(good, lambda r: _sec(r, sid)["claims"].append(
                        copy.deepcopy(_claim(good, cid))))
                    _says("%s copied into %s on %s" % (cid, sid, route),
                          [m for code, m in _s3_errors(doc, bad, approved, route) if code == "R13"],
                          "%s/%s" % (sid, cid), "main claim")
        full = strip_reserved(_assembled(doc, approved, None))
        _sec(full, "s_summary")["claims"].append(copy.deepcopy(_claim(full, "cl_" + _ids(doc)[1])))
        got = _reserved(doc, full, approved, "full")
        _require("a full report keeps the rules of today: %r" % got, got == [])


@gate("V060S3.T-R13.indexed_content_path")
def _s3_indexed_path():
    """RD-5: an index on the first path component does not hide a content field."""
    with _s3_case() as (doc, approved):
        trait = _ids(doc)[1]
        finding = doc["findings"][1]["finding_id"]
        good = _assembled(doc, approved)
        for path in ("direction[0]", "frequency[0].low", "explanation[1].text_id"):
            for cid in ("cl_" + trait, "cl_summary_total"):
                report = _changed_report(good, lambda r: _claim(r, cid)["citations"].append(_cite(finding, path)))
                _says("%s in %s" % (path, cid), _reserved(doc, report, approved, "template"), cid,
                      "content field citation")


def _discarded_at_once(doc, label, reply):
    """In both narration modes: one request, one R13 attempt, and the reply reaches no later function."""
    run = _mod("run")
    for mode in ("full", "skeleton"):
        used = []

        def seen(name):
            real = getattr(run, name)

            def call(*args, **kwargs):
                used.append(name)
                return real(*args, **kwargs)
            return call
        with contextlib.ExitStack() as stack:
            for name in ("parse_object", "merge_prose", "parse_and_check", "restore_code_owned"):
                stack.enter_context(_patched(run, name, seen(name)))
            got = _s3_run(doc, ["--mode", mode, "--attempts", "3"], reply)
        where = "%s, %s mode" % (label, mode)
        _require("%s: discarded at once: %r, %d requests"
                 % (where, got["record"]["attempt_violations"], len(got["requests"])),
                 got["record"]["attempt_violations"] == [["R13"]] and len(got["requests"]) == 1)
        _require("%s: the reply reached %r" % (where, used), used == [])


@gate("V060S3.T-REPLY.escape_in_invalid_reply")
def _s3_invalid_escapes():
    """RD-6, RD-79: a short JSON escape before a reserved id hides it in a reply that is not valid JSON."""
    run = _mod("run")
    for escape in ("b", "f", "n", "r", "t"):
        for label, reply in (("a value", '{"t":"a\\%scx_about_000000000000"' % escape),
                             ("a key", '{"a\\%sdl_scope":1' % escape),
                             ("in a code fence", '```json\n{"t":"a\\%scx_about_000000000000"\n```' % escape),
                             ("after an escaped backslash", '{"t":"a\\\\\\%scx_about_000000000000"' % escape)):
            _require("escape %s, %s: the word stands behind it" % (escape, label), escape + "cx_" in reply
                     or escape + "dl_" in reply)
            _require("escape %s, %s is reserved: %r" % (escape, label, reply), run.reserved_reply(reply))
    near = '{"t":"a\\\\ncx_1 b\\\\tdl_2"'
    _require("an escaped backslash is no break: %r" % near, not run.reserved_reply(near))
    with _s3_case() as (doc, _approved):
        _discarded_at_once(doc, "a newline escape in invalid JSON", '{"t":"a\\ncx_about_000000000000"')


@gate("V060S3.T-REPLY.decoded_tab_is_a_break")
def _s3_decoded_tab():
    """RD-79: a reply that is valid JSON is read decoded, where a tab before a reserved id starts a word."""
    value = json.dumps("a\tcx_about_000000000000")
    with _s3_case() as (doc, _approved):
        for label, reply in (("a value", '{"title":%s}' % value), ("a key", '{%s:1}' % value),
                             ("under a doubled key", '{"title":%s,"title":"y"}' % value)):
            _require("%s: the word stands behind a tab escape" % label, "\\tcx_" in reply)
            _discarded_at_once(doc, label, reply)


@gate("V060S3.T-REPLY.field_path_first_component")
def _s3_field_path_rule():
    """RD-5, RD-79: a field_path read from the raw text is reserved by the rule of the decoded path."""
    run = _mod("run")

    def forms(path):
        valid = '{"metadata":{"field_path":"%s"}}' % path
        return (("valid", valid), ("invalid", valid[:-1]))
    for path in ("direction", "direction.value", "frequency", "frequency[0]", "frequency[0].low",
                 "frequency.groups[0].count", "explanation[1][2]", "explanation.text_id"):
        for label, reply in forms(path):
            _require("%s, %s JSON: reserved" % (path, label), run.reserved_reply(reply))
    for path in ("frequency-note", "direction of travel", "explanation:short", "frequency[x]", "frequency[0]x",
                 "frequency/low", "directions.x", "frequencyx"):
        for label, reply in forms(path):
            _require("%s, %s JSON: an ordinary field name" % (path, label), not run.reserved_reply(reply))
    for path in ("direction", "frequency", "explanation"):
        _require("%s: a reply cut off after the name stays reserved" % path,
                 run.reserved_reply('{"field_path":"%s' % path))
    with _s3_case() as (doc, _approved):
        got = _s3_run(doc, ["--mode", "full", "--attempts", "3"],
                      '{"sections":[],"metadata":{"field_path":"frequency-note"}}')
        _require("an ordinary field name gets the repair requests: %d %r"
                 % (len(got["requests"]), got["record"]["attempt_violations"]),
                 len(got["requests"]) == 3 and all("R13" not in a for a in got["record"]["attempt_violations"]))


@gate("V060S3.T-MD.unknown_layout_is_refused")
def _s3_unknown_layout():
    with _s3_case() as (doc, approved):
        report = _assembled(doc, approved)
        try:
            _mod("render_report").render(doc, report, layout="reference")
        except ValueError as exc:
            _require("the refusal names the layout: %s" % exc, "layout" in str(exc))
        else:
            raise GateError("an unknown layout is rendered")


@gate("V060S3.T-PROJ.helper_sets_the_hash")
def _s3_helper_hash():
    report = {"findings_hash": "1" * 64, "sections": []}
    got = project_structure(report)
    _require("the hash is the constant: %r" % got["findings_hash"], got["findings_hash"] == ZERO_HASH)
    _require("the given report is not changed", report["findings_hash"] == "1" * 64)


# ---------------------------------------------------------------------------------------------------------------
# S3b, step b1: the reference layout of the Markdown report (RD-51 to RD-54). Behavioral red until step b2. Every
# expected line is put together here from the report structure and the findings, not by the renderer.
# ---------------------------------------------------------------------------------------------------------------
S3_REFERENCES = "**References**"
S3_LINK_SHAPE = re.compile("(?:\\[ref [0-9]+\\]|\\[f_[0-9a-f]+ \u00b7 [^\\]]*\\])[(\\[:]")


def _claim_line(claim, number):
    """A claim as the reference layout prints it: a cx_ claim is a sub-item (RD-54)."""
    indent = "  " if claim["claim_id"].startswith("cx_") else ""
    return "%s- %s [ref %d]" % (indent, claim["text"], number)


def _reference_line(doc, number, claim):
    """RD-52: every tag in claim order; the ids follow the two source_ids tags."""
    tags = []
    for cite in claim["citations"]:
        tag = "[%s \u00b7 %s]" % (cite["finding_id"], cite["field_path"])
        if cite["field_path"] in ("direction.source_ids", "explanation.source_ids"):
            finding = next(f for f in doc["findings"] if f["finding_id"] == cite["finding_id"])
            tag += " = " + ", ".join(finding[cite["field_path"].split(".")[0]]["source_ids"])
        tags.append(tag)
    return "- [ref %d] %s" % (number, " ".join(tags))


def _printed_bodies(markdown, report):
    """[(section of the structure, its printed lines after the heading and the blank line)], in order."""
    lines = markdown.split("\n")
    heads = [i for i, line in enumerate(lines) if line.startswith("## ")] + [len(lines)]
    _require("Provenance is the first part", lines[heads[0]] == "## Provenance")
    out = []
    for index, section in enumerate(report["sections"], 1):
        start, end = heads[index], heads[index + 1]
        _require("the heading of section %d is %r: %r" % (index, section["title"], lines[start]),
                 lines[start] == "## " + section["title"])
        _require("a blank line follows the heading", lines[start + 1] == "")
        out.append((section, lines[start + 2:end]))
    return out


def _check_markers(markdown, report):
    """RD-51, RD-54: one line per claim, in claim order, with its number in the section and no citation tag."""
    for section, body in _printed_bodies(markdown, report):
        want = [_claim_line(claim, number) for number, claim in enumerate(section["claims"], 1)]
        got = body[:body.index("")]
        _require("%s: the claim lines: %r" % (section["section_id"], got), got == want)


def _check_references(doc, markdown, report):
    """RD-52: the list of a section with claims holds one line per claim, after everything else of the section."""
    for section, body in _printed_bodies(markdown, report):
        sid = section["section_id"]
        if not section["claims"]:
            _require("%s: no claim, no list" % sid, S3_REFERENCES not in body)
            continue
        _require("%s: one reference list" % sid, body.count(S3_REFERENCES) == 1)
        start = body.index(S3_REFERENCES)
        _require("%s: a blank line before the list" % sid, body[start - 1] == "")
        end = body.index("", start)
        want = [_reference_line(doc, number, claim) for number, claim in enumerate(section["claims"], 1)]
        _require("%s: the reference lines: %r" % (sid, body[start + 1:end]), body[start + 1:end] == want)
        _require("%s: the list ends the section: %r" % (sid, body[end:]), set(body[end:]) == {""})
    found = S3_LINK_SHAPE.search(markdown)
    _require("RD-52: a tag or marker reads as a link: %r" % (found and found.group()), not found)


@contextlib.contextmanager
def _s3_written_reports():
    """(document, list, {route: the run}) of the three ways a release-format report is written."""
    with _s3_case() as (doc, approved):
        trait = _ids(doc)[1]
        _s3_reply_doc.append(doc)
        try:
            runs = {"template": _s3_run(doc, ["--template-only"]),
                    "skeleton": _s3_run(doc, ["--mode", "skeleton"],
                                        json.dumps({"cl_" + trait: "The array reported this marker."})),
                    "full": _s3_run(doc, ["--mode", "full"], _full_reply)}
        finally:
            _s3_reply_doc.pop()
        for route in ("skeleton", "full"):
            _require("%s: the model's report is used" % route, not runs[route]["record"]["used_fallback"])
        _require("the full report is written by the model", "generated_by" not in runs["full"]["report"])
        yield doc, approved, runs


@gate("V060S3.T-MD.markers")
def _s3_markers():
    with _s3_written_reports() as (_doc, _approved, runs):
        for route, got in runs.items():
            _require("%s: two sections or more" % route, len(got["report"]["sections"]) >= 2)
            _check_markers(got["markdown"], got["report"])


@gate("V060S3.T-MD.reference_lists")
def _s3_reference_lists():
    with _s3_written_reports() as (doc, _approved, runs):
        for got in runs.values():
            _check_references(doc, got["markdown"], got["report"])
        markdown, report = runs["template"]["markdown"], runs["template"]["report"]
        trait = _ids(doc)[1]
        direction = "[f_%s \u00b7 direction.source_ids] = pmid:990000001, gwas:GCST000001 [f_%s " % (trait, trait)
        _require("the ids follow the tag of the direction sources", markdown.count(direction) == 1)
        _require("the ids follow the tag of the explanation sources",
                 " \u00b7 explanation.source_ids] = " in markdown)
        rows = [line for line in markdown.split("\n") if line.startswith("- [ref ")]
        _require("two different lines to swap", len(rows) > 1 and rows[0] != rows[1])
        swapped = markdown.replace(rows[0], "\0").replace(rows[1], rows[0]).replace("\0", rows[1])
        try:
            _check_references(doc, swapped, report)
        except GateError:
            pass
        else:
            raise GateError("two swapped reference lines pass the check")


@gate("V060S3.T-MD.sub_items")
def _s3_sub_items():
    with _s3_written_reports() as (_doc, _approved, runs):
        for route in ("template", "skeleton"):
            seen = 0
            for section, body in _printed_bodies(runs[route]["markdown"], runs[route]["report"]):
                main = None
                for claim, line in zip(section["claims"], body):
                    if claim["claim_id"].startswith("cx_"):
                        seen += 1
                        _require("%s: a sub-item: %r" % (route, line), line.startswith("  - "))
                        _require("%s: after its claim: %s" % (route, claim["claim_id"]),
                                 main is not None and claim["claim_id"].endswith(main))
                    else:
                        _require("%s: an item: %r" % (route, line), line.startswith("- "))
                        main = claim["claim_id"].split("_")[-1]
            _require("%s: the sub-items were seen: %d" % (route, seen), seen == 5)


@gate("V060S3.T-MD.multiline_claim_stays_in_its_item")
def _s3_multiline_claim():
    """RD-51, RD-54: every line of a claim with line breaks is indented to the content of its list item, so the
    marker and the sub-items stay with the claim. The line endings are those of CommonMark: LF, CR LF and CR."""
    render = _mod("render_report").render
    with _s3_case() as (doc, approved):
        cid = "cl_" + _ids(doc)[1]
        for label, text, printed in (
                ("LF", "First line.\nSecond line.", "First line.\n  Second line."),
                ("CR LF", "First line.\r\nSecond line.", "First line.\n  Second line."),
                ("CR", "First line.\rSecond line.", "First line.\n  Second line."),
                ("blank line", "First part.\n\nSecond part.", "First part.\n  \n  Second part."),
                ("CR LF blank lines", "First part.\r\n\r\n\r\nSecond part.",
                 "First part.\n  \n  \n  Second part.")):
            got = _s3_run(doc, ["--mode", "skeleton"], json.dumps({cid: text}), approved)
            _require("%s: the narration is accepted" % label, not got["record"]["used_fallback"])
            _require("%s: the structure keeps the text" % label, _claim(got["report"], cid)["text"] == text)
            claims = _sec(got["report"], "s_traits")["claims"]
            index = next(i for i, claim in enumerate(claims) if claim["claim_id"] == cid)
            detail = claims[index + 1]
            _require("%s: a detail follows the claim" % label, detail["claim_id"].startswith("cx_"))
            want = "\n- %s [ref %d]\n  - %s [ref %d]\n" % (printed, index + 1, detail["text"], index + 2)
            _require("%s: the claim and its detail: %r" % (label, got["markdown"]), want in got["markdown"])

        # Breaks in a sub-item, and blank lines around a claim: an item cannot begin with two blank lines and
        # its marker ends the last line of the text. `render` is asked directly: skeleton mode strips the ends.
        report = _assembled(doc, approved)
        claims = _sec(report, "s_traits")["claims"]
        index = next(i for i, claim in enumerate(claims) if claim["claim_id"] == cid)
        claims[index]["text"] = "\n \r\n\rOuter lines.\r\n\n \n"
        claims[index + 1]["text"] = "Detail part.\r\n\r\nMore detail."
        want = ("\n- Outer lines. [ref %d]\n  - Detail part.\n    \n    More detail. [ref %d]\n"
                % (index + 1, index + 2))
        markdown = render(doc, report)
        _require("outer blank lines and a sub-item with a break: %r" % markdown, want in markdown)


@gate("V060S3.T-MD.padded_first_line_stays_in_its_item")
def _s3_padded_first_line():
    """RD-51, RD-54: in a claim with line breaks, the spaces and tabs before the first line that CommonMark reads as
    part of the list marker (one to four columns after it) are not printed, so the later lines stay in the item. With
    more columns the first line is indented code and is printed as it is."""
    render = _mod("render_report").render
    with _s3_case() as (doc, approved):
        cid = "cl_" + _ids(doc)[1]
        for label, padding in (("one space", " "), ("two spaces", "  "), ("three spaces", "   "), ("tab", "\t"),
                               ("space tab", " \t")):
            text = padding + "First part.\n\nSecond part."

            def reply(digest):
                report = strip_reserved(_mod("run").template_ir(doc, digest))
                del report["generated_by"]
                _claim(report, cid)["text"] = text
                return json.dumps(report)

            got = _s3_run(doc, ["--mode", "full"], reply, approved)
            _require("%s: the narration is accepted" % label, not got["record"]["used_fallback"])
            _require("%s: the structure keeps the text" % label, _claim(got["report"], cid)["text"] == text)
            claims = _sec(got["report"], "s_traits")["claims"]
            number = next(i for i, claim in enumerate(claims, 1) if claim["claim_id"] == cid)
            want = "\n- First part.\n  \n  Second part. [ref %d]\n" % number
            _require("%s: the claim: %r" % (label, got["markdown"]), want in got["markdown"])

        # `render` is asked directly for the other forms. A tab reaches further after the marker of a sub-item.
        report = _assembled(doc, approved)
        claims = _sec(report, "s_traits")["claims"]
        index = next(i for i, claim in enumerate(claims) if claim["claim_id"] == cid)
        _require("the next claim is a detail", claims[index + 1]["claim_id"].startswith("cx_"))
        main, detail = "\n- %%s [ref %d]\n" % (index + 1), "\n  - %%s [ref %d]\n" % (index + 2)
        for label, position, text, line, printed in (
                ("sub-item spaces", index + 1, "   Detail.\n\nMore.", detail, "Detail.\n    \n    More."),
                ("CR LF", index, "  First.\r\nSecond.", main, "First.\n  Second."),
                ("CR", index, "\tFirst.\rSecond.", main, "First.\n  Second."),
                ("after a blank line", index, "\n  First.\nSecond.", main, "First.\n  Second."),
                ("later padding kept", index, "  First.\n  Second.", main, "First.\n    Second."),
                ("indented code", index, "    code\nText.", main, "    code\n  Text."),
                ("indented code by tabs", index, "  \tcode\nText.", main, "  \tcode\n  Text."),
                ("sub-item indented code", index + 1, "    code\nText.", detail, "    code\n    Text."),
                ("sub-item tab is code", index + 1, "\tcode\nText.", detail, "\tcode\n    Text."),
                ("no line break", index, "  \tOne line.", main, "  \tOne line."),
                ("sub-item no line break", index + 1, "  One line.", detail, "  One line.")):
            changed = copy.deepcopy(report)
            _sec(changed, "s_traits")["claims"][position]["text"] = text
            markdown = render(doc, changed)
            _require("%s: %r" % (label, markdown), line % printed in markdown)
            _require("%s: the inline layout prints the text as it is" % label,
                     "\n- %s [" % text in render(doc, changed, "inline"))


def _without_claims_and_references(markdown, report):
    """The lines of a report without its claim lines and its reference lists."""
    texts = [claim["text"] for section in report["sections"] for claim in section["claims"]]
    out, skipping = [], False
    for line in markdown.split("\n"):
        if line == S3_REFERENCES:
            _require("a blank line before the list", out.pop() == "")
            skipping = True
            continue
        skipping = skipping and line != ""
        if not skipping and not any(line.lstrip().startswith("- %s [" % text) for text in texts):
            out.append(line)
    return out


@gate("V060S3.T-MD.block_order")
def _s3_block_order():
    """RD-53: every other block as today and in the order of the structure; the references after "Read more"."""
    render = _mod("render_report").render
    caveats = _mod("caveats")
    with _s3_written_reports() as (doc, _approved, runs):
        cases = [(route, doc, got["report"], got["markdown"]) for route, got in runs.items()]
        changed = copy.deepcopy(doc)
        changed["contradictions"] = [{"contradiction_id": "c_1", "description": "Two records differ.",
                                      "finding_ids": [doc["findings"][0]["finding_id"]]}]
        report = _mod("run").template_ir(changed, ZERO_HASH)
        report["omitted_findings"] = [{"finding_id": doc["findings"][0]["finding_id"], "reason": "An example."}]
        cases.append(("contradiction and omission", changed, report, render(changed, report)))
        for label, document, report, markdown in cases:
            lines = markdown.split("\n")
            inline = render(document, report, layout="inline")
            _require("%s: the other lines are those of the inline layout" % label,
                     _without_claims_and_references(markdown, report)
                     == _without_claims_and_references(inline, report))
            headings = ["## Provenance"] + ["## " + s["title"] for s in report["sections"]]
            headings += ["## Findings intentionally omitted"] if report.get("omitted_findings") else []
            headings += ["## Evidence and sources"] if report.get("generated_by") == "template" else []
            headings += ["## Limitations"]
            got = [line for line in lines if line.startswith("## ")]
            _require("%s: the headings: %r" % (label, got), got == headings)
            for section, body in _printed_bodies(markdown, report):
                sid = section["section_id"]
                blocks = [line for line in body if line.startswith("**")]
                want = ["**Contradictions reported (not reconciled):**"] if section.get("contradiction_ids") else []
                want += ["**Caveats**"]
                cited = [c["finding_id"] for cl in section["claims"] for c in cl["citations"]]
                if sid != "s_detected_first" and any(
                        f.get("references") for f in document["findings"] if f["finding_id"] in cited):
                    want += ["**Read more**"]
                want += [S3_REFERENCES] if section["claims"] else []
                _require("%s, %s: the blocks: %r" % (label, sid, blocks), blocks == want)
                start = body.index("**Caveats**") + 1
                _require("%s, %s: the caveats" % (label, sid),
                         body[start:body.index("", start)]
                         == ["- " + caveats.CAVEAT_REGISTRY[c] for c in section["caveat_ids"]])
        _require("a section with a contradiction was printed",
                 "> Two records differ. _(c_1)_" in cases[-1][3].split("\n"))
        _require("the omission was printed",
                 "- `%s`: An example." % doc["findings"][0]["finding_id"] in cases[-1][3].split("\n"))
        _require("a Read more block was printed", "**Read more**" in cases[0][3])


# ---------------------------------------------------------------------------------------------------------------
# S3b, step b3: the sentences of RD-82 that S3 adds. The expected sentences and clauses are read from the table of
# the contract itself, not from the rows of this module. Behavioral red until step b4.
# ---------------------------------------------------------------------------------------------------------------
@gate("V060S3.T-DOCS.s3_sentences")
def _s3_docs_sentences():
    rows = re.findall(r"(?m)^\| (layout|explanation) \| ([A-Z0-9, -]+) \| (.+) \|$", _read("docs/report-content.md"))
    _require("RD-82 has six sentences of the two kinds: %d" % len(rows), len(rows) == 6)
    placed = 0
    for _kind, clauses, sentence in rows:
        for clause in clauses.split(", "):
            rel = "docs/pharmacogenomics.md" if clause.startswith("PGX-") else "docs/discussion-prompts.md"
            text = _read(rel)
            head = re.search(r"(?m)^\*\*%s " % re.escape(clause), text)
            _require("%s: clause %s is there" % (rel, clause), head)
            following = re.compile(r"(?m)^(?:\*\*%s-[0-9]+ |#)" % clause.split("-")[0]).search(text, head.end())
            block = text[head.start():following.start() if following else len(text)]
            _require("%s: the sentence stands marked in its clause: %s" % (clause, sentence),
                     block.count(rd82_block(sentence)) == 1)
            placed += 1
    _require("eight marked paragraphs: %d" % placed, placed == 8)


# ---------------------------------------------------------------------------------------------------------------
def _run_gates(check, gates):
    for name, fn in gates:
        try:
            fn()
        except Exception as exc:  # noqa: BLE001
            print("  detail %s: %s: %s" % (name, type(exc).__name__, str(exc)[:600]))
            check(name, False)
        else:
            check(name, True)


def _no_folder_left():
    _require("a gate made no folder", bool(MADE_FOLDERS))
    left = [f for f in MADE_FOLDERS if os.path.exists(f)]
    _require("temporary folders are left: %d" % len(left), not left)


def run(check):
    _run_gates(check, GATES)
    if importlib.util.find_spec("jsonschema") is None:
        for name, _fn in SCHEMA_GATES:
            print("  SKIP %s: jsonschema not installed" % name)
    else:
        _run_gates(check, SCHEMA_GATES)
    _run_gates(check, [("V060S1.tmp.no_temporary_folder_is_left", _no_folder_left)])


def main():
    import runtmp
    runtmp.activate(tool="test_report_content")
    passed, failed = [], []

    def check(name, cond):
        (passed if cond else failed).append(name)

    run(check)
    for name in passed:
        print("  ok   %s" % name)
    for name in failed:
        print("  FAIL %s" % name)
    print("\n%d passed, %d failed" % (len(passed), len(failed)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
