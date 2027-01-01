#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 ctkolb
"""v0.7.0 S3, second build: the trait refusal of RD-86, the caveats of RD-86 and RD-97, and the medicine index of RD-87
to RD-95. Every input is invented; no real data is read.

Run standalone:  python -B tests/test_release_s3.py
Or as part of:   python tests/test_pipeline.py

The checks live here and not in tests/test_release_panel.py because that file is near the guard's large-file limit (owner
decision of 2026-12-31). Its synthetic builders are reused. Every gate is isolated, as there.
"""
import ast
import contextlib
import copy
import hashlib
import importlib
import io
import json
import os
import sys
import tempfile
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests"))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import test_release_panel as rp  # noqa: E402

rp.r256_modules()  # puts stage2, stage3 and tools on the path

import annotate  # noqa: E402
import build_panel  # noqa: E402
import content  # noqa: E402
import render_html  # noqa: E402
import run as stage3  # noqa: E402

_require = rp._require
GATES = []


def gate(name):
    def register(fn):
        GATES.append((name, fn))
        return fn
    return register


def read_text(rel):
    with open(os.path.join(ROOT, *rel.split("/")), encoding="utf-8") as fh:
        return fh.read()


def write_json(path, value):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(value, fh, indent=2)


def snapshot(directory):
    """{name: bytes} of every file of a flat folder."""
    out = {}
    for name in sorted(os.listdir(directory)):
        with open(os.path.join(directory, name), "rb") as fh:
            out[name] = fh.read()
    return out


@contextlib.contextmanager
def folder(prefix):
    with tempfile.TemporaryDirectory(prefix=prefix) as directory:
        yield directory
    _require("the folder %s is removed" % prefix, not os.path.exists(directory))


