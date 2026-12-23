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
import hashlib
import importlib
import json
import os
import re
import shutil
import sys
import tempfile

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


def _template(doc):
    return _mod("run").template_ir(doc, ZERO_HASH)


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
}
# The clauses that receive a marked sentence, in the order of their document.
RD82_PLACES = {
    "docs/discussion-prompts.md": (("DP-6", ("version", "preservation")), ("DP-7", ("preservation",)),
                                   ("DP-23", ("preservation",)), ("DP-30", ("preservation",))),
    "docs/disease-associations.md": (("C-42", ("preservation",)),),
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
CH5_DOCUMENTS = {
    "docs/disease-associations.md": "614ed330e3747795ccb8f75d147efd197d19bde4b4bfe4c9e02971d4d0d8cfa7",
    "docs/discussion-prompts.md": "9d6135acc6a7bc24e31749d21a447ac568344131ff3fe21c945a8a64dbf50f4e",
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
        code, err = run_build_main(argv + ["-o", out])
        _require("the clean build ends with 0: %r %r" % (code, err), code == 0)
        with open(out, "rb") as fh:
            written = hashlib.sha256(fh.read()).hexdigest()
    return {"build": _sha(json.dumps(_ch3_build())), "main": written}


def ch4_errors():
    """Errors of the template report of one document and of three changed reports, as (codes, digest of the list)."""
    out = {}
    with _registered():
        for name, panel in PANELS:
            doc = annotated(panel())
            report = _template(doc)
            caveat = copy.deepcopy(report)
            caveat["sections"][0]["caveat_ids"].remove("array_limits")
            number = copy.deepcopy(report)
            number["sections"][0]["claims"][0]["text"] += " 4711."
            claim = copy.deepcopy(report)
            claim["sections"][-1]["claims"].pop()
            for case, changed in (("clean", report), ("caveat", caveat), ("number", number), ("claim", claim)):
                errors = _validate(doc, changed)
                out[name, case] = (sorted({code for code, _msg in errors}), _sha([list(e) for e in errors]))
    return out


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
