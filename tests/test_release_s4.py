#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 ctkolb
"""v0.7.0 S4, release verification: what the real commands write for the new entries and states, and the move of the
version to 0.7.0. Every input is invented; no real data is read. Models are stubbed; nothing is sent. The online
endpoint shares the local path and is not run.

Run standalone:  python -B tests/test_release_s4.py
Or as part of:   python tests/test_pipeline.py

The checks live here and not in tests/test_release_panel.py because that file is near the guard's large-file limit. The
builders of the S3 suites are reused. Every gate is isolated, as there.
"""
import ast
import copy
import datetime
import hashlib
import html
import importlib
import json
import os
import re
import sys
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests"))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
sys.path.insert(1, ROOT)

import test_release_panel as rp  # noqa: E402
import test_release_s3 as s3  # noqa: E402

from snp_insights import cli  # noqa: E402

import render_html  # noqa: E402  (test_release_s3 put stage2, stage3 and tools on the path)

stage3 = s3.stage3
_require = rp._require
GATES = []

OUTPUTS = ("findings.json", "report.html", "report.ir.json", "report.md", "report.run.json")
SHIPPED_PANEL = os.path.join(ROOT, "data", "targets.release-panel.json")


def gate(name):
    def register(fn):
        GATES.append((name, fn))
        return fn
    return register