def quiet(fn, *args):
    """(return value or exit code, stdout, stderr) of a command."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            status = fn(*args)
        except SystemExit as exc:
            status = exc.code
    return status, out.getvalue(), err.getvalue()


@gate("V070S3B.module_has_no_network_imports")
def _no_network_imports():
    tree = ast.parse(read_text("tests/test_release_s3.py"))
    names = {alias.name.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
    names |= {node.module.split(".")[0] for node in ast.walk(tree)
              if isinstance(node, ast.ImportFrom) and node.module}
    _require("no network module: %r" % sorted(names), not names & {"socket", "urllib", "http", "requests", "ssl"})
    return True


# =============================================================================
# C4: the refusal of a listed trait without a matching approved population-evidence record (RD-86, D-F06, NQ4).
# =============================================================================
LISTED = ("rs4988235", "rs671", "rs12913832", "rs1800407", "rs1805007", "rs1805008", "rs1426654", "rs16891982",
          "rs1042602", "rs1801133")
RECORDED = "rs1801133"
TRAIT_LABEL = "Plasma homocysteine levels"
REFUSAL_WORDS = "population-evidence record"
REFUSAL = "%s: no matching approved population-evidence record for this listed trait; failed item: %s"


def trait(rsid=RECORDED, chromosome="1", position=11856378, effect="A", result_type="trait"):
    """An invented panel entry at the place of the one approved record unless a part is changed."""
    entry = rp.v070s3_entry(rsid, "MTHFR", TRAIT_LABEL, chromosome, position, "G", effect, [effect],
                            result_type=result_type, af=0.3)
    entry.update(category="trait" if result_type == "trait" else "carrier", clinvar=None, association="replicated")
    return entry


# (failed item, what is changed in the one approved entry)
MISMATCHES = (
    ("chromosome", {"chromosome": "2"}),
    ("position", {"position": 11856379}),
    ("effect_allele", {"effect": "T"}),
    ("record", {"rsid": "rs4988235"}),
)


def panel_of(entries, build="GRCh37"):
    panel = {"strand": "forward", "sources": [], "merges": {}, "variants": copy.deepcopy(entries), "pgx_genes": {}}
    if build is not None:
        panel["genome_build"] = build
    return panel


def raw_text(entries, build="37.1"):
    lines = ["#Invented synthetic raw data for a test; not a real person.",
             "#Data was collected using AncestryDNA array version: TESTARRAY-1"]
    if build is not None:
        lines.append("#using human reference build %s coordinates." % build)
    lines.append("rsid\tchromosome\tposition\tallele1\tallele2")
    lines += ["%s\t%s\t%d\tG\t%s" % (e["rsid"], e["chromosome"], e["position"], e["effect_allele"]) for e in entries]
    return "\n".join(lines) + "\n"


def annotate_command(entries, panel_build="GRCh37", raw_build="37.1", existing=None):
    """(status, stderr, output folder before, output folder after) of the annotate command."""
    with folder("v070s3b-annotate-") as inputs, folder("v070s3b-out-") as out:
        raw = os.path.join(inputs, "raw.txt")
        with open(raw, "w", encoding="utf-8") as fh:
            fh.write(raw_text(entries, raw_build))
        panel = os.path.join(inputs, "panel.json")
        write_json(panel, panel_of(entries, panel_build))
        if existing is not None:
            with open(os.path.join(out, "findings.json"), "wb") as fh:
                fh.write(existing)
        before = snapshot(out)
        status, _out, err = quiet(annotate.main, [raw, panel, "-o", os.path.join(out, "findings.json")])
        after = snapshot(out)
    return status, err, before, after


@gate("V070S3.trait_refusal_records")
def _records():
    """The record in code is the approved line of docs/loop-spec.md; the closed list is the one of RD-86; no shipped
    panel entry is listed, so no shipped output can change."""
    line = [l for l in read_text("docs/loop-spec.md").split("\n") if l.startswith("- **S2 population record rs1801133")]
    _require("one approved population record line", len(line) == 1)
    for part in ("rsID: rs1801133;", "placement: GRCh37 1:11856378;", "ref: G;", "effect: A;"):
        _require("the record line holds %r" % part, part in line[0])
    records = getattr(content, "POPULATION_RECORDS", None)
    _require("the records in code: %r" % (records,), records == {RECORDED: ("1", 11856378, "G", "A")})
    _require("the closed list in code", getattr(content, "ANCESTRY_TRAIT_RSIDS", None) == LISTED)
    clause = " ".join(read_text("docs/report-content.md").split("**RD-86 ")[1].split("**RD-87 ")[0].split())
    stated = clause.split("The closed list is:")[1].split("rs1801133.")[0] + "rs1801133"
    _require("the closed list of RD-86", tuple(part.strip() for part in stated.split(",")) == LISTED)
    shipped = json.loads(read_text("data/targets.release.json"))["variants"]
    _require("no shipped entry is a listed trait",
             len(shipped) >= 27 and not [v for v in shipped if v["rsid"] in LISTED and v["result_type"] == "trait"])
    return True


@gate("V070S3.trait_refusal_annotation")
def _annotation():
    status, err, _before, after = annotate_command([trait()])
    _require("the matched trait is annotated: %r %r" % (status, err), status == 0 and list(after) == ["findings.json"])
    unlisted = trait(rsid="rs9900001", chromosome="3", position=77)
    carrier = trait(rsid="rs4988235", result_type="carrier_status")
    for name, entry in (("an unlisted trait", unlisted), ("a listed rsID that is no trait", carrier)):
        status, err, _before, after = annotate_command([entry])
        _require("%s is annotated: %r %r" % (name, status, err), status == 0 and list(after) == ["findings.json"])
    legacy = trait(rsid="rs4988235")
    del legacy["result_type"]
    status, err, _before, after = annotate_command([legacy])
    _require("a legacy entry is unaffected: %r %r" % (status, err), status == 0)
    cases = [(item, trait(**change)) for item, change in MISMATCHES]
    cases += [("record", trait(rsid=rsid)) for rsid in LISTED if rsid != RECORDED]
    for item, entry in cases:
        for existing in (None, b"an earlier findings file\n"):
            status, err, before, after = annotate_command([trait(rsid="rs9900001", position=5), entry],
                                                          existing=existing)
            what = "%s %s" % (entry["rsid"], item)
            _require("%s: exit 2 with the refusal: %r %r" % (what, status, err),
                     status == 2 and err.count("\n") == 1 and REFUSAL_WORDS in err and entry["rsid"] in err
                     and err.rstrip().endswith("%s; no output was written" % item))
            _require("%s: the wording: %r" % (what, err), REFUSAL % ("trait " + entry["rsid"], item) in err)
            _require("%s: the output folder is byte-unchanged" % what, before == after)
            _require("%s: no value is echoed" % what, "11856" not in err)
    return True


@gate("V070S3.trait_refusal_annotation_build")
def _annotation_build():
    """The existing build check refuses first, with its own fixed message, for a listed trait too (r462 F11)."""
    for name, keywords in (("an unsupported panel build", {"panel_build": "GRCh38"}),
                           ("a conflicting stated input build", {"raw_build": "38"})):
        for entry in (trait(), trait(position=11856379)):
            status, err, before, after = annotate_command([entry], existing=b"kept\n", **keywords)
            _require("%s: the existing refusal: %r %r" % (name, status, err),
                     status == 2 and err == annotate.BUILD_REFUSED_MESSAGE + "\n" and before == after)
    # a panel that states no build is the supported one for annotation, as before
    status, err, _before, _after = annotate_command([trait()], panel_build=None, raw_build=None)
    _require("no stated build is accepted at annotation: %r %r" % (status, err), status == 0)
    status, err, _before, after = annotate_command([trait(position=11856379)], panel_build=None)
    _require("and the record check still runs: %r %r" % (status, err), status == 2 and "position" in err and not after)
    return True


EMPTY_LIST = {"content_version": 1, "capture": None, "source_rows": [], "entries": [], "genes": {}}


def build_command(entries, build="GRCh37"):
    """(status, stderr, output folder before, output folder after) of the panel build command on invented targets."""
    targets = {"panel_version": "0.0.1", "variants": entries}
    if build is not None:
        targets["genome_build"] = build
    with folder("v070s3b-targets-") as inputs, folder("v070s3b-panel-") as out:
        path = os.path.join(inputs, "targets.json")
        write_json(path, targets)
        with open(os.path.join(out, "panel.json"), "wb") as fh:
            fh.write(b"an earlier panel\n")
        before = snapshot(out)
        # the approved content list binds every record to an entry, so invented targets are built with an empty list
        with mock.patch.object(build_panel.report_content, "load_list", lambda path=None: copy.deepcopy(EMPTY_LIST)):
            status, _out, err = quiet(build_panel.main, ["--targets", path, "-o", os.path.join(out, "panel.json")])
        after = snapshot(out)
    return status, err, before, after


@gate("V070S3.trait_refusal_panel_build")
def _panel_build():
    status, err, before, after = build_command([trait()])
    _require("the matched trait builds: %r %r" % (status, err), status == 0 and before != after)
    legacy = trait(rsid="rs4988235")
    del legacy["result_type"]
    for name, entries, build in (("an unlisted trait with no stated build", [trait(rsid="rs9900001")], None),
                                 ("a legacy entry", [legacy], None)):
        status, err, before, after = build_command(entries, build)
        _require("%s builds: %r %r" % (name, status, err), status == 0 and before != after)
    cases = [(item, trait(**change), "GRCh37") for item, change in MISMATCHES]
    cases += [("genome_build", trait(), None), ("genome_build", trait(), "GRCh38")]
    for item, entry, build in cases:
        status, err, before, after = build_command([trait(rsid="rs9900001", position=5), entry], build)
        what = "%s %s %s" % (entry["rsid"], item, build)
        _require("%s: exit 1 with the refusal: %r %r" % (what, status, err),
                 status == 1 and REFUSAL_WORDS in err and entry["rsid"] in err and err.rstrip().endswith(item))
        _require("%s: the output folder is byte-unchanged" % what, before == after)
        _require("%s: no value is echoed" % what, "11856" not in err)
    return True


def trait_document():
    """The findings of one matched listed trait and one unlisted trait."""
    return rp.v070s3_document([trait(), trait(rsid="rs9900001", position=5)], {RECORDED: "GA", "rs9900001": "GG"})


def _provenance(key, value):
    def change(doc, finding):
        if value is None:
            del doc["provenance"][key]
        else:
            doc["provenance"][key] = value
    return change


def _finding(key, value):
    def change(doc, finding):
        finding[key] = value
    return change


# (failed item, change of the annotated document)
DOCUMENT_CHANGES = (
    ("chromosome", _finding("chromosome", "2")),
    ("position", _finding("position", 11856379)),
    ("effect_allele", _finding("effect_allele", "T")),
    ("record", _finding("rsid", "rs4988235")),
    ("genome_build", _provenance("genome_build", None)),
    ("genome_build", _provenance("genome_build", "GRCh38")),
    ("genome_build", _provenance("genome_build", "unknown")),
)


def record_errors(errors):
    return [(code, message) for code, message in errors if REFUSAL_WORDS in message]


def uncited(report, finding_id):
    """The report without any claim that cites the finding."""
    changed = copy.deepcopy(report)
    for section in changed["sections"]:
        section["claims"] = [claim for claim in section["claims"]
                             if finding_id not in [c.get("finding_id") for c in claim.get("citations", [])]]
    _require("no claim cites the finding", finding_id not in json.dumps(changed["sections"]))
    return changed


@gate("V070S3.trait_refusal_validation")
def _validation():
    doc = trait_document()
    report = rp.v070s3_template(doc)
    fid = rp.v070s3_finding(doc, RECORDED)["finding_id"]
    _require("the matched trait passes on the template route", rp.v070s3_check(doc, report, "template") == [])
    for item, change in DOCUMENT_CHANGES:
        changed = copy.deepcopy(doc)
        change(changed, rp.v070s3_finding(changed, RECORDED) if item != "record" else changed["findings"][0])
        for cited, candidate in (("cited", report), ("uncited", uncited(report, fid))):
            for route in rp.V070S3_ROUTES:
                got = record_errors(rp.v070s3_check(changed, rp.v070s3_as_route(candidate, route), route))
                what = "%s %s route %s" % (item, cited, route)
                _require("%s: one R13 refusal naming the finding and item: %r" % (what, got),
                         len(got) == 1 and got[0][0] == "R13" and fid in got[0][1] and got[0][1].endswith(item)
                         and "11856" not in got[0][1])
    legacy = copy.deepcopy(doc)
    finding = rp.v070s3_finding(legacy, RECORDED)
    finding["position"] = 11856379
    del finding["result_type"]
    _require("a legacy finding is unaffected", record_errors(rp.v070s3_check(legacy, report, None)) == [])
    return True


@gate("V070S3.trait_refusal_preflight")
def _preflight():
    """Stage 3 refuses the trait before any model call, on every route, and writes nothing."""
    doc = trait_document()
    calls = []
    routes = (["--template-only"], ["--mode", "full"], ["--mode", "skeleton"], ["--mode", "full", "--print-payload"])

    def narrate(document, extra):
        with folder("v070s3b-narrate-") as directory:
            path = os.path.join(directory, "findings.json")
            write_json(path, document)
            before = snapshot(directory)
            with mock.patch.object(stage3.llm, "chat", lambda *a, **k: calls.append(k)):
                status, _out, err = quiet(stage3.main, [path, "-o", os.path.join(directory, "report.md")] + extra)
            return status, err, before, snapshot(directory)

    status, err, before, after = narrate(doc, ["--template-only"])
    _require("the matched trait is narrated: %r %r" % (status, err), status == 0 and "report.md" in after)
    for item, change in DOCUMENT_CHANGES:
        changed = copy.deepcopy(doc)
        change(changed, changed["findings"][0])
        _require("the first finding is the listed trait", doc["findings"][0]["rsid"] == RECORDED)
        for extra in routes:
            status, err, before, after = narrate(changed, extra)
            _require("%s %r: exit 1 with the refusal: %r %r" % (item, extra, status, err),
                     status == 1 and "cannot be written" in err and REFUSAL_WORDS in err
                     and err.rstrip().endswith(item) and "11856" not in err)
            _require("%s %r: nothing is written" % (item, extra), before == after)
    _require("no model call was made", calls == [])
    return True


# =============================================================================
# The synthetic document of the placement and index checks: a carrier, a listed and an unlisted trait, and gene results
# of the shipped release panel with invented genotypes. The result of one gene is renamed to VKORC1, which no shipped
# entry holds.
# =============================================================================
GENE_GENOTYPES = {"rs4244285": "GA", "rs4986893": "GG", "rs12248560": "CC", "rs1800460": "CT", "rs1142345": "TT",
                  "rs116855232": "CT", "rs2231142": "GT"}
GENES = ("CYP2C19", "TPMT", "NUDT15", "ABCG2")
CARRIER = "rs9900001"
UNLISTED = "rs9900002"


def gene_panel(genes=GENES):
    shipped = json.loads(read_text("data/targets.release-panel.json"))
    entries = [v for v in shipped["variants"] if v.get("result_type") == "pgx_gene" and v["gene"] in genes]
    return entries, {gene: shipped["pgx_genes"][gene] for gene in genes}


def gene_document(genotypes=GENE_GENOTYPES, genes=GENES, extra=()):
    """The findings of synthetic entries `extra` ((entry, genotype) pairs) and of the named shipped genes."""
    entries, tables = gene_panel(genes)
    wanted = {e["rsid"]: genotypes[e["rsid"]] for e in entries if genotypes.get(e["rsid"])}
    entries = [e for e, _pair in extra] + entries
    wanted.update({e["rsid"]: pair for e, pair in extra})
    place = {e["rsid"]: (e["chromosome"], e["position"]) for e in entries}
    lines = ["#Invented synthetic raw data for a test; not a real person.",
             "#Data was collected using AncestryDNA array version: TESTARRAY-1",
             "#using human reference build 37.1 coordinates.", "rsid\tchromosome\tposition\tallele1\tallele2"]
    lines += ["%s\t%s\t%d\t%s\t%s" % ((rsid,) + place[rsid] + tuple(pair)) for rsid, pair in wanted.items()]
    panel = {"genome_build": "GRCh37", "strand": "forward", "sources": [], "merges": {},
             "variants": copy.deepcopy(entries), "pgx_genes": copy.deepcopy(tables)}
    with folder("v070s3b-genes-") as directory:
        path = os.path.join(directory, "raw.txt")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
        doc = annotate.build_findings(path, panel, annotate.load_aliases(rp.ALIASES_PATH))
    doc["provenance"]["generated_at"] = rp.R256_FIXED_AT
    return doc


def as_vkorc1(doc, gene="ABCG2"):
    """Rename the result of one gene: the checks of RD-97 need a VKORC1 gene result and no shipped entry gives one."""
    finding = [f for f in doc["findings"] if f.get("gene") == gene and f.get("result_type") == "pgx_gene"]
    _require("one %s gene result" % gene, len(finding) == 1)
    finding = finding[0]
    finding["gene"] = finding["pgx"]["gene"] = "VKORC1"
    finding.pop("explanation", None)
    if not any(field in f for f in doc["findings"] for field in content.CONTENT_FIELDS):
        doc["schema_version"] = "1.3.0"  # RD-72: no content field is left
    return finding["finding_id"]


def placed_document():
    extra = [(rp.v070s3_other(1), "GA"), (trait(), "GA"), (trait(rsid=UNLISTED, position=5), "GA")]
    doc = gene_document(extra=extra)
    as_vkorc1(doc)
    return doc


def stamp_of_060(doc):
    """v0.7.0 S4: the document states this release; the frozen outputs hold the stamp 0.6.0, put back before the report
    is built."""
    _require("the document states 0.7.0", doc["provenance"]["pipeline_version"] == "0.7.0")
    return importlib.import_module("test_report_content").restore_stamp_060(doc)


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def outputs(doc, report):
    """Digests of the report structure, the Markdown report and the HTML file."""
    markdown = stage3.render(doc, report)
    page = render_html.write(render_html.blocks(doc, report))
    return (digest(json.dumps(report["sections"], sort_keys=True)), digest(markdown), digest(page))


SCOPE_IDS = ("ancestry_frequency", "vkorc1_scope")


def without_ids(report, ids):
    changed = copy.deepcopy(report)
    for section in changed["sections"]:
        section["caveat_ids"] = [c for c in section["caveat_ids"] if c not in ids]
    return changed


# Frozen on the tip before the two caveats existed: the template report of `placed_document`.
PRE_SCOPE_CAVEATS = ("498cecb42f0526bc139d67dbd9d3a654a9c7f9d487d226b48db84ac19bf7e406",
                     "18c2498fcad6150b49ee53be936f2af623e9c77c34a2b32a1cee395d5d0e9604",
                     "d0499f4a0baf1650db5cd6e49ec3cf36f304b9374ebfc34619596e23a3460687")


@gate("V070S3.scope_caveats_are_the_only_difference")
def _scope_baseline():
    """RD-96 comparison 1 for the caveat lines: with the two ids removed, the structure and what is rendered from it are
    those of before the caveats. A removal that also takes another id is caught."""
    doc = stamp_of_060(placed_document())
    report = without_index(rp.v070s3_template(doc))  # RD-96: the index is removed with them
    got = outputs(doc, without_ids(report, SCOPE_IDS))
    _require("the outputs without the two ids: %r" % (got,), got == PRE_SCOPE_CAVEATS)
    _require("a removal that also drops another id is caught",
             outputs(doc, without_ids(report, SCOPE_IDS + ("rare_ppv",))) != PRE_SCOPE_CAVEATS)
    return True


# =============================================================================
# C5: the ancestry caveat of RD-86 and the VKORC1 scope caveat of RD-97.
# =============================================================================
ANCESTRY_TEXT = ("For at least one trait in this section, how common the effect allele is differs between populations. "
                 "This report does not infer your ancestry.")
VKORC1_TEXT = ("VKORC1 has one defining marker in this report. Other genes and other factors can also matter for the "
               "response to medicines, and this report does not combine them with the VKORC1 result.")
PLACED_LISTS = {"s_detected_first": ["array_limits", "rare_ppv"], "s_summary": ["array_limits", "rare_ppv"],
                "s_carrier_status": ["array_limits", "rare_ppv"],
                "s_pgx": ["array_limits", "pgx_limits", "pgx_population", "prompt_scope", "tpmt_coverage",
                          "vkorc1_scope"],
                "s_traits": ["ancestry_frequency", "array_limits"]}


def sorted_lists(report):
    return {s["section_id"]: sorted(s["caveat_ids"]) for s in report["sections"]}


def r6(errors, caveat_id):
    return [message for code, message in errors if code == "R6" and caveat_id in message]


def section_of(report, section_id):
    found = [s for s in report["sections"] if s["section_id"] == section_id]
    _require("one section %s" % section_id, len(found) == 1)
    return found[0]


@gate("V070S3.scope_caveat_texts")
def _scope_texts():
    import caveats
    import prompt
    for cid, text in (("ancestry_frequency", ANCESTRY_TEXT), ("vkorc1_scope", VKORC1_TEXT)):
        _require("%s holds its fixed text" % cid, caveats.CAVEAT_REGISTRY.get(cid) == text)
        _require("%s is placed by code" % cid, cid in caveats.PLACED_CAVEAT_IDS)
        _require("%s stands in the contract" % cid, "```text\n%s\n```" % text in read_text("docs/report-content.md"))
    doc = placed_document()
    rp.v070s3_finding(doc, CARRIER)["caveats"].extend([ANCESTRY_TEXT, VKORC1_TEXT])
    request = json.dumps(prompt.build_messages(doc, "0" * 64))
    for part in ("ancestry_frequency", "vkorc1_scope", ANCESTRY_TEXT, VKORC1_TEXT):
        _require("the model request holds no %r" % part[:30], part not in request)
    _require("an unrelated caveat stays in the request", "array_limits" in request)
    return True


@gate("V070S3.scope_caveats_code_owned")
def _scope_code_owned():
    """The literal caveat list of every section of the template and skeleton reports, and what is printed."""
    doc = placed_document()
    report = rp.v070s3_template(doc)
    skeleton, _fallback = stage3.build_skeleton(doc, "0" * 64)
    for name, candidate in (("template", report), ("skeleton", skeleton)):
        lists = sorted_lists(without_index(candidate))  # the index holds its own list, checked by its gates
        _require("%s: the lists %r" % (name, lists), lists == PLACED_LISTS)
    for route in rp.V070S3_ROUTES:
        if route == "full":
            continue
        got = rp.v070s3_check(doc, rp.v070s3_as_route(report, route), route)
        _require("route %s: %r" % (route, got), got == [])
    markdown = stage3.render(doc, report)
    page = render_html.write(render_html.blocks(doc, report))
    for text in (ANCESTRY_TEXT, VKORC1_TEXT):
        _require("the Markdown prints %r once" % text[:30], markdown.count(text) == 1)
        _require("the page prints %r once" % text[:30], page.count(text) == 1)
    shipped = json.dumps(rp.v070s3_template(rp.v070s3_document([trait(rsid=UNLISTED, position=5)], {UNLISTED: "GA"})))
    _require("no listed trait and no VKORC1 result: neither id", not [i for i in SCOPE_IDS if i in shipped])
    return True


@gate("V070S3.scope_caveats_refusals")
def _scope_refusals():
    """A missing, a doubled and a misplaced caveat are R6 refusals, on every route's shape."""
    doc = placed_document()
    report = rp.v070s3_template(doc)
    for route in rp.V070S3_ROUTES:
        shaped = rp.v070s3_as_route(report, route)
        if route == "full":
            # a full report has no generated_by: every section except the Summary that cites the listed trait carries it
            _require("the full shape holds both", sorted_lists(shaped)["s_traits"] == PLACED_LISTS["s_traits"])
        for cid, home in (("ancestry_frequency", "s_traits"), ("vkorc1_scope", "s_pgx")):
            cases = [("missing", rp.v070s3_set_list(shaped, home, drop=(cid,))),
                     ("doubled", rp.v070s3_set_list(shaped, home, add=(cid,)))]
            others = [s["section_id"] for s in shaped["sections"] if s["section_id"] != home]
            cases += [("in %s" % sid, rp.v070s3_set_list(shaped, sid, add=(cid,))) for sid in others]
            for name, candidate in cases:
                got = r6(rp.v070s3_check(doc, candidate, route), cid)
                _require("route %s, %s %s: one R6 refusal: %r" % (route, cid, name, got), len(got) == 1)
    _require("the Summary and the detected list cite VKORC1",
             all(any(f["gene"] == "VKORC1" for f in content.section_findings(section_of(report, sid), doc))
                 for sid in ("s_summary", "s_detected_first")))
    legacy = rp.v070s3_document([trait()], {RECORDED: "GA"})
    for finding in legacy["findings"]:
        del finding["result_type"]
    old = rp.v070s3_template(legacy)
    first = old["sections"][0]["section_id"]
    for cid in SCOPE_IDS:
        got = r6(rp.v070s3_check(legacy, rp.v070s3_set_list(old, first, add=(cid,)), None), cid)
        _require("a legacy report refuses %s: %r" % (cid, got), len(got) == 1)
    return True


