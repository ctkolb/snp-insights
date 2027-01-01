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