@gate("V070S4.module_has_no_network_imports")
def _no_network_imports():
    tree = ast.parse(s3.read_text("tests/test_release_s4.py"))
    names = {alias.name.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
    names |= {node.module.split(".")[0] for node in ast.walk(tree)
              if isinstance(node, ast.ImportFrom) and node.module}
    _require("no network module: %r" % sorted(names), not names & {"socket", "urllib", "http", "requests", "ssl"})
    return True


# =============================================================================
# The real `run` command on invented raw files.
# =============================================================================
def raw_of(rows):
    """An invented raw file of rows (rsid, chromosome, position, two letters)."""
    lines = ["#Invented synthetic raw data for a test; not a real person.",
             "#Data was collected using AncestryDNA array version: TESTARRAY-1",
             "#using human reference build 37.1 coordinates.", "rsid\tchromosome\tposition\tallele1\tallele2"]
    lines += ["%s\t%s\t%d\t%s\t%s" % (rsid, chromosome, position, pair[0], pair[1])
              for rsid, chromosome, position, pair in rows]
    return "\n".join(lines) + "\n"


def rows_of(entries, genotypes):
    """The rows of the entries that have a genotype ({rsid: two letters})."""
    return [(e["rsid"], e["chromosome"], e["position"], genotypes[e["rsid"]]) for e in entries
            if genotypes.get(e["rsid"])]


def run_command(raw, panel, extra=(), replies=(), earlier=None):
    """The real `run` command. `raw` is the text of a raw file or the name of a committed fixture; `panel` is a panel or
    None for the shipped one; `replies` are the model's, in turn (a callable gets the findings path); `earlier` is
    {name: bytes} of files that stand in the output folder before a `--force` run. Returns (status, stderr, requests,
    {name: bytes} of the output folder afterwards, or None when it does not exist)."""
    requests = []
    with s3.folder("v070s4-run-") as directory:
        out = os.path.join(directory, "out")
        if raw.endswith(".txt"):
            raw_path = os.path.join(ROOT, "fixtures", raw)
        else:
            raw_path = os.path.join(directory, "raw.txt")
            with open(raw_path, "w", encoding="utf-8") as fh:
                fh.write(raw)
        panel_path = SHIPPED_PANEL
        if panel is not None:
            panel_path = os.path.join(directory, "panel.json")
            s3.write_json(panel_path, panel)
        flags = list(extra)
        if earlier is not None:
            os.mkdir(out)
            for name, data in earlier.items():
                with open(os.path.join(out, name), "wb") as fh:
                    fh.write(data)
            flags.append("--force")

        def chat(messages=None, **_kwargs):
            requests.append(copy.deepcopy(messages))
            reply = replies[min(len(requests), len(replies)) - 1]
            return reply(os.path.join(out, "findings.json")) if callable(reply) else reply

        with mock.patch.object(stage3.llm, "chat", chat):
            status, _printed, err = s3.quiet(cli.main, ["run", raw_path, panel_path, "--out-dir", out] + flags)
        left = s3.snapshot(out) if os.path.isdir(out) else None
    return status, err, requests, left


class Written:
    """The files of a run that ended with 0."""

    def __init__(self, status, err, requests, left):
        _require("the run ends with 0: %r %r" % (status, err[-600:]), status == 0)
        _require("five files: %r" % sorted(left), tuple(sorted(left)) == OUTPUTS)
        self.requests = requests
        self.findings = json.loads(left["findings.json"])
        self.report = json.loads(left["report.ir.json"])
        self.record = json.loads(left["report.run.json"])
        self.markdown = left["report.md"].decode("utf-8")
        self.page = left["report.html"].decode("utf-8")
        _require("the HTML report passes its self-check",
                 render_html.check(self.page, self.findings, self.report, self.markdown) == [])

    def ids(self):
        return [s["section_id"] for s in self.report["sections"]]

    def lists(self):
        return {s["section_id"]: s["caveat_ids"] for s in self.report["sections"]}


def written(raw, panel=None, extra=("--template-only",), replies=()):
    return Written(*run_command(raw, panel, extra, replies))


def markdown_sections(report, markdown):
    """{section id: its text, from its heading to the next one}."""
    out, rest = {}, markdown
    titles = [(s["section_id"], "\n## %s\n" % s["title"]) for s in report["sections"]]
    for sid, heading in titles:
        _require("one heading of %s" % sid, markdown.count(heading) == 1)
        rest = markdown.split(heading)[1]
        out[sid] = rest.split("\n## ")[0]
    return out


def page_sections(report, page):
    """{section id: its block of the HTML report}."""
    out = {}
    for number, section in enumerate(report["sections"], 1):
        head = '<section id="sec-%d" class="report-section">' % number
        _require("one block of %s" % section["section_id"], page.count(head) == 1)
        out[section["section_id"]] = page.split(head)[1].split("</section>")[0]
    return out


def shipped_entries():
    with open(SHIPPED_PANEL, encoding="utf-8") as fh:
        return {v["rsid"]: v for v in json.load(fh)["variants"]}


# =============================================================================
# M1: every state of the three carriers of v0.7.0, and the place of the two array cautions.
# =============================================================================
CARRIERS = ("rs1801152", "rs80338737", "rs62653012")  # PAH, GATM, RPE65
RARE_ROWS = ("rs121908529", "rs1799963")  # two shipped entries that are rare when detected
# file: per carrier (two letters, the state kind of rp.V070S3_STATES it must read as); None: no row at all.
# The no-effect letters exist for PAH and GATM only; PAH declares every letter, so it has no uninterpretable call.
STATE_FILES = {
    "reference": (("GG", "reference"), ("CC", "reference"), ("TT", "reference")),
    "no-effect": (("GA", "no-effect"), ("CA", "no-effect"), ("TT", "reference")),
    "one copy": (("GT", "het"), ("CT", "het"), ("TC", "het")),
    "two copies": (("TT", "hom"), ("TT", "hom"), ("CC", "hom")),
    "no call": (("00", "nocall"), ("00", "nocall"), ("00", "nocall")),
    "absent": ((None, "absent"), (None, "absent"), (None, "absent")),
    "uninterpretable": (("GG", "reference"), ("GG", "uninterpretable"), ("GT", "uninterpretable")),
}
OTHER_ROW = ("rs1800562", "6", 26093141, "GG")  # so that a file with no carrier row is still a raw file


def shipped_rows(pairs):
    entries = shipped_entries()
    return [(rsid, entries[rsid]["chromosome"], entries[rsid]["position"], pair) for rsid, pair in pairs]


def carrier_sentence(rsid, kind):
    gene, label = rp.V070S3_CARRIERS[rsid][:2]
    return "%s (%s): %s" % (label, gene, rp.V070S3_STATES[kind][2].format(effect=rp.V070S3_CARRIERS[rsid][5],
                                                                        label=label))


def state_raw(name):
    pairs = [(rsid, pair) for rsid, (pair, _kind) in zip(CARRIERS, STATE_FILES[name]) if pair is not None]
    return raw_of(shipped_rows(pairs) or [OTHER_ROW])


def caution_places(name, run, lists):
    """The caveat list of every section, and each caution text in the sections whose list names it, no others."""
    _require("%s: the caveat lists %r" % (name, run.lists()), run.lists() == lists)
    for form, parts, whole in (("Markdown", markdown_sections(run.report, run.markdown), run.markdown),
                               ("HTML", page_sections(run.report, run.page), run.page)):
        for caveat_id, text in (("array_confirm", rp.V070S3_CONFIRM), ("rare_ppv", rp.V070S3_RARE)):
            want = {sid: int(caveat_id in ids) for sid, ids in lists.items()}
            got = {sid: parts[sid].count(text) for sid in lists}
            _require("%s, %s, %s per section: %r" % (name, form, caveat_id, got), got == want)
            _require("%s, %s, %s nowhere else" % (name, form, caveat_id), whole.count(text) == sum(want.values()))


def state_cells():
    for name, cells in STATE_FILES.items():
        run = written(state_raw(name))
        for rsid, (_pair, kind) in zip(CARRIERS, cells):
            state, zygosity = rp.V070S3_STATES[kind][:2]
            finding = rp.v070s3_finding(run.findings, rsid)
            got = (finding["state"], finding["call"].get("zygosity"))
            _require("%s, %s: %r" % (name, rsid, got), got == (state, zygosity))
            want = carrier_sentence(rsid, kind)
            _require("%s, %s: once in the Markdown" % (name, rsid), run.markdown.count(want) == 1)
            _require("%s, %s: once in the HTML" % (name, rsid), run.page.count(html.escape(want, quote=True)) == 1)
        if name == "two copies":  # two copies of a carrier stand under the confirmation caution, as one copy does
            caution_places(name, run, CAUTION_CASES["confirm only"][2])


BASE_TAIL = {"s_discussion_prompts": ["array_limits", "not_covered", "prompt_scope"],
             "s_pgx": ["array_limits", "dpyd_coverage", "not_covered", "pgx_limits", "pgx_population", "prompt_scope",
                       "tpmt_coverage"],
             "s_traits": ["array_limits", "not_covered"]}
# case: (carriers with one copy, the rare rows detected, the caveat list of every section)
CAUTION_CASES = {
    "both": (True, True, dict(
        BASE_TAIL,
        s_detected_first=["array_confirm", "array_limits", "not_covered", "rare_ppv"],
        s_summary=["array_confirm", "array_limits", "not_covered", "rare_ppv"],
        s_carrier_status=["array_confirm", "array_limits", "frequency_scope", "not_covered", "rare_ppv"],
        s_associations=["array_limits", "not_covered", "rare_ppv"])),
    "confirm only": (True, False, dict(
        BASE_TAIL,
        s_detected_first=["array_confirm", "array_limits", "not_covered"],
        s_summary=["array_confirm", "array_limits", "not_covered"],
        s_carrier_status=["array_confirm", "array_limits", "not_covered"],
        s_associations=["array_limits", "not_covered"])),
    "rare only": (False, True, dict(
        BASE_TAIL,
        s_detected_first=["array_limits", "not_covered", "rare_ppv"],
        s_summary=["array_limits", "not_covered", "rare_ppv"],
        s_carrier_status=["array_limits", "frequency_scope", "not_covered", "rare_ppv"],
        s_associations=["array_limits", "not_covered", "rare_ppv"])),
    "neither": (False, False, dict(
        BASE_TAIL,
        s_detected_first=["array_limits", "not_covered"],
        s_summary=["array_limits", "not_covered"],
        s_carrier_status=["array_limits", "not_covered"],
        s_associations=["array_limits", "not_covered"])),
}


def caution_raw(name):
    one_copy, rare = CAUTION_CASES[name][:2]
    pairs = list(zip(CARRIERS, ("GT", "CT", "TC") if one_copy else ("GG", "CC", "TT")))
    return raw_of(shipped_rows(pairs + ([(rsid, "GA") for rsid in RARE_ROWS] if rare else [])))


def caution_cases():
    for name, (_one_copy, rare, lists) in CAUTION_CASES.items():
        run = written(caution_raw(name))
        if rare:
            got = [(f["state"], f["confidence"]["array_reliability"]["rarity_class"])
                   for f in (rp.v070s3_finding(run.findings, rsid) for rsid in RARE_ROWS)]
            _require("%s: the rare rows are detected: %r" % (name, got), got == [("detected", "rare")] * 2)
        caution_places(name, run, lists)
        _require("%s: no array_confirm outside the carrier sections" % name, not [
            sid for sid in ("s_associations", "s_pgx", "s_traits", "s_discussion_prompts")
            if "array_confirm" in run.lists()[sid]])


@gate("V070S4.run_carrier_states")
def _carrier_states():
    """S4-I1: the three carriers of v0.7.0 read correctly in every state, and each caution stands where it belongs."""
    state_cells()
    caution_cases()
    return True


# =============================================================================
# M2: the refusal of a listed trait without a matching population-evidence record, by `run` in its default mode.
# =============================================================================
EARLIER = {name: ("an earlier %s\n" % name).encode() for name in OUTPUTS}


@gate("V070S4.run_trait_refusal")
def _trait_refusal():
    def command(entry, **keywords):
        entries = [entry, s3.trait(rsid=s3.UNLISTED, position=5)]
        return run_command(s3.raw_text(entries), s3.panel_of(entries), replies=["{}"], **keywords)

    status, err, requests, left = command(s3.trait())
    _require("the matched trait runs: %r %r" % (status, err), status == 0 and tuple(sorted(left)) == OUTPUTS)
    _require("one request", len(requests) == 1)
    for rsid, change, item in (("rs1801133", {"position": 11856379}, "position"),
                               ("rs4988235", {"rsid": "rs4988235"}, "record")):
        line = ("error: panel refused: trait %s: no matching approved population-evidence record for this listed trait; "
                "failed item: %s; no output was written" % (rsid, item))
        for earlier in (EARLIER, None):
            status, err, requests, left = command(s3.trait(**change), earlier=earlier)
            what = "%s, %s" % (item, "earlier files and --force" if earlier else "a new folder")
            _require("%s: exit 2: %r %r" % (what, status, err), status == 2)
            _require("%s: the line: %r" % (what, err), err.split("\n").count(line) == 1)
            _require("%s: no request" % what, requests == [])
            _require("%s: no value is echoed" % what, "11856" not in err)
            if earlier:
                _require("%s: every byte is unchanged" % what, left == EARLIER)
            else:  # the folder may stand, empty (owner decision of 2027-01-01)
                _require("%s: nothing is written: %r" % (what, left), not left)
    return True


# =============================================================================
# M3: the two scope caveats.
# =============================================================================
def scope_places(report, markdown, page, home, caveat_id, text):
    """The text stands once, in the section `home`, and nowhere else."""
    holding = [s["section_id"] for s in report["sections"] if caveat_id in s["caveat_ids"]]
    _require("the id stands in %s only: %r" % (home, holding), holding == [home])
    _require("and once there", section_ids_count(report, home, caveat_id) == 1)
    for form, whole, parts in (("Markdown", markdown, markdown_sections(report, markdown)),
                               ("HTML", page, page_sections(report, page))):
        _require("%s: the text once, inside %s" % (form, home), whole.count(text) == 1 and parts[home].count(text) == 1)


def section_ids_count(report, section_id, caveat_id):
    return s3.section_of(report, section_id)["caveat_ids"].count(caveat_id)


def accepted_carrier_sentence(path):
    """A skeleton reply: one sentence for the claim of the invented carrier of the findings file."""
    with open(path, encoding="utf-8") as fh:
        finding = rp.v070s3_finding(json.load(fh), s3.CARRIER)
    return json.dumps({"cl_" + finding["finding_id"][2:]:
                       "One copy of the effect allele was detected for this invented condition."})


def accepted_full_reply(path):
    """A full reply that narrates the invented carrier only: no gene section, no index, nothing reserved."""
    with open(path, encoding="utf-8") as fh:
        doc = json.load(fh)
    claim_id = "cl_" + rp.v070s3_finding(doc, s3.CARRIER)["finding_id"][2:]
    reply = rp.v070s3_as_route(rp.v070s3_template(doc), "full")
    reply["sections"] = [s for s in reply["sections"] if s["section_id"] not in ("s_pgx", s3.INDEX_ID)]
    for section in reply["sections"]:
        section["claims"] = [c for c in section["claims"] if c["claim_id"] == claim_id]
        section["caveat_ids"] = ["array_limits", "rare_ppv"]
    reply["findings_hash"] = stage3.sha256_file(path)
    return json.dumps(reply)


@gate("V070S4.run_scope_caveats")
def _scope_caveats():
    """The ancestry text by the real `run` command. The VKORC1 text is a synthetic findings check and NOT a command-line
    `run`: no gene table of the shipped panel gives a VKORC1 result, so one gene result of the findings is renamed and
    `narrate` writes from that file; `narrate` writes no HTML, so the HTML of each written report is rendered here."""
    for pair, state in (("GA", "detected"), ("GG", "covered_reference")):
        entries = [s3.trait()]
        run = written(raw_of(rows_of(entries, {s3.RECORDED: pair})), s3.panel_of(entries))
        _require("the state %s" % state, run.findings["findings"][0]["state"] == state)
        scope_places(run.report, run.markdown, run.page, "s_traits", "ancestry_frequency", s3.ANCESTRY_TEXT)
    entries = [s3.trait(rsid=s3.UNLISTED, position=5)]
    run = written(raw_of(rows_of(entries, {s3.UNLISTED: "GA"})), s3.panel_of(entries))
    _require("an unlisted trait: no id", "ancestry_frequency" not in json.dumps(run.report))
    _require("an unlisted trait: no text", s3.ANCESTRY_TEXT not in run.markdown and s3.ANCESTRY_TEXT not in run.page)

    doc = s3.gene_document(extra=[(rp.v070s3_other(1), "GA")])
    s3.as_vkorc1(doc)
    for name, extra, reply, by_model in (("template", ["--template-only"], None, "template"),
                                         ("accepted skeleton", ["--mode", "skeleton"], accepted_carrier_sentence,
                                          "model"),
                                         ("accepted full", ["--mode", "full"], accepted_full_reply, None)):
        report, markdown = narrate(doc, extra, reply)
        _require("%s: the route %r" % (name, report.get("generated_by")), report.get("generated_by") == by_model)
        page = render_html.write(render_html.blocks(doc, report))
        scope_places(report, markdown, page, "s_pgx", "vkorc1_scope", s3.VKORC1_TEXT)
    return True


def narrate(doc, extra, reply):
    """(written report, written Markdown) of `narrate` on a findings file of `doc`."""
    with s3.folder("v070s4-narrate-") as directory:
        path = os.path.join(directory, "findings.json")
        s3.write_json(path, doc)
        with mock.patch.object(stage3.llm, "chat", lambda messages=None, **_kwargs: reply(path)):
            status, _out, err = s3.quiet(stage3.main, [path, "-o", os.path.join(directory, "report.md")] + extra)
        _require("narrate ends with 0: %r %r" % (status, err), status == 0)
        with open(os.path.join(directory, "report.ir.json"), encoding="utf-8") as fh:
            report = json.load(fh)
        with open(os.path.join(directory, "report.md"), encoding="utf-8") as fh:
            markdown = fh.read()
    return report, markdown


@gate("V070S4.model_label_is_invented")
def _model_label_is_invented():
    """Review finding r476 F05: this file does not copy the runtime's default model name; the stubbed routes name an
    invented one."""
    default = re.search(r'add_argument\("--model", default="([^"]+)"', s3.read_text("stage3/run.py")).group(1)
    _require("this file does not copy the default model name",
             default not in s3.read_text("tests/test_release_s4.py"))
    return True


# =============================================================================
# M4: the medicine index on every route of `run`.
# =============================================================================
def gene_fixtures():
    """{name: (panel, raw text)} of the shipped gene entries alone, with one invented carrier, and with no gene call."""
    genes, tables = s3.gene_panel()
    carrier = rp.v070s3_other(1)
    mixed = [carrier] + genes
    called = dict(s3.GENE_GENOTYPES, **{s3.CARRIER: "GA"})
    uncalled = dict(called, **{e["rsid"]: "00" for e in genes})

    def panel(entries):
        return {"genome_build": "GRCh37", "strand": "forward", "sources": [], "merges": {},
                "variants": copy.deepcopy(entries), "pgx_genes": copy.deepcopy(tables)}

    return {"gene only": (panel(genes), raw_of(rows_of(genes, called))),
            "mixed": (panel(mixed), raw_of(rows_of(mixed, called))),
            "none": (panel(mixed), raw_of(rows_of(mixed, uncalled)))}


FALLBACK_REPLY = '{"mi_scope": "x"}'
MODEL = "invented-model"  # the replies are stubbed, so the name only has to reach report.run.json
# route: (the flags of `run`, the model's reply, requests, used_fallback, generated_by)
ROUTES = {
    "template": (["--template-only"], None, 0, True, "template"),
    "skeleton accepted": (["--mode", "skeleton", "--model", MODEL], accepted_carrier_sentence, 1, False, "model"),
    "skeleton fallback": (["--mode", "skeleton", "--model", MODEL], FALLBACK_REPLY, 1, True, "template"),
    "full fallback": (["--mode", "full", "--model", MODEL], FALLBACK_REPLY, 1, True, "template"),
    "full accepted": (["--mode", "full", "--model", MODEL], accepted_full_reply, 1, False, None),
}
# Nothing is left to narrate when every finding is a gene result: no request, and the template report.
GENE_ONLY_ROUTES = {
    "template": (["--template-only"], None, 0, True, "template"),
    "skeleton": (["--mode", "skeleton", "--model", MODEL], "unused", 0, True, "template"),
    "full": (["--mode", "full", "--model", MODEL], "unused", 0, True, "template"),
}
STAGED_LINES = tuple("%s: named in the result for %s. Details: Pharmacogenomics." % pair for pair in (
    ("atorvastatin", "SLCO1B1"), ("azathioprine", "TPMT"), ("capecitabine", "DPYD"), ("fluorouracil", "DPYD"),
    ("fluvastatin", "SLCO1B1"), ("lovastatin", "SLCO1B1"), ("mercaptopurine", "TPMT"), ("pitavastatin", "SLCO1B1"),
    ("thioguanine", "TPMT"))) + (s3.INDEX_SCOPE_SENTENCE,)


def gene_lines():
    return tuple((s3.TWO_GENES % drug) if len(genes) == 2 else (s3.ONE_GENE % (drug, genes[0]))
                 for drug, genes in s3.INDEX_LINES) + (s3.INDEX_SCOPE_SENTENCE,)


def run_route(raw, panel, route, what):
    flags, reply, requests, fallback, generated_by = route
    run = written(raw, panel, flags, [reply])
    model = None if "--template-only" in flags else MODEL
    mode = flags[1] if flags[0] == "--mode" else "skeleton"
    got = (len(run.requests), run.record["used_fallback"], run.report.get("generated_by"), run.record["mode"],
           run.record["model"])
    _require("%s: the route %r" % (what, got), got == (requests, fallback, generated_by, mode, model))
    return run


def require_index(run, lines, what):
    ids = run.ids()
    _require("%s: once, directly after s_pgx: %r" % (what, ids),
             ids.count(s3.INDEX_ID) == 1 and ids.index(s3.INDEX_ID) == ids.index("s_pgx") + 1)
    got = [c["text"] for c in s3.section_of(run.report, s3.INDEX_ID)["claims"]]
    _require("%s: the lines %r" % (what, got), got == list(lines))
    markdown = markdown_sections(run.report, run.markdown)[s3.INDEX_ID]
    page = page_sections(run.report, run.page)[s3.INDEX_ID]
    for line in lines:
        _require("%s: the Markdown line %r" % (what, line), markdown.count("\n- %s [ref " % line) == 1)
        _require("%s: the HTML line %r" % (what, line), page.count('<li class="claim">%s <a href=' % line) == 1)


def require_no_index(run, what):
    _require("%s: no index" % what, s3.INDEX_ID not in run.ids() and "s_pgx" in run.ids())
    for text in ("Medicines named by gene results", s3.INDEX_SCOPE_SENTENCE):
        _require("%s: nothing of it in either written form" % what, text not in run.markdown and text not in run.page)


def require_gene_claims(run, what):
    claims = [stage3.readable_claim(copy.deepcopy(f))["text"] for f in run.findings["findings"]
              if f.get("result_type") == "pgx_gene"]
    _require("%s: four gene results" % what, len(claims) == 4)
    written_texts = [c["text"] for c in s3.section_of(run.report, "s_pgx")["claims"]]
    for text in claims:
        _require("%s: the gene claim in all three: %r" % (what, text[:60]),
                 written_texts.count(text) == 1 and text in run.markdown and html.escape(text, quote=True) in run.page)


@gate("V070S4.run_index_routes")
def _index_routes():
    """The index on every route of the real `run` command: present where a gene result names a medicine and the report is
    code-owned, absent from an accepted full report and where no medicine is named."""
    fixtures = gene_fixtures()
    for name, route in GENE_ONLY_ROUTES.items():
        what = "gene only, %s" % name
        run = run_route(fixtures["gene only"][1], fixtures["gene only"][0], route, what)
        require_index(run, gene_lines(), what)
    for fixture in ("mixed", "none"):
        panel, raw = fixtures[fixture]
        for name, route in ROUTES.items():
            what = "%s, %s" % (fixture, name)
            run = run_route(raw, panel, route, what)
            if fixture == "mixed" and name != "full accepted":
                require_index(run, gene_lines(), what)
            else:
                require_no_index(run, what)
            require_gene_claims(run, what)
    run = run_route("raw.pgx-staged.synthetic.txt", None, ROUTES["template"], "the shipped staged file")
    require_index(run, STAGED_LINES, "the shipped staged file")
    return True


README_TESTING_SENTENCE = ("`tests/test_release_s3.py` and `tests/test_release_s4.py` check the v0.7.0 report additions "
                           "and the release verification; `tests/test_pipeline.py` calls both.")


@gate("V070S4.readme_names_both_files")
def _readme_names_both():
    text = " ".join(s3.read_text("README.md").split())
    _require("the sentence stands once", text.count(README_TESTING_SENTENCE) == 1)
    after = text.split("`tests/test_report_html.py` checks the HTML report;")[1]
    _require("after the sentence on tests/test_report_html.py",
             after.startswith(" it is called by `tests/test_pipeline.py` too. " + README_TESTING_SENTENCE))
    pipeline = s3.read_text("tests/test_pipeline.py")
    for module in ("test_release_s3", "test_release_s4"):
        _require("the pipeline calls %s" % module, pipeline.count("\n    %s.run(check)\n" % module) == 1)
    return True


# =============================================================================
# V070RV: the move of the version to 0.7.0 (S4-I2, S4-I3).
# =============================================================================
# The stamped data files of the release panel move; these four keep their version and their bytes.
UNSTAMPED_SHA256 = {
    "data/panel.sample.json": "4dfa749fb7df944e661981207a429ade39e8b1337c0cc5fcca5784e0021519cc",
    "data/targets.carrier.json": "e9e7453a440ce51609b350b62a2f321c12374286355178edd3a52b47698c4f10",
    "data/targets.sample.json": "0f1ae6151508f8bafeb3c64986d5f59c4cd0704f4ee6a859d795fe97047a93ad",
    "data/targets.traits.json": "aabf84bfc412144214fc8f4f09eac8983a4ebaec0095c9cd2c9b16f6735fa6ce",
}


def require_unstamped_files():
    for rel, want in UNSTAMPED_SHA256.items():
        with open(os.path.join(ROOT, *rel.split("/")), "rb") as fh:
            data = fh.read()
        _require("%s keeps its bytes" % rel, hashlib.sha256(data).hexdigest() == want)
        _require("%s states 0.1.0" % rel, json.loads(data)["panel_version"] == "0.1.0")


@gate("V070RV.unstamped_files_unchanged")
def _unstamped_files():
    require_unstamped_files()
    return True


CURRENT = "0.7.0"
RELEASE_DATA_FILES = ("data/targets.release.json", "data/targets.release-evidence.json",
                      "data/targets.release-panel.json")
# The file pins of tests/test_release_panel.py moved with the version. Each old value is kept and is the file with its
# one panel_version line put back.
SHIPPED_BEFORE_070 = {
    "data/targets.release.json": "fbc4ba39b2573181c77b6d85fa21df0b4a07904a8ea86ab1f6f00fd6a4094339",
    "data/targets.release-evidence.json": "6ad44bd53c9cc14a2aa5ef38663133b24e5600a134fd220a4d9f4f41f234aec6",
    "data/targets.release-panel.json": "48c7871ba23aa6411e088437a0773115aaf69b63e188edb317365f56211b5da1",
}


@gate("V070RV.version_literals")
def _version_literals():
    """S4-I2: every current-version literal is 0.7.0; the four 0.1.0 files are unchanged; each moved file pin is the file
    with its panel_version line put back."""
    def text(rel):
        return s3.read_text(rel)

    for rel, literal in (("pyproject.toml", 'version = "%s"'), ("snp_insights/__init__.py", '__version__ = "%s"'),
                         ("stage2/annotate.py", 'PIPELINE_VERSION = "%s"')):
        _require("%s states %s" % (rel, CURRENT), text(rel).split("\n").count(literal % CURRENT) == 1)
    for literal in ("P, 'version = \"%s\"'", "I_, '__version__ = \"%s\"'"):
        _require("the mutation list names %s" % literal, text("scripts/loop_mutations.py").count(literal % CURRENT) == 1)
    line = '\n  "panel_version": "%s",\n'
    for rel in RELEASE_DATA_FILES:
        with open(os.path.join(ROOT, *rel.split("/")), "rb") as fh:
            data = fh.read()
        now, before = (line % CURRENT).encode(), (line % "0.6.0").encode()
        _require("%s states %s in one line" % (rel, CURRENT), data.count(now) == 1)
        _require("%s: the pin of the moved file" % rel,
                 hashlib.sha256(data).hexdigest() == rp.S3B10_SHIPPED_SHA256[rel] != SHIPPED_BEFORE_070[rel])
        _require("%s: with the line put back, the old pin" % rel,
                 hashlib.sha256(data.replace(now, before)).hexdigest() == SHIPPED_BEFORE_070[rel])
    require_unstamped_files()
    return True


class FixedClock(datetime.datetime):
    @classmethod
    def now(cls, tz=None):
        return cls(2026, 1, 1, tzinfo=tz)


def dumped(document):
    return (json.dumps(document, indent=2) + "\n").encode("utf-8")


def five_file_digest(left):
    """One digest of the five files of a run, with the pipeline version of v0.6.0 put back in its slots and the hash of
    the findings file, which follows the version, set aside. Every other byte is as written."""
    restore = importlib.import_module("test_report_content").restore_stamp_060
    findings = json.loads(left["findings.json"])
    _require("findings.json reads and writes back to the same bytes", left["findings.json"] == dumped(findings))
    stamp = findings["provenance"]["pipeline_version"]
    _require("the emitted pipeline stamp is current", stamp == CURRENT)
    restored = restore(findings)
    findings_hash = json.loads(left["report.ir.json"])["findings_hash"]
    _require("the report binds the findings file", findings_hash == hashlib.sha256(left["findings.json"]).hexdigest())
    slot = "Pipeline: %s, generated "
    slots = {name: (slot % stamp, slot % restored["provenance"]["pipeline_version"])
             for name in ("report.md", "report.html")}
    slots.update({name: (findings_hash, "0" * 64) for name in ("report.ir.json", "report.run.json")})
    files = {"findings.json": dumped(restored)}
    for name, (old, new) in slots.items():
        _require("%s holds its slot once" % name, left[name].count(old.encode()) == 1)
        files[name] = left[name].replace(old.encode(), new.encode())
    _require("all five", tuple(sorted(files)) == OUTPUTS)
    return hashlib.sha256(b"".join(name.encode() + b"\0" + files[name] + b"\0" for name in OUTPUTS)).hexdigest()


def digest_cases():
    """{name: raw file} of the runs whose five files are frozen, the medicine index included."""
    cases = {name: name for name in ("raw.pgx-staged.synthetic.txt", "raw.v050.release-named.synthetic.txt")}
    cases.update({"states, %s" % name: state_raw(name) for name in STATE_FILES})
    cases.update({"cautions, %s" % name: caution_raw(name) for name in CAUTION_CASES})
    return cases


def frozen_run(raw):
    with mock.patch.object(s3.annotate, "datetime", FixedClock), mock.patch.object(stage3, "datetime", FixedClock):
        status, err, _requests, left = run_command(raw, None, ["--template-only"])
    _require("the run ends with 0: %r %r" % (status, err[-600:]), status == 0)
    return left


# Frozen on the stamp 0.6.0, before the version moved.
FIVE_FILE_DIGESTS = {
    "raw.pgx-staged.synthetic.txt":
        "4f46b18299455aa03fcbd7a7d3fe51bf0a027097ca83ff2652ac6e92c2ee25e3",
    "raw.v050.release-named.synthetic.txt":
        "142f1d6dcc184ccce4c931d0e697286c5f728e48c147e55d91c2ff688a63ff8f",
    "states, reference":
        "8d92812470152f19cb55f4cb2df84706fedfe8834fbced7ede5d6b89852d0ccc",
    "states, no-effect":
        "23b9a55abc9bd560204b0a8c22a3419d0d7ab6084c56970775f0d1c4c4a806f5",
    "states, one copy":
        "4b75d38330ac4b5a8415188023d37d103e64e20386b2580596e8cc852007a498",
    "states, two copies":
        "0b651fe21f5e8c86a529f9f08d024d296e3782d49d02c35803aca017bd5482d6",
    "states, no call":
        "cee72207c68eba3521abe75fea761c460348dd897ee3ca912880ace79190f295",
    "states, absent":
        "70fdea7b6c8be59cade148bd96bdd3f3981d24f78c4749cfc41117522d888e63",
    "states, uninterpretable":
        "c2ebb128c8cbaa27315bf2f7cc139961b520c6652f5d0778330e5063608944ba",
    "cautions, both":
        "f0501a6bb506b02e2440e2f4dc0ddd860df18473d23a554671d54f5c7dabdf29",
    "cautions, confirm only":
        "4b75d38330ac4b5a8415188023d37d103e64e20386b2580596e8cc852007a498",
    "cautions, rare only":
        "f777f7259377f4e0145740a0586ffca631b49b25788e5d9a7a77bb1783086076",
    "cautions, neither":
        "8d92812470152f19cb55f4cb2df84706fedfe8834fbced7ede5d6b89852d0ccc",
}


@gate("V070RV.stamps_are_the_only_difference")
def _stamps_only():
    """S4-I3: apart from the version stamp no output byte differs from the tip before the move."""
    content = importlib.import_module("test_report_content")
    doc = {"provenance": {"pipeline_version": "0.7.0", "manifest_row_count": 3}, "findings": []}
    for stamp, want in (("0.7.0", "0.6.0"), ("0.6.0", "0.6.0"), ("0.5.1", "0.5.1"), ("0.0.0", "0.0.0"),
                        ("9.9.9", "9.9.9")):
        doc["provenance"]["pipeline_version"] = stamp
        before = copy.deepcopy(doc)
        got = content.restore_stamp_060(doc)
        _require("%s: the stamp and nothing else: %r" % (stamp, got["provenance"]),
                 got == dict(before, provenance=dict(before["provenance"], pipeline_version=want)) and doc == before)
    doc["provenance"]["pipeline_version"] = "0.7.0"
    _require("both steps in turn",
             content.restore_stamp(doc)["provenance"] == {"pipeline_version": "0.5.1", "manifest_row_count": 3})

    cases = digest_cases()
    got = {name: five_file_digest(frozen_run(raw)) for name, raw in cases.items()}
    _require("the five files of each run: %r" % {k: v for k, v in got.items() if FIVE_FILE_DIGESTS.get(k) != v},
             got == FIVE_FILE_DIGESTS)
    with mock.patch.object(s3.annotate, "PIPELINE_VERSION", "0.6.0"):
        stale = frozen_run(cases["raw.pgx-staged.synthetic.txt"])
    try:
        five_file_digest(stale)
    except AssertionError:
        pass
    else:
        raise AssertionError("the frozen comparison accepted the previous stamp")
    left = frozen_run(cases["raw.pgx-staged.synthetic.txt"])
    _require("the index is in the frozen report", b"Medicines named by gene results" in left["report.md"])
    for name, old, new in (("report.md", b"mercaptopurine: named", b"mercaptopurine: listed"),
                           ("report.html", b"Pharmacogenomics.", b"Pharmacogenomics!"),
                           ("report.run.json", b'"attempts_used": 0', b'"attempts_used": 1')):
        changed = dict(left, **{name: left[name].replace(old, new, 1)})
        _require("a second changed byte in %s is refused" % name,
                 changed[name] != left[name] and five_file_digest(changed) != got["raw.pgx-staged.synthetic.txt"])
    return True


# =============================================================================
# V070RV: the two accepted limits of the release (AL-100, AL-101) as the code behaves.
# =============================================================================
def with_findings_file(doc, fn):
    """fn(path of a findings file of `doc`, its folder)."""
    with s3.folder("v070s4-limit-") as directory:
        path = os.path.join(directory, "findings.json")
        with open(path, "wb") as fh:
            fh.write(dumped(doc))
        return fn(path, directory)


def raises_type_error(fn):
    try:
        fn()
    except TypeError:
        return True
    return False


def null_summary_list(report):
    changed = copy.deepcopy(report)
    s3.section_of(changed, "s_summary")["caveat_ids"] = None
    return changed


@gate("V070RV.limit_al100_null_caveat_list")
def _al100():
    """AL-100: a section whose caveat list is null raises TypeError at section validation, in a stored report and in a
    full-mode reply that is not discarded; `narrate` then writes no report file."""
    import validate_report
    run = written("raw.release.synthetic.txt")

    def stored(path, _directory):
        _require("the stored report is valid", validate_report.check(path, run.report, findings=run.findings)[0] == [])
        return raises_type_error(lambda: validate_report.check(path, null_summary_list(run.report),
                                                               findings=run.findings))

    _require("a stored report raises", with_findings_file(run.findings, stored))

    reply = rp.v070s3_as_route(rp.v070s3_template(run.findings), "full")
    reply["sections"] = [s for s in reply["sections"] if s["section_id"] != s3.INDEX_ID]
    for section in reply["sections"]:
        section["caveat_ids"] = [c for c in section["caveat_ids"] if c != "frequency_scope"]

    def narrated(path, directory):
        answer = json.dumps(dict(null_summary_list(reply), findings_hash=stage3.sha256_file(path)))
        _require("the reply is not discarded", not stage3.reserved_reply(answer))
        with mock.patch.object(stage3.llm, "chat", lambda messages=None, **_kwargs: answer):
            raised = raises_type_error(lambda: s3.quiet(stage3.main, [
                path, "--mode", "full", "-o", os.path.join(directory, "report.md")]))
        _require("no report file is written: %r" % os.listdir(directory), os.listdir(directory) == ["findings.json"])
        return raised

    _require("a full-mode reply raises", with_findings_file(run.findings, narrated))
    return True


# a caveat whose repetition the checks refuse
ONCE_ONLY = ("array_confirm", "ancestry_frequency", "vkorc1_scope", "frequency_scope")


def repeated_caveats(doc, report):
    """Each id of each section, once more. Returns the (id, accepted) pairs that were seen."""
    from caveats import CAVEAT_REGISTRY
    markdown = stage3.render(doc, report)
    seen = set()
    for section in report["sections"]:
        sid = section["section_id"]
        for caveat_id in section["caveat_ids"]:
            if caveat_id not in ONCE_ONLY + ("array_limits", "rare_ppv"):
                continue
            changed = rp.v070s3_set_list(report, sid, add=(caveat_id,))
            errors = rp.v070s3_check(doc, changed, "template")
            whole = sid in ("s_detected_first", s3.INDEX_ID)
            accepted = caveat_id not in ONCE_ONLY and not whole
            _require("%s in %s: accepted %s: %r" % (caveat_id, sid, accepted, errors), (errors == []) == accepted)
            if accepted:
                text = CAVEAT_REGISTRY[caveat_id]
                _require("%s in %s: printed once more" % (caveat_id, sid),
                         stage3.render(doc, changed).count(text) == markdown.count(text) + 1)
            seen.add((caveat_id, "whole" if whole else "section"))
    return seen


@gate("V070RV.limit_al101_repeated_caveats")
def _al101():
    """AL-101: a repeated array_limits, or a repeated rare_ppv that the section supports, passes and prints once per
    occurrence; the four ids of ONCE_ONLY are refused, and so is any repeat in the two lists compared as a whole."""
    run = written(caution_raw("both"))
    seen = repeated_caveats(run.findings, run.report)
    doc = s3.placed_document()
    seen |= repeated_caveats(doc, rp.v070s3_template(doc))
    want = {(c, "section") for c in ONCE_ONLY + ("array_limits", "rare_ppv")}
    want |= {("array_limits", "whole"), ("rare_ppv", "whole"), ("array_confirm", "whole")}
    _require("every case was seen: missing %r" % sorted(want - seen), want <= seen)
    return True


def main():
    import runtmp
    runtmp.activate(tool="test_release_s4")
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


if __name__ == "__main__":
    sys.exit(main())