@gate("V070S3.vkorc1_caveat_in_every_state")
def _vkorc1_states():
    seen = set()
    # this marker declares one other letter, so a third letter cannot be interpreted
    cases = (("detected", "CT"), ("covered_reference", "CC"), ("covered_nocall", "00"),
             ("covered_uninterpretable", "GG"), ("not_covered", None), ("not_assayable", "CC"))
    for state, pair in cases:
        doc = gene_document({"rs116855232": pair}, genes=("NUDT15",))
        fid = as_vkorc1(doc, "NUDT15")
        finding = [f for f in doc["findings"] if f["finding_id"] == fid][0]
        if state == "not_assayable":  # no shipped marker is unassayable: the state is set on the result
            finding["state"] = state
        _require("the state %s: %r" % (state, finding["state"]), finding["state"] == state)
        seen.add(state)
        report = rp.v070s3_template(doc)
        _require("%s: s_pgx carries it once" % state,
                 section_of(report, "s_pgx")["caveat_ids"].count("vkorc1_scope") == 1)
        _require("%s: no other section does" % state,
                 [s["section_id"] for s in report["sections"] if "vkorc1_scope" in s["caveat_ids"]] == ["s_pgx"])
        _require("%s: the report is valid" % state, rp.v070s3_check(doc, report, "template") == [])
        missing = rp.v070s3_set_list(report, "s_pgx", drop=("vkorc1_scope",))
        _require("%s: missing is refused" % state, len(r6(rp.v070s3_check(doc, missing, "template"), "vkorc1_scope")) == 1)
    _require("every state", len(seen) == 6)
    doc = gene_document({"rs2231142": "GT"}, genes=("ABCG2",))
    report = rp.v070s3_template(doc)
    _require("a gene result that is not VKORC1 has none", "vkorc1_scope" not in json.dumps(report))
    added = rp.v070s3_set_list(report, "s_pgx", add=("vkorc1_scope",))
    _require("and one put there is refused", len(r6(rp.v070s3_check(doc, added, "template"), "vkorc1_scope")) == 1)
    return True


@gate("V070S3.ancestry_caveat_states_and_citations")
def _ancestry_states():
    for pair, state in (("GA", "detected"), ("GG", "covered_reference"), ("00", "covered_nocall")):
        doc = rp.v070s3_document([trait()], {RECORDED: pair})
        _require("the state %s" % state, doc["findings"][0]["state"] == state)
        report = rp.v070s3_template(doc)
        _require("%s: s_traits carries it once" % state,
                 section_of(report, "s_traits")["caveat_ids"].count("ancestry_frequency") == 1)
        _require("%s: nothing else does" % state,
                 [s["section_id"] for s in report["sections"] if "ancestry_frequency" in s["caveat_ids"]]
                 == ["s_traits"])
    for rsid in LISTED:
        finding = {"rsid": rsid, "result_type": "trait", "finding_id": "f_000000000001"}
        section = {"section_id": "s_traits", "claims": [{"citations": [{"finding_id": finding["finding_id"]}]}]}
        _require("%s calls for the caveat" % rsid,
                 content.section_scope_caveats(section, {"findings": [finding]}, full=False) == ["ancestry_frequency"])
    return True


def full_reply(doc):
    """A full-mode reply for a document with no new-type finding: the code-owned sentences under other section ids, the
    traits split over two sections, and no caveat of RD-86."""
    report = rp.v070s3_as_route(rp.v070s3_template(doc), "full")
    carrier, traits = section_of(report, "s_carrier_status"), section_of(report, "s_traits")
    _require("two trait claims", len(traits["claims"]) == 2)
    sections = [section_of(report, "s_summary"), dict(carrier, section_id="s_first", title="First")]
    for number, claim in enumerate(traits["claims"]):
        sections.append(dict(traits, section_id="s_part%d" % number, title="Part %d" % number, claims=[claim]))
    for section in sections:
        section["caveat_ids"] = [c for c in section["caveat_ids"] if c not in SCOPE_IDS]
    report["sections"] = sections
    del report["findings_hash"]
    return report


def full_command(doc, replies):
    """(status, the requests, the written report or None) of a full-mode run whose model gives the replies in turn."""
    requests = []
    with folder("v070s3b-full-") as directory:
        path = os.path.join(directory, "findings.json")
        write_json(path, doc)
        digest_of_file = stage3.sha256_file(path)

        def chat(messages=None, **_kwargs):
            requests.append(copy.deepcopy(messages))
            reply = replies[min(len(requests), len(replies)) - 1]
            return json.dumps(dict(reply, findings_hash=digest_of_file))

        with mock.patch.object(stage3.llm, "chat", chat):
            status, _out, err = quiet(stage3.main, [path, "--mode", "full", "-o", os.path.join(directory, "report.md")])
        written = None
        if os.path.exists(os.path.join(directory, "report.ir.json")):
            with open(os.path.join(directory, "report.ir.json"), encoding="utf-8") as fh:
                written = json.load(fh)
    _require("the run ends with 0: %r %r" % (status, err), status == 0)
    return status, requests, written


@gate("V070S3.ancestry_caveat_full_mode")
def _ancestry_full():
    doc = rp.v070s3_document([rp.v070s3_other(1), trait(), trait(rsid=UNLISTED, position=5)],
                             {CARRIER: "GA", RECORDED: "GA", UNLISTED: "GA"})
    listed = rp.v070s3_finding(doc, RECORDED)["finding_id"]
    reply = full_reply(doc)
    # what a model writes of the two ids is removed, wherever it puts them
    for section in reply["sections"]:
        section["caveat_ids"] = section["caveat_ids"] + ["ancestry_frequency", "vkorc1_scope", "ancestry_frequency"]
    _status, requests, written = full_command(doc, [reply])
    _require("one request", len(requests) == 1 and written is not None and "generated_by" not in written)
    cites = {s["section_id"]: any(c["finding_id"] == listed for claim in s["claims"] for c in claim["citations"])
             for s in written["sections"]}
    home = [sid for sid, cited in cites.items() if cited and sid != "s_summary"]
    _require("one renamed section cites the listed trait: %r" % home, home == ["s_part0"])
    got = {s["section_id"]: [c for c in s["caveat_ids"] if c in SCOPE_IDS] for s in written["sections"]}
    _require("the caveat stands once there and nowhere else: %r" % got,
             got == {sid: (["ancestry_frequency"] if sid in home else []) for sid in got})
    # an omitted trait calls for none
    omitted = copy.deepcopy(reply)
    omitted["sections"] = [s for s in omitted["sections"] if s["section_id"] != "s_part0"]
    for claim in omitted["sections"][0]["claims"]:  # a finding listed as omitted is cited nowhere
        claim["citations"] = [c for c in claim["citations"] if c["finding_id"] != listed]
    omitted["omitted_findings"] = [{"finding_id": listed, "reason": "not narrated"}]
    _status, requests, written = full_command(doc, [omitted])
    _require("the omitted reply is accepted at once", len(requests) == 1 and "generated_by" not in written)
    _require("no section carries it", "ancestry_frequency" not in json.dumps(written))
    # with an unrelated error: the repair request echoes the reply as it came and adds nothing of the two
    broken = copy.deepcopy(reply)
    broken["sections"][1]["claims"][0]["text"] = "You will certainly get this condition. " + ANCESTRY_TEXT
    broken["sections"][1]["caveat_ids"] += ["ancestry_frequency", "vkorc1_scope"]
    _status, requests, written = full_command(doc, [broken, reply])
    _require("two requests and an accepted reply", len(requests) == 2 and "generated_by" not in written)
    first = json.dumps(requests[0])
    for part in ("ancestry_frequency", "vkorc1_scope", "how common the effect allele", "one defining marker"):
        _require("the first request holds no %r" % part, part not in first)
    echo, repair = requests[1][-2], requests[1][-1]
    _require("the repair echoes the reply", echo["role"] == "assistant" and "ancestry_frequency" in echo["content"]
             and "certainly" in echo["content"])
    _require("the violations of code name neither id and neither text",
             repair["role"] == "user" and not [p for p in ("ancestry_frequency", "vkorc1_scope", "how common the effect")
                                               if p in repair["content"]])
    _require("the repair adds no other request part", requests[1][:-2] == requests[0])
    _require("the final report is placed",
             [c for c in section_of(written, "s_part0")["caveat_ids"] if c in SCOPE_IDS] == ["ancestry_frequency"])
    return True


@gate("V070S3.vkorc1_caveat_full_mode")
def _vkorc1_full():
    """The code-restored gene section of an accepted full reply carries it; a model section never does."""
    doc = gene_document({"rs2231142": "GT"}, genes=("ABCG2",), extra=[(rp.v070s3_other(1), "GA")])
    as_vkorc1(doc)
    report = rp.v070s3_as_route(rp.v070s3_template(doc), "full")
    reply = copy.deepcopy(report)
    reply["sections"] = [s for s in reply["sections"] if s["section_id"] != "s_pgx"]
    for section in reply["sections"]:
        section["claims"] = [c for c in section["claims"] if c["citations"][0]["finding_id"]
                             == rp.v070s3_finding(doc, CARRIER)["finding_id"]]
        section["caveat_ids"] = ["array_limits", "rare_ppv", "vkorc1_scope"]
    del reply["findings_hash"]
    _status, requests, written = full_command(doc, [reply])
    _require("accepted at once: %r" % len(requests), len(requests) == 1 and "generated_by" not in written)
    _require("only the restored gene section carries it",
             {s["section_id"]: s["caveat_ids"].count("vkorc1_scope") for s in written["sections"]}
             == {s["section_id"]: (1 if s["section_id"] == "s_pgx" else 0) for s in written["sections"]}
             and "s_pgx" in [s["section_id"] for s in written["sections"]])
    return True


@gate("V070S3.scope_caveat_records")
def _scope_records():
    """The RD-97 check line, and the citation of the curation bullets by name (RD section 1)."""
    text = " ".join(read_text("docs/report-content.md").split())
    _require("the RD-97 check line",
             "Check: each state; absence from the index and from a report with no VKORC1 result; absence from the "
             "Summary and from `s_detected_first` where those cite VKORC1, a caveat put there refused by R6; a missing "
             "and a doubled one in `s_pgx` refused by R6; the literal text [v0.7.0 S3]." in text)
    return True


# =============================================================================
# C6: the medicine names of a gene claim and the builder of the medicine index (RD-87 to RD-92), not yet in a report.
# =============================================================================
def claim_cases():
    """(name, gene finding) of the shapes a main claim of a gene result can take."""
    def finding(genotypes, genes, gene):
        return [f for f in gene_document(genotypes, genes=genes)["findings"] if f["gene"] == gene][0]

    base = gene_document()["findings"]
    by_gene = {f["gene"]: f for f in base}
    cyp = by_gene["CYP2C19"]

    def edited(**pgx):
        out = copy.deepcopy(cyp)
        out["pgx"].update(pgx)
        return out

    ambiguous = dict(alleles_detected=[], phasing="unphased_ambiguous")
    return (("PGF-01", cyp), ("PGF-02", by_gene["TPMT"]), ("PGF-02 one marker", by_gene["ABCG2"]),
            ("PGF-02m", edited(**ambiguous)),
            ("PGF-02u", edited(ambiguous_drugs=["clopidogrel", "sertraline"], **ambiguous)),
            ("PGF-02u five", edited(ambiguous_drugs=["citalopram", "clopidogrel", "escitalopram", "sertraline",
                                                     "voriconazole"], **ambiguous)),
            ("PGF-02u empty", edited(ambiguous_drugs=[], **ambiguous)),
            ("covered_reference", finding({"rs116855232": "CC"}, ("NUDT15",), "NUDT15")),
            ("covered_nocall", finding({"rs116855232": "00"}, ("NUDT15",), "NUDT15")),
            ("not_covered", finding({}, ("NUDT15",), "NUDT15")))


# Frozen on the tip before the medicine names had their own function: the main claim of each case.
PRE_INDEX_CLAIMS = "b2e660c751964befb0b6fc0906ec74504884a78624bc975e6ba474d7dfbd4bc6"


def claims_digest():
    return digest(json.dumps([[name, stage3.readable_claim(copy.deepcopy(f))] for name, f in claim_cases()],
                             sort_keys=True))


@gate("V070S3.gene_claims_unchanged")
def _gene_claims():
    _require("the gene claims are those of before: %s" % claims_digest(), claims_digest() == PRE_INDEX_CLAIMS)
    return True


# The medicines each case prints, written out.
PRINTED = {
    "PGF-01": ["citalopram", "clopidogrel", "escitalopram", "lansoprazole"],
    "PGF-02": ["azathioprine", "mercaptopurine", "thioguanine"],
    "PGF-02 one marker": ["rosuvastatin"],
    "PGF-02m": [],
    "PGF-02u": ["clopidogrel", "sertraline"],
    "PGF-02u five": ["citalopram", "clopidogrel", "escitalopram", "sertraline"],
    "PGF-02u empty": [],
    "covered_reference": [],
    "covered_nocall": [],
    "not_covered": [],
}


@gate("V070S3.printed_medicines")
def _printed_medicines():
    import prompts
    seen = {}
    for name, finding in claim_cases():
        got = prompts.printed_drugs(finding)
        _require("%s: %r" % (name, got), got == PRINTED[name])
        text = stage3.readable_claim(copy.deepcopy(finding))["text"]
        for drug in got:
            _require("%s: the claim prints %s" % (name, drug), drug in text)
        seen[name] = text
    _require("every case", sorted(seen) == sorted(PRINTED))
    _require("the fifth medicine is printed by no claim", "voriconazole" not in seen["PGF-02u five"])
    other = rp.v070s3_document([rp.v070s3_other(1)], {CARRIER: "GA"})["findings"][0]
    _require("no other result lists a medicine", prompts.printed_drugs(other) == [])
    renamed = gene_document()
    fid = as_vkorc1(renamed)
    _require("a confirmed allele with no actionable medicine lists none",
             prompts.printed_drugs([f for f in renamed["findings"] if f["finding_id"] == fid][0]) == [])
    return True


INDEX_SCOPE_SENTENCE = ("This index only lists medicine names printed in the gene results under Pharmacogenomics. It "
                        "says nothing about whether to use any medicine, and nothing about a medicine that is not "
                        "listed here.")
ONE_GENE = "%s: named in the result for %s. Details: Pharmacogenomics."
TWO_GENES = "%s: named in the results for NUDT15 and TPMT, which are read separately. Details: Pharmacogenomics."
# The index of `gene_document`, line by line: (medicine, genes).
INDEX_LINES = (
    ("azathioprine", ("NUDT15", "TPMT")), ("citalopram", ("CYP2C19",)), ("clopidogrel", ("CYP2C19",)),
    ("escitalopram", ("CYP2C19",)), ("lansoprazole", ("CYP2C19",)), ("mercaptopurine", ("NUDT15", "TPMT")),
    ("rosuvastatin", ("ABCG2",)), ("thioguanine", ("NUDT15", "TPMT")),
)
GENE_PATHS = ("state", "result_type", "gene", "pgx.class", "pgx.phasing", "pgx.alleles_detected")


def expected_index(findings, lines=INDEX_LINES, caveats=("array_limits",)):
    by_gene = {f["gene"]: f["finding_id"] for f in findings}
    claims, order = [], []
    for drug, genes in lines:
        text = TWO_GENES % drug if len(genes) == 2 else ONE_GENE % (drug, genes[0])
        claims.append({"claim_id": "mi_" + drug, "text": text,
                       "citations": [{"finding_id": by_gene[g], "field_path": p} for g in genes for p in GENE_PATHS]})
        order += [by_gene[g] for g in genes if by_gene[g] not in order]
    claims.append({"claim_id": "mi_scope", "text": INDEX_SCOPE_SENTENCE,
                   "citations": [{"finding_id": fid, "field_path": "state"} for fid in order]})
    return {"section_id": "s_medicine_index", "title": "Medicines named by gene results", "claims": claims,
            "caveat_ids": list(caveats)}


@gate("V070S3.index_builder")
def _index_builder():
    import prompts
    findings = gene_document()["findings"]
    got = prompts.medicine_index_section(findings)
    _require("the index: %r" % got, got == expected_index(findings))
    _require("the order of the findings changes nothing",
             prompts.medicine_index_section(list(reversed(findings))) == got)
    # RD-91: by display name, then id
    renamed = dict(prompts.DRUGS["thioguanine"], display_name="Aardvarkine")
    with mock.patch.dict(prompts.DRUGS, {"thioguanine": renamed}):
        first = prompts.medicine_index_section(findings)["claims"][0]
    _require("the display name orders the lines: %r" % first["text"],
             first["claim_id"] == "mi_thioguanine" and first["text"].startswith("Aardvarkine: named"))
    none = [f for name, f in claim_cases() if not PRINTED[name]]
    for finding in none:
        _require("no medicine, no section", prompts.medicine_index_section([finding]) is None)
    _require("no finding, no section", prompts.medicine_index_section([]) is None)
    # an ambiguous result cites its medicine list too
    case = dict(claim_cases())["PGF-02u"]
    section = prompts.medicine_index_section([case])
    _require("the ambiguous lines cite pgx.ambiguous_drugs",
             [c["claim_id"] for c in section["claims"]] == ["mi_clopidogrel", "mi_sertraline", "mi_scope"]
             and all([c["field_path"] for c in claim["citations"]] == list(GENE_PATHS) + ["pgx.ambiguous_drugs"]
                     for claim in section["claims"][:2]))
    # RD-87: the caveats are array_limits and what R2 requires for a cited finding
    for field, value, extra in (("rarity", "rare", "rare_ppv"), ("rarity", "ultra_rare", "rare_ppv"),
                                ("strand", "ambiguous", "strand_ambiguous"), ("strand", "resolved", None)):
        changed = copy.deepcopy(findings)
        target = changed[0]
        if field == "rarity":
            target["confidence"]["array_reliability"]["rarity_class"] = value
        else:
            target["call"]["strand"] = value
        want = sorted(["array_limits"] + ([extra] if extra else []))
        got = prompts.medicine_index_section(changed)["caveat_ids"]
        _require("%s %s: %r" % (field, value, got), got == want)
    return True

# =============================================================================
# C7: the medicine index in the report (RD-87 to RD-97): insertion, the routes of RD-94, rule R13 and the renderers.
# =============================================================================
INDEX_ID = "s_medicine_index"
# Frozen on the tip before the index was inserted: the template report of `placed_document`.
PRE_INDEX_OUTPUTS = ("4248373bd19ddd334b37f4b9044d10e02f9e79ccc69d0d412d66bc4c1e5990a0",
                     "0c4b11169fd99b82a8afc068d1c3c77a285f329abbf08295ab0685e08119010b",
                     "5dd5f062781033867675e8989e2862adc864c5e697863c48001f478aab78509d")


def without_index(report):
    changed = copy.deepcopy(report)
    changed["sections"] = [s for s in changed["sections"] if s["section_id"] != INDEX_ID]
    return changed


@gate("V070S3.index_is_the_only_layout_difference")
def _layout_baseline():
    """RD-96 comparison 1 for the layout: without the index section, the structure and what is rendered from it are those
    of before the index."""
    doc = stamp_of_060(placed_document())
    got = outputs(doc, without_index(rp.v070s3_template(doc)))
    _require("the outputs without the index: %r" % (got,), got == PRE_INDEX_OUTPUTS)
    return True


def index_messages(errors):
    return [(code, message) for code, message in errors if INDEX_ID in message or "mi_" in message]


def shaped(report, route):
    """The report in the shape of a route; unlike the full shape of `rp`, the index stays in."""
    return rp.v070s3_as_route(report, route)


def gene_report():
    doc = gene_document()
    return doc, rp.v070s3_template(doc)


@gate("V070S3.index_in_code_owned_reports")
def _index_in_reports():
    doc, report = gene_report()
    ids = [s["section_id"] for s in report["sections"]]
    _require("the index stands directly after s_pgx: %r" % ids, ids == ["s_detected_first", "s_summary", "s_pgx",
                                                                       INDEX_ID])
    _require("the section is the written one", section_of(report, INDEX_ID) == expected_index(doc["findings"]))
    skeleton, _fallback = stage3.build_skeleton(doc, "0" * 64)
    _require("the skeleton holds it whole", section_of(skeleton, INDEX_ID) == expected_index(doc["findings"]))
    placed = placed_document()
    ids = [s["section_id"] for s in rp.v070s3_template(placed)["sections"]]
    _require("a Traits section follows the index: %r" % ids, ids[-3:] == ["s_pgx", INDEX_ID, "s_traits"])
    for route in ("template", "skeleton", None):
        got = rp.v070s3_check(doc, shaped(report, route), route)
        _require("route %s: %r" % (route, got), got == [])
    covered = gene_document({"rs116855232": "CC"}, genes=("NUDT15",))
    _require("no medicine, no section",
             INDEX_ID not in [s["section_id"] for s in rp.v070s3_template(covered)["sections"]])
    return True


def route_table_errors(doc, report, route):
    return index_messages(rp.v070s3_check(doc, report, route))


@gate("V070S3.index_route_table")
def _route_table():
    doc, report = gene_report()
    absent = without_index(report)
    for route in ("template", "skeleton"):
        got = route_table_errors(doc, shaped(absent, route), route)
        _require("%s requires it: %r" % (route, got), len(got) == 1 and got[0][0] == "R13")
    full = shaped(report, "full")
    got = route_table_errors(doc, full, "full")
    _require("an accepted full reply refuses it: %r" % got, [c for c, _ in got if c == "R13"])
    _require("and needs none", route_table_errors(doc, without_index(full), "full") == [])
    # a route that is not known: absent or exact for a labelled report, refused without a label
    for label in ("template", "model"):
        for candidate in (report, absent):
            got = route_table_errors(doc, dict(candidate, generated_by=label), None)
            _require("unknown %s: %r" % (label, got), got == [])
    unlabeled = copy.deepcopy(report)
    del unlabeled["generated_by"]
    got = route_table_errors(doc, unlabeled, None)
    _require("unknown without a label refuses it: %r" % got, [c for c, _ in got if c == "R13"])
    # none listed: refused on every route
    covered = gene_document({"rs116855232": "CC"}, genes=("NUDT15",))
    plain = rp.v070s3_template(covered)
    extra = copy.deepcopy(plain)
    extra["sections"].append(copy.deepcopy(section_of(report, INDEX_ID)))
    for route in rp.V070S3_ROUTES:
        got = route_table_errors(covered, shaped(extra, route), route)
        _require("none listed, route %s: refused: %r" % (route, got), [c for c, _ in got if c == "R13"])
    # a legacy document never has it
    legacy = rp.v070s3_document([trait()], {RECORDED: "GA"})
    for finding in legacy["findings"]:
        del finding["result_type"]
    old = rp.v070s3_template(legacy)
    old["sections"].append(copy.deepcopy(section_of(report, INDEX_ID)))
    got = route_table_errors(legacy, old, None)
    _require("a legacy report refuses it: %r" % got, [c for c, _ in got if c == "R13"])
    return True


def stored_report():
    """A pre-1.4 release document (no content field) and its stored report: the index and no part of the RD-83 set."""
    doc = gene_document()
    for finding in doc["findings"]:
        for field in content.CONTENT_FIELDS:
            finding.pop(field, None)
    doc["schema_version"] = "1.3.0"
    report = rp.v070s3_template(doc)
    report["sections"] = [s for s in report["sections"] if s["section_id"] != "s_detected_first"]
    for section in report["sections"]:
        section["claims"] = [c for c in section["claims"] if not c["claim_id"].startswith("cx_")]
    return doc, report


@gate("V070S3.index_source")
def _index_source():
    """RD-93 check 3: each finding a line cites has its main claim once in s_pgx, under its own id, and no second copy
    anywhere, on every route; the route that is not known included."""
    doc, report = stored_report()
    got = rp.v070s3_check(doc, report, None)
    _require("the stored report with an exact index is accepted: %r" % got, got == [])
    got = rp.v070s3_check(doc, without_index(report), None)
    _require("and without an index: %r" % got, got == [])
    cyp = [f for f in doc["findings"] if f["gene"] == "CYP2C19"][0]
    main_id = "cl_" + cyp["finding_id"][2:]
    claims = section_of(report, "s_pgx")["claims"]
    main = [c for c in claims if c["claim_id"] == main_id][0]
    first_other = [f for f in doc["findings"] if f["finding_id"] != cyp["finding_id"]][0]["finding_id"]

    def edited(change):
        out = copy.deepcopy(report)
        change(section_of(out, "s_pgx"), [c for c in section_of(out, "s_pgx")["claims"] if c["claim_id"] == main_id][0],
               out)
        return out

    cases = (
        ("a main claim removed", edited(lambda s, c, r: s["claims"].remove(c))),
        ("moved to another section", edited(lambda s, c, r: (s["claims"].remove(c),
                                                             section_of(r, "s_summary")["claims"].append(c)))),
        ("doubled", edited(lambda s, c, r: s["claims"].append(copy.deepcopy(c)))),
        ("changed", edited(lambda s, c, r: c.update(text=c["text"].replace("*2", "*3")))),
        ("under another id", edited(lambda s, c, r: c.update(claim_id="cl_000000000000"))),
        ("copied under another id", edited(lambda s, c, r: s["claims"].append(dict(copy.deepcopy(main),
                                                                                  claim_id="x_copy")))),
        ("its id on a second claim", edited(lambda s, c, r: section_of(r, "s_summary")["claims"].append(
            dict(copy.deepcopy(section_of(r, "s_summary")["claims"][0]), claim_id=main_id)))),
        ("a citation missing", edited(lambda s, c, r: c["citations"].pop())),
        ("s_pgx twice", edited(lambda s, c, r: r["sections"].insert(1, dict(copy.deepcopy(s), claims=[])))),
        ("changed, its frame copied elsewhere", edited(lambda s, c, r: (
            section_of(r, "s_summary")["claims"].append(dict(copy.deepcopy(c), claim_id="x_copy")),
            c.update(text=c["text"] + " More.")))),
        ("its id on a later claim with other words", edited(lambda s, c, r: s["claims"].append(
            dict(copy.deepcopy(c), text="Another invented sentence.")))),
        ("another finding cited", edited(lambda s, c, r: c["citations"].append(
            {"finding_id": first_other, "field_path": "state"}))),
    )
    for name, candidate in cases:
        _require("%s: the index itself still matches the findings" % name,
                 section_of(candidate, INDEX_ID) == expected_index(doc["findings"]))
        for route, label in ((None, "template"), (None, "model")):
            got = index_messages(rp.v070s3_check(doc, dict(candidate, generated_by=label), route))
            _require("%s: R13 refuses the index: %r" % (name, got), [c for c, _ in got if c == "R13"])
    return True


@gate("V070S3.index_whole_section")
def _index_whole():
    doc, report = gene_report()
    home = section_of(report, INDEX_ID)

    def edited(change):
        out = copy.deepcopy(report)
        change(section_of(out, INDEX_ID), out)
        return out

    def citations(change):
        return edited(lambda s, r: change(s["claims"][0]["citations"]))

    cases = [("a line missing", edited(lambda s, r: s["claims"].pop(0))),
             ("the scope claim missing", edited(lambda s, r: s["claims"].pop())),
             ("a line doubled", edited(lambda s, r: s["claims"].insert(1, copy.deepcopy(s["claims"][0])))),
             ("lines out of order", edited(lambda s, r: s["claims"].insert(0, s["claims"].pop(1)))),
             ("a line changed", edited(lambda s, r: s["claims"][1].update(text=s["claims"][1]["text"] + " Also."))),
             ("the title changed", edited(lambda s, r: s.update(title="Medicines"))),
             ("a key added", edited(lambda s, r: s.update(contradiction_ids=[]))),
             ("a citation removed", citations(lambda c: c.pop())),
             ("a citation added", citations(lambda c: c.append(copy.deepcopy(c[0])))),
             ("citations swapped", citations(lambda c: c.insert(0, c.pop(1)))),
             ("a caveat added", edited(lambda s, r: s["caveat_ids"].append("prompt_scope"))),
             ("a caveat removed", edited(lambda s, r: s["caveat_ids"].remove("array_limits"))),
             ("not directly after s_pgx", edited(lambda s, r: r["sections"].insert(1, r["sections"].pop()))),
             ("twice", edited(lambda s, r: r["sections"].append(copy.deepcopy(home))))]
    cases += [("%s in the index" % cid, edited(lambda s, r, cid=cid: s["caveat_ids"].append(cid)))
              for cid in ("pgx_limits", "pgx_population", "g6pd_scope", "dpyd_coverage", "tpmt_coverage",
                          "vkorc1_scope", "ancestry_frequency", "frequency_scope", "rare_ppv")]
    for name, candidate in cases:
        for route in ("template", None):
            got = rp.v070s3_check(doc, candidate, route)
            _require("%s, route %s: R13 names the index: %r" % (name, route, got),
                     [c for c, m in index_messages(got) if c == "R13"])
    stray = copy.deepcopy(report)
    section_of(stray, "s_pgx")["claims"].append(copy.deepcopy(home["claims"][0]))
    got = rp.v070s3_check(doc, stray, "template")
    _require("an index claim outside the index is refused: %r" % got,
             [c for c, m in got if c == "R13" and "s_pgx/mi_" in m])
    return True


@gate("V070S3.index_wording_and_homes")
def _index_wording():
    """RD-93: the scans of R12 run on every index claim and caveat, whether or not R13 accepts the section; an index
    claim is nobody's own section and does not call for the RD-83 set."""
    doc, report = gene_report()
    bad = copy.deepcopy(report)
    section_of(bad, INDEX_ID)["claims"][0]["text"] += " It is safe."
    codes = {code for code, message in rp.v070s3_check(doc, bad, "template") if "mi_" in message or INDEX_ID in message}
    _require("a forbidden word is refused by R12 and by R13: %r" % codes, {"R12", "R13"} <= codes)
    stored_doc, stored = stored_report()
    first_gene = stored_doc["findings"][0]["finding_id"]
    only_index = copy.deepcopy(stored)
    section_of(only_index, "s_pgx")["claims"] = [c for c in section_of(only_index, "s_pgx")["claims"]
                                                 if c["citations"][0]["finding_id"] != first_gene]
    section_of(only_index, "s_summary")["claims"] = []
    got = rp.v070s3_check(stored_doc, only_index, None)
    said = [m for c, m in got if c == "R7" and first_gene in m]
    for part in ("is neither cited nor listed", "is cited only by the Summary"):
        _require("a finding cited by the index only has no own section (%s): %r" % (part, got),
                 [m for m in said if part in m])
    term = copy.deepcopy(report)
    line = section_of(term, INDEX_ID)["claims"][0]
    line["text"] += ' The source term for this tested combination is "poor metabolizer".'
    got = [m for c, m in rp.v070s3_check(doc, term, "template") if c == "R12" and line["claim_id"] in m
           and "forbidden wording" in m]
    _require("the phenotype sentence of a gene claim is not exempt in a line", got)
    got = rp.v070s3_check(stored_doc, stored, None)
    _require("the index calls for no detected list and no cx_ claim: %r" % got, got == [])
    return True


@gate("V070S3.index_is_code_owned")
def _index_code_owned():
    """RD-88, RD-93: no model writes, reads or is sent any part of the index."""
    import prompts
    doc = gene_document(extra=[(rp.v070s3_other(1), "GA")])
    for word in ("mi_scope", "mi_rosuvastatin", "s_medicine_index"):
        for reply in (json.dumps({word: "x"}), '{"sections": "%s"}' % word, "```json\n{\"a\": \"%s\"}\n```" % word):
            _require("a reply with %s is reserved" % word, stage3.reserved_reply(reply))
    _require("an ordinary word is not", not stage3.reserved_reply('{"a": "semi_dominant medicine"}'))

    def requests():
        skeleton, _fallback = stage3.build_skeleton(doc, "0" * 64)
        import prompt
        return (stage3.skeleton_prompt(doc, skeleton, "0" * 64), prompt.build_messages(doc, "0" * 64))

    with_index = requests()
    with mock.patch.object(stage3, "medicine_index_section", lambda _findings: None):
        without = requests()
        _require("the patched report holds none",
                 INDEX_ID not in [s["section_id"] for s in stage3.build_skeleton(doc, "0" * 64)[0]["sections"]])
    _require("the captured requests are equal with and without the index", with_index == without)
    _require("no request names it", "mi_" not in json.dumps(with_index) and "Medicines named" not in
             json.dumps(with_index))
    skeleton, fallback = stage3.build_skeleton(doc, "0" * 64)
    _require("no index claim is blanked or has a fallback",
             section_of(skeleton, INDEX_ID) == prompts.medicine_index_section(doc["findings"])
             and not [k for k in fallback if k.startswith("mi_")])
    return True


def narrate_command(doc, extra, replies=()):
    """(status, requests, written report or None, run record) of a narrate run with an invented model."""
    requests = []
    with folder("v070s3b-index-") as directory:
        path = os.path.join(directory, "findings.json")
        write_json(path, doc)

        def chat(messages=None, **_kwargs):
            requests.append(copy.deepcopy(messages))
            reply = replies[min(len(requests), len(replies)) - 1]
            return reply(path) if callable(reply) else reply

        with mock.patch.object(stage3.llm, "chat", chat):
            status, _out, err = quiet(stage3.main, [path, "-o", os.path.join(directory, "report.md")] + list(extra))
        written = record = None
        if os.path.exists(os.path.join(directory, "report.ir.json")):
            with open(os.path.join(directory, "report.ir.json"), encoding="utf-8") as fh:
                written = json.load(fh)
            with open(os.path.join(directory, "report.run.json"), encoding="utf-8") as fh:
                record = json.load(fh)
    _require("the run ends with 0: %r %r" % (status, err), status == 0)
    return status, requests, written, record


@gate("V070S3.index_of_other_findings")
def _index_edited():
    """The caveat list follows what a line cites; a findings file whose names cannot be built is refused, never a
    crash."""
    import prompts
    doc, report = gene_report()
    edited = copy.deepcopy(doc)
    cyp = [f for f in edited["findings"] if f["gene"] == "CYP2C19"][0]
    cyp["call"]["strand"] = "ambiguous"
    cyp["confidence"]["array_reliability"]["rarity_class"] = "rare"
    got = prompts.medicine_index_section(edited["findings"])["caveat_ids"]
    _require("the caveats of a strand-ambiguous rare result: %r" % got,
             got == ["array_limits", "rare_ppv", "strand_ambiguous"])

    # the scope claim cites in the order of first citation, whatever the finding ids are
    renamed = copy.deepcopy(doc)
    order = [c["finding_id"] for c in expected_index(doc["findings"])["claims"][-1]["citations"]]
    names = {old: "f_%012x" % (0xffffffffffff - number) for number, old in enumerate(order)}
    for finding in renamed["findings"]:
        finding["finding_id"] = names.get(finding["finding_id"], finding["finding_id"])
    got = [c["finding_id"] for c in prompts.medicine_index_section(renamed["findings"])["claims"][-1]["citations"]]
    _require("the scope claim keeps the order of first citation: %r" % got, got == [names[old] for old in order])

    def refused(names, part):
        changed = copy.deepcopy(doc)
        pgx = [f for f in changed["findings"] if f["gene"] == "CYP2C19"][0]["pgx"]
        pgx.update(alleles_detected=[], phasing="unphased_ambiguous", ambiguous_drugs=names)
        messages = [m for c, m in rp.v070s3_check(changed, report, "template") if c == "R13" and INDEX_ID in m]
        _require("%r: refused with %r: %r" % (names, part, messages), [m for m in messages if part in m])

    refused(["not-a-medicine"], "the expected section cannot be built")
    refused(["citalopram", "clopidogrel", "escitalopram", "sertraline", "not-a-medicine"], "does not stand once")
    return True


@gate("V070S3.index_narrate_routes")
def _index_narrate():
    doc = gene_document(extra=[(rp.v070s3_other(1), "GA")])
    want = expected_index(doc["findings"])
    carrier = "cl_" + rp.v070s3_finding(doc, CARRIER)["finding_id"][2:]
    sentence = json.dumps({carrier: "One copy of the effect allele was detected for this invented condition."})
    _s, requests, written, record = narrate_command(doc, ["--mode", "skeleton"], [sentence])
    _require("an accepted skeleton holds the index",
             written["generated_by"] == "model" and not record["used_fallback"]
             and section_of(written, INDEX_ID) == want)
    _s, _r, written, record = narrate_command(doc, ["--mode", "skeleton"], ['{"mi_scope": "x"}'])
    _require("a fallback skeleton holds it", record["used_fallback"] and section_of(written, INDEX_ID) == want)
    _s, requests, written, record = narrate_command(doc, ["--mode", "full"], ['{"sections": [{"section_id": '
                                                                              '"s_medicine_index"}]}'])
    _require("a full fallback holds it", record["used_fallback"] and len(requests) == 1
             and section_of(written, INDEX_ID) == want)
    reply = rp.v070s3_as_route(rp.v070s3_template(doc), "full")
    reply["sections"] = [s for s in reply["sections"] if s["section_id"] not in (INDEX_ID, "s_pgx")]
    for section in reply["sections"]:
        section["claims"] = [c for c in section["claims"] if c["claim_id"] == carrier]
        section["caveat_ids"] = ["array_limits", "rare_ppv"]
    del reply["findings_hash"]
    accepted = lambda path: json.dumps(dict(reply, findings_hash=stage3.sha256_file(path)))  # noqa: E731
    _s, requests, written, record = narrate_command(doc, ["--mode", "full"], [accepted])
    _require("an accepted full report has none", not record["used_fallback"]
             and INDEX_ID not in [s["section_id"] for s in written["sections"]])
    only_genes = gene_document()
    _s, requests, written, _record = narrate_command(only_genes, ["--mode", "full"], ["unused"])
    _require("nothing to narrate: the template report with the index",
             requests == [] and section_of(written, INDEX_ID) == expected_index(only_genes["findings"]))
    return True


INDEX_MARKDOWN = (
    "## Medicines named by gene results\n\n"
    "- azathioprine: named in the results for NUDT15 and TPMT, which are read separately. Details: Pharmacogenomics. "
    "[ref 1]\n"
    "- citalopram: named in the result for CYP2C19. Details: Pharmacogenomics. [ref 2]\n"
    "- clopidogrel: named in the result for CYP2C19. Details: Pharmacogenomics. [ref 3]\n")


@gate("V070S3.index_rendered")
def _index_rendered():
    doc = placed_document()
    report = rp.v070s3_template(doc)
    markdown = stage3.render(doc, report)
    _require("the first lines as written", INDEX_MARKDOWN in markdown)
    part = markdown.split("## Medicines named by gene results")[1].split("\n## ")[0]
    _require("caveat, references and no Read more",
             "**Caveats**\n- Array-based genotyping covers" in part and "**References**" in part
             and "**Read more**" not in part)
    page = render_html.write(render_html.blocks(doc, report))
    _require("the page passes its self-check", render_html.check(page, doc, report, markdown) == [])
    ids = [s["section_id"] for s in report["sections"]]
    at = ids.index(INDEX_ID) + 1
    head = '<section id="sec-%d" class="report-section">' % at
    start = page.index(head)
    end = page.index("</section>", start) + len("</section>\n")
    block = page[start:end]
    _require("the index block has its rows, its references and no Read more",
             block.count('id="ref-%d-' % at) == len(section_of(report, INDEX_ID)["claims"])
             and "Read more" not in block)
    for number in range(1, len(section_of(report, INDEX_ID)["claims"]) + 1):
        _require("claim %d links to its own row" % number,
                 block.count('href="#ref-%d-%d"' % (at, number)) == 1)
    rest = page[:start] + page[end:]
    for later in range(at + 1, len(ids) + 1):
        rest = rest.replace('id="sec-%d"' % later, 'id="sec-%d"' % (later - 1))
        rest = rest.replace("ref-%d-" % later, "ref-%d-" % (later - 1))
    plain = without_index(report)
    _require("apart from the index the page differs only by the section numbers after it",
             len(ids) > at and rest == render_html.write(render_html.blocks(doc, plain)))
    link = 'href="#ref-%d-1"' % (at + 1)
    _require("the fixture has a cited section after the index", page.count(link) == 1)
    altered = page.replace(link, 'href="#ref-%d-1"' % at)
    _require("one altered link destination is refused", render_html.check(altered, doc, report, markdown) != [])
    return True


# =============================================================================
# S3 code review, fix round 1: gates for changes of meaning that no earlier gate saw (r467 F2). Each passed on the code
# before the round and pins one behavior.
# =============================================================================
PAH = "rs1801152"
CONFIRM_TEXT = "Array calls can be inaccurate; this result should be confirmed by a clinical-grade test."


def one_section(doc, rsids):
    """An unlabeled report part: one section whose claims cite the named findings."""
    return {"section_id": "s_x", "title": "X", "caveat_ids": [], "claims": [
        {"claim_id": "c%d" % number, "text": "x",
         "citations": [{"finding_id": rp.v070s3_finding(doc, rsid)["finding_id"], "field_path": "state"}]}
        for number, rsid in enumerate(rsids)]}


@gate("V070S3.caution_identity_holds_the_chromosome")
def _identity_chromosome():
    entry = dict(rp.v070s3_carrier(PAH), chromosome="13")
    finding = rp.v070s3_finding(rp.v070s3_document([entry], {PAH: "GT"}), PAH)
    _require("detected on the other chromosome",
             finding["state"] == "detected" and finding["chromosome"] == "13")
    _require("no caution: %r" % finding["caveats"], CONFIRM_TEXT not in json.dumps(finding))
    return True


@gate("V070S3.rare_caution_support")
def _rare_support():
    """F02: a cited, detected, rare or ultra_rare result, and only that, lets a section that cites an unheld carrier
    hold rare_ppv."""
    for af, pair, rarity, refused in ((0.001, "GA", "rare", False), (0.00001, "GA", "ultra_rare", False),
                                      (0.001, "GG", "rare", True), (0.00001, "GG", "ultra_rare", True)):
        doc = rp.v070s3_document([rp.v070s3_carrier(PAH), rp.v070s3_other(1, af=af)], {PAH: "GT", CARRIER: pair})
        got = rp.v070s3_finding(doc, CARRIER)["confidence"]["array_reliability"]["rarity_class"]
        _require("the rarity %s: %s" % (rarity, got), got == rarity)
        got = content.section_cautions(one_section(doc, (PAH, CARRIER)), doc)
        _require("%s %s: %r" % (rarity, pair, got), got == (True, refused))
        _require("the template is valid", rp.v070s3_check(doc, rp.v070s3_template(doc), "template") == [])
    return True


@gate("V070S3.caution_text_on_a_finding_calls_for_the_section_caveat")
def _caution_text():
    doc = rp.v070s3_document([rp.v070s3_other(1)], {CARRIER: "GA"})
    rp.v070s3_finding(doc, CARRIER)["caveats"].append(CONFIRM_TEXT)
    _require("the section needs the caveat", content.section_cautions(one_section(doc, (CARRIER,)), doc)[0] is True)
    return True


@gate("V070S3.scope_caveats_follow_claims_not_contradictions")
def _claims_only():
    doc = rp.v070s3_document([trait()], {RECORDED: "GA"})
    finding_id = rp.v070s3_finding(doc, RECORDED)["finding_id"]
    doc["contradictions"] = [{"contradiction_id": "c_1", "finding_ids": [finding_id]}]
    part = dict(one_section(doc, ()), contradiction_ids=["c_1"])
    _require("no claim cites the trait", content.section_scope_caveats(part, doc, full=True) == [])
    return True


@gate("V070S3.a_frequency_of_zero_is_held")
def _zero_frequency():
    finding = rp.v070s3_finding(rp.v070s3_document([rp.v070s3_other(1, af=0.0)], {CARRIER: "GA"}), CARRIER)
    _require("the gnomAD link stays: %r" % finding["references"],
             "gnomAD" in [reference["source"] for reference in finding["references"]])
    return True


def legacy_document(entries, genotypes):
    """The findings of the same entries without result_type, which makes the document a legacy one."""
    old = [{key: value for key, value in entry.items() if key != "result_type"} for entry in entries]
    doc = rp.v070s3_document(old, genotypes)
    _require("a legacy document", not [f for f in doc["findings"] if "result_type" in f])
    return doc


@gate("V070S3.placement_leaves_a_legacy_report")
def _legacy_placement():
    """RD-86: code places no id in a legacy report and removes neither new one, so a model's id is refused."""
    doc = legacy_document([rp.v070s3_other(1)], {CARRIER: "GA"})
    report = rp.v070s3_as_route(rp.v070s3_template(doc), "full")
    report["sections"][0]["caveat_ids"].append("ancestry_frequency")
    before = copy.deepcopy(report)
    stage3.place_code_caveats(report, doc)
    _require("the legacy report is left as it came", report == before)
    _require("and R6 refuses the id", len(r6(rp.v070s3_check(doc, report, "full"), "ancestry_frequency")) == 1)
    return True


# =============================================================================
# S3 code review, fix round 1: the defects of r466 to r468 and the reader's guide.
# =============================================================================
def holders(report, caveat_id):
    return [section["section_id"] for section in report["sections"] if caveat_id in section["caveat_ids"]]


def citing_rare(doc, report):
    """The sections that cite a detected rare or ultra_rare result, read here from the finding fields."""
    rare = {f["finding_id"] for f in doc["findings"] if f["state"] == "detected"
            and f["confidence"]["array_reliability"]["rarity_class"] in ("rare", "ultra_rare")}
    return [section["section_id"] for section in report["sections"]
            if rare & {c["finding_id"] for claim in section["claims"] for c in claim["citations"]}]


def misplaced_rare_is_refused(what, doc, report, route):
    """rare_ppv put into each section that cites no detected rare result gives one R6 that names the section."""
    shaped = shaped_for(report, route)
    _require("%s route %s: the report is valid" % (what, route), rp.v070s3_check(doc, shaped, route) == [])
    supported = citing_rare(doc, shaped)
    for section in shaped["sections"]:
        sid = section["section_id"]
        if sid in supported:
            continue
        got = r6(rp.v070s3_check(doc, rp.v070s3_set_list(shaped, sid, add=("rare_ppv",)), route), "rare_ppv")
        _require("%s route %s, %s: one R6 refusal: %r" % (what, route, sid, got), len(got) == 1 and sid in got[0])
    return supported


def shaped_for(report, route):
    """`shaped` of the index checks for a report with an index, else the plain shape of the route."""
    if any(section["section_id"] == INDEX_ID for section in report["sections"]):
        return shaped(report, route)
    return rp.v070s3_as_route(report, route)


@gate("V070S3.rare_caution_needs_a_cited_detected_rare_result")
def _rare_needs_support():
    """Owner decision of 2027-01-01: every section of every report, stored ones included."""
    mixed = placed_document()
    common = rp.v070s3_document([rp.v070s3_other(1, af=0.3), trait()], {CARRIER: "GA", RECORDED: "GA"})
    absent = rp.v070s3_document([rp.v070s3_other(1), trait()], {CARRIER: "GG", RECORDED: "GA"})
    for what, doc in (("mixed", mixed), ("common only", common), ("rare not detected", absent)):
        report = rp.v070s3_template(doc)
        for route in (None,) if what == "mixed" else ("template", "skeleton", "full", None):
            supported = misplaced_rare_is_refused(what, doc, report, "template" if route is None else route)
        stored = [s["section_id"] for s in report["sections"] if s["section_id"] not in citing_rare(doc, report)]
        for sid in stored:
            got = r6(rp.v070s3_check(doc, rp.v070s3_set_list(report, sid, add=("rare_ppv",)), None), "rare_ppv")
            _require("%s stored, %s: one R6 refusal: %r" % (what, sid, got), len(got) == 1 and sid in got[0])
        _require("%s: the template holds it exactly where a detected rare result is cited: %r %r"
                 % (what, holders(report, "rare_ppv"), supported),
                 holders(report, "rare_ppv") == citing_rare(doc, report))
        _require("%s: where the rule requires it, removing it is refused" % what, all(
            [code for code, message in rp.v070s3_check(doc, rp.v070s3_set_list(report, sid, drop=("rare_ppv",)),
                                                       "template") if "rare_ppv" in message]
            for sid in holders(report, "rare_ppv")))
        _require("%s: the sample has both kinds of section or no rare one" % what,
                 bool(holders(report, "rare_ppv")) == (what == "mixed"))
    return True


@gate("V070S3.rare_caution_in_a_legacy_report")
def _rare_legacy():
    for af, supported in ((0.3, False), (0.001, True)):
        doc = legacy_document([rp.v070s3_other(1, af=af)], {CARRIER: "GA"})
        report = rp.v070s3_template(doc)
        sid = report["sections"][0]["section_id"]
        _require("af %s: the template" % af, holders(report, "rare_ppv") == ([sid] if supported else []))
        added = report if supported else rp.v070s3_set_list(report, sid, add=("rare_ppv",))
        got = r6(rp.v070s3_check(doc, added, None), "rare_ppv")
        _require("af %s: stored: %r" % (af, got), len(got) == (0 if supported else 1))
        reply = rp.v070s3_as_route(added, "full")
        del reply["findings_hash"]
        _status, requests, written = full_command(doc, [reply])
        _require("af %s: accepted at once" % af, len(requests) == 1 and "generated_by" not in written)
        _require("af %s: the full route keeps it only beside the result: %r" % (af, written["sections"]),
                 holders(written, "rare_ppv") == ([sid] if supported else []))
        _require("and the other ids stay", "array_limits" in written["sections"][0]["caveat_ids"])
    return True


@gate("V070S3.rare_caution_full_mode")
def _rare_full():
    doc = rp.v070s3_document([rp.v070s3_other(1), trait(), trait(rsid=UNLISTED, position=5)],
                             {CARRIER: "GA", RECORDED: "GA", UNLISTED: "GA"})
    reply = full_reply(doc)
    for sid in ("s_part0", "s_part1"):
        section_of(reply, sid)["caveat_ids"] += ["rare_ppv", "rare_ppv"]
    _status, requests, written = full_command(doc, [reply])
    _require("accepted at once", len(requests) == 1 and "generated_by" not in written)
    _require("it leaves the sections with no rare result: %r" % holders(written, "rare_ppv"),
             holders(written, "rare_ppv") == ["s_summary", "s_first"])
    return True


@gate("V070S3.rare_caution_text_on_an_undetected_result")
def _rare_text_without_support():
    """A gene result edited to hold the rare text, with no detected rare allele: the template does not take it from
    the text, so it stays valid."""
    doc = gene_document({"rs2231142": "GG"}, genes=("ABCG2",))
    finding = doc["findings"][0]
    _require("not detected", finding["state"] == "covered_reference")
    import caveats
    finding["caveats"].append(caveats.CAVEAT_REGISTRY["rare_ppv"])
    report = rp.v070s3_template(doc)
    _require("no section holds it: %r" % holders(report, "rare_ppv"), holders(report, "rare_ppv") == [])
    got = rp.v070s3_check(doc, report, "template")
    _require("and the template is valid: %r" % got, got == [])
    return True


@gate("V070S3.array_confirm_once_in_a_section")
def _confirm_once():
    doc = rp.v070s3_document([rp.v070s3_carrier(PAH)], {PAH: "GT"})
    report = rp.v070s3_template(doc)
    home = holders(report, "array_confirm")
    _require("sections hold it: %r" % home, "s_carrier_status" in home)
    for route in rp.V070S3_ROUTES:
        shaped_report = rp.v070s3_as_route(report, route)
        _require("route %s: once is accepted" % route, rp.v070s3_check(doc, shaped_report, route) == [])
        for sid in holders(shaped_report, "array_confirm"):
            for times in (2, 3):
                candidate = rp.v070s3_set_list(shaped_report, sid, add=("array_confirm",) * (times - 1))
                got = rp.v070s3_check(doc, candidate, route)
                found = r6(got, "array_confirm")  # the list of detected results is also refused by R13
                _require("route %s, %s, %d times: one R6 refusal: %r" % (route, sid, times, got),
                         len(found) == 1 and sid in found[0])
    return True


@gate("V070S3.trait_build_refusal_prints_no_rejected_allele")
def _no_rejected_allele():
    """An effect allele outside the reference and alternate pair also draws the strand warning, which prints it."""
    for change, item, build in (({}, "effect_allele", "GRCh37"), ({"position": 11856379}, "position", "GRCh37"),
                                ({"rsid": "rs4988235"}, "record", "GRCh37"), ({}, "genome_build", "GRCh38")):
        entry = trait(effect="C", **change)
        entry.update(alternate_allele="A", alternate_alleles=["A"])
        targets = {"panel_version": "0.0.1", "genome_build": build, "variants": [entry]}
        with folder("v070s3b-echo-") as inputs, folder("v070s3b-echo-out-") as out:
            path = os.path.join(inputs, "targets.json")
            write_json(path, targets)
            with mock.patch.object(build_panel.report_content, "load_list",
                                   lambda path=None: copy.deepcopy(EMPTY_LIST)):
                status, printed, err = quiet(build_panel.main, ["--targets", path, "-o",
                                                                os.path.join(out, "panel.json")])
            left = snapshot(out)
        _require("%s: refused with the failed item: %r %r" % (item, status, err),
                 status == 1 and REFUSAL % ("trait " + entry["rsid"], item) in err)
        everything = printed + err
        _require("%s: no allele is printed: %r" % (item, everything),
                 "'C'" not in everything and "warning" not in everything and everything.count("\n") == 1)
        _require("%s: nothing is written" % item, left == {})
    unlisted = trait(rsid="rs9900001", effect="C")
    unlisted.update(alternate_allele="A", alternate_alleles=["A"])
    status, err, before, after = build_command([unlisted])
    _require("an unlisted trait still draws the warning: %r %r" % (status, err),
             status == 0 and "possible strand mismatch" in err)
    return True


def repair_shapes():
    """(name, the caveat_ids of every section of a malformed reply, or None for no list at all)."""
    import caveats
    placed = ("array_confirm", "ancestry_frequency", "vkorc1_scope")
    texts = [caveats.CAVEAT_REGISTRY[cid] for cid in placed]
    return (("no list", None), ("a string", "array_limits"), ("an empty object", {}),
            ("an object with array_limits", {"array_limits": True}),
            ("an object with the three ids", dict.fromkeys(("array_limits",) + placed, True)),
            ("an object with the three texts", dict.fromkeys(["array_limits"] + texts, True)))


@gate("V070S3.repair_names_no_placed_caveat")
def _repair_names_no_placed_id():
    """RD-86, RD-97, D-F02: whatever shape a reply's caveat list has, what code writes to the model names no id that
    code places and holds no text of one."""
    import caveats
    placed = ("array_confirm", "ancestry_frequency", "vkorc1_scope")
    forbidden = list(placed) + [caveats.CAVEAT_REGISTRY[cid] for cid in placed]
    doc = rp.v070s3_document([rp.v070s3_carrier(PAH), trait()], {PAH: "GT", RECORDED: "GA"})
    good = rp.v070s3_as_route(rp.v070s3_template(doc), "full")
    del good["findings_hash"]
    for section in good["sections"]:
        section["caveat_ids"] = [c for c in section["caveat_ids"] if c not in placed]
    for name, shape in repair_shapes():
        bad = copy.deepcopy(good)
        for section in bad["sections"]:
            if shape is None:
                del section["caveat_ids"]
            else:
                section["caveat_ids"] = copy.deepcopy(shape)
        _status, requests, written = full_command(doc, [bad, good])
        _require("%s: two requests and an accepted reply" % name, len(requests) == 2 and "generated_by" not in written)
        _require("%s: the request is the first one, the reply and one repair" % name,
                 requests[1][:-2] == requests[0] and requests[1][-2]["role"] == "assistant")
        repair = requests[1][-1]["content"]
        _require("%s: the repair states a violation: %r" % (name, repair), "\n- [" in repair and "caveat" in repair)
        _require("%s: the repair names no placed id or text: %r" % (name, repair),
                 not [part for part in forbidden if part in repair])
        _require("%s: the accepted report is placed" % name,
                 "array_confirm" in section_of(written, "s_carrier_status")["caveat_ids"]
                 and "ancestry_frequency" in section_of(written, "s_traits")["caveat_ids"])
    return True


@gate("V070S3.guide_names_the_gene_section_and_the_index")
def _guide_parts():
    text = read_text("docs/getting-started.md").split("## Reading the report")[1].split("`report.html`")[0]
    parts = [line for line in text.split("\n") if line.startswith("- **")]
    names = [line.split("**")[1] for line in parts]
    wanted = ["Pharmacogenomics", "Medicines named by gene results"]
    at = [i for i, name in enumerate(names) if name.rstrip(":") in wanted]
    _require("both are listed, in report order: %r" % names,
             [names[i].rstrip(":") for i in at] == wanted and at == [at[0], at[0] + 1])
    before = [i for i, name in enumerate(names) if name.startswith("Health-related")]
    after = [i for i, name in enumerate(names) if name.startswith("Evidence and sources")]
    _require("after the health sections and before the evidence section", before[-1] < at[0] and at[-1] < after[0])
    return True


def run(check):
    def attempt(name, fn):
        try:
            result = fn()
        except Exception as exc:  # noqa: BLE001
            print(f"  detail {name}: {type(exc).__name__}: {str(exc)[:600]}")
            check(name, False)
            return
        if not result:
            print(f"  detail {name}: gate returned false")
        check(name, bool(result))

    for name, fn in GATES:
        attempt(name, fn)


def main():
    import runtmp
    runtmp.activate(tool="test_release_s3")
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
