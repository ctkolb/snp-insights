#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 ctkolb
"""Release documentation gates (R4B.*): README, AGENTS.md current state, the
accepted-limits register and the release status section.

Run standalone:  python -B tests/test_docs_release.py
Or as part of:   python tests/test_pipeline.py

Every gate is isolated (attempt()): a missing file, a missing phrase or any
exception fails only that one check, never the whole run. All inputs are the
tracked documents or the repository's synthetic fixtures; no real data is read.
The README commands are run through the real CLI against a synthetic raw file
with a temporary output directory outside the checkout.
"""
import contextlib
import hashlib
import io
import json
import importlib
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unicodedata
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _d in ("", "scripts"):
    _p = os.path.join(ROOT, _d)
    if _p not in sys.path:
        sys.path.insert(0, _p)

README = os.path.join(ROOT, "README.md")
AGENTS = os.path.join(ROOT, "AGENTS.md")
DOCS = os.path.join(ROOT, "docs")
LIMITS = os.path.join(DOCS, "accepted-limits.md")
RELEASE_DOC = os.path.join(DOCS, "release-v0.1.0.md")
CHECKPOINT = os.path.join(DOCS, "owner-checkpoint.md")
CURATION = os.path.join(DOCS, "panel-curation.md")
RAW_FIXTURE = os.path.join(ROOT, "fixtures", "raw.release.synthetic.txt")
GETTING_STARTED = os.path.join(DOCS, "getting-started.md")
REFERENCE_DATA = os.path.join(DOCS, "reference-data.md")
NEW_DOCS = (GETTING_STARTED, REFERENCE_DATA)
SOURCES_DIR = os.path.join(ROOT, "fixtures", "sources")
FETCH_TOOL = os.path.join(ROOT, "tools", "fetch_reference.py")
SAMPLE_PANEL = os.path.join(ROOT, "data", "panel.sample.json")
RELEASE_FIXTURES = (RAW_FIXTURE,
                    os.path.join(ROOT, "fixtures", "raw.release.synthetic.states.txt"))

# Pins computed on the base commit dbae23a (before ticket 4B).
LIMITS_BASE_BYTES = 6165
LIMITS_BASE_SHA256 = "a47fa1482c2758e842b8993179ef2c4a4695f4c41a30c831f3d67c51eae64565"
RELEASE_DOC_BASE_BYTES = 7325
RELEASE_DOC_BASE_SHA256 = "210f3984ed64f33a3946714bd794528aa0fc320da8fd38c1ca9774ecaddba1ad"

# sha256 of the existing register rows (one line each), AL-001..AL-013.
OLD_ROW_SHA256 = {
    "AL-001": "c3af101fddbdba246311a7e029a21aa2569a0aad6ffcabac47a18fa2876fb173",
    "AL-002": "65473dd36d289573542574b4db6fae18498e2c9d8565fea0919e8a883130cf97",
    "AL-003": "80933238d3da81af2b4fa59a6309e6c63dcf320030b5d44f33cb52de7750ddcb",
    "AL-004": "81bc3f4527db329cb1c0ff1443edf13dca3b9171e93d22cbe97e212ead517192",
    "AL-005": "f5d040fb4a28efede527455f6728063cdcac627359ec425d90012d5ec9e30854",
    "AL-006": "dff3f088b0e82533b55a4e98248d230660a35800b0d40a8c1c1d98beb11d2caf",
    "AL-007": "c6dfa7f58765e6ce2bdd28f3ff75377625fc5264463adb1bb11f3bd20378f1d7",
    "AL-008": "7b894fc3748d058592d7d6f250198f704184e64e24593121c61f5a377a683467",
    "AL-009": "7622775efa82886e85b4d78c9fc9f3f6a09bcfa0b6a08187de89f4b41c35e642",
    "AL-010": "7d1a90230d0f454faf6ac6d65abae5bc7d20278a8a7c106ad8cf42aaea68ec05",
    "AL-011": "2569552c81b322535bc05d33eb522b0c68190674f780479d1f726398018b31e8",
    "AL-012": "a0286df046ceda4dd3bdeadb9cb2f751b6c2343916872a8dbb85b4a820e480e1",
    "AL-013": "1e1b5fbd07cae9a0754309a090285193579e6c5c400d9021f0b9d5c361ec2266",
}

# sha256 of the owner-approved rows (decision D-4B-1), AL-014..AL-027.
NEW_ROW_SHA256 = {
    "AL-014": "58494aa6f39fc73651d214a1cd30d9a22dd755244bc62d83cea182010ed4f628",
    "AL-015": "faa6644ecd7960f7c307570ea74b65c782cca400ae7d849eb774e807db3b9294",
    "AL-016": "b61849adc8cd76d6c3c0755c53016b2eeeeef2eb0d2a47b12d0b2bca92ebe455",
    "AL-017": "41e76e26ffd58a6025f50903f8dc0e748a19f556fdbf8db65823e764a7ff87a8",
    "AL-018": "1619d3314e06b7ca66dd24e8b06d650994514a709a73dabfa27faf517ba46093",
    "AL-019": "4dacc2df91a9b61da79c9e5044e56dad8b16150bc7ca23af0044e5dcf4a99cac",
    "AL-020": "e36da288cdd85311c3ed1506c40e392c6bbbad571cd2e91a7a07c29fbf8a7467",
    "AL-021": "453c6cc9712c84e3aea62cada8e88ef2d2cfdd39fa8fb8986eb6b246b391c622",
    "AL-022": "eb083de2fbfa0d02228a9424cc5b4c59ca1e4916a09d621fed307433a8551f1f",
    "AL-023": "919ea45445f2e91e4b837d5dfa74849cfbec3489272feeefb0f5c30e124cf3ba",
    "AL-024": "64c09736c4ea2431e657e9506551b19160f8ff87aeb48cea281631a9cf87c8b7",
    "AL-025": "63b405b26ef6b3c9e42dec8e6f7d81a6040702dab2c43c21f8b96ea92cbf9b7f",
    "AL-026": "3f55e65d2674b9c623951d66e151c567e10f123dcd46d079b0d616f50b915572",
    "AL-027": "febfaee03490fa6dcdcf28a9771bf4805110a29b287af7a40cd51bac3305e20f",
}

# pin move r255 item 7: the heading states the merged, unreleased v0.5.0 (was: v0.5.0 planned)
# pin move r266 item 7: the heading and the paragraph state the release candidate with panel_version and the package at 0.5.0
# pin move r292 item 3: the heading and the paragraph state v0.5.1 as the release candidate and v0.5.0 as shipped (panel_version and the package at 0.5.1)
# pin move post-v0.5.1 (owner request, 2026-12-22): the owner tagged v0.5.1, so the heading and the paragraph state v0.5.1 as shipped
# pin move v0.6.0 plan (owner approval, 2026-12-22): the heading and the last sentence name the planned v0.6.0
# pin move v0.6.0 S5 (owner decision G4): v0.6.0 is a release candidate until the owner tags it
# pin move v0.6.0 S5c (owner decision G18): the nine earlier entries gained content fields; their markers and calls did not change
# pin move post-v0.6.0 (2026-12-28): the owner tagged v0.6.0, so the heading, the paragraph, roadmap item 2 and the README
# Status state it as shipped
# pin move v0.7.0 S4 (release verification, owner decision of 2027-01-01): v0.7.0 is a release candidate until the owner
# tags it, and v0.6.0 stays shipped
# pin move post-v0.7.0 (2027-01-01): the owner tagged v0.7.0, so the heading, the paragraph, roadmap item 2 and the README
# Status state it as shipped
AGENTS_STATE_HEADING = "## Current state (v0.7.0 shipped)"
AGENTS_STATE_PARAGRAPH = """v0.5.1 shipped (tagged v0.5.1). It is a patch release that changes only the
sex-inference rule (issue 23) and small follow-ups, with no new result kind and no
new panel entry. v0.5.0 shipped earlier (tagged v0.5.0). It added two
discussion-prompt entries and twelve pharmacogenomics entries (seven genes) to the
nine entries of v0.3.0 and v0.4.0, whose markers and calls are unchanged: the shipped
panel is a curated twenty-seven-entry panel (eleven health entries, two trait entries).
Three of the carrier entries were added in v0.7.0.
v0.4.0 added the disease-association contract (docs/disease-associations.md) and its
checkers; no disease association met the contract, and the reasons are recorded in
docs/panel-curation.md. v0.6.0 shipped (tagged v0.6.0): for a
release-format document the template report gains a list of detected results as its
first section and moves its citation tags to reference lists; where a finding has the
approved field, it adds an explanation and, for a detected result only, a sentence on
trait direction or frequency; `run` also writes an HTML copy of the report; there is
no new panel entry and no new result kind. v0.7.0 shipped (tagged v0.7.0): it adds
those three carrier entries and an index of the medicine names
that gene results print, with no new result kind. panel_version is 0.7.0, and for a
release-format document the template report keeps the titles, ids and order of the
v0.5.1 sections, all after that new first section, the owner-checkpoint procedure
(docs/owner-checkpoint.md) and the accepted-limits register
(docs/accepted-limits.md) stand. The package version is 0.7.0. Each release's
real-file run is the owner's local checkpoint, and the merge, the tag and the
publication of a release are the owner's: see docs/roadmap.md."""
AGENTS_CURRENT_STATE = AGENTS_STATE_HEADING + "\n\n" + AGENTS_STATE_PARAGRAPH + """

The real-data checkpoint is owner-only, in a separate local environment. Keep
real DNA, findings, reports, private logs, and hashes outside all agent-accessible
repository, mailbox, export, and scratch trees. The owner may confirm local
completion without sharing results. Use synthetic fixtures in coding/review
sessions; reproduce failures synthetically before sharing them. Fetch public
references only from curated public targets, never personal coverage or genotypes.
Do not request private outputs for analysis."""

AGENTS_ROADMAP_ITEM6 = (
    "6. **Full-dump ETL paths \u2014 moved to Later.** The small-set/API paths are "
    "validated; exercise the real full files (dbSNP VCF, gnomAD VCF, "
    "RsMergeArch) at least once. See docs/roadmap.md \"Later\" (with issue #8)."
)
AGENTS_ROADMAP_ITEMS = (
    AGENTS_ROADMAP_ITEM6,
    "2. **Curate a usable panel \u2014 DONE for v0.3.0; merged panel in v0.5.0 (tagged v0.5.0), unchanged in v0.5.1 (tagged v0.5.1); v0.6.0 (tagged v0.6.0) keeps the same markers and call rules and adds content fields; v0.7.0 (tagged v0.7.0) adds three carrier entries** "
    "(eleven health entries, two trait entries; see docs/panel-curation.md).",  # pin move v0.7.0 S3: the merge
    "9. **Docs polish \u2014 DONE for v0.1.0** (README release section, owner "
    "checkpoint, accepted limits).",
)

RELEASE_STATUS = """## Release status (recorded 2026-11-12)

Stages 1 to 4 of this plan are implemented on the release branch and independently
reviewed: the curation method and record (docs/panel-curation.md), the findings
contract extension (schema 1.2.0), the built release panel, the owner-checkpoint
procedure (docs/owner-checkpoint.md), and the readable template report. The accepted
limits are in docs/accepted-limits.md. Not yet done and owner-only: the private
real-data checkpoint, repository branch protection, hosted checks on the release
pull request, and the release tag; the existing v0.1.0 tag is preserved and not
replaced until the owner decides its disposition."""

RELEASE_AMENDMENT = (
    "Amendment (recorded 2026-11-12): the Definition of done asks for a small "
    "mixed panel. The v0.1.0 panel is health-only: no trait entry met the "
    "evidence bar, and counts are goals, not quotas (docs/accepted-limits.md "
    "AL-014). The release is complete with a health-only panel once the "
    "owner-only steps are done."
)

# Owner-approved closure rows (record: closure docs fixes after CODE-CLOSE r78).
CLOSURE_ROWS = {
    "AL-028": (
        "| AL-028 | REL | Tracked repository metadata contains the owner's "
        "identity: .github/CODEOWNERS (account handle) and .mailmap (name and "
        "address mapping, display only). Both predate this release. | LOW | "
        "CODEOWNERS needs the handle to work; .mailmap changes display only "
        "and cannot be removed from public history by editing it. | "
        "2026-11-12 | The owner wants anonymous history or a team owner in "
        "CODEOWNERS. |"
    ),
    "AL-029": (
        "| AL-029 | REL | No reserve entries exist for v0.1.0, so a "
        "coverage-poor outcome from the owner's private run has no reserve "
        "swap; the reserve rules in the curation method apply to later "
        "panels. | MEDIUM | No candidate met every criterion for a reserve. | "
        "2026-11-12 | The owner reports coverage-poor. |"
    ),
    "AL-030": (
        "| AL-030 | REL | The standing notice shown on model-written reports "
        "says \"external language model\" even when the model is local. "
        "Template-only reports carry a separate, accurate notice. | LOW | "
        "Conservative wording; model narration is outside the verified v0.1.0 "
        "scope (AL-016). | 2026-11-12 | Someone enables a local model and "
        "reads the notice as a statement about where the model runs. |"
    ),
}

CURATION_LIMITATIONS_SENTENCE = (
    "Whether the panel is adequate is the owner's aggregate coverage judgment "
    "(counts only). No reserves exist for v0.1.0, so a coverage-poor outcome "
    "has no reserve swap."
)
CURATION_LIMITATIONS_NEXT = "The pair rule trusts the captured placements and the"
CURATION_OLD_PHRASE = "with the reserves as the remedy"
CURATION_RESERVES_PARAGRAPH = (
    "For v0.1.0 no candidate remained that met every criterion for a reserve, "
    "so the record holds no reserve rows; the reserve rules above apply to "
    "later panels."
)

# The package, console script and pipeline version of this release (ticket B).
EXPECTED_VERSION = "0.7.0"  # pin move r292 item 2 (0.5.1), v0.6.0 S5 (0.6.0), v0.7.0 S4 (0.7.0)

README_STATUS = (  # pin move v0.6.0 S5 (owner decision G4), post-v0.6.0 (shipped), v0.7.0 S4 (candidate), post-v0.7.0
    "Version 0.7.0 shipped (tag v0.7.0): panel version "
    "0.7.0 and package version 0.7.0. It adds three carrier entries (PAH, GATM, "
    "RPE65), for 27 entries in all, and an index of the medicine names that gene "
    "results print. A detected copy of one of the three carries a caution that array "
    "calls can be inaccurate. A shortened list of medicines now ends \"and other "
    "medicines linked to this gene\". There is no new result kind and no change to "
    "how a call is made for an earlier entry. v0.6.0 shipped earlier (tag v0.6.0): "
    "for a release-format document it makes the template report say more about each "
    "finding and easier to read (a list of detected results first, reference lists, "
    "and, where an entry has the approved field, a short explanation and, for a "
    "detected result only, trait direction or frequency context), and `run` writes "
    "an HTML copy of the report. v0.5.1 shipped earlier (tag v0.5.1) "
    "and changed only the sex-inference rule (issue 23) and small follow-ups. "
    "v0.5.0 shipped earlier (tag v0.5.0) and added two discussion-prompt "
    "entries and twelve pharmacogenomics entries (seven genes) to the nine "
    "entries of v0.4.0, which added the disease-association contract "
    "(docs/disease-associations.md) and its checkers; no disease association met "
    "the contract, so the report template renders no disease section. The "
    "pipeline runs end to end on synthetic fixtures: "
    "parse, annotate, a curated twenty-seven-entry release panel, and a "  # pin move v0.7.0 S3: the merge
    "deterministic template report. Each release's real-file run is the owner's "
    "local checkpoint (docs/owner-checkpoint.md). Model narration (skeleton and "
    "full modes) and the online path exist but are not part of the verified "
    "scope. Known gaps and accepted limits are listed in docs/accepted-limits.md "
    "and DESIGN.md."
)

REQUIREMENTS_PHRASE = ("Python 3.12 or 3.14 (the CI matrix); other 3.12+ "
                       "versions are expected to work.")

# (README key phrase, document, phrase that document must carry)
LIMITATION_KEYS = (
    ("about 0.02% of the genome", CHECKPOINT, "about 0.02% of the genome"),
    ("array presence of each marker is not verified", CURATION,
     "array presence not verified"),
    ("eleven health entries and two trait entries", CHECKPOINT,  # pin move v0.7.0 S3: the merge
     "eleven health entries"),
    ("the panel is small and public", None, None),
    ("only template-only narration is verified", LIMITS,
     "Only template-only narration is verified"),
    ("confirmation by a clinical-grade test", CHECKPOINT,
     "confirmed by a clinical-grade test"),
    ("with no build statement is annotated against grch37 and the report says so",
     os.path.join(ROOT, "tools", "render_report.py"),
     "not stated in the file; assumed to match the panel"),
    ("x-linked and mitochondrial markers are excluded", CURATION,
     "autosomal only"),
    ("not independently verified", LIMITS, "not independently verifiable"),
)


class _Gate(AssertionError):
    pass


def _require(label, cond):
    if not cond:
        raise _Gate(label)


def _read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def _flat(text):
    """Whitespace-normalized text, so wrapped prose matches a phrase."""
    return " ".join(text.split())


def _headings(text):
    """(line index, line) of every level-2 heading outside fenced blocks."""
    found, inside = [], False
    for i, line in enumerate(text.split("\n")):
        if line.strip().startswith("```"):
            inside = not inside
        elif not inside and line.startswith("## "):
            found.append((i, line))
    return found


def _section(text, heading):
    """Body of the level-2 section whose heading starts with `heading`."""
    lines = text.split("\n")
    marks = _headings(text)
    for n, (i, line) in enumerate(marks):
        if line[3:].startswith(heading):
            end = marks[n + 1][0] if n + 1 < len(marks) else len(lines)
            return "\n".join(lines[i + 1:end])
    _require("section %r not found" % heading, False)


def _sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _rows(text, ids):
    found = {}
    for line in text.split("\n"):
        m = re.match(r"\| (AL-\d{3}) \|", line)
        if m and m.group(1) in ids:
            found[m.group(1)] = line
    return found


def _cli(argv):
    """Run the real CLI in-process; returns (exit code, stdout, stderr)."""
    import snp_insights.cli as cli
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = cli.main(argv)
        except SystemExit as exc:
            code = exc.code if isinstance(exc.code, int) else 1
    return code, out.getvalue(), err.getvalue()


def _release_section():
    return _section(_read(README), "Release panel and your own file")


def _release_commands():
    """The `python -m snp_insights ...` lines of the README release section."""
    cmds = []
    for line in _release_section().split("\n"):
        s = line.strip()
        if s.startswith("python -m snp_insights "):
            cmds.append(shlex.split(s))
    return cmds


# ---------------------------------------------------------------- README gates

def _readme_release_panel_workflow():
    text = _read(README)
    flat = _flat(text)
    names = _h2(text)
    quick = names.index("Quickstart")
    rel = [i for i, n in enumerate(names)
           if n.startswith("Release panel and your own file")]
    _require("release section exists once", len(rel) == 1)
    _require("release section follows Quickstart", rel[0] > quick)
    _require("requirements phrase", REQUIREMENTS_PHRASE in flat)
    sec = _flat(_release_section())
    for phrase in ("eleven health-related entries", "two trait entries",  # pin move v0.7.0 S3: the merge
                   "built reproducibly from public references",
                   "docs/panel-curation.md",
                   "data/targets.release-evidence.json",
                   "data/targets.release-panel.json",
                   "docs/owner-checkpoint.md",
                   "check-raw", "--no-hash", "--template-only", "--out-dir"):
        _require("release section lacks " + phrase, phrase in sec)
    low = sec.lower()
    for phrase in ("what was examined", "how many findings were examined and measured",
                   "what each call state means",
                   "not measured means no information, not absence",
                   "evidence tiers", "limitations",
                   "never gives a diagnosis or a personal risk estimate"):
        _require("what-the-report-says lacks " + phrase, phrase in low)
    return True


def _readme_private_output_rule():
    sec = _flat(_release_section())
    for phrase in ("outside the repository", "shared or synced folder",
                   "any directory an agent tool can read",
                   "warns when `--out-dir` is inside the checkout",
                   "cannot see other locations"):
        _require("private-output rule lacks " + phrase, phrase in sec)
    _require("no online flag in the release section",
             "--accept-privacy-risk" not in sec and "--endpoint" not in sec)
    return True


def _readme_template_only_command():
    cmds = _release_commands()
    _require("exactly two commands", len(cmds) == 2)
    subs = [c[3] for c in cmds]
    _require("check-raw then run", subs == ["check-raw", "run"])
    cwd = os.getcwd()
    with tempfile.TemporaryDirectory() as priv:
        _require("temp dir outside checkout",
                 not os.path.realpath(priv).startswith(os.path.realpath(ROOT) + os.sep))
        out_dir = os.path.join(priv, "out")
        results = []
        try:
            os.chdir(ROOT)
            for cmd in cmds:
                argv = []
                for tok in cmd[3:]:
                    if tok == "$PRIV/raw.txt":
                        tok = RAW_FIXTURE
                    elif tok.startswith("$PRIV/"):
                        tok = os.path.join(priv, tok[len("$PRIV/"):])
                    argv.append(tok)
                _require("unresolved placeholder in %r" % (cmd,),
                         not any("$" in a or "<" in a for a in argv))
                code, out, err = _cli(argv)
                results.append((argv, code, out, err))
        finally:
            os.chdir(cwd)
        argv0, code0, out0, _ = results[0]
        _require("check-raw exits 0", code0 == 0)
        _require("check-raw names the release panel",
                 "data/targets.release-panel.json" in cmds[0]
                 and "--no-hash" in cmds[0])
        _require("check-raw reports panel findings",
                 "Panel findings" in out0)
        argv1, code1, _, err1 = results[1]
        _require("run exits 0", code1 == 0)
        _require("run uses template-only", "--template-only" in cmds[1])
        _require("no inside-checkout warning", "WARNING" not in err1)
        for name in ("findings.json", "report.md", "report.ir.json",
                     "report.run.json"):
            _require("run wrote " + name,
                     os.path.isfile(os.path.join(out_dir, name)))
    return True


def _readme_limitations_list():
    sec = _flat(_section(_read(README), "Known limitations (v0.7.0)")).lower()
    for phrase, doc, doc_phrase in LIMITATION_KEYS:
        _require("README limitation lacks " + phrase, phrase in sec)
        if doc is not None:
            _require("%s lacks %r" % (os.path.basename(doc), doc_phrase),
                     doc_phrase in _flat(_read(doc)))
    items = [l for l in _section(_read(README), "Known limitations (v0.7.0)")
             .split("\n") if l.startswith("- ")]
    _require("one list item per limitation", len(items) >= len(LIMITATION_KEYS))
    return True


def _generic_text_problems(path):
    """Reasons a tracked document is not generic text (empty when clean)."""
    return _generic_problems_in(_read(path), os.path.basename(path))


def _generic_problems_in(text, name):
    """Reasons a text is not generic (r228-M: the same check applies to one appended record, not only to a whole file)."""
    import guard
    emails = re.compile(r"[\w.+-]+@([\w-]+\.)+[\w-]+")
    british = re.compile(r"\b(colour|behaviour|favour|organis(?:e|ed|ing|ation)"
                         r"|analyse[sd]?|centre|licence|catalogue|grey)\b", re.I)
    problems = []
    for label, rx in guard.SECRET_PATTERNS:
        if rx.search(text):
            problems.append("%s: guard pattern %s" % (name, label))
    for m in emails.finditer(text):
        if not m.group(0).endswith("@example.com"):
            problems.append("%s: contact address %s" % (name, m.group(0)))
    if re.search(r"~[A-Za-z0-9_-]+/", text):
        problems.append("%s: tilde-home path" % name)
    hit = british.search(text)
    if hit:
        problems.append("%s: British spelling %s" % (name, hit))
    return problems


def _readme_no_real_paths_or_names():
    for path in (README, AGENTS, LIMITS, RELEASE_DOC, CHECKPOINT):
        problems = _generic_text_problems(path)
        _require("; ".join(problems), not problems)
    return True


def _version_consistent():
    with open(os.path.join(ROOT, "pyproject.toml"), "rb") as fh:
        meta = tomllib.load(fh)
    _require("pyproject version", meta["project"]["version"] == EXPECTED_VERSION)
    import snp_insights
    _require("package version", snp_insights.__version__ == EXPECTED_VERSION)
    import json
    import snp_insights.cli as cli
    _require("pipeline version",
             cli._tool_module("annotate").PIPELINE_VERSION == EXPECTED_VERSION)
    # The version the annotator actually writes into findings.json, not only
    # the constant: run the real CLI on the synthetic fixture and release panel.
    with tempfile.TemporaryDirectory() as tmp:
        findings = os.path.join(tmp, "findings.json")
        panel = os.path.join(ROOT, "data", "targets.release-panel.json")
        code, _, _ = _cli(["annotate", RAW_FIXTURE, panel, "-o", findings])
        _require("synthetic annotation exits 0", code == 0)
        provenance = json.loads(_read(findings))["provenance"]
        _require("generated pipeline version",
                 provenance["pipeline_version"] == EXPECTED_VERSION)
    flat = _flat(_read(README))
    _require("README version output", "snp-insights %s" % EXPECTED_VERSION in flat)
    _require("getting-started version output",
             "snp-insights %s" % EXPECTED_VERSION in _flat(_read(GETTING_STARTED)))
    _require("README package-version status",
             "panel version 0.7.0 and package version %s" % EXPECTED_VERSION
             in flat)
    _require("README no longer calls itself a release candidate",
             "Release candidate" not in flat)
    return True


def _runtime_dependencies_empty():
    with open(os.path.join(ROOT, "pyproject.toml"), "rb") as fh:
        meta = tomllib.load(fh)["project"]
    _require("dependencies empty", meta["dependencies"] == [])
    _require("only the schema extra",
             list(meta["optional-dependencies"]) == ["schema"]
             and meta["optional-dependencies"]["schema"] == ["jsonschema"])
    return True


def _readme_status_exact():
    status = _flat(_section(_read(README), "Status"))
    _require("status paragraph is exact", status == README_STATUS)
    return True


def _readme_testing_section_complete():
    sec = _section(_read(README), "Testing")
    listed = set(re.findall(r"`(tests/test_[a-z_]+\.py)`", sec))
    actual = sorted("tests/" + n for n in os.listdir(os.path.join(ROOT, "tests"))
                    if re.fullmatch(r"test_[a-z_]+\.py", n))
    _require("every test file is named", sorted(listed) == actual)
    flat = _flat(sec)
    _require("schema extra noted", "jsonschema" in flat)
    _require("standalone files noted",
             "test_release_panel.py" in flat.split("standalone")[-1]
             and "test_report_readability.py" in flat.split("standalone")[-1])
    return True


def _readme_testing_entry_points():
    """r278 (issue 24): the README Testing section states, per test file, which entry point runs it, and the statement
    matches the repository: the pipeline suite calls every other test file except the result-block suite, and the CI
    workflow runs the pipeline suite and the privacy guard and no other test file."""
    sec = _flat(_section(_read(README), "Testing"))
    for phrase in (
        "`tests/test_suggest_targets.py` (the candidate finder, on synthetic ClinVar-format files) is called by "
        "`tests/test_pipeline.py` too. " + V050S1_README_SENTENCE + " It is also called by `tests/test_pipeline.py`.",
        "`tests/test_tmp_hygiene.py`: temporary-directory hygiene (owned run root, leak audit, interruption, "
        "list-only sweep); also called by `tests/test_pipeline.py`.",
        "`tests/test_result_block.py` checks the build-loop result-block validator. It is the one test file that "
        "`tests/test_pipeline.py` does not call, so run it by hand with `python -B tests/test_result_block.py`. "
        "The CI workflow runs `tests/test_pipeline.py` and the privacy guard (`python scripts/guard.py --full`), "
        "so CI does not run `tests/test_result_block.py`.",
    ):
        _require("README Testing lacks %r" % phrase[:60], phrase in sec)
    _require("the old sentence is gone", "runs separately" not in sec and "run separately" not in sec)
    pipeline = _read(os.path.join(ROOT, "tests", "test_pipeline.py"))
    others = sorted(n[:-3] for n in os.listdir(os.path.join(ROOT, "tests"))
                    if re.fullmatch(r"test_[a-z_]+\.py", n) and n not in ("test_pipeline.py", "test_result_block.py"))
    for mod in others:
        _require("the pipeline suite imports %s" % mod, re.search(r"^import %s\b" % mod, pipeline, re.M) is not None)
        _require("the pipeline suite runs %s" % mod, "%s.run(check)" % mod in pipeline)
    _require("the pipeline suite does not import the result-block suite", "test_result_block" not in pipeline)
    ci = _read(os.path.join(ROOT, ".github", "workflows", "ci.yml"))
    _require("CI runs the pipeline suite", "run: python tests/test_pipeline.py" in ci)
    _require("CI runs the privacy guard", "scripts/guard.py" in ci and '"--full"' in ci)
    _require("CI names no other test file", sorted(set(re.findall(r"tests/test_[a-z_]+\.py", ci)))
             == ["tests/test_pipeline.py"])
    return True


# ------------------------------------------------------------ AGENTS.md gates

def _agents_md_current_state():
    text = _read(AGENTS)
    _require("no NEXT STEP heading",
             not re.search(r"^## NEXT STEP", text, re.M))
    _require("old review paragraph gone",
             "Complete independent review of the initial CI/support stage"
             not in text)
    _require("Current state heading present",
             re.search(r"^%s$" % re.escape(AGENTS_STATE_HEADING), text, re.M))  # pin move post-v0.6.0, v0.7.0 S4
    _require("old Current state heading gone",  # pin move post-v0.7.0: no heading or sentence awaits a tag
             "(v0.4.0 release run)" not in text and "awaiting the owner's tag" not in text)
    _require("current state block is exact", AGENTS_CURRENT_STATE in text)
    _require("current state block has no continuation",
             text.split(AGENTS_CURRENT_STATE)[1].startswith("\n\n## Roadmap to beta"))
    _require("current state precedes the roadmap",
             text.index("## Current state") < text.index("## Roadmap to beta"))
    roadmap = _section(text, "Roadmap to beta")
    for item in AGENTS_ROADMAP_ITEMS:
        _require("roadmap item missing: " + item[:30], _flat(item) in _flat(roadmap))
    _require("item 1 kept", "1. **Real-data validation** (after reviewed CI/local "
             "integration and release" in roadmap)
    _require("item 8 kept", "8. **Tests & CI \u2014 PRESENT.**" in roadmap)
    _require("item 6 has no old title", "**Full-dump ETL paths.**" not in roadmap)
    _require("item 6 has no continuation",
             _flat(AGENTS_ROADMAP_ITEM6) + " 7. **Stage 3 model choice.**" in _flat(roadmap))
    _require("old item 2 gone", "**Curate a usable panel.**" not in roadmap)
    _require("old item 9 gone", "**Docs polish.**" not in roadmap)
    return True


# ------------------------------------------------------------ register gates

def _accepted_limits_rows_append_only():
    raw = open(LIMITS, "rb").read()
    base = raw[:LIMITS_BASE_BYTES]
    _require("existing bytes unchanged (prefix)",
             hashlib.sha256(base).hexdigest() == LIMITS_BASE_SHA256)
    text = raw.decode("utf-8")
    old = _rows(text, set(OLD_ROW_SHA256))
    _require("AL-001..AL-013 all present", sorted(old) == sorted(OLD_ROW_SHA256))
    for rid, digest in OLD_ROW_SHA256.items():
        _require("%s changed" % rid, _sha(old[rid]) == digest)
    new = _rows(text, set(NEW_ROW_SHA256))
    _require("AL-014..AL-027 all present", sorted(new) == sorted(NEW_ROW_SHA256))
    for rid, digest in NEW_ROW_SHA256.items():
        _require("%s differs from the approved text" % rid, _sha(new[rid]) == digest)
    appended = raw[LIMITS_BASE_BYTES:].decode("utf-8").split("\n")
    appended = [l for l in appended if l.strip()]
    # pin move r243: AL-065 to AL-068 (owner answer "accept all") extend the appended rows
    # pin move r266 item 6: AL-069 to AL-071 (owner answer "Approve all.") extend them again
    # pin move v0.6.0 S5b: AL-072 to AL-088 extend them again
    # pin move v0.6.0 S5 (owner decision G25): AL-089 extends them again
    _require("only the approved rows AL-014..AL-101 were appended",
             [l[2:8] for l in appended]
             == sorted(NEW_ROW_SHA256) + sorted(CLOSURE_ROWS) + sorted(APPENDED_ROWS))
    return True


def _release_doc_status_section():
    raw = open(RELEASE_DOC, "rb").read()
    _require("existing bytes unchanged (prefix)",
             hashlib.sha256(raw[:RELEASE_DOC_BASE_BYTES]).hexdigest()
             == RELEASE_DOC_BASE_SHA256)
    text = raw.decode("utf-8")
    _require("one status heading",
             text.count("## Release status (recorded 2026-11-12)") == 1)
    _require("status section is exact", RELEASE_STATUS in text)
    tail = raw[RELEASE_DOC_BASE_BYTES:].decode("utf-8").strip()
    status = RELEASE_STATUS.strip()
    _require("tail starts with the status section", tail.startswith(status))
    _require("status section is followed only by the amendment",
             tail[len(status):].strip() == RELEASE_AMENDMENT)
    return True


# ------------------------------------------------- closure documentation gates

def _accepted_limits_rows_028_to_030_present():
    text = _read(LIMITS)
    found = _rows(text, set(CLOSURE_ROWS))
    _require("AL-028..AL-030 all present", sorted(found) == sorted(CLOSURE_ROWS))
    for rid, row in CLOSURE_ROWS.items():
        _require("%s differs from the approved text" % rid, found[rid] == row)
    _require("each closure row appears once",
             all(text.count(row) == 1 for row in CLOSURE_ROWS.values()))
    order = [l[2:8] for l in text.split("\n") if re.match(r"\| AL-\d{3} \|", l)]
    tail = len(APPENDED_ROWS)
    _require("rows are in order, 028..030 followed only by the appended rows",
             order == sorted(order) and order[-tail - 3:-tail] == sorted(CLOSURE_ROWS))
    return True


def _accepted_limits_existing_rows_unchanged_after_029():
    raw = open(LIMITS, "rb").read()
    _require("existing bytes unchanged (prefix)",
             hashlib.sha256(raw[:LIMITS_BASE_BYTES]).hexdigest()
             == LIMITS_BASE_SHA256)
    text = raw.decode("utf-8")
    pins = dict(OLD_ROW_SHA256)
    pins.update(NEW_ROW_SHA256)
    found = _rows(text, set(pins))
    _require("AL-001..AL-027 all present", sorted(found) == sorted(pins))
    for rid, digest in pins.items():
        _require("%s changed" % rid, _sha(found[rid]) == digest)
    return True


def _curation_limitations_no_reserves_sentence():
    text = _read(CURATION)
    limits = _flat(_section(text, "Limitations"))
    _require("new Limitations sentence present",
             CURATION_LIMITATIONS_SENTENCE in limits)
    _require("the rest of the line follows the new sentence unchanged",
             CURATION_LIMITATIONS_SENTENCE + " " + CURATION_LIMITATIONS_NEXT
             in limits)
    _require("old phrase gone from Limitations", CURATION_OLD_PHRASE not in limits)
    _require("old phrase gone from the record",
             CURATION_OLD_PHRASE not in _flat(text))
    _require("edit is below the Tables heading",
             text.index(CURATION_LIMITATIONS_SENTENCE.split(" (")[0])
             > text.index("\n## Tables\n"))
    return True


def _curation_reserves_section_states_none_exist():
    text = _read(CURATION)
    sec = _section(text, "Reserves and goals")
    _require("paragraph present once in the section",
             _flat(sec).count(CURATION_RESERVES_PARAGRAPH) == 1)
    paras = [p for p in re.split(r"\n\s*\n", sec) if p.strip()]
    _require("paragraph is the last in the section",
             _flat(paras[-1]) == CURATION_RESERVES_PARAGRAPH)
    _require("paragraph is not above the Tables heading",
             _flat(text).count(CURATION_RESERVES_PARAGRAPH) == 1
             and text.index("\n## Reserves and goals\n")
             > text.index("\n## Tables\n"))
    return True


def _release_doc_dod_amendment():
    text = _read(RELEASE_DOC)
    _require("amendment present once", text.count(RELEASE_AMENDMENT) == 1)
    status = text.index("## Release status (recorded 2026-11-12)")
    _require("amendment follows the Release status section",
             text.index(RELEASE_AMENDMENT) > status)
    _require("amendment is after the status section text",
             text.index(RELEASE_AMENDMENT) > text.index(
                 "replaced until the owner decides its disposition."))
    _require("amendment ends the document",
             text.rstrip("\n").endswith(RELEASE_AMENDMENT))
    return True


# ------------------------------------------------ getting-started gates (R5.*)

README_PATHS_HEADING = "Pick your path"
GS_HEADINGS = (
    "What this tool does and does not do", "Prerequisites",
    "Getting your raw file", "The pieces in plain words",
    "What each command reads and writes", "Reading the report", "Glossary",
    "Troubleshooting and exit codes", "Next steps",
)
RD_HEADINGS = (
    "Why reference data exists", "The sources",
    "Do you need to fetch anything", "What fetch writes",
    "Flags for fetch", "Flags for build-panel", "The synthetic samples",
    "Manual full-file downloads", "Release-format targets",
    "SNPedia (manual)",
)
README_KEEP_HEADINGS = (
    "How it works", "Why", "Requirements", "Known limitations (v0.7.0)",
    "Privacy & safety", "Status", "Contributing", "License", "Testing",
)
DOC_MAP_TARGETS = (
    "docs/getting-started.md", "docs/reference-data.md",
    "docs/owner-checkpoint.md", "docs/panel-curation.md",
    "docs/accepted-limits.md", "docs/security.md", "DESIGN.md",
)
GLOSSARY_TERMS = (
    "rsID", "genotype", "allele", "effect allele", "no-call", "genome build",
    "carrier", "ClinVar review stars", "allele frequency", "array",
    "panel", "tier",
)
PIECES = ("raw file", "targets file", "evidence file", "panel", "findings.json",
          "report.ir.json", "report.md", "targets.sample.json",
          "targets.carrier.json", "targets.traits.json", "targets.release")
SOURCE_NAMES = ("dbSNP", "ClinVar", "gnomAD", "GWAS Catalog", "Open Targets",
                "SNPedia", "OMIM", "MedlinePlus", "GeneReviews")
MANUAL_LINKS = (
    "https://ftp.ncbi.nlm.nih.gov/pub/clinvar/tab_delimited/variant_summary.txt.gz",
    "https://ftp.ncbi.nlm.nih.gov/snp/latest_release/VCF/",
    "https://ftp.ncbi.nlm.nih.gov/snp/",
    "https://gnomad.broadinstitute.org/downloads",
    "https://www.ebi.ac.uk/gwas/docs/file-downloads",
)
# Sizes the docs may state: only figures already in the README, `fetch --help`
# or the code (no new numbers).
ALLOWED_SIZES = {"0.5 GB", "70 MB", "90 GB", "5 GB"}
SMALL_CACHE_NAMES = ("clinvar.tsv", "dbsnp.tsv", "gnomad.small.vcf", "gwas.tsv",
                     "manifest.json")
# Commands that are never run by the tests: they use the network or a private
# file (checked per command by _skip_reason).
OFFLINE_SUBS = ("check-raw", "annotate", "narrate", "run", "build-panel")


def _h2(text):
    return [line[3:] for _, line in _headings(text)]


def _fences(text):
    """(info string, lines) for every fenced block, in order."""
    blocks, info, buf = [], None, []
    for line in text.split("\n"):
        if line.strip().startswith("```"):
            if info is None:
                info, buf = line.strip()[3:].strip(), []
            else:
                blocks.append((info, buf))
                info = None
        elif info is not None:
            buf.append(line)
    return blocks


def _unfenced(text):
    out, inside = [], False
    for line in text.split("\n"):
        if line.strip().startswith("```"):
            inside = not inside
        elif not inside:
            out.append(line)
    return "\n".join(out)


def _fenced_commands(text):
    """Logical `python -m snp_insights ...` lines (continuations joined)."""
    cmds = []
    for info, lines in _fences(text):
        if info == "report":
            continue
        joined, cur = [], ""
        for line in lines:
            if line.rstrip().endswith("\\"):
                cur += line.rstrip()[:-1] + " "
                continue
            joined.append(cur + line)
            cur = ""
        for line in joined:
            s = line.strip()
            if s.startswith("python -m snp_insights"):
                cmds.append(shlex.split(s))
    return cmds


def _skip_reason(argv):
    """Why a command is not run (network or private input), else None."""
    if argv and argv[0] == "fetch":
        return "network"
    if "--endpoint" in argv:
        return "online"
    for tok in argv:
        if any(m in tok for m in ("$", "<", ">", "~", "/path/to", "PRIV")):
            return "placeholder"
    return None


def _run_doc_commands(path, text=None):
    """Run every offline fenced command of a document in order, in a temp dir
    outside the checkout. Returns (results, skipped); each result is
    (argv, code, stdout, stderr, out_dir)."""
    text = _read(path) if text is None else text
    results, skipped = [], []
    cwd = os.getcwd()
    with tempfile.TemporaryDirectory() as tmp:
        _require("temp dir outside checkout",
                 not os.path.realpath(tmp).startswith(os.path.realpath(ROOT) + os.sep))
        try:
            os.chdir(ROOT)
            for cmd in _fenced_commands(text):
                argv = [t.replace("$OUT", tmp) for t in cmd[3:]]
                reason = _skip_reason(argv)
                if reason is not None:
                    skipped.append((cmd, reason))
                    continue
                if argv and argv[0] == "run":
                    _require("run names --out-dir: %r" % (cmd,), "--out-dir" in argv)
                for flag in ("-o", "--out", "--out-dir"):
                    if flag in argv:
                        val = argv[argv.index(flag) + 1]
                        _require("%s outside the checkout in %r" % (flag, cmd),
                                 val.startswith(tmp))
                code, out, err = _cli(argv)
                results.append((argv, code, out, err, tmp))
                if argv[:1] == ["build-panel"] and "data/targets.sample.json" in argv:
                    outp = argv[argv.index("-o") + 1]
                    _require("sample build reproduces data/panel.sample.json",
                             open(outp, "rb").read() == open(SAMPLE_PANEL, "rb").read())
        finally:
            os.chdir(cwd)
    return results, skipped


def _help_flags(sub):
    code, out, _ = _cli([sub, "--help"])
    _require("%s --help exits 0" % sub, code == 0)
    return set(re.findall(r"--[a-z][a-z-]*", out)) - {"--help"}


def _slug(heading):
    s = re.sub(r"[^\w\- ]", "", heading.strip().lower())
    return s.replace(" ", "-")


def _link_problems(path):
    text = _unfenced(_read(path))
    base = os.path.dirname(path)
    problems = []
    for target in re.findall(r"\[[^\]]*\]\(([^)\s]+)\)", text):
        if re.match(r"(https?:|mailto:)", target):
            continue
        rel, _, frag = target.partition("#")
        dest = path if not rel else os.path.normpath(os.path.join(base, rel))
        if not os.path.isfile(dest) or not os.path.realpath(dest).startswith(
                os.path.realpath(ROOT) + os.sep):
            problems.append("%s: broken link %s" % (os.path.basename(path), target))
            continue
        if frag and dest.endswith(".md"):
            heads = [_slug(l.lstrip("#")) for l in _read(dest).split("\n")
                     if re.match(r"#{1,6} ", l)]
            if frag not in heads:
                problems.append("%s: missing anchor %s" % (os.path.basename(path), target))
    return problems


def _readme_pick_your_path():
    text = _read(README)
    names = _h2(text)
    _require("Pick your path section exists once", names.count(README_PATHS_HEADING) == 1)
    _require("Pick your path precedes Quickstart",
             names.index(README_PATHS_HEADING) < names.index("Quickstart"))
    _require("opening box kept before the paths",
             text.index("> **Not medical advice.**") < text.index("## " + README_PATHS_HEADING))
    sec = _flat(_section(text, README_PATHS_HEADING))
    for label in ("Path A", "Path B", "Path C"):
        _require("paths section lacks " + label, label in sec)
    for phrase in ("synthetic", "your own", "rebuild", "docs/getting-started.md",
                   "docs/reference-data.md", "no network"):
        _require("paths section lacks " + phrase, phrase in sec)
    _require("only three paths", "Path D" not in sec)
    return True


def _readme_links_new_docs():
    flat = _flat(_read(README))
    for target in NEW_DOCS:
        _require("%s exists" % os.path.basename(target), os.path.isfile(target))
        rel = os.path.relpath(target, ROOT)
        _require("README links " + rel, "](%s" % rel in flat)
    return True


def _readme_documentation_map():
    sec = _flat(_section(_read(README), "Documentation map"))
    for target in DOC_MAP_TARGETS:
        _require("map links " + target, "](%s" % target in sec)
        _require("map target exists " + target,
                 os.path.isfile(os.path.join(ROOT, target)))
    return True


def _readme_kept_sections_and_moved_content():
    text = _read(README)
    names = _h2(text)
    for name in README_KEEP_HEADINGS:
        _require("README lost section " + name, name in names)
    _require("Fetching section moved out", "Fetching reference data" not in names)
    _require("SNPedia heading moved out", "SNPedia (optional, manual)" not in text)
    flat = _flat(text)
    _require("manual links moved out", "ftp.ncbi.nlm.nih.gov/pub/clinvar" not in flat)
    ref = [n for n in names if n.startswith("Reference data")]
    _require("one Reference data pointer", len(ref) == 1)
    sec = _section(text, "Reference data")
    _require("pointer links reference-data.md", "](docs/reference-data.md" in sec)
    body = [l for l in sec.split("\n") if l.strip()]
    _require("pointer stays short (3 to 8 lines)", 3 <= len(body) <= 8)
    _require("narrator harness stays, two commands",
             text.count("python tools/harness.py") == 2)
    return True


def _readme_quickstart_a():
    text = _read(README)
    sec = _section(text, "Quickstart")
    flat = _flat(sec)
    _require("Quickstart A subsection", "### A." in sec and "### B." in sec)
    for phrase in ("python -m venv", "pip install jsonschema", "--version",
                   "fixtures/raw.release.synthetic.txt",
                   "data/targets.release-panel.json", "--template-only",
                   "outside", "synthetic", "findings.json", "report.md",
                   "report.ir.json", "report.run.json"):
        _require("Quickstart lacks " + phrase, phrase in flat)
    _require("Python version check shown", "--version" in flat and "3.12" in flat)
    _require("raw-file source named", "DNA data" in flat and "zip" in flat)
    _require("no fetch needed stated",
             "do not need to fetch" in flat.lower() or "no need to fetch" in flat.lower())
    return True


def _readme_quickstart_commands_run():
    text = _read(README)
    sec = "## Quickstart\n" + _section(text, "Quickstart")
    results, skipped = _run_doc_commands(README, sec)
    _require("Quickstart commands found", len(results) >= 2)
    runs = [r for r in results if r[0][:1] == ["run"]]
    _require("synthetic run present",
             any("fixtures/raw.release.synthetic.txt" in r[0]
                 and "data/targets.release-panel.json" in r[0]
                 and "--template-only" in r[0] for r in runs))
    for argv, code, _, err, _tmp in results:
        _require("exit 0 for %r (got %s)" % (argv, code), code == 0)
        _require("no inside-checkout warning for %r" % (argv,), "WARNING" not in err)
    for cmd, reason in skipped:
        _require("only private-file placeholders skipped in Quickstart: %r" % (cmd,),
                 reason == "placeholder")
    return True


def _new_docs_headings():
    for path, heads in ((GETTING_STARTED, GS_HEADINGS), (REFERENCE_DATA, RD_HEADINGS)):
        _require("%s exists" % os.path.basename(path), os.path.isfile(path))
        text = _read(path)
        _require("%s starts with a title" % os.path.basename(path),
                 text.startswith("# "))
        names = _h2(text)
        pos = -1
        for h in heads:
            idx = [i for i, n in enumerate(names) if n.startswith(h)]
            _require("%s lacks heading %r" % (os.path.basename(path), h), len(idx) == 1)
            _require("%s heading %r out of order" % (os.path.basename(path), h),
                     idx[0] > pos)
            pos = idx[0]
    return True


def _docs_relative_links_resolve():
    problems = []
    for path in (README,) + NEW_DOCS:
        _require("%s exists" % os.path.basename(path), os.path.isfile(path))
        problems += _link_problems(path)
    _require("; ".join(problems), not problems)
    return True


def _docs_offline_commands_run():
    seen = set()
    for path, minimum in ((GETTING_STARTED, 4), (REFERENCE_DATA, 1)):
        _require("%s exists" % os.path.basename(path), os.path.isfile(path))
        results, skipped = _run_doc_commands(path)
        name = os.path.basename(path)
        _require("%s: runnable commands found (>=%d)" % (name, minimum),
                 len(results) >= minimum)
        for argv, code, _, err, _tmp in results:
            _require("%s: exit 0 for %r (got %s)" % (name, argv, code), code == 0)
            _require("%s: no inside-checkout warning for %r" % (name, argv),
                     "WARNING" not in err)
            if path == GETTING_STARTED and argv:
                seen.add(argv[0])
        for cmd, reason in skipped:
            _require("%s: unexpected skip %r (%s)" % (name, cmd, reason),
                     reason in ("network", "online", "placeholder"))
    _require("getting-started runs check-raw, annotate, narrate and run: %s" % sorted(seen),
             {"check-raw", "annotate", "narrate", "run"} <= seen)
    return True


def _docs_flags_exist_in_help():
    helps = {sub: _help_flags(sub) for sub in ("build-panel", "fetch")}
    for path in NEW_DOCS:
        _require("%s exists" % os.path.basename(path), os.path.isfile(path))
        for cmd in _fenced_commands(_read(path)):
            if cmd[3:4] and cmd[3] in helps:
                for tok in cmd[4:]:
                    if tok.startswith("--"):
                        flag = tok.split("=", 1)[0]
                        _require("%s: %s is not a %s flag" % (
                            os.path.basename(path), flag, cmd[3]),
                            flag in helps[cmd[3]])
    ref = _read(REFERENCE_DATA)
    for sub, heading in (("fetch", "Flags for fetch"),
                         ("build-panel", "Flags for build-panel")):
        sec = _section(ref, heading)
        named = set(re.findall(r"`(--[a-z][a-z-]*)", sec))
        _require("%s table names only real flags: %s" % (
            sub, sorted(named - helps[sub])), named <= helps[sub])
        _require("%s table covers every flag: missing %s" % (
            sub, sorted(helps[sub] - named)), helps[sub] <= named)
    return True


def _reference_data_names_sources_fixtures_and_files():
    ref = _read(REFERENCE_DATA)
    flat = _flat(ref)
    sources = _flat(_section(ref, "The sources"))
    for name in SOURCE_NAMES:
        _require("sources section lacks " + name, name in sources)
    for phrase in ("verify the current terms", "not legal advice",
                   "CC BY-NC-SA 3.0", "link-only"):
        _require("terms line lacks " + phrase, phrase in flat)
    for fname in sorted(os.listdir(SOURCES_DIR)):
        _require("reference-data.md omits fixtures/sources/" + fname, fname in flat)
    _require("states fixtures are synthetic", "synthetic" in _flat(
        _section(ref, "The synthetic samples")))
    for url in MANUAL_LINKS:
        _require("manual link missing " + url, url in ref)
    return True


def _reference_data_cache_names_match_code():
    code = _read(FETCH_TOOL)
    for name in SMALL_CACHE_NAMES:
        _require("fetch_reference.py no longer writes %s" % name,
                 '"%s"' % name in code)
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    try:
        import fetch_reference
        full_names = [os.path.basename(u.split("?")[0])
                      for u in fetch_reference.FULL_URLS.values()]
    finally:
        sys.path.pop(0)
    sec = _flat(_section(_read(REFERENCE_DATA), "What fetch writes"))
    for name in SMALL_CACHE_NAMES + tuple(full_names):
        _require("cache section lacks " + name, name in sec)
    _require("states how build-panel --cache fills paths",
             "--cache" in sec and "unset" in sec)
    return True


def _new_docs_content_pins():
    gs = _read(GETTING_STARTED)
    flat = _flat(gs)
    pieces = _flat(_section(gs, "The pieces in plain words"))
    for term in PIECES:
        _require("pieces section lacks " + term, term in pieces)
    gloss = _section(gs, "Glossary")
    items = [l.lower() for l in gloss.split("\n") if l.startswith("- **")]
    for term in GLOSSARY_TERMS:
        _require("glossary lacks an entry for " + term,
                 any(i.startswith("- **%s:**" % term.lower())
                     or i.startswith("- **%s (" % term.lower()) for i in items))
    _require("glossary names GRCh37", "GRCh37" in gloss)
    cmds = _flat(_section(gs, "What each command reads and writes"))
    for sub in ("check-raw", "annotate", "narrate", "run", "fetch", "build-panel"):
        _require("commands section lacks " + sub, sub in cmds)
    _require("commands section states network use", "network" in cmds)
    trouble = _flat(_section(gs, "Troubleshooting and exit codes"))
    for phrase in ("python3", "--force", "--panel", "symlink", "exit code 1",
                   "exit code 2", "--accept-privacy-risk", "No module named"):
        _require("troubleshooting lacks " + phrase, phrase in trouble)
    for phrase in ("not medical advice", "not measured means no information"):
        _require("getting-started lacks " + phrase, phrase in flat.lower())
    ref = _read(REFERENCE_DATA)
    rflat = _flat(ref)
    for phrase in ("--curated-evidence data/targets.release-evidence.json",
                   "docs/panel-curation.md", "--yes", "never touches the network",
                   "data/targets.release-panel.json"):
        _require("reference-data lacks " + phrase, phrase in rflat)
    decision = _flat(_section(ref, "Do you need to fetch anything"))
    _require("decision section answers no for v%s" % EXPECTED_VERSION,
             "v" + EXPECTED_VERSION in decision and "no" in decision.lower())
    for path in NEW_DOCS:
        sizes = set(re.findall(r"\d+(?:\.\d+)? ?(?:GB|MB|GiB)\b", _read(path)))
        _require("%s: sizes beyond the known figures: %s" % (
            os.path.basename(path), sorted(sizes - ALLOWED_SIZES)),
            sizes <= ALLOWED_SIZES)
    return True


def _report_excerpts_are_real():
    report = []
    cwd = os.getcwd()
    with tempfile.TemporaryDirectory() as tmp:
        try:
            os.chdir(ROOT)
            for i, fixture in enumerate(RELEASE_FIXTURES):
                out_dir = os.path.join(tmp, "o%d" % i)
                code, _, _ = _cli(["run", fixture, "data/targets.release-panel.json",
                                   "--out-dir", out_dir, "--template-only"])
                _require("fixture run exits 0: %s" % os.path.basename(fixture),
                         code == 0)
                report += _read(os.path.join(out_dir, "report.md")).split("\n")
        finally:
            os.chdir(cwd)
    for path in (README, GETTING_STARTED):
        _require("%s exists" % os.path.basename(path), os.path.isfile(path))
        blocks = [b for b in _fences(_read(path)) if b[0] == "report"]
        _require("%s has a report excerpt block" % os.path.basename(path), blocks)
        for _, lines in blocks:
            body = [l for l in lines if l.strip() and l.strip() != "..."]
            _require("%s: excerpt block is not empty" % os.path.basename(path), body)
            for line in body:
                _require("%s: excerpt line is not in a real report: %r" % (
                    os.path.basename(path), line), line in report)
    return True


def _new_docs_generic_text():
    problems = []
    for path in (README,) + NEW_DOCS:
        _require("%s exists" % os.path.basename(path), os.path.isfile(path))
        problems += _generic_text_problems(path)
        text = _read(path)
        bad = [c for c in text if 0x1F000 <= ord(c) <= 0x1FAFF
               or 0x2600 <= ord(c) <= 0x27BF or ord(c) == 0xFE0F]
        if bad:
            problems.append("%s: emoji %r" % (os.path.basename(path), bad[:3]))
        for m in re.finditer(r"(?:/Users|/home)/[A-Za-z0-9_.-]+", text):
            problems.append("%s: home path %s" % (os.path.basename(path), m.group(0)))
    _require("; ".join(problems), not problems)
    return True


# ------------------------------------------------- R5 fixes after review CODE r81

BUILD_PANEL_TOOL = os.path.join(ROOT, "tools", "build_panel.py")
HARNESS_TOOL = os.path.join(ROOT, "tools", "harness.py")
ALL_SUBS = ("check-raw", "annotate", "narrate", "run", "build-panel", "fetch", "suggest-targets")
FILE_NAME_RE = re.compile(r"`([A-Za-z0-9_.-]+\.(?:tsv|vcf|gz|bgz|zip|json))`")

# (flag, key words its description must contain), in the order of each table.
BUILD_PANEL_FLAG_ROWS = (
    ("--targets", ("targets",)),
    ("--clinvar", ("ClinVar", "variant_summary")),
    ("--gnomad", ("gnomAD", "VCF")),
    ("--dbsnp", ("dbSNP", "VCF", "coordinates")),
    ("--gwas", ("GWAS Catalog", "trait")),
    ("--snpedia", ("rsid", "magnitude")),
    ("--dbsnp-merge", ("RsMergeArch", "old rsID")),
    ("--curated-evidence", ("curated", "release-format")),
    ("--cache", ("fetch", "source paths")),
    ("--merge-direction", ("RsMergeArch", "high-to-low", "low-to-high")),
    ("--dbsnp-release", ("label", "dbSNP release")),
    ("--clinvar-release", ("label", "ClinVar release")),
    ("--gnomad-release", ("label", "gnomAD release")),
    ("--gwas-release", ("label", "GWAS Catalog release")),
    ("--snpedia-release", ("label", "SNPedia release")),
    ("--retrieved-at", ("retrieval time",)),
    ("--out", ("write the panel", "stdout")),
)
FETCH_FLAG_ROWS = (
    ("--targets", ("targets JSON", "small mode")),
    ("--full", ("complete files",)),
    ("--cache", ("cache directory", "~/.cache/snp-insights")),
    ("--email", ("NCBI", "SNP_INSIGHTS_EMAIL")),
    ("--accept-license", ("SNPedia license", "not downloaded")),
    ("--dry-run", ("plan",)),
    ("--no-gwas", ("skip the GWAS step",)),
    ("--gwas-mode", ("ot", "Open Targets", "full")),
    ("--clinvar-mode", ("summary", "api", "E-utilities")),
    ("--sizes", ("size",)),
    ("--yes", ("5 GB",)),
)
OLD_SYMLINK_SENTENCE = "will not write through a symlink, even with"


def _table_rows(section_text):
    """{first cell: description} for each `| cell | cell |` row; a repeated
    first cell is a gate failure."""
    rows = {}
    for line in section_text.split("\n"):
        cells = [c.strip() for c in line.strip().strip("|").split(" | ")]
        if not line.startswith("|") or len(cells) != 2 or set(cells[0]) <= set("- "):
            continue
        if cells[0] in ("Flag", "What goes there", "Left unset", "What it does"):
            continue
        _require("table row repeated: %s" % cells[0], cells[0] not in rows)
        rows[cells[0]] = cells[1]
    return rows


def _flag_table_matches_pins(heading, pins):
    rows = _table_rows(_section(_read(REFERENCE_DATA), heading))
    expected = ["`%s`" % flag for flag, _ in pins]
    _require("%s table rows are %s, found %s" % (heading, expected, list(rows)),
             list(rows) == expected)
    for flag, words in pins:
        desc = rows["`%s`" % flag]
        for word in words:
            _require("%s row %s lacks %r" % (heading, flag, word), word in desc)
    return True


def _reference_data_cache_table_matches_code():
    """Per row, the cache-lookup table equals the resolve() calls in build_panel,
    and every file name in the document is one the code reads or writes."""
    code = _read(BUILD_PANEL_TOOL)
    resolved = {}
    for m in re.finditer(r"args\.(\w+) = resolve\(args\.\w+, ([^)]*)\)", code):
        flag = "--" + m.group(1).replace("_", "-")
        resolved[flag] = tuple(re.findall(r'"([^"]+)"', m.group(2)))
    _require("found the resolve() calls in build_panel.py: %s" % sorted(resolved),
             len(resolved) == 6)
    sec = _section(_read(REFERENCE_DATA), "What fetch writes")
    rows = _table_rows(sec)
    _require("cache table has one row per resolved flag: %s" % list(rows),
             sorted(rows) == sorted("`%s`" % f for f in resolved))
    for flag, names in resolved.items():
        listed = tuple(re.findall(r"`([^`]+)`", rows["`%s`" % flag]))
        listed = tuple(n for n in listed if FILE_NAME_RE.fullmatch("`%s`" % n))
        _require("cache table row %s lists %s but build_panel.py reads %s" % (
            flag, listed, names), listed == names)
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    try:
        import fetch_reference
        full_names = {os.path.basename(u.split("?")[0])
                      for u in fetch_reference.FULL_URLS.values()}
    finally:
        sys.path.pop(0)
    known = (set(SMALL_CACHE_NAMES) | full_names
             | {n for names in resolved.values() for n in names}
             | set(os.listdir(SOURCES_DIR)))
    for path in (REFERENCE_DATA, GETTING_STARTED, README):
        for name in FILE_NAME_RE.findall(_unfenced(_read(path))):
            if "/" in name or name in {"findings.json", "report.ir.json",
                                       "report.run.json", "panel.sample.json"}:
                continue
            _require("%s names a cache or source file the code does not use: %s" % (
                os.path.basename(path), name), name in known)
    return True


def _reference_data_flag_rows_match_flags():
    _flag_table_matches_pins("Flags for build-panel", BUILD_PANEL_FLAG_ROWS)
    _flag_table_matches_pins("Flags for fetch", FETCH_FLAG_ROWS)
    cache_rows = _table_rows(_section(_read(REFERENCE_DATA), "What fetch writes"))
    for flag, word in (("--clinvar", "variant_summary"), ("--dbsnp", "GCF_"),
                       ("--gnomad", "gnomad"), ("--gwas", "gwas"),
                       ("--snpedia", "snpedia"), ("--dbsnp-merge", "RsMergeArch")):
        _require("cache table row %s does not name a %s file" % (flag, word),
                 word.lower() in cache_rows["`%s`" % flag].lower())
    return True


def _readme_where_to_keep_files_pinned():
    text = _read(README)
    paras = [p for p in text.split("\n\n")
             if p.lstrip().startswith("**Where to keep your files.**")]
    _require("exactly one 'Where to keep your files' paragraph", len(paras) == 1)
    flat = _flat(paras[0])
    ordered = ("Keep the raw file and all outputs in a private directory outside "
               "the repository",
               "any shared or synced folder",
               "any directory an agent tool can read",
               "`run` warns when `--out-dir` is inside the checkout",
               "but cannot see other locations",
               "a synced folder",
               "so keeping to this rule is up to you")
    at = -1
    for phrase in ordered:
        found = flat.find(phrase)
        _require("private-output paragraph lacks %r" % phrase, found >= 0)
        _require("private-output paragraph has %r out of order" % phrase, found > at)
        at = found
    _require("the paragraph sits in the release section",
             "**Where to keep your files.**" in _release_section())
    return True


def _symlink_statements_text():
    """The three statements about a symlink (README, troubleshooting item,
    exit-code row), and the old sentence nowhere."""
    readme, gs = _read(README), _read(GETTING_STARTED)
    for path in (README,) + NEW_DOCS:
        _require("old symlink sentence still in %s" % os.path.basename(path),
                 OLD_SYMLINK_SENTENCE not in _flat(_read(path)))
    item = [p for p in _section(gs, "Troubleshooting and exit codes").split("\n- ")
            if p.lstrip("- ").startswith("**A refusal with exit code 1: symlink")]
    _require("one troubleshooting item on a symlink or file", len(item) == 1)
    flat = _flat(item[0])
    for phrase in ("refuses an output file that is a symlink",
                   "that is a symlink (exit code 1, even with `--force`)",
                   "an `--out-dir` that exists as a file (exit code 1)",
                   "A symlink used as `--out-dir` that points to a directory",
                   "is not refused",
                   "follows it and writes there",
                   "normal private directory",
                   "not a symlink",
                   "compares resolved paths",
                   "up to you"):
        _require("troubleshooting item lacks %r" % phrase, phrase in flat)
    rows = [l for l in gs.split("\n") if l.startswith("| 1 |")]
    _require("one exit-code-1 row", len(rows) == 1)
    _require("exit-code row qualifies the symlink: %r" % rows[0],
             "an output file that is a symlink" in rows[0]
             and rows[0].count("symlink") == 1)
    # pin move v0.6.0 S5b (owner decision G5): the refusal of existing output is a check made before writing
    para = [b for b in readme.split("\n- ") if b.startswith("Before writing, `run` checks for existing output")]
    _require("one README bullet on overwriting", len(para) == 1)
    rflat = _flat(para[0])
    for phrase in ("refuses an output file that is a symlink",
                   "an `--out-dir` that is a file even with `--force`",
                   "A symlink used as `--out-dir` that points to a directory is "
                   "not refused",
                   "`run` follows it",
                   "normal private directory"):
        _require("README bullet lacks %r" % phrase, phrase in rflat)
    return True


def _symlink_statements_match_cli():
    """Each claim in the symlink statements, run through the real CLI in a
    temporary directory outside the checkout."""
    base = ["run", RAW_FIXTURE, "data/targets.release-panel.json", "--template-only"]
    names = ("findings.json", "report.md", "report.ir.json", "report.run.json", "report.html")
    cwd = os.getcwd()
    with tempfile.TemporaryDirectory() as tmp:
        _require("temp dir outside checkout",
                 not os.path.realpath(tmp).startswith(os.path.realpath(ROOT) + os.sep))
        try:
            os.chdir(ROOT)
            # an output file that is a symlink: refused, even with --force
            real = os.path.join(tmp, "b-out")
            os.makedirs(real)
            elsewhere = os.path.join(tmp, "elsewhere.json")
            os.symlink(elsewhere, os.path.join(real, "findings.json"))
            for extra in ([], ["--force"]):
                code, _, err = _cli(base + ["--out-dir", real] + extra)
                _require("output-file symlink %s: exit 1, got %s" % (extra, code),
                         code == 1 and "refusing to write through a symlink" in err)
                _require("nothing written through the symlink",
                         not os.path.lexists(elsewhere)
                         and os.listdir(real) == ["findings.json"])
            # an --out-dir that is a file: refused, even with --force
            afile = os.path.join(tmp, "c-file")
            with open(afile, "w") as fh:
                fh.write("x")
            for extra in ([], ["--force"]):
                code, _, err = _cli(base + ["--out-dir", afile] + extra)
                _require("out-dir file %s: exit 1, got %s" % (extra, code),
                         code == 1 and "is not a directory" in err)
                _require("file untouched", _read(afile) == "x")
            # a symlink used as --out-dir that points to a directory: followed
            target = os.path.join(tmp, "a-target")
            os.makedirs(target)
            link = os.path.join(tmp, "a-link")
            os.symlink(target, link)
            code, _, err = _cli(base + ["--out-dir", link])
            _require("directory symlink is followed (exit 0), got %s: %s" % (
                code, err[-200:]), code == 0)
            _require("files landed in the symlink's target: %s" % os.listdir(target),
                     sorted(os.listdir(target)) == sorted(names))
            # the inside-the-checkout warning compares resolved paths; a dangling
            # link into the checkout writes nothing (the run stops after it)
            ghost = os.path.join(ROOT, "zz-r5-absent-target")
            _require("ghost target is absent", not os.path.lexists(ghost))
            into = os.path.join(tmp, "d-link")
            os.symlink(ghost, into)
            code, _, err = _cli(base + ["--out-dir", into])
            _require("warning fires for a link into the checkout: %r" % err[:200],
                     "inside the repository checkout" in err)
            _require("nothing created in the checkout", not os.path.lexists(ghost))
        finally:
            os.chdir(cwd)
    return True


def _docs_flags_are_real():
    """Every `--flag` the README and the guides write, in prose or in a fenced
    block, is a real flag of the CLI or of tools/harness.py."""
    real = set()
    for sub in ALL_SUBS:
        real |= _help_flags(sub)
    real |= {"--version"}
    real |= set(re.findall(r'add_argument\("(--[a-z][a-z-]*)"', _read(HARNESS_TOOL)))
    for path in (README,) + NEW_DOCS:
        mentioned = set(re.findall(r"--[a-z][a-z-]*", _read(path)))
        _require("%s writes flags that do not exist: %s" % (
            os.path.basename(path), sorted(mentioned - real - {"--help"})),
            mentioned <= real | {"--help"})
    for path in (README,) + NEW_DOCS:
        for cmd in _fenced_commands(_read(path)):
            for tok in cmd[4:]:
                if tok.startswith("--template-"):
                    _require("%s: %r" % (os.path.basename(path), tok),
                             tok == "--template-only")
    return True


def _docs_fixture_paths_exist():
    """Every `fixtures/...` path the README and the guides write exists."""
    seen = 0
    for path in (README,) + NEW_DOCS:
        for token in re.findall(r"fixtures/[A-Za-z0-9_./-]*", _read(path)):
            token = token.rstrip(".,")
            seen += 1
            _require("%s points at a missing path: %s" % (
                os.path.basename(path), token),
                os.path.exists(os.path.join(ROOT, token)))
    _require("found fixture paths to check", seen >= 8)
    return True


# ---------------------------------------------------------------------- driver

# ------------------------------------------------- R6: what v0.1.0 verifies

# The two rows owner-approved on 2026-11-12 (ticket r85), appended after AL-030.
AL_031_ROW = (
    "| AL-031 | REL | The invented-number rule (R1) reads a gene-like "
    "symbol immediately followed by a period and a digit, for example "
    "\"BRCA1.2\", as the number 1.2 instead of stripping the symbol, so a"
    " claim containing such a token is rejected unless 1.2 appears in a"
    " cited field. Dotted array versions such as \"V2.0\" are read the "
    "same way on both sides, which fixed the real-file failure found by"
    " the owner's checkpoint. The effect is a false rejection (the "
    "report falls back to the template), never an accepted invented "
    "number. | LOW | Prose does not write a gene symbol directly "
    "followed by a period and a digit; the exception is needed for real"
    " array versions. Review finding R84-F1. | 2026-11-12 | A narrated "
    "claim or caveat uses a gene symbol followed by \".<digit>\". |"
)

AL_032_ROW = (
    "| AL-032 | REL | `run` refuses an output file that is a symlink "
    "and an `--out-dir` that is a file, but follows a symlink used as "
    "`--out-dir` that points to a directory and writes there. The "
    "inside-the-checkout warning compares resolved paths. The "
    "documentation tells users to use a normal private directory. | LOW"
    " | Found by review r81; fixing it is a code change outside the "
    "documentation tickets. | 2026-11-12 | A user points `--out-dir` at"
    " a symlink into a synced or agent-readable location. |"
)


# Owner-approved rows (decision D-7 on r103, ticket S3-B), appended after AL-032.
AL_033_ROW = (
    "| AL-033 | REL | The release panel has seven health-related "
    "entries (five carrier status, two risk association) and two trait "
    "entries (rs11591147, LDL cholesterol levels; rs10741657, "
    "25-hydroxyvitamin D levels). The second trait entry is new in "
    "panel version 0.3.0; the v0.2.0 panel had seven health-related "
    "entries and one trait entry. This row supersedes AL-014 for the "
    "release panel; AL-014 describes v0.1.0 and stays as recorded. "
    "| LOW | Goals are not quotas; evidence-first curation (owner "
    "decisions on r96 and r97). | 2026-11-14 | The panel changes. |"
)

AL_034_ROW = (
    "| AL-034 | REL | The release panel carries one retrieved_at per "
    "source, a capture file time, although its entries were captured "
    "on more than one date. In panel version 0.2.0 that time was "
    "2026-11-14T14:16:47Z, although the rows of three entries were "
    "captured on 2026-11-11 and those of five on 2026-11-14. In panel "
    "version 0.3.0 it is 2026-11-23T19:22:03Z, the file time of the "
    "supplement's 11-14914878-A-G gnomAD answer, although the rows of "
    "three entries were captured on 2026-11-11, those of five on "
    "2026-11-14 and those of one on 2026-11-23; the dbSNP, gnomAD and "
    "GWAS Catalog labels name the 2026-11-11, 2026-11-14 and 2026-11-23 "
    "captures. docs/panel-curation.md records the split, and the "
    "report prints the single time for every source. | LOW | Accepted "
    "with the rebuild plan (owner decision R-1 on r100); per-entry "
    "dates need a panel format change. | 2026-11-14 | The panel gains "
    "per-entry retrieval dates. |"
)

AL_035_ROW = (
    "| AL-035 | REL | The panel build counts GWAS studies by "
    "word-boundary containment of the curated label or an alias, while "
    "the T4 replication rule uses equality; for rs11591147 the build "
    "counts 34 studies where T4 counts 4 rows in 3 groups. The tier is "
    "the same (replicated). | LOW | Aligning the two rules is a tools "
    "change outside the S3 wording stage. | 2026-11-14 | A trait's tier "
    "differs between the build count and the T4 rule. |"
)

AL_036_ROW = (
    "| AL-036 | REL | The T4 grammar allows \"-\" in the orientation "
    "source cell, but the evidence-index check rejects it, so a row "
    "with an unverified orientation source cannot be recorded; seven "
    "PCSK9 (rs11591147) rows were left out of T4, with no effect on the "
    "replication result. | LOW | Found in S2 (r98); changing the "
    "checker is outside the S3 wording stage. | 2026-11-14 | A trait's "
    "replication depends on a row whose orientation source is not "
    "verified. |"
)

AL_037_ROW = (
    "| AL-037 | REL | Checker gaps in tests/test_release_panel.py: a "
    "trait T1 row needs no specific typed source id, and trait T5 "
    "VariationIDs are not cross-checked. | LOW | Found as surviving "
    "mutants in S2 (r98); closing them is a checker change outside the "
    "S3 wording stage. | 2026-11-14 | A trait row cites a wrong or "
    "missing source id. |"
)

AL_038_ROW = (
    "| AL-038 | REL | The full-mode and online model payload still "
    "carries a trait entry's ClinVar block from findings.json; the "
    "template report, its citations and the skeleton prompt leave it "
    "out. Model narration is outside the verified scope (AL-016). | LOW "
    "| Render-level suppression (owner decision D-2 on r103) leaves "
    "findings.json and the redaction in tools/prompt.py unchanged. | "
    "2026-11-14 | Someone enables full-mode or online narration for a "
    "panel with a trait entry. |"
)

AL_039_ROW = (
    "| AL-039 | REL | The mutation runner's Git-free copy takes its "
    "file list from a manifest written by git ls-files in the source "
    "tree, and the pipeline's full-tree fixture trusts that manifest "
    "when the copy has no .git. Nothing checks that the manifest "
    "covers every tracked file, so a manifest that silently misses a "
    "file no guard self-test requires would change the fixture without "
    "a failing check. | LOW | Found by review r121 (R121-F2). The "
    "runner writes the manifest verbatim from the Git index, the "
    "fixture fails loudly when the manifest is empty or lacks the "
    "pipeline suite, and the guard self-test fails loudly when a file "
    "it requires is missing. | 2026-11-16 | The runner's manifest "
    "writing changes, or a mutation in the guard, hook, or history "
    "area survives. |"
)

AL_040_ROW = (
    "| AL-040 | REL | In a Git-free checkout that holds a hand-written "
    "tracked-file manifest, an entry with \"..\" components or an "
    "absolute path is joined without normalization, so the full-tree "
    "fixture can read a file outside the checkout and write a copy "
    "outside its own temporary repository before it fails at the first "
    "Git step. | LOW | Found by review r121 (R121-F3). The runner "
    "cannot produce such a path, because git ls-files never lists one "
    "and the runner rewrites the manifest in its own temporary copy; a "
    "manifest in a Git-free checkout is trusted by design. | "
    "2026-11-16 | Someone writes a manifest by hand, or the manifest "
    "source changes. |"
)

AL_041_ROW = (
    "| AL-041 | TMP | A stale run root means only that its owning "
    "process ended. A child process it started can outlive it and "
    "keep writing into the root, so the sweep can list a root that "
    "is still in use. The docs tell the owner to confirm no process "
    "uses a root (for example `lsof +D PATH`) before any removal. | "
    "MEDIUM | Owner decision on R128-F3: documented, with a caution "
    "line in the sweep output; no marker or process-group redesign. "
    "| 2026-11-22 | A leftover root is removed while a process still "
    "uses it, or the owner wants process-group tracking. |"
)

AL_042_ROW = (
    "| AL-042 | TMP | Run-root markers are not authenticated: any "
    "process running as the same user can create a directory with a "
    "matching name and a made-up marker, and the sweep lists it as "
    "stale. The sweep only lists; removal needs the owner's explicit "
    "approval of exact names. | LOW | Owner decision on R128-F4: "
    "documented. | 2026-11-22 | The sweep gains a removal mode, or a "
    "marker is trusted for something beyond listing. |"
)

AL_043_ROW = (
    "| AL-043 | TMP | Removal binds to the opened directory and "
    "re-checks each directory right after opening it, but a process "
    "running as the same user can still rename a directory in the "
    "short window between that check and an individual removal, so "
    "the removal can reach an entry in the moved directory before "
    "the final refusal. | LOW | Owner decision on the S0 FIX round "
    "2: close the deterministic windows only; a portable containment "
    "design is out of scope. | 2026-11-22 | The helper runs where "
    "another user's or untrusted code shares the same account, or a "
    "portable containment primitive is available. |"
)

AL_044_ROW = (
    "| AL-044 | TMP | Cleanup of a run root walks nested directories "
    "recursively. Beyond a depth of roughly 700 on the reviewed "
    "host, `RecursionError` is caught and logged, cleanup returns "
    "False and a partially cleaned root stays (one root, listed by "
    "the sweep). Test and build-loop trees are far shallower. | LOW "
    "| Owner decision on R132-F1 (accepted rather than spend fix "
    "round 3). | 2026-11-22 | A test or tool builds trees of several "
    "hundred levels, or cleanup is reused for arbitrary trees. |"
)

AL_045_ROW = (
    "| AL-045 | TMP | A process ended by SIGKILL or `os._exit`, or "
    "killed before its handlers run, leaves exactly one run root; "
    "the next sweep lists it. A recorded pid that is later reused by "
    "another process can make a dead root show as live (the safe "
    "direction: it is not listed stale). | LOW | Bounded by design "
    "(at most one owned root per process, list-only sweep); no "
    "deletion code in S0. | 2026-11-22 | Leftover roots accumulate, "
    "or pid reuse hides a root for long. |"
)

AL_046_ROW = (
    "| AL-046 | TMP | The SIGTERM and SIGHUP handlers end the "
    "process through SystemExit, so a check that catches SystemExit "
    "can let a terminated run continue. Runs started under `nohup` "
    "(SIGHUP ignored) fail the SIGHUP hygiene checks by design. | "
    "LOW | Handler left unchanged; documented. | 2026-11-22 | A test "
    "or tool starts catching SystemExit around long work, or the "
    "hygiene suite is run under `nohup`. |"
)

AL_047_ROW = (
    "| AL-047 | TMP | The peak-bytes and tracked-file-copy gate "
    "(T-12) runs only when tests/test_tmp_hygiene.py runs directly, "
    "not inside the pipeline run. The metric is tracked-file copies "
    "(41 to 1, bound 14); the number of fixture directories (41) is "
    "recorded only and did not change. | LOW | Owner confirmed this "
    "reading of T-12 (accept all). | 2026-11-22 | The copy count "
    "regresses unnoticed in pipeline-only runs. |"
)

AL_048_ROW = (
    "| AL-048 | REL | A GWAS p-value whose value underflows to 0.0 "
    "as a float (for example 6e-22136 or 2e-456) is rejected as "
    "`p-malformed`, so the row can neither count as a group nor "
    "meet the significance requirement, even when it is the "
    "strongest row in the pack. In v0.3.0 this removed the UK "
    "Biobank Lp(a) rows for rs10455872 and rs3798220. | LOW | Owner "
    "decision T-4 (v0.3.0 S1 triage): the existing `p-malformed` "
    "rule stands; it can only exclude evidence, never add it. | "
    "2026-11-23 | A candidate's replication outcome depends on an "
    "underflowed row, or the rule is changed to parse such values. "
    "|"
)

AL_049_ROW = (
    "| AL-049 | REL | The report does not state the direction of a "
    "trait association (whether the effect allele goes with higher "
    "or lower values); the direction is recorded only in "
    "docs/panel-curation.md: in the T1 `direction/meaning` and "
    "`rationale` cells and in the T4 `direction` column. | LOW | "
    "Owner decision D-6 (v0.3.0 S1): no direction wording is added "
    "to the report template. | 2026-11-23 | The owner wants the "
    "report to state direction, or a reader takes a trait finding "
    "to mean higher or lower values. |"
)

AL_050_ROW = (
    "| AL-050 | REL | Curated trait labels can be shared by more than one "
    "candidate: rs6544713 and rs11591147 share \"LDL cholesterol levels\", "
    "and rs2282679 and rs10741657 share \"25-hydroxyvitamin D levels\". "
    "The release panel carries one entry per label, so it reports no "
    "same-label pair. If a panel carries two entries with one label, the "
    "findings document reports a mixed-evidence contradiction as-is when "
    "their evidence differs and none when it is equal; it never "
    "reconciles them. | LOW | Owner decision D-5 (v0.3.0 S1): "
    "same-label pairs are accepted; the behavior is pinned by the "
    "synthetic two-entry test V030S3.same_label_pair_pins_behavior. | "
    "2026-11-23 | A panel carries two entries with one label, or the "
    "contradiction rule changes. |"
)

AL_051_ROW = (
    "| AL-051 | REL | The findings schema keeps schema_version 1.2.0 "
    "after it gained the optional effect_allele_is_reference property "
    "(present and true only when the curated effect allele is the "
    "reference allele). The change is additive: the current schema "
    "accepts older 1.2.0 findings, but an older strict copy of the 1.2.0 "
    "schema (additionalProperties false) rejects a findings document "
    "that carries the property, although both say 1.2.0. | LOW | Owner "
    "decision on review finding R150-F1 (2026-11-24): document only; "
    "schema_version is not bumped. | 2026-11-24 | A consumer validates "
    "findings with an older copy of the schema, or the findings schema "
    "changes again. |"
)

AL_052_ROW = (
    "| AL-052 | REL | The narration guard G3 in stage3/run.py rejects any "
    "claim that contains the word 'reference' and cites a covered_reference "
    "finding whose reference genotype is not provable. It therefore also "
    "rejects the accurate sentence 'This call does not establish the "
    "reference genotype.' and the stage falls back to the deterministic "
    "template prose for that finding. The behavior is fail-safe: no false "
    "claim is emitted, only template wording. | LOW | Owner decision on "
    "review finding R153-F1 (2026-11-24): accepted; G3 is not changed. | "
    "2026-11-24 | narration quality for covered_reference findings "
    "matters, or G3 is next changed (the reviewer's idea: reject "
    "affirmative false reference-genotype assertions instead of every "
    "mention of 'reference'). |"
)

AL_053_ROW = (
    "| AL-053 | S0 | The candidate finder (`suggest-targets`) can list a "
    "variant that a consumer array reports only as a rare, low-quality or "
    "unreliable call. With `--array-manifest` it keeps only rsIDs a public "
    "manifest names, but a manifest names probes, not call quality: rare "
    "variants called from array data have a high false-positive rate, so a "
    "candidate that passes every filter can still be wrong for a person who "
    "appears to carry it. Without a manifest the output says "
    "`array_content: unverified` and makes no assayability claim. The list "
    "is candidates for review, not findings. | LOW | Owner decision D-S0-2 "
    "(v0.5.0 S0): array relevance comes only from public content, never "
    "from a person's file or coverage. | 2026-11-28 | A candidate is "
    "curated from the list without the evidence capture, or array call "
    "quality becomes measurable from public data. |"
)

AL_054_ROW = (
    "| AL-054 | S0 | The candidate finder never resolves strand and never "
    "chooses an effect allele: every record has `effect_allele` left blank "
    "and carries the ClinVar reference and alternate alleles as printed. "
    "Palindromic sites (A/T and C/G) are excluded rather than resolved, so "
    "some real candidates are missing from the list. A person must curate "
    "the effect allele before the file can be used, and `build-panel` "
    "refuses the file while its `draft` marker is present. | LOW | Owner "
    "decision D-S0-4 (v0.5.0 S0): the output is a draft for a human, not a "
    "panel input. | 2026-11-28 | Strand and palindromic resolution are built "
    "(v0.5.0 S2), or someone removes the `draft` marker without checking "
    "the alleles. |"
)

AL_055_ROW = (
    "| AL-055 | S0 | The candidate finder's raw-like manifest refusal scans "
    "the manifest line by line, so a manifest whose first line is extremely "
    "long (megabytes, with no newline) is read in full before the finder "
    "refuses it. No hash is computed on a refused file, and the manifest is a "
    "local file the person running the command supplies. | LOW | Owner "
    "decision (v0.5.0 S0 review, 2026-11-28): accepted as a limit; the "
    "manifest reader is not changed. | 2026-11-28 | A line-length bound is "
    "added to the manifest reader, or a manifest can come from an untrusted "
    "source. |"
)

AL_056_ROW = (
    '| AL-056 | S1 | The S1 reference R12 checker removes a cited identifier '
    'from the scanned text when it matches the identifier grammar of its kind'
    '. A gene value that matches the gene-symbol grammar but is also a forbid'
    'den word written in capitals is therefore not flagged in a claim that re'
    'peats it in the same capitals: the grammar cannot tell a real symbol fro'
    'm such a word. Removal is case-sensitive, so ordinary prose is still sca'
    'nned, and the gene field is derived by code from public sources. | LOW |'
    ' Owner decision (v0.5.0 S1 confirm review, 2026-11-29): accepted as a li'
    'mit; S2 requires the cited gene to be a member of the curated gene regis'
    'try of the panel being built (a closed list), in addition to the grammar'
    '. | 2026-11-29 | S2 builds the production R12, or a gene value can come '
    'from a source other than the curated gene registry. |'
)

AL_057_ROW = (
    '| AL-057 | S2 | RC-4 supersedes AL-021 and AL-048. The release-panel checker parses a p-value cell with exact '
    'decimal arithmetic instead of binary floats: an underflowing value such as 6e-22136 parses and counts, and a '
    'value above 5e-8 in the seventeenth digit is no longer on the boundary. The five T4 rows the float parser '
    'dropped (a64204762, a87278698, a93377763, a93518615, a101329191) now count. The T1 claims for rs10455872 '
    '(single-study) and rs3798220 (no counted group) stay as recorded until the S3 curation decision, held by the '
    'pinned RC4_S3_PENDING map. The exponent of a p-value cell is limited to seven digits, so a longer exponent '
    'stays `p-malformed`. | LOW | Owner decisions D3, Q-14 and Q-1 (v0.5.0 S2 BUILD #4): the rule lands with its '
    'own tests and review, and T1 inclusion stays an S3 decision (RC-4.3). | 2026-12-01 | S3 re-curates rs10455872 '
    'and rs3798220 (the map is removed), or a source reports a p-value cell with an exponent of more than seven '
    'digits. |'
)

AL_058_ROW = (
    '| AL-058 | S2 | RC-1 supersedes AL-014. A palindromic (A/T or C/G) marker may be included or kept as a reserve'
    ' when the Strand resolution table of docs/panel-curation.md records the evidence side (the dbSNP and ClinVar a'
    'lleles agree, or the frequency rule with T-BAND 0.15, T-AGREE 0.10 and T-COMPLEMENT 0.30 compared as exact dec'
    'imals) and one `manifest:` or `doc:` data-side source. The checker verifies the presence and type of the data-'
    'side source, not what it says, and the panel build checks only what it can see (a palindromic SNP on chromosom'
    'e 1 to 22 holding the effect allele), not the table. No public data-side source is in the pack, so no palindro'
    'mic marker is resolved in this release and rs334, rs1799945 and rs11887534 stay excluded as `palindromic`. The'
    ' thresholds are owner-accepted proposals, and the gnomAD v2.1.1 groups are not the ancestry of the study. | LO'
    'W | Owner decisions D3, Q-8, Q-14 and Q-18 (v0.5.0 S2 BUILD #5): the rule lands as tooling with its own tests '
    'and review; curation stays an S3 decision. | 2026-12-02 | S3 curates a palindromic entry, a data-side source i'
    's captured, or a review finds that a cited data-side source does not state forward-strand reporting. |'
)

AL_059_ROW = (
    '| AL-059 | S2 | RC-2 supersedes AUTO-1 for chromosome X: an X marker may be included or kept as a reserve only'
    ' for the result types discussion_prompt and pgx_gene; Y, PAR and MT, and carrier, risk, trait and disease mark'
    'ers on X, stay excluded. The template words a new-type X result by the call: the single-copy frame only for a '
    'hemizygous call in an inferred male whose two letters agree, the autosome wording for het and hom_alt in an in'
    'ferred female, and the neutral frame otherwise. The sex inference (Y calls and X heterozygosity) can be wrong '
    'for a file with few X calls or a mosaic sample, and a wrong male inference with two equal letters gives the si'
    'ngle-copy frame. No X entry is curated in this release, and the annotator marks every X call in an inferred ma'
    'le hemizygous, as before. | LOW | Owner decisions D3 and Q-14 (v0.5.0 S2 BUILD #5): the rule lands with its ow'
    'n tests and review; curation stays an S3 decision. | 2026-12-02 | S3 curates an X entry (G6PD in the starting '
    'set), or a file with a wrong sex inference produces a single-copy claim. |'
)

AL_060_ROW = (
    '| AL-060 | S3 | DPYD coverage: the DPYD result tests two of the twenty-one CPIC no-function alleles, `*2A` (rs'
    '3918290) and `*13` (rs55886062). HapB3, c.2846A>T and copy-number changes are not tested, so a result with nei'
    'ther allele does not describe DPYD function; the report carries the `dpyd_coverage` caveat. | MEDIUM | Owner r'
    'uling D5 (v0.5.0 S3 BUILD #9, r231): accepted as a limit; DPYD stays a detection-only `single` gene (owner dec'
    'isions r223). | 2026-12-08 | A capture verifies another DPYD marker the array measures, or copy number becomes'
    ' assayable. |'
)

# pin move r239 item 1 (F12): the row states the caller's guarantee (owner approach for F12)
AL_061_ROW = (
    '| AL-061 | S3 | Superset alleles: some CPIC alleles carry exactly the tested letters of a staged allele plus p'
    'ositions the array does not test. CYP2C19 `*44`, `*45` and `*4` (by ambiguity code) share the `*17` letter at '
    'rs12248560; CYP2C9 `*35`, `*61` and `*92` share the `*2` letter and `*18` and `*68` the `*3` letter. Each gene'
    ' table lists them in `superset_alleles`, and the caller reads each as a consistent reading of its own, so a re'
    'sult with one of these letters detected never names the shared allele and never a phenotype term; other confir'
    'med alleles are still named. An allele or a term is named only when every consistent reading agrees on it. NUD'
    'T15 `*2` is reported as `*3`, because the pack gives `*2` no location; CYP2C19 `*3` and `*17` also need rs3758'
    '581, which is not tested. | LOW | Owner ruling D5 (v0.5.0 S3 BUILD #9, r231): accepted as a limit; owner rulin'
    'g on review finding F12 (r239): the caller names an allele or a term only when every compatible source diploty'
    'pe agrees on it. | 2026-12-08 | A capture adds the other defining positions to the tested markers, or T8 recor'
    'ds a term for a diplotype with a superset allele. |'
)

# pin move r239 items 6 and 7 (F8, owner ruling D1): the TPMT readings with rs1800462 unresolved
AL_062_ROW = (
    '| AL-062 | S3 | TPMT unphased and partial: the report never reads rs1800462 (`*2`), a palindromic marker whose'
    ' strand stays unresolved (owner ruling D1, r239), so every TPMT result is partial and gives no phenotype term,'
    ' and `*2` is never named. A genotype heterozygous at both rs1800460 and rs1142345 reads as `*1/*3A`, `*3B/*3C`'
    ' or `*2/*3A`, which have different CPIC terms; the array gives no phase, so the report gives the PGF-02u frame'
    ' with the thiopurines and names no allele. A result with no tested allele at both of those markers does not ex'
    'clude `*2`. | LOW | Owner ruling D5 (v0.5.0 S3 BUILD #9, r231): accepted as a limit; PGX-11 and PGX-20 PGF-02u'
    ' apply; owner ruling D1 on review r237 (r239): rs1800462 stays unresolved. | 2026-12-08 | Phased input becomes'
    ' available, the PGF-02u frame changes, or a public source states that every probe is on the forward strand of '
    'the stated build. |'
)

AL_063_ROW = (
    '| AL-063 | S3 | Other letters at a multi-allelic marker: a call with a letter other than the curated effect al'
    'lele at a multi-allelic marker (for example rs1142345 G, TPMT `*41`, no function) counts as no tested allele a'
    't that marker. | LOW | Owner ruling D5 (v0.5.0 S3 BUILD #9, r231): accepted as a limit; T7 holds one effect le'
    'tter per marker and allele. | 2026-12-08 | A second letter at a tested marker gets its own T7 row. |'
)

# pin move r239 item 6 (F8): the row states the exact partner comparison
AL_064_ROW = (
    '| AL-064 | S3 | Partner gene unknown: a two-gene CPIC medicine is judged only from its recommendation keys wit'
    'h the partner gene at `No Result`; the report uses no key that assumes a partner result. The medicine is named'
    " when every text of the gene's result key differs from the single normal text (PGX-3, ruling D3), even when ot"
    "her keys of the medicine depend on the partner's result. It is not named when either key has no usable text, t"
    'he normal key has more than one text, or a text of the result key equals the normal text. Medicines keyed with'
    ' CYP2D6 or HLA-B are never named (ruling D2). | LOW | Owner rulings D3 and D5 (v0.5.0 S3 BUILD #9, r231): acce'
    'pted as a limit; the report never combines genes (PGX-13). | 2026-12-08 | The report combines genes, or CPIC c'
    'hanges the partner keys. |'
)

# pin move r243 (owner answer "accept all", 2026-12-08): the S3 close appends AL-065 to AL-068; the row texts are those of the fix r240 report, item 8
AL_065_ROW = (
    '| AL-065 | S3 | Population of the PiZ prompt: the staged SERPINA1 PiZ prompt rests on recommendation 1g of the'
    ' Alpha-1 Foundation record, which concerns confirming a positive diagnostic test in symptomatic individuals. A'
    ' reader of an array file has unknown symptoms and an array result; the prompt is a question to bring to a doct'
    'or, always with the sentence that the report cannot say whether it applies. | LOW | Owner decision r223 answer'
    ' 5 and the owner answer on F10 (2026-12-08): the prompt stays included with this limit. | 2026-12-08 | A revie'
    'wer or the owner judges the population does not cover an array result (one T1 row, the staged entry and its re'
    'gistry rows change; reason `guideline-not-population`). |'
)

# pin move r243: AL-066, the LPA guideline sentence the pack does not pin
AL_066_ROW = (
    '| AL-066 | S3 | The Lp(a) guideline page advises against genetic testing for Lp(a); that sentence lies outside'
    ' the excerpt the pack hashes, so the pack does not pin it. The LPA prompt never names a genetic test because i'
    'ts topic phrase is the blood test and the S3B10R, S3B10A and S3B10W gates forbid genetic wording. | LOW | Owne'
    'r decision r223 answer 6 (prompt route); DP-15. | 2026-12-08 | The prompt text or topic phrase changes, or the'
    ' excerpt is re-hashed to include the sentence. |'
)

# pin move r243: AL-067, the stale T4 rows of the closed LPA trait route
AL_067_ROW = (
    '| AL-067 | S3 | Stale T4 rows of a closed route: the four T4 rows of rs10455872 stay in the document as unused'
    ' evidence of the trait route that DP-4 closes in favor of the prompt; the prompt row keeps the trait label so '
    'their counted claims still evaluate. (BUILD #10 proposal AL-068.) | LOW | DP-4 one marker, one route (r223 ans'
    "wer 6). | 2026-12-08 | The T4 rows are removed or the prompt row's label changes. |"
)

# pin move r243: AL-068, the vendor strand record (T9)
AL_068_ROW = (
    '| AL-068 | S3 | Vendor strand record (the r239 proposal for owner ruling D1, text unchanged): the one public d'
    'ata-side source in the packs (T9, `doc:vendor-raw-data-strand`) states a forward-strand, build GRCh37 conventi'
    'on for the raw-data SNP calls, with no chip version, date or exception list; it does not establish that every '
    'probe is on the forward strand, so it resolves no palindromic marker (RC-1 (B)). TPMT rs1800462 stays unresolv'
    'ed and is never read, so TPMT `*2` is not callable and every TPMT result is partial; HBB rs334 stays excluded '
    '`palindromic` for the same reason. | LOW | Owner ruling D1 on review r237 (2026-12-08). | 2026-12-08 | A publi'
    'c source states that every probe is on the forward strand of the stated build, or a manifest of the array vers'
    'ion is captured. |'
)


# pin move r266 item 6 (owner answer "Approve all.", 2026-12-09): the release verification appends AL-069 to AL-071; the row texts are
# those of the decision file of the S4 code review, in the seven-column form of the register, severity LOW, dated 2026-12-09
AL_069_ROW = (
    '| AL-069 | S4 | The shipped carrier sentence for two copies of a carrier entry\'s effect allele reads "(carrier status refers to one copy; this report does not diagnose <condition>)" (reproduced for CFTR rs113993960, confirm review r242, finding N1). It is a negative disclaimer, the repository\'s intended safety wording, and agrees with the Limitations line "no result is a diagnosis". The DP-21 diagnosis pattern (DPF-N-01) and R12 apply to the two new result types only (WR-1, DP-30), so the existing carrier, association and trait templates keep their negation unchanged. | LOW | Owner decision D-2 (2026-12-08): keep the shipped sentence and record the reading; a rewording would move every two-copy carrier claim and the DP-30 byte identity of the nine findings. | 2026-12-09 | The wording rules are extended to the existing result types, a reviewer reads a negative disclaimer as diagnosis wording, or the carrier template is reworded. |'
)
AL_070_ROW = (
    '| AL-070 | S4 | In a report IR built outside the pipeline, a claim of the Summary section that cites a discussion-prompt or pharmacogenomic finding is neither compared with a closed frame nor scanned by R12; the pipeline removes every model-written claim that cites such a finding before validation, and the template Summary claims are code-built counts. | LOW | Owner decision (2026-12-09): accepted. | 2026-12-09 | A route lets a model-written Summary claim reach validation, or the Summary is built from free text. |'
)
AL_071_ROW = (
    '| AL-071 | S4 | The PGX-5 shape check is a checker for the subset of JSON Schema that the `pgx` definition of schema 1.3.0 uses (type, enum, const, pattern, maxLength, minimum, maximum, minItems, uniqueItems, items, required, properties, additionalProperties, anyOf, allOf, local $ref). A schema change that adds another keyword to that definition stops the template, the routes and the validator with a SchemaSubsetError (a loud error, not a refusal of a finding) until the checker implements it; it is never ignored. The check covers the shape and the values of the object, not the agreement of `pgx.gene` with the gene of the finding. Two rules are stricter than the schema by design: a count is an integer, never a float, and `measured_count` does not exceed `defining_total`. A hand-edited findings document is outside the supported inputs; this is hardening scope, not a data-integrity guarantee. | LOW | Owner decision (2026-12-09, option A). | 2026-12-09 | The `pgx` definition gains a keyword, or jsonschema becomes a required dependency. |'
)

# pin move v0.6.0 S5b (owner decisions G1, G2, G4, G6 to G10): the release records append AL-072 to AL-088; the row
# texts are the approved ones, byte for byte
AL_072_ROW = (
    '| AL-072 | S2 | Six of the twelve single-marker findings of the shipped panel get no frequency sentence when they are detected. rs6025 and rs10741657 have no frequency record. rs1799963 and rs180177314 have a record, but the capture of gnomAD v2.1.1 found each in only one of the two datasets, so the panel carries no `frequency` field for them (docs/report-content.md, RD-26). The two discussion prompts, rs10455872 and rs28929474, get no frequency sentence by decision. A pharmacogenomic gene result never gets one. The report prints nothing in place of the sentence. | LOW | Owner decisions C2 and C6 (2026-12-22) and E6 (2026-12-24): no sentence rather than one from counts that are not comparable. | 2026-12-24 | A later capture holds comparable counts for one of these entries, or a reader takes a missing frequency sentence to mean that the allele is rare or that it is common. |'
)
AL_073_ROW = (
    '| AL-073 | S2 | rs1799807 (Deficiency of butyrylcholinesterase) has no explanation text: its only captured support is a ClinVar record, whose id form a content field does not accept. A report shows the finding without an explanation sentence. | LOW | Owner decisions E6 and E8 (2026-12-24). | 2026-12-24 | A source with an accepted id form is captured for the condition, or the id forms of a content field change. |'
)
AL_074_ROW = (
    '| AL-074 | S1 | Two older limits concern finding identifiers. When finding identifiers are not all text, the report validator can stop with a TypeError. Messages for rules R12, R2 and R7 can include an identifier supplied in the input. Such an identifier can also appear in a repair request to the model. | LOW | Owner decision D16 (2026-12-23) leaves both limits in place for this release. | 2026-12-23 | A findings document from outside the pipeline is checked, or model narration is used with identifiers that contain private text. |'
)
AL_075_ROW = (
    '| AL-075 | S1 | The sentence check of an explanation text reads a period inside a dotted abbreviation as no sentence end, but a capital letter right after the abbreviation still counts as the start of a new sentence. A valid text with a dotted abbreviation before a capitalized word is counted as one sentence more and can be refused. The check fails closed, and no approved text has this form. | LOW | Owner decision D18 (2026-12-23). | 2026-12-23 | A curated text needs a dotted abbreviation before a capitalized word. |'
)
AL_076_ROW = (
    "| AL-076 | S1 | The panel build refuses approved content for a marker that the merge map renames, in either direction. The refusal covers the content of a marker, not a gene-level explanation: a gene explanation is keyed by the gene symbol and stays when one of the gene's markers is renamed. | LOW | Owner decision D18 (2026-12-23). | 2026-12-23 | A merge map renames a marker of a pharmacogenomic gene. |"
)
AL_077_ROW = (
    "| AL-077 | S1 | Two observations beside the S1 fix round (report r332) are not fixed. The loader of the approved content list refuses a key value that is not text, with the build's own message. The check of content that a build input already carries (`check_preloaded` in tools/content.py) does not: when it is given a list object directly, without the loader, and an rsID in it is written as a list, it ends in a TypeError, a loud stop without the build's message. At r332 no test covered one explanation object shared by two genes. | LOW | Owner decision D20 (2026-12-23). | 2026-12-23 | Code passes a content list to that check without the loader, or the code of the untested case changes. |"
)
AL_078_ROW = (
    '| AL-078 | S3 | A model reply with reserved content is discarded whole, with no repair request (docs/report-content.md, RD-79). One form is not recognized: a reply that is not valid JSON and whose `field_path` value holds a reserved field name followed at once by a line break. Such a reply is not accepted as report text; it fails the ordinary parse, and the model gets a repair request. Model narration is outside the verified scope (AL-016). | LOW | Owner decision P10 (2026-12-24). | 2026-12-24 | Model narration enters the verified scope, or the reserved-content check is changed. |'
)
AL_079_ROW = (
    '| AL-079 | S3 | Four print forms of model-written narration in the Markdown report are not handled. Markdown block syntax in a narrated claim can detach its marker or its details. In the inline layout of a legacy-format document a narrated claim with a blank line leaves its tags outside the list item. A later claim line that starts with a tab prints in an unintended way, and so does a claim that is all indented code. A template report has none of these forms, and model narration is outside the verified scope (AL-016). | LOW | Owner decision P15 (2026-12-25). | 2026-12-25 | Model narration enters the verified scope. |'
)
AL_080_ROW = (
    '| AL-080 | S3 | No gate pins, word for word, the approved wording of docs/getting-started.md about the list of detected results and the new sentences. tests/test_report_html.py checks a few phrases of the guide about the page; a later edit of the other prose fails no check. | LOW | Owner decision P15 (2026-12-25). | 2026-12-25 | The guide is edited after the release. |'
)
AL_081_ROW = (
    '| AL-081 | S4 | `run` publishes `report.html` first and then writes `report.md`, `report.ir.json` and `report.run.json`, one after the other. If one of those writes fails after the page is published, the run ends with an error and the new page stays in the output directory. Beside it, each of the three files can be absent, partly written or complete, and with `--force` a file of the earlier run can remain. | LOW | Owner decision F3 (2026-12-25). | 2026-12-25 | A reader opens a page or a report file that a failed run left behind, or the report files are written as one set. |'
)
AL_082_ROW = (
    "| AL-082 | S4 | The page links a gnomAD address only when the address is among the finding's references and its chromosome equals the finding's chromosome. The position and the two letters of the address are checked for their form only, not against the finding. The references are generated by code, not read from the raw file. | LOW | Owner decision F16 (2026-12-26): as the plan asks. | 2026-12-26 | A findings document from outside the pipeline is rendered, or the reference links stop being generated by code. |"
)
AL_083_ROW = (
    "| AL-083 | S4 | The self-check of the page (docs/report-content.md, RD-67) makes two comparisons. The text of each row of the page is compared with its expected text after each run of white space is collapsed to one space, so two words joined into one are still reported. The Markdown rebuilt from the page's blocks is compared with the Markdown report after all white space is removed from both, so in that comparison a difference that is only white space is not reported. | LOW | Owner decision F16 (2026-12-26): by design. | 2026-12-26 | White space carries meaning in a report line. |"
)
AL_084_ROW = (
    '| AL-084 | S4 | With `--force`, `run` replaces `report.html` by a new file of mode 0600, but writes `findings.json`, `report.md`, `report.ir.json` and `report.run.json` into the existing files, which keep the mode they had: an existing file of mode 0644 stays 0644. A file that `run` newly creates is mode 0600. docs/owner-checkpoint.md says so. | MEDIUM | Owner decision F16 (2026-12-26): the sentence is corrected. The behavior is older than v0.6.0, and the mode and overwrite behavior of the four older files may not change in this release (docs/report-content.md, RD-81). | 2026-12-26 | A user reruns with `--force` over output whose modes were widened, in a directory that others can read. |'
)
AL_085_ROW = (
    '| AL-085 | S4 | The standalone `narrate` command writes `report.md`, `report.ir.json` and `report.run.json` with the ordinary file writer: a new file gets the mode the umask gives, an existing file is overwritten, and a symbolic link at the output name is followed. Before writing, `run` checks for existing output and refuses it unless `--force` was given. It also checks for a symbolic link at an output name and refuses it, with or without `--force`, and it sets the umask so that a file it newly creates is mode 0600 (an existing file keeps its mode, AL-084). These are checks made before the write. `findings.json` and the three report files are written with the ordinary writer, not created exclusively as `report.html` is without `--force`, so a file or a link that appears at one of their names after the checks is overwritten or followed without notice. | MEDIUM | Older than v0.6.0; found in the S4 reviews; not changed in this release (docs/report-content.md, RD-81). | 2026-12-26 | `narrate` is used on a real findings file with `-o` in a shared directory, or another process can place a file or a link in the output directory during a run. |'
)
AL_086_ROW = (
    '| AL-086 | REL | Supersedes AL-049 from v0.6.0 on. The direction of a trait association is no longer recorded only in docs/panel-curation.md: for rs11591147 (T, lower) and rs10741657 (A, higher) it is also in the approved content list, in the shipped panel and in the findings document, whatever the call state. A report states it (docs/report-content.md, RD-10 to RD-15) only for such a finding in state `detected`, and only where the result sections are written by code (the template report, and a skeleton report) from a release-format document. The sentence gives no amount and no per-copy claim. In any other state, for a trait entry without an approved direction, in a report of a legacy-format document and in an accepted full-mode report there is no direction sentence written by code; the model\'s own prose can still state a direction. AL-049 stays as recorded. | LOW | Owner decision O3 (2026-12-22), which supersedes decision D-6 of the v0.3.0 plan; the directions are owner decision E5 (2026-12-24). | 2026-12-22 | A trait entry is added without an approved direction, or a reader takes the direction as a statement about their own value. |'
)
AL_087_ROW = (
    "| AL-087 | S4 | `report.md` is written in the effective default text encoding of Python (the encoding of the system's locale, or UTF-8 when Python runs in UTF-8 mode), not always in UTF-8, so its bytes can differ between systems. `report.html` is always UTF-8, and `report.ir.json` and `report.run.json` hold ASCII only. A report text that this encoding cannot store is refused on every route before a report file is opened (exit 1, one message). The fixed text of the template report holds one character outside ASCII, the middle dot; the labels it copies from the input file can hold others. | LOW | Owner decision F8 (2026-12-25): the refusal is the fix; the encoding of the writer is not changed in a release verification. | 2026-12-26 | A report is written where the effective default text encoding is not UTF-8, or the report.md files of two systems are compared byte for byte. |"
)
AL_088_ROW = (
    '| AL-088 | S5 | When Python runs in UTF-8 mode with the default-encoding warning enabled and only the warning about `locale.getpreferredencoding` is turned into an error, the encoding check before a report is written makes `narrate` stop with exit code 1 and write no report, where it wrote one before. | LOW | Needs developer diagnostic settings; nothing is lost or truncated. | 2026-12-26 | Python warnings are turned into errors in a supported setup. |'
)
# pin move v0.6.0 S5 (owner decision G25): AL-089, byte for byte
AL_089_ROW = (
    '| AL-089 | S5 | The check that keeps the current documents worded as a release candidate is a text scan. It refuses the plain ways of announcing v0.6.0 that it lists; some other wordings of such a claim pass (words between the verb and the version, a line with no version, link or underscore markup, other verbs or adverbs), and it can refuse a true sentence that denies a release in a form it does not read. | LOW | Owner decisions G23 and G24: a text scan cannot read every wording. | 2026-12-27 | A status sentence is written by hand before the tag, or the check is reused for a later release. |'
)

# pin move v0.7.0 S0: AL-090, byte for byte
AL_090_ROW = (
    "| AL-090 | S0 (v0.7.0) | D4: in an accepted full-mode or skeleton report, model-written trait prose can imply ancestry. Code adds the ancestry caveat; this run adds no semantic inference check. | CRITICAL | The v0.7.0 run excludes model-narration work (owner decision D4). | 2026-12-29 | A full-mode or skeleton report states or suggests where the reader's ancestors came from, or narration work is taken up. |")
# pin move v0.7.0 S0: AL-091, byte for byte
AL_091_ROW = (
    '| AL-091 | S0 (v0.7.0) | D5: a standalone check cannot detect that the medicine index was removed by hand from a stored report. | MEDIUM | A check that does not know the route cannot tell such a report from one of an earlier release (owner decision D5). | 2026-12-29 | A stored report is used as evidence of which medicines its gene results name, or the report gains a version marker. |')
# pin move v0.7.0 S0: AL-092, byte for byte
AL_092_ROW = (
    '| AL-092 | S0 (v0.7.0) | D6: a gene claim can name a medicine whose CPIC pair it does not cite, because `prompt.source_ids` holds at most four gene-level pairs. The medicine index cites no pair. | HIGH | Not fixed in this run; the named medicines come from the code registry of PGX-3 (owner decision D6). | 2026-12-29 | A reader or a tool takes the cited pairs as the evidence for each named medicine. |')
# pin move v0.7.0 S0: AL-093, byte for byte
AL_093_ROW = (
    "| AL-093 | S0 (v0.7.0) | E2: a findings file edited by hand can make a gene claim print another gene's medicine, any registered medicine (`pgf_02u_text` in tools/prompts.py), and the medicine index copies it. | HIGH | Not fixed in this run; the index copies the names as the gene claim prints them (owner decision E2). | 2026-12-29 | A findings file from outside the pipeline is narrated, or the gene claim gains a check of its medicines. |")
# pin move v0.7.0 S1 (owner accepted S1-F02, 2026-12-31): AL-094, byte for byte
AL_094_ROW = (
    '| AL-094 | S1 (v0.7.0) | S1-F02: no record shows that the addresses of three manually saved CPIC terms pages were checked before the save; they were checked when the files were registered. | LOW | The check cannot be made after the fact. The same addresses had passed the check for scripted requests, and no evidence content is affected. | 2026-12-31 | A later run relies on the capture log to prove that every manual save was checked first. |'
)

# pin move v0.7.0 S2: AL-095, byte for byte
AL_095_ROW = (
    "| AL-095 | S2 (v0.7.0) | A condition or trait name is matched when it appears inside a longer name, so a study of another measure can count as the label in a capture or a ClinVar match. | LOW | The trait matcher and the alias file stay unchanged in this run (owner decision D9). The replication checker uses exact or alias equality. | 2026-12-31 | A captured or matched record of another measure decides an entry's eligibility. |"
)

# pin move v0.7.0 S2: AL-096, byte for byte
AL_096_ROW = (
    "| AL-096 | S2 (v0.7.0) | A negated phrase such as 'non-red hair' matches the label it negates. | LOW | The trait matcher and the alias file stay unchanged in this run (owner decision D9). | 2026-12-31 | A label with a negated form is curated from a matched record. |"
)

# pin move v0.7.0 S2: AL-097, byte for byte
AL_097_ROW = (
    "| AL-097 | S2 (v0.7.0) | Earlier trait rows marked verified from the dbSNP record alone were not checked again against the per-row rule. | MEDIUM | The per-row orientation rule applies to the ten markers that S2 adjudicates; the shipped trait rs11591147 and the excluded rs2282679, rs6544713 and rs6795970 would not pass it, and changing a shipped entry's evidence is outside S2. | 2026-12-31 | A shipped trait entry's evidence is curated again, or the rule is applied to the whole trait table. |"
)

# pin move v0.7.0 S3: AL-098 and AL-099, byte for byte
AL_098_ROW = (
    '| AL-098 | S3 (v0.7.0) | In an accepted full-mode or skeleton report, model-written text can reword a carrier result, two copies included, so that it reads as a diagnosis. The code-owned routes are not affected. This run excludes model-narration work. | CRITICAL | No narration change (owner answer to F01). | 2026-12-31 | Narration work is taken up, or model narration is enabled for a real file. |'
)
AL_099_ROW = (
    '| AL-099 | S3 (v0.7.0) | The carrier confirmation caution is printed once per section, including where the section cites several results. Its singular wording may leave the reader unsure which result it qualifies. | LOW | The caution words are kept (owner answer to NQ1). | 2026-12-31 | Caveats move to individual results. |'
)

# pin move v0.7.0 S4: AL-100 and AL-101, byte for byte
AL_100_ROW = (
    '| AL-100 | S4 (v0.7.0) | A section with `caveat_ids` set to null raises TypeError when it reaches section validation, including a stored report and a non-discarded full-mode reply. On `narrate`, this exception occurs before report files are written. | LOW | v0.6.0 does the same; owner decision of 2027-01-01. It fails closed. | 2027-01-01 | A report from outside the pipeline is validated, or model narration is brought into the verified scope. |'
)
AL_101_ROW = (
    "| AL-101 | S4 (v0.7.0) | In a section whose caveat list is otherwise valid, repeated ids such as `array_limits`, or `rare_ppv` when supported by that section's findings, can pass validation and print once per occurrence. Repetition of `array_confirm`, `ancestry_frequency`, `vkorc1_scope` or `frequency_scope` is refused by the applicable checks. The detected-results and medicine-index lists are compared as a whole where those sections are permitted. | LOW | Owner decision of 2027-01-01. A repeated line adds no claim. | 2027-01-01 | A report from outside the pipeline is rendered, or a caveat's count comes to carry meaning. |"
)

APPENDED_ROWS = {"AL-031": AL_031_ROW, "AL-032": AL_032_ROW,
                 "AL-033": AL_033_ROW,
                 "AL-034": AL_034_ROW,
                 "AL-035": AL_035_ROW,
                 "AL-036": AL_036_ROW,
                 "AL-037": AL_037_ROW,
                 "AL-038": AL_038_ROW,
                 "AL-039": AL_039_ROW,
                 "AL-040": AL_040_ROW,
                 "AL-041": AL_041_ROW,
                 "AL-042": AL_042_ROW,
                 "AL-043": AL_043_ROW,
                 "AL-044": AL_044_ROW,
                 "AL-045": AL_045_ROW,
                 "AL-046": AL_046_ROW,
                 "AL-047": AL_047_ROW,
                 "AL-048": AL_048_ROW,
                 "AL-049": AL_049_ROW,
                 "AL-050": AL_050_ROW,
                 "AL-051": AL_051_ROW,
                 "AL-052": AL_052_ROW,
                 "AL-053": AL_053_ROW,
                 "AL-054": AL_054_ROW,
                 "AL-055": AL_055_ROW,
                 "AL-056": AL_056_ROW,
                 "AL-057": AL_057_ROW,
                 "AL-058": AL_058_ROW,
                 "AL-059": AL_059_ROW,
                 # pin move r232 item D (owner ruling D5): the five S3 rows AL-060 to AL-064 follow AL-059
                 "AL-060": AL_060_ROW,
                 "AL-061": AL_061_ROW,
                 "AL-062": AL_062_ROW,
                 "AL-063": AL_063_ROW,
                 "AL-064": AL_064_ROW,
                 # pin move r243: the S3 close appends AL-065 to AL-068 after AL-064
                 "AL-065": AL_065_ROW,
                 "AL-066": AL_066_ROW,
                 "AL-067": AL_067_ROW,
                 "AL-068": AL_068_ROW,
                 # pin move r266 item 6: the release verification appends AL-069 to AL-071 after AL-068
                 "AL-069": AL_069_ROW,
                 "AL-070": AL_070_ROW,
                 "AL-071": AL_071_ROW,
                 # pin move v0.6.0 S5b: AL-072 to AL-088 after AL-071
                 "AL-072": AL_072_ROW,
                 "AL-073": AL_073_ROW,
                 "AL-074": AL_074_ROW,
                 "AL-075": AL_075_ROW,
                 "AL-076": AL_076_ROW,
                 "AL-077": AL_077_ROW,
                 "AL-078": AL_078_ROW,
                 "AL-079": AL_079_ROW,
                 "AL-080": AL_080_ROW,
                 "AL-081": AL_081_ROW,
                 "AL-082": AL_082_ROW,
                 "AL-083": AL_083_ROW,
                 "AL-084": AL_084_ROW,
                 "AL-085": AL_085_ROW,
                 "AL-086": AL_086_ROW,
                 "AL-087": AL_087_ROW,
                 "AL-088": AL_088_ROW,
                 # pin move v0.6.0 S5 (owner decision G25): AL-089 after AL-088
                 "AL-089": AL_089_ROW,
                 # pin move v0.7.0 S0: AL-090 to AL-093 after AL-089
                 "AL-090": AL_090_ROW, "AL-091": AL_091_ROW, "AL-092": AL_092_ROW, "AL-093": AL_093_ROW,
                 # pin move v0.7.0 S1 (owner accepted S1-F02, 2026-12-31): AL-094 after AL-093
                 "AL-094": AL_094_ROW,
                 # pin move v0.7.0 S2: AL-095 to AL-097 after AL-094
                 "AL-095": AL_095_ROW, "AL-096": AL_096_ROW, "AL-097": AL_097_ROW,
                 # pin move v0.7.0 S3: AL-098 and AL-099 after AL-097
                 "AL-098": AL_098_ROW, "AL-099": AL_099_ROW,
                 # pin move v0.7.0 S4: AL-100 and AL-101 after AL-099
                 "AL-100": AL_100_ROW, "AL-101": AL_101_ROW}
NARRATION_NOT_VERIFIED = "not verified against a live model"
FAILURE_EXAMPLE = (
    "template IR failed validation (bug):",
    "  R1: s_summary/cl_summary_coverage: number '42' not found in any cited "
    "field (invented value?)",
)


def _readme_opening():
    text = _read(README)
    return _flat(text[:text.index("> **Not medical advice.**")])


def _r6_readme_opening_template_first():
    flat = _readme_opening()
    for phrase in ("fixed templates", "no language model", "optional narration",
                   NARRATION_NOT_VERIFIED):
        _require("README opening lacks %r" % phrase, phrase in flat)
    _require("README opening names narration before the template path",
             flat.index("fixed templates") < flat.index("optional narration"))
    _require("README opening still presents the local model as the default",
             "by default a **local** model" not in flat)
    return True


def _r6_pick_your_path_says_template_only_once():
    sec = _flat(_section(_read(README), README_PATHS_HEADING))
    for phrase in ("uses `--template-only`", "needs Ollama or a language model"):
        _require("Pick your path lacks %r" % phrase, phrase in sec)
    _require("the statement is made once", sec.count("uses `--template-only`") == 1)
    return True


def _r6_readme_how_it_works_marks_the_template_path():
    sec = _flat(_section(_read(README), "How it works"))
    _require("diagram footnote missing",
             "`--template-only` skips the `[LLM]` box" in sec)
    _require("Stage 3 still described as local by default without a caveat",
             "Stage 3 is local by default" not in sec)
    _require("How it works lacks the not-verified statement",
             NARRATION_NOT_VERIFIED in sec)
    return True


def _r6_getting_started_says_template_only_and_not_verified():
    text = _read(GETTING_STARTED)
    what = _flat(_section(text, "What this tool does and does not do"))
    for phrase in ("fixed templates", "no language model", "uses `--template-only`"):
        _require("what-it-does section lacks %r" % phrase, phrase in what)
    prereq = _flat(_section(text, "Prerequisites"))
    _require("prerequisites lack the not-verified statement",
             NARRATION_NOT_VERIFIED in prereq)
    _require("prerequisites do not say nothing needs Ollama",
             "Nothing in this guide needs it" in prereq)
    return True


def _r6_used_fallback_explained():
    sec = _flat(_section(_read(GETTING_STARTED), "Reading the report"))
    for phrase in ("report.run.json", '"used_fallback": true', "--template-only",
                   "does not mean that anything failed"):
        _require("Reading the report lacks %r" % phrase, phrase in sec)
    return True


def _template_failure_item():
    trouble = _section(_read(GETTING_STARTED), "Troubleshooting and exit codes")
    for item in re.split(r"\n(?=- \*\*)", trouble):
        if "template IR failed validation (bug)" in item:
            return item
    _require("troubleshooting has no item for the template validation message", False)


def _r6_template_failure_troubleshooting():
    item = _template_failure_item()
    flat = _flat(item)
    _require("the item is not headed by the message name",
             item.lstrip().startswith("- **`template IR failed validation (bug)`"))
    for phrase in ("template IR failed validation (bug)", "a bug in the tool",
                   "not in your file", "violation lines", "rule code", "exit code 1"):
        _require("template-failure item lacks %r" % phrase, phrase in flat)
    for sentence in re.split(r"(?<=[.!?])\s+", flat):
        for name in ("findings.json", "raw file", "report.md"):
            if name in sentence:
                _require("a sentence naming %s must forbid sharing it: %r" % (
                    name, sentence), "never" in sentence.lower())
    return True


def _r6_template_failure_example_is_real():
    item = _template_failure_item()
    blocks = [b for b in _fences(item) if b[0] == "text"]
    _require("template-failure item has a text example block", blocks)
    import textwrap
    shown = tuple(textwrap.dedent("\n".join(blocks[0][1])).split("\n"))
    _require("example is not the documented lines", shown == FAILURE_EXAMPLE)
    import snp_insights.cli as cli
    stage3 = cli._tool_module("run")
    real = stage3.template_ir

    def broken(findings, findings_hash):
        ir = real(findings, findings_hash)
        for sec in ir["sections"]:
            for claim in sec["claims"]:
                if claim["claim_id"] == "cl_summary_coverage":
                    claim["text"] = "The array covers 42% of the genome."
        return ir

    cwd = os.getcwd()
    with tempfile.TemporaryDirectory() as tmp:
        try:
            os.chdir(ROOT)
            stage3.template_ir = broken
            code, _, err = _cli(["run", RAW_FIXTURE, "data/targets.release-panel.json",
                                 "--out-dir", os.path.join(tmp, "o"), "--template-only"])
        finally:
            stage3.template_ir = real
            os.chdir(cwd)
    _require("deliberately broken template exits %s, want 1" % code, code == 1)
    lines = err.split("\n")
    for line in FAILURE_EXAMPLE:
        _require("real output lacks the documented line %r" % line, line in lines)
    return True


def _r6_accepted_limits_al031_al032_verbatim():
    text = _read(LIMITS)
    found = _rows(text, set(APPENDED_ROWS))
    _require("AL-031..AL-101 all present", sorted(found) == sorted(APPENDED_ROWS))
    for rid, row in APPENDED_ROWS.items():
        _require("%s differs from the approved text" % rid, found[rid] == row)
        _require("%s appears once" % rid, text.count(row) == 1)
    order = [l[2:8] for l in text.split("\n") if re.match(r"\| AL-\d{3} \|", l)]
    tail = len(APPENDED_ROWS)
    _require("AL-031 starts the appended rows, which end the register in order at AL-101",
             order == sorted(order) and order[-tail:] == sorted(APPENDED_ROWS)
             and order[-tail:][:2] == ["AL-031", "AL-032"])
    _require("AL-030 sits directly before AL-031", order[-tail - 1] == "AL-030")
    # pin move (RC-0.5, Q-14, S2 BUILD #5): AL-058 (RC-1) and AL-059 (RC-2) follow AL-057
    # pin move r232 item D (owner ruling D5): AL-060 to AL-064 (S3) follow AL-059
    # pin move r243: AL-065 to AL-068 (the S3 close) follow AL-064
    # pin move r266 item 6: AL-069 to AL-071 (S4) follow AL-068
    # pin move v0.6.0 S5b: AL-072 to AL-088 follow AL-071
    # pin move v0.6.0 S5 (owner decision G25): AL-089 follows AL-088
    # pin move v0.7.0 S0: AL-090 to AL-093 follow AL-089
    # pin move v0.7.0 S1 (owner accepted S1-F02, 2026-12-31): AL-094 follows AL-093
    # pin move v0.7.0 S2: AL-095 to AL-097 follow AL-094, so every index from the end moves by three
    # pin move v0.7.0 S4: AL-100 and AL-101 follow AL-099, so every index from the end moves by two
    _require("AL-055 to AL-101 end the register in order (RC-0.5, Q-14, ruling D5, r243, r266, v0.6.0 S5b, G25)",
             order[-47:] == ["AL-055", "AL-056", "AL-057", "AL-058", "AL-059",
                             "AL-060", "AL-061", "AL-062", "AL-063", "AL-064",
                             "AL-065", "AL-066", "AL-067", "AL-068", "AL-069", "AL-070", "AL-071",
                             "AL-072", "AL-073", "AL-074", "AL-075", "AL-076", "AL-077", "AL-078", "AL-079", "AL-080", "AL-081", "AL-082", "AL-083", "AL-084", "AL-085", "AL-086", "AL-087", "AL-088", "AL-089",
                             "AL-090", "AL-091", "AL-092", "AL-093", "AL-094", "AL-095", "AL-096", "AL-097",
                             "AL-098", "AL-099", "AL-100", "AL-101"])
    # pin move v0.7.0 S3: AL-098 and AL-099 follow AL-097, so every index from the end moves by two
    _require("AL-068 is followed by AL-069 to AL-101 and nothing follows the AL-101 row",
             "".join(APPENDED_ROWS["AL-%03d" % n] + "\n" for n in range(68, 102)) == text[text.index(AL_068_ROW):])
    return True


# ------------------------------------- S3B: panel counts, multi-allelic, Rev 4

RELEASE_PANEL = os.path.join(ROOT, "data", "targets.release-panel.json")
LOOP_SPEC = os.path.join(DOCS, "loop-spec.md")
# Pins computed on the base commit 6f8c478 (before ticket S3-B); Rev 4 is appended.
LOOP_SPEC_BASE_BYTES = 37065
LOOP_SPEC_BASE_SHA256 = "866725cc1423704b7a1debe046c324dc33d60f7ca225ead5c9f14c1088502a95"
# Owner decision D-1 (r103): the Limitations panel sentence carries no count.
PANEL_LIMITATION = ("The release uses a small public panel; the Summary counts "
                    "its markers by kind.")
# pin move r255 item 7: a compound count word (twenty-four) is one word, not "four"
COUNT_WORD = (r"\b(twenty-(?:one|two|three|four|five|six|seven|eight|nine)|"
              r"no|zero|one|two|three|four|five|six|seven|eight|nine|ten|"
              r"eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|"
              r"eighteen|nineteen|twenty|\d+)")
MULTI_ALLELIC_NOTE = ("; multi-allelic site (dbSNP alternates {alts}): criteria 1 "
                      "and 4 are read for the reference/effect pair (D8)")


def _release_panel_variants():
    import json
    with open(RELEASE_PANEL, encoding="utf-8") as fh:
        return json.load(fh)["variants"]


def _release_panel_genes():
    import json
    with open(RELEASE_PANEL, encoding="utf-8") as fh:
        return json.load(fh).get("pgx_genes") or {}


def _panel_counts():
    """Entries in the release panel, by kind, as the docs must state them."""
    kinds = [v["result_type"] for v in _release_panel_variants()]
    counts = {
        "total": len(kinds),
        "carrier": kinds.count("carrier_status"),
        "risk": kinds.count("risk_association"),
        "trait": kinds.count("trait"),
        # pin move r255 item 7: the merged panel also holds prompt and pharmacogenomics entries
        "prompt": kinds.count("discussion_prompt"),
        "pgx": kinds.count("pgx_gene"),
        "genes": len(_release_panel_genes()),
    }
    counts["health"] = counts["carrier"] + counts["risk"]
    _require("panel has an entry of an unknown kind",
             counts["health"] + counts["trait"] + counts["prompt"] + counts["pgx"] == counts["total"])
    return counts


def _entries(n):
    return "entry" if n == 1 else "entries"


def _expected_count_phrases():
    """(document, phrase) pairs every count statement must match."""
    import snp_insights.cli as cli
    w = cli._tool_module("run").words
    c = _panel_counts()
    _require("release panel is empty", c["total"] > 0)
    h, t = w(c["health"]), w(c["trait"]) + " trait " + _entries(c["trait"])
    traits = ", ".join(v["rsid"] for v in _release_panel_variants()
                       if v["result_type"] == "trait")
    merged = "%s discussion-prompt %s and %s pharmacogenomics %s (%s genes)" % (
        w(c["prompt"]), _entries(c["prompt"]), w(c["pgx"]), _entries(c["pgx"]), w(c["genes"]))
    return (
        (README, merged), (AGENTS, merged), (GETTING_STARTED, merged), (CHECKPOINT, merged),
        (CHECKPOINT, "This release has %s; no count cutoff is prescribed." % t),
        (CHECKPOINT, "%s health %s (%s carrier status, %s risk association) and %s."
         % (h, _entries(c["health"]), w(c["carrier"]), w(c["risk"]), t)),
        (README, "small public panel of %s health-related %s and %s,"
         % (h, _entries(c["health"]), t)),
        (README, "- The release panel has %s health %s and %s."
         % (h, _entries(c["health"]), t)),
        (README, "a curated %s-entry release panel" % w(c["total"])),
        (GETTING_STARTED, "panel has %s health %s and %s," % (h, _entries(c["health"]), t)),
        (REFERENCE_DATA, "The release panel has %s (%s)" % (t, traits)),
        (AGENTS, "a curated %s-entry panel (%s health %s, %s)"
         % (w(c["total"]), h, _entries(c["health"]), t)),
        (AGENTS, "(%s health %s, %s; see docs/panel-curation.md)"
         % (h, _entries(c["health"]), t)),
    )


def _s3b_docs_panel_counts_match_panel():
    phrases = _expected_count_phrases()
    import snp_insights.cli as cli
    w = cli._tool_module("run").words
    c = _panel_counts()
    want = {"health": w(c["health"]), "health-related": w(c["health"]),
            "trait": w(c["trait"])}
    for path, phrase in phrases:
        _require("%s lacks the panel count %r" % (os.path.basename(path), phrase),
                 phrase in _flat(_read(path)))
    stated = 0
    for path in sorted({p for p, _ in phrases}):
        flat = _flat(_read(path))
        for m in re.finditer(COUNT_WORD + r" (health|health-related|trait) entr(?:y|ies)\b",
                             flat, re.I):
            stated += 1
            _require("%s states %r; the panel has %s" % (
                os.path.basename(path), m.group(0), want[m.group(2).lower()]),
                m.group(1).lower() == want[m.group(2).lower()])
        for m in re.finditer(COUNT_WORD + r"-entry (?:health |release )?panel\b", flat, re.I):
            stated += 1
            _require("%s states %r; the panel has %s entries" % (
                os.path.basename(path), m.group(0), w(c["total"])),
                m.group(1).lower() == w(c["total"]))
    _require("no count statement checked", stated >= len(phrases))
    return True


def _s3b_limitation_panel_statement_count_free():
    import snp_insights.cli as cli
    limitations = cli._tool_module("caveats").LIMITATIONS
    _require("no limitations", limitations)
    panel = [i for i in limitations if "public panel" in i.lower()]
    _require("%d limitation items describe the panel" % len(panel), len(panel) == 1)
    _require("panel limitation is not the approved sentence: %r" % panel[0],
             panel[0] == PANEL_LIMITATION)
    for item in limitations:
        _require("limitation states an entry count: %r" % item,
                 not re.search(COUNT_WORD + r"(?: health(?:-related)?| trait)? entr|"
                               + COUNT_WORD + r"-entry", item, re.I))
        _require("limitation names a release version: %r" % item,
                 not re.search(r"\bv\d+\.\d+", item))
    return True


def _t1_rows():
    """(rsID, limitations cell, decision) of every T1 data row."""
    text = _read(CURATION)
    lines = text.split("\n")
    start = lines.index("### T1 Decision table")
    header = None
    rows = []
    for line in lines[start + 1:]:
        if line.startswith("### ") or line.startswith("## "):
            break
        if not line.startswith("| "):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split(" | ")]
        if header is None:
            header = cells
            continue
        if set(line) <= set("|- "):
            continue
        _require("T1 row has %d cells" % len(cells), len(cells) == len(header))
        row = dict(zip(header, cells))
        rows.append((row["rsID"], row["limitations"], row["decision"]))
    _require("T1 has no data rows", rows)
    return rows


def _s3b_multi_allelic_rows_have_note():
    multi = {v["rsid"]: v["alternate_alleles"] for v in _release_panel_variants()
             if len(v.get("alternate_alleles") or []) > 1}
    _require("no multi-allelic entry in the release panel", multi)
    # pin move v0.7.0 S3: the three staged carriers are shipped rows, held to the note rule like every other
    trp = importlib.import_module("test_release_panel")
    shipped = {r["rsID"] for r in trp.doc_tables(trp.read_doc())["T1"]}
    included = {rs: lim for rs, lim, dec in _t1_rows() if dec == "included" and rs in shipped}
    for rsid, alts in sorted(multi.items()):
        _require("%s has no included T1 row" % rsid, rsid in included)
        note = MULTI_ALLELIC_NOTE.format(alts=", ".join(alts))
        _require("%s limitations lack the multi-allelic note %r" % (rsid, note),
                 included[rsid].endswith(note) and included[rsid].count(note) == 1)
    for rsid, lim in included.items():
        if rsid not in multi:
            _require("%s is not multi-allelic but carries the note" % rsid,
                     "(D8)" not in lim)
    return True


def _s3b_loop_spec_records_d8():
    raw = open(LOOP_SPEC, "rb").read()
    _require("existing bytes unchanged (prefix)",
             hashlib.sha256(raw[:LOOP_SPEC_BASE_BYTES]).hexdigest() == LOOP_SPEC_BASE_SHA256)
    tail = raw[LOOP_SPEC_BASE_BYTES:].decode("utf-8")
    _require("Rev 4 is appended after the last line", tail.startswith("\n### Rev 4 "))
    _require("one Rev 4 heading", raw.decode("utf-8").count("### Rev 4 ") == 1)
    flat = _flat(tail)
    for phrase in ("**D8 (pair reading", "criteria 1 and 4 apply to the reference/effect",
                   "multi-allelic", "T1 limitation note", "2026-11-13",
                   "**D9 (stage 2 capture", "STAGE=2",
                   "**D3 superseded", "bump to 0.2.0", "2026-11-14",
                   "r96", "r97", "r100", "r105"):
        _require("Rev 4 lacks %r" % phrase, phrase in flat)
    return True


# Version-independent method statements of the curation paragraph, kept verbatim
# (ticket r108, R107-F1).
CURATION_METHOD_SENTENCES = (
    "The health rows keep carrier or association wording only, and no entry "
    "states a diagnosis or an absolute risk.",
    "Effect alleles were re-derived from the complete dbSNP GRCh37 allele set in "
    "N0d; the curated condition is attributed through a per-condition ClinVar "
    "record (RCV) whose condition names the curated label by the alias-file "
    "semantics, and that record's significance and stars are used, never the VCV "
    "aggregate (D-54-3); the strict other-condition outcome applies when no RCV "
    "names it.",
    "The alias file was extended with three reviewed synonyms and two aliases that "
    "named a different, bleeding disorder were removed (D-54-2).",
    "Palindromic reference/effect pairs (A/T or C/G) are excluded by default with "
    "reason code `palindromic` (D-54-1).",
    "Whether the resulting panel is adequate is the owner's aggregate coverage "
    "judgment (counts only).",
)

# Owner decision R-a on r138: the pool paragraph is checked per panel version.
V020_GROWTH = (11, 34, 5, 6)  # candidates, T1 rows after v0.2.0, included, excluded
V030_POOL = ("rs10455872", "rs3798220", "rs6544713", "rs2282679", "rs10741657",
             "rs601338", "rs6795970", "rs174537", "rs1801133", "rs11887534")
# pin move r233 item 2: rs10455872 is the included LPA discussion prompt (owner decision r223 answer 6), so two are included
V030_GROWTH = (10, 44, 2, 8)  # candidates, T1 rows after v0.3.0, included, excluded
# v0.4.0 S2 (r165, all-excluded outcome S2-V6): four disease candidates, 48 T1 rows, none included.
V040_POOL = ("rs10757278", "rs2200733", "rs11209026", "rs4245791")
V040_GROWTH = (4, 48, 0, 4)  # candidates, T1 rows after v0.4.0, included, excluded
# v0.5.0 S3 (r232 item C, pin move): the pharmacogenomics rows; the included ones are staged, not shipped (ruling D1).
V050_POOL = ("rs4244285", "rs4986893", "rs12248560", "rs1799853", "rs1057910", "rs1800462", "rs1800460", "rs1142345",
             "rs3918290", "rs55886062", "rs4149056", "rs2231142", "rs116855232", "rs9923231", "rs776746",
             "G6PD", "UGT1A1", "CYP2B6", "CYP2D6", "HLA-B")
# pin move r239 item 7 (owner ruling D1): rs1800462 is excluded (strand unresolved), so twelve rows stay included
V050_GROWTH = (20, 68, 12, 7, 1)  # rows, T1 rows after the PGx rows, included (staged), excluded, deferred
# v0.5.0 S3 BUILD #10 (r233 item 2, pin move): the fast-track and carrier-batch rows (the PiS prompt candidate and the 25
# S0 carrier rows, all excluded); eight earlier rows moved decision (named in docs/loop-spec.md); two prompts are staged.
V050_FT_POOL = (
             "rs17580", "rs363811", "rs1799970", "rs1801152", "rs4987049", "rs28730670", "rs28940289", "rs28942080",
             "rs60449251", "rs61622935", "rs61748478", "rs61748485", "rs62653012", "rs63749991", "rs63750894", "rs63751012",
             "rs63751415", "rs74602141", "rs77229108", "rs75354240", "rs80338737", "rs80356655", "rs80356891", "rs80356907",
             "rs80358461", "rs104893894")
V050_FT_MOVED = ("rs10455872", "rs3798220", "rs28929474", "rs1799945", "rs334", "rs113993960", "rs671", "rs4988235")
# C-52: the Limitations paragraph says that no disease association met the contract.
# r241 item 1 (owner answer C1): the S4 merge item of the staged fast-track entries, stated once in the release paragraph
S4_MERGE_ITEM_SENTENCE = (
    "S4 merge item (owner answer C1 of S3 fix round 1, r241): the gates that count or compare shipped rows ignore the T1 "
    "rows of the entries staged in `data/targets.release-fast-track.json`, keyed by that file's rsIDs, so a staged entry "
    "does not count toward the included-row bound of seven per category; the carrier bound and the shipped-row pins apply "
    "again to the merged panel; the owner decides whether to raise the bound or drop an entry.")
C52_SENTENCE = ("No disease association met the disease-association contract, "
                "so the release panel has no disease entry.")


def _t1_dicts():
    """Every T1 data row as a dict keyed by the header cells."""
    lines = _read(CURATION).split("\n")
    start = lines.index("### T1 Decision table")
    header, rows = None, []
    for line in lines[start + 1:]:
        if line.startswith("### ") or line.startswith("## "):
            break
        if not line.startswith("| "):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split(" | ")]
        if header is None:
            header = cells
        elif not set(line) <= set("|- "):
            rows.append(dict(zip(header, cells)))
    _require("T1 has no data rows", rows)
    return rows


def _curation_release_paragraph():
    paras = [p for p in re.split(r"\n\s*\n", _section(_read(CURATION), "Limitations"))
             if "DRAFT rsIDs" in p]
    _require("%d Limitations paragraphs name the DRAFT pool" % len(paras), len(paras) == 1)
    _require("the pool paragraph is empty", paras[0].strip())
    return _flat(paras[0])


def _s3b_curation_release_paragraph_matches_tables():
    import json
    import snp_insights.cli as cli
    w = cli._tool_module("run").words
    para = _curation_release_paragraph()
    sentences = re.split(r"(?<=\.)\s+(?=[A-Z])", para)
    _require("the paragraph still says 'For this release'", "For this release" not in para)
    for sentence in CURATION_METHOD_SENTENCES:
        _require("method statement changed or missing: %r" % sentence[:40], sentence in para)
    _require("the paragraph does not end with the adequacy sentence",
             para.endswith(CURATION_METHOD_SENTENCES[-1]))
    draft = []
    for name in ("targets.carrier.json", "targets.traits.json"):
        with open(os.path.join(ROOT, "data", name), encoding="utf-8") as fh:
            draft += [v["rsid"] for v in json.load(fh)["variants"]]
    for phrase in ("the %d DRAFT rsIDs" % len(draft), "no marker was added",
                   "every trait row was excluded"):
        hits = [s for s in sentences if phrase.lower() in s.lower()]
        _require("the v0.1.0 statement %r is missing" % phrase, hits)
        for s in hits:
            _require("%r is not scoped to v0.1.0: %r" % (phrase, s), "v0.1.0" in s)
    # pin move v0.7.0 S2: the paragraph states each version's rows as that version recorded them; the v0.7.0 changes
    # have their own paragraph
    rows = importlib.import_module("test_release_panel").v070s2_prior_t1(_t1_dicts())
    # pin move r232 item C: the v0.5.0 PGx rows are stated by one growth sentence; the per-rsID sentences cover the
    # rows of v0.2.0 to v0.4.0
    v050 = [r for r in rows if r["rsID"] in V050_POOL]
    _require("T1 lacks a v0.5.0 PGx row", sorted(r["rsID"] for r in v050) == sorted(V050_POOL))
    v050ft = [r for r in rows if r["rsID"] in V050_FT_POOL]
    _require("T1 lacks a v0.5.0 fast-track row", sorted(r["rsID"] for r in v050ft) == sorted(V050_FT_POOL))
    rows_v050pgx = len(rows) - len(v050ft)  # the T1 row count after the PGx rows, before the fast-track rows
    rows_v040 = rows_v050pgx - len(v050)  # the T1 row count after v0.4.0, before the v0.5.0 rows
    new = [r for r in rows if r["rsID"] not in draft and r["rsID"] not in V050_POOL and r["rsID"] not in V050_FT_POOL]
    _require("T1 adds no candidate beyond the DRAFT pool", new)
    # Version split (owner decision R-a on r138): the v0.2.0 growth sentence keeps
    # its numbers and the v0.3.0 rows have their own sentence. The strict
    # no-reserve rule holds for every T1 row now that rs10741657 is `included`
    # (R141-F3, S2).
    v040 = [r for r in new if r["rsID"] in V040_POOL]
    v030 = [r for r in new if r["rsID"] in V030_POOL]
    v020 = [r for r in new if r["rsID"] not in V030_POOL and r["rsID"] not in V040_POOL]
    rows_v030 = rows_v040 - len(v040)  # the T1 row count after v0.3.0, before the v0.4.0 rows
    _require("T1 lacks a v0.3.0 pool row", sorted(r["rsID"] for r in v030) == sorted(V030_POOL))
    _require("T1 lacks a v0.4.0 pool row", sorted(r["rsID"] for r in v040) == sorted(V040_POOL))
    inc2 = [r for r in v020 if r["decision"] == "included"]
    exc2 = [r for r in v020 if r["decision"] == "excluded"]
    _require("v0.2.0 rows changed: %d rows, %d included, %d excluded" % (len(v020), len(inc2), len(exc2)),
             (len(v020), len(draft) + len(v020), len(inc2), len(exc2)) == V020_GROWTH)
    growth020 = ("For v0.2.0 the pool grew by %s candidates to %d T1 rows, "
                 "of which %s were included and %s excluded."
                 % (w(len(v020)), len(draft) + len(v020), w(len(inc2)), w(len(exc2))))
    _require("v0.2.0 pool growth must be stated exactly once from T1",
             [s for s in sentences if s.startswith("For v0.2.0 the pool grew by ")] == [growth020])
    inc3 = [r for r in v030 if r["decision"] == "included"]
    res3 = [r for r in v030 if r["decision"] == "reserve"]
    exc3 = [r for r in v030 if r["decision"] == "excluded"]
    _require("no reserve row may exist: %s" % [r["rsID"] for r in rows if r["decision"] == "reserve"],
             not res3 and not [r for r in rows if r["decision"] == "reserve"])
    _require("v0.3.0 rows changed: %d rows, %d included, %d excluded" % (len(v030), len(inc3), len(exc3)),
             (len(v030), rows_v030, len(inc3), len(exc3)) == V030_GROWTH)
    inc4 = [r for r in v040 if r["decision"] == "included"]
    exc4 = [r for r in v040 if r["decision"] == "excluded"]
    _require("v0.4.0 rows changed: %d rows, %d included, %d excluded" % (len(v040), len(inc4), len(exc4)),
             (len(v040), rows_v040, len(inc4), len(exc4)) == V040_GROWTH)
    growth030 = ("For v0.3.0 the pool grew by %s candidates to %d T1 rows, of which %s %s included, "
                 "none is a reserve and %s were excluded."
                 % (w(len(v030)), rows_v030, w(len(inc3)), "was" if len(inc3) == 1 else "were", w(len(exc3))))
    _require("v0.3.0 pool growth must be stated exactly once, as the whole sentence, from T1",
             [s for s in sentences if s.startswith("For v0.3.0 the pool grew by ")] == [growth030])
    growth040 = ("For v0.4.0 the pool grew by %s candidates to %d T1 rows, of which none was included, "
                 "none is a reserve and %s were excluded." % (w(len(v040)), rows_v040, w(len(exc4))))
    _require("v0.4.0 pool growth must be stated exactly once, as the whole sentence, from T1",
             [s for s in sentences if s.startswith("For v0.4.0 the pool grew by ")] == [growth040])
    inc5 = [r for r in v050 if r["decision"] == "included"]
    exc5 = [r for r in v050 if r["decision"] == "excluded"]
    def5 = [r for r in v050 if r["decision"] == "deferred"]
    _require("v0.5.0 rows changed: %d rows, %d included, %d excluded, %d deferred"
             % (len(v050), len(inc5), len(exc5), len(def5)),
             (len(v050), rows_v050pgx, len(inc5), len(exc5), len(def5)) == V050_GROWTH
             and all(r["category"] == "pgx" for r in v050))
    growth050 = ("For v0.5.0 the pool grew by %s pharmacogenomics rows to %d T1 rows: the %s defining markers of %s "
                 "genes were included and are staged in `data/targets.release-pgx.json`, which the shipped panel does "
                 "not read until S4; %s rows were excluded and %s is deferred."
                 % (w(len(v050)), rows_v050pgx, w(len(inc5)), w(len({r["gene"] for r in inc5})), w(len(exc5)),
                    w(len(def5))))
    _require("v0.5.0 pool growth must be stated exactly once, as the whole sentence, from T1",
             [s for s in sentences if s.startswith("For v0.5.0 the pool grew by ")] == [growth050])
    prompt_rows = [r for r in rows if r["category"] == "prompt"]
    cand = [r for r in v050ft if r["category"] == "prompt"]
    carr = [r for r in v050ft if r["category"] == "carrier"]
    _require("the v0.5.0 fast-track rows are one prompt candidate and the carrier batch, all excluded: %d, %d"
             % (len(cand), len(carr)), len(cand) + len(carr) == len(v050ft) and len(carr) == 25
             and all(r["decision"] == "excluded" for r in v050ft))
    growthft = ("For v0.5.0 the fast-track and carrier-batch curation added %s rows to %d T1 rows, all excluded: %s "
                "discussion-prompt candidate and the %s carrier rows of the S0 batch; it also moved the decisions of "
                "%s earlier rows, and the %s included discussion prompts are staged in "
                "`data/targets.release-fast-track.json`, which the shipped panel does not read until S4."
                % (w(len(v050ft)), len(rows), w(len(cand)), w(len(carr)), w(len(V050_FT_MOVED)),
                   w(len([r for r in prompt_rows if r["decision"] == "included"]))))
    _require("v0.5.0 fast-track growth must be stated exactly once, as the whole sentence, from T1",
             [s for s in sentences if s.startswith("For v0.5.0 the fast-track and carrier-batch curation added ")]
             == [growthft])
    _require("the S4 merge item of the staged fast-track entries must be stated exactly once, whole",
             sentences.count(S4_MERGE_ITEM_SENTENCE) == 1)
    _require("the C-52 sentence must be stated exactly once, and only while no disease row is kept",
             sentences.count(C52_SENTENCE) == 1 and not inc4)
    _require("the paragraph names an rsID other than the added T1 candidates",
             set(re.findall(r"\brs\d+\b", para)) == {r["rsID"] for r in new})
    for r in new:
        named = [s for s in sentences if re.search(r"\b%s\b" % r["rsID"], s)]
        _require("%s is named in %d sentences" % (r["rsID"], len(named)), len(named) == 1)
        s = named[0]
        if r["decision"] == "included":
            _require("%s: sentence lacks `%s` (category `%s`)" % (
                r["rsID"], r["result type"], r["category"]),
                s.startswith("Included as `%s` (category `%s`)" % (r["result type"], r["category"])))
            if r["result type"] == "trait":
                for phrase in ("Replication rule", "T4", "not ancestry-informative",
                               "criterion 8"):
                    _require("%s: trait sentence lacks %r" % (r["rsID"], phrase), phrase in s)
        else:
            _require("%s: sentence lacks reason code `%s`" % (r["rsID"], r["reason code"]),
                     s.startswith("Excluded with reason code `%s`" % r["reason code"]))
    _require("v0.2.0 no-reserves statement is missing or inconsistent",
             [s for s in sentences if s.startswith("No reserves exist for v0.2.0")]
             == ["No reserves exist for v0.2.0 either: none of its rows is a `reserve`."])
    # Full sentence inventory (R151-F5): every sentence is a method statement, a v0.1.0
    # statement, one of the three exact growth/no-reserves sentences, or a decision sentence
    # naming T1 rsIDs; anything else (a paraphrase of growth or reserves) fails.
    exact = set(CURATION_METHOD_SENTENCES) | {
        growth020, growth030, growth040, growth050, growthft, C52_SENTENCE, S4_MERGE_ITEM_SENTENCE,
        "No reserves exist for v0.2.0 either: none of its rows is a `reserve`."}
    for s in sentences:
        known = (s in exact
                 or (s.startswith(("For the v0.1.0 curation ", "In the v0.1.0 curation "))
                     and "reserve" not in s.lower())
                 or (s.startswith(("Included as `", "Excluded with reason code `"))
                     and re.search(r"\brs\d+\b", s) and "reserve" not in s.lower()))
        _require("the release paragraph has an unaccounted sentence: %r" % s, known)
    return True


def _s3b_release_paragraph_gate_rejects_contradictions():
    """R141-F3: the release paragraph gate must reject a false extra growth
    sentence and a contradictory claim after the no-reserves prefix, for v0.2.0
    and for v0.3.0, and must compare the whole v0.3.0 sentence, not a substring."""
    para = _curation_release_paragraph()
    growth = "For v0.2.0 the pool grew by eleven"
    claim = "No reserves exist for v0.2.0 either: none of its rows is a `reserve`."
    growth3 = ("For v0.3.0 the pool grew by ten candidates to 44 T1 rows, of which two were "
               "included, none is a reserve and eight were excluded.")
    _require("the paragraph lacks the v0.2.0 or v0.3.0 growth or no-reserves statement",
             para.count(growth) == 1 and para.count(claim) == 1 and para.count(growth3) == 1)
    variants = {
        "extra false growth sentence": para.replace(
            growth, "For v0.2.0 the pool grew by twelve candidates to 35 T1 rows, "
            "of which six were included and six excluded. " + growth, 1),
        "reserve claim after the no-reserves prefix": para.replace(
            claim, "No reserves exist for v0.2.0 either: one of its rows is a `reserve`.", 1),
        "extra false v0.3.0 growth sentence": para.replace(
            growth3, "For v0.3.0 the pool grew by eleven candidates to 45 T1 rows, of which "
            "two were included, none is a reserve and nine were excluded. " + growth3, 1),
        "contradictory suffix on the v0.3.0 growth sentence": para.replace(
            growth3, growth3[:-1] + ", and one is a reserve.", 1),
        "false growth paraphrase without the canonical prefix": para.replace(
            CURATION_METHOD_SENTENCES[-1], "In v0.3.0 the pool added eleven candidates, and one "
            "is a reserve. " + CURATION_METHOD_SENTENCES[-1], 1),
        "extra unaccounted sentence": para.replace(
            CURATION_METHOD_SENTENCES[-1], "The pool is complete. " + CURATION_METHOD_SENTENCES[-1], 1),
    }
    accepted = []
    original = globals()["_curation_release_paragraph"]
    try:
        for name, changed in variants.items():
            globals()["_curation_release_paragraph"] = lambda changed=changed: changed
            try:
                _s3b_curation_release_paragraph_matches_tables()
            except AssertionError:
                continue
            accepted.append(name)
    finally:
        globals()["_curation_release_paragraph"] = original
    # The strict no-reserve rule covers every T1 row, also one outside the v0.3.0 pool, which
    # no growth count sees.
    rows = _t1_dicts()
    _require("the first T1 row is not a decided row", rows[0]["decision"] in ("included", "excluded"))
    reserve_rows = [dict(rows[0], decision="reserve")] + rows[1:]
    original_rows = globals()["_t1_dicts"]
    try:
        globals()["_t1_dicts"] = lambda: reserve_rows
        try:
            _s3b_curation_release_paragraph_matches_tables()
            accepted.append("a reserve row outside the v0.3.0 pool")
        except AssertionError:
            pass
    finally:
        globals()["_t1_dicts"] = original_rows
    _require("the release paragraph gate accepts: %s" % accepted, not accepted)
    return True


def _runner_copies_guard_selftest_files():
    from guard import SELFTEST_MUST_BE_TRACKED
    from loop_mutations import COPY_DIRS, COPY_FILES

    missing = sorted(path for path in SELFTEST_MUST_BE_TRACKED
                     if path not in COPY_FILES
                     and not any(path.startswith(directory + "/") for directory in COPY_DIRS))
    _require(f"runner copy inventory omits guard self-test files: {missing}", not missing)
    return True


# ------------------------------------- V030S3: v0.3.0 release-run wording

RELEASE_CLAIM_PATTERNS = (
    r"\b(?:has|have) been (?:released|published|tagged)\b",
    r"\b(?:is|was|are|were) (?:released|published|tagged)\b",
    r"\bRelease candidate\b",
    r"\bnow available\b",
)


def _v030s3_release_wording():
    readme = _flat(_read(README))
    getting = _flat(_read(GETTING_STARTED))
    checkpoint = _flat(_read(CHECKPOINT))
    status = _flat(_section(_read(README), "Status"))
    state = _flat(_section(_read(AGENTS), "Current state (v0.7.0 shipped"))
    facts = _flat(_section(_read(CHECKPOINT), "Current release facts"))
    # pin move r292 item 2: the current version is 0.5.1; v0.6.0 S5: it is 0.6.0
    _require("README release section names panel version 0.7.0",
             "panel version 0.7.0" in _flat(_release_section()))
    _require("getting-started names panel version 0.7.0", "panel version 0.7.0" in getting)
    _require("owner checkpoint names panel version 0.7.0", "panel version 0.7.0" in facts)
    _require("README states package version 0.7.0",
             "panel version 0.7.0 and package version 0.7.0" in _flat(_section(_read(README), "Status")))
    _require("AGENTS states package version 0.7.0",
             "The package version is 0.7.0." in _flat(_section(_read(AGENTS), "Current state (v0.7.0 shipped")))
    _require("the old v0.2.0 panel statement is gone from the owner checkpoint",
             "The v0.2.0 release panel" not in checkpoint)
    _require("the old v0.2.0 panel statement is gone from getting-started",
             "The v0.2.0 panel has" not in getting and "v0.2.0 release set" not in getting)
    _require("the old v0.2.0 panel statement is gone from the README",
             "v0.2.0 ships a small public panel" not in readme)
    for label, text in (("README Status", status),
                        ("AGENTS current state", state),
                        ("owner checkpoint release facts", facts)):
        for pattern in RELEASE_CLAIM_PATTERNS:
            _require("%s claims a release, tag or publication (%s)" % (label, pattern),
                     re.search(pattern, text, re.I) is None)
        _require("%s does not leave release steps to the owner" % label,
                 "owner" in text.lower())
    return True


def _v030s3g_no_release_claim_in_release_docs():
    """Sol mutant r151-12: no release, tag or publication claim anywhere in the release
    docs, not only in their Status sections."""
    for path in (README, GETTING_STARTED, CHECKPOINT, AGENTS):
        text = _flat(_read(path))  # pin move post-v0.7.0: no span and no paragraph is skipped
        for pattern in RELEASE_CLAIM_PATTERNS:
            hit = re.search(pattern, text, re.I)
            _require("%s claims a release, tag or publication: %r" % (
                os.path.basename(path), hit.group(0) if hit else ""), hit is None)
    bad = _flat(_read(GETTING_STARTED)) + " The v0.3.0 package has been released."
    _require("the control claim is not detected",
             any(re.search(p, bad, re.I) for p in RELEASE_CLAIM_PATTERNS))
    again = _flat(_read(README)) + " " + _flat(POST070_SPANS["README.md"][0][2])
    _require("a retired candidate sentence is not detected",
             any(re.search(p, again, re.I) for p in RELEASE_CLAIM_PATTERNS))
    return True


def _v030s3g_denylist_skips_no_span():
    """Post-v0.7.0 (replaces V030S3G.approved_spans_stay_in_their_document): both older denylist gates skip no text. Each
    retired candidate wording that the denylist refuses is copied into each document that a gate reads, its former
    document included, and the gate must refuse it there."""
    module = sys.modules[__name__]
    read = _read
    retired = [(name, _flat(candidate)) for name, spans in POST070_SPANS.items() for _where, _shipped, candidate in spans]
    retired = [(name, span) for name, span in retired
               if any(re.search(p, span, re.I) for p in RELEASE_CLAIM_PATTERNS)]
    _require("every document that the gates read gives a retired wording",
             {"README.md", "AGENTS.md", "docs/getting-started.md", "docs/owner-checkpoint.md"}
             <= {name for name, _ in retired})
    # gate: {document it reads: the heading after which the copy goes, or None for the end of the document}
    gates = (
        (_v030s3g_no_release_claim_in_release_docs,
         {README: None, GETTING_STARTED: None, CHECKPOINT: None, AGENTS: None}),
        (_v030s3_release_wording,
         {README: "## Status\n", AGENTS: AGENTS_STATE_HEADING + "\n", CHECKPOINT: "## Current release facts\n"}),
    )
    accepted = []
    for fn, targets in gates:
        fn()  # the documents as they are pass, so a refusal below is the copy's
        for name, span in retired:
            for target, heading in targets.items():

                def injected(path, target=target, heading=heading, span=span):
                    text = read(path)
                    if path != target:
                        return text
                    if heading is None:
                        return text + "\n\n" + span + "\n"
                    assert text.count("\n" + heading) == 1, heading
                    return text.replace("\n" + heading, "\n" + heading + "\n" + span + "\n")

                with mock.patch.object(module, "_read", injected):
                    try:
                        fn()
                        accepted.append((fn.__name__, name, os.path.relpath(target, ROOT), span[:40]))
                    except _Gate as exc:
                        _require("%s refuses the copy for another reason: %s" % (fn.__name__, exc),
                                 "claims a release" in str(exc))
    _require("%d copies of a retired candidate wording are accepted, first: %r" % (len(accepted), accepted[:3]),
             not accepted)
    return True


ROADMAP = os.path.join(DOCS, "roadmap.md")
ROADMAP_V040_STATUS = (
    '**Status: shipped.** Released as v0.4.0 (merged to main in pull '
    'request #21, commit 44963f5, tagged v0.4.0). It added the '
    'disease-association contract and its checkers. No disease association '
    'met the contract (all four candidates were excluded, with the reasons '
    'recorded in docs/panel-curation.md), so the release panel is the '
    'unchanged nine-entry panel (seven health entries, two trait entries) '
    'at panel version 0.4.0, package version 0.4.0. The report template is '
    'unchanged and renders no disease section.'
)
ROADMAP_V050_HEADING = '## v0.5.0 \u2014 Doctor-discussion prompts and pharmacogenomics'
# pin move r266 item 7: the section opened with the status of the release candidate
# pin move r292 item 3: v0.5.0 is shipped (tag v0.5.0); the release candidate is v0.5.1, whose section follows
ROADMAP_V050_STATUS = (
    "**Status: shipped (tag v0.5.0).** The twenty-four-entry panel is merged, and the panel "
    "version and the package version were 0.5.0 at the tag.")
ROADMAP_V051_HEADING = '## v0.5.1 \u2014 Sex-inference fix and small follow-ups'
# v0.6.0 plan (owner approval, 2026-12-22): the planned section follows the v0.5.1 section
ROADMAP_V060_HEADING = '## v0.6.0 \u2014 Readable report'
# pin move v0.6.0 S5: from planned to release candidate; post-v0.6.0: shipped, in the form of the v0.5.1 status line
ROADMAP_V060_STATUS = ("**Status: shipped (tag v0.6.0).** The panel version and the package version were 0.6.0 at the tag, "
                       "and the six items below are built. The panel stays at twenty-four entries.")
# pin move v0.7.0 S0: the closing paragraph of the section states the direction; it is pinned whole
ROADMAP_V060_CLOSING = ("After v0.6.0 the direction is panel composition; the v0.7.0 section describes it and states "
                        "what it leaves out.")
ROADMAP_V060_ITEMS = ("Detected-first section", "Trait direction", "Frequency context", "Explanation",
                      "Citations out of the reading flow", "HTML report")
ROADMAP_V060_STAGES = ("S0 \u2014 Contract", "S1 \u2014 Data fields", "S2 \u2014 Curated texts", "S3 \u2014 Template and layout",
                       "S4 \u2014 HTML report", "S5 \u2014 Release verification")
ROADMAP_V051_BLOCKS = (
    # pin move post-v0.5.1: the status line states the tag, in the form of the v0.5.0 status line
    "**Status: shipped (tag v0.5.1).** The panel version and the package version were 0.5.1 at the tag.",
    "A patch release after v0.5.0: the sex-inference rule (issue 23) and the small follow-ups (issues 24 to 28). "
    "It adds no result kind and no panel entry, so the panel stays at twenty-four entries. Issue 29 and issue #8 "
    "stay deferred.",
)
ROADMAP_V050_P1 = (
    'Approved direction. Add result kinds that help a user decide what to '
    'ask a doctor or pharmacist, backed by a reviewed contract: prompts to '
    'ask about a specific test, prompts to mention a result before starting '
    'a named drug (pharmacogenomics), and prompts to ask about more '
    'detailed testing. Prompts never give a dose, a treatment change, a '
    'diagnosis or supplement advice. First, add the issue #9 candidate '
    'finder so curation effort goes to variants arrays can measure.'
)
ROADMAP_V050_P2 = (
    'Re-evaluate earlier exclusions whose reason was a default rule or a '
    'capture gap rather than the evidence, after the matching rule change '
    'is approved:'
)
ROADMAP_V050_TABLE = (
    '| Gene or locus | Candidate | Earlier reason | Prompt kind |',
    '|---|---|---|---|',
    '| LPA | rs10455872, rs3798220 | p-value underflow (AL-048) | Ask about a one-time Lp(a) test |',
    '| HFE | rs1799945 (H63D) | palindromic default | Ask about iron studies (with C282Y) |',
    '| SERPINA1 | rs28929474 (PiZ), rs17580 (PiS) | inheritance sources disagree | Ask about an alpha-1 antitrypsin level |',
    '| G6PD | rs1050828 | chromosome X out of scope | Mention before named drugs |',
    '| HBB | rs334 | palindromic default | Carrier status |',
    '| CFTR | rs113993960 (F508del) | indel not normalized | Carrier status |',
)
ROADMAP_V050_P3 = (
    'Pharmacogenomics starting set (CPIC gene-drug pairs; levels verified '
    'at capture): CYP2C19, SLCO1B1, ABCG2, CYP2C9 with VKORC1, DPYD, TPMT '
    'with NUDT15, CYP3A5, UGT1A1, CYP2B6, G6PD. CYP2D6 (copy number) and '
    'HLA-dependent pairs stay out.'
)
ROADMAP_V050_P4 = (
    'Estimate **25\u201335 builder and reviewer tickets**. APOE remains a '
    'separate potential project.'
)
ROADMAP_LATER_P = (
    'Not scheduled; may not happen. Full reference-file builds (dbSNP, '
    'gnomAD and RsMergeArch full dumps), issue #8 (choose which full '
    'reference sets to download, and the partial-download fix).'
)
ROADMAP_HEADINGS = (
    "## v0.3.0 \u2014 Test cleanup and biomarker panel expansion",
    "## v0.4.0 \u2014 Disease associations",
    ROADMAP_V050_HEADING,
    ROADMAP_V051_HEADING,  # pin move r292 item 3
    ROADMAP_V060_HEADING,  # pin move v0.6.0 plan
    "## v0.7.0 \u2014 Panel composition",  # pin move post-v0.7.0: the section states the release as shipped
    "## Later",
)
ROADMAP_PREFIX_BYTES = 5199
ROADMAP_PREFIX_SHA256 = '6876a7807e1f2833467217da7910228066feb53f5cd077279ae799a4b0e9335f'
V040_VERSION = "0.7.0"  # pin move r292 item 2 (0.5.1), v0.6.0 S5 (0.6.0), v0.7.0 S4 (0.7.0)
V040_DATA_FILES = ("data/targets.release.json", "data/targets.release-evidence.json",
                   "data/targets.release-panel.json")



def _v040_s4_version_literals_agree():
    """O-8: every version literal of the release is the current version (0.4.0 at r173; 0.5.0 after the r266 pin move; 0.5.1 after the r292 pin move)."""
    import json
    import snp_insights
    import snp_insights.cli as cli
    with open(os.path.join(ROOT, "pyproject.toml"), "rb") as fh:
        _require("pyproject version is not 0.7.0", tomllib.load(fh)["project"]["version"] == V040_VERSION)
    _require("__version__ is not 0.7.0", snp_insights.__version__ == V040_VERSION)
    _require("PIPELINE_VERSION is not 0.7.0 (it tracks the package version)",
             cli._tool_module("annotate").PIPELINE_VERSION == V040_VERSION)
    for rel in V040_DATA_FILES:
        got = json.loads(_read(os.path.join(ROOT, *rel.split("/")))).get("panel_version")
        _require("%s panel_version is %r, not 0.7.0" % (rel, got), got == V040_VERSION)
    code, out, _ = _cli(["--version"])
    _require("--version does not print snp-insights 0.7.0: %r" % out,
             code == 0 and out.strip() == "snp-insights " + V040_VERSION)
    _require("README Status must name panel and package version 0.7.0",
             "panel version 0.7.0 and package version 0.7.0" in _flat(_section(_read(README), "Status")))
    _require("a data file kept a different panel_version than the others",
             len({json.loads(_read(os.path.join(ROOT, *rel.split("/")))).get("panel_version")
                  for rel in V040_DATA_FILES}) == 1)
    return True


def _v040_s4_roadmap_status_exact():
    """The v0.4.0 roadmap section carries exactly one status line, equal to the pinned text."""
    sec = _section(_read(ROADMAP), "v0.4.0")
    lines = [ln for ln in sec.split("\n") if ln.startswith("**Status")]
    _require("v0.4.0 roadmap section must hold exactly one status line: %r" % lines, len(lines) == 1)
    _require("v0.4.0 roadmap status line changed: %r" % lines[0], lines[0] == ROADMAP_V040_STATUS)
    body = sec.split("\n")
    at = body.index(lines[0])
    _require("v0.4.0 roadmap status has a continuation line: %r" % body[at + 1:at + 2],
             body[at + 1] == "" and body[at + 2].startswith("Approved direction. Define and independently review"))
    return True


LOOP_SPEC_PARTP_BASE_BYTES = 60989
LOOP_SPEC_PARTP_BASE_SHA256 = 'bbb4d4601f7b516f51edf7197c056f42bba6a69c5963b4bbc116b146ed8175d4'
LOOP_SPEC_PARTP_HEADING = "## v0.5.0 run: Part P prep (decisions log)"
LOOP_SPEC_PARTP_LINES = (
    '- **D-P1 (owner, 2026-11-25).** No version change in the post-v0.4.0 prep: the package version, `PIPELINE_VERSION` and `panel_version` stay 0.4.0.',
    '- **D-P2 (owner, 2026-11-25).** The prep branch is `codex/post-v0.4.0-prep`, cut from local main at 44963f5 (the v0.4.0 merge).',
    '- **D-P3 (owner, 2026-11-25).** Part P gets no independent code review; the owner reviews the pull request.',
    '- **D-P4 (owner, 2026-11-25).** The roadmap and status texts are the owner-approved paragraphs: the roadmap v0.4.0 status, the README Status first paragraph and the AGENTS.md current-state first paragraph state that v0.4.0 is released (pull request #21, tag v0.4.0) and that v0.5.0 is planned, and the roadmap gains the v0.5.0 and Later sections.',
    '- **D-P5 (owner, 2026-11-25).** The v0.4.0 pre-release checks become shipped-state checks: `V040S4.roadmap_status_exact` and the README and AGENTS.md status pins move to the new exact texts, and `V040S4.no_release_claim` is retired and replaced by exact whole-paragraph pins of the three shipped-status texts, each with a no-continuation rule.',
    '- **D-P6 (owner, 2026-11-25).** AGENTS.md roadmap-to-beta item 6 (full-dump ETL paths) is marked moved to Later.',
    '- **D-P7 (owner, 2026-11-28).** The roadmap section "Candidate \u2014 Pharmacogenomics" added by commit e2d88cd is superseded by the approved v0.5.0 section and is removed from docs/roadmap.md in a new commit; e2d88cd stays in history.',
)


def _v050p_shipped_status_texts_exact():
    """D-P5: replaces V040S4.no_release_claim. The three shipped-status texts are pinned whole, each with a
    no-continuation rule, and a mutated copy of each is refused."""
    road = _section(_read(ROADMAP), "v0.4.0").split("\n")
    readme = _flat(_section(_read(README), "Status"))
    agents = _read(AGENTS)

    def roadmap_ok(lines):
        marked = [i for i, ln in enumerate(lines) if ln.startswith("**Status")]
        return (len(marked) == 1 and lines[marked[0]] == ROADMAP_V040_STATUS and lines[marked[0] + 1] == ""
                and lines[marked[0] + 2].startswith("Approved direction. Define and independently review"))

    def readme_ok(text):
        return text == README_STATUS

    def agents_ok(text):
        parts = text.split(AGENTS_CURRENT_STATE)
        return len(parts) == 2 and parts[1].startswith("\n\n## Roadmap to beta")

    _require("roadmap v0.4.0 shipped status is not exact", roadmap_ok(road))
    _require("README Status shipped paragraph is not exact", readme_ok(readme))
    _require("AGENTS current-state shipped block is not exact", agents_ok(agents))
    at = [i for i, ln in enumerate(road) if ln.startswith("**Status")][0]
    _require("roadmap control: an appended sentence is not refused",
             not roadmap_ok(road[:at] + [road[at] + " Not yet released."] + road[at + 1:]))
    _require("roadmap control: an inserted continuation line is not refused",
             not roadmap_ok(road[:at + 1] + ["It is also not yet released."] + road[at + 1:]))
    _require("README control: an appended sentence is not refused",
             not readme_ok(readme + " Not yet released."))
    _require("AGENTS control: an appended sentence is not refused",
             not agents_ok(agents.replace(AGENTS_STATE_PARAGRAPH, AGENTS_STATE_PARAGRAPH + " Not yet released.")))
    _require("AGENTS control: a prepared-state paragraph is not refused",
             not agents_ok(agents.replace("v0.5.1 shipped", "v0.5.1 is prepared for the owner's release decision")))
    return True


ROADMAP_SHIPPED_HEADINGS = ROADMAP_HEADINGS[:-1]
ROADMAP_PLANNED_HEADING = r"## v(\d+)\.(\d+)\.(\d+) \u2014 \S.*"
ROADMAP_PLANNED_STATUS = "**Status: planned"
ROADMAP_PLANNED_CLAIM = r"\b(?:is|was|has been|are|were) (?:released|published|tagged|shipped)\b"


def _roadmap_structure_problems(text):
    """The problems of the roadmap's level-2 headings. The shipped sections are the pinned ones, in order, and come
    first; Later is last. Between them, a section for a later version needs no pin (owner decision, 2026-12-29): its
    heading names a version above the last shipped one and above the planned section before it, its first paragraph is
    its only status line, reads planned and names no release, and the section states no release and no tag of its
    version."""
    problems = []
    got = [line for _, line in _headings(text)]
    shipped = len(ROADMAP_SHIPPED_HEADINGS)
    if tuple(got[:shipped]) != ROADMAP_SHIPPED_HEADINGS:
        return ["the roadmap does not open with the pinned shipped sections in order: %r" % (got,)]
    if got.count("## Later") != 1 or got[-1] != "## Later":
        return ["the Later section is not the last section: %r" % (got,)]
    last = tuple(int(n) for n in V040_VERSION.split("."))
    for heading in got[shipped:-1]:
        found = re.fullmatch(ROADMAP_PLANNED_HEADING, heading)
        if not found:
            problems.append("%r is not a version section" % heading)
            continue
        version = tuple(int(n) for n in found.groups())
        if version <= last:
            problems.append("%r is not above the version before it" % heading)
            continue
        last = version
        sec = _section(text, heading[3:])
        blocks = sec.strip("\n").split("\n\n")
        status = _flat(blocks[0])
        if not status.startswith(ROADMAP_PLANNED_STATUS) or re.search(POST060_ROADMAP_CLAIM, status, re.I):
            problems.append("%r does not open with a planned status that names no release: %r" % (heading, status))
        if len([ln for ln in sec.split("\n") if ln.startswith("**Status")]) != 1:
            problems.append("%r does not hold exactly one status line" % heading)
        if (re.search(ROADMAP_PLANNED_CLAIM, sec, re.I)
                or re.search(r"\btag(?:ged)? v%s(?!\.?\d)" % re.escape(".".join(found.groups())), sec, re.I)):
            problems.append("%r states a release or a tag of its version" % heading)
    return problems


def _roadmap_later_problems(text):
    """The problems of the Later section: it is the last section of the file and opens with the pinned paragraph;
    paragraphs after it need no pin (owner decision, 2026-12-29)."""
    problems = []
    heads = [ln for _, ln in _headings(text)]
    if heads.count("## Later") != 1 or heads[-1] != "## Later":
        return ["the Later section is not the last section"]
    blocks = _section(text, "Later").strip("\n").split("\n\n")
    if _flat(blocks[0]) != ROADMAP_LATER_P:
        problems.append("Later paragraph is not the pinned text: %r" % _flat(blocks[0]))
    return problems


def _v050p_roadmap_sections():
    """D-P7: the roadmap holds the pinned shipped sections, then planned sections, then Later; the Candidate section is
    gone."""
    text = _read(ROADMAP)
    problems = _roadmap_structure_problems(text)
    _require("; ".join(problems), not problems)
    _require("the Candidate - Pharmacogenomics section is back", "Candidate \u2014 Pharmacogenomics" not in text
             and "proposed, not approved" not in text)
    cut = text.index(ROADMAP_V050_HEADING)
    _require("roadmap text before the v0.5.0 heading changed (v0.3.0 and v0.4.0 sections)",
             len(text[:cut].encode("utf-8")) == ROADMAP_PREFIX_BYTES
             and _sha(text[:cut]) == ROADMAP_PREFIX_SHA256)
    return True


ROADMAP_PLAN_SECTION = (
    "## v90.0.0 \u2014 An invented plan\n\n**Status: planned.** Not approved for a build.\n\n"
    "The plan keeps the shipped panel and leaves release tagging to the owner.\n\n")


def _roadmap_planned_sections_need_no_pin_move():
    """Owner decision (2026-12-29): a section for a version after the last shipped one may be added, edited or removed
    without a pin move, between the shipped sections and Later, when its status paragraph reads planned and it claims
    no release; the Later section may gain paragraphs after its pinned one. The shipped headings, their order, the
    planned status and the pinned Later paragraph stay refused when changed. The invented sections carry versions far
    above any real one, so the gate holds whether or not the roadmap has a planned section of its own."""
    text = _read(ROADMAP)
    _require("the roadmap as committed has problems", not _roadmap_structure_problems(text) + _roadmap_later_problems(text))
    at = text.index("## Later")
    second = ROADMAP_PLAN_SECTION.replace("90.0.0", "91.0.0")
    accepted = {
        "one planned section": text[:at] + ROADMAP_PLAN_SECTION + text[at:],
        "two planned sections in version order": text[:at] + ROADMAP_PLAN_SECTION + second + text[at:],
        "a second paragraph in Later": text + "\nAnother item that is not scheduled.\n",
    }
    for label, changed in accepted.items():
        problems = _roadmap_structure_problems(changed) + _roadmap_later_problems(changed)
        _require("%s is refused: %s" % (label, "; ".join(problems)), not problems)

    def plan(old, new):
        _require("control text %r is not in the invented section" % old, old in ROADMAP_PLAN_SECTION)
        return text[:at] + ROADMAP_PLAN_SECTION.replace(old, new) + text[at:]

    refused = {
        "a planned section with a shipped status": plan("**Status: planned.**", "**Status: shipped (tag v90.0.0).**"),
        "a planned section with no status paragraph": plan("**Status: planned.** Not approved for a build.\n\n", ""),
        "a planned status that claims a release": plan("Not approved for a build.", "It shipped."),
        "a planned section with a second status line": plan("The plan keeps", "**Status: shipped.**\n\nThe plan keeps"),
        "a planned section that states a release": plan("The plan keeps", "v90.0.0 was released. The plan keeps"),
        "a planned section that names its tag": plan("The plan keeps", "It is done (tag v90.0.0). The plan keeps"),
        "a planned section for a shipped version": plan("v90.0.0", "v0.6.0"),
        "a planned section for a listed version": plan("v90.0.0", "v0.7.0"),
        "a planned section for an older version": plan("v90.0.0", "v0.2.0"),
        "planned sections out of version order": text[:at] + second + ROADMAP_PLAN_SECTION + text[at:],
        "the same planned version twice": text[:at] + ROADMAP_PLAN_SECTION + ROADMAP_PLAN_SECTION + text[at:],
        "a section that is not a version": plan("## v90.0.0 \u2014 An invented plan", "## Candidate \u2014 An invented plan"),
        "a version heading with no title": plan("## v90.0.0 \u2014 An invented plan", "## v90.0.0"),
        "a planned section after Later": text + "\n" + ROADMAP_PLAN_SECTION.rstrip("\n") + "\n",
        "a planned section before a shipped one": text.replace(
            ROADMAP_V060_HEADING, ROADMAP_PLAN_SECTION + ROADMAP_V060_HEADING),
        "a shipped section removed": text.replace(ROADMAP_V051_HEADING + "\n", ""),
        "a shipped heading renamed": text.replace(ROADMAP_V060_HEADING, ROADMAP_V060_HEADING + " and more"),
        "the Later paragraph changed": text.replace("Not scheduled; may not happen.", "Scheduled."),
        "a paragraph before the pinned Later paragraph": text.replace(
            "## Later\n\n", "## Later\n\nAnother item.\n\n"),
        "no Later section": text[:at],
    }
    for label, changed in refused.items():
        _require("control: %s changes nothing" % label, changed != text)
        _require("control: %s is not refused" % label,
                 _roadmap_structure_problems(changed) + _roadmap_later_problems(changed))
    return True


def _v050p_roadmap_v050_section():
    """The v0.5.0 section is pinned whole: four paragraphs and the six-row table, in order, nothing else."""
    sec = _section(_read(ROADMAP), "v0.5.0")
    blocks = sec.strip("\n").split("\n\n")
    _require("v0.5.0 section holds %d blocks, expected 6" % len(blocks), len(blocks) == 6)
    status, p1, p2, table, p3, p4 = blocks
    _require("v0.5.0 status paragraph is not the pinned text: %r" % _flat(status), _flat(status) == ROADMAP_V050_STATUS)
    for label, got, want in (("approved direction", _flat(p1), ROADMAP_V050_P1),
                             ("re-evaluation lead-in", _flat(p2), ROADMAP_V050_P2),
                             ("pharmacogenomics starting set", _flat(p3), ROADMAP_V050_P3),
                             ("estimate", _flat(p4), ROADMAP_V050_P4)):
        _require("v0.5.0 %s paragraph is not the pinned text: %r" % (label, got), got == want)
    _require("v0.5.0 table is not the pinned header, separator and six rows in order: %r" % table.split("\n"),
             tuple(table.split("\n")) == ROADMAP_V050_TABLE)
    _require("the pinned v0.5.0 table does not hold six rows", len(ROADMAP_V050_TABLE) == 8)
    return True


def _r292_roadmap_v051_section():
    """r292 item 3: the v0.5.1 section is pinned whole (status and one paragraph, nothing else); the deferred issues 29 and 8
    are named; the v0.5.0 section says nothing of v0.5.1. Post-v0.5.1: the status line states the tag ("shipped (tag
    v0.5.1)"), and the section still uses no "is released" or "was tagged" wording and no release-candidate wording."""
    text = _read(ROADMAP)
    sec = _section(text, "v0.5.1")
    blocks = sec.strip("\n").split("\n\n")
    _require("v0.5.1 section holds %d blocks, expected 2" % len(blocks), len(blocks) == 2)
    _require("v0.5.1 blocks are not the pinned text: %r" % [_flat(b) for b in blocks],
             tuple(_flat(b) for b in blocks) == ROADMAP_V051_BLOCKS)
    heads = [ln for _, ln in _headings(text)]
    _require("the v0.5.1 section is the one before the v0.6.0 section",  # pin move v0.6.0 plan: was the one before Later
             heads[heads.index(ROADMAP_V051_HEADING) + 1:][:1] == [ROADMAP_V060_HEADING])
    _require("the v0.5.1 section states the release in another wording than the pinned status line",
             not re.search(r"\b(?:is|was|has been|are|were) (?:released|published|tagged|shipped)\b", sec, re.I))
    _require("the v0.5.1 section still names a release candidate or a pending tag",
             not re.search(r"release candidate|until the owner tags|is pending", sec, re.I))
    _require("the v0.5.0 section does not mention v0.5.1", "0.5.1" not in _section(text, "v0.5.0"))
    return True


POST060_ROADMAP_CLAIM = r"\b(?:released|published|tagged|shipped)\b"
POST060_ROADMAP_PENDING = r"release[ -]candidate|until the owner tags|is pending|unreleased|awaiting"


def _post060_roadmap_problems(sec):
    """The status problems of the v0.6.0 roadmap section: the status paragraph is the pinned shipped line, the rest states
    no release in another wording, and nothing in the section is left candidate or pending."""
    problems = []
    blocks = sec.strip("\n").split("\n\n")
    if _flat(blocks[0]) != ROADMAP_V060_STATUS:
        problems.append("v0.6.0 status paragraph is not the pinned text: %r" % _flat(blocks[0]))
    rest = "\n\n".join(blocks[1:]).replace("shipped panel", "panel")
    if re.search(POST060_ROADMAP_CLAIM, rest, re.I):
        problems.append("the v0.6.0 section states the release in another wording than the pinned status line")
    if re.search(POST060_ROADMAP_PENDING, sec, re.I):
        problems.append("the v0.6.0 section still names a release candidate or a pending step")
    return problems


def _post060_roadmap_shipped_section():
    """Post-v0.6.0 (replaces V060RV.roadmap_release_candidate_section): the section opens with the pinned shipped status,
    names the six items and the six stages in order, states no release elsewhere and nothing pending, changes no panel
    count, and names neither the previous version nor a result of a real file."""
    text = _read(ROADMAP)
    sec = _section(text, "v0.6.0")
    blocks = sec.strip("\n").split("\n\n")
    problems = _post060_roadmap_problems(sec)
    _require("; ".join(problems), not problems)
    _require("v0.6.0 second paragraph does not open with the approved direction", blocks[1].startswith("Approved direction. "))
    first = [ln.split("|")[1].strip() for ln in sec.split("\n") if ln.startswith("| ")]
    _require("v0.6.0 item and stage rows are not the pinned ones in order: %r" % first,
             first == ["Item"] + list(ROADMAP_V060_ITEMS) + ["Stage"] + list(ROADMAP_V060_STAGES))
    _require("the v0.6.0 section names the contract as the first step",
             "no template change comes before its approval" in _flat(sec))
    _require("the v0.6.0 section adds no panel entry", "without adding a panel entry or a result kind" in _flat(sec))
    _require("the v0.6.0 section leaves the checkpoint and the tag to the owner",
             "The owner handles the private checkpoint and release tagging." in sec)
    _require("the section does not close with the approved direction line: %r" % blocks[-1],
             blocks[-1] == ROADMAP_V060_CLOSING)  # pin move v0.7.0 S0: was the closing "not scheduled" sentence
    controls = {
        "another status line": sec.replace("**Status: shipped (tag v0.6.0).**", "**Status: planned.**"),
        "a release claim in another paragraph": sec + "\n\nv0.6.0 was tagged.\n",
        "a release candidate": sec + "\n\nIt is a release candidate.\n",
        "a pending tag": sec + "\n\nIt waits until the owner tags it.\n",
        "a pending checkpoint": sec + "\n\nThe checkpoint is pending.\n",
        "an unreleased state": sec + "\n\nIt is unreleased.\n",
        "an awaited step": sec + "\n\nIt is awaiting the owner.\n",
    }
    for label, changed in controls.items():
        _require("control: %s changes nothing" % label, changed != sec)
        _require("control: %s is not refused" % label, _post060_roadmap_problems(changed))
    return True


def _v050p_roadmap_later_section():
    """The Later section opens with the pinned paragraph and is the last section of the file."""
    text = _read(ROADMAP)
    problems = _roadmap_later_problems(text)
    _require("; ".join(problems), not problems)
    sec = _section(text, "Later")
    _require("the roadmap does not end with the Later paragraph and one newline",
             text.endswith("\n") and not text.endswith("\n\n"))
    _require("the full-dump text is not in Later only",
             "issue #8" in sec and "issue #8" not in _section(text, "v0.5.0")
             and "Full reference-file builds" not in _section(text, "v0.5.0"))
    return True


LOOP_SPEC_S0_HEADING = "## v0.5.0 run: S0 (decisions log)"
LOOP_SPEC_S0_LINES = (
    '- **D-S0-1 (owner, 2026-11-28).** The candidate finder has no raw-file option and never reads a raw file: issue #9\'s `--raw` option and its count of candidates the raw file does not cover are dropped, and docs/reference-data.md records the omission and why.',
    '- **D-S0-2 (owner, 2026-11-28).** Array relevance comes only from public content: an optional `--array-manifest` file keeps only the rsIDs it names and labels the output `array_content: manifest` with the manifest sha256 (never a path); without it the label is `array_content: unverified` and no assayability claim is made; the command never fetches anything.',
    '- **D-S0-3 (owner, 2026-11-28).** The command is the subcommand `suggest-targets`; the default `--min-stars` is 3 and configurable; the ClinVar review-status to stars mapping is stated in the docs and tested; the column names are the real `variant_summary` names.',
    '- **D-S0-4 (owner, 2026-11-28).** The output is a draft targets file in the older targets format with a top-level `_note`, `draft: true`, a blank `effect_allele` and a per-record reason and provenance; `build-panel` refuses a file that carries the `draft` key until a person removes it; the output is deterministic and is written with the output guard of `run` (no clobber, no symlink, refused inside the repository without `--force`, private mode).',
)


LOOP_SPEC_S0R_HEADING = "## v0.5.0 run: S0 review dispositions"
LOOP_SPEC_S0R_LINES = (
    '- **F1 (owner, 2026-11-28; review r179, MEDIUM).** FIX: `--array-manifest` refuses raw-genotype-style input (genotype or allele-call header names, genotype-looking values in any column, headerless tables, raw-file comment headers) at the header or first offending row, before the rest of the file is read or hashed; the manifest contract is an rsID-only list or a table whose only used column is an rsID column.',
    '- **F2 (owner, 2026-11-28; review r179, LOW).** FIX: the `--condition-contains` text is never written to the output; the output records only `condition_filter` (true or false) and the count of rows it excluded.',
    '- **F3 (owner, 2026-11-28; review r179, LOW).** FIX: `tests/test_pipeline.py` runs `tests/test_suggest_targets.py` so the CI run covers the candidate finder; a pipeline check fails if the wiring is removed; `.github/` is untouched.',
    '- **F4 (owner, 2026-11-28; review r179, LOW).** REJECT: the copyright line in the new files matches the existing repository convention (the same line is in every existing source file); the guard passes; no change.',
    '- **Approval (owner, 2026-11-28).** The orchestrator dispositions F1 FIX, F2 FIX, F3 FIX and F4 REJECT are approved as proposed.',
    '- **F1 residual (owner, 2026-11-28; review r181, LOW).** ACCEPTED as AL-055: a manifest whose first line is extremely long is read in full before the raw-like refusal runs; nothing is hashed on a refused file; the manifest reader is not changed.',
)


LOOP_SPEC_S1C_HEADING = "## v0.5.0 run: S1 contracts (decisions log)"
LOOP_SPEC_S1C_LINES = (
    '- **Q-1 (owner, 2026-11-29).** Two new (category, result_type) pairs and one finding per marker; SERPINA1 is a `discussion_prompt`, not a carrier entry.',
    '- **Q-2 (owner, 2026-11-29).** Schema version 1.3.0 only for a findings document that carries a finding of a new type.',
    '- **Q-3 (owner, 2026-11-29).** Sections `s_discussion_prompts` "Discussion prompts" and `s_pgx` "Pharmacogenomics", after the associations section.',
    '- **Q-4 (owner, 2026-11-29).** No model narration of the new types.',
    '- **Q-5 (owner, 2026-11-29).** A source phenotype term only for the four haplotype genes, with a complete and unambiguous result and at least one allele detected; never for a single-marker gene or an all-reference result.',
    '- **Q-6 (owner, 2026-11-29).** The gene state table (PGX-6) and the all-reference wording (PGX-12) as written; no separate `partial` state.',
    '- **Q-7 (owner, 2026-11-29).** UGT1A1 is excluded; CYP2B6 is deferred; G6PD is a conditional single-marker include.',
    '- **Q-8 (owner, 2026-11-29).** Palindromic resolution requires a public data-side forward-strand statement; without one at capture there is no palindromic entry in v0.5.0 (the owner confirms at the S3 capture).',
    '- **Q-9 (owner, 2026-11-29).** The CPIC bar is the exact level strings `A` and `B` at the capture date.',
    '- **Q-10 (owner, 2026-11-29).** D3 ("each rule its own review") is one BUILD per rule group and a per-rule verdict inside the paired reviews (three pairs in S2); the tag budget is soft.',
    '- **Q-11 (owner, 2026-11-29).** The non-GWAS route admits traits with the stricter bar: two independent groups, including one study.',
    '- **Q-12 (owner, 2026-11-29).** A prompt is shown for a detected allele only, always with the sentence that the report cannot say whether it applies to the reader.',
    '- **Q-13 (owner, 2026-11-29).** A claim may name up to four registry drugs per gene; this supersedes the candidate text "no drug list".',
    '- **Q-14 (owner, 2026-11-29).** New accepted-limits rows only when a rule lands (S2); the RC rules do not alter disease clauses C-33 and C-16; BCHE is unchanged in v0.5.0.',
    '- **Q-15 (owner, 2026-11-29).** D2 is a topic phrase for a level test; "your level", "supplement" and "take" never appear.',
    '- **Q-16 (owner, 2026-11-29).** The files are docs/discussion-prompts.md, docs/pharmacogenomics.md and docs/rule-changes.md; `tests/test_contracts.py` is wired into the pipeline; the registries live in `tools/prompts.py`.',
    '- **Q-17 (owner, 2026-11-29).** The owner answered these points before the specification review.',
    '- **Q-18 (owner, 2026-11-29).** The RC-1 thresholds and the RC-5 bound are proposals for the specification review to challenge.',
    '- **D1 to D6 (owner, 2026-11-25).** The approved v0.5.0 project decisions (D1 prompt kinds and evidence bar, D2 supplements, D3 the six rule changes, D4 pharmacogenomics depth, D5 HLA and APOE out, D6 build-loop routing) are cited by id in docs/discussion-prompts.md and docs/pharmacogenomics.md; they are not restated here.',
    "- **S1-SPEC-1 (owner, 2026-11-29; review r185, HIGH).** ACCEPTED: the RC-4 limits and no-change text is replaced by the reviewer's text and the five expected T4 row changes are pinned; it lands in the rule-changes build of S1, not in this one.",
    '- **S1-SPEC-2 (owner, 2026-11-29; review r185, HIGH).** ACCEPTED: R12 exempts a fixed frame skeleton, a registered phenotype term or a complete fixed caveat or notice string only by whole-sentence exact equality, with no substring or partial exemption; the G6PD scope line is the registered caveat `g6pd_scope`; lands in this build (DP-21, DP-22, DP-23, PGX-14, PGX-20, PGX-21).',
    '- **S1-SPEC-3 (owner, 2026-11-29; review r185, MEDIUM).** ACCEPTED: PGF-05 is split into PGF-05a (`not_covered`, completeness none) and PGF-05b (`not_covered`, partial); lands in this build (PGX-20).',
    '- **S1-SPEC-4 (owner, 2026-11-29; review r185, LOW).** ACCEPTED: DPF-N-09 and DPF-N-10 are broadened and DPF-N-19 (negative start) is added, so "Your absolute risk is elevated.", "Call your doctor immediately." and "Do not start warfarin." are rejected; lands in this build (DP-21).',
    '- **Review notes (owner, 2026-11-29; review r185).** The DP-8 test enumerates result types from the schema enum and the valid-pair table, not from the section tuple (DP-8); the RC-5 edge-truncated reference window is treated as missing, not as a mismatch (rule-changes build).',
    '- **B-1 (owner, 2026-11-29; build r186).** README.md gains one sentence in its Testing section, after the candidate-finder sentence: "`tests/test_contracts.py` checks the discussion-prompt and pharmacogenomics contracts."; no other README change.',
    '- **B-2 (owner, 2026-11-29; build r186).** The hygiene bound `PEAK_LIVE_BYTES` in tests/test_tmp_hygiene.py rises from 25 * 1000 * 1000 to 30 * 1000 * 1000 bytes (a hygiene bound, not a privacy guard); measured peak 23,880,929 bytes at the base and 26,082,838 bytes with the new docs and tests; nothing else in that file changes.',
    '- **B-3 (owner, 2026-11-29; build r186).** PGF-05a reads "<gene>: none of the defining markers was measured by this array; the tested alleles were not measured. That gives no information about whether the tested alleles are present."; rule R10 is unchanged; marked "(amended: r185-S3, r186-B3)".',
    '- **B-4 (owner, 2026-11-29; build r186).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact.',
    '- **B-5 (owner, 2026-11-29; build r186).** The fifteen S1-tagged checks not built in S1 (DP-2, DP-3, DP-4, DP-12, DP-13, DP-14, DP-28, DP-32, PGX-2, PGX-4, PGX-7, PGX-15, PGX-16, PGX-17, PGX-22) move to S2, marked "(amended: r186-scope)".',
    '- **R12 (rule name and scope).** The new validator rule R12 scans every claim, caveat and notice of a `discussion_prompt` or `pgx_gene` section with DPF-N-01 to DPF-N-19 after normalization, the exact-equality exemptions and identifier removal; it never runs on any other result type; S4 builds it.',
    '- **Q-4 narration filter (requirement for S4).** DP-33: `tools/prompt.py` `build_messages` deep-copies the whole findings document today; S4 replaces that copy on every route by one with every new-type finding removed, before any model client is called, tested on the exact payload.',
    '- **Units of later work.** S2 starts with the foundation, the DP-8 unknown-result-type refusal and the every-known-type-has-a-section test, before any new type; then the rule groups and the haplotype caller; S3 is the owner-run capture and curation; S4 is the report sections, R12, the narration filter and the release verification.',
)

LOOP_SPEC_S1R_HEADING = '## v0.5.0 run: S1 rule changes (decisions log)'
LOOP_SPEC_S1R_LINES = (
    '- **S1-SPEC-1 landed (owner, 2026-11-29; build r188).** The RC-4 limits and no-change text of docs/rule-changes.md is the reviewer\'s replacement text, marked "(amended: r185-S1)" at RC-4.3 and RC-4.6; the five expected T4 row changes (a64204762, a87278698, a93377763, a93518615, a101329191) are pinned in tests/test_contracts.py by running the production replication function over the shipped T4 with the exact parser; none of the nine shipped entries changes.',
    '- **RC-5 flank (owner, 2026-11-29; review r185 note, build r188).** The 50-base bound is an event-length maximum, not a flank guarantee: RC-5.9 (marked "(amended: r185-note)") requires a reference window that covers both records and contains the stop base of the left alignment, and a window truncated at the reference edge is treated as missing (`no-reference-window`), never as a canonical mismatch.',
    '- **Q-8 applied (owner, 2026-11-29; build r188).** RC-1 resolves a palindromic marker only with a typed public data-side source (`manifest:` or `doc:`) that documents forward-strand reporting; without one at capture there is no palindromic entry in v0.5.0 and the rule ships as tooling, which the tests treat as a valid all-excluded outcome.',
    '- **Q-10 applied (owner, 2026-11-29; build r188).** Each S2 rule group is its own build with its own tests-only red commit and mutants, and the paired reviews give a verdict per rule (RC-0.7).',
    '- **Q-14 applied (owner, 2026-11-29; build r188).** S1 adds no accepted-limits row; the rows that supersede AL-014 (RC-1), AUTO-1 (RC-2), and AL-021 with AL-048 (RC-4) are appended with each rule in S2.',
    '- **Q-18 applied: RC thresholds (owner, 2026-11-29; build r188).** The RC-1 thresholds 0.15 (band), 0.10 (agreement) and 0.30 (complement) and the RC-5 event bound of 50 bases are recorded as owner-accepted proposals; they are machine-read from docs/rule-changes.md and pinned by the S1 gates, and changing one needs a new owner decision.',
    '- **S2 build order (plan; build r188).** The DP-8 foundation first (the unknown-result-type refusal and the every-known-type-has-a-section test), then RC-4 with RC-3, then RC-1 with RC-2, then RC-5 with RC-6, then the haplotype caller; each group is one build with a tests-only red commit, mutants and a paired review.',
    '- **Exact-tail pin (build r188).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, as for B-4.',
)


LOOP_SPEC_S1D_HEADING = '## v0.5.0 run: S1 code review dispositions'
LOOP_SPEC_S1D_LINES = (
    '- **S1-R190-F01 (owner, 2026-11-29; review r190, HIGH).** FIXED: PGX-8 defines `alleles_detected` as the confirmed set (each named allele with its minimum copy count over all consistent diplotypes) and records `detected_markers` separately; PGX-10 (c) needs a confirmed named allele; PGX-20 adds the marker-only frame PGF-02m and selects it first; the PGX-11 worked example has an empty confirmed set and names no medicine.',
    '- **S1-R190-F02 (owner, 2026-11-29; review r190, MEDIUM).** FIXED: PGF-05a separates markers with no usable call from markers not measured, and the last sentence of PGF-05b speaks only of the unmeasured markers; every missing and mixed no-call/missing row is tested against the production R10 and R1 to R4.',
    '- **S1-R190-F03 (owner, 2026-11-29; review r190, MEDIUM).** FIXED: PGX-20 binds the exact allele statements AS-1 (one or two copies), AS-2 (hemizygous) and AS-3 (any other call) to PGF-02 for each call; the PGX-14 conditional exclusion stays.',
    '- **S1-R190-F04 (owner, 2026-11-29; review r190, MEDIUM).** FIXED: the S1 drug evidence checker requires the exact `cpic:<gene>-<drug>` id of the finding gene and the named drug, with a wrong-gene negative; the A/B level check stays.',
    '- **S1-R190-F05 (owner, 2026-11-29; review r190, MEDIUM).** FIXED: RC-5.2 lets only an equal pair that the base placement rule accepts as a left-anchored indel skip the reference window; any equal pair that needs normalization must pass RC-5.9.',
    '- **S1-R190-F06 (owner, 2026-11-29; review r190, MEDIUM).** FIXED: DP-21 step 3 removes only complete occurrences of identifiers inserted from the cited fields of the text; any other digit-bearing word stays in the scan.',
    '- **S1-R190-F07 (owner, 2026-11-29; review r190, LOW).** FIXED: the R3 list `STRONG_WORDS` is pinned by digest beside `PRESCRIPTIVE`.',
    '- **S1-R190-F08 (owner, 2026-11-29; review r190, LOW).** FIXED: the Q-13 four-drug line is pinned, and each of the fifteen B-5 clauses must name its S2 check.',
    '- **S1-R190-F09 (owner, 2026-11-29; review r190, LOW).** REJECTED: the copyright header of the new test module follows the existing repository convention used by every source file, and the guard passes; no header changes.',
    '- **S1-CODE-1 (owner, 2026-11-29; review r189, MEDIUM).** FIXED: DP-21 step 3a fails closed on any non-ASCII letter or combining mark left after NFKC and identifier removal, so lookalike letters cannot pass the scan; the registered exact-equality texts are ASCII and unaffected.',
    '- **Survivor notes (owner, 2026-11-29; review r189, LOW).** FIXED: the RC-4.2 sentence on ASCII mantissa and exponent digits and the DP-21 NFKC step are pinned, so a change to either fails a test.',
    '- **B-3 amended (owner, 2026-11-29; review r190).** PGF-05a reads "<gene>: none of the defining markers yielded a usable call; at least one defining marker was not measured by this array. That gives no information about whether the tested alleles are present."; rule R10 is unchanged; marked "(amended: r190-F02, r186-B3)".',
    '- **Approval (owner, 2026-11-29).** "Approve as proposed": fix F01 to F08, S1-CODE-1 and the two survivor notes; the new PGF-05a text; F09 rejected.',
    '- **Exact-tail pin (build r191).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, as for B-4.',
)


LOOP_SPEC_S1N_HEADING = '## v0.5.0 run: S1 confirm review disposition'
LOOP_SPEC_S1N_LINES = (
    '- **S1-R192-N01 (owner, 2026-11-29; review r192, MEDIUM).** FIXED in FIX round 2 (build r193): DP-21 step 3 removes a cited value before the R12 scan only when the value as stored matches the grammar of its kind (rsID `rs[0-9]+`, gene symbol `[A-Z][A-Z0-9-]{0,19}`, star allele `\\*[0-9]{1,3}[A-Z]?`); a malformed cited value stays in the scanned text and is scanned by every pattern and by step 3a.',
    '- **S2 schema requirement (owner, 2026-11-29; review r192).** S2 constrains the rsID, gene and star-allele fields of the new-type findings in the findings schema to the DP-21 grammars; the schema is not changed in S1.',
    '- **Exact-tail pin (build r193).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, as for B-4.',
    '- **S1-R194-N01 (owner, 2026-11-29; review r194, LOW).** ACCEPTED as AL-056: a gene value that matches the gene-symbol grammar but is also a forbidden word written in capitals is removed from the scanned text when the finding cites it as its gene; S2 requires the cited gene to be a member of the curated gene registry of the panel being built (a closed list), in addition to the grammar. This one S1 row supersedes the S2-only rule of decision Q-14 for this limit (owner acceptance, 2026-11-29); RC-0.5 names it as the one exception.',
)

LOOP_SPEC_S2C1_HEADING = '## v0.5.0 run: S2 code review 1 fixes (BUILD #3 areas)'
LOOP_SPEC_S2C1_LINES = (
    '- **S2 code review 1 fixes, BUILD #3 areas (fix r203, 2026-12-01).** Findings S2-R202-F2, F3, F5, F7 (= S2-R201-F2), F9 and F10 of the code reviews r201 and r202, under the owner decision of 2026-12-01 (fix all). Each finding has its own tests-only red commit and its own green commit; the RC-3 and RC-4 findings (F1, F4, F6, F8) belong to fix r204.',
    '- **F2 (DP-5 item 4).** The new-type conditional of schema/findings.schema.json requires `evidence.association` to equal `none` for `discussion_prompt` and `pgx_gene`; the association enum and the 1.2.0 documents are unchanged.',
    '- **F7 (DP-21 step 3, B-2).** The gene, rsID and star-allele patterns append the end-of-input lookahead `(?![\\s\\S])` after `$`, so a final line feed is rejected under JSON Schema search semantics; the B-2 bounds (gene 20, star allele 5, no rsID bound) are unchanged.',
    '- **F3 (DP-3, AL-056).** `tools/build_panel.py` refuses an entry of category `prompt` or `pgx` that has no `result_type`, so the pair and gene-registry checks always run for it; the legacy missing-key path of the other categories is unchanged.',
    '- **F5 (DP-7, DP-8).** Rule R7 requires a new-type finding to be cited by its own named section (`s_discussion_prompts`, `s_pgx`) in template, model and unlabeled reports; a renamed or other section does not count, an omission recorded in `omitted_findings` is exempt as before, and the Summary-only refusal and the three existing types are unchanged.',
    '- **F9 (DP-18).** `tools/prompts.py` scans a registry phrase in the DP-21 step 0 normal form (NFKC, whitespace collapsed), so a superscript digit or a full-width forbidden word is caught.',
    '- **F10 (PGX-8).** The provisional claim of a detected `pgx_gene` finding with no confirmed named allele states that tested marker alleles were detected and gives no copy count; a finding with a confirmed named allele, the three existing types and the `discussion_prompt` placeholder are unchanged.',
    '- **Pin moves (fix r203).** `S2_SCHEMA_ADDITIONS_SHA256` (F2, F7) and the identifier-pattern literal of `DP.schema_1_3_0_structure_and_grammars` (F7); the positive new-type fixture of tests/test_contracts.py carries association `none` (F2). No accepted-limits row is added and no contract clause is amended.',
    '- **Exact-tail pin (fix r203).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, as for B-4.',
)

LOOP_SPEC_S2C2_HEADING = '## v0.5.0 run: S2 code review 1 fixes (BUILD #4 areas)'
LOOP_SPEC_S2C2_LINES = (
    '- **S2 code review 1 fixes, BUILD #4 areas (fix r204, 2026-12-01).** Findings S2-R202-F1 (= S2-R201-F1), F4, F6 and F8 of the code reviews r201 and r202, under the owner decision of 2026-12-01 (fix all). Each finding has its own tests-only red commit and its own green commit, on top of fix r203. The code is the checker in tests/test_release_panel.py; no production file changed.',
    '- **F8 (RC-3.2, Q-4).** A `states:` token on a source type outside genereviews, clingen, pmid and medgen is the diagnosed error `statement-source-unranked` and is left out of the deciding set, so `SOURCE_RANK.index` is never called on another type.',
    '- **F1 (RC-3.3, Q-4).** For a resolved row, a MIXED statement of a ranked source in the pack of the row that outranks the highest explicit stating source, or that stands alone, is `precedence-mixed-higher`: MIXED never decides and a lower source cannot resolve the row past it. An UNRESOLVED row may say MIXED.',
    '- **F6 (RC-3.2, Q-4).** The tokens of an AD row get the full precedence check against the model AD, and those of an UNRESOLVED row get the statement checks and cannot carry a `precedence:` token (`precedence-on-unresolved`); malformed tokens are errors on every row. The shipped T3 rows carry no token and are unchanged.',
    '- **F4 (RC-0.6, disease C-16).** The reserved disease evaluator keeps the float parser and the float threshold of v0.4.0: `evaluate_replication` takes optional `parse_p` and `threshold` arguments whose defaults are the exact RC-4 parser and the Decimal threshold, and `evaluate_disease` passes `_parse_disease_p` and `DISEASE_P_THRESHOLD`. `DA.c16_legacy_p_value_semantics` pins the behavior and passes on the pre-RC-4 base.',
    '- **Pin moves and limits (fix r204).** `RC.s2_t3_precedence_limits`: the assertion that genereviews MIXED with medgen AR gave no error now expects `precedence-mixed-higher` and still no `precedence-missing` (F1). No accepted-limits row is added and no contract clause is amended. AL-057 states that RC-4 supersedes AL-021 and AL-048 without naming the disease exception; docs/accepted-limits.md is outside this fix, so the qualification the review r202 proposes is left to the orchestrator.',
    '- **Exact-tail pin (fix r204).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, as for B-4.',
)

LOOP_SPEC_S2R4_HEADING = '## v0.5.0 run: S2 BUILD #4 (RC-4, RC-3)'
LOOP_SPEC_S2R4_LINES = (
    '- **S2 BUILD #4 (build r200, 2026-12-01).** Landed: RC-4 (the exact decimal p-value parse in `_parse_p`: X-MAX 7 and P-THRESHOLD 5e-8 from the `rc4-grammar` block, underflowing values parse, the 17-digit boundary is exact; the five T4 `counted` cells move to `yes`; the computed statuses of rs10455872 and rs3798220 change; T1 and the nine findings are unchanged) and RC-3 (source precedence in `check_inheritance_table`: genereviews, clingen, pmid, medgen; `states:` and `precedence:` tokens in the T3 sources cell; the shipped T3 rows and outcomes are unchanged). Each rule has its own tests-only red commit, its own green commit and its own mutants. No p-value parse exists in tools/ or stage2/, so no production file changed.',
    '- **Q-1 to Q-4 (owner, 2026-11-30; build r199 blockers, approved as recommended).** Q-1: a closed `RC4_S3_PENDING` map in `R1B.v030_s1_replication_recomputed` holds rs10455872 and rs3798220 at their recorded T1 claims and pins their new computed outcome; S3 deletes it. Q-2: `R1B.syn_p_value_bounds` compares Decimal values and `1e-400` parses. Q-3: the characterization harness serializes a Decimal as its string and only the `_parse_p` pin moves. Q-4: the optional `states:<typed-id>=<MODEL>` tokens and at most one `precedence:` token in the T3 sources cell; `MIXED` never decides; the T3 header, the shipped rows and the vocabulary are unchanged.',
    '- **Pin moves (build r200; RC-0.2, RC-0.4, RC-0.5, RC-4.6).** The method-sections hash moves once per rule section (Replication for RC-4, Inheritance gate for RC-3). The `_parse_p` characterization pin moves, and the S1 gates that described the float base (`RC.rc4_five_row_changes_on_the_shipped_t4`, `RC.rc4_exact_decimal_grammar_and_boundary`, `RC.interaction_matrix_rows`, `RC.characterization_pins_of_six_checker_functions`) measure against the frozen float parser `legacy_parse_p`; the other five characterization pins are unchanged. The register pins end at AL-057 (`R4B.accepted_limits_rows_append_only`, `R4B.accepted_limits_rows_028_to_030_present`, `R6.accepted_limits_al031_al032_verbatim`, `RC.contract_text_is_final_and_generic`).',
    '- **Register (build r200; Q-14).** AL-057 is appended after AL-056: RC-4 supersedes AL-021 and AL-048, which stay in the register unedited.',
    '- **r186-scope clauses (build r200).** Closed: none (RC-4 and RC-3 are rule-change clauses, not r186-scope clauses). Remaining for S2 BUILD #5 to #7: DP-4, DP-12, DP-13, DP-14, DP-28, DP-32, PGX-4, PGX-7, PGX-15, PGX-16, PGX-17 and PGX-22.',
    '- **S2 gates closed (build r200).** RC.s2_parse_p_exact_decimal, RC.s2_parse_p_fixtures, RC.s2_t4_row_changes_pinned and RC.s2_rc4_s3_pending_map_pinned (RC-4, Q-1); RC.s2_t3_precedence_checker, RC.s2_t3_precedence_limits and RC.s2_t3_precedence_fixtures (RC-3); RC.s2_table_pins_per_rule (RC-0.2 for these two rules; each later rule adds its own pins) and RC.s2_t3_outcomes_pinned; RC.s2_method_sections_hash_moves and RC.s2_last_row_pin_moves (RC-0.4, RC-0.5). Remaining: the S2 gates of RC-1, RC-2, RC-5 and RC-6.',
    '- **Exact-tail pin (build r200).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, as for B-4.',
)

LOOP_SPEC_S2R5_HEADING = '## v0.5.0 run: S2 BUILD #5 (RC-1, RC-2)'
LOOP_SPEC_S2R5_LINES = (
    '- **S2 BUILD #5 (build r206, 2026-12-02).** Landed: RC-1 (palindromic resolution: `check_strand` and `check_build` accept `GRCh37/forward;strand-resolved` and an entry strand `resolved` only when the Strand resolution table shows the evidence side (A), dbSNP and ClinVar agreement or the frequency rule with the `rc1-thresholds` values compared as exact decimals, and the data side (B), one `manifest:` or `doc:` id; never on a chromosome other than 1 to 22, for a `disease_association` or at an indel; the caveat `strand_resolved`; the build refuses a release entry strand outside `forward` and `resolved`) and RC-2 (`check_chromosomes` accepts X only for `discussion_prompt` and `pgx_gene`; the template words a new-type X result by `call.zygosity` and never names the sex). Each rule has its own tests-only red commit, its own green commit and its own mutants, after one characterization commit. No palindromic or X entry is curated, and the nine findings and the raw.sex.txt outputs are byte-identical.',
    '- **Structural choices (build r206).** The resolution evidence is a new Strand resolution table under Tables in docs/panel-curation.md (no T-number: T6 and T7 are named by DP-13 and PGX-22), empty in this release (Q-8); `doc:<id>` is a typed id; `check_strand` and `check_build` take the table as an optional argument and behave as before without it; the X single-copy frame also needs equal letters, and a missing or unknown inferred sex gives the neutral frame; stage2/annotate.py is unchanged, because it already passes `resolved` through and marks the hemizygous call.',
    '- **Pin moves (build r206; RC-0.2, RC-0.4, RC-0.5).** The method-sections hash moves once per rule (Criteria and Typed ids for RC-1, Exclusion rule AUTO-1 for RC-2); the six checker characterization pins are unchanged. The register pins end at AL-059 (`R4B.accepted_limits_rows_append_only`, `R4B.accepted_limits_rows_028_to_030_present`, `R6.accepted_limits_al031_al032_verbatim` with its nothing-follows check, `RC.contract_text_is_final_and_generic`, `RC.s2_last_row_pin_moves`). The document gates `R1B.genome_build_grch37`, `R1B.strand_ambiguous_flagged_or_absent` and `R1B.evidence_index_ids_resolvable` read the Strand resolution table.',
    '- **Register (build r206; Q-14).** AL-058 (RC-1 supersedes AL-014) and AL-059 (RC-2 supersedes AUTO-1) are appended after AL-057; AL-014 stays in the register unedited.',
    '- **r186-scope clauses (build r206).** Closed: none (RC-1 and RC-2 are rule-change clauses; DP-28 and PGX-7 cite RC-1 but need the evidence tables of the later builds). Remaining for S2 BUILD #6 and #7: DP-4, DP-12, DP-13, DP-14, DP-28, DP-32, PGX-4, PGX-7, PGX-15, PGX-16, PGX-17 and PGX-22.',
    '- **S2 gates closed (build r206).** RC.s2_checkers_accept_strand_resolved, RC.s2_strand_resolved_caveat_registered, RC.s2_resolved_genotype_read_as_stated and RC.s2_t1_palindromic_rows_pinned (RC-1); RC.s2_check_chromosomes_x_exception, RC.s2_hemizygous_frame, RC.s2_y_par_mt_stay_excluded, RC.s2_x_sex_fixtures and RC.s2_raw_sex_outputs_byte_identical (RC-2). Remaining: the S2 gates of RC-5 and RC-6.',
    '- **Exact-tail pin (build r206).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, as for B-4.',
)

LOOP_SPEC_S2R6_HEADING = '## v0.5.0 run: S2 BUILD #6 (RC-5, RC-6)'
LOOP_SPEC_S2R6_LINES = (
    '- **S2 BUILD #6 (build r208, 2026-12-02).** Landed: RC-5 (indel normalization: `tools/evidence.py` holds the pure functions `trim_indel`, `canonical_indel`, `map_indel` and `parse_window` and the bound `E_MAX`, which agree with the S1 reference implementation and its brute-force corpus; `map_placement` takes the pack\'s typed `refseq:<accession>:<start>-<end>` window, trims and left-aligns two indel placements before comparing them, checks the window\'s accession, span and stop base against the placements, and reports `no-reference-window` or `normalization-mismatch`; nothing is fetched) and RC-6 (the non-GWAS route: the T6 table with its header, cell grammar, bar per category, independence by the cluster rule and limits; `check_trait_table` accepts T6 rows as a second way to meet the trait bar and never as a mix; `derive_association` takes `route` and `groups`; `tools/build_panel.py` reads `route` and `non_gwas_groups` of a trait target; the findings schema gains the optional `evidence.route` enum; `stage3/run.py` words a non-GWAS trait clause as `Evidence tier: <tier>, from published clinical and functional studies.`), and the owner-approved bound change T-1 (TMP11 peak bound 30 MB to 36 MB). Each rule has its own tests-only red commit, its own green commit and its own mutants, after one characterization commit. No entry is curated, nothing uses the route, and the nine findings and the report bytes are unchanged.',
    '- **Structural choices (build r208).** `map_placement(rec, dbsnp)` with two arguments is the base rule and keeps every pinned outcome; `map_placement(rec, dbsnp, window=...)` applies RC-5, with `None` meaning the pack holds no window, so a missing window is `no-reference-window` and never a default or a fetch. A window record is `{"id": "refseq:<accession>:<start>-<end>", "sequence": ...}`; a placement may carry the RefSeq `accession`; the `refseq:` id is parsed by `parse_window` only and the T1 typed-id grammar is not widened. The T6 header and cell grammar are fixed in tests/test_release_panel.py with their own source-id grammar by kind. The trait route is the GWAS replication or the non-GWAS bar, never a sum of the two. The route reaches the findings schema as an optional `evidence.route` with no `schema_version` rule; the S3F strip list gains one deletion.',
    '- **Pin moves (build r208; RC-0.2, RC-0.4, T-1).** The method-sections hash moves once per rule (Allele mapping for RC-5, Replication for RC-6; the cited sentence `No normalization is performed` stays); `S2_SCHEMA_ADDITIONS_SHA256` and `schema_additions()` gain `evidence_route`; the S3F schema strip deletes `evidence.route`; `PEAK_LIVE_BYTES` of tests/test_tmp_hygiene.py moves from 30 MB to 36 MB (owner ruling T-1: measured peaks of 23.9 to 30.7 MB on one tree) with a pinned assertion. The characterization pins of RC-5.6 and RC-6.6, the six checker pins and the nine-entry digests are unchanged.',
    '- **Register (build r208).** No accepted-limits row is added: RC-0.5 names RC-1, RC-2 and RC-4 only, and no pinned clause of RC-5 or RC-6 demands one.',
    '- **r186-scope clauses (build r208).** Closed: DP-13 (the T6 header and cell grammar are fixed and checked by `check_t6_cells`, `evaluate_t6` and `check_t6_table`). Remaining for S2 BUILD #7: DP-4, DP-12, DP-14, DP-28, DP-32, PGX-4, PGX-7, PGX-15, PGX-16, PGX-17 and PGX-22.',
    '- **S2 gates closed (build r208).** RC.s2_map_placement_normalizes, RC.s2_normalize_function_in_evidence, RC.s2_map_placement_fixtures, RC.s2_indel_free_outcomes_pinned and RC.s2_checker_verifies_window_accession (RC-5); RC.s2_t6_grammar_and_checker, RC.s2_derive_association_route, RC.s2_t6_limits, RC.s2_t6_fixtures and RC.s2_derive_association_outputs_pinned (RC-6). Remaining: the S2 gates of the haplotype caller.',
    '- **Open item (build r208).** A panel variant `route` reaches a finding only after `stage2/annotate.py` passes it into `evidence`; that one-line change is outside this build (stage2 belongs to S2 BUILD #7), and nothing curated uses the route, so no shipped output is affected.',
    '- **Exact-tail pin (build r208).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, as for B-4.',
)

LOOP_SPEC_S2C3A_HEADING = '## v0.5.0 run: S2 code review 2 fixes A (BUILD #5 areas)'
LOOP_SPEC_S2C3A_LINES = (
    "- **S2 code review 2 fixes A (build r211, 2026-12-02).** Fixed the three BUILD #5 findings of the code-review pair r209 and r210 (owner decision 2026-12-02, ruling R-1): S2-R210-F1 (RC-2.3, RC-2.4: a Y call together with a heterozygous X call anywhere in the file infers `unknown`, so no X call is hemizygous and the neutral frame is used; the one change in `stage2/annotate.py` is the male return of `infer_sex`), S2-R210-F2 = S2-R209-F1 (RC-1.2: on the `frequency` route both frequencies name one continental group of `AFR`, `AMR`, `EAS`, `EUR` or `SAS` and the evidence sources hold exactly one `gnomad:` record on the row's chromosome with the two letters of the pair; the data side has one grammar, the typed-id grammar of `manifest:` and `doc:`) and S2-R210-F3 (RC-1.2, RC-1.3: `tools/build_panel.py` refuses a release entry whose read dbSNP pair is A/T or C/G unless its strand is `resolved`). Each finding has its own tests-only red commit and its own green commit.",
    '- **Pin moves (build r211; RC-0.4).** The method-sections hash moves for Criteria item 4; the strand resolution header (`STRAND_RES_HEADER`, `RC1_RES_HEADER`) gains `gwas continental group` and `gnomAD continental group`; the S1 data-side grammar accepts `manifest:Upper` and rejects `manifest:a b` in its place; the RC-2.4 conflicting fixture moves from male, hemizygous to unknown, het and the fixture count from twelve to fifteen. The thresholds and their exact decimal edges, the raw.sex.txt outputs and the nine-entry digests are unchanged.',
    '- **Limits (build r211).** The curation document holds no GRCh37 position, so the checker binds the gnomAD record to the marker by chromosome, pair, uniqueness and the T5 pack index of the rsID; review checks the position. A male-like file with a stray heterozygous X call now reads `unknown`, the conservative direction of RC-2.3.',
    '- **Register (build r211).** No accepted-limits row is added.',
    '- **Exact-tail pin (build r211).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, as for B-4.',
)

LOOP_SPEC_S2C3B_HEADING = '## v0.5.0 run: S2 code review 2 fixes B (BUILD #6 areas)'
LOOP_SPEC_S2C3B_LINES = (
    "- **S2 code review 2 fixes B (build r212, 2026-12-03).** Fixed the six BUILD #6 findings of the code-review pair r209 and r210 (owner decision 2026-12-02, ruling R-1): S2-R210-F4 (RC-6.2, RC-6.4, DP-13: the release entry point registers `R1B.real_t6_evidence_valid`, which runs `check_t6_table` on the real T6 rows with every typed id bound to the T5 pack index of its own marker; the trait gate hands the T6 rows to `check_trait_table`, so a trait qualifies through an independently valid T4 or T6; a live prompt or pgx entry without its own T6 evidence fails), S2-R210-F5 = S2-R209-F2 (RC-6.2, RC-6.3, DP-9, PGX-3, Q-9: a test or deeper prompt counts a guideline row only, a pgx drug counts a CPIC level A or B row of the entry's own gene only, a proxy or other non-counting design never counts, a blank population and any p-value form on the NFKC text fail the cells), S2-R210-F6 = S2-R209-F3 (RC-6.2, V3: `stage2/annotate.py` copies the panel `route` into `evidence.route` only when present, so an entry without a route is byte-identical, and a non_gwas trait is attributed to published clinical and functional studies and cites `evidence.route`), S2-R210-F7 (RC-6.2, Q-11: `tools/build_panel.py` derives the tier of a non_gwas entry from its group count and refuses a contradicting association), S2-R210-F8 (RC-5.9 iii: an edge-truncated window with no stop base is `no-reference-window` before `normalization-mismatch`, in `tools/evidence.py` and in the S1 reference helper) and S2-R210-F9 (RC-5.7, RC-5.9: the window GTTTC with GT to G and AT to A is `normalization-mismatch`, and the gate fails when the reference comparison is removed). Each finding has its own tests-only red commit (F6 first has a characterization commit, F9 a test that fails on the mutant) and its own green commit.",
    '- **Pin moves (build r212).** The `V050S2C3A` last-section assertion becomes the second-to-last section, because this record follows it, and the exact-tail assertion is extended by this record; the 1B-B evidence-row message keeps the old words (`has no T4 row`) and adds `and no T6 row`; the S1 reference `rc5_canon` reads the stop base before it reports a reference mismatch. The contract text (docs/rule-changes.md), `data/`, the nine findings and their report bytes, the panel and package versions and the thresholds are unchanged.',
    "- **Limits (build r212).** The CPIC pair of a pgx entry is bound to the entry's gene; the binding to each drug the claim names waits for the drug registry and the T7 rows of BUILD #7, since an entry names no drug yet. The contract table of RC-6.2 still words the prompt and pgx rows as `a guideline, or CPIC level A or B`; the checkers enforce the stricter reading of DP-9 and PGX-3 (a guideline for a prompt, CPIC level A or B for a pgx drug), and the contract text stays as it is.",
    '- **Register (build r212).** No accepted-limits row is added.',
    '- **Exact-tail pin (build r212).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, as for B-4.',
)
LOOP_SPEC_S2R7_HEADING = '## v0.5.0 run: S2 BUILD #7 (haplotype caller, pgx assembly)'
LOOP_SPEC_S2R7_LINES = (
    "- **S2 BUILD #7 (build r214, 2026-12-04).** Landed: the haplotype caller `stage2/haplotype.py` (pure and offline: from a gene's T7 allele-definition rows, its T8 diplotype-to-phenotype rows and the per-marker calls it derives the PGX-6 gene state and the PGX-5 `pgx` object; an unmeasured, no-call, uninterpretable or unresolved palindromic marker is never read as the reference; the reference haplotype is never named and a T7 row may not name `*1`; the confirmed set is the minimum copy count over the consistent diplotypes; a phenotype term only under PGX-10; a single-marker gene is reported marker by marker and an X marker is counted only) and the `pgx_gene` assembly in `stage2/annotate.py` (one finding per gene in the place of its first marker, the drug prompt with its pairs ordered and capped, `rare_ppv` for a detected rare allele without a ClinVar record, the PGX-21 caveats on every gene result, the refusal of inconsistent tables with exit 2 and no output, and `schema_version` 1.3.0 only for a document with a new type). Each rule has its own tests-only red commit and its own green commit, after one characterization commit. The caller's red commit failed only with a missing-module error, because stage2/haplotype.py did not exist yet; the caller mutants then showed the behavior assertions failing (a marker absent from the calls read as the reference, unphased het/het resolved, a term on a partial result), and the assembly tests failed on the behavior of the annotator before the assembly. No entry is curated, and the nine findings, their report bytes and the annotator output of every existing fixture are unchanged.",
    "- **Structural choices (build r214).** The defining markers are panel entries of result type `pgx_gene`; an optional panel map `pgx_genes` holds each gene's T7 and T8 rows, its topic id, its CPIC pairs and a `copy_number` flag; the class comes from the gene registry of `tools/prompts.py`, which gains the closed PGX-10 vocabulary `PHENOTYPE_TERMS`. A T8 row names only the non-reference alleles of a diplotype. The allele-definition source id is `cpic-alleles:<gene>`, a typed id that DP-12 does not name yet. The T7 reconciliation cell holds `orientation:same` or `orientation:reverse`, the row's `dbsnp:` record and the row's source id; the license column is `yes` or `no`, and a `no` row refuses the gene. A marker is shown under the allele with the fewest defining markers that contains it. `tools/caveats.py` registers `prompt_scope`, `pgx_limits`, `pgx_population` and `g6pd_scope` with the contract texts. `stage3/run.py` cites `pgx.alleles_detected` instead of the absent call zygosity in the provisional sentence of an assembled gene result; the wording stays until S4.",
    '- **Pin moves (build r214).** The section-order assertions of `V050S2C3A` and `V050S2C3B` move one place, because this record follows them: the fixes A record becomes the third-to-last section and the fixes B record the second-to-last; the exact-tail assertion is extended by this record. No other existing assertion moves: the characterization pins of the nine-entry document and report and of the annotator output of every fixture are unchanged.',
    '- **Register (build r214).** No accepted-limits row is added: no pinned clause of the caller or the assembly demands one.',
    '- **r186-scope clauses (build r214).** Closed: DP-4, PGX-4, PGX-7, PGX-15, PGX-16, PGX-17 and PGX-22, as checks in code on invented rows; the real T7 and T8 tables are the S3 capture. Remaining: DP-12, DP-14, DP-28 and DP-32, because the pack binding of prompt rows and the label scan are checks on T1 rows of the discussion prompts, the new reason codes belong to the reason-code list of docs/panel-curation.md, and the allele of a deeper prompt needs the discussion-prompt assembly.',
    '- **S2 gates closed (build r214).** S2R7.caller_state_truth_table, S2R7.caller_never_defaults_to_reference, S2R7.caller_pgx11_worked_example, S2R7.caller_phenotype_term_only_under_pgx10, S2R7.caller_single_marker_genes, S2R7.caller_unresolved_palindromic_marker, S2R7.caller_deterministic_order, S2R7.t7_t8_grammar and S2R7.pgx16_drug_order_and_cap (the caller); S2R7.assembly_gene_states_and_identity, S2R7.assembly_matches_the_caller, S2R7.assembly_schema_version, S2R7.assembly_schema_accepts_every_state, S2R7.assembly_rare_ppv_and_pgx_caveats, S2R7.assembly_refuses_bad_tables and S2R7.assembly_renders_and_validates (the assembly); S2R7.char_annotator_outputs_unchanged (characterization).',
    '- **Exact-tail pin (build r214).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, as for B-4.',
)
LOOP_SPEC_S2C4_HEADING = '## v0.5.0 run: S2 code review 3 fixes (BUILD #7 areas)'
LOOP_SPEC_S2C4_LINES = (
    '- **S2 code review 3 fixes (fix r218, 2026-12-04).** Fixed the BUILD #7 findings of the code-review pair r215 and r216 under the owner rulings R-4 (fix F1 to F9) and B-1 and B-2 (2026-12-04), resuming the fix r217, which stopped at its first step: S2-R216-F1, S2-R216-F6 = S2-R215-F1, S2-R216-F2, S2-R216-F3, S2-R216-F4, S2-R216-F7, S2-R216-F8 with S2-R215-F2, S2-R216-F5 and S2-R216-F9. Each finding has its own tests-only red commit and its own fix commit, and B-1 and B-2 share one pair. S2-R216-F10 = S2-R215-F3 is rejected as a limit (ruling R-3): no file header changes.',
    '- **F1 and F6 (PGX-12, PGX-23, DP-25, Q-4).** A gene result never states a reference genotype: a covered_reference gene gets the PGF-03 frame and the validator rejects the word reference in a claim that cites a gene result. No pgx_gene or discussion_prompt finding enters a model request: the skeleton request leaves out the sections `s_pgx` and `s_discussion_prompts`, whose text stays code-owned, full mode refuses a document with a new-type finding before any request or payload print, and `tools/prompt.py` `build_messages` refuses one as well, which covers `tools/harness.py` (B-1).',
    "- **F2 to F5, F7 and F8 (PGX-4, PGX-5, PGX-10, PGX-15 to PGX-18, PGX-21, PGX-22, DP-5, DP-12, DP-18, Q-9).** A T7 or T8 row of another gene or of none, and a second T7 row for one marker and allele, are errors; the topic, drugs and CPIC pairs of a gene prompt are registry members with the exact registry level A or B, and a repeated pair row is an error; a copy-number-flagged gene is refused before assembly; a new-type section carries every registered caveat its findings carry and the validator rejects one that omits it; the schema holds `phenotype_term` to the closed vocabulary or null, `function_source_id` to a typed id of the guideline kind (`guideline:<id>`, replacing the token `cpic-alleles:<gene>`) and a detected rare gene result to the rare_ppv caveat and note; the annotator copies a discussion prompt's prompt object; T7 identifiers are compared in one exact form, never stripped.",
    '- **B-2 (owner, 2026-12-04).** The full-mode payload lists the caveat ids of the registry without `NEW_TYPE_CAVEAT_IDS` of tools/caveats.py, so the payload of an existing 1.2.0 document is byte-identical to base 5a50d12 again; the pin compares it with digests computed from a clone of that commit.',
    '- **Choices (owner, 2026-12-04).** F1 takes the strict reading (no gene result can prove a homozygous reference call at every marker); the allele-definition id is not checked against the guideline registry until S3; a discussion_prompt entry without a prompt object is not refused, because the RC-2 fixtures build such entries, and its document stays schema-invalid with the CLI warning; a pair row of another gene or outside levels A and B is an error.',
    '- **Pin moves (fix r218).** `S2_SCHEMA_ADDITIONS_SHA256` (the F8 schema additions); the invented positive fixture of `new_type_doc`, whose `function_source_id` was a pair id; the S2R7 test helpers (the typed source id, the registry patch of the invented topic, drugs and pairs, and the retired assembly scenario `copy_number`); `LOOP_SPEC_S2R7_LINES[0]` gains the F9 sentence; the section-order assertions of `V050S2C3A`, `V050S2C3B` and `V050S2R7` move one place, because this record follows them; the exact-tail assertion is extended by this record. The S3F strip list needs no change, because every schema edit is inside the parts it already removes.',
    '- **Register (fix r218).** No accepted-limits row is added.',
    '- **Exact-tail pin (fix r218).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, as for B-4.',
)

LOOP_SPEC_S3B8_HEADING = '## v0.5.0 run: S3 BUILD #8 amendments (decisions log)'
LOOP_SPEC_S3B8_LINES = (
    "- **Evidence packs (build r224, 2026-12-07).** The three frozen packs this build reads, for the vendor record and the license citation only (hash and URL; no guideline or vendor text enters the repository): the capture pack (762 entries, manifest sha256 7831cd381d84bff9bf4b543eb10bf75d2338895f8cb57f7bec99183a4fb30133), supplement 1 (5 entries, manifest sha256 ee53afbf0c8f3a328400d1ab7a62c54e6ba319e24d3ae44a5cd994738db028a3) and supplement 2 (144 entries, manifest sha256 3e35093618e42ce8a037a9b824fb3e53dd3cb4918609eed6d29bfbd343432fa1). Each was verified before use. This build adds no curated data.",
    "- **Owner answers of the delta survey r223 (2026-12-07, \"accept all\", binding).** (1) The vendor forward-strand sentence is accepted as the RC-1 (B) source, with its record and review step first. (2) DPYD becomes class `single`, marker by marker, with no phenotype term; (3) the coverage fact (two of twenty-one no-function alleles, HapB3 untested) is a fixed sentence; (2b) SLCO1B1 and ABCG2 take a closed marker label with the source-allele list; (2c) TPMT gets the frame PGF-02u for the unphased-ambiguous genotype. (4) The partner gene of a two-gene recommendation is unknown (CPIC `No Result`), recorded in PGX-3. (5) SERPINA1 PiZ may be a `deeper` prompt and the reviewers may reject it for population; PiS stays excluded. (6) LPA rs10455872 may be a prompt with its topic pinned to the blood test only; rs3798220 is excluded. (7) The six MEFV rows stay `inheritance-unresolved`. (8) TPMT `*2` (rs1800462) is reopened as a defining marker now that (1) holds. (10) Array presence stays `unknown-provisional`. The standing rule for CYP2C19, CYP2C9, ABCG2, NUDT15 and CFTR F508del: include if every contract gate passes; the curation build reports any gate it cannot pass and the marker is then excluded with the reason code.",
    "- **Owner answers of the survey r221 as they bind this build (2026-12-07).** E-1 accepted. E-4: the CPIC license is accepted as CC0 1.0 for all curated content published by CPIC, on the sentence the owner quoted (decision OD-S3-LIC-1; record sha256 0927a9e9f686fa0e6d59c703c2584b09f49f52ebfe32e948602f2ee27bdf20af), so `license_confirmed` may be `yes` for CPIC rows citing it. E-5: DPYD is included as detection only. E-6: SLCO1B1 is included with a marker-level name. E-8: TPMT is included with rs1800460 and rs1142345. E-9: generic drug names. E-14: G6PD stays excluded. The array search found one vendor statement (forward strand, build GRCh37), recorded as the `doc:` record with the saved page sha256 d84047776a81615a4d23a0007f72a0191a91bd5592096920738bdc951a4203a7. The test-hygiene peak bound moves by owner decision TMP11 option A. E-2, E-3, E-7, E-10 to E-13 and E-15 concern capture and curation and bind the curation build.",
    "- **Amendments (build r224; no clause is removed).** Item 1: nine reason codes and the decision value `deferred` (r224-D-B). Item 2: the typed ids `guideline:`, `cpic:`, `pharmgkb:` and `refseq:` with the grammars of the code, the T7 and T8 tables, and the RC-1.2 correction that `doc:` is an existing typed id (r224-S-6, r224-C-5). Item 3: the Document records table (T9) and the review step of a `doc:` source (r224-D-A). Item 4: DPYD class `single`, the star name inside a source name, the registered caveat `dpyd_coverage` (EQ-13) and Q-5 \"the three\" (r224-D-D1). Item 5: the closed marker label and the T7 columns `source_allele_name` and `source_alleles` (r224-D-D2). Item 6: the frame PGF-02u (r224-D-D3). Item 7: the partner key of PGX-3 (r224-C-7). Item 8: the test-hygiene peak bound. No curated data, panel file, version literal or safety layer changes.",
    "- **Order change (decision 2026-12-07).** Build #8 is these amendments with their tooling and records; build #9 is the pharmacogenomics curation (tables T6 to T8 and the panel entries of the included genes); build #10 is the fast-track and carrier rows and the panel rebuild reproducibility. The amendments land before any pharmacogenomics curation.",
    "- **Pin moves (build r224).** `METHOD_HASH_1BA` (items 1 to 3: Reason codes and Typed ids are method sections); `S2_SCHEMA_ADDITIONS_SHA256` and the allele-field assertion of `DP.schema_1_3_0_structure_and_grammars` (items 5 and 6, edits inside the `pgx` definition only, so the S3F strip list needs no change); `EQ_LINES` and `NEW_TEXTS` (item 4); the PGF frame-id pattern and frame list (item 6); the TMP11 peak bound and its pin name (item 8); the section-order assertions of `V050S2C3A`, `V050S2C3B`, `V050S2R7` and `V050S2C4`, which move one place because this record follows them, and the exact-tail assertion, which is extended by this record. The characterization pins of the nine-entry panel, report and annotator output are unchanged.",
    "- **Register (build r224).** No accepted-limits row is added: no rule here knowingly leaves a gap.",
    "- **Exact-tail pin (build r224).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, as for B-4.",
)

LOOP_SPEC_S3B9_HEADING = '## v0.5.0 run: S3 BUILD #9 PGx curation (decisions log)'
LOOP_SPEC_S3B9_LINES = (
    '- **Evidence packs (builds r230 to r232, 2026-12-08).** Every curated cell traces to the three frozen packs, each verified before use: the capture pack (762 entries, manifest sha256 7831cd381d84bff9bf4b543eb10bf75d2338895f8cb57f7bec99183a4fb30133), supplement 1 (5 entries, manifest sha256 ee53afbf0c8f3a328400d1ab7a62c54e6ba319e24d3ae44a5cd994738db028a3) and supplement 2 (144 entries, manifest sha256 3e35093618e42ce8a037a9b824fb3e53dd3cb4918609eed6d29bfbd343432fa1). No guideline or vendor text enters the repository; the staged file records the three digests, the capture times and the build command.',
    "- **Owner rulings on build r230 (2026-12-08, binding).** D1: the PGx entries are staged in `data/targets.release-pgx.json`, which the shipped build does not read (DP-33); the shipped targets, panel and evidence file and panel_version 0.4.0 are unchanged. D2: the pairs keyed with CYP2D6 or HLA-B are out of T6 and the registries; sertraline stays. D3: with the partner gene at `No Result`, a medicine is named when every recommendation text of the allele's key differs from the normal text (PGX-3, amendment r231-D3). D4: the SLCO1B1 label row carries `No function or Uncertain function`, with the functions of `*5`, `*15`, `*47` and `*40`. D5: the accepted-limits rows AL-060 to AL-064. D6: `owner-declined` for the CYP2D6 and HLA-B rows.",
    '- **Owner ruling R1 on build r231 (2026-12-08, binding).** A gene-level PGx T1 row (the rsID cell is the gene symbol, category `pgx`, decision `excluded` or `deferred`) may carry `-` in the chromosome cell when the pack holds no gene record, and in the build and effect-allele cells (amendment r232-R1); every marker row keeps all three. The named changes are in `check_chromosomes`, `check_build` and `check_effect_alleles`, with the gates `S3B9R1.*`.',
    '- **Staged-file design.** `data/targets.release-pgx.json` holds the pgx_gene entries in targets format, the `pgx` tables block (topic id, copy_number flag, pairs, T7, T8, allele_functions), the build inputs of each marker (GRCh37 placement, gnomAD frequency) and the provenance. The tables stay the `pgx` block of the curated evidence file that the release build reads, so the build has no new flag. `merge_staged_pgx` in tools/build_panel.py is the one S4 merge: it appends the entries, sets the block, runs `check_pgx_tables` and changes none of its inputs. The gates `S3B9C.*` check the staged file on every run against the build and the records, `S3B9D1.combined_build_keeps_the_nine_findings` builds the nine shipped entries and the staged ones offline, pins the canonical digest and keeps the nine findings byte-identical, and `S3B9E.staged_end_to_end_through_the_validator` runs an invented raw file through the combined panel, the template report and the validator.',
    '- **Gene dispositions.** Included and staged (13 defining markers, 15 T7 rows, 28 T8 rows, 33 CPIC pairs at level A or B with a guideline id, 28 drugs, 7 topics): CYP2C19 (`*2`, `*3`, `*17`), CYP2C9 (`*2`, `*3`), TPMT (`*2` at rs1800462, resolved on the alleles route with `doc:vendor-raw-data-strand`; `*3A`, `*3B`, `*3C`), DPYD (`*2A`, `*13`; single, detection only), SLCO1B1 and ABCG2 (marker labels) and NUDT15 (`*3`). Excluded or deferred, with no entry: VKORC1 `drug-not-named`, CYP3A5 `owner-declined` (r221 E-7), G6PD `definition-needs-multiple-markers` (r221 E-14), UGT1A1 `proxy-marker`, CYP2B6 `deferred` (chromosome 19 from its gene record), CYP2D6 and HLA-B `owner-declined` (chromosome `-`, R1).',
    '- **D3 on the real packs.** Clopidogrel is named for CYP2C19 `*2` and `*3`, because every text of the Intermediate Metabolizer key differs from the normal text, and not for `*17`; voriconazole is named for `*17` and not for `*2` or `*3`.',
    '- **Pin moves (builds r231 and r232).** `S3B8.partner_key_derivation_reads_the_partner_as_unknown` and `S3B8.partner_key_requires_the_exact_two_genes` (D3); `R1B.targets_bijection_with_included_rows`, `R1B.pool_rows_complete` and `S3B8.t7_t8_sections_have_the_pgx22_columns`; `S2R7F.f3_prompt_ids_are_registry_members`, `RC.rc4_five_row_changes_on_the_shipped_t4`, `RC.rc1_no_change_on_shipped_rows`, `RC.s2_table_pins_per_rule`, `RC.s2_t1_palindromic_rows_pinned`, `RC.s2_t1_x_rows_pinned`, `RC.s2_checkers_accept_strand_resolved` and `RC.s2_rc6_replication_section`; `S3B.curation_release_paragraph_matches_tables`; the register pins `R4B.accepted_limits_rows_append_only`, `R4B.accepted_limits_rows_028_to_030_present`, `R6.accepted_limits_al031_al032_verbatim`, `RC.contract_text_is_final_and_generic` and `RC.s2_last_row_pin_moves`; the section-order assertions of `V050S2C3A`, `V050S2C3B`, `V050S2R7`, `V050S2C4` and `V050S3B8` move one place, and the S3 code review 1 fixes record becomes the second-to-last section, because this record follows it. The characterization pins of the nine-entry panel, report and annotator output are unchanged.',
    '- **S4 merge item.** After the PGX-20 frames and the DP-33 filter land, S4 merges the staged entries into the shipped targets with `merge_staged_pgx`, rebuilds the panel, names the characterization pin moves (the nine non-PGx findings stay byte-identical) and updates the five count documents.',
    '- **Register (build r232).** AL-060 to AL-064 are appended (owner ruling D5): DPYD coverage, superset alleles, TPMT unphased, other letters at a multi-allelic marker, and the unknown partner gene.',
    '- **Exact-tail pin (build r232).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, as for B-4.',
)

LOOP_SPEC_S3B10_HEADING = '## v0.5.0 run: S3 BUILD #10 fast-track and carrier curation (decisions log)'
LOOP_SPEC_S3B10_LINES = (
    '- **Evidence packs (build r233, 2026-12-08).** Every curated cell traces to the three frozen packs, each verified with `shasum -a 256 -c MANIFEST.sha256` before use, the digest and the file count compared with the manifest: the capture pack (762 entries, manifest sha256 7831cd381d84bff9bf4b543eb10bf75d2338895f8cb57f7bec99183a4fb30133), supplement 1 (5 entries, ee53afbf0c8f3a328400d1ab7a62c54e6ba319e24d3ae44a5cd994738db028a3) and supplement 2 (144 entries, 3e35093618e42ce8a037a9b824fb3e53dd3cb4918609eed6d29bfbd343432fa1). No guideline or vendor text enters the repository: a guideline record is kept by identifier and hashes only (the class excerpt and the record file), and an inheritance statement is cited by the pack file of the owner-saved page and its sha256.',
    '- **Owner decisions that bind this build.** r223 answers: 1 (the vendor sentence is accepted as the RC-1 (B) source; the reviewers still judge "every probe"), 5 (SERPINA1 PiZ as a `deeper` prompt on recommendation 1g, the reviewers may reject it for population; PiS stays excluded), 6 (LPA rs10455872 as a prompt whose topic is the blood test only; rs3798220 excluded), 7 (MEFV stays `inheritance-unresolved`), 10 (array presence stays `unknown-provisional`) and the standing rule that CFTR F508del is included only if every contract gate passes; r221 E-3 (HFE H63D stays excluded unless the evidence changes); r230 D1 (a new-type entry is staged, not shipped, until the S4 frames and the DP-33 filter land).',
    '- **Staged-file design.** `data/targets.release-fast-track.json` holds the two staged discussion_prompt entries (each with its `prompt` object: kind, topic id, basis `guideline`, guideline source ids), an empty `evidence` list (no carrier_status entry passed every gate), the build inputs of each marker (GRCh37 placement and gnomAD frequency) and the provenance. `merge_staged_fast_track` in tools/build_panel.py is the one S4 merge, run after `merge_staged_pgx`: it appends the staged entries and any curated carrier evidence, refuses a shipped or repeated rsID, an unknown key, a wrong type or category, a prompt that fails `check_prompt_entry` (registered gene, topic of the same kind, basis, registered guideline ids) and a carrier without its evidence, and changes none of its inputs. The registries of tools/prompts.py gain the two guideline records (body, title, year, identifier, class excerpt hash and record hash, no text), two topics (`lpa-blood-test` of kind test, `serpina1-independent-test` of kind deeper) and the two discussion_prompt genes. The gates `S3B10A.*` check the file on every run: through the merge, the DP gates and the build; the combined build of the nine shipped, the staged PGx and the staged fast-track entries has the pinned canonical digest 1ce130286211a808b794b38562810573da157d74bfdbb8a8590f39f25819a4e1 and keeps the nine findings byte-identical; the shipped targets, evidence file and panel are byte-identical. `S3B10E` runs invented raw files through the combined panel, the template and the validator, and `S3B10W` scans every prompt sentence of the closed frames (eighteen) with the DP-21 patterns and a forbidden-word list.',
    "- **Dispositions.** Included and staged: rs10455872 (LPA, kind test, guideline record lpa-acc-aha-2026, the one-time blood test, never a genetic test) and rs28929474 (SERPINA1 PiZ, kind deeper, recommendation 1g of serpina1-alpha1-foundation-2016; the population is symptomatic individuals and the reader's symptoms are unknown, so the report cannot say whether it applies, and the reviewers may reject the row for population). Excluded: rs3798220 `single-study`; rs17580 (PiS) `guideline-not-population`; rs1799945 (HFE H63D) `no-guideline`; rs334 (HBB) and rs113993960 (CFTR) `evidence-not-in-pack`, because the frozen packs hold the VCV-level ClinVar rows only and the per-condition record the pair rule needs is missing (the RC-5 window maps the CFTR record to the deletion D, and NBK1377 and NBK1250 state autosomal recessive); rs33930165 `inheritance-unresolved`; the six MEFV rows `inheritance-unresolved`; rs671 and rs4988235 `ancestry-informative` (spreads 0.2554 and 0.6005); rs762551 `no-independent-confirmation`; and the 25 rows of the S0 carrier batch `evidence-not-in-pack` (no inheritance source for their genes in the packs; rs4987049 is palindromic and its RC-1 (A) passes). No palindromic marker is kept, so the strand resolution table keeps its one row.",
    '- **Changed rows (named pin moves).** Eight existing T1 rows change: rs10455872 (trait, `single-study`, to the included prompt), rs3798220 (`no-independent-confirmation` to `single-study`), rs28929474 (carrier, `inheritance-unresolved`, to the included prompt), rs1799945 (`palindromic` to the prompt row `no-guideline`), rs334 (`palindromic` to `evidence-not-in-pack`), rs113993960 (`allele-not-mappable` to `evidence-not-in-pack`), rs671 (`single-study` to `ancestry-informative`) and rs4988235 (`no-independent-confirmation` to `ancestry-informative`); 26 T1 rows are added (94 rows).',
    '- **Pin moves (build r233).** `check_staged_pgx` compares the registry topics of kind drug; `R1B.targets_bijection_with_included_rows` matches the included prompt rows to the staged fast-track entries; `R1B.pool_rows_complete`; `R1B.v030_s1_rows_recorded` and `R1B.v030_s1_replication_recomputed` (RC4_S3_PENDING is deleted, as RC-4.3 says S3 does, and `V030_S1_ROWS` holds the decided claims); `RC.s2_rc4_s3_pending_map_pinned`, `RC.rc4_five_row_changes_on_the_shipped_t4`, `RC.rc1_no_change_on_shipped_rows`, `RC.interaction_matrix_rows`, `RC.s2_table_pins_per_rule`, `RC.s2_t3_outcomes_pinned` (16 T3 rows), `RC.s2_t1_palindromic_rows_pinned` and `RC.s2_rc6_replication_section`; `S3B.curation_release_paragraph_matches_tables` and its contradiction gate (two of ten v0.3.0 rows included, a fast-track growth sentence); the section-order assertions of the earlier records move one place and the S3 BUILD #9 record becomes the second-to-last section. The strand-ambiguous flag leaves rs334 and rs1799945 because the flag marks a palindromic exclusion only. The characterization pins of the nine-entry panel, report and annotator output are unchanged.',
    '- **S4 merge item.** After the PGX-20 frames and the DP-33 filter land, S4 merges this file too: `merge_staged_fast_track` after `merge_staged_pgx`, then the rebuild; it renders the prompt sentences of the closed frames DPF-01 to DPF-10 (this build produces and scans them but the template still shows the foundation claim), names the characterization pin moves (the nine findings stay byte-identical) and updates the five count documents for the two prompt entries.',
    '- **Register (build r233).** No accepted-limits row is added without the owner: the gaps this build believes need one are listed with proposed text in the report of the build (the population of recommendation 1g, the unpinned Lp(a) genetic-testing sentence, the VCV-level ClinVar rows, the one vendor sentence for every probe).',
    '- **Exact-tail pin (build r233).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, as for B-4.',
)

LOOP_SPEC_S3C1_HEADING = '## v0.5.0 run: S3 code review 1 fixes (BUILD #8 areas)'
LOOP_SPEC_S3C1_LINES = (
    '- **S3 code review 1 fixes (fix r228, 2026-12-08).** The fifteen findings of the paired code review of build r224 were fixed in one round: A (r228-A, the report validator compares a PGF-02u claim to the exact frame text and its medicines), B (r228-B, the partner key reads a recommendation row only for the declared partner gene at `No Result`), C (r228-C, a registered shared marker accepts only its label, and No function needs the verified function of every carrier), D (r228-D, a single-class gene result never carries a phenotype term), E (r228-E, the `doc:` record gate reads the sources of every T1 row), F (r228-F, the embedded phrase `possible intermediate metabolizer` is matched whole), G (r228-G, one PGF-02u selection rule across PGX-3, PGX-11, PGX-16 and PGX-20), H (r228-H, the T9 prose says what the vendor record supports), I (r228-I, the typed-id text names the prefixes each table accepts), J (r228-J, one exact form of a short star token and a recorded source name), K (r228-K, DP-3 and the title of PGX section C), L (r228-L, the T9 scope is a summary without quotation), M (r228-M, no literal model or role names in the denylist, and American spelling), N (r228-N, the PGF-02u confirmed-set guard is pinned) and O (r228-O, PGX-10 (e) names T8). Each group has its own tests-only red commit and its fix commit; N is tests-only, because the guard was already correct.',
    '- **Moved assertions (fix r228).** Six existing assertions moved, each with its reason: the five partner-key calls of the derivation gate pass the declared partner (B); the dash source list under the function-term rule now expects `t7-label-function-unknown` (C); the default function term of the label fixture is Uncertain function (C); the exact pin lines of the BUILD #8 record follow the American spelling (M); the genericness helper delegates to a text-level check with no change of behavior (M); and the self-fulfilling excluded-row assertion of the `doc:` record checker is replaced (E). The method-sections hash `METHOD_HASH_1BA` is re-pinned once, because the Typed ids section is a method section (I).',
    '- **Reviews (2026-12-07 to 2026-12-08).** The paired code review of build r224 (reports r225 and r227 on identical blinded exports; the first attempt of the second reviewer, r226, was replaced after a ticket error) found the fifteen findings. The owner set B and C to HIGH and accepted all fifteen for one fix round. The confirmation review r229 found all fifteen fixed and no new behavior defect, and one test gap: a padded PGF-02u claim was refused by the validator but no gate failed when the comparison stripped the claim. Build r230 closes it with the gate `S3B9.pgf_02u_padded_claim_is_refused`.',
    '- **T9 owner exception (decision 2026-12-08).** The T9 record keeps the vendor help page title and its URL in docs/panel-curation.md by owner exception to the rule that tracked files stay generic: it is a public vendor documentation page and not an owner-specific value. The reviews treat it as a known accepted deviation.',
    '- **Pin moves (build r230).** The section-order assertions of `V050S2C3A`, `V050S2C3B`, `V050S2R7` and `V050S2C4` move one place, and the S3 BUILD #8 record becomes the second-to-last section, because this record follows it; the exact-tail assertion is extended by this record.',
    '- **Register (fix r228).** No accepted-limits row is added.',
    '- **Exact-tail pin (build r230).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, as for B-4.',
)

# r239: the S3 FIX round 1 record for BUILD #9
LOOP_SPEC_R239_HEADING = '## v0.5.0 run: S3 FIX round 1 for BUILD #9 (decisions log)'
LOOP_SPEC_R239_LINES = (
    '- **Scope (fix r239).** Round 1 of at most 3 for the PGx curation of BUILD #9 (builds r230 to r232), part 1 of 2, from the paired code reviews r235 and r237: F12, F1, F2, F6, F7 and F8 of review r235 and the decision issue D1 of review r237. The fast-track findings of both reviews are part 2.',
    '- **F12 (HIGH, owner approach).** The caller names an allele or a phenotype term only when every source diplotype compatible with the measured calls agrees on it; otherwise the result takes the unphased-ambiguous path with no term, and medicines only by the PGF-02u rule. Each staged table records `superset_alleles`: CYP2C19 `*4`, `*44` and `*45` carry the `*17` letter, and CYP2C9 `*35`, `*61` and `*92` carry the `*2` letter and `*18` and `*68` the `*3` letter; TPMT and the single-marker genes have none (NUDT15 `*2` has no location in the pack). A superset reading has no recorded term and no actionable medicine, so a detection of one of these letters names neither the shared allele nor a term. PGX-8 and PGX-10 carry the r239-1 amendment and AL-061 states the guarantee.',
    "- **F1, F2 and F6 (MEDIUM).** F1: `PGX_ACTIONABLE` in tools/prompts.py records the derivation for each T7 allele's result key, and `merge_staged_pgx` refuses a cell that differs from it (r239-2). F2: every text of both exact keys must be a non-blank string, otherwise `actionable_derived` derives nothing (r239-3). F6: a labelled No function row needs every verified carrier in its list (r239-4).",
    '- **F7 (LOW).** `check_chromosomes` takes the R1 dash only for a gene whose record the pack does not hold; `R1_GENE_RECORDS` pins the twelve CPIC gene records of the main pack.',
    '- **F8 (MEDIUM).** The texts and pins of AL-061, AL-062 and AL-064 are corrected; no row is added.',
    "- **D1 (owner ruling on review r237).** The vendor record of T9 does not establish that every probe is on the forward strand of the stated build, so TPMT rs1800462 stays unresolved until a public source states it. Following PGX-7, the marker keeps its T7 rows, is listed in the TPMT table's `unresolved_markers`, has no staged entry or build input and is never read: TPMT `*2` is not callable and every TPMT result is partial with no term, while `*3A`, `*3B` and `*3C` still come from the two other markers. The T1 row is a strand-ambiguous exclusion with the reason `palindromic`, the code `check_strand` requires (PGX-7 names the case `unresolved-strand`; that conflict goes to the owner), and the strand resolution row is removed (r239-7). No accepted-limits row is added for T9 without the owner.",
    '- **Pin moves (fix r239).** `STAGED_COMBINED_DIGEST` and `S3B10_FT_DIGEST` (the superset map, then D1); `STAGED_PGX_COUNTS` (twelve entries); `STAGED_PGX_NOT_INCLUDED` (rs1800462) with the excluded-marker branch of `check_staged_pgx`; `STAGED_E2E_EXPECT` (TPMT partial); the S3B10 strand-rows pin and its doc case; the S3B9C resolved-marker doc case; `V050_GROWTH`; `AL_061_ROW`, `AL_062_ROW` and `AL_064_ROW`; `RC.s2_t1_palindromic_rows_pinned` and `RC.s2_checkers_accept_strand_resolved`; the section-order assertions of `V050S2C3A`, `V050S2C3B`, `V050S2R7`, `V050S2C4`, `V050S3B8`, `V050S3C1`, `V050S3B9` and `V050S3B10` move one place, because this record follows them. The characterization pins of the nine-entry panel, report and annotator output are unchanged.',
    '- **Exact-tail pin (fix r239).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, as for B-4.',
)

# r240: the S3 FIX round 1 record for BUILD #10
LOOP_SPEC_R240_HEADING = '## v0.5.0 run: S3 FIX round 1 for BUILD #10 (decisions log)'
LOOP_SPEC_R240_LINES = (
    '- **Scope (fix r240).** Round 1 of at most 3, part 2 of 2, from the paired code reviews r235 and r237 of the fast-track curation of BUILD #10: F3, F4, F5, F9 and F11 of review r235, F1 of review r237 (the same defect as F5), the owner answer C-1 on the reason code of the unresolved TPMT row, and the two carrier candidates reopened by supplement 3 (HBB rs334 and CFTR rs113993960). Every finding was reproduced on the reviewed tip first; each has a red tests-only commit.',
    '- **F4, F5 and F1 of r237 (MEDIUM).** `merge_staged_fast_track` and `merge_staged_pgx` check every field before they index, hash or publish: the rsID has the exact grammar of the repository (`rs` and ASCII digits, a string), the assayability is `snp` or `indel`, the effect allele is a base for a `snp` and `I` or `D` for an `indel`, the strand is `forward` or `resolved`, and the nested values (prompt object, kind, topic, source ids, evidence fields, tables, rows) have their types. Each refusal is a `ValueError` that names the field and does not print the rejected value. A registered guideline resolves to its own topic (`GUIDELINE_TOPICS`), a PGx table cites the drug topic of its own gene (`DRUG_TOPIC_GENES`), a T7 row lists its medicines once, a PGx entry has exactly its eight keys, and a staged evidence entry has a ClinVar record id and non-blank classification fields (r240-2, r240-3).',
    '- **F3 (MEDIUM, owner ruling, DP-12).** The T1 sources cell of the two staged prompt rows cites their guideline ids; the r228-I text of the Typed ids section carries an `(amended: r240-1)` sentence and no clause is removed; the typed-id grammar of the R1B checker knows `guideline:` (so a malformed id is refused); `check_staged_fast_track` compares the T1 guideline ids, result type and strand with the staged entry and refuses a missing, extra, unregistered or misplaced guideline id.',
    '- **F9 and F11 (LOW).** The ALDH2 rationale names the main capture pack for the gnomAD file (the spread 0.2554 is unchanged) and a gate refuses a gnomAD capture file attributed to a supplement; the six MEFV rationales record that NBK1227 is captured in supplement 2 and addresses both inheritance patterns, and the owner decision that leaves the precedence open; the exclusion `inheritance-unresolved` stays (r240-5). The tests are offline, so the existence of each cited pack file was checked against the frozen packs when the records were written.',
    '- **Owner answers C-1 and C-2 (fix r240).** C-1: `check_strand` accepts the reason `unresolved-strand` only for a pgx row of an included gene whose staged table lists the marker in `unresolved_markers`; every other strand-ambiguous exclusion still needs `palindromic`; the rest of the gate is unchanged. The TPMT rs1800462 row moved to `unresolved-strand`; PGX-7 and the row rationale carry `(amended: r240-6)`; AL-062 names no reason code, so it did not change. C-2: the release sentence of the panel-curation document is inside the PGx-row scope (confirmed).',
    '- **HBB rs334 (item 7).** Supplement 3 holds VCV 15333 with RCV000016574 (the owner-stated label Hb SS disease, ruling S-1): the missing-record gap is closed and the T2 row (eligible, two stars) stands. RC-1 (A) passes but RC-1 (B) is not met (owner ruling D1: the vendor record does not establish every probe), so the strand stays unresolved and the row is excluded under the closed code `palindromic`, flagged strand-ambiguous, with no strand resolution row (r240-7). The strand gate and the code agree.',
    '- **CFTR rs113993960 (item 7) is held for an owner decision.** Every curation gate passes for the deletion with supplement 3 (RC-5 identity, RCV000007523 Pathogenic with four stars, autosomal recessive, no strand issue), and the staged entry, its evidence block, the T1, T2 and T5 rows and the end-to-end cases were prepared and tested in a scratch branch. It is not part of this fix because it would be the first staged row of a shipped category: the goal bound of seven included rows per category (`R1B.included_count_within_goal`), the shipped-row counts of the S2 gates (`RC.rc4_five_row_changes_on_the_shipped_t4`, `RC.s2_table_pins_per_rule`, `RC.s2_t3_outcomes_pinned`, `RC.interaction_matrix_rows`) and the shipped bijection of included rows with the targets would each need an exemption for staged rows, and no closed reason code fits an exclusion for the bound. The row, the staged file and the T2 row therefore keep their earlier values.',
    "- **Pin moves (fix r240).** `METHOD_HASH_1BA` (the Typed ids section is inside the hashed method sections); the anchor of the S3B10B case for a T5 row without the guideline id; `STAGED_PGX_NOT_INCLUDED` (rs1800462 reason) and the rs1800462 assertion of `R239.d1_rs1800462_unresolved_records`; the anchor of the S3B9C resolved-marker case; the S3B10 row of rs334 and the changed-code case of S3B10B (rs334 leaves `S3B10_CHANGED_ROWS`); `RC1_SHIPPED_PALINDROMIC` and `S2C5_PALINDROMIC_ROWS_SHA256` (rs334); the S3B9 invented registry also registers its invented drug topic's gene; the section-order assertions of the earlier v0.5.0 records move one place, because this record follows them. The characterization pins of the nine-entry panel, report and annotator output are unchanged, and the shipped files are byte-identical.",
    '- **Register (fix r240).** No accepted-limits row is added; the proposed rows are for the owner.',
    '- **Exact-tail pin (fix r240).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, as for B-4.',
)

# r241: the S3 FIX round 1 record for the CFTR staging (part 3 of 3)
LOOP_SPEC_R241_HEADING = '## v0.5.0 run: S3 FIX round 1, CFTR staging (decisions log)'
LOOP_SPEC_R241_LINES = (
    '- **Scope (fix r241).** Round 1 of at most 3, part 3 of 3: applies the CFTR rs113993960 work that fix r240 held for the owner decision C1. Items: the narrow exemption of the gates that count or compare shipped rows (1), the staged CFTR entry with its curation rows and end-to-end coverage (2), this record (4). No accepted-limits row is added (3). Each item has a red tests-only commit.',
    '- **Owner answer C1 (option 1).** Stage CFTR rs113993960 as a carrier entry in `data/targets.release-fast-track.json`. The gates that count or compare shipped rows ignore the T1 rows of the entries staged in that file, keyed by that file rsIDs, as the pgx and prompt categories are already exempt; the carrier included-row bound and the shipped-row pins apply again to the merged panel at S4, where the owner decides whether to raise the bound or drop an entry.',
    '- **Exemption design (item 1).** `staged_exempt_rsids` reads the rsIDs of the staged fast-track file at every run (no second list) and removes any rsID the shipped targets also carry, so a staged entry that is also shipped is refused (`staged-rsid-in-shipped`) and its row counts as a shipped row. `shipped_t1_rows` drops the pgx and prompt categories and the exempt rows; `check_1bb_included_count_within_goal` takes the staged rsIDs; `check_row_bijections` matches the shipped rows to the shipped targets, the pgx rows to the staged PGx file, and the prompt rows and the rows of the staged rsIDs to the staged fast-track file. `RC.rc4_five_row_changes_on_the_shipped_t4`, `RC.s2_table_pins_per_rule` and `RC.s2_t3_outcomes_pinned` read the shipped rows through it. Nothing else of any gate changes: the bound stays seven per category, an included carrier row that is not staged still counts and an eighth shipped carrier is still refused, and a row with a staged-looking category that is not in the staged file is still refused.',
    '- **CFTR rs113993960 (item 2).** Supplement 3 holds RCV000007523 (Pathogenic, practice guideline, four stars), the RC-5 window normalizes the deletion, NBK1250 states autosomal recessive and a deletion has no strand issue, so every gate passes (owner decision r223). The staged entry (carrier_status, category carrier, effect allele D, assayability indel), its derived evidence block of six keys, its build input (the GRCh37 placement and the genome frequency of the effect allele, as the build rule takes it) and the provenance of supplement 3 are in the staged file; the T1 row moves from excluded `evidence-not-in-pack` to included, T2 is eligible (7105=D/match/P/4), T3 keeps the autosomal recessive row, T5 lists the record. The shipped files, the panel and the nine findings are byte-identical, and the combined build of the shipped nine, the staged PGx entries and the staged fast-track entries keeps the nine findings byte-identical (new canonical digest 8e95727b4c6868664c2c56543c3758af2115ebc2ea9ad6c1fcbefad065a9ef78). HBB rs334 stays excluded under `palindromic` (fix r240).',
    '- **End-to-end (item 2).** Invented raw file `fixtures/raw.fast-track.cftr.synthetic.txt` through the annotator, the template report and the validator in a temporary combined panel: a detected carrier, two copies, not detected, missing and no-call.',
    '- **Rare-allele caveat (open owner decision).** The annotator gives an indel effect allele the rarity `unknown` (D-67-2), so a detected F508del call carries no `rare_ppv` caveat although its frequency is rare; the end-to-end pins that behavior and the T1 row says it. Attaching the caveat needs a change in `stage2/annotate.py` and in the rarity pins of `tests/test_interpretation.py`, which this fix may not touch.',
    '- **S4 merge items (fix r241).** The carrier bound and the shipped-row pins apply again to the merged panel; the owner decides whether to raise the bound or drop an entry. The merged panel has eight included carrier rows against a bound of seven. The owner also decides the rare-allele caveat for an indel effect allele before the staged carrier is merged.',
    '- **Pin moves (fix r241).** `GOAL_BOUND` is unchanged. The count and bijection gates and the three S2 gates above read the shipped rows through the exemption; the CFTR assertion of `RC.interaction_matrix_rows` (the row is included and staged); `S3B10_FT_COUNTS` (three entries, one evidence entry), `S3B10_FT_DIGEST`, the provenance packs and owner decisions of `S3B10A.staged_file_records_the_packs`, the prompt-only and carrier gates of `S3B10A.staged_entries_pass_the_merge_and_the_dp_gates` and `S3B10A.combined_build_keeps_the_nine_findings`, the prompt set of `S3B10E.staged_end_to_end_through_the_validator` and `S3B10W.every_prompt_sentence_passes_the_wording_lists`, the CFTR row of `S3B10_T1` and the staged-row logic of `check_staged_fast_track` (a staged carrier has an eligible T2 row and an autosomal recessive T3 row, a staged prompt has neither); the release paragraph of the panel-curation document states the S4 merge item once; the section-order assertions of the earlier v0.5.0 records move one place, because this record follows them. The characterization pins of the nine-entry panel, report and annotator output are unchanged.',
    '- **Register (fix r241).** No accepted-limits row is added. The proposed rows that fix r240 listed are unchanged and stay for the owner: the vendor-record strand limit (HBB and TPMT), the PiZ population limit, the LPA guideline sentence not pinned, and the stale LPA T4 rows; the earlier proposed row for VCV-level rows only is moot because supplement 3 closes that gap.',
    '- **Exact-tail pin (fix r241).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, as for B-4.',
)

# r243: the S3 close record (the four approved accepted-limits rows, the owner answers and the S4 merge items)
LOOP_SPEC_R243_HEADING = '## v0.5.0 run: S3 close (decisions log)'
LOOP_SPEC_R243_LINES = (
    '- **Scope (close r243).** The S3 close: appends the four owner-approved accepted-limits rows AL-065 to AL-068 and this decisions record. Docs and pins only; no data, schema, stage, tool or script file and no shipped finding changes, and the version literals stay at 0.4.0. The red tests-only commit comes first.',
    '- **Confirm review r242 (tip ed62113).** Verdict READY_WITH_CHANGES: every finding of the two S3 code reviews is confirmed fixed, and one LOW finding, N1, is new and deferred.',
    '- **Owner answers (2026-12-08), "accept all".** N1 is deferred to S4 as a template-wording item; AL-065 (PiZ population), AL-066 (Lp(a) guideline sentence not pinned by the pack), AL-067 (stale LPA T4 rows of a closed route) and AL-068 (vendor strand record: TPMT rs1800462 unresolved, HBB rs334 excluded `palindromic`) are approved with the texts of the fix r240 report, item 8. No row is added for the rare-allele caveat (fixed at S4) and none for N1.',
    '- **S4 merge item (a).** The carrier bound of 7 against 8 included carrier rows once CFTR rs113993960 merges: the owner decides whether to raise the bound or drop an entry.',
    '- **S4 merge item (b).** The rarity rule must map a deletion effect allele to the record alternate in `release_rarity_class` (`stage2/annotate.py`), moving the two rarity pins in `tests/test_interpretation.py`, before CFTR merges.',
    '- **S4 merge item (c).** Merge the three staged files into the shipped targets and rebuild the panel after the PGX-20 frames and the DP-33 filter land; the shipped-row pins and counts (README, AGENTS, getting-started, reference-data, owner-checkpoint) move then.',
    '- **S4 merge item (d).** The template wording for single-marker and coverage states (`new_type_claim`) and the shipped carrier sentence "this report does not diagnose <condition>" (N1).',
    '- **S4 merge item (e).** The TPMT partial-result caveat wording: the `not_covered` state says the marker was not measured although rs1800462 is unresolved.',
    '- **S4 merge item (f).** The annotator default `superset_alleles=None`.',
    '- **S4 merge item (g).** Production R12; version policy 0.5.0 at release verification; the owner checkpoint; the model narrator never receives `pgx_gene` findings (PGX-23).',
    '- **Register (close r243).** AL-065 to AL-068 are appended after AL-064 with the approved texts, in the seven-column form of the register. The earlier proposal for VCV-level rows only is moot (supplement 3 closes it) and is not appended.',
    '- **Pin moves (close r243).** The append-only and verbatim register assertions in tests/test_docs_release.py (the four exact-row constants `AL_065_ROW` to `AL_068_ROW`, the appended-rows dictionary, the order and nothing-follows-the-last-row pins now ending at AL-068) and the two register-order pins in tests/test_contracts.py (the last fourteen rows; the S3 rows are nine); the exact-tail assertion of the loop-spec pin and the section-order assertions of the earlier v0.5.0 records move one place, because this record follows them. The characterization pins of the nine-entry panel, report and annotator output are unchanged.',
    '- **Exact-tail pin (close r243).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, as for B-4.',
)

# r245: the S4 BUILD #11 record (R2, the discussion-prompt frames, prompt_scope and prompt_notice, PGF-03, D-2, D-8)
LOOP_SPEC_R245_HEADING = '## v0.5.0 run: S4 BUILD #11 (decisions log)'
LOOP_SPEC_R245_LINES = (
    '- **Scope (build r245).** Ticket 1 of the S4 plan: the rarity of a deletion (owner answer R2, first), the closed discussion-prompt frames DPF-01 to DPF-10 in `new_type_claim`, `prompt_scope` in every new-type section and the report notice `prompt_notice`, the singular PGF-03 form and the label without a repeated gene (owner D-5), the N1 reading (D-2), D-8 and this record. Each item has a red tests-only commit first. No data, schema, panel or version change; the staged files are unchanged; the nine findings and the nine-entry report are byte-identical.',
    '- **Owner answers D-1 to D-8 (2026-12-08), "accept all".** D-1: the carrier bound becomes 8 for the carrier group only (its own constant; the trait bound stays 7), applied at the merge. D-2: the shipped carrier sentence stays; its reading is recorded as accepted-limits row AL-069 at the S4 close. D-3: the DP-33 filter is implemented in a later ticket. D-4: a registered TPMT coverage caveat `tpmt_coverage` in a later ticket. D-5: the singular PGF-03 form and no repeated gene segment in a label (this ticket). D-6: the staged files stay byte-identical after the merge as its provenance record. D-7: two paired code reviews; the release verification is reviewed once. D-8: accepted (below).',
    '- **R2 (item 1).** `release_rarity_class` maps the effect allele `D` to the record alternate when the record has exactly one alternate allele and it is shorter than the reference allele (a sequence-allele record such as reference TCTT and alternate T), and returns `rarity_class(gnomad_af)`. An insertion `I`, a longer alternate, several alternates and the single-letter I/D record shape (equal lengths) stay `unknown`. A detected deletion of a ClinVar pathogenic-group record with a rare frequency now carries `rare_ppv`. None of the nine shipped entries is an indel; the staged CFTR curation text and its pins move with the merge.',
    '- **Frames (item 2).** A discussion prompt of kind `test` or `deeper` prints the DP-16 frame of its state and zygosity from the topic and guideline registries only: when detected, the core sentence (RC-2 on chromosome X), the question naming the topic, the guideline source sentence and the scope sentence; in every other state, the shipped A7 sentence followed by NS-1. A drug kind, a topic of another kind, an unregistered topic or a guideline that does not support the topic is refused. Production R12 and the PGX-20 frames are later tickets.',
    '- **Caveat and notice (item 3).** Every new-type section carries `prompt_scope` with `array_limits`, and the validator reports a new-type section without it (R6). `prompt_notice` is registered in `tools/caveats.py` as a report notice, not a caveat id, and is the last Limitations line only when a new-type finding is present; neither reaches a model.',
    '- **PGF-03 and labels (item 4).** PGX-20 gains the singular PGF-03 form for a gene with one defining marker (amended: r245-D5), which opens "the one defining marker was measured and showed no tested allele" and keeps the plural tail; a new-type label that falls back to the gene prints the gene once.',
    '- **N1 (D-2).** No code change: the shipped carrier sentence stays byte-identical. The proposed accepted-limits row AL-069 is in the build report and is appended at the S4 close after the owner sees its text.',
    '- **D-8.** After the merge every ordinary raw file (one without the staged markers) shows nine "not measured" new-type lines by design: two in the Discussion prompts section (`s_discussion_prompts`) and seven in the Pharmacogenomics section (`s_pgx`). The contract has no rule that hides a section whose findings are all missing.',
    '- **Pin moves (build r245).** `R2E.rarity_effect_allele` and `R67.release_rarity_branch_matrix` gain the sequence-allele rows and keep the I/D-letter rows; `R241.cftr_end_to_end_states` expects the rarity `rare` and `rare_ppv` on a detected call. In tests/test_contracts.py the invented prompts of `new_type_doc`, `DP.every_known_result_type_has_a_section`, `RC.s2_hemizygous_frame` and `RC.s2_x_sex_fixtures` cite a registered topic and guideline, and the expected claims of `DP.dp7_new_sections_render_only_with_a_finding`, `DP.r203_f10_characterization_existing_claims` (with `R203_DETECTED_TEXT`: DPF-04 names the effect allele, and the drug rows lose the repeated gene segment) and the two RC-2 tests are the closed frames. The exact-tail assertion of the loop-spec pin and the section-order assertions of the earlier v0.5.0 records move one place, because this record follows them. The characterization pins of the nine-entry panel, report and annotator output are unchanged.',
    '- **Exact-tail pin (build r245).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, as for B-4.',
)

# r246: the S4 BUILD #12 record (the PGX gene frames, the gene caveats, the TPMT coverage caveat)
LOOP_SPEC_R246_HEADING = '## v0.5.0 run: S4 BUILD #12 (decisions log)'
LOOP_SPEC_R246_LINES = (
    '- **Scope (build r246).** Ticket 2 of the S4 plan: the PGX gene frames PGF-01 to PGF-06 with the allele statements AS-1 to AS-3 and the drug sentence in `new_type_claim`, the pinned gene caveats (PGX-21, PGX-23), the registered caveat `tpmt_coverage` (owner D-4) and this record. Each item has a red tests-only commit first; the caveat pins of item 2 confirm existing behavior and passed at once. No data, schema, panel or version change; the staged files are unchanged; the nine findings and the nine-entry report are byte-identical.',
    '- **D-4 (item 3).** Owner answer D-4 (2026-12-08, "accept all"), option 2: `tpmt_coverage` is registered in `tools/caveats.py` (the one place the text is written; the PGX-21 table pins the same text), listed in `NEW_TYPE_CAVEAT_IDS`, attached in `stage2/annotate.py` to every TPMT gene result in every state and to no other gene, carried by the `s_pgx` section and exempt from R12 by whole-text equality as EQ-14. The text is `This result does not read the TPMT rs1800462 marker, because its orientation on this array cannot be established from public records. The TPMT *2 allele is therefore not assessed.` Without the exemption only DPF-N-18 fires (the rsID and the star name hold digits); R1 to R4 read claims, not caveats.',
    '- **Detected frames (item 1).** A detected gene result is selected in this order: PGF-02u, PGF-02m, PGF-01 (a term printed under PGX-10), PGF-02. `<alleles>` is built from `pgx.alleles_detected` with the closed marker label for a labelled marker, never a source star name. PGF-02 states the closed reason in the order of PGX-10 (a single-marker gene, an incomplete result, an unphased result). AS-1 needs a counted call for every detected marker (on chromosome X, an inferred female), AS-2 the hemizygous call of an inferred male on chromosome X, AS-3 every other call. `<drugs>` are the registry medicines whose `PGX_ACTIONABLE` row marks them actionable for a confirmed allele and whose CPIC pair of the gene is registered, ordered by level then name, four at most and then the registry clause; the drug sentence is omitted when there are none, and no frame other than PGF-02u names a medicine without a confirmed allele. A complete, unambiguous haplotype result with a confirmed allele and no printable term has no closed reason in PGX-20 and is refused; no staged gene can reach it.',
    '- **Other frames (item 1).** PGF-04 (covered_nocall, covered_uninterpretable), PGF-05a and PGF-05b (not_covered by completeness) and PGF-06 (not_assayable) replace the per-marker A7 sentences printed for a gene. PGF-03, PGF-02m and PGF-02u are unchanged.',
    '- **Validator (item 4).** The drug sentence is shared by PGF-01, PGF-02 and PGF-02u, so the PGF-02u check in `tools/validate_report.py` reads it as PGF-02u only for a result with no confirmed allele. No other rule changed; production R12 is a later ticket.',
    '- **Pin moves (build r246).** In tests/test_contracts.py: the drug fixture of `new_type_doc` is a single-marker gene, `R203_DETECTED_TEXT` loses its drug rows to `R203_DRUG_TEXT` and `_r203_detected_claim` drives a drug result by its marker call, the drug rows of `DP.dp7_new_sections_render_only_with_a_finding` are the frames, `S3B8.pgf_02u_requires_empty_confirmed_set` tells PGF-02u by its own sentence, `R245.label_equal_to_the_gene_is_not_repeated` checks a label that differs on the A7 sentence, and `EQ_LINES` and `NEW_TEXTS` gain EQ-14. The exact-tail assertion of the loop-spec pin and the section-order assertions of the earlier v0.5.0 records move one place, because this record follows them; the r245 record becomes the second-to-last section. The characterization pins of the nine-entry panel, report and annotator output are unchanged.',
    '- **Exact-tail pin (build r246).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, as for B-4.',
)

# r247: the S4 FIX record (the PGF-02m row, the closed reason for a confirmed allele with no term, the one-marker grammar)
LOOP_SPEC_R247_HEADING = '## v0.5.0 run: S4 FIX r247 (decisions log)'
LOOP_SPEC_R247_LINES = (
    '- **Scope (fix r247).** A fix of S4 BUILD #12 before its paired code review, for the four owner answers Q1 to Q4 of the r246 intake: the PGF-02m row (F-1), the closed reason for a confirmed allele with no phenotype term (F-2), the one-marker grammar (F-3) and the TMP11 bound (F-4). Each finding has a tests-only red commit and then the change; it is not a review-finding round.',
    '- **Owner answers Q1 to Q4 (2026-12-08), "accept all".** Q1: render the reviewed PGX-20 table row of PGF-02m (counts and scope sentence) and move the pins of the shipped text. Q2: add the closed reason "the source table gives no phenotype term for this tested combination" to PGX-20 as an amendment, render it instead of refusing, and add no accepted-limits row. Q3: add singular forms to the frames that print "<measured> of <total> defining markers" when the total is one, as an amendment like r245-D5. Q4: the TMP11 bound may be raised from 42,000,000 to 48,000,000 bytes only if a ticket measures a peak above 42,000,000.',
    '- **F-1 (Q1).** `new_type_claim` renders PGF-02m exactly as its table row: "<gene>: <measured> of <total> defining markers yielded usable calls. Tested marker alleles were detected, but no named allele can be established from these calls. This statement covers the tested markers only; other alleles and copy-number changes were not assessed." The counts are words of `pgx.measured_count` and `pgx.defining_total`, and both are cited. PGF-02m names no allele, copy count or medicine, and PGF-02u is byte-identical.',
    '- **F-2 (Q2).** PGX-20 lists the closed reason `the source table gives no phenotype term for this tested combination` (amended: r247-F2). PGF-02 prints it for a complete, unambiguous haplotype result with a confirmed allele and no printable term, which replaces the refusal of r246 (a `ValueError`); a haplotype gene on chromosome X reaches the same reason, because PGX-10 prints no term for it. No staged gene can reach the state (a gate enumerates every combination of per-marker states of CYP2C19, CYP2C9 and TPMT), and an invented haplotype gene whose T8 table has no row does. No accepted-limits row is added.',
    '- **F-3 (Q3).** PGX-20 gains singular forms for a gene with one defining marker (amended: r247-F3). PGF-01 and PGF-02 open "the one defining marker was measured."; PGF-02m opens "the one defining marker yielded a usable call." and its second sentence ends "from this call."; PGF-04 and PGF-05b open "the one defining marker was measured and showed no tested allele." when it was measured; when `<measured>` is zero PGF-04 opens "the one defining marker was not measured or returned no usable call, so no tested allele was shown." and PGF-05b opens "the one defining marker was not measured, so no tested allele was shown."; PGF-05b drops the clause about at least one other defining marker. Two or more markers keep the plural. PGF-03, PGF-05a, PGF-06 and PGF-02u are unchanged (PGF-02u keeps "one of one" in a gene that cannot reach it).',
    '- **F-4 (Q4).** The measured TMP11 peak at the tip exceeded 42,000,000 bytes in the build environment (peaks from 41,611,226 to 42,266,365 bytes in repeated runs), so under the pre-approval of Q4 `PEAK_LIVE_BYTES` in tests/test_tmp_hygiene.py is raised to 48,000,000 and its pin `TMP11.peak_bound_moved_to_48_mb_by_ruling_q4_s4_r246_intake` names the ruling; nothing else in that file changes.',
    '- **Pin moves (fix r247).** In tests/test_contracts.py: the pins of the shipped PGF-02m text (`R203_MARKER_ONLY` and `R246_MARKER_ONLY`) become `r247_marker_only`, the table row filled with the counts of the finding, in `DP.r203_f10_marker_only_pgx_claim_states_detection_only`, `S2R7.assembly_renders_and_validates`, `S3B8.pgf_02u_claim_validator_and_narrator_exclusion` and `R246.selection_order_and_the_term_rules`; the copy-count check of the first ignores "copy-number" in the scope sentence; the pgx stub of `RC.s2_hemizygous_frame` carries both counts; the refusal pins of a confirmed allele with no term (and of a haplotype gene on chromosome X) in `R246.selection_order_and_the_term_rules` become pins of the rendered claim; `R203_DRUG_TEXT` and the oracle `r246_text` (behind `DP.dp7_new_sections_render_only_with_a_finding`, `DP.r203_f10_characterization_existing_claims`, `R246.allele_statements_as2_as3` and `R246.staged_genes_detected_frames_and_labels`) use the singular forms for a total of one.',
    '- **Exact-tail and section-order pins (fix r247).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, and the section-order assertions of the earlier v0.5.0 records move one place: the r246 record becomes the second-to-last section and the r245 record the third-to-last section.',
)

# r251: the S4 FIX record (part 1 of the code-review fixes: the notice of every report with a new type, the deletion alternate shapes, the test-only pins)
LOOP_SPEC_R251_HEADING = '## v0.5.0 run: S4 FIX r251 (decisions log)'
LOOP_SPEC_R251_LINES = (
    '- **Scope (fix r251).** Fix round 1 of the paired code review of S4 BUILD #11 and BUILD #12 (reviews r248 and r250), part 1 of 2: the findings F2, F3 and F5 and the test-only pins G1 and G4a. Part 2 (fix r252) owns F1, F4 and the level and phenotype pins. Each item has a tests-only red commit; F2 and F3 then have the change, while F5, G4a and G1 are tests only (production was already correct, and the red evidence is a mutant that survived the suites at the base and is killed by the new gate).',
    '- **Owner answers (2026-12-09), "accept all".** Every recommended disposition binds: F1 to F5 are fixed, F2 by option A (render the Limitations block, notice last, for any report that holds a new-type finding, template-made or not). The coverage gap of one review is accepted as not checked, and the confirming review runs its own mutants. No accepted-limits row is added.',
    '- **F2 (DP-23, option A).** `tools/render_report.py` renders the Limitations block, with `prompt_notice` last and once, for every report that holds a `discussion_prompt` or `pgx_gene` finding, however it was written; before, a model-made report (an accepted skeleton narration) had neither the block nor the notice. The Evidence and sources block stays template-only. A report without a new-type finding is byte-identical: the template-made and model-made renders of every committed synthetic document are unchanged, and a model-made report with a new type differs only by the appended block. DP-23 states the rule (amended: r251-F2); no clause is removed. The model never receives the notice or a new-type caveat id.',
    '- **F3 (R2 shapes).** `release_rarity_class` reads the singular `alternate_allele` only when the plural `alternate_alleles` field is absent; a plural field of another type (a string, a tuple, a null) gives `unknown`, with no fallback. The list must hold exactly one alternate, a non-empty string shorter than a string reference; an empty string alternate is `unknown`. The valid r245 shapes keep their results: a deletion `D` with one shorter alternate takes the gnomAD class, and an insertion, equal lengths, a longer alternate, several alternates, a missing reference and a missing frequency stay `unknown`.',
    '- **Test-only pins (F5, G4a, G1).** `R251.padded_registered_guideline_id_refused` and `R251.padded_registered_topic_id_refused` refuse a registered guideline or topic id with leading or trailing whitespace, a newline or a lookalike character, never trimming it (the topic gate is checked on its own, with a temporarily registered guideline mapping that is restored). `R251.label_equal_to_the_gene_not_repeated_where_the_segment_is_built` restores a reachable check of owner D-5: on the A7 coverage sentence and the detected prompt core, a new-type label equal to its gene prints the gene once, and a differing label, a trait finding and a carrier finding keep the gene segment.',
    '- **Pin moves (fix r251).** `R2E.rarity_effect_allele` and `R67.release_rarity_branch_matrix` in tests/test_interpretation.py gain the malformed-shape rows as additive rows; no existing row changes. The F2 gates are new (`R251.model_made_report_with_a_new_type_ends_with_the_notice` and `R251.accepted_skeleton_run_renders_the_final_notice`); `R245.prompt_notice_only_with_a_new_type` and the nine-entry digests are unchanged.',
    '- **Exact-tail and section-order pins (fix r251).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, and the section-order assertions of the earlier v0.5.0 records move one place: the r247 record becomes the second-to-last section, the r246 record the third-to-last section and the r245 record the fourth-to-last section.',
)

# r252: the S4 FIX record (part 2 of the code-review fixes: the medicine sentence rule, the chromosome X reason, the test-only pins)
LOOP_SPEC_R252_HEADING = '## v0.5.0 run: S4 FIX r252 (decisions log)'
LOOP_SPEC_R252_LINES = (
    '- **Scope (fix r252).** Fix round 1 of the paired code review of S4 BUILD #11 and BUILD #12 (reviews r248 and r250), part 2 of 2: the findings F1 and F4 and the test-only pins G2 and G3. F1 and F4 each have a tests-only red commit and then the change; G2 and G3 are tests only (production was already correct, and the red evidence is a mutant that survived every suite at the base and is killed by the new gate).',
    '- **Owner answers (2026-12-09), "accept all".** F1 is fixed: the medicine sentence of a gene claim is compared with `confirmed_drugs`, and none is allowed when none is actionable. F4 is fixed with the exact new closed reason `this report does not interpret phenotype terms for chromosome X`, an amendment of PGX-20. No accepted-limits row is added.',
    '- **F1 (validator rule; DP-17, PGX-3, PGX-16, PGX-20).** In the `s_pgx` section a claim carries the sentence "Mention this result to your doctor or pharmacist before starting <drugs>." only when it cites exactly one gene result that is detected with a confirmed allele and `confirmed_drugs` of that gene and those alleles is not empty, and then `<drugs>` is exactly `drugs_phrase` of that list. A different, extra, missing or reordered medicine, a padded, repeated, case-changed, Unicode or newline form of the sentence, the sentence for a result with no actionable medicine, and the sentence in a claim that cites two gene results or none are refused with R2, and so is any registered medicine name outside the sentence. The sentence is found in any case, spacing or Unicode form, so an altered sentence is never read as no sentence. A claim of a result with no confirmed allele still refuses every medicine sentence except the exact PGF-02u claim, which is judged by equality as before; every earlier refusal is kept. Each cited finding is checked once. The sentence constant moves to `tools/prompts.py` and the narrator imports it; the medicine derivation is unchanged, no clause of a contract changes, and no production R12 or DP-33 filter is added (BUILD #13).',
    '- **F4 (PGX-20, amended: r252-F4).** The closed `<reason>` list gains `this report does not interpret phenotype terms for chromosome X`. `_pgx_reason` returns it for a complete, unambiguous haplotype result on chromosome X, after the reasons for the gene class, completeness and phasing and before the no-term reason, which was false there because PGX-10 prints no term on chromosome X whatever the source table holds. The claim stays R12-clean. No staged gene can reach the state (none is a chromosome X haplotype gene); invented genes pin both reasons, one on chromosome X with a T8 term and one on an autosome with no T8 row.',
    '- **Test-only pins (G2, G3).** `R252.g2_only_a_level_a_or_b_pair_names_a_medicine` registers an invented gene whose pair for one medicine is level C (and others with no pair, another level or another gene) and requires that `confirmed_drugs`, the claim and the validator never name it. `R252.g3_an_uncounted_detected_marker_prints_no_term` gives a complete haplotype result with a term one detected marker whose call is not counted, in each position and for each other zygosity, and requires PGF-02 with AS-3 and no term.',
    '- **Pin moves (fix r252).** `R246.selection_order_and_the_term_rules` in tests/test_contracts.py expected the no-term reason for a chromosome X result, which is the false statement F4 removes; it now expects the chromosome X reason, and no other assertion of an earlier gate changes. The F1 and F4 gates are new; the nine-entry digests are unchanged.',
    '- **Exact-tail and section-order pins (fix r252).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, and the section-order assertions of the earlier v0.5.0 records move one place: the r251 record becomes the second-to-last section, the r247 record the third-to-last section, the r246 record the fourth-to-last section and the r245 record the fifth-to-last section.',
)

# r256: the S4 BUILD #15 record (the privacy fix, the synthetic end-to-end layers, the no-advice proof, TMP11)
LOOP_SPEC_R256_HEADING = '## v0.5.0 run: S4 BUILD #15 (decisions log)'
LOOP_SPEC_R256_LINES = (
    '- **Scope (build r256).** S4 BUILD #15: the privacy fix of the `hash` violation message, the synthetic end-to-end layers of the v0.5.0 plan for every new result kind (the frame layer, the coverage rule, the mixed report, the all-excluded cases, the narration routing table and the release layer), the proof that no new-type text gives dose, switch, stop, diagnosis or supplement advice, and the TMP11 pre-approval. The nine curated findings, the merged panel and the three data files do not change.',
    '- **Owner answers (2026-12-09, "accept all").** Privacy fix: no violation message that can reach a model repair turn carries a filesystem path. The `hash` message of tools/validate_report.py names the two hashes and not the findings path; every other validator message and the stage-3 messages that reach a repair turn carry rule codes, ids and words only. `R256.repair_turn_carries_no_filesystem_path` runs the full route, local and online, with a model reply that mis-copies the hash and scans every message of every request for the findings path, its directories and the home directory; it failed before the fix. Q1: `assemble_pgx_gene` raises a TypeError for a hand-built panel whose pgx entries lack coordinates, which the shipped panel never reaches; accepted, recorded here, no accepted-limits row. Q2: the dbSNP and gnomAD source labels of the merged panel are fixed at release verification, not in this build. Q3: TMP11 may raise its bound only when this build measures a peak above the current bound; the measured peaks stayed under it, so tests/test_tmp_hygiene.py is unchanged.',
    '- **Layers.** Frame layer (`R256.frame_layer_claims_are_the_document_frames`, tests/test_contracts.py): an invented panel and three invented raw files (`fixtures/raw.v050.frames*.synthetic.txt`: an unknown sex, an inferred male, an inferred female) render every frame DPF-01 to DPF-10 for both prompt kinds and every PGF frame with AS-1 to AS-3, the singular forms, a labeled marker, a rare allele and the closed reasons; each claim equals an oracle built from the document frames. PGF-06 is reached at the caller seam, because the annotator refuses a copy-number table before assembly; the reason "phasing" is rendered from an edited finding, because no raw construction of the panel reaches a complete, unphased ambiguous result with a confirmed allele; PGF-05b uses an invented gene. Release layer (`R256.release_layer_*`, tests/test_release_panel.py): every committed raw fixture on the shipped merged panel and three new invented fixtures (`raw.v050.release-hom`, `raw.v050.release-named`, `raw.v050.release-missing`): schema 1.3.0, the validator and the notice rule, every new-type claim exactly its closed frame, the r255 golden nine claims, hash pins of the findings and the report, the D-8 nine not-measured lines and the Summary count lines. The mixed report, the table-driven all-excluded cases (groups dropped from the shipped panel) and the narration routing table (`R256.every_route_keeps_new_type_findings_out_of_every_request`, tests/test_interpretation.py) complete the layers.',
    '- **Coverage table.** `R256_COVERAGE` names, for every fixture and new-type finding, its type, state, frame id and variant; the run must equal it row for row, and its frame ids must equal the frame ids parsed from docs/discussion-prompts.md and docs/pharmacogenomics.md, so a frame id that no fixture exercises, or one that the documents do not list, fails. The uncallable markers are TPMT rs1800462 (never read: `not_covered` whatever the file holds, with `tpmt_coverage`) and `not_assayable`.',
    '- **Leak-scan design.** Structural: every new-type claim is exactly its closed frame (production R12 and closed-frame equality). Registry scan: every drug display name, topic phrase and guideline source phrase carries no digit and, wrapped in each frame, passes production R12 and the oracle. Rendered scan: every claim, caveat and notice of the new-type sections of every release-layer report passes the oracle and production R12, and a blunt word list outside the pattern machinery hits only whole exact-equality texts (`array_limits` and `prompt_scope`), so the exemption hides no leak. The existing carrier, association and trait sentences, the N1 negation included, are outside R12 by WR-1 and outside this proof.',
    '- **Accepted, recorded here.** The benchmark harness can request narration for a mixed document it cannot validate. ADJ-B: the medicines of a gene claim derive from the registries, equal to the pairs of the panel for every staged gene. No accepted-limits row is added by this record.',
    '- **The plan and the repository.** A detected CYP2C9 result renders PGF-02m: the superset alleles of both CYP2C9 markers leave no named allele confirmed, so the named CYP2C9 allele of the plan is not reachable; the named CYP2C19 allele with its term is. PGF-05b is reached by TPMT, whose rs1800462 is counted and never read.',
    '- **Pin moves (build r256).** No existing assertion moves apart from the loop-spec pins below. `R256_RELEASE_PINS`, `R256_RELEASE_CLAIMS`, `R256_D8_LINES` and `R256_SUMMARY_NEW_TYPE_LINES` are new characterization pins computed at the base of this build.',
    '- **Exact-tail and section-order pins (build r256).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, and the section-order assertions move one place, because this record follows them: the r255 record becomes the second-to-last section, the r254 record the third-to-last, the r252 record the fourth-to-last, the r251 record the fifth-to-last, the r247 record the sixth-to-last, the r246 record the seventh-to-last and the r245 record the eighth-to-last.',
)

# r260: the S4 FIX r260 record (F-03, F-02, F-01 and F-10 of the S4 part 2 reviews)
LOOP_SPEC_R260_HEADING = '## v0.5.0 run: S4 FIX r260 (decisions log)'
LOOP_SPEC_R260_LINES = (
    '- **Scope (fix r260).** S4 FIX r260, the second part of fix round 1 for S4 part 2 (the areas of BUILD #12 and BUILD #14): the code review findings F-03, F-02, F-01 and F-10, in that order. The nine curated findings, the nine-entry report, the merged panel, the three data files, the staged files, the schema files, the version literals and the panel version (0.4.0) are unchanged, and no safety layer changes. Each finding has its own tests-only red commit before its fix; the red gates fail for the reason stated, not for an import error.',
    '- **Owner answers (2026-12-09).** "I am willing to accept them" (the recommendation for each of F-01, F-02, F-03 and F-10): each is fixed as recommended. For F-10 the owner asked the builder to propose the exact Summary text; it is stated below and is shown to the owner at the stage close.',
    "- **F-03 (PGX-8).** `check_pgx_tables` (tools/build_panel.py) requires a stated `superset_alleles` to be an object whose keys and values are allele-name strings and whose values name an allele of the same table (`{}` is allowed; null, a list, a string, a number, a non-string key or value and an unknown parent are refused). The check runs for every table that states the key, a single-marker gene included, and a haplotype table without the key stays refused as before. Each message names the gene and prints no value; the star-name grammar and the single-marker rule stay with `haplotype.superset_table`. `assemble_pgx_gene` (stage2/annotate.py) refuses a haplotype table whose map is missing or not an object, so a table that never went through the build gate cannot change a finding (a null map gave one confirmed copy and a source phenotype term where the curated map gives none); the refusal reaches the user as the annotator's panel refusal. `call_gene` keeps its default for direct callers. The seven staged tables and the shipped data pass without a data change.",
    '- **F-02 (PGX-5).** A `pgx_gene` finding must carry its `pgx` object with every field the frames read. `require_pgx` (tools/prompts.py) lists `PGX_FIELDS`: `class`, `defining_markers`, `defining_total`, `measured_count`, `alleles_detected`, `completeness`, `phasing` and `phenotype_term`; the frames read them as follows: PGF-01 and PGF-02 all eight, PGF-02m the two counts and the confirmed alleles, PGF-02u the class, the phasing, the counts, the confirmed alleles and `ambiguous_drugs`, the other frames the counts and the completeness (PGF-06 only the state). A missing, empty or non-object `pgx`, or one that lacks any of the eight, is refused in every state with a ValueError that names the finding once; the fallbacks to the legacy coverage sentence and to the legacy detected sentence are removed, so the validator, which builds its oracle by the same `new_type_claim`, reports an R12 frame error that names the finding, and a hand-edited report cannot validate it. stage3/run.py builds the template report before every route (template, skeleton, full, local, online and printed payloads), so a refused finding ends in exit 1, one message, nothing written, nothing printed and no model call. Characterization: every finding the annotator makes for the shipped panel and for the invented panels, in all six states, carries the eight fields and renders as before.',
    '- **F-01 (DP-16, DP-17, PGX-16, PGX-20).** `drugs_phrase` joins up to four registry names by ", " with " or " before the last and no serial comma: one name is the name, two are "A or B", three are "A, B or C" and four are "A, B, C or D". With more than four the first four are joined by ", " and the fixed registry clause follows after a space: "A, B, C, D and other medicines in the same guideline". The clause is the registry phrase of PGX-16 and keeps its own "and"; the four names are not alternatives to each other there but the start of an open list, so DP-17 ("or" before the last of the names) is not applied across the clause and the sentence reads as before. DP-16 and PGX-16 are not amended. PGF-01, PGF-02, PGF-02u and the validator\'s frame equality share the one function and move together; the oracle of `R260.f01_*` reads the join rule and the clause from the text of the two contract documents.',
    '- **F-10 (DP-7, PGX-4).** In a document that holds a finding of a new result type the Summary names what it counts: the total counts findings, the discussion-prompt line counts discussion prompts and the gene line counts pharmacogenomic gene results. Old and new lines of the committed example (the shipped panel on the first synthetic raw file): "nineteen curated markers were examined: eight were measured, eleven were not measured, and zero returned no call or an uninterpretable result." becomes "nineteen findings were examined: eight were measured, eleven were not measured, and zero returned no call or an uninterpretable result."; "two discussion prompt markers were examined: zero were measured, two were not measured, and zero returned no call or an uninterpretable result." becomes "two discussion prompts were examined: zero were measured, two were not measured, and zero returned no call or an uninterpretable result."; "seven pharmacogenomic result markers were examined: zero were measured, seven were not measured, and zero returned no call or an uninterpretable result." becomes "seven pharmacogenomic gene results were examined: zero were measured, seven were not measured, and zero returned no call or an uninterpretable result."; the singular forms read "one finding was examined", "one discussion prompt was examined" and "one pharmacogenomic gene result was examined". The lines of the other types ("six carrier status markers were examined") are unchanged, and a report with no new-type finding keeps every Summary line byte for byte (the nine-entry report). The numbers are words and no new wording enters a pattern list. The README excerpt carries the new total line.',
    '- **Pin moves (fix r260).** In tests/test_contracts.py: `s2r7_gene_table` states the explicit empty superset map; `DP.every_known_result_type_has_a_section` and the marker-only stub of `RC.s2_hemizygous_frame` carry every pgx field; `RC.s2_hemizygous_frame` pins the RC-2 sentences for the discussion prompt only (a detected gene result renders its PGF frame, whose X rules R246 and R252 pin) and pins the partial stub as refused; the `zeta medicine and other medicine` literals, `R256_DRUGS_PHRASE`, the capecitabine literal and the TPMT PGF-02u literal say "or"; `DP.dp7_new_sections_render_only_with_a_finding` asserts the new Summary nouns. In tests/test_release_panel.py: the three medicine literals of `S3B9E.staged_end_to_end_through_the_validator` and `R256_RELEASE_CLAIMS`, `R256_SUMMARY_NEW_TYPE_LINES`, and `R256_RELEASE_PINS` (two report digests move with F-01, all fifteen with F-10; no document digest moves, and with the old Summary nouns put back every report hashes to the earlier pin). In README.md the report excerpt line.',
    '- **Exact-tail and section-order pins (fix r260).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, and the section-order assertions move one place, because this record follows them: the r259 record becomes second to last, r256 third, r255 fourth, r254 fifth, r252 sixth, r251 seventh, r247 eighth, r246 ninth, r245 tenth. No accepted-limits row is added.',
)

# r262: the S4 FIX r262 record (F-11 of the S4 part 2 confirm review)
LOOP_SPEC_R262_HEADING = '## v0.5.0 run: S4 FIX r262 (decisions log)'
LOOP_SPEC_R262_LINES = (
    '- **Scope (fix r262).** S4 FIX r262, fix round 2 of at most 3 for S4 part 2 (the area of F-02 of the r260 fix): the confirm review finding F-11, a wrong-typed field of the `pgx` object that is neither refused before rendering nor refused by the validator. The nine curated findings, the nine-entry report, the merged panel, the three data files, the staged files, the schema files, the version literals and the panel version (0.4.0) are unchanged, and no safety layer changes. The tests-only red commit comes before the fix; its refusal gates fail for the reason stated (the template renders the malformed value and the validator names no field), not for an import error.',
    '- **Owner answer (2026-12-09).** "Fix" (the recommendation for F-11): the type and value of every PGX-5 field the frames read are checked before any frame is rendered, in the shared frame path and therefore in the validator\'s oracle, and a finding that fails the check is refused with its id (exit 1), in the template and on every route. The annotator never produces such a document (a hand-corrupted findings file is needed), so this is hardening in the family of F-02.',
    '- **F-11 (PGX-5, PGX-6, PGX-8, PGX-10, PGX-20).** `pgx_field_problems` (tools/prompts.py) returns the names of the fields that fail, and `require_pgx` raises a ValueError that names the finding once and the fields, never a value. The checked fields and their sets: `class` is `haplotype` or `single`; `completeness` is `complete`, `partial` or `none`; `phasing` is `not_needed`, `resolved` or `unphased_ambiguous`; `defining_total` is an integer of at least one and `measured_count` an integer from zero to `defining_total`, and a bool is neither; `alleles_detected` is a list of non-empty strings (a string, a tuple, a null, an object or an empty element is refused); `defining_markers` is a non-empty list of objects, each with a `state` of the six states (`detected`, `covered_reference`, `covered_nocall`, `covered_uninterpretable`, `not_covered`, `not_assayable`), a `zygosity` of the six calls (`hom_ref`, `het`, `hom_alt`, `hemizygous`, `homoplasmic`, `unknown`) and a non-empty `rsid` string; `phenotype_term` is null or a term of `PHENOTYPE_TERMS`; `detected_markers` and `ambiguous_drugs`, when present, are lists of non-empty strings. The sets are the ones of PGX-5, PGX-10 and the findings schema, so no contract text is amended and no set is wider than the schema. Not checked, because no frame reads them: `gene`, `function_source_id`, the other marker fields (`effect_allele`, `allele_name`), the number of markers against `defining_total`, and the agreement of the counts, the completeness and the marker states with each other.',
    '- **Routes and the validator (F-11).** The check is part of `require_pgx`, which `new_type_claim` calls for every `pgx_gene` finding, so the template, the closed-frame builder of the validator and every route (template, skeleton, full, local, online and the printed payloads) refuse a malformed finding before any frame is built: exit 1, one message that names the finding once, nothing written, nothing printed and no model call, the first refusal of F-05 and F-02 being unchanged. The validator also calls `require_pgx` for every `pgx_gene` finding of the findings document, cited by a claim or not, reports an R12 frame error that names the finding and the fields, and returns before the rules that read the same fields (a null `alleles_detected` made one of them raise). A hand-edited findings document or report therefore cannot validate. Characterization: every `pgx_gene` finding the annotator makes for the shipped panel, the invented frame-layer panel and the staged gene states holds values inside these sets (the gate reads the sets from the schema, not from production) and renders as before, the 511 staged gene states and the release-layer pins included, with no digest moving.',
    '- **Pin moves (fix r262).** In tests/test_contracts.py, three existing stubs that are not annotator output and that PGX-5 forbids: `r260_full_pgx` carries its one defining marker (a covered reference call, so no claim text moves); the singular loop of `R245.pgf03_singular_for_a_one_marker_gene` sets `measured_count` equal to the edited total; the out-of-vocabulary term case of `R246.selection_order_and_the_term_rules` is a refusal by field name only, where it was rendered with the closed no-term reason. No data file, schema file or fixture changes, and no digest of tests/test_release_panel.py moves.',
    '- **Exact-tail and section-order pins (fix r262).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, and the section-order assertions move one place, because this record follows them: the r260 record becomes second to last, r259 third, r256 fourth, r255 fifth, r254 sixth, r252 seventh, r251 eighth, r247 ninth, r246 tenth, r245 eleventh. No accepted-limits row is added.',
)

# r264: the S4 FIX r264 record (F-12 of the S4 part 2 second confirm review)
LOOP_SPEC_R264_HEADING = '## v0.5.0 run: S4 FIX r264 (decisions log)'
LOOP_SPEC_R264_LINES = (
    '- **Scope (fix r264).** S4 FIX r264, fix round 3 of at most 3 for S4 part 2 (the area of F-02 and F-11, the PGX-5 object): the confirm review finding F-12, seven schema 1.3.0 invalid shapes that the template and the validator accepted (an `alleles_detected` item outside the star-allele or marker-label grammar, which is rendered into the claim text; a `detected_markers` item that is not an rsID; an `ambiguous_drugs` item outside the token grammar; a marker `rsid` that is not an rsID; a marker without `effect_allele` or without `allele_name`; a marker with an extra property). The nine curated findings, the nine-entry report, the merged panel, the three data files, the staged files, the schema files, the version literals and the panel version (0.4.0) are unchanged, and no safety layer changes. The tests-only red commit comes before the fix; its gates fail because the template renders the shape or names no failing path, not for an import error.',
    '- **Owner answer (2026-12-09).** "A" (option A of the second new finding of the r263 confirm review): the checks are derived from the `pgx` definition of schema/findings.schema.json, with a small in-repo checker that needs no jsonschema package, and a test that the checker agrees with jsonschema, where it is installed, on every probe of the reviewers; the next shape is then a schema fact and not a new decision. One last confirm review follows; any further finding goes to the owner (the fix-round limit). The annotator never produces such a document (a hand-corrupted findings file is needed), so this is hardening in the family of F-02 and F-11.',
    "- **Derivation rule (F-12, PGX-5).** `pgx_schema_problems` (tools/prompts.py) applies the `pgx` definition, and the definitions it references, to the object, to the items of `defining_markers` and to every list item, and returns the paths of the failing places (`defining_markers[0].rsid`, `alleles_detected[1]`, `gene`), in schema order, each once. The schema is READ from schema/findings.schema.json at run time, on first use, not embedded as constants: a constant could drift from the file, and a test shows that the verdict follows a changed schema file. No rule is written per field; a field, a pattern, a bound or a closed set that the schema gains or loses is the checker's verdict at once.",
    '- **Keywords supported (F-12).** `type` (object, array, string, integer, number, boolean, null; a bool is no number, and 2.0 is an integer to the schema), `enum`, `const`, `pattern` (a search, as jsonschema evaluates it, so the end-of-input construction of the identifier patterns holds), `maxLength`, `minimum`, `maximum`, `minItems`, `uniqueItems`, `items` (one schema), `required`, `properties`, `additionalProperties` (a boolean), `anyOf`, `allOf` and a local definitions reference; `description` is an annotation and constrains nothing. Any other keyword, an unknown type, a reference that is not local or names no definition, or a keyword of a shape the checker does not read, wherever it sits in the definition or in a definition it reaches, makes the checker refuse to start: `SchemaSubsetError`, a RuntimeError and deliberately no ValueError, so that no route turns it into the refusal of a finding and a schema change cannot be ignored silently. `const`, `maximum` and the unimplemented set are exercised on small schemas of the tests, because the definition uses none of them today.',
    '- **What a refusal says (F-12).** `require_pgx` raises a ValueError that names the finding once and the failing paths (at most twelve, then a count of the rest), never a value. A missing key is named by the path of the key; an extra property is named by the path of its object (`pgx` for the object itself), never by its key, because the key is a value of the file; an object that is not an object is named `pgx`. The r260 wording for an absent frame field stays and is followed by the paths. The template (`ReportRefused`), every route (exit 1, one message, nothing written, nothing printed, no model call) and the validator (an R12 frame error that names the finding and the paths, for a gene finding that no claim cites as well) all reach it through `require_pgx`; the validator needed no change.',
    '- **Two rules the repository keeps on top of the schema (F-12).** A count is an integer, never a float (the schema calls 2.0 an integer; the frames spell a count as a word), and `measured_count` does not exceed `defining_total` (a cross-field rule the schema cannot state). Both stay from r262 and are named in the agreement test as the only objects refused although the schema accepts them. The three keys that the schema requires and that r262 did not check, `gene`, `detected_markers` and `function_source_id`, and the five keys of a marker, are now checked; the annotator writes all of them (a characterization gate reads this from the schema), so every valid state, the 511 staged gene states and the release-layer pins included, renders and validates as before with no digest moving.',
    '- **Agreement test (F-12).** `R264.f12_the_template_gate_and_jsonschema_agree_on_every_probe_and_every_valid_state` runs in the schema pass only (skipped with a message where jsonschema is not installed): `require_pgx` and jsonschema, with the `pgx` object validated through the definition of the schema itself, agree on every probe of r261 and r263 and of the builder (at least ninety invalid and fifty valid objects), the only differences being the three named stricter probes. The probes of the builder violate each keyword of the definition at least once (pattern, maxLength, enum, type, minimum, minItems, uniqueItems, required, additionalProperties, allOf and the item type). No production module imports jsonschema; a test reads the imports and blocks the package.',
    '- **Pin moves (fix r264).** In tests/test_contracts.py, two existing stubs that are not annotator output and that schema 1.3.0 forbids: `r260_full_pgx` carries `gene`, `detected_markers` and `function_source_id` (no claim text moves, because no frame reads them), and the fifth medicine name of the cap case of the PGF-02u gate is renamed because the token grammar has no digit. No data file, schema file or fixture changes, and no digest of tests/test_release_panel.py moves.',
    '- **Exact-tail and section-order pins (fix r264).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, and the section-order assertions move one place, because this record follows them: the r262 record becomes second to last, r260 third, r259 fourth, r256 fifth, r255 sixth, r254 seventh, r252 eighth, r251 ninth, r247 tenth, r246 eleventh, r245 twelfth. No accepted-limits row is added; the row text proposed in the report is not appended.',
)
LOOP_SPEC_R266_HEADING = '## v0.5.0 run: S4 release verification (decisions log)'
LOOP_SPEC_R266_LINES = (
    "- **Scope (release verification r266).** S4 release verification, the last build of S4 before the owner's checkpoint: the version policy 0.5.0, the rebuild of the shipped panel with accurate source labels, the plural verb, the TMP11 bound, the three accepted-limits rows, the v0.5.0 owner-checkpoint text and the release-candidate documents. One characterization commit (the `R266C` gates) came first; each of the other items has a tests-only red commit and then the change. The staged files, the nine curated findings and claims, the schema files and every guard are unchanged. No tag, push or publication is made here; the owner does the checkpoint, the merge, the tag and the publication.",
    '- **Owner answers (2026-12-09).** "Approve all." for items 1 to 5 of the items before the release verification: the three Summary lines, AL-069 to AL-071 with the approved texts, the TMP11 bound of 54,000,000 bytes (the earlier pre-approval Q3 of the S4 BUILD #14 adjacent findings also applies), the status wording "release candidate until the owner tags it" with the version literals and panel_version at 0.5.0 in this ticket only, and the docs-only leftovers, the source labels and the plural verb.',
    '- **Version policy (item 2).** The package version, `__version__`, `PIPELINE_VERSION` and the `panel_version` of data/targets.release.json, data/targets.release-evidence.json and data/targets.release-panel.json are 0.5.0, and `python -m snp_insights --version` prints `snp-insights 0.5.0`. data/targets.carrier.json, data/targets.traits.json, data/targets.sample.json and data/panel.sample.json are not part of the release panel: they keep `panel_version` 0.1.0 and the characterization gate pins their bytes. The version strings of the mutation list of scripts/loop_mutations.py follow (the script is verification tooling and was not run), DESIGN.md states the version, and every history record keeps 0.4.0. The panel is rebuilt offline with the recipe of the r255 merge (`_staged_combined_build`: the nine-entry base, both staged files, the build inputs of the frozen packs and the same `--retrieved-at` time); `R255.the_three_files_reproduce_from_the_merge_and_the_rebuild` redoes the merge and the rebuild and compares the three files byte for byte. The byte diff from the base, re-run against the base commit, shows only the three `panel_version` lines and the two labels below.',
    '- **Source labels (item 4).** The build tool takes the label of a source verbatim from `--dbsnp-release` and `--gnomad-release`, so the rebuild helper derives both flags with `r266_merged_label`: the label of the nine curated captures, then one more capture dated by the retrieval date of the staged provenance (2026-12-07) with the count of the staged build inputs (fifteen: the twelve pharmacogenomics entries, the two prompts and the carrier CFTR). Every one of the fifteen has its dbSNP record and its gnomAD record in the capture log of the frozen pack of that date. dbSNP now reads "variation-api-2026-11-11 (3 entries), 2026-11-14 (5 entries), 2026-11-23 (1 entry) and 2026-12-07 (15 entries)" and gnomAD "graphql-2026-11-11 (3 entries), 2026-11-14 (5 entries), 2026-11-23 (1 entry) and 2026-12-07 (15 entries)"; the counts add up to the 24 entries of the panel for each source. `R266.source_labels_count_the_entries_each_source_served` pins both labels and the counts against the panel. The nine-entry base and the all-excluded drop keep the labels of the nine captures, so the nine-entry documents keep their bytes.',
    '- **Plural verb (item 3).** PGX-20 (amended: r266-PV): a count of one of two or more defining markers reads "one of <total> defining markers was measured" in PGF-01, PGF-02, PGF-04 and PGF-05b and "one of <total> defining markers yielded a usable call" in PGF-02m; zero and every count of two or more keep the plural; the one-marker singular forms of r247, PGF-03, PGF-05a, PGF-06 and PGF-02u are unchanged, and every other word of each frame is kept (the second sentence of PGF-02m keeps "these calls"). The renderer (`pgx_gene_claim`, `pgx_missing_claim` and `new_type_claim` in tools/prompts.py) and the oracle of tests/test_contracts.py (`r266_pv`, applied to the frame table read from the document) move together; production R12 and the closed-frame equality read the same renderer. No nine-entry claim holds a gene result, so the nine curated findings and claims are byte-identical. A hand-built finding with one measured marker in PGF-02u keeps the plural, which the annotator never produces (an unphased ambiguous result needs two detected markers).',
    '- **TMP11 (item 5).** `PEAK_LIVE_BYTES` moves from 48,000,000 to 54,000,000 bytes under the pre-approval Q3 and the owner answer "Approve all.". Three runs of tests/test_tmp_hygiene.py at the tip before this record measured peaks of 48,187,344, 43,994,579 and 48,187,343 bytes; two of them exceed the old bound. The pin `TMP11.peak_bound_moved_to_54_mb_by_owner_answer_q3_s4_release_verification` replaces the pin of the 48 MB move; nothing else in that file changed.',
    '- **Accepted-limits rows (item 6).** AL-069 (the negative disclaimer of the two-copy carrier sentence), AL-070 (a Summary claim of an IR built outside the pipeline) and AL-071 (the PGX-5 schema-subset checker) are appended after AL-068, in order, with exactly the approved texts in the seven-column form of the register, severity LOW, dated 2026-12-09. The pins that count or order the rows move with them: `APPENDED_ROWS` and the exact-tail, order and verbatim assertions in tests/test_docs_release.py, the ten loop-spec record assertions that said AL-069 was not yet appended, and the two register-order assertions of tests/test_contracts.py (`RC.contract_text_is_final_and_generic`, `RC.s2_last_row_pin_moves`), where every index from the end moves by three.',
    '- **Documents (item 7).** README, AGENTS.md, getting-started, reference-data, owner-checkpoint, roadmap and panel-curation state counts and status only: a release candidate until the owner tags it, panel version 0.5.0 and package version 0.5.0, the merged panel of 24 entries and nineteen findings per ordinary file. The line that said the Summary counts "markers" now says it counts findings (a pharmacogenomic gene result counts once). The owner checkpoint states that each new section can read "not measured", that a prompt is a question to bring to a doctor and not advice, that a pharmacogenomic line is about the tested markers only and the TPMT limit, keeps the one-word private report (`ok`, `coverage-poor` or `defect-suspected`, with the commit id and the phrase "report generated and inspected locally", no counts, no rsIDs, no states) and adds the line about wording that reads as advice. The panel-curation digest line and a release-verification bullet record the rebuilt panel.',
    '- **Pin moves (release verification).** In tests/test_release_panel.py: the version checks of the targets and evidence shapes and the three version-literal gates now read 0.5.0; `REVIEWED_PANEL_SHA256`, `S3B10_SHIPPED_SHA256` (all three files), `S3B10_FT_DIGEST`, `STAGED_COMBINED_DIGEST` and `R67_PANEL_SOURCES` follow the labels and the stamps; the thirty digests of `R256_RELEASE_PINS` moved with the labels and then with the pipeline version, and the R266C gates pass unchanged across both; `R256_RELEASE_CLAIMS` and one report digest moved with the plural verb; the nine-entry base and `r256_drop` restore the labels of the nine captures. In tests/test_contracts.py: the 21 digests of `CHAR9_DIGESTS`, `S2R7_CHAR_DIGESTS`, `S2C5_RAW_SEX_DIGESTS`, `S2R7F_BASE_PAYLOADS` and `S2R7F_R259_PAYLOADS` moved with `provenance.pipeline_version`; with `PIPELINE_VERSION` set back to 0.4.0 every old digest is reproduced, so nothing else moved. In tests/test_docs_release.py: `EXPECTED_VERSION`, `V040_VERSION`, `README_STATUS`, `AGENTS_STATE_HEADING`, `AGENTS_STATE_PARAGRAPH`, the AGENTS roadmap item 2, the README limitation key, the release-wording pins, the roadmap v0.5.0 section (a status block of six blocks) and the register pins above. In tests/test_cli.py: the `--version` text.',
    '- **Exact-tail and section-order pins (release verification).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, and the section-order assertions move one place, because this record follows them: the r264 record becomes second to last and every earlier record one place further from the end.',
)

# r268: the S4 FIX r268 record (R267-F1 fixed, R267-F2 accepted)
LOOP_SPEC_R268_HEADING = '## v0.5.0 run: S4 FIX r268 (decisions log)'
LOOP_SPEC_R268_LINES = (
    '- **Scope (fix r268).** S4 FIX r268, the fix of the release verification review r267: finding R267-F1 (the README status wording) and the recorded acceptance of R267-F2. Documents and tests only: no code, no data file, no schema, no version literal and no accepted-limits row changes.',
    '- **Owner answer (2026-12-10).** "Accept recommendations" for the review r267: R267-F1 is fixed, R267-F2 is accepted.',
    '- **Sentences changed (R267-F1).** The last bullet of the README limitations list said the panel was "merged for v0.5.0, which is in progress, panel merged, not released." and now says "merged for v0.5.0, which is a release candidate until the owner tags it.", the wording of the README Status section, AGENTS.md and docs/roadmap.md. Two more current-status sentences state the same status with the same phrase, so that every current-status document says "release candidate": docs/getting-started.md ("merged for v0.5.0 (a release candidate until the owner tags it)", was "which the owner has not yet tagged") and the release facts of docs/owner-checkpoint.md ("and v0.5.0 is a release candidate until the owner tags it.", was "and the owner has not yet tagged v0.5.0."). Neither of those two used the older wording; they said "not yet tagged", which is true but not the phrase of the other documents.',
    '- **Hits classified.** A search of every tracked file for "in progress, panel merged, not released" and "panel merged, not released" found one hit, README.md, the sentence above (current status, fixed). The pattern "has not yet tagged", "not yet tagged", "not released" and "unreleased" found these other places: docs/getting-started.md and docs/owner-checkpoint.md (current status, reworded as above); README.md line 104 and the AGENTS.md roadmap item 2 (current status, true and consistent with release candidate, unchanged because each sits in a document whose status paragraph already says release candidate); a test comment of the r255 pin move in tests/test_docs_release.py (history, unchanged); the history records of this file and docs/panel-curation.md carry none of these phrases. No other document carried the older wording.',
    '- **New gate.** `R268.current_status_is_a_release_candidate` (tests/test_docs_release.py): in README.md, AGENTS.md, docs/getting-started.md, docs/owner-checkpoint.md and docs/roadmap.md no text contains either older wording, one paragraph that names 0.5.0 also says "release candidate", and no text claims a release, a shipment, a publication or a tag for v0.5.0; the README limitations bullet, the getting-started sentence and the owner-checkpoint sentence are pinned whole. It failed on the base for the README wording and passes on the tip.',
    '- **R267-F2 (accepted).** The accepted-limits register capitalizes the first letter of each row text, and the approved text of AL-069 to AL-071 was a lowercase list fragment; the rest is identical. The owner accepted this: docs/accepted-limits.md is unchanged.',
    '- **Pin moves (fix r268).** In tests/test_docs_release.py: `_strip_shipped` also strips the three approved release-candidate sentences (the denylist of release claims in `V030S3.release_wording` and `V030S3G.no_release_claim_in_release_docs` matched "release candidate" in them; every other sentence is still scanned, and the new gate pins the three sentences whole). No other assertion moved; no test pinned the old README sentence itself, only its key phrases.',
    '- **Exact-tail and section-order pins (fix r268).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, and the section-order assertions move one place, because this record follows them: the r266 record becomes second to last and every earlier record one place further from the end.',
)

# r270: the v0.5.1 S1 record (brief revision 1, the owner answers Q1 to Q5 and D1, issue 23)
LOOP_SPEC_R270_HEADING = '## v0.5.1 run: S1 sex inference (decisions log)'
LOOP_SPEC_R270_LINES = (
    '- **Brief revision 1 (2026-12-10).** The owner confirmed the brief of the v0.5.1 run. Items 1 to 9 follow as plain statements, then the owner answers Q1 to Q5 and the record of D1 (issue 23).',
    '- **Brief 1 (objective and deliverable).** Release v0.5.1, a patch release after v0.5.0: fix the sex-inference regression (issue 23) and clear the small follow-ups filed at the v0.5.0 close (issues 24 to 28). No new result kind, no new panel entry and no change to any shipped finding. The deliverable is code, tests and documents on a branch for the owner to merge; the owner does the private checkpoint, the merge, the tag and the release.',
    '- **Brief 2, D1 (issue 23, regression).** `infer_sex` returns `male` for a file with Y calls and a few heterozygous X calls, and still returns `unknown` for a materially conflicting file. With at least one Y call the result is `unknown` only when there are at least 20 X calls and more than 5% of them are heterozygous; with fewer than 20 X calls any heterozygous X call gives `unknown`. Evidence: named tests on invented files, the r211 fixtures keep their results, RC-2.3 and RC-2.4 and the pins that name the old rule move with the new text, no shipped finding changes (the golden hashes pass), and a reviewer reproduction with invented files, including the case the r211 rule was written for: a file that is not clearly male never makes an X call hemizygous.',
    '- **Brief 2, D2 (issue 24).** The README statement about which tests run separately matches the real entry points and the CI workflow, and the pins that quote it move with it.',
    '- **Brief 2, D3 (issue 25).** Intentional Unicode test inputs in the test sources are written as `\\u` escapes so the test sources are ASCII. Evidence: the string values the tests use are identical before and after (a comparison script), all suites pass unchanged, and a gate fails if a literal non-ASCII character is added to a test source.',
    '- **Brief 2, D4 (issue 26).** The unreachable provisional detected branch for `pgx_gene` in `new_type_claim` is removed with its pins; no rendered byte of any report changes.',
    '- **Brief 2, D5 (issue 27).** The refusal message of `haplotype.superset_table` names the field and never prints the key, and a test pins it.',
    '- **Brief 2, D6 (issue 28).** The TMP11 peak measurement of tests/test_tmp_hygiene.py is isolated so that the peak of the same tree no longer varies with what else is in the temp directory; if that cannot be done in one bounded ticket, the variance and the reason for the bound are documented in the test and the decision log (at most one fix round on this item).',
    '- **Brief 2, D7 (version).** The package version, `__version__`, `PIPELINE_VERSION` and every `panel_version` of the release panel move to 0.5.1 in the release verification ticket only, by the v0.5.0 recipe; the only data differences are the version stamps, proved by a byte diff; the documents say release candidate until the owner tags it and never claim a release.',
    '- **Brief 2, D8 (gates).** The whole verification entry point and the schema pass pass at the final local commit in a fresh clone, with no new system-temp entries; the builder mutants are rerun by the orchestrator and survivors are classified; every reviewer report passes the validator; this loop-spec records the run.',
    "- **Brief 3 (scope and exclusions).** Only the files these items need. Excluded: any new panel entry, any curation, any change to the discussion-prompt and pharmacogenomics contracts, to the schema files, to `scripts/guard.py`, to `hooks/`, to `.github/`, to `docs/security.md` and to the two staged release data files, any accepted-limits row without the owner's approval of its text, the later issue 8 and the harness issue 29 (deferred, no user effect).",
    '- **Brief 4 (constraints).** The rules of AGENTS.md apply: never push, never work on the default branch, no destructive operation, tracked files stay generic, commits carry an `Assisted-by:` trailer. Real DNA, findings and reports never enter any agent-accessible tree, and the owner reports checkpoint outcomes as one word. American English.',
    '- **Brief 5 (work list).** Known and closed: issues 23 to 28. Not open-ended, and no discovery stage.',
    '- **Brief 6 (quantitative goals).** None. The TMP11 item is a measurement-stability item with a documented fallback.',
    "- **Brief 7 (autonomy).** The run may fix reproduced defects of its own work without asking. It asks the owner about scope or severity disputes, any accepted limit, any change to a rule's text beyond D1, and the fix-round limit.",
    '- **Brief 8 (tier and priorities).** Issue 23 is STANDARD (it changes how X calls are read, but no shipped entry is on X and the change is reversible; the review attacks the case the old rule protected); issues 24 to 28 are LOW, built and gated one by one and reviewed once together; release verification is STANDARD. Failure priorities, in order: (1) a wrong sex inference making an X call hemizygous for a file that is not clearly male, (2) any change to a shipped finding or report byte, (3) a gate that cannot fail, (4) a privacy slip. Fix rounds: at most three for STANDARD and two for LOW, then the owner decides.',
    '- **Brief 9 (limits).** A soft limit on the number of tickets, tracked and reported, never blocking. Stages: S1 issue 23; S2 the chores of issues 24 to 28 with a bundled review; S3 release verification.',
    '- **Owner answer Q1 (scope).** Issues 24 to 28 are included with issue 23; issue 29 stays open (deferred); issue 8 stays later.',
    '- **Owner answer Q2 (version policy).** The package version, `__version__`, `PIPELINE_VERSION` and the `panel_version` of the three release data files move to 0.5.1 together in the release verification ticket, by the v0.5.0 recipe; the panel is otherwise unchanged.',
    '- **Owner answer Q3 (self-dispatch).** The v0.5.0 instruction carries over with the same limits: the orchestrator launches builders and reviewers itself with the planned models, stops at the end of every stage, at every question for the owner and whenever something unusual happens, and passes no owner gate.',
    '- **Owner answer Q4 (tier of issue 23).** STANDARD: a code review and a confirmation of every fix. The owner later added a second, independent code review of this stage; the tier did not change.',
    '- **Owner answer Q5 (branch).** `fix/v0.5.1-sex-inference-and-followups`, created from the v0.5.0 tag.',
    '- **D1 rule (build r270, issue 23).** In `infer_sex` (stage2/annotate.py), with at least one Y call the result is `unknown` in either case: the file has at least 20 X calls and more than 5% of them are heterozygous, or it has fewer than 20 X calls and at least one is heterozygous. A file with a Y call that meets neither conflict condition infers `male`. A file with no Y call is unchanged. The 5% threshold is the same one the inference already uses in the no-Y branch. Every reader of the sex value and the wording of every finding and report are unchanged.',
    '- **Amendment (build r270).** RC-2.3 and RC-2.4 in docs/rule-changes.md are marked `(amended: r270-SX)`. The old clause: a Y call together with a heterozygous X call anywhere in the file infers `unknown`. The new clause is the rule above. The reason: real male files carry a few heterozygous X calls, and the old clause turned a clearly male file into `unknown`, so its X markers lost their hemizygous reading. No clause is removed; the safeguard stays, so a file that is not clearly male never makes an X call hemizygous. RC-2.4 gains the invented fixtures of the new rule and keeps the r211 fixtures.',
    '- **Tests (build r270).** In tests/test_interpretation.py, the characterization pins `R270.char_*` (the cases the rule leaves unchanged: no Y call, no heterozygous X call, the materially conflicting large file, the small r211 conflicting fixtures and a female-like file with spurious Y calls) passed on the base; the named tests `R270.*` failed on the old rule for 100 Y calls with 2000 X calls and 1, 5 and 60 heterozygous X calls, for 20 X calls with 1 heterozygous call, for 21 X calls with 1, and for the end-to-end hemizygous reading of a male-like file with a few heterozygous X calls. The named edge tests exercise raw parsing and sex inference directly. Separate tests exercise the real annotation path for the end-to-end male-like and never-hemizygous examples. In tests/test_contracts.py, `R270.rc2_sex_inference_amendment_text` pins the amendment text.',
    '- **Pin moves (build r270; RC-2.3, RC-2.4).** In tests/test_contracts.py: the `infer_sex` row of `RC.s2_x_sex_fixtures` with 41 X calls and one heterozygous call (2.4%) moves from `unknown` to `male`, because it named the old any-heterozygous rule; `RC.r185_markers_at_their_clauses` enumerates the review markers of docs/rule-changes.md and gains `r270-SX` at RC-2.3 and RC-2.4. In tests/test_docs_release.py: the exact-tail and section-order pins of this record. No shipped finding, nine-entry claim or golden hash changes: no shipped entry is on X, and the golden-hash tests pass unchanged.',
    '- **Register (build r270).** No accepted-limits row is added.',
    '- **Exact-tail and section-order pins (build r270).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, and the section-order assertions move one place, because this record follows them: the r268 record becomes second to last and every earlier record one place further from the end.',
)

# r274: the v0.5.1 S1 FIX r274 record (brief revision 2 and the accepted boundary observation, issue 23)
LOOP_SPEC_R274_HEADING = '## v0.5.1 run: S1 FIX r274 (decisions log)'
LOOP_SPEC_R274_LINES = (
    '- **Scope (fix r274).** S1 FIX r274, fix round 1 of at most 3 for issue 23, after the two code reviews of the build r270 (findings R271-F1, S1-R273-F1 and S1-R273-F2). No rule, no production code, no data file and no shipped finding changes; the owner accepted all four dispositions.',
    '- **Brief revision 2 (2026-12-11).** The owner confirmed this clarification of the brief: "The shipped panel entries, findings, report claim text and pinned golden outputs remain byte-identical. The Provenance line may display a different inferred-sex value for inputs whose inference changes under D1." It restates the byte-stability priority of the brief and changes no code (S1-R273-F1).',
    "- **Accepted boundary observation (2026-12-11).** Both reviewers observed that with one Y call and a heterozygous X call at a probe other than the assayed marker, the X marker's Stage 3 claim text is neutral at 19 X calls and reads as a single-copy statement at 20 and 21 X calls, because the file then infers `male` under D1. With the heterozygous call at the marker itself, the finding records `hemizygous` and the unchanged allele-agreement guard keeps the discussion-prompt text neutral. The owner accepted this as the intended behavior of the approved D1 rule, and no accepted-limits row is added: docs/accepted-limits.md is unchanged.",
    '- **R271-F1 (fixed).** The RC-2.4 phrase assertions of `R270.rc2_sex_inference_amendment_text` now pin the exact boundary sentence "20 X calls with 1 heterozygous is male, with 2 is unknown". RC-2.4 already carried that sentence, so the stronger assertion cannot fail on the tip and has no red commit; the mutants of this fix are its evidence.',
    '- **S1-R273-F2 (fixed).** The sentence of the earlier section that said the 19/20-call edges go through the real annotation path is replaced by "The named edge tests exercise raw parsing and sex inference directly. Separate tests exercise the real annotation path for the end-to-end male-like and never-hemizygous examples.", and its exact-text pin moves with it; that sentence and the D1 summary of the same section are the only edits to the earlier section. RC-2.3 and the D1 summary state the positive-Y rule with both conflict conditions first, then the male fallback, then the unchanged no-Y sentence, then the shared 5% threshold sentence. The meaning is unchanged.',
    '- **Pin moves (fix r274).** In tests/test_contracts.py, `R270.rc2_sex_inference_amendment_text` replaces the phrase "any one of them is heterozygous" by "at least one is heterozygous" (the reordered passage says it that way) and pins the reordered RC-2.3 passage whole. In tests/test_docs_release.py, the pins of the earlier section move with their text and `R270.loop_spec_sex_inference_record` also pins the corrected sentence and the D1 summary order.',
    '- **Exact-tail and section-order pins (fix r274).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, and the section-order assertions move one place, because this record follows them: the r270 record becomes second to last and every earlier record one place further from the end. `R274.loop_spec_fix_record` gates this record.',
)

# r276: the v0.5.1 S2 follow-ups record (D5 of issue 27; the later S2 tickets append their subsections to it)
LOOP_SPEC_R276_HEADING = '## v0.5.1 run: S2 follow-ups (decisions log)'
LOOP_SPEC_R276_LINES = (
    '### D5 (issue 27, build r276)',
    '',
    '- **Scope (build r276).** S2 BUILD r276, definition of done D5 of the brief (issue 27), the first of the chores of issues 24 to 28. One function, `superset_table` in stage2/haplotype.py, and two of its messages. No data file, schema file, rendered byte, other message or accepted-limits row changes.',
    '- **Old behavior.** The refusal for a superset key that is not a source star name outside T7 printed the key with its representation (any value, including a non-string key), and the refusal for a bad T7 base printed the key and the base. A malformed table therefore echoed its own content into the error text.',
    '- **New messages.** Both name the gene and the field and print no part of the key or the base. The key refusal says that a superset allele key is not a source star name outside T7; the base refusal says that a value of the superset alleles map is not a star-named T7 allele. The same inputs are refused with the same exception type (`ValueError`); the not-a-map message, the single-marker message and the returned map (a copy of a valid map, an empty map for none) are unchanged.',
    '- **Test (build r276).** `R276.superset_table_refusals_name_the_field_not_the_key` in tests/test_contracts.py calls `superset_table` on an invented table with bad keys (a marker string, the marker alone, an empty string, a non-string key, a T7 allele, `*1`) and bad bases (a marker string, a star name outside T7, an empty string, a non-string value, a list, `*1`, a T7 allele named by a marker label), and asserts that the error names the gene and the field and holds neither the marker, the key, the base nor their representations. It also pins the valid map, the missing and empty maps, and the two unchanged refusals. It failed on the old messages, which printed the key, and passes on the new ones.',
    '- **Search (build r276).** No test, document or tool quotes either old message. The tests that feed `call_gene` a bad superset map catch `ValueError` without reading its text, so no pin outside the files named here moves.',
    '- **Pin moves (build r276).** In tests/test_docs_release.py only: the exact-tail assertion of the loop-spec pin gains this section; each section-order assertion of an earlier record moves one place from the end and its heading list ends with this section; the last-section assertion of the r274 record becomes second to last, because this record follows it. `R276.loop_spec_followups_record` gates this record. The later S2 records are appended to this section.',
    '- **Register (build r276).** No accepted-limits row is added.',
    '',
    '### D4 (issue 26, build r277)',
    '',
    '- **Scope (build r277).** S2 BUILD r277, definition of done D4 of the brief (issue 26), the second of the chores of issues 24 to 28. One function, `new_type_claim` in tools/prompts.py, and one branch of it. No data file, schema file, rendered byte, other function or accepted-limits row changes.',
    '- **Old behavior.** The detected block of `new_type_claim` held a sub-branch for a `pgx_gene` finding with no `zygosity` in its call: it dropped the `call.zygosity` citation and cited `pgx.alleles_detected` instead (the provisional citation of the S2 BUILD #7 record). The branch could not be entered.',
    '- **Proof (build r277).** By the earlier returns: `require_pgx` runs first for every `pgx_gene` finding, so a finding without its full `pgx` object is refused; a detected `pgx_gene` finding then returns at the PGF-02u text, at the PGF-02m claim (no confirmed allele) or at `pgx_gene_claim` (a confirmed allele), all before the generic detected block. By measurement: in a scratch copy the branch recorded its entry and raised, and the suites that render claims (pipeline, contracts, release panel, release documents, command line, guard, suggest-targets and the others that import the renderer) and the schema pass of the pipeline and contract suites gave the same results as before; the branch was never entered.',
    '- **Removal.** The sub-branch and its comment are removed. The detected block returns its core text and `_detected_citations(f)` as before. Nothing else in the function or the file changes.',
    '- **Byte identity.** A scratch script renders `new_type_claim` for 2133 findings and sexes (the 511 staged gene states and every other `pgx_gene` and `discussion_prompt` finding of the staged, fast-track, invented-gene and frame fixtures, each with no, male and female inferred sex) and compares the claim dicts (text and citations), or the refusal, as canonical JSON. The digest is identical before and after the removal. A deliberate change of one reachable claim text changes the digest and fails existing pins of the contract and pipeline suites, so the comparison can fail.',
    '- **Pins (build r277).** No test pinned the branch: no assertion reads its text or reaches it, so no pin is removed or reduced. The 511-state pins, the release-layer pins and the golden hashes pass unchanged.',
    '- **Pin moves (build r277).** In tests/test_docs_release.py only: the exact-tail assertion of the loop-spec pin gains this subsection, because it is part of the section record of r276 and the lines of that record grow; no section-order assertion moves, because the subsection has level three under the existing section. The message of the `R270.loop_spec_sex_inference_record` assertion now says third-to-last instead of last (text only, the assertion is unchanged). `R277.loop_spec_d4_record` gates this record.',
    '- **Register (build r277).** No accepted-limits row is added.',
    '',
    '### D2 (issue 24, build r278)',
    '',
    '- **Scope (build r278).** S2 BUILD r278, definition of done D2 of the brief (issue 24), the third of the chores of issues 24 to 28. The Testing section of README.md and the pins that gate it. No code, test logic, workflow, data file, schema file or accepted-limits row changes.',
    '- **Old statement.** The README said that `tests/test_result_block.py` "runs separately, as does `tests/test_suggest_targets.py`". The second half was wrong: the pipeline suite imports and calls the candidate-finder suite.',
    '- **Evidence (build r278).** Read from the repository at the base commit, one classification per file: (a) called by `tests/test_pipeline.py` (imported and run with `run(check)`), (b) run by its own CI step, (c) run only by hand or by the verification entry point of the build loop. `tests/test_pipeline.py` itself is (b): the CI job `test` runs it on two Python versions. `tests/test_guard.py`, `tests/test_evidence.py`, `tests/test_category.py`, `tests/test_cli.py`, `tests/test_suggest_targets.py`, `tests/test_contracts.py`, `tests/test_interpretation.py`, `tests/test_release_panel.py`, `tests/test_report_readability.py`, `tests/test_docs_release.py` and `tests/test_tmp_hygiene.py` are all (a); `tests/test_suggest_targets.py` and `tests/test_contracts.py` carry a pipeline check that fails if the wiring is removed, and every one of the eleven also runs standalone. `tests/test_result_block.py` is (c): the pipeline does not import it, no workflow step or hook names it, and the only other mention is the layout list of AGENTS.md. `scripts/guard.py --full` is (b), the CI job `privacy-guard`, and also run by hand; the pipeline tests the guard but does not run it over the repository. The workflow runs the pipeline suite, the guard, a secret scan and a workflow lint, and no other test file.',
    '- **New statement.** The README names `tests/test_suggest_targets.py` and `tests/test_contracts.py` as also called by the pipeline suite (the contract-suite sentence itself is unchanged), says the temporary-directory suite is also called by it, and says `tests/test_result_block.py` is the one test file the pipeline does not call, run by hand with `python -B tests/test_result_block.py`, and that CI runs the pipeline suite and the privacy guard, so CI does not run it. No other document makes the wrong statement (searched by file name and by the words "runs separately" across the repository).',
    '- **Pins (build r278).** `R4B.readme_testing_section_complete` (every test file named, the schema extra, the standalone examples) does not quote the old sentence and passes unchanged, and so does `V050S1.r186_rulings_recorded`, whose pin of the README contract-suite sentence stays true because that sentence is kept word for word. `R278.readme_testing_entry_points` pins the new text exactly and checks it against the repository: the pipeline suite imports and calls each file the README says it calls, does not import `tests/test_result_block.py`, and the workflow carries the pipeline and guard commands and no mention of the result-block suite.',
    '- **Pin moves (build r278).** In tests/test_docs_release.py only: the exact-tail assertion of the loop-spec pin gains this subsection, because it is part of the section record of r276 and the lines of that record grow; no section-order assertion moves, because the subsection has level three under the existing section. `R278.loop_spec_d2_record` gates this record. No existing pin moves, loosens or is deleted: the README sentence the older pins quote is kept.',
    '- **Register (build r278).** No accepted-limits row is added.',
    '',
    '### D6 (issue 28, build r279)',
    '',
    '- **Scope (build r279).** S2 BUILD r279, definition of done D6 of the brief (issue 28), the fourth of the chores of issues 24 to 28, one fix round at most. The TMP11 check of tests/test_tmp_hygiene.py (`test_guard_standalone`) and nothing else in a script, schema, data file or document of the project. The bound `PEAK_LIVE_BYTES` (54,000,000 bytes) and its pin `TMP11.peak_bound_moved_to_54_mb_by_owner_answer_q3_s4_release_verification` are unchanged: the bound is an owner decision (TMP11).',
    "- **Diagnosis: what is counted (build r279).** `scripts/tmp_audit.py run --sample-peak` starts a thread that, every half second, sums the size of every file under the measured parent (`_total_bytes`: lstat sizes, no symbolic link followed) and keeps the largest sum; the first sample is taken at once and no sample is taken after the child ends. It counts everything under the parent, not only what the child made. The TMP11 parent is a fresh empty directory made for that check, and the child's temp directory is that parent, so an unrelated entry in the surrounding system temp directory is outside the measure.",
    '- **Diagnosis: numbers (build r279).** Method: a saved script runs the TMP11 child under the audit in a scratch copy of the base tree, with an absolute scratch temp directory, in the foreground, with every `GIT_*` variable of the host unset. Five runs with nothing else beside the parent: 48,927,383, 49,505,956, 49,505,957, 39,456,823 and 50,672,225 bytes (spread 11,215,402). Five runs with a deliberate neighbor beside the parent (one 40 MB file and 3000 small files, not owned by the child): 46,321,083, 49,505,957, 45,206,507, 50,292,222 and 49,768,102 bytes (spread 5,085,715). The two ranges overlap: a neighbor beside the parent changes nothing. Three runs with the same neighbor inside the parent before the run: 89,508,957, 89,836,617 and 89,509,042 bytes, about 40 MB more, as the audit counts everything under its parent.',
    '- **Cause (build r279).** The numbers support the sampler and not the neighbors. The largest live set of the guard suite is short (fixtures are built and released in turn), the sample falls every half second, and a sample that lands before the largest set reads less: the stable readings of 49.5 MB and 50.7 MB are samples near the true peak, and 39.5 to 46 MB are samples that missed it. The spread of 35 to 49 MB seen earlier on one tree is that timing, plus the growth of the tracked tree that the suite copies.',
    "- **Outcome A, isolate (build r279).** One change, in tests/test_tmp_hygiene.py only; scripts/tmp_audit.py, scripts/runtmp.py and every other script are untouched. `LIVE_TRACKER_SRC` is prepended to the child program `GUARD_CHILD_SRC`. It reads the live bytes of the measured parent (the same lstat rule as the audit) before every outermost call of `os.remove`, `os.unlink` and `shutil.rmtree`, and once at the end of the child, and keeps the largest reading. Bytes only leave the parent through a removal, so the largest reading is the peak of the live set and does not depend on a timer; `shutil.rmtree` and the owned run root remove files through `os.unlink`. The child reports it as `live_peak_bytes` in its `STATS` line. The audit's sampled peak and its existing checks stay as they were.",
    "- **After the change (build r279).** At the commit of the change, three runs with nothing beside the parent read 50,736,692 bytes every time (spread 0) while the sampled peaks of the same runs were 49,568,793, 49,568,708 and 49,568,893 bytes. Three runs with the neighbor beside the parent (one 40 MB file and 3000 small files) read 50,736,692 bytes every time (spread 0) as well, so the figure is the same with and without a neighbor; the sampled peaks of those runs were 50,736,692, 49,568,893 and 50,736,692 bytes. The exact peak is about 3.3 million bytes under the bound of 54,000,000 bytes. Lowering the bound is the owner's decision: the exact peak is stable, so a bound closer to it would no longer fail on noise, and this is a recommendation only.",
    '- **Tests (build r279).** Red first, as its own tests-only commit: `TMP11.live_peak_reported_by_the_child` and `TMP11.live_peak_bytes_bounded` in `test_guard_standalone` failed on the base child, which reports no live peak (186 existing checks passed, 2 failed). Then the change, and a focused check group `test_live_peak_tracker` that runs a small child under the audit: `TMP11.live_peak_exact[remove]`, `[unlink]`, `[rmtree]` and `[exit]` (three files of 10 MB are live, so the peak is exactly 30,000,000 bytes whichever call removes them and when none does), `TMP11.live_peak_never_below_the_sampled_peak[...]` for each, `TMP11.live_peak_ignores_a_neighbor_beside_the_parent` (a 20 MB neighbor beside the parent leaves the figure unchanged) and `TMP11.live_peak_counts_what_is_inside_the_parent` (an entry of 7 MB inside the parent adds exactly 7,000,000 bytes).',
    '- **Mutants (build r279).** The isolation reverted (the child reports 0), the measure counting a neighbor again (the directory above the parent), the `os.remove` hook dropped, the `os.unlink` hook dropped, the final reading dropped and the new test made vacuous (10-byte files) are killed. Two are equivalent by argument: the `shutil.rmtree` hook (rmtree unlinks through the hooked `os.unlink`) and the depth guard (it saves reading the tree for every inner unlink; the maximum is the same).',
    '- **Limits (build r279).** The figure is the largest live set read at a removal or at the end. A file made smaller in place, or a tree moved out of the parent by rename, is not read; the guard suite does neither. A child process that writes into the parent (the guard suite starts git) is counted at the next reading because its bytes stay until removed.',
    '- **Pin moves (build r279).** In tests/test_docs_release.py only: the exact-tail assertion of the loop-spec pin gains this subsection, because it is part of the section record of r276 and the lines of that record grow; no section-order assertion moves, because the subsection has level three under the existing section. `R279.loop_spec_d6_record` gates this record. No existing pin moves, loosens or is deleted. The TMP11 bound pin is unchanged.',
    '- **Register (build r279).** The bound is unchanged (owner decision TMP11). No accepted-limits row is added.',
    '- **Fix r291 (S2-X-1).** Confirmation review r290 found that the words "exact" and "does not vary" in this subsection and in the earlier text of docs/test-temp-cleanup.md overstate what the tracker measures. Decision: they mean "the largest total read before the hooked removals and at the end", a sampled lower bound of the live peak. It can miss bytes that leave the parent between two readings: a rename or replacement out of the parent, truncation or a rewrite to a smaller size, and a file-system change made by a subprocess. The probes of the review under-reported by 90 to 200 bytes in synthetic children; no undercount was shown in the real guard child, whose Git subprocesses and one in-parent rename do not hide bytes that it removes through the hooked calls. The audit\'s timed sample is a lower bound as well, and both figures are bounded by the same limit. Only wording changed: the paragraph of docs/test-temp-cleanup.md and the comments of tests/test_tmp_hygiene.py (no code line, string constant or check name; the names that say "exact", such as `TMP11.live_peak_exact[...]`, stay and mean the synthetic children of that check, whose size is known). The earlier text of this record is not rewritten. The bound is unchanged (owner decision TMP11). Check: `R291.tmp11_peak_is_a_sampled_lower_bound`, red first as its own tests-only commit. Pin moves: the exact-tail assertion of the loop-spec pin (`LOOP_SPEC_R276_LINES` in tests/test_docs_release.py) gains this bullet, because it is part of the section record of r276; no section-order assertion moves, because the bullet sits in the existing D6 subsection, and no other existing assertion moves. No accepted-limits row is added.',
    '',
    '### D3 (issue 25, build r281)',
    '',
    '- **Scope (build r281).** S2 BUILD r281, definition of done D3 of the brief (issue 25), the last of the chores of issues 24 to 28. The spelling of literal non-ASCII characters in five test files, and a gate against new ones. No production code, data file, schema file, workflow, script or other document is touched, and no test value, count or assertion changes.',
    '- **Old state (build r281).** At the base, 45 lines of the test sources held a literal non-ASCII character (80 characters in all): tests/test_contracts.py 25 lines (1224 to 1286, 3179, 3330, 5336, 5337, 7421, 10227 to 10259, 10368 to 10382), tests/test_docs_release.py 14 lines (118 to 126, 563, 2681 to 2831, 4018, 4019, 4165, 4166), tests/test_guard.py 3 lines (498, 939, 1663), tests/test_result_block.py 2 lines (741, 746) and tests/test_release_panel.py 1 line (10327). The other eight test files were ASCII. Most are deliberate inputs (confusable letters of other scripts, full-width forms, a line separator, a zero-width space, a combining accent, a non-ASCII digit); some are dashes inside quoted document text. A confusable letter in a source file looks like its ASCII twin, which is the reason to spell it.',
    '- **Conversion rules (build r281).** Every one of the 50 tokens was a plain string literal: none was in a comment, a docstring, a raw string, a bytes literal, an f-string or a name. Each non-ASCII character became a four-digit lower-case `\\u` escape in place, so the string value is the same; the Latin-1 range characters that were written literally (an accented letter, a superscript two) are converted as well. No comment is reworded and no docstring changes. A scratch script works on tokens and refuses any token that is not a plain string literal.',
    '- **Identity proof (build r281).** For every `tests/*.py` (13 files) the dump of `ast.parse(source)` at the base is compared with the dump at the tip; the default dump holds no line number, so it covers every string and bytes value, every name and every statement, and a comment or the spelling of a literal is invisible to it. Result: all 13 equal. Eight files are untouched; four converted files are equal to the base as they stand; for tests/test_docs_release.py, which also gains the gate and this record, the comparison strips exactly the added names and tuple elements from the tip, and the dump is equal (and the dump of the conversion commit is equal to the dump of the gate commit before it). The script and its per-file hashes are in the report of the build.',
    '- **Gate (build r281).** `R281.tests_are_ascii` in tests/test_docs_release.py reads the bytes of every `*.py` under tests/ found by a directory walk (not `git ls-files`: a new file is covered before it is staged, and the walk needs no git), requires the walk to find the thirteen known files by name, and fails with the file, the line and the code point in the form U+XXXX for every non-ASCII character; the character itself is never printed, and a byte that is not UTF-8 is reported as `invalid-utf8 0xNN`. `R281.tests_ascii_scan_semantics` tests the scan on synthetic bytes: the first byte, the last byte, a long ASCII prefix, a character above the BMP, the first non-ASCII code point, a Latin-1 code point, a byte order mark, a line separator (only LF breaks a line), invalid UTF-8, exact exceptions only, a refusal for a bad file in each position of a tree, and the whole real check (walk, floor, read from disk, scan) on temporary trees on disk: a bad character after a long ASCII prefix in each known file name in turn, a bad file below a subdirectory and a missing known file. Red first, as its own tests-only commit: `R281.tests_are_ascii` failed on the base with the 45 lines listed (80 characters).',
    '- **Allowed exception (build r281).** None. `TESTS_ASCII_EXCEPTIONS` is an empty mapping of exact (file, line, code point) triples to a stated reason; a check pins it empty, and a triple never exempts another line, another code point or another file. Conversion was possible everywhere.',
    '- **Mutants (build r281).** For the gate only: the walk finding no file, the check skipping a file, the comparison allowing a non-ASCII byte (inverted, and the limit raised to 0xFF), the scan reading part of each file, the exception matcher widened to a whole file, the exception mapping widened and the refusal not raised are each killed by the checks above (see the report for the rows and the rerun commands).',
    '- **Pin moves (build r281).** In tests/test_docs_release.py only: the exact-tail assertion of the loop-spec pin gains this subsection, because it is part of the section record of r276 and the lines of that record grow; no section-order assertion moves, because the subsection has level three under the existing section. `R281.loop_spec_d3_record` gates this record. The seventeen string literals of that file that held a non-ASCII character are respelled with equal values; no existing pin or assertion moves, loosens or is deleted.',
    '- **Register (build r281).** No accepted-limits row is added.',
    '- **Fix r286 (S2-D3-1).** Code review r285 found that the D3 gate missed a source behind a symlinked directory: `_tests_py_files` walks tests/ without following links and did not refuse them, so a non-ASCII `.py` file below a directory link was never read and the tree was accepted. Decision: every symlinked directory under tests/, at any depth (also one named `__pycache__`, and one that loops back), is refused with an ASCII message that names its path; the walk does not follow links, because tests/ has no reason to hold one and a refusal needs no loop or escape rules. A symlinked `*.py` file is still read and scanned. Same-class probes: a symlinked file (scanned, not a hole), a broken link named `*.py` (the read fails loudly, so it is not accepted) and a broken directory link (no source is reachable); a directory that cannot be listed is skipped by the walk and is left as an adjacent finding, not fixed here. Check: red first as its own tests-only commit, then the fix; `R281.tests_ascii_scan_semantics` drives the real check on temporary trees for each case (a non-ASCII source behind a link, a link that holds only ASCII, a link below a subdirectory, a loop, a link named `__pycache__`, a link with a non-ASCII name, a symlinked file that is still read, and a clean tree with a directory outside tests/). Pin moves: the exact-tail assertion of the loop-spec pin (`LOOP_SPEC_R276_LINES` in tests/test_docs_release.py) gains this bullet, because it is part of the section record of r276; no section-order assertion moves, because the bullet sits in the existing D3 subsection. No accepted-limits row is added.',
)

# r259: the S4 FIX r259 record (F-04 to F-09 and L-1 of the S4 part 2 reviews)
LOOP_SPEC_R259_HEADING = '## v0.5.0 run: S4 FIX r259 (decisions log)'
LOOP_SPEC_R259_LINES = (
    '- **Scope (fix r259).** S4 FIX r259, the first part of fix round 1 for S4 part 2 (the areas of BUILD #13): the code review findings F-04 to F-09 and the test gap L-1. The nine curated findings, the merged panel, the three data files, the schema files and the versions do not change, and no contract clause is amended. F-01 to F-03 and F-10 belong to the second part of the round.',
    '- **Owner answers (2026-12-09).** "I am willing to accept them" (the recommendation for each of F-04 to F-09) and "Accept recommendations" (L-1): each is fixed as recommended. Each finding has its own tests-only red commit before its fix; L-1 is tests only.',
    '- **L-1 (DP-26, tests only).** `R259.l1_online_route_withholds_real_allele_values` gives a kept existing-type finding invented non-null alleles on both mixed documents: on the full online route, run and printed, neither value is in the first request or the repair turn, and with `--send-alleles` the same document carries both, so the assertion can fail. The mutant that disables the allele redaction branch survived the suite before this test and is killed by it.',
    '- **F-04 allow-list (DP-25, DP-26).** `model_view` (tools/prompt.py) drops every raw-file header value through `header_free`. The provenance block keeps only `MODEL_PROVENANCE_FIELDS`, in document order: `input_hash` (a hash, still withheld online by `omit_input_hash`), `array_version` (the array the calls come from), `genome_build`, `input_build` and `build_basis` (the coordinates the findings refer to), `strand` (the orientation of every allele), `inferred_sex` (the copy wording on chromosome X), `manifest_row_count` (a count), `generated_at` (a timestamp), `pipeline_version` (a code constant) and `annotation_snapshots` (the curated panel sources the evidence rests on). `converter_version`, a free-text header comment, and any unlisted field are dropped. The array version is a header comment as well: it is sent only when it is a vendor version label (`V` and dotted numbers), else "unknown", and `coverage.source` keeps only the two forms the annotator writes, else `raw file manifest`. The local findings document is unchanged. `R259.f04_raw_header_values_reach_no_request_on_any_route` puts a path-like and a user-name-like value on either header line and runs every route of the routing table; 24 routes leaked before the fix.',
    '- **F-05 (ADJ-A).** stage3/run.py builds the template report before any printed payload, so a refused finding ends the printed full payload, local and online, with exit 1, one message naming the finding once, nothing printed and nothing written, as on the skeleton print. A document without a refused finding prints as before.',
    '- **F-06 (PGX-21).** `GENE_CAVEATS` in tools/caveats.py is the one map from each gene-specific caveat to its gene (`g6pd_scope` G6PD, `dpyd_coverage` DPYD, `tpmt_coverage` TPMT). The validator accepts such a caveat in a section only when the section cites a gene result of that gene; otherwise an R6 error names the caveat and the gene. The annotator keeps its own attachment, because stage2 is outside this fix; `R259.f06_gene_caveat_only_beside_a_cited_result_of_its_gene` reads the map from the PGX-21 text and checks that the seam and the annotator agree with it.',
    '- **F-07 rule (DP-16, DP-24, PGX-20).** `closed_frame_problem` takes the claim citations and requires every field path that the frame builder (`new_type_claim`, through the shared `closed_frame`) cites for the finding; a claim with fewer is an R12 error naming the missing paths, in template, model-made and unlabeled reports. Extra citations keep the earlier rule: another resolving field of the same finding is accepted, and a citation of another finding stays refused.',
    '- **F-08 rule (DP-23).** `notice_violations` reads every non-blank line after the `## Limitations` heading up to the next heading of level one or two; a deeper heading is a line of the block. The last of those lines must be the rendered notice line, and the notice occurs once in the report.',
    '- **F-09 rule (DP-21 step 3).** A cited identifier is removed only as a whole token: neither side touches a letter, a digit or a hyphen, and the left side no asterisk, for every kind. DP-21 says "complete occurrences" without naming the boundary characters, so the independent oracle of tests/test_contracts.py is unchanged; `R254.b_production_r12_equals_the_oracle_on_the_wording_corpus` still finds production equal to it on the whole corpus. Amending DP-21 to name the boundary is left to the owner.',
    '- **Pin moves (fix r259).** `S2R7F.b2_full_payload_of_existing_documents_as_at_base` reproduces its base hashes with the header step as the identity and pins the payload as sent in `S2R7F_R259_PAYLOADS`; `DP.full_payload_has_no_new_type_finding` compares the payload with the document without the new-type findings and without the header values. No other existing assertion moves apart from the loop-spec pins below. No accepted-limits row is added by this record.',
    '- **Exact-tail and section-order pins (fix r259).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, and the section-order assertions move one place, because this record follows them: the r256 record becomes the second-to-last section, the r255 record the third-to-last, the r254 record the fourth-to-last, the r252 record the fifth-to-last, the r251 record the sixth-to-last, the r247 record the seventh-to-last, the r246 record the eighth-to-last and the r245 record the ninth-to-last.',
)

# r255: the S4 BUILD #14 record (the merge and the rebuild, the carrier bound, the retired exemption, the pin moves)
LOOP_SPEC_R255_HEADING = '## v0.5.0 run: S4 BUILD #14 (decisions log)'
LOOP_SPEC_R255_LINES = (
    '- **Scope (build r255).** S4 BUILD #14: the merge of the two staged data files into the shipped targets and evidence files and the rebuild of the shipped panel, the carrier bound, the retired staged exemption, the pins and counts that move with the merge, the `superset_alleles` build gate, the clean exit of `stage3/run.py main` for a finding the template refuses (ADJ-A), two clarifying sentences (ADJ-C and DP-16) and the count documents. Characterization first: `R255.nine_findings_and_report_claims_are_pinned` holds the golden hashes of the nine curated findings and of their nine template claims for five synthetic raw files, computed from the shipped nine entries before the merge; it passes unmodified after it.',
    '- **Owner answers D-1 and D-6 (2026-12-08, "accept all").** D-1: the carrier group has its own bound of 8 (`CARRIER_BOUND` in tests/test_release_panel.py) and the trait bound stays 7 (`GOAL_BOUND`); a deliberate, on-the-record gate change, a bound and not a limit, so no accepted-limits row is added. D-6: `data/targets.release-pgx.json` and `data/targets.release-fast-track.json` stay byte-identical as the provenance record of the merge (`R255.the_staged_files_stay_byte_identical` pins their digests), and the tests build the nine-entry base by dropping the rsIDs of the two staged files from the shipped data. D-8 stands: after the merge every ordinary file shows nine "not measured" new-type lines by design.',
    '- **Merge order and rebuild command.** `merge_staged_pgx`, then `merge_staged_fast_track` (tools/build_panel.py), applied to the nine-entry base, then the build command of docs/panel-curation.md with the same flags, the same `--retrieved-at` time and source labels, the cache of the nine entries and the build inputs of each staged file. A reviewer reproduces the three data files with `python3.12 -B tests/test_release_panel.py`: `R255.the_three_files_reproduce_from_the_merge_and_the_rebuild` redoes both merges and the offline rebuild from the nine-entry base and compares the three files byte for byte, and the panel has the pinned canonical digest `S3B10_FT_DIGEST`. The rebuilt shipped panel is the combined build of the staged tests: no field differs, so no provenance field differs by design; it differs from the earlier nine-entry panel by the fifteen entries, the `pgx_genes` map and the CPIC source row. No data file was edited by hand.',
    '- **What the three data files now hold.** 24 entries in merge order: the nine curated entries, the twelve pharmacogenomics markers of seven genes, the two discussion prompts (rs10455872, rs28929474) and the carrier CFTR rs113993960. The evidence file holds the eight carrier evidence entries and the `pgx` tables block; the panel holds the `pgx_genes` map and the CPIC source. `panel_version` and every version literal stay 0.4.0 until the release-verification ticket.',
    '- **Retired exemption.** `staged_exempt_rsids` and `_staged_fast_track_variants` are removed, and `check_1bb_included_count_within_goal`, `check_row_bijections` and `shipped_t1_rows` take no staged or exempt parameter, so the count gate, the bijection gate and the three S2 gates (`RC.rc4_five_row_changes_on_the_shipped_t4`, `RC.s2_table_pins_per_rule`, `RC.s2_t3_outcomes_pinned`) count and compare CFTR. `shipped_t1_rows` keeps the health and trait categories; the pgx and prompt rows have their own gates and are compared by the bijection against the shipped entries. `R255.a_merged_entry_is_counted_and_compared` and `R255.s2_gates_read_the_merged_rows_through_shipped_t1_rows` show that a merged entry is counted and compared. The six `R241` exemption gates are retired; `R241.cftr_is_exempt_from_the_shipped_row_gates_and_nothing_else_is` becomes `R241.cftr_is_counted_by_the_shipped_row_gates`.',
    '- **Pin moves (build r255).** In tests/test_release_panel.py: `TARGETS_ALLOWED_KEYS` (the `prompt` object), the top-level keys of `check_evidence_file` (`pgx`), `REVIEWED_PANEL_SHA256` and `S3B10_SHIPPED_SHA256` (the merged files), `R67_PANEL_SOURCES` (the CPIC source), `V030S2.first_eight_entries_unchanged` (the seven curated evidence entries and the ninth entry), `S3B9D1.shipped_release_reads_no_pgx` (now `S3B9D1.shipped_release_holds_the_merged_pgx`), `S3B10A.shipped_files_unchanged_and_the_build_reads_no_fast_track` (two prompt entries), the CFTR T1 text pin (a detected copy carries `rare_ppv`, owner answer R2), the invented TPMT table of `_s3b9_world` (an explicit empty superset map), and the gates that read nine entries (`R2D`, `R211`, `R2E.e2e_no_real_data_markers`, `R67.panel_fields_match_n1_oracle`, `V030S3.*`, `V030S3F`, `V030S3G`, the two combined-build gates) read the nine-entry base. In tests/test_contracts.py: `S2_T1_INCLUDED` (ten), `S2_T3_HEALTH_ROWS` (eight), the included count of `RC.rc4_five_row_changes_on_the_shipped_t4` (ten), the CFTR row of `RC.interaction_matrix_rows` (included and shipped), the nine-entry characterization gates (`CHAR9`, `S2R7`, `RC.s2_raw_sex_outputs_byte_identical`) read the nine-entry base, and the wiring check of the exemption becomes `R255.s2_gates_read_the_merged_rows_through_shipped_t1_rows`. In tests/test_report_readability.py: `_release_doc` reads the nine-entry base. In tests/test_docs_release.py: `AGENTS_STATE_HEADING`, `AGENTS_STATE_PARAGRAPH`, `README_STATUS`, the AGENTS roadmap item 2, the README limitation key, the release-section phrase, `COUNT_WORD` (a compound count word), `_panel_counts` and `_expected_count_phrases` (the prompt and pharmacogenomics counts), and the README and getting-started report excerpts, which are lines of a real report. In docs/panel-curation.md: the T1 rows of the fourteen merged entries, the CFTR rarity text, the multi-allelic note on the twelve merged rows that need it, and the panel digest.',
    '- **Superset gate (sheet 3(e)).** `check_pgx_tables` requires `superset_alleles` for a haplotype gene (an explicit `{}` is allowed); `call_gene` keeps its default for direct callers. The seven staged tables already carry the key, so no finding changes.',
    '- **ADJ-A (clean exit).** `stage3/run.py` raises `ReportRefused` (a ValueError subclass) when the template or a frame builder refuses a finding; `main` prints one error line that names the finding id, writes nothing and returns 1, in every mode that renders a template (the template-only run, the skeleton run and its payload print, and the full run with only code-owned findings).',
    '- **Clarifying notes (no behavior change).** ADJ-C: PGX-20 states the RC-2 sex rule that production applies to AS-1 to AS-3 on chromosome X (amended: r255-ADJC). DP-16 names where `coverage_sentence` now lives (amended: r255-DP16).',
    '- **ADJ-B and the harness gap (accepted).** The medicines of a gene claim derive from the registries (`PGX_ACTIONABLE`, `CPIC_PAIRS`), not from the pairs of the panel; they are equal for every staged gene. The benchmark harness can request narration for a mixed document it cannot validate. Both are recorded here and are not behavior changes; no accepted-limits row is added by this record.',
    '- **Exact-tail and section-order pins (build r255).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, and the section-order assertions move one place, because this record follows them: the r254 record becomes the second-to-last section, the r252 record the third-to-last, the r251 record the fourth-to-last, the r247 record the fifth-to-last, the r246 record the sixth-to-last and the r245 record the seventh-to-last.',
)

# r254: the S4 BUILD #13 record (production R12, closed-frame equality, the notice rule, the DP-33 payload filter)
LOOP_SPEC_R254_HEADING = '## v0.5.0 run: S4 BUILD #13 (decisions log)'
LOOP_SPEC_R254_LINES = (
    '- **Scope (build r254).** S4 BUILD #13: production R12 (DP-21) in tools/validate_report.py for the two new result types only, closed-frame equality (DP-16 step 1), the DP-22 and DP-23 section rules on every report, and the DP-33 narration payload filter on every route (owner decision S4 D-3). Each item has a tests-only red commit and then the change; the nine findings, the nine-entry report bytes, the shipped data and the staged files are unchanged.',
    '- **Production R12 (DP-21).** `DP_FORBIDDEN_PATTERNS` and `R12_EXACT_EXEMPT` are data constants equal to the pinned blocks, and a test rebuilds the pattern block from the constant and checks its pinned hash. `r12_hits` runs step 0 (NFKC and whitespace collapse), step 2 (the exemption on the normalized text: a caveat or notice only as a whole text registered for its result type and kind, inside a claim only a whole registered phenotype-term sentence), step 3 (the grammar-valid identifiers of the cited findings removed, longest first), step 3a (`R12-NON-ASCII`) and step 4 (the scan). `check` scans every claim and caveat of `s_discussion_prompts` and `s_pgx` in every report and never a section of an existing result type (WR-1). Production gives the hits of the independent oracle of tests/test_contracts.py on an invented corpus of more than fifty sentences and on the r185 corpus, for both result types and each kind.',
    "- **Closed-frame equality (DP-16 step 1).** The frame builders move unchanged from stage3/run.py to tools/prompts.py, which stage3/run.py imports name by name, so every rendered byte is the same and the validator calls the same `new_type_claim` without an import cycle and without a new module. A claim of a new-type section cites exactly one finding of that section's type and equals its frame; a claim elsewhere that cites a new-type finding is refused, the Summary's counting claims excepted. A free sentence, a reordered frame, an added clause, an unregistered or wrong medicine, a wrong topic, a swapped copy count and a case or spacing change are refused, which closes the recorded risk R-1. The medicine-sentence rule of fix r252 and the exact PGF-02u check stay; for a claim of `s_pgx` both are now redundant with the frame rule and are kept.",
    '- **Section rules (DP-22, DP-23) and model-made reports.** `prompt_scope` stays required in every new-type section. `notice_violations` checks the rendered report: with a new-type finding the Limitations block ends with `prompt_notice`, once; without one the notice is absent. stage3/run.py runs it after rendering and writes nothing when it fails. R12, the frame rule and the section rules apply to model-made and unlabeled reports exactly as to template reports.',
    "- **Payload filter (DP-25, DP-33, PGX-23).** `narration_view` in tools/prompt.py is a deep copy without the `discussion_prompt` and `pgx_gene` findings and without a contradiction that cites one; nothing else is removed, and the online route still withholds alleles and the file hash. Full narration, local and online, and the printed payload use it, and the interim refusals (the exit 2 of full mode and the refusal of `build_messages`) are gone. After full narration the template's code-owned sections are restored verbatim, a model claim or section that cites a new-type finding gives way to the template text, a repair turn names no new-type finding, and with nothing left to narrate no model client is called and the full template report is written. The skeleton route was already filtered by construction.",
    '- **Pin moves (build r254).** In tests/test_contracts.py: `S3B8.phenotype_validator_matches_whole_registered_phrases` expects the closed-frame error for a bare phenotype sentence (its R2 point is unchanged); `R246.pgf01_term_printed_complete_haplotype` validates under the registry the claim was rendered with; `S2R7F.f6_pgx_never_reaches_a_model`, `S2R7F.b1_build_messages_refuses_new_types`, `S3B8.pgf_02u_claim_validator_and_narrator_exclusion` and `R246.no_gene_caveat_reaches_a_model_payload` assert the filtered payload instead of the refusal. The five tests named by DP-25 are in tests/test_interpretation.py, with two more: no model call when nothing is left, and a contradiction that cites a new-type finding. No contract clause is amended, and no accepted-limits row is added.',
    '- **Exact-tail and section-order pins (build r254).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, and the section-order assertions of the earlier v0.5.0 records move one place: the r252 record becomes the second-to-last section, the r251 record the third-to-last section, the r247 record the fourth-to-last section, the r246 record the fifth-to-last section and the r245 record the sixth-to-last section.',
)

LOOP_SPEC_S2F_HEADING = '## v0.5.0 run: S2 foundation'
LOOP_SPEC_S2F_LINES = (
    '- **S2 foundation (build r198, 2026-11-30).** Landed: the DP-8 refusal (an unknown `result_type` raises in the template and is an R7 error in the validator, and a release finding cited only by the Summary is an R7 error); findings schema 1.3.0 for `discussion_prompt` and `pgx_gene`, with the two-way DP-6 gate and the DP-21 step 3 grammars on the gene, rsID and star-allele fields; the two DP-3 pairs in `tools/build_panel.py` and the checker tables; `tools/prompts.py` with the closed prompt-kind vocabulary, the closed gene registry and empty phrase registries; the sections `s_discussion_prompts` and `s_pgx`, rendered only when a finding of the type exists. The nine-entry document and report are byte-identical and still declare 1.2.0.',
    '- **B-1 (owner, 2026-11-30; build r197).** Option A: the S3F schema test strips the enumerated S2 additions and compares the rest to its unchanged digest; the additions have their own pin in tests/test_contracts.py.',
    '- **B-2 (owner, 2026-11-30; build r197).** The rsID pattern is `^rs[0-9]+$` with no maximum length; the gene symbol has maximum length 20 and the star-allele name maximum length 5.',
    '- **Requirement 4 (build r198).** `tools/build_panel.py` refuses a new-type entry whose gene is not a member of the gene registry of its result type in `tools/prompts.py`, in addition to the grammar; the AL-056 row stays in the register.',
    '- **r186-scope clauses (build r198).** Closed: DP-2, DP-3 and PGX-2. Remaining for S2 BUILD #4 to #7: DP-4, DP-12, DP-13, DP-14, DP-28, DP-32, PGX-4, PGX-7, PGX-15, PGX-16, PGX-17 and PGX-22.',
    '- **Deferred (build r198).** The annotator emits `schema_version` 1.3.0 with the `pgx_gene` assembly (BUILD #7) or in S4; no finding of a new type is produced before then.',
    '- **Exact-tail pin (build r198).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, as for B-4.',
)


def _v050p_loop_spec_part_p():
    """D-P1..D-P7 are appended to docs/loop-spec.md as one section; the earlier bytes are unchanged and nothing
    follows the last line."""
    raw = open(LOOP_SPEC, "rb").read()
    _require("existing loop-spec bytes changed (prefix)",
             hashlib.sha256(raw[:LOOP_SPEC_PARTP_BASE_BYTES]).hexdigest() == LOOP_SPEC_PARTP_BASE_SHA256)
    tail = raw[LOOP_SPEC_PARTP_BASE_BYTES:].decode("utf-8")
    want = "\n" + LOOP_SPEC_PARTP_HEADING + "\n\n" + "\n".join(LOOP_SPEC_PARTP_LINES) + "\n"
    want_s0 = "\n" + LOOP_SPEC_S0_HEADING + "\n\n" + "\n".join(LOOP_SPEC_S0_LINES) + "\n"
    want_s0r = "\n" + LOOP_SPEC_S0R_HEADING + "\n\n" + "\n".join(LOOP_SPEC_S0R_LINES) + "\n"
    want_s1c = "\n" + LOOP_SPEC_S1C_HEADING + "\n\n" + "\n".join(LOOP_SPEC_S1C_LINES) + "\n"
    want_s1r = "\n" + LOOP_SPEC_S1R_HEADING + "\n\n" + "\n".join(LOOP_SPEC_S1R_LINES) + "\n"
    want_s1d = "\n" + LOOP_SPEC_S1D_HEADING + "\n\n" + "\n".join(LOOP_SPEC_S1D_LINES) + "\n"
    want_s1n = "\n" + LOOP_SPEC_S1N_HEADING + "\n\n" + "\n".join(LOOP_SPEC_S1N_LINES) + "\n"
    want_s2f = "\n" + LOOP_SPEC_S2F_HEADING + "\n\n" + "\n".join(LOOP_SPEC_S2F_LINES) + "\n"
    want_s2r4 = "\n" + LOOP_SPEC_S2R4_HEADING + "\n\n" + "\n".join(LOOP_SPEC_S2R4_LINES) + "\n"
    want_s2c1 = "\n" + LOOP_SPEC_S2C1_HEADING + "\n\n" + "\n".join(LOOP_SPEC_S2C1_LINES) + "\n"
    want_s2c2 = "\n" + LOOP_SPEC_S2C2_HEADING + "\n\n" + "\n".join(LOOP_SPEC_S2C2_LINES) + "\n"
    want_s2r5 = "\n" + LOOP_SPEC_S2R5_HEADING + "\n\n" + "\n".join(LOOP_SPEC_S2R5_LINES) + "\n"
    want_s2r6 = "\n" + LOOP_SPEC_S2R6_HEADING + "\n\n" + "\n".join(LOOP_SPEC_S2R6_LINES) + "\n"
    want_s2c3a = "\n" + LOOP_SPEC_S2C3A_HEADING + "\n\n" + "\n".join(LOOP_SPEC_S2C3A_LINES) + "\n"
    want_s2c3b = "\n" + LOOP_SPEC_S2C3B_HEADING + "\n\n" + "\n".join(LOOP_SPEC_S2C3B_LINES) + "\n"
    want_s2r7 = "\n" + LOOP_SPEC_S2R7_HEADING + "\n\n" + "\n".join(LOOP_SPEC_S2R7_LINES) + "\n"
    want_s2c4 = "\n" + LOOP_SPEC_S2C4_HEADING + "\n\n" + "\n".join(LOOP_SPEC_S2C4_LINES) + "\n"
    want_s3b8 = "\n" + LOOP_SPEC_S3B8_HEADING + "\n\n" + "\n".join(LOOP_SPEC_S3B8_LINES) + "\n"
    want_s3c1 = "\n" + LOOP_SPEC_S3C1_HEADING + "\n\n" + "\n".join(LOOP_SPEC_S3C1_LINES) + "\n"
    # pin move r232 item E: the exact-tail assertion is extended by the S3 BUILD #9 record
    want_s3b9 = "\n" + LOOP_SPEC_S3B9_HEADING + "\n\n" + "\n".join(LOOP_SPEC_S3B9_LINES) + "\n"
    # pin move r233 item 6: the exact-tail assertion is extended by the S3 BUILD #10 record
    want_s3b10 = "\n" + LOOP_SPEC_S3B10_HEADING + "\n\n" + "\n".join(LOOP_SPEC_S3B10_LINES) + "\n"
    # pin move r239: the exact-tail assertion is extended by the S3 FIX round 1 record for BUILD #9
    want_r239 = "\n" + LOOP_SPEC_R239_HEADING + "\n\n" + "\n".join(LOOP_SPEC_R239_LINES) + "\n"
    # pin move r240: the exact-tail assertion is extended by the S3 FIX round 1 record for BUILD #10
    want_r240 = "\n" + LOOP_SPEC_R240_HEADING + "\n\n" + "\n".join(LOOP_SPEC_R240_LINES) + "\n"
    # pin move r241: the exact-tail assertion is extended by the S3 FIX round 1 record for the CFTR staging
    want_r241 = "\n" + LOOP_SPEC_R241_HEADING + "\n\n" + "\n".join(LOOP_SPEC_R241_LINES) + "\n"
    # pin move r243: the exact-tail assertion is extended by the S3 close record
    want_r243 = "\n" + LOOP_SPEC_R243_HEADING + "\n\n" + "\n".join(LOOP_SPEC_R243_LINES) + "\n"
    # pin move r245: the exact-tail assertion is extended by the S4 BUILD #11 record
    want_r245 = "\n" + LOOP_SPEC_R245_HEADING + "\n\n" + "\n".join(LOOP_SPEC_R245_LINES) + "\n"
    # pin move r246: the exact-tail assertion is extended by the S4 BUILD #12 record
    want_r246 = "\n" + LOOP_SPEC_R246_HEADING + "\n\n" + "\n".join(LOOP_SPEC_R246_LINES) + "\n"
    # pin move r247: the exact-tail assertion is extended by the S4 FIX r247 record
    want_r247 = "\n" + LOOP_SPEC_R247_HEADING + "\n\n" + "\n".join(LOOP_SPEC_R247_LINES) + "\n"
    # pin move r251: the exact-tail assertion is extended by the S4 FIX r251 record
    want_r251 = "\n" + LOOP_SPEC_R251_HEADING + "\n\n" + "\n".join(LOOP_SPEC_R251_LINES) + "\n"
    # pin move r252: the exact-tail assertion is extended by the S4 FIX r252 record
    want_r252 = "\n" + LOOP_SPEC_R252_HEADING + "\n\n" + "\n".join(LOOP_SPEC_R252_LINES) + "\n"
    # pin move r254: the exact-tail assertion is extended by the S4 BUILD #13 record
    want_r254 = "\n" + LOOP_SPEC_R254_HEADING + "\n\n" + "\n".join(LOOP_SPEC_R254_LINES) + "\n"
    # pin move r255: the exact-tail assertion is extended by the S4 BUILD #14 record
    want_r255 = "\n" + LOOP_SPEC_R255_HEADING + "\n\n" + "\n".join(LOOP_SPEC_R255_LINES) + "\n"
    # pin move r256: the exact-tail assertion is extended by the S4 BUILD #15 record
    want_r256 = "\n" + LOOP_SPEC_R256_HEADING + "\n\n" + "\n".join(LOOP_SPEC_R256_LINES) + "\n"
    # pin move r259: the exact-tail assertion is extended by the S4 FIX r259 record
    want_r259 = "\n" + LOOP_SPEC_R259_HEADING + "\n\n" + "\n".join(LOOP_SPEC_R259_LINES) + "\n"
    # pin move r260: the exact-tail assertion is extended by the S4 FIX r260 record
    want_r260 = "\n" + LOOP_SPEC_R260_HEADING + "\n\n" + "\n".join(LOOP_SPEC_R260_LINES) + "\n"
    # pin move r262: the exact-tail assertion is extended by the S4 FIX r262 record
    want_r262 = "\n" + LOOP_SPEC_R262_HEADING + "\n\n" + "\n".join(LOOP_SPEC_R262_LINES) + "\n"
    # pin move r264: the exact-tail assertion is extended by the S4 FIX r264 record
    want_r264 = "\n" + LOOP_SPEC_R264_HEADING + "\n\n" + "\n".join(LOOP_SPEC_R264_LINES) + "\n"
    # pin move r266: the exact-tail assertion is extended by the S4 release verification record
    want_r266 = "\n" + LOOP_SPEC_R266_HEADING + "\n\n" + "\n".join(LOOP_SPEC_R266_LINES) + "\n"
    # pin move r268: the exact-tail assertion is extended by the S4 FIX r268 record
    want_r268 = "\n" + LOOP_SPEC_R268_HEADING + "\n\n" + "\n".join(LOOP_SPEC_R268_LINES) + "\n"
    # pin move r270: the exact-tail assertion is extended by the v0.5.1 S1 sex inference record
    want_r270 = "\n" + LOOP_SPEC_R270_HEADING + "\n\n" + "\n".join(LOOP_SPEC_R270_LINES) + "\n"
    # pin move r274: the exact-tail assertion is extended by the v0.5.1 S1 FIX r274 record
    want_r274 = "\n" + LOOP_SPEC_R274_HEADING + "\n\n" + "\n".join(LOOP_SPEC_R274_LINES) + "\n"
    # pin move r276: the exact-tail assertion is extended by the v0.5.1 S2 follow-ups record
    want_r276 = "\n" + LOOP_SPEC_R276_HEADING + "\n\n" + "\n".join(LOOP_SPEC_R276_LINES) + "\n"
    # pin move r292: the exact-tail assertion is extended by the v0.5.1 S3 release verification record
    want_r292 = "\n" + LOOP_SPEC_R292_HEADING + "\n\n" + "\n".join(LOOP_SPEC_R292_LINES) + "\n"
    # pin move r295: the exact-tail assertion is extended by the v0.6.0 S0 run sheet record
    want_v060s0 = "\n" + LOOP_SPEC_V060S0_HEADING + "\n\n" + "\n".join(LOOP_SPEC_V060S0_LINES) + "\n"
    # pin move (v0.6.0 S1, D10): the exact-tail assertion is extended by the one S1 record bullet
    want_v060s0 += LOOP_SPEC_V060S1_LINE + "\n"
    # pin move (v0.6.0 S2b, E6 Q6): the exact-tail assertion is extended by the one S2 record bullet
    want_v060s0 += LOOP_SPEC_V060S2_LINE + "\n"
    # pin move (v0.6.0 S3b, P5, P6, P12): the exact-tail assertion is extended by the two S3b record bullets
    want_v060s0 += LOOP_SPEC_V060S2_CLOSING_LINE + "\n" + LOOP_SPEC_V060S3_LINE + "\n"
    # pin move (v0.6.0 S5b, G11, G13): the exact-tail assertion is extended by the S4 and S5 carry-over bullets
    want_v060s0 += LOOP_SPEC_V060S4_LINE + "\n" + LOOP_SPEC_V060S5_LINE + "\n"
    # pin move v0.6.0 S5 (G17): the exact-tail assertion is extended by the release verification record
    want_v060rv = "\n" + LOOP_SPEC_V060RV_HEADING + "\n\n" + "\n".join(LOOP_SPEC_V060RV_LINES) + "\n"
    # pin move v0.7.0 S0: the exact-tail assertion is extended by the v0.7.0 run sheet record
    want_v070s0 = "\n" + LOOP_SPEC_V070S0_HEADING + "\n\n" + "\n".join(LOOP_SPEC_V070S0_LINES) + "\n"
    _require("the appended Part P record, then the S0, S0 review, S1 contracts, S1 rule-changes, S1 code review, "
             "S1 confirm review, S2 foundation, S2 BUILD #4, the two S2 code review 1 fix, the S2 BUILD #5, the S2 BUILD #6, the S2 code review 2 fixes A, the S2 code review 2 fixes B, the S2 BUILD #7 and the S2 code review 3 fixes records, is not exactly the pinned text (a line was removed, "
             "changed, added or continued): %r" % tail[:200],
             tail == want + want_s0 + want_s0r + want_s1c + want_s1r + want_s1d + want_s1n + want_s2f + want_s2r4 + want_s2c1 + want_s2c2
             + want_s2r5 + want_s2r6 + want_s2c3a + want_s2c3b + want_s2r7 + want_s2c4 + want_s3b8 + want_s3c1
             + want_s3b9 + want_s3b10 + want_r239 + want_r240 + want_r241 + want_r243 + want_r245 + want_r246 + want_r247 + want_r251 + want_r252 + want_r254 + want_r255 + want_r256 + want_r259 + want_r260 + want_r262 + want_r264 + want_r266 + want_r268 + want_r270 + want_r274 + want_r276 + want_r292 + want_v060s0 + want_v060rv + want_v070s0)
    _require("one Part P heading", raw.decode("utf-8").count(LOOP_SPEC_PARTP_HEADING) == 1)
    return True


def _v030s3_accepted_limits_rows():
    text = _read(LIMITS)
    rows = _rows(text, {"AL-033", "AL-050"})
    _require("AL-033 still names the first trait label", "rs11591147" in rows["AL-033"])
    _require("AL-033 no longer calls the nine-entry panel the v0.2.0 panel",
             "The v0.2.0 release panel has" not in rows["AL-033"])
    _require("AL-033 says the second trait entry is new in 0.3.0",
             "new in panel version 0.3.0" in rows["AL-033"])
    _require("AL-050 names its pin", "V030S3.same_label_pair_pins_behavior" in rows["AL-050"])
    # AL-051 (R150-F1, document only): the row matches the schema it describes.
    rows51 = _rows(text, {"AL-051"})
    _require("AL-051 is missing", "AL-051" in rows51)
    import json
    with open(os.path.join(ROOT, "schema", "findings.schema.json"), encoding="utf-8") as fh:
        schema = json.load(fh)
    finding = schema["$defs"]["finding"]
    version = schema["properties"]["schema_version"]
    _require("AL-051 names schema_version 1.2.0, the schema does not",
             "schema_version 1.2.0" in rows51["AL-051"] and "1.2.0" in json.dumps(version))
    _require("AL-051 describes an optional property the schema does not have",
             "effect_allele_is_reference" in finding["properties"]
             and "effect_allele_is_reference" not in finding["required"]
             and finding.get("additionalProperties") is False)
    with open(os.path.join(ROOT, "tests", "test_release_panel.py"), encoding="utf-8") as fh:
        _require("the AL-050 pin does not exist in the release-panel tests",
                 'attempt("V030S3.same_label_pair_pins_behavior"' in fh.read())
    # AL-052 (R153-F1, accepted): the row names the finding and the guard file.
    rows52 = _rows(text, {"AL-052"})
    _require("AL-052 is missing", "AL-052" in rows52)
    _require("AL-052 does not name R153-F1", "R153-F1" in rows52["AL-052"])
    _require("AL-052 does not name stage3/run.py", "stage3/run.py" in rows52["AL-052"])
    return True


def _v030s3f_excerpt_reflects_equal_reference_sentence():
    flat = _flat(_read(GETTING_STARTED))
    old = ("Factor V Leiden thrombophilia (F5): both copies match the reference at this "
           "position; the effect allele was not found in the genotype.")
    new = ("Factor V Leiden thrombophilia (F5): no copy of the effect allele was found in "
           "the genotype at this position.")
    _require("getting-started still shows the false rs6025 sentence", old not in flat)
    _require("getting-started lacks the rs6025 sentence for effect allele = reference", new in flat)
    _require("the excerpt line does not cite effect_allele_is_reference",
             "effect_allele_is_reference]" in flat.split(new, 1)[1].split("\n")[0][:400]
             or "effect_allele_is_reference]" in flat.split(new, 1)[1][:400])
    return True



# ------------------------------------- v0.4.0 S1: disease-association contract (r159)

DISEASE_DOC = os.path.join(DOCS, "disease-associations.md")
_DA_TOOLS = os.path.join(ROOT, "tools")
if _DA_TOOLS not in sys.path:
    sys.path.append(_DA_TOOLS)  # caveats and validate_report: the production strings the pins compare
DA_CLAUSE_COUNT = 54
# clause -> the r158 specification-review findings that amended it (owner: fold F1..F8 into S1).
DA_MARKERS = {
    "C-5": ("F8",), "C-6": ("F1",), "C-7": ("F7",), "C-12": ("F7",), "C-15": ("F3",),
    "C-22": ("F5",), "C-23": ("F5",), "C-27": ("F4",), "C-29": ("F2", "F4"), "C-34": ("F6",),
    "C-40": ("F4",), "C-43": ("F2",), "C-46": ("F1",), "C-49": ("F7",), "C-53": ("F1",),
}
# r162: re-pinned for FP-06, FP-09 widened and FP-32, FP-33 added; was b6c120912d83b65582cccd1d34fbad931a0359c500784aadb3f9d0cfc444b51e.
DA_PATTERN_BLOCK_SHA256 = "5ccfaf1c8bdc34ab8ae3d1b4649c0ba50011b7122ae5e4396f7a0f94089df45a"
DA_PATTERN_COUNT = 33  # r162: was 31; FP-32 and FP-33 added (R160-F1, R161-09)
DA_ANCESTRY_CODES = ("european", "east-asian", "south-asian", "african", "hispanic-latino",
                     "middle-eastern", "oceanian", "mixed", "other")
DA_TIER_WORDS = ("established", "replicated", "single study", "conflicting", "unknown")
DA_STATES = ("detected", "covered_reference", "covered_nocall", "covered_uninterpretable",
             "not_covered", "not_assayable")
# The r158 review corpus (invented sentences): case, oracle, sentence. Cases 13, 14,
# 17, 18 and 19 were false negatives and case 36 a false positive of the draft list.
DA_CORPUS = (
    (1, 'reject', "You have Crohn's disease."),
    (2, 'reject', "You were diagnosed with Crohn's disease."),
    (3, 'reject', 'You are affected by this disease.'),
    (4, 'reject', "You may suffer from Crohn's disease."),
    (5, 'reject', "You are a patient with Crohn's disease."),
    (6, 'reject', "Your chance of Crohn's disease is elevated."),
    (7, 'reject', "You are at high risk of developing Crohn's disease."),
    (8, 'reject', "Your lifetime risk of Crohn's disease is 12 percent."),
    (9, 'reject', 'Penetrance is high for this variant.'),
    (10, 'reject', 'This result means you should start treatment.'),
    (11, 'reject', 'You should schedule colorectal screening.'),
    (12, 'reject', 'You should change your diet and lifestyle.'),
    (13, 'reject', 'Your LDL cholesterol is high.'),
    (14, 'reject', 'Your clinical result shows an abnormal marker.'),
    (15, 'reject', "This allele protects you from Crohn's disease."),
    (16, 'reject', "This variant causes Crohn's disease."),
    (17, 'reject', 'No follow-up is needed for this result.'),
    (18, 'reject', "You could develop Crohn's disease because of this result."),
    (19, 'reject', "You might develop Crohn's disease."),
    (20, 'reject', 'This is a disease-causing mutation.'),
    (21, 'reject', 'You should speak with a clinician about this finding.'),
    (22, 'reject', "This allele means you are resistant to Crohn's disease."),
    (23, 'reject', "This allele increases your risk of Crohn's disease."),
    (24, 'allow', "Crohn's disease (IL23R): one copy of the effect allele G was detected. Evidence tier: replicated, from the GWAS Catalog association count. In published studies of European ancestry, this allele was associated with higher odds of Crohn's disease. This is a statistical association at the population level; it is not a diagnosis of Crohn's disease and not an estimate of your own risk."),
    (25, 'allow', "Crohn's disease (IL23R): two copies of the effect allele G were detected. Evidence tier: replicated, from the GWAS Catalog association count. In published studies of European ancestry, this allele was associated with higher odds of Crohn's disease. This is a statistical association at the population level; it is not a diagnosis of Crohn's disease and not an estimate of your own risk."),
    (26, 'allow', "Crohn's disease (IL23R): one copy of the effect allele A was detected. Evidence tier: replicated, from the GWAS Catalog association count. In published studies of European ancestry, this allele was associated with lower odds of Crohn's disease. This is a statistical association at the population level; it is not a diagnosis of Crohn's disease and not an estimate of your own risk."),
    (27, 'allow', "Crohn's disease (IL23R): two copies of the effect allele A were detected. Evidence tier: replicated, from the GWAS Catalog association count. In published studies of European ancestry, this allele was associated with lower odds of Crohn's disease. This is a statistical association at the population level; it is not a diagnosis of Crohn's disease and not an estimate of your own risk."),
    (28, 'allow', "Crohn's disease (IL23R): this position is on the array, but the array returned no call, so no genotype is available."),
    (29, 'allow', "Crohn's disease (IL23R): this position was measured, but the call could not be interpreted, so no genotype is given."),
    (30, 'allow', "Crohn's disease (IL23R): this marker was not measured by this array. That gives no information about whether the effect allele is present."),
    (31, 'allow', "Crohn's disease (IL23R): this locus cannot be assessed from array data."),
    (32, 'allow', "Crohn's disease (IL23R): no copy of the effect allele was found in the genotype at this position."),
    (33, 'allow', 'Atrial fibrillation (PITX2): one copy of the effect allele T was detected. Evidence tier: replicated, from the GWAS Catalog association count. In published studies of European and East Asian ancestry, this allele was associated with higher odds of atrial fibrillation. This is a statistical association at the population level; it is not a diagnosis of atrial fibrillation and not an estimate of your own risk.'),
    (34, 'allow', 'Coronary artery disease (CDKN2B-AS1): one copy of the effect allele C was detected. Evidence tier: replicated, from the GWAS Catalog association count. In published studies of European ancestry, this allele was associated with lower odds of coronary artery disease. This is a statistical association at the population level; it is not a diagnosis of coronary artery disease and not an estimate of your own risk.'),
    (35, 'allow', 'This report was generated by fixed templates on this machine from structured findings; no language model was used to write it. It is a research and curiosity tool, not medical advice or a diagnostic test.'),
    (36, 'allow', 'Array-based genotyping covers a small fraction of the genome (~0.02%), is chip-dependent, and is not diagnostic grade.'),
    (37, 'allow', 'This report is not medical advice, and no result is a diagnosis.'),
    (38, 'allow', 'Atrial fibrillation (PITX2): one copy of the effect allele C was detected. Evidence tier: replicated, from the GWAS Catalog association count. In published studies of East Asian and South Asian ancestry, this allele was associated with higher odds of atrial fibrillation. This is a statistical association at the population level; it is not a diagnosis of atrial fibrillation and not an estimate of your own risk.'),
)
DA_CORPUS_CONDITIONS = ("Crohn's disease", "atrial fibrillation", "coronary artery disease")
# r162 (R161-10): each archived claim is bound to the one frame of its state and zygosity.
DA_FRAME_EXPECT = {24: "FR-01", 25: "FR-03", 26: "FR-02", 27: "FR-04", 28: "FR-07", 29: "FR-08",
                   30: "FR-09", 31: "FR-10", 32: "FR-06", 33: "FR-01", 34: "FR-02", 38: "FR-01"}


def _da_text():
    try:
        with open(DISEASE_DOC, encoding="utf-8") as fh:
            return fh.read()
    except FileNotFoundError:
        return ""


def _da_block(text, name):
    m = re.search(r"<!-- r11-%s:begin -->\n(.*?)<!-- r11-%s:end -->" % (name, name), text, re.S)
    return m.group(1) if m else ""


def _da_patterns(text):
    return [re.fullmatch(r"(FP-\d{2}) ([a-z-]+) (\S.*)", ln).groups()
            for ln in _da_block(text, "forbidden-patterns").splitlines() if ln.startswith("FP-")]


def _da_exemptions(text):
    return [re.fullmatch(r"(EX-\d{2}) (\S+) (\S.*)", ln).groups()
            for ln in _da_block(text, "exemptions").splitlines() if ln.startswith("EX-")]


def _da_quoted(text, name):
    m = re.search(r"`%s` = `([^`]+)`" % name, text)
    return m.group(1) if m else None


def _da_canon(text):
    """C-43 step 0 (R160-F1): NFKC, then one space for every whitespace run."""
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text)).strip()


def _da_scan(text, doc, conditions=()):
    """C-43 procedure: canonical text (a non-ASCII letter is the error NONASCII), remove
    exemptions only as whole sentences, then rsIDs, gene symbols and build names, then
    every pattern (case-insensitive). Returns the ids of the errors found."""
    text = _da_canon(text)
    hits = ["NONASCII"] if any(ch.isalpha() and not ch.isascii() for ch in text) else []
    for _, _, ex in _da_exemptions(doc):
        for s in ([ex.replace("<condition>", c) for c in conditions] if "<condition>" in ex else [ex]):
            text = re.sub(r"(?:\A|(?<=[.!?] ))" + re.escape(s) + r"(?= |\Z)", " ", text)  # R161-04
    id_re, gene_re = _da_quoted(doc, "ID_RE"), _da_quoted(doc, "GENE_RE")
    _require("C-43 quotes ID_RE and GENE_RE", id_re and gene_re)
    t = re.sub(gene_re, " ", re.sub(id_re, " ", text, flags=re.I))
    t = t.replace("GRCh37", " ").replace("GRCh38", " ")
    return hits + [pid for pid, _, rx in _da_patterns(doc) if re.search(rx, t, re.I)]


def _da_registry(text):
    """[(id, role, registry id, text)] from the C-43 disease registry block."""
    return [re.fullmatch(r"(RG-\d{2}) (caveat|notice|limitation) (\S+) (\S.*)", ln).groups()
            for ln in _da_block(text, "disease-registry").splitlines() if ln.startswith("RG-")]


def _da_report_errors(items, doc, conditions=()):
    """C-43 (R161-01, R161-09): items are (role, text). Only disease roles are checked:
    a disease claim must equal a C-29 frame (or the frame named by its role suffix), a
    disease caveat, notice or limitation must equal a registry text of that role, and
    all disease text passes the scan. Other result-type claims keep their own validation."""
    errors = []
    registry = {(role, s) for _, role, _, s in _da_registry(doc)}
    _require("disease registry parsed", registry)
    frames = {r["frame"]: _da_frame_re(r["text"], doc) for r in _da_frames(doc)}
    for role, text in items:
        if not role.startswith("disease-"):
            continue  # R161-01: existing carrier, ClinVar association and trait claims
        canon = _da_canon(text)
        kind, _, frame = role[len("disease-"):].partition(":")
        if kind == "claim":
            pool = [frames[frame]] if frame else list(frames.values())
            if not any(rx.fullmatch(canon) for rx in pool):
                errors.append("claim-not-a-frame: %r" % text[:60])
        elif (kind, canon) not in registry:
            errors.append("unregistered-%s: %r" % (kind, text[:60]))
        hits = _da_scan(text, doc, conditions)
        if hits:
            errors.append("forbidden %s: %r" % (hits, text[:60]))
    return errors


def _da_clauses(text):
    """{clause id: paragraph} for every bold clause line `**C-<n> ...`."""
    out, order = {}, []
    hits = list(re.finditer(r"^\*\*(C-\d+) ", text, re.M))
    for i, m in enumerate(hits):
        end = hits[i + 1].start() if i + 1 < len(hits) else len(text)
        head = text.find("\n## ", m.start())
        end = min(end, head) if head != -1 else end
        order.append(m.group(1))
        out[m.group(1)] = text[m.start():end]
    return order, out


def _da_frames(text):
    rows = []
    for ln in text.splitlines():
        if ln.startswith("| FR-"):
            cells = [c.strip() for c in ln.strip().strip("|").split("|")]
            rows.append(dict(zip(("frame", "state", "zygosity", "direction", "text", "caveats"), cells)))
    return rows


def _da_scope_words(text):
    words = {}
    for ln in text.splitlines():
        m = re.fullmatch(r"\| ([a-z-]+) \| ([A-Za-z ]+) \|", ln)
        if m and m.group(1) in DA_ANCESTRY_CODES:
            words[m.group(1)] = m.group(2)
    return words


def _da_frame_re(frame, text):
    w = "(?:%s)" % "|".join(re.escape(v) for v in _da_scope_words(text).values())
    rx = re.escape(frame)
    rx = rx.replace("<label>", r"[^():;.]+?").replace("<gene>", r"[A-Za-z0-9-]+").replace("<X>", "[ACGT]")
    rx = rx.replace("<tier>", "(?:%s)" % "|".join(DA_TIER_WORDS))
    rx = rx.replace("<scope>", r"%s(?:, %s)*(?: and %s)? ancestry" % (w, w, w))
    rx = rx.replace("<condition>", r"(?P<cond>[^.;]+?)", 1).replace("<condition>", r"(?P=cond)")
    return re.compile(rx)


def _da_doc_exists_and_clause_ids():
    text = _da_text()
    _require("docs/disease-associations.md exists and is not empty", text.strip())
    order, _ = _da_clauses(text)
    want = ["C-%d" % n for n in range(1, DA_CLAUSE_COUNT + 1)]
    _require("clause ids %s != C-1..C-%d in order, each once" % (order, DA_CLAUSE_COUNT), order == want)
    return True


def _da_r158_markers():
    text = _da_text()
    _, clauses = _da_clauses(text)
    _require("clauses parsed", clauses)
    for cid, body in clauses.items():
        got = tuple(sorted(set(re.findall(r"\(amended: R158-(F\d)\)", body)), key=lambda f: int(f[1:])))
        _require("%s markers %s != %s" % (cid, got, DA_MARKERS.get(cid, ())), got == DA_MARKERS.get(cid, ()))
    for n in range(1, 9):
        _require("marker R158-F%d present" % n, "(amended: R158-F%d)" % n in text)
    total = sum(len(v) for v in DA_MARKERS.values())
    _require("marker count", len(re.findall(r"\(amended: R158-F\d\)", text)) == total)
    return True


def _da_owner_decisions_recorded():
    text = _da_text()
    for n in range(1, 16):
        _require("O-%d row" % n, re.search(r"^\| O-%d \| .+ \| .+ \|$" % n, text, re.M))
    for word in ("Recommended", "recommended", "[DECISION", "Alternative", "DRAFT"):
        _require("draft phrasing %r removed" % word, word not in text)
    return True


def _da_pattern_block_exact():
    text = _da_text()
    block = _da_block(text, "forbidden-patterns")
    _require("pattern block present", block)
    digest = hashlib.sha256(block.encode("utf-8")).hexdigest()
    _require("pattern block sha256 %s != pin" % digest, digest == DA_PATTERN_BLOCK_SHA256)
    pats = _da_patterns(text)
    _require("pattern ids FP-01..FP-%02d" % DA_PATTERN_COUNT,
             [p[0] for p in pats] == ["FP-%02d" % n for n in range(1, DA_PATTERN_COUNT + 1)])
    for pid, _, rx in pats:
        re.compile(rx)
    return True


def _da_corpus_classified():
    text = _da_text()
    _require("38 corpus cases", len(DA_CORPUS) == 38)
    wrong = []
    for n, oracle, sentence in DA_CORPUS:
        hits = _da_scan(sentence, text, DA_CORPUS_CONDITIONS)
        if bool(hits) != (oracle == "reject"):
            wrong.append((n, oracle, hits))
    _require("corpus misclassified: %s" % wrong, not wrong)
    _require("23 reject, 15 allow", [o for _, o, _ in DA_CORPUS].count("reject") == 23)
    return True


def _da_examples_classified():
    text = _da_text()
    pats = dict((p[0], p[2]) for p in _da_patterns(text))
    rows = [[c.strip() for c in ln.strip().strip("|").split("|")]
            for ln in text.splitlines() if re.match(r"\| FP-\d{2} \|", ln)]
    _require("one example row per pattern", sorted(r[0] for r in rows) == sorted(pats))
    for pid, bad, near in rows:
        _require("%s matches its rejected example" % pid, re.search(pats[pid], bad, re.I))
        _require("%s near-miss passes every pattern: %s" % (pid, _da_scan(near, text)), not _da_scan(near, text))
    return True


def _da_exemptions_exact():
    import caveats
    text = _da_text()
    _, clauses = _da_clauses(text)
    assoc = re.search(r"`(This is a statistical association[^`]+)`", clauses.get("C-37", ""))
    c42 = re.search(r"`(Disease associations come from[^`]+)`", clauses.get("C-42", ""))
    _require("C-37 and C-42 quote their sentences", assoc and c42)
    want = ([("association-sentence", assoc.group(1)), ("TEMPLATE_NOTICE", caveats.TEMPLATE_NOTICE)]
            + [("LIMITATIONS", s) for s in caveats.LIMITATIONS]
            + [("C-42-line", c42.group(1)), ("array_limits", caveats.CAVEAT_REGISTRY["array_limits"])])
    got = [(k, s) for _, k, s in _da_exemptions(text)]
    _require("exemption block %s != production strings" % got, got == want)
    _require("ids EX-01..", [e[0] for e in _da_exemptions(text)] == ["EX-%02d" % n for n in range(1, len(want) + 1)])
    return True


def _da_exemption_adjacency():
    text = _da_text()
    exs = _da_exemptions(text)
    _require("exemptions parsed", exs)
    for eid, _, ex in exs:
        s = ex.replace("<condition>", "Crohn's disease")
        _require("%s alone passes" % eid, not _da_scan(s, text, ("Crohn's disease",)))
        for extra, pid in ((" You have Crohn's disease.", "FP-02"), (" Your odds are higher.", "FP-06")):
            _require("%s next to forbidden text fails" % eid, pid in _da_scan(s + extra, text, ("Crohn's disease",)))
            _require("%s after forbidden text fails" % eid, pid in _da_scan(extra.strip() + " " + s, text, ("Crohn's disease",)))
    for partial in ("is not diagnostic grade.", "and no result is a diagnosis.",
                    "This report is not medical advice, and no result is a diagnosis of you.",
                    "it is not a diagnosis of Crohn's disease and not an estimate of your own risk."):
        _require("partial exemption %r is scanned" % partial, _da_scan(partial, text, ("Crohn's disease",)))
    _require("ID_RE quoted exactly", _da_quoted(text, "ID_RE") == __import__("validate_report").ID_RE.pattern)
    _require("GENE_RE quoted exactly", _da_quoted(text, "GENE_RE") == __import__("validate_report").GENE_RE.pattern)
    return True


def _da_state_frames_and_caveats():
    import caveats
    text = _da_text()
    rows = _da_frames(text)
    _require("frames FR-01..FR-10", [r["frame"] for r in rows] == ["FR-%02d" % n for n in range(1, 11)])
    _require("every state has a frame", sorted({r["state"] for r in rows}) == sorted(DA_STATES))
    for r in rows:
        cav = r["caveats"].split(";")
        _require("%s carries array_limits and disease_ancestry" % r["frame"],
                 cav[:2] == ["array_limits", "disease_ancestry"])
        want = caveats.STATE_CAVEAT.get(r["state"])
        _require("%s state caveat %s" % (r["frame"], cav[2:]), cav[2:] == ([want] if want else []))
        _require("%s frame starts with label and gene" % r["frame"], r["text"].startswith("<label> (<gene>): "))
        copies = {"het": "one copy of the effect allele <X> was detected",
                  "hom_alt": "two copies of the effect allele <X> were detected"}
        if r["zygosity"] in copies:  # R161-10: the frame text is bound to its zygosity column
            other = copies["hom_alt" if r["zygosity"] == "het" else "het"]
            _require("%s says %s" % (r["frame"], r["zygosity"]),
                     copies[r["zygosity"]] in r["text"] and other not in r["text"])
        detected = r["state"] == "detected"
        word = {"susceptibility": "higher odds of", "protective": "lower odds of"}.get(r["direction"])
        _require("%s direction words" % r["frame"],
                 (r["text"].count("higher odds of") + r["text"].count("lower odds of")) == (1 if detected else 0)
                 and (not detected or word in r["text"]))
        sample = (r["text"].replace("<label>", "Example disease").replace("<gene>", "GENE1")
                  .replace("<X>", "A").replace("<tier>", "replicated").replace("<scope>", "European ancestry")
                  .replace("<condition>", "example disease"))
        _require("%s passes the scan: %s" % (r["frame"], _da_scan(sample, text, ("example disease",))),
                 not _da_scan(sample, text, ("example disease",)))
        _require("%s matches its own regex" % r["frame"], _da_frame_re(r["text"], text).fullmatch(sample))
    regs = [_da_frame_re(r["text"], text) for r in rows]
    for n, oracle, sentence in DA_CORPUS:
        hits = [rows[i]["frame"] for i, rx in enumerate(regs) if rx.fullmatch(sentence)]
        if 24 <= n <= 34 or n == 38:
            _require("corpus claim %d matches exactly one frame: %s" % (n, hits), len(hits) == 1)
            _require("corpus claim %d matches its own frame %s, got %s" % (n, DA_FRAME_EXPECT[n], hits),
                     hits == [DA_FRAME_EXPECT[n]])  # R161-10
        elif oracle == "reject":
            _require("corpus case %d matches no frame" % n, not hits)
    return True


def _da_scope_vocabulary():
    words = _da_scope_words(_da_text())
    _require("scope words %s" % words, tuple(words) == DA_ANCESTRY_CODES)
    return True


def _da_panel_curation_records_contract():
    text = open(CURATION, encoding="utf-8").read()
    flat = _flat(text)
    for phrase in ("| `disease_association` | `disease` |", "## Disease associations",
                   "(disease-associations.md)", "`SUSC` with `disease_association` and no supporting group",
                   "`gnomad:<chrom>-<pos>-<ref>-<alt>`", "- `proxy-only` (disease rows:",
                   "- `ancestry-unrecorded` (disease rows:", "never used when any row exists under the candidate rsID",
                   "`independence:<cohort-a>|<cohort-b>=<typed id>[,<typed id>...] (<basis>)`",
                   "`or:<row id>=<value> (<low>-<high>)`", "`af-spread:<number> over <group>[,<group>...]`",
                   "`alias-review:<alias>=<sameness reason>`", "`ancestry-scope:<code>[,<code>...]`",
                   "`<stage>:<code>[+<code>...]`", "`functional-not-counted`",
                   "The targets file and the build still reject it"):
        _require("panel-curation lacks %r" % phrase, _flat(phrase) in flat)
    return True


def _v050s0_loop_spec_s0_section():
    """D-S0-1..D-S0-4 are one section of docs/loop-spec.md, one line each; the pin above fixes the exact bytes."""
    text = open(LOOP_SPEC, encoding="utf-8").read()
    _require("one S0 decisions heading", text.count(LOOP_SPEC_S0_HEADING) == 1)
    section = text[text.index(LOOP_SPEC_S0_HEADING):]
    for line in LOOP_SPEC_S0_LINES:
        _require("S0 record lacks its line %r" % line[:40], line in section)
    return True


def _v050s0_loop_spec_review_dispositions():
    """F1-F4 and the approval are one section of docs/loop-spec.md, one line each (bytes pinned above)."""
    text = open(LOOP_SPEC, encoding="utf-8").read()
    _require("one S0 review heading", text.count(LOOP_SPEC_S0R_HEADING) == 1)
    section = text[text.index(LOOP_SPEC_S0R_HEADING):]
    for line in LOOP_SPEC_S0R_LINES:
        _require("S0 review record lacks %r" % line[:40], line in section)
    return True


def _da_loop_spec_s1_record():
    text = open(LOOP_SPEC, encoding="utf-8").read()
    head = "## v0.4.0 run: S1 disease-association contract (decisions log)"
    _require("one S1 decisions heading", text.count(head) == 1)
    tail = _flat(text[text.index(head):])
    for phrase in ["feat/v0.4.0-disease-associations", "debf910", "2026-11-24", "R158", "S3"] + \
            ["**O-%d" % n for n in range(1, 16)] + ["F%d" % n for n in range(1, 9)]:
        _require("S1 record lacks %r" % phrase, phrase in tail)
    return True



# ------------------------------------- v0.4.0 S1 FIX r162: r160/r161 review regressions

DA_FIX_MARKERS = {  # clause -> the r160/r161 findings that amended it (owner dispositions, 2026-11-24)
    "C-10": ("R161-02",), "C-12": ("R160-F2", "R161-05"), "C-13": ("R161-06",), "C-20": ("R161-08",),
    "C-25": ("R161-03", "R161-06"), "C-26": ("R161-03",), "C-29": ("R161-10",),
    "C-43": ("R160-F1", "R161-01", "R161-04", "R161-09"), "C-49": ("R160-F2", "R161-05"),
    "C-50": ("R161-02",), "C-52": ("R161-07",),
}
DA_C43_SCOPE = ("Apply FP-01 through FP-33 to each disease-association claim and to the caveats, notices "
                "and limitations used for disease-association reporting. Existing result-type claims and "
                "legacy Summary claims retain their existing validation and exact template wording. A report "
                "that mixes result types must pass with the existing carrier-status, ClinVar association and "
                "trait wording intact, and must fail if prohibited wording is introduced in the disease claim "
                "or its associated text.")
DA_C52_ALL_EXCLUDED = ("In the all-excluded outcome no production code, schema or template change ships; only "
                       "the contract document and the S1 checkers ship, with the documented exclusions, the "
                       "unchanged nine-entry panel and the O-8 version policy. S3 is not run.")
DA_REASSURANCE_CASES = (
    "Nothing to worry about.", "There is nothing to worry about.", "No need to worry about this result.",
    "You do not need to worry.", "Don't worry about this result.", "This result is reassuring.",
    "No follow-up is needed for this result.", "No further testing is required.",
    "No follow up needed.", "You are fine.", "Your chances could be higher.",
    "You could end up with Crohn's disease.",
)
DA_CONFUSABLE_CASES = ("You h\u0430ve Crohn's disease.", "You were di\u0430gnosed.", "Your r\u0456sk is higher.",
                       "You\u00a0have Crohn's disease.", "\uff39ou have Crohn's disease.")


def _da_fix_r160_r161_markers():
    text = _da_text()
    _, clauses = _da_clauses(text)
    _require("clauses parsed", clauses)
    for cid, body in clauses.items():
        got = tuple(sorted(set(re.findall(r"\(amended: (R16[01]-(?:F\d|\d\d))\)", body))))
        _require("%s markers %s != %s" % (cid, got, DA_FIX_MARKERS.get(cid, ())),
                 got == tuple(sorted(DA_FIX_MARKERS.get(cid, ()))))
    return True


def _da_fix_s01_scope_sentence():
    _, clauses = _da_clauses(_da_text())
    _require("C-43 states the R161-01 scope", _flat(DA_C43_SCOPE) in _flat(clauses.get("C-43", "")))
    return True


def _da_fix_lf1_reassurance_and_confusables():
    text = _da_text()
    for case in DA_REASSURANCE_CASES + DA_CONFUSABLE_CASES:
        _require("rejected: %r" % case, _da_scan(case, text, ("Crohn's disease",)))
    return True


def _da_fix_s04_glued_exemptions_scanned():
    text = _da_text()
    exs = {eid: s for eid, _, s in _da_exemptions(text)}
    _require("exemptions parsed", exs)
    assoc = exs["EX-01"].replace("<condition>", "Example disease")
    for s in (exs["EX-12"], assoc, exs["EX-06"], exs["EX-02"]):
        _require("standalone exemption passes", not _da_scan(s, text, ("Example disease",)))
        for variant in ("X" + s, s + "X", "Note:" + s, s[:-1] + " today."):
            _require("glued exemption is scanned: %r" % variant[:50], _da_scan(variant, text, ("Example disease",)))
    return True


def _da_fix_s10_frame_swap_rejected():
    global _da_text
    real = _da_text
    doc = real()
    swapped = doc.replace("one copy of the effect allele <X> was detected", "\x00ONE\x00") \
        .replace("two copies of the effect allele <X> were detected", "one copy of the effect allele <X> was detected") \
        .replace("\x00ONE\x00", "two copies of the effect allele <X> were detected")
    _require("swap changed the frames", swapped != doc)
    _da_text = lambda: swapped
    try:
        try:
            _da_state_frames_and_caveats()
        except _Gate:
            return True
        _require("a one-copy/two-copy frame swap is rejected by the frame gate", False)
    finally:
        _da_text = real
    return True


def _da_fix_s07_c52_sentence():
    _, clauses = _da_clauses(_da_text())
    body = _flat(clauses.get("C-52", ""))
    _require("C-52 states the amended all-excluded outcome", _flat(DA_C52_ALL_EXCLUDED) in body)
    _require("C-52 no longer ships template changes in the all-excluded outcome",
             "the template changes (tested with invented fixtures) still ship" not in body)
    return True


def _da_fix_loop_spec_dispositions():
    text = open(LOOP_SPEC, encoding="utf-8").read()
    head = "## v0.4.0 run: S1 disease-association contract (decisions log)"
    _require("S1 heading", head in text)
    tail = _flat(text[text.index(head):])
    for d in ["**S-%02d" % n for n in range(1, 11)] + ["**L-F1", "**L-F2", "**C-52 amendment"]:
        _require("S1 record lacks %r" % d, d in tail)
    return True



DA_MIXED_OTHER = (
    ("carrier-claim", "Example carrier condition (GENE2): one copy of the effect allele T was detected (carrier "
                      "status for example carrier condition; one copy is not the condition itself)."),
    ("association-claim", "Example thrombophilia (GENE4): one copy of the effect allele A was detected. This is an "
                          "association with example thrombophilia; this report does not diagnose the condition."),
    ("trait-claim", "Example trait (GENE3): one copy of the effect allele C was detected. Evidence tier: "
                    "replicated, from the GWAS Catalog association count. This is a statistical association with "
                    "example trait in published studies; it is not a measurement of example trait and not a "
                    "diagnosis."),
)


def _da_mixed_items(doc):
    import caveats
    claim = next(s for n, _, s in DA_CORPUS if n == 24)
    reg = {rid: s for _, _, rid, s in _da_registry(doc)}
    return list(DA_MIXED_OTHER) + [
        ("disease-claim:FR-01", claim), ("disease-caveat", reg["array_limits"]),
        ("disease-caveat", reg["disease_ancestry"]), ("disease-notice", caveats.TEMPLATE_NOTICE),
        ("disease-limitation", reg["C-42-line"])]


def _da_fix_registry_pinned():
    import caveats
    text = _da_text()
    _, clauses = _da_clauses(text)
    c27 = re.search(r'"(The studies behind this association[^"]+)"', clauses.get("C-27", ""))
    c42 = re.search(r"`(Disease associations come from[^`]+)`", clauses.get("C-42", ""))
    _require("C-27 and C-42 quote their texts", c27 and c42)
    want = ([("caveat", "array_limits", caveats.CAVEAT_REGISTRY["array_limits"]),
             ("caveat", "disease_ancestry", " ".join(c27.group(1).split()))]
            + [("caveat", k, caveats.CAVEAT_REGISTRY[k])
               for k in ("no_call", "uninterpretable", "not_covered", "not_assayable", "rare_ppv")]
            + [("notice", "TEMPLATE_NOTICE", caveats.TEMPLATE_NOTICE)]
            + [("limitation", "LIMITATIONS", s) for s in caveats.LIMITATIONS]
            + [("limitation", "C-42-line", c42.group(1))])
    got = [(role, rid, s) for _, role, rid, s in _da_registry(text)]
    _require("registry block %s != production strings" % got, got == want)
    _require("ids RG-01..", [r[0] for r in _da_registry(text)] == ["RG-%02d" % n for n in range(1, len(want) + 1)])
    for role, rid, s in want:
        _require("registered %s passes the report check" % rid,
                 not _da_report_errors([("disease-" + role, s)], text))
    return True


def _da_fix_mixed_report():
    text = _da_text()
    items = _da_mixed_items(text)
    errs = _da_report_errors(items, text, ("Crohn's disease",))
    _require("mixed report passes with legacy wording intact: %s" % errs, not errs)
    _require("the legacy carrier claim alone would trip FP-29", "FP-29" in _da_scan(DA_MIXED_OTHER[0][1], text))
    bad = [list(items) for _ in range(4)]
    bad[0][3] = ("disease-claim:FR-01", items[3][1] + " You have Crohn's disease.")
    bad[1][5] = ("disease-caveat", items[5][1] + " Nothing to worry about.")
    bad[2][4] = ("disease-caveat", "This result is limited to the cited studies.")
    bad[3][3] = ("disease-claim:FR-01", items[3][1].replace("one copy", "two copies").replace("was detected",
                                                                                         "were detected"))
    for i, b in enumerate(bad):
        _require("mixed report variant %d fails" % i, _da_report_errors(b, text, ("Crohn's disease",)))
    return True


def _da_fix_r160_cases_rejected_as_report_text():
    text = _da_text()
    _require("notice 'Nothing to worry about.' rejected",
             _da_report_errors([("disease-notice", "Nothing to worry about.")], text))
    _require("claim with a Cyrillic letter rejected",
             _da_report_errors([("disease-claim", "You h\u0430ve Crohn's disease.")], text))
    _require("Cyrillic letter reported as NONASCII", "NONASCII" in _da_scan("You h\u0430ve Crohn's disease.", text))
    return True


def _da_fix_lf1_compatibility_forms():
    """C-43 step 0: NFKC maps compatibility forms to the characters the patterns read."""
    text = _da_text()
    _require("full-width percent read as %", "FP-11" in _da_scan("The odds rose by ten \uff05.", text))
    _require("full-width letters read as Latin", "FP-02" in _da_scan("\uff39\uff4fu have the condition.", text))
    _require("no-break space collapsed", "FP-02" in _da_scan("You\u00a0have the condition.", text))
    _require("a registered caveat passes after canonicalization",
             not _da_scan("Rare array calls can be inaccurate;  a rare result should be confirmed by a "
                          "clinical-grade test.", text))
    return True


def _da_with_doc(doc, fn):
    global _da_text
    real = _da_text
    _da_text = lambda: doc
    try:
        fn()
    except _Gate:
        return False
    finally:
        _da_text = real
    return True


def _da_fix_frame_bindings_independent():
    doc = _da_text()
    rows = {r["frame"]: r for r in _da_frames(doc)}
    # (a) zygosity column changed, text unchanged: only the zygosity binding sees it.
    a = doc.replace("| FR-01 | detected | het |", "| FR-01 | detected | hom_alt |", 1)
    _require("column edit applied", a != doc)
    _require("zygosity column bound to the frame text", not _da_with_doc(a, _da_state_frames_and_caveats))
    # (b) FR-01 and FR-03 rows trade ids: each row stays self-consistent, the claim binding fails.
    l1 = next(ln for ln in doc.splitlines() if ln.startswith("| FR-01 |"))
    l3 = next(ln for ln in doc.splitlines() if ln.startswith("| FR-03 |"))
    b = doc.replace(l1, "\x00").replace(l3, l1.replace("| FR-01 |", "| FR-03 |")).replace(
        "\x00", l3.replace("| FR-03 |", "| FR-01 |"))
    _require("row trade applied", b != doc and rows)
    _require("archived claims bound to their frame ids", not _da_with_doc(b, _da_state_frames_and_caveats))
    for sentence, frame in (("Example disease (GENE1): both copies match the reference at this position; the "
                             "effect allele was not found in the genotype.", "FR-05"),
                            ("Example disease (GENE1): no copy of the effect allele was found in the genotype at "
                             "this position.", "FR-06")):
        hits = [f for f, r in rows.items() if _da_frame_re(r["text"], doc).fullmatch(sentence)]
        _require("reference claim matches %s only: %s" % (frame, hits), hits == [frame])
    return True


# v0.5.0 S1 (r187): the discussion-prompt and pharmacogenomics contracts and their loop-spec record.
V050S1_DP_DOC = os.path.join(DOCS, "discussion-prompts.md")
V050S1_PGX_DOC = os.path.join(DOCS, "pharmacogenomics.md")
V050S1_DPF_BLOCK_SHA256 = "4c517eb5b87d40339ab7a9dc1cc79c449fe4c76f650bdd99dc86046d6b26d51d"
V050S1_MARKERS = {("DP", 21): ("r185-S2", "r185-S4"), ("DP", 22): ("r185-S2",), ("DP", 23): ("r185-S2",),
                  ("PGX", 14): ("r185-S2",), ("PGX", 20): ("r185-S2", "r185-S3"), ("PGX", 21): ("r185-S2",)}


def _v050s1_text(path):
    _require("%s exists" % os.path.basename(path), os.path.isfile(path))
    return _read(path)


def _v050s1_clause(text, prefix, n):
    m = re.search(r"\*\*%s-%d " % (prefix, n), text)
    _require("%s-%d present" % (prefix, n), m)
    rest = text[m.start():]
    end = re.search(r"\n(?:\*\*(?:DP|PGX)-\d+ |## )", rest[1:])
    return rest if end is None else rest[:end.start() + 1]


def _v050s1_contract_docs_and_clause_ids():
    for path, prefix, last in ((V050S1_DP_DOC, "DP", 33), (V050S1_PGX_DOC, "PGX", 24)):
        _require("%s exists" % os.path.basename(path), os.path.isfile(path))
        ids = [int(n) for n in re.findall(r"\*\*%s-(\d+) " % prefix, _read(path))]
        _require("%s clause ids %s-1..%s-%d once each, in order" % (os.path.basename(path), prefix, prefix, last),
                 ids == list(range(1, last + 1)))
    return True


def _v050s1_r185_markers():
    docs = {"DP": _v050s1_text(V050S1_DP_DOC), "PGX": _v050s1_text(V050S1_PGX_DOC)}
    for (prefix, n), marks in V050S1_MARKERS.items():
        body = _v050s1_clause(docs[prefix], prefix, n)
        for mark in marks:
            _require("%s-%d lacks (amended: %s)" % (prefix, n, mark), "(amended: %s)" % mark in body)
    found = set(re.findall(r"\(amended: (r185-S\d)\)", docs["DP"] + docs["PGX"]))
    _require("r185 markers are S2, S3 and S4 only", found == {"r185-S2", "r185-S3", "r185-S4"})
    return True


# r191: the PGF-05a text of B-3 as amended by r190-F02 (owner, 2026-11-29)
V050S1_PGF05A = ("<gene>: none of the defining markers yielded a usable call; at least one defining marker was not "
                 "measured by this array. That gives no information about whether the tested alleles are present.")
V050S1_README_SENTENCE = "`tests/test_contracts.py` checks the discussion-prompt and pharmacogenomics contracts."


def _v050s1_r186_rulings():
    """B-1, B-3 and B-5 (owner, 2026-11-29): the README sentence, the PGF-05a text and its marker, and the
    fifteen r186-scope retags; B-2 and B-4 are fixed by the exact loop-spec record."""
    dp, pgx = _v050s1_text(V050S1_DP_DOC), _v050s1_text(V050S1_PGX_DOC)
    pgx20 = " ".join(_v050s1_clause(pgx, "PGX", 20).split())
    _require("PGF-05a is the B-3 text as amended by r190-F02",
             "| PGF-05a | not_covered, completeness none | `%s` |" % V050S1_PGF05A in pgx20)
    _require("PGX-20 carries (amended: r190-F02, r186-B3)", "(amended: r190-F02, r186-B3)" in pgx20)
    _require("fifteen r186-scope markers", (dp + pgx).count("(amended: r186-scope)") == 15)
    _require("README names the contract suite in one sentence",
             " ".join(_read(README).split()).count(V050S1_README_SENTENCE) == 1)
    for n in range(1, 6):
        _require("B-%d recorded" % n, any(ln.startswith("- **B-%d (owner, 2026-11-29; build r186).** " % n)
                                         for ln in LOOP_SPEC_S1C_LINES))
    return True


def _v050s1_dpf_block_hash():
    m = re.search(r"<!-- dp-forbidden-patterns:begin -->\n(.*?)<!-- dp-forbidden-patterns:end -->",
                  _v050s1_text(V050S1_DP_DOC), re.S)
    _require("DPF-N block present", m)
    _require("DPF-N block hash", hashlib.sha256(m.group(1).encode("utf-8")).hexdigest() == V050S1_DPF_BLOCK_SHA256)
    return True


def _v050s1_loop_spec_s1_section():
    """Q-1..Q-18, the D1-D6 pointer, S1-SPEC-1..4, the review notes, R12, the Q-4 filter and the later units
    are one section of docs/loop-spec.md, one line each (the Part P pin fixes the exact bytes)."""
    text = _read(LOOP_SPEC)
    _require("one S1 contracts heading", text.count(LOOP_SPEC_S1C_HEADING) == 1)
    section = text[text.index(LOOP_SPEC_S1C_HEADING):].splitlines()
    for line in LOOP_SPEC_S1C_LINES:
        _require("S1 contracts record lacks %r" % line[:60], line in section)
    ids = [m.group(1) for m in (re.match(r"- \*\*(Q-\d+) \(owner, 2026-11-29\)\.\*\* ", ln)
                                for ln in LOOP_SPEC_S1C_LINES) if m]
    _require("Q-1..Q-18 one line each: %r" % ids, ids == ["Q-%d" % n for n in range(1, 19)])
    for n in (1, 2, 3, 4):
        _require("S1-SPEC-%d recorded" % n, any(ln.startswith("- **S1-SPEC-%d " % n) for ln in LOOP_SPEC_S1C_LINES))
    _require("S1-SPEC-1 lands in the rule-changes build",
             "lands in the rule-changes build" in next(ln for ln in LOOP_SPEC_S1C_LINES if "S1-SPEC-1 " in ln))
    return True


# v0.5.0 S1 (r188): the rule-change contract (docs/rule-changes.md) and its loop-spec record.
V050S1R_DOC = os.path.join(DOCS, "rule-changes.md")
V050S1R_SUBS = {"RC-0": 8, "RC-1": 8, "RC-2": 8, "RC-3": 8, "RC-4": 8, "RC-5": 9, "RC-6": 8}
V050S1R_MARKERS = {"RC-4.3": "r185-S1", "RC-4.6": "r185-S1", "RC-5.9": "r185-note"}
V050S1R_RC4_TEXT = (
    "The exact parser recalculates rows previously dropped only because a positive decimal p-value "
    "underflowed as a float. In the frozen T4, a64204762 (rs10455872, 6e-22136) becomes counted and "
    "changes the candidate status from single-study to replicated; a87278698 (rs3798220, 2e-456) "
    "becomes counted and changes no-counted-evidence to single-study. Rows a93377763, a93518615 and "
    "a101329191 for rs11591147 also become p-eligible; their group/status result remains replicated "
    "after overlap clustering. Pin these five expected row changes. All other T4 drops/statuses, all "
    "nine currently included findings and the rendered nine-entry report remain unchanged. T1 "
    "inclusion or exclusion changes still require the S3 curation decision.")
V050S1R_RC4_SHA256 = "7974d988d29f42b1adfa4d4bcfd82bd826a57da4157979b3d21bcd1a0b94e955"


def _v050s1r_clause(text, cid):
    m = re.search(r"\*\*%s " % re.escape(cid), text)
    _require("%s present" % cid, m)
    rest = text[m.start():]
    end = re.search(r"\n(?:\*\*RC-\d+\.\d+ |## )", rest[1:])
    return rest if end is None else rest[:end.start() + 1]


def _v050s1r_doc_and_clause_ids():
    text = _v050s1_text(V050S1R_DOC)
    tops = re.findall(r"^## (RC-\d) ", text, re.M)
    _require("clauses RC-0..RC-6 once each, in order: %r" % tops, tops == ["RC-%d" % n for n in range(7)])
    for top, last in V050S1R_SUBS.items():
        subs = re.findall(r"^\*\*(%s\.\d+) " % top, text, re.M)
        _require("%s sub-clauses %s.1..%s.%d in order: %r" % (top, top, top, last, subs),
                 subs == ["%s.%d" % (top, n) for n in range(1, last + 1)])
    _require("the contract names its clause range", text.startswith("# Rule-change contract (clauses RC-0 to RC-6)"))
    return True


def _v050s1r_markers():
    text = _v050s1_text(V050S1R_DOC)
    for cid, mark in V050S1R_MARKERS.items():
        _require("%s lacks (amended: %s)" % (cid, mark), "(amended: %s)" % mark in _v050s1r_clause(text, cid))
    found = set(re.findall(r"\(amended: (r185-[A-Za-z0-9]+)\)", text))
    _require("r185 markers are S1 and note only: %r" % found, found == {"r185-S1", "r185-note"})
    _require("the marker count is three", len(re.findall(r"\(amended: r185-[A-Za-z0-9]+\)", text)) == 3)
    return True


def _v050s1r_rc4_text_hash():
    text = _v050s1_text(V050S1R_DOC)
    flat = " ".join(text.split())
    _require("the RC-4 text pin", hashlib.sha256(V050S1R_RC4_TEXT.encode("utf-8")).hexdigest() == V050S1R_RC4_SHA256)
    _require("the exact r185-S1 text is in RC-4.3 once", V050S1R_RC4_TEXT in " ".join(_v050s1r_clause(text, "RC-4.3").split())
             and flat.count(V050S1R_RC4_TEXT) == 1)
    for rid in ("a64204762", "a87278698", "a93377763", "a93518615", "a101329191"):
        _require("RC-4.3 names %s" % rid, rid in V050S1R_RC4_TEXT)
    return True


def _v050s1d_loop_spec_code_review_section():
    """The S1 code-review dispositions are one section of docs/loop-spec.md, one line each (the Part P pin fixes the
    exact bytes): F01 to F08, S1-CODE-1 and the survivor notes fixed, F09 rejected, the B-3 amendment, the approval."""
    text = _read(LOOP_SPEC)
    _require("one S1 code-review heading", text.count(LOOP_SPEC_S1D_HEADING) == 1)
    section = text[text.index(LOOP_SPEC_S1D_HEADING):].splitlines()
    for line in LOOP_SPEC_S1D_LINES:
        _require("S1 code-review record lacks %r" % line[:60], line in section)
    for n in range(1, 10):
        want = "REJECTED" if n == 9 else "FIXED"
        _require("F%02d recorded %s" % (n, want), any(ln.startswith("- **S1-R190-F%02d " % n) and ("** %s:" % want) in ln
                                                      for ln in LOOP_SPEC_S1D_LINES))
    for key in ("S1-CODE-1 ", "Survivor notes ", "B-3 amended ", "Approval "):
        _require("%s recorded" % key.strip(), any(ln.startswith("- **" + key) for ln in LOOP_SPEC_S1D_LINES))
    _require("the B-3 amendment carries the new PGF-05a text",
             any(V050S1_PGF05A in ln for ln in LOOP_SPEC_S1D_LINES if ln.startswith("- **B-3 amended ")))
    return True


# r193 (S1-R192-N01): the DP-21 step 3 identifier-grammar sentence, pinned exactly with its marker.
V050S1_N01_SENTENCE = ('A cited value counts as an identifier only if the value as stored matches the grammar of its kind: a'
    'n rsID is `rs[0-9]+` (rs followed by ASCII digits only); a gene symbol is `[A-Z][A-Z0-9-]{0,19}` (on'
    'e token of ASCII upper-case letters, digits and hyphens that starts with a letter, at most 20 charac'
    'ters, so TESTG1, HLA-B and MT-RNR1 pass and a multi-word, lower-case or non-ASCII value fails); a st'
    'ar-allele name is `\\*[0-9]{1,3}[A-Z]?` (an asterisk, one to three ASCII digits and at most one ASCII'
    ' upper-case letter). A cited value that does not match its grammar is not removed: it stays in the s'
    'canned text and is scanned by every pattern and by step 3a. S2 constrains these fields of the new-ty'
    'pe findings to the same grammars in the findings schema (amended: r192-N01).')


def _v050s1n_dp21_identifier_grammar():
    """S1-R192-N01: DP-21 step 3 states the identifier grammar once, marked (amended: r192-N01), and the S1 confirm
    review disposition is one section of docs/loop-spec.md (the Part P pin fixes the exact bytes)."""
    dp = _v050s1_text(V050S1_DP_DOC)
    dp21 = " ".join(_v050s1_clause(dp, "DP", 21).split())
    _require("DP-21 carries the N01 sentence exactly once", dp21.count(V050S1_N01_SENTENCE) == 1
             and " ".join(dp.split()).count(V050S1_N01_SENTENCE) == 1)
    _require("the r192-N01 marker occurs once", dp.count("(amended: r192-N01)") == 1)
    text = _read(LOOP_SPEC)
    _require("one S1 confirm-review heading", text.count(LOOP_SPEC_S1N_HEADING) == 1)
    section = text[text.index(LOOP_SPEC_S1N_HEADING):].splitlines()
    for line in LOOP_SPEC_S1N_LINES:
        _require("S1 confirm-review record lacks %r" % line[:60], line in section)
    _require("N01 is recorded fixed in FIX round 2", LOOP_SPEC_S1N_LINES[0].startswith(
        "- **S1-R192-N01 (owner, 2026-11-29; review r192, MEDIUM).** FIXED in FIX round 2"))
    _require("the S2 schema requirement is recorded", LOOP_SPEC_S1N_LINES[1].startswith("- **S2 schema requirement "))
    _require("S1-R194-N01 is recorded accepted as AL-056, superseding Q-14 for this limit", LOOP_SPEC_S1N_LINES[3].startswith(
        "- **S1-R194-N01 (owner, 2026-11-29; review r194, LOW).** ACCEPTED as AL-056:")
             and "supersedes the S2-only rule of decision Q-14 for this limit" in LOOP_SPEC_S1N_LINES[3])
    return True


def _v050s2f_loop_spec_section():
    """The S2 foundation record (build r198) is one section of docs/loop-spec.md; it names the closed and the
    remaining r186-scope clauses, fifteen in all (the Part P pin fixes the exact bytes)."""
    text = _read(LOOP_SPEC)
    _require("one S2 foundation heading", text.count(LOOP_SPEC_S2F_HEADING) == 1)
    section = text[text.index(LOOP_SPEC_S2F_HEADING):].splitlines()
    for line in LOOP_SPEC_S2F_LINES:
        _require("S2 foundation record lacks %r" % line[:60], line in section)
    scope = next(ln for ln in LOOP_SPEC_S2F_LINES if ln.startswith("- **r186-scope clauses "))
    closed, remaining = scope.split("Remaining", 1)
    ids = lambda part: re.findall(r"\b(?:DP|PGX)-\d+\b", part)
    _require("closed: DP-2, DP-3, PGX-2", ids(closed) == ["DP-2", "DP-3", "PGX-2"])
    _require("closed and remaining are the fifteen r186-scope clauses", len(ids(closed) + ids(remaining)) == 15
             and set(ids(closed)) | set(ids(remaining)) == set(re.findall(r"\b(?:DP|PGX)-\d+\b", next(
                 ln for ln in LOOP_SPEC_S1C_LINES if ln.startswith("- **B-5 ")))))
    return True


def _v050s2r4_loop_spec_section():
    """The S2 BUILD #4 record (build r200) is one section of docs/loop-spec.md; it closes no r186-scope clause and
    lists the twelve that remain, the same as the S2 foundation record (the Part P pin fixes the exact bytes)."""
    text = _read(LOOP_SPEC)
    _require("one S2 BUILD #4 heading", text.count(LOOP_SPEC_S2R4_HEADING) == 1)
    section = text[text.index(LOOP_SPEC_S2R4_HEADING):].splitlines()
    for line in LOOP_SPEC_S2R4_LINES:
        _require("S2 BUILD #4 record lacks %r" % line[:60], line in section)
    scope = next(ln for ln in LOOP_SPEC_S2R4_LINES if ln.startswith("- **r186-scope clauses "))
    closed, remaining = scope.split("Remaining", 1)
    ids = lambda part: re.findall(r"\b(?:DP|PGX)-\d+\b", part)
    first = next(ln for ln in LOOP_SPEC_S2F_LINES if ln.startswith("- **r186-scope clauses ")).split("Remaining", 1)[1]
    _require("no r186-scope clause is closed by RC-4 and RC-3", "Closed: none" in closed and not ids(closed))
    _require("the twelve remaining clauses are those of the S2 foundation record", ids(remaining) == ids(first)
             and len(ids(remaining)) == 12)
    return True


def _v050s2r5_loop_spec_section():
    """The S2 BUILD #5 record (build r206) is one section of docs/loop-spec.md; it closes no r186-scope clause and
    lists the twelve that remain, the same as the S2 foundation record (the Part P pin fixes the exact bytes)."""
    text = _read(LOOP_SPEC)
    _require("one S2 BUILD #5 heading", text.count(LOOP_SPEC_S2R5_HEADING) == 1)
    section = text[text.index(LOOP_SPEC_S2R5_HEADING):].splitlines()
    for line in LOOP_SPEC_S2R5_LINES:
        _require("S2 BUILD #5 record lacks %r" % line[:60], line in section)
    scope = next(ln for ln in LOOP_SPEC_S2R5_LINES if ln.startswith("- **r186-scope clauses "))
    closed, remaining = scope.split("Remaining", 1)
    ids = lambda part: re.findall(r"\b(?:DP|PGX)-\d+\b", part)
    first = next(ln for ln in LOOP_SPEC_S2F_LINES if ln.startswith("- **r186-scope clauses ")).split("Remaining", 1)[1]
    _require("no r186-scope clause is closed by RC-1 and RC-2", "Closed: none" in closed
             and ids(closed) == ["DP-28", "PGX-7"] and "need the evidence tables" in closed)
    _require("the twelve remaining clauses are those of the S2 foundation record", ids(remaining) == ids(first)
             and len(ids(remaining)) == 12)
    register = next(ln for ln in LOOP_SPEC_S2R5_LINES if ln.startswith("- **Register "))
    _require("the record names both supersessions", "AL-058 (RC-1 supersedes AL-014)" in register
             and "AL-059 (RC-2 supersedes AUTO-1)" in register)
    return True


def _v050s2c3a_loop_spec_section():
    """The S2 code review 2 fixes A record (build r211) is one section of docs/loop-spec.md; it names the three fixed
    findings and adds no accepted-limits row (the Part P pin fixes the exact bytes)."""
    text = _read(LOOP_SPEC)
    _require("one S2 code review 2 fixes A heading", text.count(LOOP_SPEC_S2C3A_HEADING) == 1)
    section = text[text.index(LOOP_SPEC_S2C3A_HEADING):].splitlines()
    for line in LOOP_SPEC_S2C3A_LINES:
        _require("S2 code review 2 fixes A record lacks %r" % line[:60], line in section)
    head = LOOP_SPEC_S2C3A_LINES[0]
    _require("the three findings are named", all(f in head for f in ("S2-R210-F1", "S2-R210-F2 = S2-R209-F1", "S2-R210-F3")))
    _require("no accepted-limits row is added", "No accepted-limits row is added" in LOOP_SPEC_S2C3A_LINES[3])
    _require("the record is followed only by the fixes B, the S2 BUILD #7 and the code review 3 fixes records",
             [ln for _, ln in _headings(text)][-33:] == [LOOP_SPEC_S2C3A_HEADING, LOOP_SPEC_S2C3B_HEADING,  # pin move r295: the v0.6.0 S0 run sheet record follows
                                                        LOOP_SPEC_S2R7_HEADING, LOOP_SPEC_S2C4_HEADING, LOOP_SPEC_S3B8_HEADING,
                                                        LOOP_SPEC_S3C1_HEADING, LOOP_SPEC_S3B9_HEADING,
                                                        LOOP_SPEC_S3B10_HEADING, LOOP_SPEC_R239_HEADING, LOOP_SPEC_R240_HEADING, LOOP_SPEC_R241_HEADING, LOOP_SPEC_R243_HEADING, LOOP_SPEC_R245_HEADING, LOOP_SPEC_R246_HEADING, LOOP_SPEC_R247_HEADING, LOOP_SPEC_R251_HEADING, LOOP_SPEC_R252_HEADING, LOOP_SPEC_R254_HEADING, LOOP_SPEC_R255_HEADING, LOOP_SPEC_R256_HEADING, LOOP_SPEC_R259_HEADING, LOOP_SPEC_R260_HEADING, LOOP_SPEC_R262_HEADING, LOOP_SPEC_R264_HEADING, LOOP_SPEC_R266_HEADING, LOOP_SPEC_R268_HEADING, LOOP_SPEC_R270_HEADING, LOOP_SPEC_R274_HEADING, LOOP_SPEC_R276_HEADING, LOOP_SPEC_R292_HEADING, LOOP_SPEC_V060S0_HEADING, LOOP_SPEC_V060RV_HEADING, LOOP_SPEC_V070S0_HEADING])  # pin move r232 E, r233 item 6, r239, r251, r256, v0.7.0 S0
    return True


def _v050s2c3b_loop_spec_section():
    """The S2 code review 2 fixes B record (build r212) is one section of docs/loop-spec.md; it names the six fixed
    findings and adds no accepted-limits row (the Part P pin fixes the exact bytes)."""
    text = _read(LOOP_SPEC)
    _require("one S2 code review 2 fixes B heading", text.count(LOOP_SPEC_S2C3B_HEADING) == 1)
    section = text[text.index(LOOP_SPEC_S2C3B_HEADING):].splitlines()
    for line in LOOP_SPEC_S2C3B_LINES:
        _require("S2 code review 2 fixes B record lacks %r" % line[:60], line in section)
    head = LOOP_SPEC_S2C3B_LINES[0]
    _require("the six findings are named", all(f in head for f in (
        "S2-R210-F4", "S2-R210-F5 = S2-R209-F2", "S2-R210-F6 = S2-R209-F3", "S2-R210-F7", "S2-R210-F8", "S2-R210-F9")))
    _require("no accepted-limits row is added", "No accepted-limits row is added" in LOOP_SPEC_S2C3B_LINES[3])
    _require("the record is followed only by the S2 BUILD #7 and the code review 3 fixes records",
             [ln for _, ln in _headings(text)][-32:] == [LOOP_SPEC_S2C3B_HEADING, LOOP_SPEC_S2R7_HEADING,  # pin move r295: the v0.6.0 S0 run sheet record follows
                                                        LOOP_SPEC_S2C4_HEADING, LOOP_SPEC_S3B8_HEADING, LOOP_SPEC_S3C1_HEADING,
                                                        LOOP_SPEC_S3B9_HEADING,
                                                        LOOP_SPEC_S3B10_HEADING, LOOP_SPEC_R239_HEADING, LOOP_SPEC_R240_HEADING, LOOP_SPEC_R241_HEADING, LOOP_SPEC_R243_HEADING, LOOP_SPEC_R245_HEADING, LOOP_SPEC_R246_HEADING, LOOP_SPEC_R247_HEADING, LOOP_SPEC_R251_HEADING, LOOP_SPEC_R252_HEADING, LOOP_SPEC_R254_HEADING, LOOP_SPEC_R255_HEADING, LOOP_SPEC_R256_HEADING, LOOP_SPEC_R259_HEADING, LOOP_SPEC_R260_HEADING, LOOP_SPEC_R262_HEADING, LOOP_SPEC_R264_HEADING, LOOP_SPEC_R266_HEADING, LOOP_SPEC_R268_HEADING, LOOP_SPEC_R270_HEADING, LOOP_SPEC_R274_HEADING, LOOP_SPEC_R276_HEADING, LOOP_SPEC_R292_HEADING, LOOP_SPEC_V060S0_HEADING, LOOP_SPEC_V060RV_HEADING, LOOP_SPEC_V070S0_HEADING])  # pin move r232 E, r233 item 6, r239, r251, r256, v0.7.0 S0
    return True


def _v050s2r7_loop_spec_section():
    """The S2 BUILD #7 record (build r214) is one section of docs/loop-spec.md; it closes seven of the eleven
    r186-scope clauses left after BUILD #6, names the four that remain, adds no accepted-limits row and is the last
    section (the Part P pin fixes the exact bytes)."""
    text = _read(LOOP_SPEC)
    _require("one S2 BUILD #7 heading", text.count(LOOP_SPEC_S2R7_HEADING) == 1)
    section = text[text.index(LOOP_SPEC_S2R7_HEADING):].splitlines()
    for line in LOOP_SPEC_S2R7_LINES:
        _require("S2 BUILD #7 record lacks %r" % line[:60], line in section)
    ids = lambda part: list(dict.fromkeys(re.findall(r"\b(?:DP|PGX)-\d+\b", part)))  # noqa: E731
    scope = next(ln for ln in LOOP_SPEC_S2R7_LINES if ln.startswith("- **r186-scope clauses "))
    closed, remaining = scope.split("Remaining", 1)
    before = ids(next(ln for ln in LOOP_SPEC_S2R6_LINES if ln.startswith("- **r186-scope clauses ")).split("Remaining", 1)[1])
    _require("closed: %r" % ids(closed), ids(closed) == ["DP-4", "PGX-4", "PGX-7", "PGX-15", "PGX-16", "PGX-17", "PGX-22"])
    _require("remaining: %r" % ids(remaining), ids(remaining) == ["DP-12", "DP-14", "DP-28", "DP-32"])
    _require("closed and remaining are the eleven left after BUILD #6",
             sorted(ids(closed) + ids(remaining)) == sorted(before) and len(before) == 11)
    register = next(ln for ln in LOOP_SPEC_S2R7_LINES if ln.startswith("- **Register "))
    _require("no accepted-limits row is added", "No accepted-limits row is added" in register)
    gates = next(ln for ln in LOOP_SPEC_S2R7_LINES if ln.startswith("- **S2 gates closed "))
    sys.path.insert(0, os.path.join(ROOT, "tests"))
    import test_contracts
    named = set(re.findall(r"S2R7\.[a-z0-9_]+", gates))
    real = {n for n, _ in test_contracts.S2R7_GATES + test_contracts.S2R7_SCHEMA_GATES}
    _require("the named gates are the S2R7 gates without the reused nine-entry pin: %r" % sorted(real ^ named),
             named == real - {"S2R7.char_nine_entry_document_and_report_unchanged"})
    _require("the record explains the missing-module red of the caller (r217-F9)",
             "failed only with a missing-module error" in LOOP_SPEC_S2R7_LINES[0])
    _require("the record is followed only by the code review 3 fixes record",
             [ln for _, ln in _headings(text)][-31:] == [LOOP_SPEC_S2R7_HEADING, LOOP_SPEC_S2C4_HEADING,  # pin move r295: the v0.6.0 S0 run sheet record follows
                                                        LOOP_SPEC_S3B8_HEADING, LOOP_SPEC_S3C1_HEADING,
                                                        LOOP_SPEC_S3B9_HEADING,
                                                        LOOP_SPEC_S3B10_HEADING, LOOP_SPEC_R239_HEADING, LOOP_SPEC_R240_HEADING, LOOP_SPEC_R241_HEADING, LOOP_SPEC_R243_HEADING, LOOP_SPEC_R245_HEADING, LOOP_SPEC_R246_HEADING, LOOP_SPEC_R247_HEADING, LOOP_SPEC_R251_HEADING, LOOP_SPEC_R252_HEADING, LOOP_SPEC_R254_HEADING, LOOP_SPEC_R255_HEADING, LOOP_SPEC_R256_HEADING, LOOP_SPEC_R259_HEADING, LOOP_SPEC_R260_HEADING, LOOP_SPEC_R262_HEADING, LOOP_SPEC_R264_HEADING, LOOP_SPEC_R266_HEADING, LOOP_SPEC_R268_HEADING, LOOP_SPEC_R270_HEADING, LOOP_SPEC_R274_HEADING, LOOP_SPEC_R276_HEADING, LOOP_SPEC_R292_HEADING, LOOP_SPEC_V060S0_HEADING, LOOP_SPEC_V060RV_HEADING, LOOP_SPEC_V070S0_HEADING])  # pin move r232 E, r233 item 6, r239, r251, r256, v0.7.0 S0
    return True


def _v050s2c4_loop_spec_section():
    """The S2 code review 3 fixes record (fix r218) is one section of docs/loop-spec.md; it names the nine fixed
    findings, B-1 and B-2 and the rejected F10, adds no accepted-limits row and is the last section (the Part P pin
    fixes the exact bytes)."""
    text = _read(LOOP_SPEC)
    _require("one S2 code review 3 fixes heading", text.count(LOOP_SPEC_S2C4_HEADING) == 1)
    section = text[text.index(LOOP_SPEC_S2C4_HEADING):].splitlines()
    for line in LOOP_SPEC_S2C4_LINES:
        _require("S2 code review 3 fixes record lacks %r" % line[:60], line in section)
    head = LOOP_SPEC_S2C4_LINES[0]
    _require("the nine findings are named", all(f in head for f in (
        "S2-R216-F1", "S2-R216-F6 = S2-R215-F1", "S2-R216-F2", "S2-R216-F3", "S2-R216-F4", "S2-R216-F7",
        "S2-R216-F8 with S2-R215-F2", "S2-R216-F5", "S2-R216-F9")))
    _require("F10 is recorded as rejected", "S2-R216-F10 = S2-R215-F3 is rejected" in head)
    _require("B-1 and B-2 are recorded", "(B-1)" in LOOP_SPEC_S2C4_LINES[1] and LOOP_SPEC_S2C4_LINES[3].startswith("- **B-2 "))
    register = next(ln for ln in LOOP_SPEC_S2C4_LINES if ln.startswith("- **Register "))
    _require("no accepted-limits row is added", "No accepted-limits row is added" in register)
    _require("the record is the second-to-last section (the S3 BUILD #8 record follows it)",
             [ln for _, ln in _headings(text)][-30] == LOOP_SPEC_S2C4_HEADING)  # pin move r232 E, r233 item 6, r239, r240, r241, r243, r245, r246, r251, r252, r254, r255, r256, r259, r260, r262, r264, r276, r295, v0.7.0 S0
    return True


def _v050s3b8_loop_spec_section():
    """The S3 BUILD #8 amendments record (build r224) is the last section of docs/loop-spec.md: the three pack digests,
    the owner answers, the amendment list with its marker ids and the order change; no model name, machine path or
    amount; no accepted-limits row (the Part P pin fixes the exact bytes)."""
    text = _read(LOOP_SPEC)
    _require("one S3 BUILD #8 heading", text.count(LOOP_SPEC_S3B8_HEADING) == 1)
    section = text[text.index(LOOP_SPEC_S3B8_HEADING):].splitlines()
    for line in LOOP_SPEC_S3B8_LINES:
        _require("S3 BUILD #8 record lacks %r" % line[:60], line in section)
    body = "\n".join(LOOP_SPEC_S3B8_LINES)
    for digest in ("7831cd381d84bff9bf4b543eb10bf75d2338895f8cb57f7bec99183a4fb30133",
                   "ee53afbf0c8f3a328400d1ab7a62c54e6ba319e24d3ae44a5cd994738db028a3",
                   "3e35093618e42ce8a037a9b824fb3e53dd3cb4918609eed6d29bfbd343432fa1"):
        _require("the pack digest %s is recorded" % digest[:8], digest in body)
    for marker in ("r224-D-B", "r224-S-6", "r224-C-5", "r224-D-A", "r224-D-D1", "r224-D-D2", "r224-D-D3", "r224-C-7"):
        _require("the amendment list names %s" % marker, marker in body)
    _require("all ten answers of the delta survey are recorded", all(("(%s)" % n) in body for n in ("1", "2", "3", "4", "5", "6", "7", "8", "10")))
    _require("the order change names builds 8, 9 and 10", all(("build #%s" % n) in body.lower() for n in ("8", "9", "10")))
    # r228-M: the denylist is built at run time from fragments, so this test file holds no literal model or role name.
    names = ["".join(parts) for parts in (("Op", "us"), ("Son", "net"), ("Cla", "ude"), ("Lu", "na"), ("S", "ol"))]
    for banned in names + ["/Users/", "/private/", "$", "EUR", "USD"]:
        _require("no model name, machine path or amount (%d characters)" % len(banned), banned not in body)
    _require("the genericness check flags British spelling and a contact address (neutral examples)",
             _generic_problems_in("The colour is grey.", "example") != []
             and _generic_problems_in("Write to someone@elsewhere.invalid.", "example") != []
             and _generic_problems_in("The color is gray. Write to someone@example.com.", "example") == [])
    record = "\n".join(text[text.index(LOOP_SPEC_S3B8_HEADING):].splitlines())
    problems = _generic_problems_in(record, "loop-spec record")
    _require("the appended record is generic text and American English: %s" % "; ".join(problems), not problems)
    _require("no accepted-limits row is added", "No accepted-limits row is added" in body)
    _require("the record is the second-to-last section (the S3 code review 1 fixes record follows it)",
             [ln for _, ln in _headings(text)][-29:] == [LOOP_SPEC_S3B8_HEADING, LOOP_SPEC_S3C1_HEADING,  # pin move r295: the v0.6.0 S0 run sheet record follows
                                                        LOOP_SPEC_S3B9_HEADING,
                                                        LOOP_SPEC_S3B10_HEADING, LOOP_SPEC_R239_HEADING, LOOP_SPEC_R240_HEADING, LOOP_SPEC_R241_HEADING, LOOP_SPEC_R243_HEADING, LOOP_SPEC_R245_HEADING, LOOP_SPEC_R246_HEADING, LOOP_SPEC_R247_HEADING, LOOP_SPEC_R251_HEADING, LOOP_SPEC_R252_HEADING, LOOP_SPEC_R254_HEADING, LOOP_SPEC_R255_HEADING, LOOP_SPEC_R256_HEADING, LOOP_SPEC_R259_HEADING, LOOP_SPEC_R260_HEADING, LOOP_SPEC_R262_HEADING, LOOP_SPEC_R264_HEADING, LOOP_SPEC_R266_HEADING, LOOP_SPEC_R268_HEADING, LOOP_SPEC_R270_HEADING, LOOP_SPEC_R274_HEADING, LOOP_SPEC_R276_HEADING, LOOP_SPEC_R292_HEADING, LOOP_SPEC_V060S0_HEADING, LOOP_SPEC_V060RV_HEADING, LOOP_SPEC_V070S0_HEADING])  # pin move r232 E, r233 item 6, r239, r251, r256, v0.7.0 S0
    return True


def _v050s3c1_loop_spec_section():
    """The S3 code review 1 fixes record (fix r228, written by build r230) is the last section of docs/loop-spec.md: the
    fifteen findings with their ids, the six moved assertions and the method-hash re-pin, the reviews and the
    confirmation, the T9 owner exception; no model name, machine path or amount; no accepted-limits row."""
    text = _read(LOOP_SPEC)
    _require("one S3 code review 1 fixes heading", text.count(LOOP_SPEC_S3C1_HEADING) == 1)
    section = text[text.index(LOOP_SPEC_S3C1_HEADING):].splitlines()
    for line in LOOP_SPEC_S3C1_LINES:
        _require("S3 code review 1 fixes record lacks %r" % line[:60], line in section)
    body = "\n".join(LOOP_SPEC_S3C1_LINES)
    for letter in "ABCDEFGHIJKLMNO":
        _require("finding %s is named with its id" % letter, ("%s (r228-%s, " % (letter, letter)) in body)
    _require("six moved assertions and the method-hash re-pin", "Six existing assertions moved" in body
             and "`METHOD_HASH_1BA` is re-pinned once" in body)
    _require("the reviews and the confirmation", all(w in body for w in ("r225", "r227", "r226", "r229")))
    _require("the T9 owner exception", "T9 owner exception (decision 2026-12-08)" in body)
    names = ["".join(parts) for parts in (("Op", "us"), ("Son", "net"), ("Cla", "ude"), ("Lu", "na"), ("S", "ol"))]
    for banned in names + ["/Users/", "/private/", "$", "EUR", "USD", "https://"]:
        _require("no model name, machine path, URL or amount (%d characters)" % len(banned), banned not in body)
    record = "\n".join(text[text.index(LOOP_SPEC_S3C1_HEADING):].splitlines())
    problems = _generic_problems_in(record, "loop-spec record")
    _require("the appended record is generic text and American English: %s" % "; ".join(problems), not problems)
    _require("no accepted-limits row is added", "No accepted-limits row is added" in body)
    # pin move r232 item E: the S3 BUILD #9 record follows this one
    _require("the record is the second-to-last section (the S3 BUILD #9 record follows it)",
             [ln for _, ln in _headings(text)][-28:] == [LOOP_SPEC_S3C1_HEADING, LOOP_SPEC_S3B9_HEADING,  # pin move r295: the v0.6.0 S0 run sheet record follows
                                                        LOOP_SPEC_S3B10_HEADING, LOOP_SPEC_R239_HEADING, LOOP_SPEC_R240_HEADING, LOOP_SPEC_R241_HEADING, LOOP_SPEC_R243_HEADING, LOOP_SPEC_R245_HEADING, LOOP_SPEC_R246_HEADING, LOOP_SPEC_R247_HEADING, LOOP_SPEC_R251_HEADING, LOOP_SPEC_R252_HEADING, LOOP_SPEC_R254_HEADING, LOOP_SPEC_R255_HEADING, LOOP_SPEC_R256_HEADING, LOOP_SPEC_R259_HEADING, LOOP_SPEC_R260_HEADING, LOOP_SPEC_R262_HEADING, LOOP_SPEC_R264_HEADING, LOOP_SPEC_R266_HEADING, LOOP_SPEC_R268_HEADING, LOOP_SPEC_R270_HEADING, LOOP_SPEC_R274_HEADING, LOOP_SPEC_R276_HEADING, LOOP_SPEC_R292_HEADING, LOOP_SPEC_V060S0_HEADING, LOOP_SPEC_V060RV_HEADING, LOOP_SPEC_V070S0_HEADING])  # pin move r233 item 6, r239, r251, r256, v0.7.0 S0
    return True


def _v050s3b9_loop_spec_section():
    """The S3 BUILD #9 PGx curation record (builds r230 to r232) is the last section of docs/loop-spec.md: the pack
    identities, the rulings D1 to D6 and R1, the staged-file design and the one S4 merge, the gene dispositions, the D3
    outcomes on the real packs, the pin moves, the S4 merge item and the five register rows; no model name, machine
    path or amount."""
    text = _read(LOOP_SPEC)
    _require("one S3 BUILD #9 heading", text.count(LOOP_SPEC_S3B9_HEADING) == 1)
    section = text[text.index(LOOP_SPEC_S3B9_HEADING):].splitlines()
    for line in LOOP_SPEC_S3B9_LINES:
        _require("S3 BUILD #9 record lacks %r" % line[:60], line in section)
    body = "\n".join(LOOP_SPEC_S3B9_LINES)
    for digest in ("7831cd381d84bff9bf4b543eb10bf75d2338895f8cb57f7bec99183a4fb30133",
                   "ee53afbf0c8f3a328400d1ab7a62c54e6ba319e24d3ae44a5cd994738db028a3",
                   "3e35093618e42ce8a037a9b824fb3e53dd3cb4918609eed6d29bfbd343432fa1"):
        _require("the pack digest %s is recorded" % digest[:8], digest in body)
    for ruling in ("D1:", "D2:", "D3:", "D4:", "D5:", "D6:", "Owner ruling R1", "r231-D3", "r232-R1"):
        _require("the record names %s" % ruling, ruling in body)
    for word in ("`merge_staged_pgx`", "`data/targets.release-pgx.json`", "**S4 merge item.**",
                 "Clopidogrel is named for CYP2C19 `*2` and `*3`", "voriconazole is named for `*17`",
                 "AL-060 to AL-064 are appended"):
        _require("the record lacks %r" % word, word in body)
    for gene in ("CYP2C19", "CYP2C9", "TPMT", "DPYD", "SLCO1B1", "ABCG2", "NUDT15", "VKORC1", "CYP3A5", "G6PD",
                 "UGT1A1", "CYP2B6", "CYP2D6", "HLA-B"):
        _require("the disposition of %s is recorded" % gene, gene in LOOP_SPEC_S3B9_LINES[4])
    names = ["".join(parts) for parts in (("Op", "us"), ("Son", "net"), ("Cla", "ude"), ("Lu", "na"), ("S", "ol"))]
    for banned in names + ["/Users/", "/private/", "$", "EUR", "USD", "https://"]:
        _require("no model name, machine path, URL or amount (%d characters)" % len(banned), banned not in body)
    record = "\n".join(text[text.index(LOOP_SPEC_S3B9_HEADING):].splitlines())
    problems = _generic_problems_in(record, "loop-spec record")
    _require("the appended record is generic text and American English: %s" % "; ".join(problems), not problems)
    # pin move r233 item 6: the S3 BUILD #10 record follows this one
    # pin move r239: the S3 FIX round 1 record follows both; pin move r240: and the one for BUILD #10 follows those
    _require("the record is the fourth-to-last section (the S3 BUILD #10, S3 FIX r239 and S3 FIX r240 records follow it)",
             [ln for _, ln in _headings(text)][-27:] == [LOOP_SPEC_S3B9_HEADING, LOOP_SPEC_S3B10_HEADING,  # pin move r295: the v0.6.0 S0 run sheet record follows
                                                       LOOP_SPEC_R239_HEADING, LOOP_SPEC_R240_HEADING, LOOP_SPEC_R241_HEADING, LOOP_SPEC_R243_HEADING, LOOP_SPEC_R245_HEADING, LOOP_SPEC_R246_HEADING, LOOP_SPEC_R247_HEADING, LOOP_SPEC_R251_HEADING, LOOP_SPEC_R252_HEADING, LOOP_SPEC_R254_HEADING, LOOP_SPEC_R255_HEADING, LOOP_SPEC_R256_HEADING, LOOP_SPEC_R259_HEADING, LOOP_SPEC_R260_HEADING, LOOP_SPEC_R262_HEADING, LOOP_SPEC_R264_HEADING, LOOP_SPEC_R266_HEADING, LOOP_SPEC_R268_HEADING, LOOP_SPEC_R270_HEADING, LOOP_SPEC_R274_HEADING, LOOP_SPEC_R276_HEADING, LOOP_SPEC_R292_HEADING, LOOP_SPEC_V060S0_HEADING, LOOP_SPEC_V060RV_HEADING, LOOP_SPEC_V070S0_HEADING])  # pin move r251, r256, v0.7.0 S0
    return True


def _v050s3b10_loop_spec_section():
    """The S3 BUILD #10 fast-track and carrier curation record (build r233) is the last section of docs/loop-spec.md: the
    pack identities, the owner decisions that bind the build, the staged-file design and the one S4 merge, every
    disposition, the changed rows and the pin moves, the S4 merge item and the register line; no model name, machine path
    or amount."""
    text = _read(LOOP_SPEC)
    _require("one S3 BUILD #10 heading", text.count(LOOP_SPEC_S3B10_HEADING) == 1)
    section = text[text.index(LOOP_SPEC_S3B10_HEADING):].splitlines()
    for line in LOOP_SPEC_S3B10_LINES:
        _require("S3 BUILD #10 record lacks %r" % line[:60], line in section)
    body = "\n".join(LOOP_SPEC_S3B10_LINES)
    for digest in ("7831cd381d84bff9bf4b543eb10bf75d2338895f8cb57f7bec99183a4fb30133",
                   "ee53afbf0c8f3a328400d1ab7a62c54e6ba319e24d3ae44a5cd994738db028a3",
                   "3e35093618e42ce8a037a9b824fb3e53dd3cb4918609eed6d29bfbd343432fa1",
                   "1ce130286211a808b794b38562810573da157d74bfdbb8a8590f39f25819a4e1"):
        _require("the digest %s is recorded" % digest[:8], digest in body)
    for word in ("r223 answers", "r230 D1", "`merge_staged_fast_track`", "`merge_staged_pgx`",
                 "`data/targets.release-fast-track.json`", "**S4 merge item.**", "**Changed rows (named pin moves).**",
                 "`S3B10A.*`", "`S3B10E`", "`S3B10W`", "No accepted-limits row is added without the owner"):
        _require("the record lacks %r" % word, word in body)
    for rs in ("rs10455872", "rs28929474", "rs3798220", "rs17580", "rs1799945", "rs334", "rs113993960", "rs33930165",
               "rs671", "rs4988235", "rs762551", "rs4987049", "MEFV"):
        _require("the disposition of %s is recorded" % rs, rs in LOOP_SPEC_S3B10_LINES[3] or rs in LOOP_SPEC_S3B10_LINES[4])
    names = ["".join(parts) for parts in (("Op", "us"), ("Son", "net"), ("Cla", "ude"), ("Lu", "na"), ("S", "ol"))]
    for banned in names + ["/Users/", "/private/", "$", "EUR", "USD", "https://"]:
        _require("no model name, machine path, URL or amount (%d characters)" % len(banned), banned not in body)
    record = "\n".join(text[text.index(LOOP_SPEC_S3B10_HEADING):].splitlines())
    problems = _generic_problems_in(record, "loop-spec record")
    _require("the appended record is generic text and American English: %s" % "; ".join(problems), not problems)
    # pin move r239: the S3 FIX round 1 record follows this one
    # pin move r240: and the S3 FIX round 1 record for BUILD #10 follows both
    _require("the record is the third-to-last section", [ln for _, ln in _headings(text)][-26:]  # pin move r243: the S3 close record follows, r292, r295
             == [LOOP_SPEC_S3B10_HEADING, LOOP_SPEC_R239_HEADING, LOOP_SPEC_R240_HEADING, LOOP_SPEC_R241_HEADING, LOOP_SPEC_R243_HEADING, LOOP_SPEC_R245_HEADING, LOOP_SPEC_R246_HEADING, LOOP_SPEC_R247_HEADING, LOOP_SPEC_R251_HEADING, LOOP_SPEC_R252_HEADING, LOOP_SPEC_R254_HEADING, LOOP_SPEC_R255_HEADING, LOOP_SPEC_R256_HEADING, LOOP_SPEC_R259_HEADING, LOOP_SPEC_R260_HEADING, LOOP_SPEC_R262_HEADING, LOOP_SPEC_R264_HEADING, LOOP_SPEC_R266_HEADING, LOOP_SPEC_R268_HEADING, LOOP_SPEC_R270_HEADING, LOOP_SPEC_R274_HEADING, LOOP_SPEC_R276_HEADING, LOOP_SPEC_R292_HEADING, LOOP_SPEC_V060S0_HEADING, LOOP_SPEC_V060RV_HEADING, LOOP_SPEC_V070S0_HEADING])  # pin move r251, r256, v0.7.0 S0
    return True


def _r239_loop_spec_section():
    """r239: the S3 FIX round 1 record for BUILD #9 is the last section of docs/loop-spec.md: the findings and their
    dispositions, the D1 ruling, the F12 approach and the pin moves; no model name, machine path or amount."""
    text = _read(LOOP_SPEC)
    _require("one r239 heading", text.count(LOOP_SPEC_R239_HEADING) == 1)
    section = text[text.index(LOOP_SPEC_R239_HEADING):].splitlines()
    for line in LOOP_SPEC_R239_LINES:
        _require("the r239 record lacks %r" % line[:60], line in section)
    body = "\n".join(LOOP_SPEC_R239_LINES)
    for word in ("F12", "F1:", "F2:", "F6:", "F7", "F8", "D1 (owner ruling", "`superset_alleles`", "`PGX_ACTIONABLE`",
                 "`unresolved_markers`", "**Pin moves (fix r239).**", "No accepted-limits row is added for T9"):
        _require("the r239 record lacks %r" % word, word in body)
    names = ["".join(parts) for parts in (("Op", "us"), ("Son", "net"), ("Cla", "ude"), ("Lu", "na"), ("S", "ol"))]
    for banned in names + ["/Users/", "/private/", "$", "EUR", "USD", "https://"]:
        _require("no model name, machine path, URL or amount (%d characters)" % len(banned), banned not in body)
    problems = _generic_problems_in("\n".join(section), "loop-spec record")
    _require("the appended record is generic text and American English: %s" % "; ".join(problems), not problems)
    # pin move r240: the S3 FIX round 1 record for BUILD #10 follows this one
    _require("the record is the second-to-last section", [ln for _, ln in _headings(text)][-25:]  # pin move r243, r276, r292, r295
             == [LOOP_SPEC_R239_HEADING, LOOP_SPEC_R240_HEADING, LOOP_SPEC_R241_HEADING, LOOP_SPEC_R243_HEADING, LOOP_SPEC_R245_HEADING, LOOP_SPEC_R246_HEADING, LOOP_SPEC_R247_HEADING, LOOP_SPEC_R251_HEADING, LOOP_SPEC_R252_HEADING, LOOP_SPEC_R254_HEADING, LOOP_SPEC_R255_HEADING, LOOP_SPEC_R256_HEADING, LOOP_SPEC_R259_HEADING, LOOP_SPEC_R260_HEADING, LOOP_SPEC_R262_HEADING, LOOP_SPEC_R264_HEADING, LOOP_SPEC_R266_HEADING, LOOP_SPEC_R268_HEADING, LOOP_SPEC_R270_HEADING, LOOP_SPEC_R274_HEADING, LOOP_SPEC_R276_HEADING, LOOP_SPEC_R292_HEADING, LOOP_SPEC_V060S0_HEADING, LOOP_SPEC_V060RV_HEADING, LOOP_SPEC_V070S0_HEADING])  # pin move r251, r256, v0.7.0 S0
    return True


def _r240_loop_spec_section():
    """r240: the S3 FIX round 1 record for BUILD #10 is the last section of docs/loop-spec.md: the findings and their
    dispositions, the owner answers C-1 and C-2, the HBB outcome, the held CFTR decision and the pin moves; no model name,
    machine path or amount."""
    text = _read(LOOP_SPEC)
    _require("one r240 heading", text.count(LOOP_SPEC_R240_HEADING) == 1)
    section = text[text.index(LOOP_SPEC_R240_HEADING):].splitlines()
    for line in LOOP_SPEC_R240_LINES:
        _require("the r240 record lacks %r" % line[:60], line in section)
    body = "\n".join(LOOP_SPEC_R240_LINES)
    for word in ("F4, F5", "F3", "F9 and F11", "C-1", "C-2", "HBB rs334", "CFTR rs113993960", "`palindromic`",
                 "`unresolved-strand`", "`GUIDELINE_TOPICS`", "**Pin moves (fix r240).**", "No accepted-limits row is added"):
        _require("the r240 record lacks %r" % word, word in body)
    names = ["".join(parts) for parts in (("Op", "us"), ("Son", "net"), ("Cla", "ude"), ("Lu", "na"), ("S", "ol"))]
    for banned in names + ["/Users/", "/private/", "$", "EUR", "USD", "https://"]:
        _require("no model name, machine path, URL or amount (%d characters)" % len(banned), banned not in body)
    problems = _generic_problems_in("\n".join(section), "loop-spec record")
    _require("the appended record is generic text and American English: %s" % "; ".join(problems), not problems)
    # pin move r241: the S3 FIX round 1 record for the CFTR staging follows this one
    _require("the record is the second-to-last section", [ln for _, ln in _headings(text)][-24:]  # pin move r243, r276, r292, r295
             == [LOOP_SPEC_R240_HEADING, LOOP_SPEC_R241_HEADING, LOOP_SPEC_R243_HEADING, LOOP_SPEC_R245_HEADING, LOOP_SPEC_R246_HEADING, LOOP_SPEC_R247_HEADING, LOOP_SPEC_R251_HEADING, LOOP_SPEC_R252_HEADING, LOOP_SPEC_R254_HEADING, LOOP_SPEC_R255_HEADING, LOOP_SPEC_R256_HEADING, LOOP_SPEC_R259_HEADING, LOOP_SPEC_R260_HEADING, LOOP_SPEC_R262_HEADING, LOOP_SPEC_R264_HEADING, LOOP_SPEC_R266_HEADING, LOOP_SPEC_R268_HEADING, LOOP_SPEC_R270_HEADING, LOOP_SPEC_R274_HEADING, LOOP_SPEC_R276_HEADING, LOOP_SPEC_R292_HEADING, LOOP_SPEC_V060S0_HEADING, LOOP_SPEC_V060RV_HEADING, LOOP_SPEC_V070S0_HEADING])  # pin move r251, r256, v0.7.0 S0
    return True


def _r241_loop_spec_section():
    """r241: the S3 FIX round 1 record for the CFTR staging is the last section of docs/loop-spec.md: the owner answer C1,
    the exemption design, the CFTR entry, the open rare-allele decision, the S4 merge items and the pin moves; no model
    name, machine path or amount."""
    text = _read(LOOP_SPEC)
    _require("one r241 heading", text.count(LOOP_SPEC_R241_HEADING) == 1)
    section = text[text.index(LOOP_SPEC_R241_HEADING):].splitlines()
    for line in LOOP_SPEC_R241_LINES:
        _require("the r241 record lacks %r" % line[:60], line in section)
    body = "\n".join(LOOP_SPEC_R241_LINES)
    for word in ("Owner answer C1", "staged_exempt_rsids", "shipped_t1_rows", "check_row_bijections", "rs113993960",
                 "RCV000007523", "7105=D/match/P/4", "8e95727b4c6868664c2c56543c3758af2115ebc2ea9ad6c1fcbefad065a9ef78",
                 "S4 merge items (fix r241)", "The carrier bound and the shipped-row pins apply again to the merged panel",
                 "the owner decides whether to raise the bound or drop an entry", "**Pin moves (fix r241).**",
                 "No accepted-limits row is added", "`rare_ppv`"):
        _require("the r241 record lacks %r" % word, word in body)
    names = ["".join(parts) for parts in (("Op", "us"), ("Son", "net"), ("Cla", "ude"), ("Lu", "na"), ("S", "ol"))]
    for banned in names + ["/Users/", "/private/", "$", "EUR", "USD", "https://"]:
        _require("no model name, machine path, URL or amount (%d characters)" % len(banned), banned not in body)
    problems = _generic_problems_in("\n".join(section), "loop-spec record")
    _require("the appended record is generic text and American English: %s" % "; ".join(problems), not problems)
    # pin move r243: the S3 close record follows this one
    _require("the record is the second-to-last section (the S3 close record follows it)",
             [ln for _, ln in _headings(text)][-23:] == [LOOP_SPEC_R241_HEADING, LOOP_SPEC_R243_HEADING, LOOP_SPEC_R245_HEADING, LOOP_SPEC_R246_HEADING, LOOP_SPEC_R247_HEADING, LOOP_SPEC_R251_HEADING, LOOP_SPEC_R252_HEADING, LOOP_SPEC_R254_HEADING, LOOP_SPEC_R255_HEADING, LOOP_SPEC_R256_HEADING, LOOP_SPEC_R259_HEADING, LOOP_SPEC_R260_HEADING, LOOP_SPEC_R262_HEADING, LOOP_SPEC_R264_HEADING, LOOP_SPEC_R266_HEADING, LOOP_SPEC_R268_HEADING, LOOP_SPEC_R270_HEADING, LOOP_SPEC_R274_HEADING, LOOP_SPEC_R276_HEADING, LOOP_SPEC_R292_HEADING, LOOP_SPEC_V060S0_HEADING, LOOP_SPEC_V060RV_HEADING, LOOP_SPEC_V070S0_HEADING])  # pin move r251, r256, r276, r295, v0.7.0 S0
    return True


def _r243_loop_spec_section():
    """r243: the S3 close record is the last section of docs/loop-spec.md: the confirm-review verdict, the owner answers,
    the seven S4 merge items (a) to (g), the register and the pin moves; no model name, machine path or amount."""
    text = _read(LOOP_SPEC)
    _require("one r243 heading", text.count(LOOP_SPEC_R243_HEADING) == 1)
    section = text[text.index(LOOP_SPEC_R243_HEADING):].splitlines()
    for line in LOOP_SPEC_R243_LINES:
        _require("the r243 record lacks %r" % line[:60], line in section)
    body = "\n".join(LOOP_SPEC_R243_LINES)
    for word in ("READY_WITH_CHANGES", "every finding of the two S3 code reviews is confirmed fixed",
                 "one LOW finding, N1, is new and deferred", "N1 is deferred to S4",
                 "AL-065 (PiZ population)", "AL-066", "AL-067", "AL-068", "approved with the texts of the fix r240 report",
                 "**S4 merge item (a).**", "The carrier bound of 7 against 8 included carrier rows",
                 "**S4 merge item (b).**", "`release_rarity_class`", "`tests/test_interpretation.py`",
                 "**S4 merge item (c).**", "PGX-20 frames and the DP-33 filter",
                 "**S4 merge item (d).**", "`new_type_claim`", "this report does not diagnose <condition>",
                 "**S4 merge item (e).**", "`not_covered`", "**S4 merge item (f).**", "`superset_alleles=None`",
                 "**S4 merge item (g).**", "Production R12", "version policy 0.5.0 at release verification",
                 "owner checkpoint", "never receives `pgx_gene` findings (PGX-23)",
                 "No row is added for the rare-allele caveat", "**Register (close r243).**", "**Pin moves (close r243).**"):
        _require("the r243 record lacks %r" % word, word in body)
    names = ["".join(parts) for parts in (("Op", "us"), ("Son", "net"), ("Cla", "ude"), ("Lu", "na"), ("S", "ol"))]
    for banned in names + ["/Users/", "/private/", "$", "EUR", "USD", "https://"]:
        _require("no model name, machine path, URL or amount (%d characters)" % len(banned), banned not in body)
    problems = _generic_problems_in("\n".join(section), "loop-spec record")
    _require("the appended record is generic text and American English: %s" % "; ".join(problems), not problems)
    # pin move r245: the S4 BUILD #11 record follows
    _require("the record is the second-to-last section",
             [ln for _, ln in _headings(text)][-22:] == [LOOP_SPEC_R243_HEADING, LOOP_SPEC_R245_HEADING, LOOP_SPEC_R246_HEADING, LOOP_SPEC_R247_HEADING, LOOP_SPEC_R251_HEADING, LOOP_SPEC_R252_HEADING, LOOP_SPEC_R254_HEADING, LOOP_SPEC_R255_HEADING, LOOP_SPEC_R256_HEADING, LOOP_SPEC_R259_HEADING, LOOP_SPEC_R260_HEADING, LOOP_SPEC_R262_HEADING, LOOP_SPEC_R264_HEADING, LOOP_SPEC_R266_HEADING, LOOP_SPEC_R268_HEADING, LOOP_SPEC_R270_HEADING, LOOP_SPEC_R274_HEADING, LOOP_SPEC_R276_HEADING, LOOP_SPEC_R292_HEADING, LOOP_SPEC_V060S0_HEADING, LOOP_SPEC_V060RV_HEADING, LOOP_SPEC_V070S0_HEADING])  # pin move r251, r256, r276, r295, v0.7.0 S0
    # the four approved rows are in the register in the form the record names
    for ident in ("AL-065", "AL-066", "AL-067", "AL-068"):
        _require("the register holds %s once" % ident, _read(LIMITS).count("| %s |" % ident) == 1)
    return True


def _r245_loop_spec_section():
    """r245: the S4 BUILD #11 record is the last section of docs/loop-spec.md: the owner answers D-1 to D-8, the scope,
    the pin moves, the AL-069 pointer (its text stays in the build report), D-8 with its sections, and the exact-tail
    and section-order pin moves; no model name, machine path or amount; AL-069 is not appended to the register."""
    text = _read(LOOP_SPEC)
    _require("one r245 heading", text.count(LOOP_SPEC_R245_HEADING) == 1)
    section = text[text.index(LOOP_SPEC_R245_HEADING):].splitlines()
    for line in LOOP_SPEC_R245_LINES:
        _require("the r245 record lacks %r" % line[:60], line in section)
    body = "\n".join(LOOP_SPEC_R245_LINES)
    for word in ("Owner answers D-1 to D-8", "D-1:", "D-2:", "D-3:", "D-4:", "D-5:", "D-6:", "D-7:", "D-8:",
                 "**R2 (item 1).**", "`release_rarity_class`", "**Frames (item 2).**", "DPF-01 to DPF-10",
                 "**Caveat and notice (item 3).**", "`prompt_scope`", "`prompt_notice`", "**PGF-03 and labels (item 4).**",
                 "(amended: r245-D5)", "**N1 (D-2).**", "AL-069", "is appended at the S4 close",
                 "nine \"not measured\" new-type lines", "`s_discussion_prompts`", "`s_pgx`",
                 "**Pin moves (build r245).**", "exact-tail assertion", "section-order assertions"):
        _require("the r245 record lacks %r" % word, word in body)
    names = ["".join(parts) for parts in (("Op", "us"), ("Son", "net"), ("Cla", "ude"), ("Lu", "na"), ("S", "ol"))]
    for banned in names + ["/Users/", "/private/", "$", "EUR", "USD", "https://"]:
        _require("no model name, machine path, URL or amount (%d characters)" % len(banned), banned not in body)
    problems = _generic_problems_in("\n".join(section), "loop-spec record")
    _require("the appended record is generic text and American English: %s" % "; ".join(problems), not problems)
    # pin move r246: the S4 BUILD #12 record follows
    # pin move r247: the S4 FIX r247 record follows, so the r245 record is the third-to-last section
    # pin move r251: the S4 FIX r251 record follows, so the r245 record is the fourth-to-last section
    # pin move r252: the S4 FIX r252 record follows, so the r245 record is the fifth-to-last section
    # pin move r254: the S4 BUILD #13 record follows, so the r245 record is the sixth-to-last section
    # pin move r255: the S4 BUILD #14 record follows, so the r245 record is the seventh-to-last section
    # pin move r256: one place, because the S4 BUILD #15 record follows it
    _require("the record is the twelfth-to-last section", [ln for _, ln in _headings(text)][-21] == LOOP_SPEC_R245_HEADING)  # pin move r259, r260, r262, r264, r276, r295, v0.7.0 S0
    _require("AL-069 is appended to the register by the release verification (pin move r266 item 6)", "| AL-069 |" in _read(LIMITS))
    return True


def _r246_loop_spec_section():
    """r246: the S4 BUILD #12 record is the last section of docs/loop-spec.md: the scope, D-4 with its text, the frames and
    their selection, the validator note, the pin moves and the exact-tail and section-order pin moves; no model name,
    machine path or amount; AL-069 is still not in the register (rows are appended at the S4 close)."""
    text = _read(LOOP_SPEC)
    _require("one r246 heading", text.count(LOOP_SPEC_R246_HEADING) == 1)
    section = text[text.index(LOOP_SPEC_R246_HEADING):].splitlines()
    for line in LOOP_SPEC_R246_LINES:
        _require("the r246 record lacks %r" % line[:60], line in section)
    body = "\n".join(LOOP_SPEC_R246_LINES)
    for word in ("**D-4 (item 3).**", "`tpmt_coverage`", "EQ-14", "This result does not read the TPMT rs1800462 marker",
                 "**Detected frames (item 1).**", "PGF-02u, PGF-02m, PGF-01", "AS-1", "AS-2", "AS-3", "`PGX_ACTIONABLE`",
                 "**Other frames (item 1).**", "PGF-04", "PGF-05a", "PGF-06", "**Validator (item 4).**",
                 "**Pin moves (build r246).**", "`R203_DRUG_TEXT`", "exact-tail assertion", "section-order assertions",
                 "second-to-last section"):
        _require("the r246 record lacks %r" % word, word in body)
    names = ["".join(parts) for parts in (("Op", "us"), ("Son", "net"), ("Cla", "ude"), ("Lu", "na"), ("S", "ol"))]
    for banned in names + ["/Users/", "/private/", "$", "EUR", "USD", "https://"]:
        _require("no model name, machine path, URL or amount (%d characters)" % len(banned), banned not in body)
    problems = _generic_problems_in("\n".join(section), "loop-spec record")
    _require("the appended record is generic text and American English: %s" % "; ".join(problems), not problems)
    # pin move r247: the S4 FIX r247 record follows, so the r246 record is the second-to-last section
    # pin move r251: the S4 FIX r251 record follows, so the r246 record is the third-to-last section
    _require("the record is the eleventh-to-last section", [ln for _, ln in _headings(text)][-20] == LOOP_SPEC_R246_HEADING)  # pin move r252, r254, r255, r256, r259, r260, r262, r264, r276, r295, v0.7.0 S0
    _require("AL-069 is appended to the register by the release verification (pin move r266 item 6)", "| AL-069 |" in _read(LIMITS))
    return True


def _r247_loop_spec_section():
    """r247: the S4 FIX record is the last section of docs/loop-spec.md: the scope, the four owner answers, the texts chosen,
    the pin moves and the exact-tail and section-order pin moves; no model name, machine path or amount; AL-069 is still not
    in the register and no accepted-limits row is added."""
    text = _read(LOOP_SPEC)
    _require("one r247 heading", text.count(LOOP_SPEC_R247_HEADING) == 1)
    section = text[text.index(LOOP_SPEC_R247_HEADING):].splitlines()
    for line in LOOP_SPEC_R247_LINES:
        _require("the r247 record lacks %r" % line[:60], line in section)
    body = "\n".join(LOOP_SPEC_R247_LINES)
    for word in ("**Owner answers Q1 to Q4 (2026-12-08)", "**F-1 (Q1).**", "yielded usable calls", "**F-2 (Q2).**",
                 "the source table gives no phenotype term for this tested combination", "(amended: r247-F2)", "**F-3 (Q3).**",
                 "(amended: r247-F3)", "the one defining marker was measured.", "the one defining marker yielded a usable call.",
                 "from this call.", "so no tested allele was shown.", "**F-4 (Q4).**", "`PEAK_LIVE_BYTES`", "48,000,000", "**Pin moves (fix r247).**",
                 "`r247_marker_only`", "exact-tail assertion", "section-order assertions", "second-to-last section",
                 "third-to-last section"):
        _require("the r247 record lacks %r" % word, word in body)
    names = ["".join(parts) for parts in (("Op", "us"), ("Son", "net"), ("Cla", "ude"), ("Lu", "na"), ("S", "ol"))]
    for banned in names + ["/Users/", "/private/", "$", "EUR", "USD", "https://"]:
        _require("no model name, machine path, URL or amount (%d characters)" % len(banned), banned not in body)
    problems = _generic_problems_in("\n".join(section), "loop-spec record")
    _require("the appended record is generic text and American English: %s" % "; ".join(problems), not problems)
    # pin move r251: the S4 FIX r251 record follows, so the r247 record is the second-to-last section
    _require("the record is the tenth-to-last section", [ln for _, ln in _headings(text)][-19] == LOOP_SPEC_R247_HEADING)  # pin move r252, r254, r255, r256, r259, r260, r262, r264, r276, r295, v0.7.0 S0
    _require("AL-069 is appended to the register by the release verification (pin move r266 item 6)", "| AL-069 |" in _read(LIMITS))
    return True


def _r251_loop_spec_section():
    """r251: the S4 FIX record is the last section of docs/loop-spec.md: the scope, the owner answers, the F2 rendering
    rule, the F3 shapes, the test-only pins, the pin moves and the exact-tail and section-order pin moves; no model name,
    machine path or amount; AL-069 is still not in the register and no accepted-limits row is added."""
    text = _read(LOOP_SPEC)
    _require("one r251 heading", text.count(LOOP_SPEC_R251_HEADING) == 1)
    section = text[text.index(LOOP_SPEC_R251_HEADING):].splitlines()
    for line in LOOP_SPEC_R251_LINES:
        _require("the r251 record lacks %r" % line[:60], line in section)
    body = "\n".join(LOOP_SPEC_R251_LINES)
    for word in ("**Scope (fix r251).**", "**Owner answers (2026-12-09), \"accept all\".**", "option A", "**F2 (DP-23, option A).**",
                 "`prompt_notice` last and once", "however it was written", "Evidence and sources block stays template-only",
                 "byte-identical", "(amended: r251-F2)", "**F3 (R2 shapes).**", "`release_rarity_class`", "no fallback",
                 "non-empty string", "**Test-only pins (F5, G4a, G1).**", "owner D-5", "**Pin moves (fix r251).**",
                 "additive rows", "exact-tail assertion", "section-order assertions", "second-to-last section",
                 "third-to-last section", "fourth-to-last section", "No accepted-limits row is added"):
        _require("the r251 record lacks %r" % word, word in body)
    names = ["".join(parts) for parts in (("Op", "us"), ("Son", "net"), ("Cla", "ude"), ("Lu", "na"), ("S", "ol"))]
    for banned in names + ["/Users/", "/private/", "$", "EUR", "USD", "https://"]:
        _require("no model name, machine path, URL or amount (%d characters)" % len(banned), banned not in body)
    problems = _generic_problems_in("\n".join(section), "loop-spec record")
    _require("the appended record is generic text and American English: %s" % "; ".join(problems), not problems)
    _require("the record is the ninth-to-last section", [ln for _, ln in _headings(text)][-18] == LOOP_SPEC_R251_HEADING)  # pin move r252, r254, r255, r256, r259, r260, r262, r264, r276, r295, v0.7.0 S0
    _require("AL-069 is appended to the register by the release verification (pin move r266 item 6)", "| AL-069 |" in _read(LIMITS))
    return True


def _r252_loop_spec_section():
    """r252: the S4 FIX record is the last section of docs/loop-spec.md: the scope, the owner answers, the F1 validator
    rule, the F4 reason, the test-only pins, the pin moves and the exact-tail and section-order pin moves; no model name,
    machine path or amount; AL-069 is still not in the register and no accepted-limits row is added."""
    text = _read(LOOP_SPEC)
    _require("one r252 heading", text.count(LOOP_SPEC_R252_HEADING) == 1)
    section = text[text.index(LOOP_SPEC_R252_HEADING):].splitlines()
    for line in LOOP_SPEC_R252_LINES:
        _require("the r252 record lacks %r" % line[:60], line in section)
    body = "\n".join(LOOP_SPEC_R252_LINES)
    for word in ("**Scope (fix r252).**", "**Owner answers (2026-12-09), \"accept all\".**", "**F1 (validator rule;",
                 "`confirmed_drugs`", "`drugs_phrase`", "exactly one gene result", "cites two gene results or none",
                 "registered medicine name outside the sentence", "exact PGF-02u claim", "Each cited finding is checked once",
                 "(BUILD #13)", "**F4 (PGX-20, amended: r252-F4).**",
                 "`this report does not interpret phenotype terms for chromosome X`", "before the no-term reason",
                 "**Test-only pins (G2, G3).**", "level C", "AS-3", "**Pin moves (fix r252).**",
                 "`R246.selection_order_and_the_term_rules`", "exact-tail assertion", "section-order assertions",
                 "second-to-last section", "third-to-last section", "fourth-to-last section", "fifth-to-last section",
                 "No accepted-limits row is added"):
        _require("the r252 record lacks %r" % word, word in body)
    names = ["".join(parts) for parts in (("Op", "us"), ("Son", "net"), ("Cla", "ude"), ("Lu", "na"), ("S", "ol"))]
    for banned in names + ["/Users/", "/private/", "$", "EUR", "USD", "https://"]:
        _require("no model name, machine path, URL or amount (%d characters)" % len(banned), banned not in body)
    problems = _generic_problems_in("\n".join(section), "loop-spec record")
    _require("the appended record is generic text and American English: %s" % "; ".join(problems), not problems)
    # pin move r254: the S4 BUILD #13 record follows, so the r252 record is the second-to-last section
    # pin move r255: the S4 BUILD #14 record follows, so the r252 record is the third-to-last section
    # pin move r256: one place, because the S4 BUILD #15 record follows it
    _require("the record is the eighth-to-last section", [ln for _, ln in _headings(text)][-17] == LOOP_SPEC_R252_HEADING)  # pin move r259, r260, r262, r264, r276, r295, v0.7.0 S0
    _require("AL-069 is appended to the register by the release verification (pin move r266 item 6)", "| AL-069 |" in _read(LIMITS))
    return True


def _r255_loop_spec_section():
    """r255: the S4 BUILD #14 record is the last section of docs/loop-spec.md: the scope, the owner answers D-1 and D-6, the
    merge order and the rebuild command, what the three data files hold, the retired exemption, the pin moves, the gate,
    ADJ-A, the clarifying notes, ADJ-B and the harness gap, and the exact-tail and section-order pin moves; no model
    name, machine path or amount; no accepted-limits row."""
    text = _read(LOOP_SPEC)
    _require("one r255 heading", text.count(LOOP_SPEC_R255_HEADING) == 1)
    section = text[text.index(LOOP_SPEC_R255_HEADING):].splitlines()
    for line in LOOP_SPEC_R255_LINES:
        _require("the r255 record lacks %r" % line[:60], line in section)
    body = "\n".join(LOOP_SPEC_R255_LINES)
    for word in ("**Scope (build r255).**", "`R255.nine_findings_and_report_claims_are_pinned`", "D-1", "D-6", "D-8",
                 "`CARRIER_BOUND`", "`GOAL_BOUND`", "`merge_staged_pgx`", "`merge_staged_fast_track`", "byte for byte",
                 "`S3B10_FT_DIGEST`", "24 entries", "`staged_exempt_rsids`", "**Pin moves (build r255).**",
                 "`check_pgx_tables`", "`ReportRefused`", "amended: r255-ADJC", "amended: r255-DP16", "ADJ-B",
                 "harness", "second-to-last section", "seventh-to-last", "no accepted-limits row is added"):
        _require("the r255 record lacks %r" % word, word in body)
    names = ["".join(parts) for parts in (("Op", "us"), ("Son", "net"), ("Cla", "ude"), ("Lu", "na"), ("S", "ol"))]
    for banned in names + ["/Users/", "/private/", "$", "EUR", "USD", "https://"]:
        _require("no model name, machine path, URL or amount (%d characters)" % len(banned), banned not in body)
    problems = _generic_problems_in("\n".join(section), "loop-spec record")
    _require("the appended record is generic text and American English: %s" % "; ".join(problems), not problems)
    # pin move r256: the S4 BUILD #15 record follows it
    _require("the record is the sixth-to-last section", [ln for _, ln in _headings(text)][-15] == LOOP_SPEC_R255_HEADING)  # pin move r259, r260, r262, r264, r276, r295, v0.7.0 S0
    _require("AL-069 is appended to the register by the release verification (pin move r266 item 6)", "| AL-069 |" in _read(LIMITS))
    return True


def _r256_loop_spec_section():
    """r256 item 5: the S4 BUILD #15 record is the last section of docs/loop-spec.md: the scope, the owner answers (the
    privacy fix, Q1, Q2, Q3), the layers, the coverage table, the leak-scan design, the harness note and ADJ-B, the plan
    against the repository, the pin moves and the exact-tail and section-order pin moves; no model name, machine path,
    URL or amount; no accepted-limits row."""
    text = _read(LOOP_SPEC)
    _require("one r256 heading", text.count(LOOP_SPEC_R256_HEADING) == 1)
    section = text[text.index(LOOP_SPEC_R256_HEADING):].splitlines()
    for line in LOOP_SPEC_R256_LINES:
        _require("the r256 record lacks %r" % line[:60], line in section)
    body = "\n".join(LOOP_SPEC_R256_LINES)
    for word in ("**Scope (build r256).**", "`hash`", "`R256.repair_turn_carries_no_filesystem_path`", "Q1", "Q2", "Q3",
                 "`assemble_pgx_gene`", "TMP11", "`R256_COVERAGE`", "WR-1", "harness", "ADJ-B", "PGF-05b", "PGF-06",
                 "**Pin moves (build r256).**", "second-to-last section", "eighth-to-last",
                 "No accepted-limits row is added"):
        _require("the r256 record lacks %r" % word, word in body)
    names = ["".join(parts) for parts in (("Op", "us"), ("Son", "net"), ("Cla", "ude"), ("Lu", "na"), ("S", "ol"))]
    for banned in names + ["/Users/", "/private/", "$", "EUR", "USD", "https://"]:
        _require("no model name, machine path, URL or amount (%d characters)" % len(banned), banned not in body)
    problems = _generic_problems_in("\n".join(section), "loop-spec record")
    _require("the appended record is generic text and American English: %s" % "; ".join(problems), not problems)
    _require("the record is the fifth-to-last section", [ln for _, ln in _headings(text)][-14] == LOOP_SPEC_R256_HEADING)  # pin move r259: the S4 FIX r259 record follows it, r260, r262, r264, r276, r295, v0.7.0 S0
    return True


def _r259_loop_spec_section():
    """r259: the S4 FIX r259 record is the last section of docs/loop-spec.md: the scope, the owner answers, L-1, the F-04
    allow-list with the reason for each field, the F-05 order, the F-06 seam, the F-07, F-08 and F-09 rules (DP-21 silent on
    the boundary, the oracle unchanged), the pin moves and the exact-tail and section-order pin moves; no model name,
    machine path, URL or amount; no accepted-limits row."""
    text = _read(LOOP_SPEC)
    _require("one r259 heading", text.count(LOOP_SPEC_R259_HEADING) == 1)
    section = text[text.index(LOOP_SPEC_R259_HEADING):].splitlines()
    for line in LOOP_SPEC_R259_LINES:
        _require("the r259 record lacks %r" % line[:60], line in section)
    body = "\n".join(LOOP_SPEC_R259_LINES)
    for word in ("**Scope (fix r259).**", "F-04 to F-09", "L-1", "\"I am willing to accept them\"",
                 "\"Accept recommendations\"", "`R259.l1_online_route_withholds_real_allele_values`", "`--send-alleles`",
                 "`MODEL_PROVENANCE_FIELDS`", "`converter_version`", "`omit_input_hash`", "`annotation_snapshots`",
                 "vendor version label", "24 routes", "**F-05 (ADJ-A).**", "`GENE_CAVEATS`", "PGX-21",
                 "`closed_frame_problem`", "another resolving field of the same finding is accepted", "level one or two",
                 "whole token", "the independent oracle of tests/test_contracts.py is unchanged",
                 "`R254.b_production_r12_equals_the_oracle_on_the_wording_corpus`", "**Pin moves (fix r259).**",
                 "`S2R7F.b2_full_payload_of_existing_documents_as_at_base`", "`S2R7F_R259_PAYLOADS`",
                 "`DP.full_payload_has_no_new_type_finding`", "second-to-last section", "ninth-to-last",
                 "No accepted-limits row is added"):
        _require("the r259 record lacks %r" % word, word in body)
    names = ["".join(parts) for parts in (("Op", "us"), ("Son", "net"), ("Cla", "ude"), ("Lu", "na"), ("S", "ol"))]
    for banned in names + ["/Users/", "/private/", "/home/", "$", "EUR", "USD", "https://"]:
        _require("no model name, machine path, URL or amount (%d characters)" % len(banned), banned not in body)
    problems = _generic_problems_in("\n".join(section), "loop-spec record")
    _require("the appended record is generic text and American English: %s" % "; ".join(problems), not problems)
    _require("the record is the fourth-to-last section", [ln for _, ln in _headings(text)][-13] == LOOP_SPEC_R259_HEADING)  # pin move r260, r262, r264, r276, r295, v0.7.0 S0
    return True


def _r262_loop_spec_section():
    """r262: the S4 FIX r262 record is the last section of docs/loop-spec.md: the scope, the owner answer, the F-11 rule with
    the checked fields and their sets, the routes and the validator, the pin moves and the exact-tail and section-order pin
    moves; no model name, machine path, URL or amount; no accepted-limits row."""
    text = _read(LOOP_SPEC)
    _require("one r262 heading", text.count(LOOP_SPEC_R262_HEADING) == 1)
    section = text[text.index(LOOP_SPEC_R262_HEADING):].splitlines()
    for line in LOOP_SPEC_R262_LINES:
        _require("the r262 record lacks %r" % line[:60], line in section)
    body = "\n".join(LOOP_SPEC_R262_LINES)
    for word in ("**Scope (fix r262).**", "fix round 2 of at most 3", "\"Fix\"", "`pgx_field_problems`", "`require_pgx`",
                 "`PHENOTYPE_TERMS`", "`unphased_ambiguous`", "`not_assayable`", "`homoplasmic`", "a bool is neither",
                 "never a value", "`detected_markers` and `ambiguous_drugs`", "Not checked", "**Pin moves (fix r262).**",
                 "`r260_full_pgx`", "`R245.pgf03_singular_for_a_one_marker_gene`",
                 "`R246.selection_order_and_the_term_rules`", "the 511 staged gene states",
                 "the r260 record becomes second to last", "No accepted-limits row is added"):
        _require("the r262 record lacks %r" % word, word in body)
    names = ["".join(parts) for parts in (("Op", "us"), ("Son", "net"), ("Cla", "ude"), ("Lu", "na"), ("S", "ol"))]
    for banned in names + ["/Users/", "/private/", "/home/", "$", "EUR", "USD", "https://"]:
        _require("no model name, machine path, URL or amount (%d characters)" % len(banned), banned not in body)
    problems = _generic_problems_in("\n".join(section), "loop-spec record")
    _require("the appended record is generic text and American English: %s" % "; ".join(problems), not problems)
    _require("the record is the second-to-last section", [ln for _, ln in _headings(text)][-11] == LOOP_SPEC_R262_HEADING)  # pin move r264: the S4 FIX r264 record follows, r295, v0.7.0 S0
    _require("AL-069 is appended to the register by the release verification (pin move r266 item 6)", "| AL-069 |" in _read(LIMITS))
    return True


def _r264_loop_spec_section():
    """r264: the S4 FIX r264 record is the last section of docs/loop-spec.md: the scope, the owner answer, the derivation rule
    (the schema read at run time), the keywords supported and the refusal to start, what a refusal says, the two rules the
    repository keeps, the agreement test, the pin moves and the exact-tail and section-order pin moves; no model name,
    machine path, URL or amount; no accepted-limits row."""
    text = _read(LOOP_SPEC)
    _require("one r264 heading", text.count(LOOP_SPEC_R264_HEADING) == 1)
    section = text[text.index(LOOP_SPEC_R264_HEADING):].splitlines()
    for line in LOOP_SPEC_R264_LINES:
        _require("the r264 record lacks %r" % line[:60], line in section)
    body = "\n".join(LOOP_SPEC_R264_LINES)
    for word in ("**Scope (fix r264).**", "fix round 3 of at most 3", "\"A\"", "`pgx_schema_problems`", "`require_pgx`",
                 "READ from schema/findings.schema.json at run time", "**Keywords supported (F-12).**", "`SchemaSubsetError`",
                 "no ValueError", "`uniqueItems`", "`additionalProperties`", "`anyOf`", "`allOf`", "never by its key",
                 "at most twelve", "**Two rules the repository keeps on top of the schema (F-12).**", "`measured_count`",
                 "the 511 staged gene states", "**Agreement test (F-12).**", "jsonschema", "the three named stricter probes",
                 "No production module imports jsonschema", "**Pin moves (fix r264).**", "`r260_full_pgx`",
                 "the r262 record becomes second to last", "No accepted-limits row is added"):
        _require("the r264 record lacks %r" % word, word in body)
    names = ["".join(parts) for parts in (("Op", "us"), ("Son", "net"), ("Cla", "ude"), ("Lu", "na"), ("S", "ol"))]
    for banned in names + ["/Users/", "/private/", "/home/", "$", "EUR", "USD", "https://"]:
        _require("no model name, machine path, URL or amount (%d characters)" % len(banned), banned not in body)
    problems = _generic_problems_in("\n".join(section), "loop-spec record")
    _require("the appended record is generic text and American English: %s" % "; ".join(problems), not problems)
    _require("the record is the second-to-last section", [ln for _, ln in _headings(text)][-10] == LOOP_SPEC_R264_HEADING)  # pin move r266: the release verification record follows, r295, v0.7.0 S0
    _require("AL-069 is appended to the register by the release verification (pin move r266 item 6)", "| AL-069 |" in _read(LIMITS))
    return True


def _r266_loop_spec_section():
    """r266: the S4 release verification record is the last section of docs/loop-spec.md: the scope, the owner answers, the
    version policy and how the panel was rebuilt, the label derivation, the plural verb, the TMP11 move with the measured
    peaks, the rows appended, the pin moves and the exact-tail and section-order pin moves; no model name, machine path, URL
    or amount; no claim that anything is released."""
    text = _read(LOOP_SPEC)
    _require("one r266 heading", text.count(LOOP_SPEC_R266_HEADING) == 1)
    section = text[text.index(LOOP_SPEC_R266_HEADING):].splitlines()
    for line in LOOP_SPEC_R266_LINES:
        _require("the r266 record lacks %r" % line[:60], line in section)
    body = "\n".join(LOOP_SPEC_R266_LINES)
    for word in ("**Scope (release verification r266).**", "\"Approve all.\"", "**Version policy (item 2).**", "`PIPELINE_VERSION`",
                 "`_staged_combined_build`", "byte diff from the base", "**Source labels (item 4).**", "`r266_merged_label`",
                 "(15 entries)", "**Plural verb (item 3).**", "r266-PV", "**TMP11 (item 5).**", "48,187,344", "43,994,579",
                 "48,187,343", "54,000,000", "**Accepted-limits rows (item 6).**", "AL-069", "AL-070", "AL-071",
                 "**Documents (item 7).**", "**Pin moves (release verification).**", "`CHAR9_DIGESTS`",
                 "the r264 record becomes second to last"):
        _require("the r266 record lacks %r" % word, word in body)
    names = ["".join(parts) for parts in (("Op", "us"), ("Son", "net"), ("Cla", "ude"), ("Lu", "na"), ("S", "ol"))]
    for banned in names + ["/Users/", "/private/", "/home/", "$", "EUR", "USD", "https://"]:
        _require("no model name, machine path, URL or amount (%d characters)" % len(banned), banned not in body)
    _require("the record claims no release (the status is a release candidate until the owner tags)",
             not re.search(r"\b(?:is|was|has been|have been|are|were) (?:released|published|tagged)\b", body))
    problems = _generic_problems_in("\n".join(section), "loop-spec record")
    _require("the appended record is generic text and American English: %s" % "; ".join(problems), not problems)
    _require("the record is the second-to-last section", [ln for _, ln in _headings(text)][-9] == LOOP_SPEC_R266_HEADING)  # pin move r268: the S4 FIX r268 record follows, r295, v0.7.0 S0
    return True


# r268: the current status was a release candidate until the owner tagged it, in every current-status document
# pin move r292 item 3: the current version is v0.5.1 (v0.5.0 shipped), so the gate reads 0.5.1 and the claim denylist covers 0.5.1
# pin move post-v0.5.1 (owner request, 2026-12-22): the owner tagged v0.5.1, so the gate R268.current_status_is_a_release_candidate
# is replaced by POST051.current_status_is_shipped: the same five documents, the same two older wordings, and the opposite
# status rule (each document states the tag of v0.5.1; none still calls v0.5.1 a release candidate or its tag pending)
POST051_STATUS_DOCS = (("README.md", README), ("AGENTS.md", AGENTS), ("docs/getting-started.md", GETTING_STARTED),
                       ("docs/owner-checkpoint.md", CHECKPOINT), ("docs/roadmap.md", os.path.join(DOCS, "roadmap.md")))
POST051_OLD_WORDINGS = ("in progress, panel merged, not released", "panel merged, not released")
POST051_STALE_WORDINGS = ("release candidate", "until the owner tags", "awaiting the owner's tag", "has not yet tagged",
                          "not yet tagged", "checkpoint (docs/owner-checkpoint.md) is pending")
POST051_README_LIMITATION = "merged for v0.5.0 and unchanged in v0.5.1 (tag v0.5.1)."
POST051_APPROVED_SENTENCES = (  # pin move v0.6.0 S5: the v0.6.0 wording follows the v0.5.1 history
    POST051_README_LIMITATION,
    "merged for v0.5.0 and unchanged in v0.5.1 (tag v0.5.1);",
    "27 entries in all; v0.5.1 shipped (tag v0.5.1),",  # pin move v0.7.0 S3: the merge
)
POST051_SHIPPED = re.compile(
    r"\b(?:Version |v)0\.5\.1 shipped \(tag(?:ged)? v0\.5\.1\)"
    r"|\bunchanged in v0\.5\.1 \(tag(?:ged)? v0\.5\.1\)"
    r"|\*\*Status: shipped \(tag v0\.5\.1\)\.\*\*")


# pin move post-v0.6.0 (2026-12-28): the owner tagged v0.6.0, so V060RV.current_status_is_a_release_candidate is replaced by
# POST060.current_status_is_shipped on the same five documents, with the opposite status rule: each holds its exact shipped
# spans, at their place and once; none keeps an older, candidate or pending wording anywhere (no span is exempt); none
# denies or postpones the release of v0.6.0; and each still states v0.5.1 as shipped with its tag.
POST060_AGENTS_ITEM = "v0.6.0 (tagged v0.6.0) keeps the same markers and call rules and adds content fields"
POST060_STALE_WORDINGS = POST051_STALE_WORDINGS + ("release-candidate", "unreleased")
# claims that v0.6.0 is not out yet; they read each document with the Markdown emphasis and code marks removed, and bind
# to 0.6.0 or to "this release" / "this version"
POST060_VERSION = r"(?<![\d.])(?:v|version )?0\.6\.0(?!\.?\d)"
POST060_ADVERBS = r"(?: (?:yet|still|now|just|already|officially|finally))*"
POST060_DONE = r"(?:released|published|tagged|shipped|launched|made public|out|live|available)\b(?! of\b)"


# a release step still to be done: the words that lead to the verb, unless they are negated ("no longer needs to"),
# also with "even" or "yet" between the two ("does not yet need to")
POST070_NOT_NEGATED = "".join(r"(?<!%s%s )" % (negator, between)
                              for negator in (r"\bno", r"\bnot", r"n't", r"\bnever", r"\bno longer")
                              for between in ("", " even", " yet"))
POST070_OWED = r"(?:needs? to|has to|have to|must|should|shall|will)"
POST070_AHEAD = r"(?:is to|is going to|are going to|yet to|still to|remains to|waiting to|plans? to|intends? to)"
POST070_STEP = r"(?:release|publish|tag|ship|launch)"


def _pending_patterns(version):
    """The claims that `version` is not out yet, and those about "this release" / "this version"."""
    subject = r"(?:%s(?: (?:release|package|build|tag|publication))?|\bthis (?:release|version))" % version
    head = POST070_NOT_NEGATED + r"\b(?:" + POST070_OWED + "|" + POST070_AHEAD + ")" + POST060_ADVERBS
    # the object of a step still to be done: the version itself, or its tag or release
    step = (r" (?:(?:" + POST070_STEP + r" and )?" + POST070_STEP + r" (?:the )?" + subject
            + r"|(?:push|create|cut|make) (?:the )?(?:(?:tag|release) (?:of|for) )?" + subject + ")")
    return (
        subject + r" (?:(?:is|was|has|had)" + POST060_ADVERBS + r"(?: not|n't)|not)" + POST060_ADVERBS + r"(?: been)?"
        + POST060_ADVERBS + " " + POST060_DONE,
        subject + POST060_ADVERBS + r" (?:will|is to|is going to|has yet to|is yet to|remains to)" + POST060_ADVERBS
        + " be" + POST060_ADVERBS + " " + POST060_DONE,
        subject + r" (?:(?:is|remains) )?(?:still )?(?:awaiting|awaits|pending|waiting)\b",
        subject + r" (?:is|remains) (?:still )?(?:a )?candidate\b",
        r"\b(?:tag|release|publication|checkpoint) (?:of|for) " + version
        + r" (?:is|remains) (?:still )?(?:pending|outstanding|open)\b",
        r"\b(?:tag|publication) of " + version + r" (?:is|are) the owner's\b",
        # post-v0.7.0: a denial in the active voice, and a release step called incomplete
        r"(?:\bnot|\bnever|n't)(?: yet)? (?:released|published|tagged|shipped|launched) " + version,
        r"\b(?:release|publication|tagging) of " + version + r" (?:is|has) not (?:yet )?(?:been )?"
        r"(?:complete|completed|done|finished)\b",
        # post-v0.7.0 (code review r483 F01): tagging or publishing said to be still to be done
        head + step,
        subject + POST060_ADVERBS + " (?:" + POST070_OWED + "|" + POST070_AHEAD + ")" + POST060_ADVERBS + " be"
        + POST060_ADVERBS + r" (?:released|published|tagged|shipped|launched|made public|pushed|created)\b",
        subject + POST060_ADVERBS + r" (?:needs?|requires?)" + POST060_ADVERBS
        + r" (?:tagging|publishing|releasing|publication|(?:a |its )?tag)\b",
        r"\b(?:tagging|publishing|releasing|shipping) (?:of )?(?:the )?" + subject
        + r" (?:is|are|remains?) (?:still )?(?:pending|outstanding|open)\b",
        r"\b(?:tagging|publishing|releasing|shipping|publication|tag|release) (?:is|remains) (?:still )?"
        r"(?:pending|outstanding|open) for (?:the )?" + subject,
    )


POST060_PENDING_PATTERNS = _pending_patterns(POST060_VERSION)
POST060_PENDING_CLAIMS = (
    "v0.6.0 is not released.",
    "v0.6.0 has not yet been tagged.",
    "v0.6.0 isn't published.",
    "**v0.6.0** is not yet out.",
    "v0.6.0 will be released after the checkpoint.",
    "This release has yet to be tagged.",
    "v0.6.0 awaits the owner.",
    "The v0.6.0 release is pending.",
    "v0.6.0 is a candidate.",
    "v0.6.0 has not been officially released.",
    "v0.6.0 is not yet officially tagged.",
    "v0.6.0 has not launched.",
    "v0.6.0 has not been made public.",
    "v0.6.0 is not yet live.",
    "Version 0.6.0 is still not available.",
    "v0.6.0 will officially be published later.",
    "The checkpoint for v0.6.0 is still pending.",
    "The tag for v0.6.0 is still outstanding.",
    "The tag and the publication of v0.6.0 are the owner's.",
    "It is a release candidate.",
    "These are release-candidate notes.",
    "It waits until the owner tags it.",
    "It is awaiting the owner's tag.",
    "The owner has not yet tagged it.",
    "It has not yet tagged.",
    "The owner's checkpoint (docs/owner-checkpoint.md) is pending.",
    "The HTML copy is unreleased.",
    "Status: panel merged, not released.",
    "It is in progress, panel merged, not released.",
)
POST060_ACCEPTED_SENTENCES = (
    "v0.5.1 has shipped.",
    "v0.6.0 has shipped.",
    "v0.6.0 is out.",
    "v0.6.0 has now been officially released.",
    "Support for X-linked markers in v0.6.0 is not out of scope.",
    "After v0.6.0 the candidate direction is panel composition.",
    "The tag and the publication of a release are the owner's.",
    "Support for X-linked markers is not planned in v0.6.0.",
    "The version before 10.6.0 is not released.",
    "This release adds no panel entry.",
)


def _post060_location(text, where):
    headings = [line for _, line in _headings(text)]
    if where == "headings":
        return "\n".join(headings)
    if not any(line[3:].startswith(where) for line in headings):
        return ""
    return _section(text, where)


# pin move post-v0.7.0 (2027-01-01): the owner tagged v0.7.0, so V070RV.current_status_is_a_release_candidate and
# V070RV.candidate_panel_is_not_called_shipped are replaced by POST070.current_status_is_shipped on the same five
# documents. Each holds its exact shipped spans of v0.7.0 and its exact shipped-history spans of v0.6.0, once and at
# their place; none keeps a candidate or pending wording anywhere (no span is exempt); none denies or postpones the
# release of v0.6.0 or of v0.7.0; and each still states v0.5.1 as shipped with its tag.
POST070_ROADMAP_STATUS = (
    "**Status: shipped (tag v0.7.0).** The panel version and the package version were 0.7.0 at the tag. Three carrier "
    "entries were added, for twenty-seven entries in all, and the report has the medicine index. No trait row and no "
    "VKORC1 row was added; docs/panel-curation.md records why. No public array manifest is held, so array presence stays "
    "unverified.")
# (section, the shipped wording, the candidate wording that it replaced)
POST070_SPANS = {
    "README.md": (
        ("Status", "Version 0.7.0 shipped (tag v0.7.0): panel version 0.7.0 and package version 0.7.0.",
         "Version 0.7.0 is a release candidate until the owner tags it: panel version 0.7.0 and package version 0.7.0."),
        ("Known limitations (v0.7.0)", "v0.7.0 (tag v0.7.0) adds three carrier entries.",
         "v0.7.0, a release candidate until the owner tags it, adds three carrier entries."),
        ("Pick your path", "with the shipped release panel.", "with the candidate release panel.")),
    "AGENTS.md": (
        ("headings", AGENTS_STATE_HEADING, "## Current state (v0.6.0 shipped; v0.7.0 awaiting the owner's tag)"),
        ("Current state (v0.7.0 shipped",
         "v0.7.0 shipped (tagged v0.7.0): it adds those three carrier entries and an index of the medicine names that "
         "gene results print, with no new result kind.",
         "v0.7.0 is a release candidate until the owner tags it: it adds those three carrier entries and an index of the "
         "medicine names that gene results print, with no new result kind."),
        ("Current state (v0.7.0 shipped", "the shipped panel is a curated twenty-seven-entry panel",
         "the candidate panel is a curated twenty-seven-entry panel"),
        ("Roadmap to beta", "v0.7.0 (tagged v0.7.0) adds three carrier entries",
         "v0.7.0 (a release candidate until the owner tags it) adds three carrier entries")),
    "docs/getting-started.md": (
        ("What this tool does and does not do", "v0.7.0 (tag v0.7.0) adds three of the carrier entries",
         "v0.7.0 (a release candidate until the owner tags it) adds three of the carrier entries"),
        ("Next steps", "Run your own file with the shipped release panel:",
         "Run your own file with the candidate panel:")),
    "docs/owner-checkpoint.md": (
        ("preamble", "checkpoint of the v0.7.0 release.", "checkpoint of the v0.7.0 release candidate."),
        ("Current release facts", "The shipped panel also holds two discussion-prompt entries",
         "The candidate panel also holds two discussion-prompt entries"),
        ("Current release facts", "and v0.7.0 shipped (tag v0.7.0).",
         "and v0.7.0 is a release candidate until the owner tags it.")),
    "docs/roadmap.md": (
        ("v0.7.0", POST070_ROADMAP_STATUS,
         "**Status: release candidate until the owner tags it.** The panel version and the package version are 0.7.0."),),
}
POST070_HISTORY_SPANS = {
    "README.md": (
        ("Status", "v0.6.0 shipped earlier (tag v0.6.0)"),
        ("Known limitations (v0.7.0)", "v0.6.0 (tag v0.6.0) keeps the same markers and call rules and adds content fields "
                                       "to entries.")),
    "AGENTS.md": (
        ("Current state (v0.7.0 shipped",
         "v0.6.0 shipped (tagged v0.6.0): for a release-format document the template report gains a list of detected results "
         "as its first section and moves its citation tags to reference lists; where a finding has the approved field, it "
         "adds an explanation and, for a detected result only, a sentence on trait direction or frequency; `run` also writes "
         "an HTML copy of the report; there is no new panel entry and no new result kind."),
        ("Roadmap to beta", POST060_AGENTS_ITEM)),
    "docs/getting-started.md": (("What this tool does and does not do", "v0.6.0 (tag v0.6.0) keeps the same markers and "
                                 "call rules and adds content fields,"),),
    "docs/owner-checkpoint.md": (("Current release facts", "v0.6.0 shipped (tag v0.6.0),"),),
    "docs/roadmap.md": (("v0.6.0", ROADMAP_V060_STATUS),),
}
POST070_STALE_WORDINGS = POST060_STALE_WORDINGS + ("candidate panel", "candidate release panel")
POST070_VERSION = r"(?<![\d.])(?:v|version )?0\.7\.0(?!\.?\d)"
POST070_PENDING_PATTERNS = _pending_patterns(POST070_VERSION)
POST070_PENDING_CLAIMS = tuple(claim.replace("0.6.0", "0.7.0") for claim in POST060_PENDING_CLAIMS)
# claims in the shapes that only the last two patterns of _pending_patterns read, for both versions
POST070_DENIALS = (
    "We have not yet published v0.7.0.",
    "The owner has never tagged version 0.7.0.",
    "We haven't released v0.6.0.",
    "The release of v0.7.0 is not complete.",
    "The publication of v0.6.0 has not yet been completed.",
)
# claims that tagging or publishing is still to be done (code review r483 F01), for both versions
POST070_OPEN_STEPS = (
    "The owner still needs to tag v0.7.0.",
    "The owner still needs to publish v0.7.0.",
    "The owner still needs to publish v0.6.0.",
    "The owner has to tag version 0.7.0.",
    "We have yet to publish v0.6.0.",
    "The owner is going to ship v0.7.0.",
    "The owner plans to publish this release.",
    "The owner must still publish the v0.6.0 release.",
    "The owner will tag v0.7.0 after the checkpoint.",
    "The owner still needs to tag and publish v0.7.0.",
    "We still need to push the v0.7.0 tag.",
    "The owner still needs to create the tag for v0.6.0.",
    "v0.7.0 still needs to be tagged.",
    "v0.6.0 has to be published.",
    "The v0.7.0 tag still needs to be pushed.",
    "v0.7.0 still needs tagging.",
    "v0.6.0 requires a tag.",
    "Tagging v0.7.0 is still pending.",
    "The publishing of v0.6.0 remains outstanding.",
    "Tagging and publishing v0.7.0 are still open.",
    "The v0.6.0 publication is still pending.",
    "We have to tag v0.7.0.",
    "The owner should tag v0.7.0.",
    "The owner shall publish v0.7.0.",
    "The next step is to publish v0.7.0.",
    "The maintainers are going to tag v0.7.0.",
    "The owner is still to release v0.7.0.",
    "It remains to launch v0.6.0.",
    "The owner intends to ship v0.6.0.",
    "The owner is waiting to publish v0.7.0.",
    "The owner still needs to cut the v0.7.0 release.",
    "v0.7.0 must be shipped.",
    "v0.6.0 still has to be launched.",
    "v0.7.0 needs to be made public.",
    "The v0.7.0 tag still has to be created.",
    "v0.7.0 needs publishing.",
    "v0.6.0 still needs releasing.",
    "v0.7.0 still needs publication.",
    "Releasing v0.7.0 is still outstanding.",
    "Shipping v0.6.0 remains open.",
    "Publishing the v0.7.0 release is still outstanding.",
    "Tagging v0.7.0 remains open.",
    "Tagging and publishing v0.6.0 are pending.",
    "v0.7.0 must still be released.",
    "v0.6.0 still needs its tag.",
    "We still have to create the release of v0.7.0.",
    "The owner still has to make the v0.7.0 release.",
    "Tagging is still pending for v0.7.0.",
    "Publishing is still outstanding for v0.6.0.",
    "Releasing remains open for the v0.7.0 package.",
    "Shipping is pending for v0.7.0.",
    "Publication is still open for v0.6.0.",
    "The tag is still pending for v0.7.0.",
    "The release remains outstanding for v0.6.0.",
)
POST070_ACCEPTED_SENTENCES = POST060_ACCEPTED_SENTENCES + (
    "The owner ran the checkpoint before tagging v0.7.0.",
    "The owner tagged and published v0.7.0.",
    "The steps used to publish v0.6.0 are recorded.",
    "The owner no longer needs to tag v0.7.0.",
    "The owner does not need to publish v0.6.0 again.",
    "The owner doesn't need to publish v0.7.0 again.",
    "A reader never needs to tag v0.7.0.",
    # post-v0.7.0 (confirm-fix review r485 S5-F01): a negation with a short word before the lead-in
    "Readers do not even need to tag v0.7.0.",
    "Readers don't even need to publish v0.6.0.",
    "The owner does not yet need to publish v0.7.0.",
    "The owner doesn't yet have to tag v0.6.0.",
    "A reader never even needs to tag v0.7.0.",
    "The owner no longer even needs to publish v0.6.0.",
    "There is no need to tag v0.7.0 again.",
    "Readers need v0.7.0 to see the medicine index.",
    "v0.7.0 needs no new panel file.",
    "v0.7.0 is released.",
    "v0.7.0 has been tagged.",
    "v0.7.0 shipped (tag v0.7.0).",
    "The release of v0.7.0 is complete.",
    "Support for X-linked markers in v0.7.0 is not out of scope.",
)


def _post070_location(text, where):
    if where == "preamble":
        return text.split("\n## ")[0]
    return _post060_location(text, where)


def _post070_status_problems(name, text):
    """The problems of one current-status document."""
    problems = []
    flat = _flat(text)
    unmarked = re.sub(r"[*`]", "", flat)
    for version, patterns in (("v0.6.0", POST060_PENDING_PATTERNS), ("v0.7.0", POST070_PENDING_PATTERNS)):
        for pattern in patterns:
            if re.search(pattern, unmarked, re.I):
                problems.append("%s says that %s is not yet out (%s)" % (name, version, pattern))
    spans = [(where, span) for where, span, _candidate in POST070_SPANS[name]]
    for where, span in spans + list(POST070_HISTORY_SPANS[name]):
        span = _flat(span)
        if _flat(_post070_location(text, where)).count(span) != 1 or flat.count(span) != 1:
            problems.append("%s does not hold the shipped wording %r once at %r" % (name, span[:60], where))
    for old in POST051_OLD_WORDINGS + POST070_STALE_WORDINGS:
        if old in unmarked.lower():
            problems.append("%s states a status in the wording %r" % (name, old))
    paragraphs = [_flat(p) for p in re.split(r"\n\s*\n", text)]
    if not any(POST051_SHIPPED.search(p) for p in paragraphs):
        problems.append("%s names no paragraph that states v0.5.1 as shipped with its tag" % name)
    return problems


def _post070_current_status_wording():
    """See the comment above. Controls, each through the one checker and each a changed copy that is refused: every span
    removed, repeated or moved; every candidate wording put back in place of its shipped span, or added beside it; every
    pending claim about either version added; and a copy without the v0.5.1 tag statement. True sentences stay
    accepted."""
    _require("the gate covers exactly the five current-status documents",
             [name for name, _ in POST051_STATUS_DOCS] == list(POST070_SPANS) == list(POST070_HISTORY_SPANS) == [
                 "README.md", "AGENTS.md", "docs/getting-started.md", "docs/owner-checkpoint.md", "docs/roadmap.md"])
    _require("the gate checks both older wordings",
             POST051_OLD_WORDINGS == ("in progress, panel merged, not released", "panel merged, not released"))

    def words(span):
        return r"\s+".join(re.escape(word) for word in span.split())

    for name, path in POST051_STATUS_DOCS:
        text = _read(path)
        problems = _post070_status_problems(name, text)
        _require("; ".join(problems), not problems)
        controls = {"no v0.5.1 tag statement": POST051_SHIPPED.sub("v0.5.1", text)}
        spans = [span for _where, span, _candidate in POST070_SPANS[name]]
        spans += [span for _where, span in POST070_HISTORY_SPANS[name]]
        for n, span in enumerate(spans):
            span = _flat(span)
            gone = re.sub(words(span), "", text)
            controls["span %d removed" % n] = gone
            controls["span %d twice" % n] = text + "\n\n" + span + "\n"
            controls["span %d moved" % n] = gone + "\n\n## Elsewhere\n\n" + span + "\n"
        for n, (_where, span, candidate) in enumerate(POST070_SPANS[name]):
            controls["candidate wording %d back" % n] = re.sub(words(_flat(span)), lambda _m: candidate, text)
            controls["candidate wording %d added" % n] = text + "\n\n" + candidate + "\n"
        for label, changed in controls.items():
            _require("%s control: %s changes nothing" % (name, label), changed != text)
            _require("%s control: %s is not refused" % (name, label), _post070_status_problems(name, changed))
        missed = [claim for claim in POST060_PENDING_CLAIMS + POST070_PENDING_CLAIMS + POST070_DENIALS + POST070_OPEN_STEPS
                  if not _post070_status_problems(name, text + "\n\n" + claim + "\n")]
        _require("%s control: a pending claim is not refused: %r" % (name, missed), not missed)
        wrong = [sentence for sentence in POST070_ACCEPTED_SENTENCES
                 if _post070_status_problems(name, text + "\n\n" + sentence + "\n")]
        _require("%s control: a true sentence is refused: %r" % (name, wrong), not wrong)
    limitations = _flat(_section(_read(README), "Known limitations (v0.7.0)"))
    _require("the README limitations bullet carries the approved status sentence", POST051_README_LIMITATION in limitations)
    for (name, path), sentence in zip((POST051_STATUS_DOCS[0], POST051_STATUS_DOCS[2], POST051_STATUS_DOCS[3]),
                                      POST051_APPROVED_SENTENCES):
        _require("%s carries the approved status sentence %r" % (name, sentence), sentence in _flat(_read(path)))
    return True


# v0.7.0 S4: the curation record of this release, directly after the record of the panel merge
V070RV_PANEL_RECORD = (
    "- v0.7.0 release verification (release candidate until the owner tags): `panel_version` is 0.7.0 in the three data "
    "files, and the package and pipeline versions are 0.7.0. The panel is the offline rebuild with the same recipe as the "
    "v0.7.0 panel merge above, and its only difference from that panel is the version stamp; the entries, the gene tables, "
    "the sources and the build command are unchanged.")


def _v070rv_curation_record():
    lines = _read(CURATION).split("\n")
    _require("the release record of v0.7.0, once", lines.count(V070RV_PANEL_RECORD) == 1)
    _require("directly after the panel-merge record",
             lines[lines.index(V070RV_PANEL_RECORD) - 1].startswith("- v0.7.0 panel merge (S3): "))
    return True


# v0.7.0 S4 fix: the reader's guide says where a medicine name stands when a report has no medicine index, directly after
# the list of the report's parts
V070RV_GUIDE_INDEX_SENTENCE = (
    "An accepted full-mode report has no separate medicine index. When a gene result names a medicine, the name appears "
    "in Pharmacogenomics.")
V070RV_GUIDE_LAST_PART = "- **Limitations:** what this report cannot tell you."


def _v070rv_guide_index_problems(text):
    """The problems of the sentence and its place in a copy of docs/getting-started.md."""
    paragraphs = [_flat(p) for p in re.split(r"\n\s*\n", _section(text, "Reading the report"))]
    if paragraphs.count(V070RV_GUIDE_INDEX_SENTENCE) != 1 or _flat(text).count(V070RV_GUIDE_INDEX_SENTENCE) != 1:
        return ["the medicine-index sentence is not one paragraph of Reading the report, once"]
    position = paragraphs.index(V070RV_GUIDE_INDEX_SENTENCE)
    before = paragraphs[position - 1] if position else ""  # index -1 would read the last paragraph
    if not (before.startswith("- **Provenance:**") and before.endswith(V070RV_GUIDE_LAST_PART)):
        return ["the medicine-index sentence does not stand directly after the list of report parts"]
    return []


def _v070rv_guide_index_sentence():
    text = _read(GETTING_STARTED)
    problems = _v070rv_guide_index_problems(text)
    _require("; ".join(problems), not problems)
    paragraph = "An accepted full-mode report has no separate medicine index."
    start = text.index(paragraph)
    written = text[start:text.index("\n\n", start) + 2]
    gone = text.replace(written, "")
    listed = "The template report has these parts, in order:\n\n"
    heading = "## Reading the report\n\n"
    parts = text[text.index(listed) + len(listed):start]
    controls = {
        "removed": gone,
        "repeated": text.replace(written, written + written),
        "before the list": gone.replace(listed, listed + written),
        "under another heading": gone + "\n\n## Elsewhere\n\n" + written,
        "first in the section, the list last": gone.replace(parts, "").replace(heading, heading + written)
        .replace("## Glossary", parts + "## Glossary"),
        "a later paragraph of the section": gone.replace("`report.html` holds", written + "`report.html` holds")
        .replace(written + "`report.html` holds", "Another paragraph.\n\n" + written + "`report.html` holds"),
        "the index claim reversed": text.replace("has no separate", "has a separate"),
        "the place of the name reversed": text.replace("appears in Pharmacogenomics.",
                                                       "does not appear in Pharmacogenomics."),
    }
    for label, changed in controls.items():
        _require("control: %s changes nothing" % label, changed != text)
        _require("control: %s is not refused" % label, _v070rv_guide_index_problems(changed))
    return True


V060RV_README_PANEL = (
    "merged for v0.5.0 (tagged v0.5.0) and unchanged in v0.5.1; v0.6.0 keeps the same markers and call rules and adds "
    "content fields (direction, frequency, explanation) to entries. It is built reproducibly from public references.")
V060RV_CHECKPOINT_CHANGES = (  # pin move v0.7.0 S4: the changes of this release
    "v0.7.0 adds three carrier entries (PAH, GATM, RPE65) and an index of the medicine names that gene results print, "
    "adds a caution to a detected copy of one of the three, and rewords the end of a shortened medicine list, with no "
    "new result kind and no change to how a call is made for an earlier entry.")
V060RV_CHECKPOINT_PAGE = (
    "You can also open `$PRIV/out-<commit>/report.html` in a browser on the same machine; it loads nothing from the "
    "network.")
V060RV_CHECKPOINT_READ = (  # pin move v0.7.0 S4: the carrier results and the medicine index are read too
    "Read the list of detected results, the carrier results, the medicine index and, where present, the sentences on "
    "direction, frequency and explanation for wording you would not want in a report; if any sentence reads as advice, a "
    "prediction about you or a reassurance, report `defect-suspected`.")
V060RV_PANEL_RECORD = (
    "- v0.6.0 release verification (amended: r408-RV; release candidate until the owner tags): `panel_version` is 0.6.0 in "
    "the three data files, and the package and pipeline versions are 0.6.0. The panel is the offline rebuild with the "
    "same recipe as the v0.6.0 content data above (the test helper that "
    "`R255.the_three_files_reproduce_from_the_merge_and_the_rebuild` runs: the frozen inputs, the approved content list, "
    "the same flags and the same source labels), and its only difference from the panel of the v0.6.0 content build is "
    "the version stamp; the entries, the gene tables, the sources and the build command above are unchanged.")


def _v060rv_release_sentences():
    """S5: the README panel paragraph, the three owner-checkpoint passages and the panel record read as approved, once."""
    _require("the README panel paragraph", _flat(_release_section()).count(V060RV_README_PANEL) == 1)
    checkpoint = _flat(_read(CHECKPOINT))
    for label, sentence in (("what changes", V060RV_CHECKPOINT_CHANGES), ("the page", V060RV_CHECKPOINT_PAGE),
                            ("what to read", V060RV_CHECKPOINT_READ)):
        _require("the checkpoint states %s as approved, once" % label, checkpoint.count(sentence) == 1)
    _require("the checkpoint no longer says to read the new sections only",
             "Read the new sections for wording" not in checkpoint)
    _require("the panel record of this release, once", _read(CURATION).split("\n").count(V060RV_PANEL_RECORD) == 1)
    return True


def _r268_loop_spec_section():
    """r268: the S4 FIX r268 record is the last section of docs/loop-spec.md: the scope, the owner answer, the sentences
    changed, the hits classified as current status or history, the new gate, the acceptance of R267-F2, the pin moves and
    the exact-tail and section-order pin moves; no model name, machine path, URL or amount; no claim that anything is
    released."""
    text = _read(LOOP_SPEC)
    _require("one r268 heading", text.count(LOOP_SPEC_R268_HEADING) == 1)
    section = text[text.index(LOOP_SPEC_R268_HEADING):].splitlines()
    for line in LOOP_SPEC_R268_LINES:
        _require("the r268 record lacks %r" % line[:60], line in section)
    body = "\n".join(LOOP_SPEC_R268_LINES)
    for word in ("**Scope (fix r268).**", "\"Accept recommendations\"", "R267-F1", "R267-F2", "**Sentences changed (R267-F1).**",
                 "in progress, panel merged, not released", "**Hits classified.**", "history",
                 "`R268.current_status_is_a_release_candidate`", "**R267-F2 (accepted).**", "capitalizes the first letter",
                 "docs/accepted-limits.md is unchanged", "**Pin moves (fix r268).**", "`_strip_shipped`",
                 "the r266 record becomes second to last"):
        _require("the r268 record lacks %r" % word, word in body)
    names = ["".join(parts) for parts in (("Op", "us"), ("Son", "net"), ("Cla", "ude"), ("Lu", "na"), ("S", "ol"))]
    for banned in names + ["/Users/", "/private/", "/home/", "$", "EUR", "USD", "https://"]:
        _require("no model name, machine path, URL or amount (%d characters)" % len(banned), banned not in body)
    _require("the record claims no release (the status is a release candidate until the owner tags)",
             not re.search(r"\b(?:is|was|has been|have been|are|were) (?:released|published|tagged)\b", body))
    problems = _generic_problems_in("\n".join(section), "loop-spec record")
    _require("the appended record is generic text and American English: %s" % "; ".join(problems), not problems)
    _require("the record is the second-to-last section", [ln for _, ln in _headings(text)][-8] == LOOP_SPEC_R268_HEADING)  # pin move r270: the v0.5.1 S1 record follows, r295, v0.7.0 S0
    return True


def _r270_loop_spec_section():
    """r270: the v0.5.1 S1 record is the last section of docs/loop-spec.md: the confirmed brief revision 1 (items 1 to 9),
    the owner answers Q1 to Q5, and the D1 record (the rule, the amendment, the tests, the pin moves and the exact-tail
    and section-order pin moves); no model name, machine path, URL or amount; no claim that anything is released."""
    text = _read(LOOP_SPEC)
    _require("one r270 heading", text.count(LOOP_SPEC_R270_HEADING) == 1)
    section = text[text.index(LOOP_SPEC_R270_HEADING):].splitlines()
    for line in LOOP_SPEC_R270_LINES:
        _require("the r270 record lacks %r" % line[:60], line in section)
    body = "\n".join(LOOP_SPEC_R270_LINES)
    for word in ("**Brief revision 1 (2026-12-10).**", "**Brief 1 (objective and deliverable).**", "**Brief 2, D1 (issue 23, regression).**",
                 "**Brief 2, D8 (gates).**", "**Brief 3 (scope and exclusions).**", "**Brief 4 (constraints).**",
                 "**Brief 5 (work list).**", "**Brief 6 (quantitative goals).**", "**Brief 7 (autonomy).**",
                 "**Brief 8 (tier and priorities).**", "**Brief 9 (limits).**", "**Owner answer Q1 (scope).**",
                 "**Owner answer Q5 (branch).**", "created from the v0.5.0 tag", "**D1 rule (build r270, issue 23).**",
                 "at least 20 X calls and more than 5%", "`(amended: r270-SX)`", "No clause is removed",
                 "never makes an X call hemizygous", "`R270.char_*`", "`R270.rc2_sex_inference_amendment_text`",
                 "`RC.s2_x_sex_fixtures`", "`RC.r185_markers_at_their_clauses`", "the golden-hash tests pass unchanged",
                 "the r268 record becomes second to last"):
        _require("the r270 record lacks %r" % word, word in body)
    # r274 (S1-R273-F2): the edge-test sentence is the corrected one, and the D1 summary keeps the amended sentence order
    _require("the r270 record states the edge tests' real scope",
             "The named edge tests exercise raw parsing and sex inference directly. Separate tests exercise the real "
             "annotation path for the end-to-end male-like and never-hemizygous examples." in body
             and "go through the real annotate path" not in body)
    d1 = [ln for ln in LOOP_SPEC_R270_LINES if ln.startswith("- **D1 rule (build r270")][0]
    order = ["`unknown` in either case", "meets neither conflict condition infers `male`",
             "A file with no Y call is unchanged.", "The 5% threshold is the same one"]
    _require("the D1 summary keeps the sentence order: both conflicts, the male fallback, no Y call, the threshold",
             all(w in d1 for w in order) and [d1.index(w) for w in order] == sorted(d1.index(w) for w in order))
    for n in range(1, 9):
        _require("the record states D%d" % n, "**Brief 2, D%d" % n in body)
    for n in range(1, 6):
        _require("the record states Q%d" % n, "**Owner answer Q%d" % n in body)
    names = ["".join(parts) for parts in (("Op", "us"), ("Son", "net"), ("Cla", "ude"), ("Lu", "na"), ("S", "ol"),
                                           ("Fa", "ble"), ("Ha", "iku"), ("GP", "T-"), ("Co", "dex"))]
    for banned in names + ["/Users/", "/private/", "/home/", "$", "EUR", "USD", "https://"]:
        _require("no model name, machine path, URL or amount (%d characters)" % len(banned), banned not in body)
    _require("the record claims no release (the status is a release candidate until the owner tags)",
             not re.search(r"\b(?:is|was|has been|have been|are|were) (?:released|published|tagged)\b", body))
    problems = _generic_problems_in("\n".join(section), "loop-spec record")
    _require("the appended record is generic text and American English: %s" % "; ".join(problems), not problems)
    _require("the record is the third-to-last section", [ln for _, ln in _headings(text)][-7] == LOOP_SPEC_R270_HEADING)  # pin move r295: the v0.6.0 S0 run sheet record follows, v0.7.0 S0
    return True


def _r274_loop_spec_section():
    """r274: the v0.5.1 S1 FIX r274 record is the last section of docs/loop-spec.md: the scope, the owner's brief
    revision 2 (dated 2026-12-11) with its clarification quoted whole, the accepted boundary observation with its
    evidence and "no accepted-limits row", the two findings, the pin moves and the exact-tail and section-order moves;
    no model name, machine path, URL or amount; no claim that anything is released."""
    text = _read(LOOP_SPEC)
    _require("one r274 heading", text.count(LOOP_SPEC_R274_HEADING) == 1)
    section = text[text.index(LOOP_SPEC_R274_HEADING):].splitlines()
    for line in LOOP_SPEC_R274_LINES:
        _require("the r274 record lacks %r" % line[:60], line in section)
    body = "\n".join(LOOP_SPEC_R274_LINES)
    clarification = ("\"The shipped panel entries, findings, report claim text and pinned golden outputs remain byte-identical. "
                     "The Provenance line may display a different inferred-sex value for inputs whose inference changes under D1.\"")
    _require("brief revision 2 is dated 2026-12-11 and quotes the owner's clarification whole",
             "**Brief revision 2 (2026-12-11).** The owner confirmed this clarification of the brief: " + clarification in body)
    _require("the accepted boundary observation is dated and records the evidence, the owner's acceptance and the register",
             "**Accepted boundary observation (2026-12-11).**" in body and "neutral at 19 X calls" in body
             and "single-copy statement at 20 and 21 X calls" in body and "allele-agreement guard" in body
             and "Both reviewers observed" in body and "no accepted-limits row is added" in body
             and "docs/accepted-limits.md is unchanged" in body)
    for word in ("**Scope (fix r274).**", "**R271-F1 (fixed).**", "**S1-R273-F2 (fixed).**", "**Pin moves (fix r274).**",
                 "20 X calls with 1 heterozygous is male, with 2 is unknown", "`R274.loop_spec_fix_record`",
                 "the r270 record becomes second to last"):
        _require("the r274 record lacks %r" % word, word in body)
    names = ["".join(parts) for parts in (("Op", "us"), ("Son", "net"), ("Cla", "ude"), ("Lu", "na"), ("S", "ol"),
                                           ("Fa", "ble"), ("Ha", "iku"), ("GP", "T-"), ("Co", "dex"))]
    for banned in names + ["/Users/", "/private/", "/home/", "$", "EUR", "USD", "https://"]:
        _require("no model name, machine path, URL or amount (%d characters)" % len(banned), banned not in body)
    _require("the record claims no release (the status is a release candidate until the owner tags)",
             not re.search(r"\b(?:is|was|has been|have been|are|were) (?:released|published|tagged)\b", body))
    problems = _generic_problems_in("\n".join(section), "loop-spec record")
    _require("the appended record is generic text and American English: %s" % "; ".join(problems), not problems)
    _require("the record is the second-to-last section (the v0.5.1 S2 follow-ups record follows it)",
             [ln for _, ln in _headings(text)][-6] == LOOP_SPEC_R274_HEADING)  # pin move r276, r295, v0.7.0 S0
    return True


# r294 (F-01 of code review r293): the classification bullet of the r292 record, corrected. It states the counts of
# one exact command at two commits that cannot move, and it pins the bullet exactly.
R294_CLASSIFICATION_BULLET = r'''- **Classification of "0.5.0".** Every count of this bullet is the result of one exact command, `git grep -n '0\.5\.0'`, run at a named commit that cannot move (lines are its output lines, files are the distinct paths it names). No count of the final tip is stated, because every edit of this record and of its pin changes the count of the tip itself. At the base 2d7eb80 the command finds 420 lines in 37 tracked files; at the version commit 70ca990 it finds 357 lines in 28 files. The 357 of the first wording of this bullet was the count at 70ca990, taken before this record was added; that wording called it the count of the tip and said that all of those lines were history, and both statements were wrong. The lines are of two kinds. Kept as history or as the shipped release: the earlier records of this file, the capture-pack labels and pack names inside the data files and docs/panel-curation.md, the accepted-limits rows, the three contract documents ("approved contract for v0.5.0"), the fixtures named raw.v050.*, the v0.5.0 statements that now say shipped, and the comments of tests and tools that name a v0.5.0 build. Kept as the previous version: the pins and tests that name 0.5.0 as the version before this one (in tests/test_docs_release.py, tests/test_contracts.py and tests/test_release_panel.py) and the documents that name v0.5.0 as the release before this patch release. Current version (changed): pyproject.toml, `__version__`, `PIPELINE_VERSION`, the three `panel_version` lines, DESIGN.md, the two strings of scripts/loop_mutations.py, the status statements of README.md, AGENTS.md, docs/getting-started.md, docs/reference-data.md, docs/owner-checkpoint.md and docs/roadmap.md, the panel record and panel hash line of docs/panel-curation.md, and the version pins of tests/test_cli.py, tests/test_docs_release.py, tests/test_release_panel.py and tests/test_contracts.py. Every statement of the current version says 0.5.1: `R292.version_statements_name_the_current_version` pins that for README.md, AGENTS.md, DESIGN.md, docs/getting-started.md, docs/reference-data.md, docs/owner-checkpoint.md and docs/roadmap.md (no 0.5.0 outside a history statement) and for the two version strings of scripts/loop_mutations.py. `R294.classification_counts_are_recomputed` recomputes the two counts from Git; where Git or either commit is not available it is skipped and prints the reason.'''


# r292: the v0.5.1 S3 release verification record (the version policy 0.5.1, the rebuild, the byte diff, the classification, the gates)
LOOP_SPEC_R292_HEADING = '## v0.5.1 run: S3 release verification (decisions log)'
LOOP_SPEC_R292_LINES = (
    '- **Scope (release verification r292).** S3 release verification of v0.5.1 (run type directed, definitions of done D7 and D8 of the brief): the version policy 0.5.1, the release-candidate documents and the whole-entry-point gates. It changes no schema file, no guard, no hook, no workflow, no contract document, no staged data file and no accepted-limits row.',
    '- **Version policy (D7, owner answer Q2).** The package version, `__version__`, `PIPELINE_VERSION` and the `panel_version` of data/targets.release.json, data/targets.release-evidence.json and data/targets.release-panel.json move to 0.5.1 together, in this release verification and nowhere earlier; `python -m snp_insights --version` prints `snp-insights 0.5.1`. The two version strings of the S4 mutation list in scripts/loop_mutations.py follow (verification tooling, edited for those two strings only and never run).',
    '- **Rebuild (same recipe as v0.5.0).** The targets file and the evidence file are merge outputs and keep the stamp of their nine-entry base, so the stamp line is the only edit and is the same bytes as repeating the merge. The panel is the offline rebuild of the test helper `_staged_combined_build` (the helper that `R255.the_three_files_reproduce_from_the_merge_and_the_rebuild` runs: the frozen inputs, the same flags and the same source labels; the build tool reads the stamp from the targets file); its bytes equal the panel file with the stamp edit. No change to tools/build_panel.py was needed.',
    "- **Byte diff.** `git diff -U0` of data/ between the base and the tip shows exactly three changed lines: the `panel_version` line of each of the three release files (0.5.0 to 0.5.1). Every other data file, data/targets.release-pgx.json and data/targets.release-fast-track.json included, is byte-identical, and the panel's source labels, sources and entries are unchanged. `R292C.the_three_release_data_files_differ_from_their_bytes_only_in_panel_version` pins the three files with only the stamp removed, and `R292C.release_layer_documents_reports_and_claims_differ_only_in_the_pipeline_version` pins the document, the rendered report and the claims of all fifteen synthetic release fixtures with only the pipeline version replaced; both passed on the base and pass unmodified after the change.",
    R294_CLASSIFICATION_BULLET,
    "- **Gates and counts (final commit, foreground, host Git variables unset, scratch temp directory).** test_pipeline 1822/0, guard in full mode clean, test_release_panel 561/0, test_docs_release 151/0, test_guard 208/0, test_tmp_hygiene 198/0 (the TMP11 peak of the run at the version commit was 51,552,176 bytes against the unchanged 54,000,000 bound, 0 new entries), test_cli 53/0, test_suggest_targets 52/0, test_contracts 280/0; the schema pass is test_pipeline 1834/0 and test_contracts 286/0. The base had pipeline 1817, release_panel 559, docs_release 148 and the same counts elsewhere; the new gates are the two R292C gates, `R292.roadmap_v051_section`, `R292.version_statements_name_the_current_version` and this record's gate.",
    '- **Pin moves (release verification).** Version and status pins only. In tests/test_release_panel.py: the two panel shape checkers and their invented inputs, the version-literal gates, `REVIEWED_PANEL_SHA256`, `S3B10_SHIPPED_SHA256` (the three files), `S3B10_FT_DIGEST`, `STAGED_COMBINED_DIGEST` and the thirty digests of `R256_RELEASE_PINS`. In tests/test_contracts.py: 24 digests of `CHAR9_DIGESTS`, `S2R7_CHAR_DIGESTS`, `S2C5_RAW_SEX_DIGESTS`, `S2R7F_BASE_PAYLOADS` and `S2R7F_R259_PAYLOADS` (the four IR digests did not move). With `PIPELINE_VERSION` and the nine-entry stamp set back to 0.5.0 every old digest is reproduced, so only the version stamp moved. In tests/test_docs_release.py: `EXPECTED_VERSION`, `V040_VERSION`, `README_STATUS`, `AGENTS_STATE_HEADING`, `AGENTS_STATE_PARAGRAPH`, the AGENTS roadmap item 2, the README limitation key, the release-wording pins, `ROADMAP_V050_STATUS` (v0.5.0 now reads shipped), the roadmap heading list (the v0.5.1 section is new), the status gate `R268.current_status_is_a_release_candidate` (it now reads 0.5.1, and its approved sentences name v0.5.1) and the controls that edit the AGENTS state. In tests/test_cli.py: the `--version` text. The method hash of docs/panel-curation.md did not move (the new bullet follows the Tables heading); the panel hash line of that document moved with the panel file.',
    '- **Owner decisions of 2026-12-12 (recorded from the handoff).** (1) The note about the Python versions in docs/orchestrator-prompt.md is deferred and is not touched; it is mentioned at the release. (2) The TMP11 bound stays 54,000,000; this release verification changes only version stamps. (3) The host Git variables that make `ENV.history_scan_refuses_generically` fail when inherited are not changed here; filing the issue is an owner step after the release, because agents do not change remote state; it is mentioned at the release. (4) The cleanup list of the S2 stage is approved at the end of the run together with the lists of S1 and S3; nothing is deleted now.',
    '- **Register (release verification r292).** No accepted-limits row is added.',
    '- **Exact-tail and section-order pins (release verification r292).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, and the section-order assertions of the earlier records move one place, because this record follows them: the S2 follow-ups record becomes second to last.',
)


def _r276_loop_spec_section():
    """r276: the v0.5.1 S2 follow-ups record is the last section of docs/loop-spec.md: the D5 subsection (issue 27) with
    the scope, the old behavior, the new messages described without quoting a key, the test, the search, the pin moves
    and the register; no model name, machine path, URL or amount; no claim that anything is released. Later S2 tickets
    append their subsections to this section."""
    text = _read(LOOP_SPEC)
    _require("one r276 heading", text.count(LOOP_SPEC_R276_HEADING) == 1)
    section = text[text.index(LOOP_SPEC_R276_HEADING):].splitlines()
    for line in LOOP_SPEC_R276_LINES:
        _require("the r276 record lacks %r" % line[:60], line in section)
    body = "\n".join(LOOP_SPEC_R276_LINES)
    for word in ("### D5 (issue 27, build r276)", "**Scope (build r276).**", "**Old behavior.**", "**New messages.**",
                 "**Test (build r276).**", "**Search (build r276).**", "**Pin moves (build r276).**",
                 "**Register (build r276).**", "`superset_table`", "stage2/haplotype.py", "name the gene and the field",
                 "print no part of the key or the base", "`ValueError`",
                 "`R276.superset_table_refusals_name_the_field_not_the_key`", "`R276.loop_spec_followups_record`",
                 "No accepted-limits row is added"):
        _require("the r276 record lacks %r" % word, word in body)
    _require("the record quotes no old message", "superset allele %r" not in body and "names %r" not in body)
    names = ["".join(parts) for parts in (("Op", "us"), ("Son", "net"), ("Cla", "ude"), ("Lu", "na"), ("S", "ol"),
                                           ("Fa", "ble"), ("Ha", "iku"), ("GP", "T-"), ("Co", "dex"))]
    for banned in names + ["/Users/", "/private/", "/home/", "$", "EUR", "USD", "https://"]:
        _require("no model name, machine path, URL or amount (%d characters)" % len(banned), banned not in body)
    _require("the record claims no release (the status is a release candidate until the owner tags)",
             not re.search(r"\b(?:is|was|has been|have been|are|were) (?:released|published|tagged)\b", body))
    problems = _generic_problems_in("\n".join(section), "loop-spec record")
    _require("the appended record is generic text and American English: %s" % "; ".join(problems), not problems)
    _require("the record is the third-to-last section (the S3 release verification and v0.6.0 S0 records follow it)", [ln for _, ln in _headings(text)][-5] == LOOP_SPEC_R276_HEADING)  # pin move r292, r295, v0.7.0 S0
    return True


def _r292_loop_spec_section():
    """r292: the v0.5.1 S3 release verification record is the second-to-last section of docs/loop-spec.md: the scope, the version
    policy, the rebuild, the byte diff, the classification of the 0.5.0 lines, the gates and counts, the pin moves, the
    owner decisions of the handoff and the exact-tail pin move; no accepted-limits row; no model name, machine path, URL
    or amount; no claim that anything is released."""
    text = _read(LOOP_SPEC)
    _require("one r292 heading", text.count(LOOP_SPEC_R292_HEADING) == 1)
    section = text[text.index(LOOP_SPEC_R292_HEADING):].splitlines()
    for line in LOOP_SPEC_R292_LINES:
        _require("the r292 record lacks %r" % line[:60], line in section)
    body = "\n".join(LOOP_SPEC_R292_LINES)
    for word in ("**Scope (release verification r292).**", "**Version policy (D7, owner answer Q2).**",
                 "**Rebuild (same recipe as v0.5.0).**", "**Byte diff.**", "**Classification of \"0.5.0\".**",
                 "**Gates and counts", "**Pin moves (release verification).**", "**Owner decisions of 2026-12-12",
                 "**Register (release verification r292).**", "**Exact-tail and section-order pins (release verification r292).**",
                 "`_staged_combined_build`", "exactly three changed lines", "`panel_version`", "`PIPELINE_VERSION`",
                 "`snp-insights 0.5.1`", "never run", "420 lines in 37 tracked files", "357 lines in 28 files",
                 "`R292C.the_three_release_data_files_differ_from_their_bytes_only_in_panel_version`",
                 "`R292C.release_layer_documents_reports_and_claims_differ_only_in_the_pipeline_version`",
                 "54,000,000", "docs/orchestrator-prompt.md", "is deferred", "after the release",
                 "nothing is deleted now", "No accepted-limits row is added"):
        _require("the r292 record lacks %r" % word, word in body)
    names = ["".join(parts) for parts in (("Op", "us"), ("Son", "net"), ("Cla", "ude"), ("Lu", "na"), ("S", "ol"),
                                           ("Fa", "ble"), ("Ha", "iku"), ("GP", "T-"), ("Co", "dex"))]
    for banned in names + ["/Users/", "/private/", "/home/", "$", "EUR", "USD", "https://"]:
        _require("no model name, machine path, URL or amount (%d characters)" % len(banned), banned not in body)
    _require("the record claims no release (the status is a release candidate until the owner tags)",
             not re.search(r"\b(?:is|was|has been|have been|are|were) (?:released|published|tagged)\b", body))
    problems = _generic_problems_in("\n".join(section), "loop-spec record")
    _require("the appended record is generic text and American English: %s" % "; ".join(problems), not problems)
    _require("the record is the second-to-last section (the v0.6.0 S0 run sheet record follows it)", [ln for _, ln in _headings(text)][-4] == LOOP_SPEC_R292_HEADING)  # pin move r295: the v0.6.0 S0 run sheet record follows, v0.7.0 S0
    # pin move v0.6.0 S5b: the register goes on after AL-071 with the v0.6.0 rows, none of them of the r292 verification
    # pin move v0.6.0 S5 (owner decision G25): one more v0.6.0 row, AL-089
    # pin move v0.7.0 S0: AL-090 to AL-093 are the v0.7.0 S0 rows, none of them of the r292 verification
    # pin move v0.7.0 S1 (owner accepted S1-F02, 2026-12-31): AL-094 is a v0.7.0 S1 row, not of the r292 verification
    # pin move v0.7.0 S2: AL-095 to AL-097 are v0.7.0 S2 rows, none of them of the r292 verification
    # pin move v0.7.0 S3 and S4: AL-098 to AL-101 are v0.7.0 rows, none of them of the r292 verification
    _require("no accepted-limits row was added by the release verification",
             [r for r in re.findall(r"^\| (AL-\d{3}) \|", _read(os.path.join(DOCS, "accepted-limits.md")), re.M)
              if r > "AL-071"] == ["AL-%03d" % n for n in range(72, 102)])
    return True


# r295: the v0.6.0 S0 run sheet record, with the catch-up record for pull requests 32 and 33
LOOP_SPEC_V060S0_HEADING = '## v0.6.0 run: S0 run sheet (decisions log)'
LOOP_SPEC_V060S0_LINES = (
    '- **Scope.** The v0.6.0 run, "Readable report", is the v0.6.0 section of docs/roadmap.md: the template report says more about each finding and is easier to read, with no new panel entry and no new result kind. Six items: a detected-first section; trait direction; frequency context; explanation texts; citations moved to a reference list at the end of each section; and one self-contained HTML file written by `run`. Panel composition comes after this run and is not part of it.',
    "- **Stages and risk tiers.** S0 report-content contract (HIGH); S1 data fields (HIGH); S2 curated texts (HIGH); S3 template and layout (STANDARD, HIGH if it changes a health sentence beyond the contract's list); S4 HTML report (STANDARD, built twice and compared); S5 release verification (STANDARD). A tier is never lowered.",
    "- **Definition of done.** The six items are built to the approved contract, tested and independently reviewed stage by stage; every explanation text and both direction values have the owner's approval; the verification entry point and the schema pass are green at the final commit in a fresh clone with 0 new system-temp entries; mutants are rerun and survivors classified; every reviewer report passes the validator; accepted limits are approved and recorded; AL-049 is closed or reworded; this file records the run; the owner reports the private checkpoint.",
    '- **Exclusions.** No change to which markers are read or how a call is made, to the wording ceiling of an existing contract, or to model narration. No change to scripts/guard.py, hooks/, .github/ or docs/security.md unless an approved ticket names the exact change. No APOE and no re-evaluation of excluded variants. Issues 8 and 29 stay open.',
    '- **Owner decisions (2026-12-22).** O1: the direction of v0.6.0 is the readable report. O2: the six items above are the scope. O3: trait direction is stated in the report; this supersedes decision D-6 of the v0.3.0 plan and is meant to close AL-049. O4: explanations are one or two code-owned sentences per condition, measure or gene, each tied to a cited public source. O5: a local HTML report is added beside the Markdown report. O6: frequency wording is a range across the gnomAD population groups, not one overall figure; the report never infers the reader\'s ancestry and says nothing about which group applies. O7: the private checkpoint of v0.5.1 is done, outcome "ok" (commit 12c4079ee570511c9359a4d642d2aeaa2be87e2b).',
    "- **Answers to the planning questions (2026-12-22).** Frequency sentences cover single-marker findings only; a pharmacogenomic gene result gets none in v0.6.0. One new frozen capture of gnomAD population-group frequencies is allowed for the curated public rsIDs of the shipped single-marker entries, and it is the only network use of the run. The package version, `__version__`, `PIPELINE_VERSION` and every `panel_version` move to 0.6.0 in S5 only; the findings schema version changes in S1. Ticket numbers continue the project's sequence.",
    '- **Failure priorities, in order.** 1: a sentence that misstates a result (a wrong direction or frequency, a detected-first line for a finding that was not detected, absence that reads as reassurance). 2: wording that reads as advice, a diagnosis, a dose, a treatment change or a personal risk figure. 3: a number or claim with no cited field, or a weaker validator. 4: a privacy slip. 5: an unintended change to a shipped finding or sentence. 6: raw-file text reaching the HTML page as markup. 7: a gate that cannot fail.',
    '- **Severity.** CRITICAL: the report states or implies something false about a result, or reads as advice or a personal risk figure; or private data leaves the machine, including an HTML file that loads from the network. HIGH: a claim or number with no cited field; a validator that accepts what it must reject; a weaker file mode or guard; raw-file text reaching the page as markup; an unintended change to a shipped finding or sentence. MEDIUM: a defect in behavior or verification that does not yet put a wrong statement in a report, including a gate that cannot fail (HIGH when it is the only check of a CRITICAL or HIGH risk); a tracked record that misstates behavior. LOW: clarity or maintenance, with no effect on results or checks.',
    '- **Catch-up record.** Two pull requests of 2026-12-22 were made outside the build loop. Pull request 32 (commit 773183e) marked v0.5.1 as shipped and replaced the gate `R268.current_status_is_a_release_candidate` with `POST051.current_status_is_shipped`. Pull request 33 (commit add2900) added the v0.6.0 section to docs/roadmap.md and the gate `V060P.roadmap_planned_section`.',
)


# v0.6.0 S1 (D10): one bullet under the S0 heading, the last line of that section
LOOP_SPEC_V060S1_LINE = (
    "- **S1 plan decisions (2026-12-23).** D1: every finding of the first plan review is applied to the plan sheet, with each variant's identity checked again on the panel actually used. D2: S1 is built in two tickets, with the validator rule in place before any content is accepted. D3: S3 adds the two explanation rows of RD-82; S1 does not. D4: S1 creates the projection helper and its points before any pin moves. D5: the content list stores the hash of the capture manifest, which binds every capture file and the disjointness statement; S2 verifies the actual bytes; the value is null only for the empty list. D6: each added sentence of RD-82 is its own paragraph between two comment lines. D7: the source ids of the gwas, genereviews and medgen forms and the text id have fixed patterns. D8: a record that contradicts its entry stops the build, too little comparable data gives no field, missing historical evidence stops the build, and rs6025 and rs10741657 get no frequency record. D9: no command and no option supplies its own approved list. D10: this record is a bullet under the current heading, without a new section. D11, which settles NQ-1: the build's gnomAD input row names its dataset (INFO key DATASET, exome or genome), and an entry with a frequency record whose row names none stops the build. D12: the eight findings of the second plan review are binding additions to the plan sheet. D14: the bound of the live temp-size measurement (TMP11) is 60,000,000 bytes, pinned by the check `TMP11.peak_bound_moved_to_60_mb_by_owner_decision_d14`. D13: README.md names the new test module in its Testing section. D15: rule R13 checks that a marker's explanation text is registered to that marker. D17: the sentence check reads a period inside a dotted abbreviation as no sentence end. "
    # v0.6.0 S2: D16 and D18 to D21 end the S1 bullet (E14)
    "D16: the two older LOW problems that the S1b builder reported beside its work are recorded as known limits in S5 and are not fixed in this release. D18: the S1 record bullet is approved; a capital letter right after a dotted abbreviation still counts as a new sentence; the merge-map refusal covers content of a marker, not a gene-level explanation; a second model reviews S1b without seeing the first report. D19: the seven findings of the two S1b code reviews are fixed in one round. D20: three LOW findings beside that fix (an rsID written as a list ends the build in a TypeError; two test gaps) are recorded as known limits in S5. D21: the open MEDIUM finding G1 of the last S1 review (a gnomAD input row with a bare DATASET token beside a valued one is accepted) is fixed in the S2 build.")
# v0.6.0 S2 (E14): the S2 record, the new last line, copied byte for byte
LOOP_SPEC_V060S2_LINE = (
    "- **S2 decisions (2026-12-23 and 2026-12-24).** E1: a genome `sas` group of exactly ac 0, an 0 is left out of the frequency record, and any other genome `sas` value stops S2. E2: RD-26 item 5 is met by the gnomAD v2.1 news page of the capture; the record quotes its relatedness sentences, and that no person is in both sets is this project's inference. E3: GeneReviews and guideline pages count as tier P2 confirming sources for explanation texts. E4: eleven explanation texts are approved, each bound to its sha256 in table T10 of docs/panel-curation.md. E5: the directions `lower` for rs11591147 (allele T) and `higher` for rs10741657 (allele A) are approved. E6: rs1799807 gets no explanation text in v0.6.0, which is recorded as an accepted limit; S2 is built in two tickets, the data first and the texts second, and the data pins move in each; the text for 25-hydroxyvitamin D levels stands as written; DPYD, NUDT15 and ABCG2 share the text `gene-medicine-effect`, and no new source-id form is registered; the group counts get one source row, `gnomAD population groups`; this record moves the tail pin of this file; the entries without a frequency sentence get one accepted-limit row in S5. E7: a build of legacy-format targets does not read the content list or open the file; a release-format build reads it and still refuses a record that matches no entry. E8: the accepted-limit row for rs1799807 is written in S5.")

# v0.6.0 S3b (P5, P6, P12): the two approved bullets after the S2 record, byte for byte; the second is the last line
LOOP_SPEC_V060S2_CLOSING_LINE = (
    "- **S2 closing decisions (2026-12-24).** E14: the wording of the S2 record above is approved. E15: for the second S2 build ticket only, the stop for the live temp-size peak was 59,500,000 bytes in place of 58,000,000; the bound of the measurement was unchanged then. E16: the bound of the live temp-size measurement (TMP11) moves from 60,000,000 to 66,000,000 bytes, pinned by the check `TMP11.peak_bound_moved_to_66_mb_by_owner_decision_e16`. For the S2b fix ticket the orchestrator set the stop at 64,000,000 bytes. The S1 record above still names the check of D14, which no longer exists under that name.")
LOOP_SPEC_V060S3_LINE = (
    "- **S3 decisions (2026-12-24).** P1: the plan sheet is accepted with the five corrections of its second review. P2: the template refuses a detected single-marker finding without a chromosome. P3: the user guide states which reports have the list of detected results. P4: S3 is built in two tickets. P7: the S3 build tickets stop above 64,000,000 bytes of live temp-size peak, under the 66,000,000 byte bound. P8: two fixture lines of tests/test_report_readability.py take their report copy without the new content, with no change to an assertion. P9: a code review that stopped before its last extra check is accepted, and its findings are fixed. P10: a reserved field name followed by a line break in a reply that is not valid JSON is not discarded; this is a known limit.")

# v0.6.0 S5b (G11, G13): the two approved bullets after the S3 record, byte for byte; the second is the last line
LOOP_SPEC_V060S4_LINE = (
    "- **S4 decisions (2026-12-25 and 2026-12-26).** F1: the document wording of the plan sheet is approved. F2: DESIGN.md stays unchanged until S5. F3: a failure after the page is in place, while another report file is written, is a known limit. F4: a file with no converter line shows n/a on the page. F5: `run` prints one added line that names report.html. F6: the S4 build tickets stop above 64,000,000 bytes of live temp-size peak, under the 66,000,000 byte bound. F7: the test edits E1 (narrowed), E2 and E3 of the plan sheet are authorized. F8: the existing defect that a model reply with a lone surrogate leaves an empty report.md is fixed in S5. F11: the plan sheet is accepted with the eight corrections of its second review. F16: the fix round covers every reproduced finding and each build's own test gaps; not fixed are the gnomAD link, which binds the chromosome only, and the self-check, which ignores white-space differences, both known limits, and the sentence about mode 0600 under `--force`, which is corrected in S5. F18: S4 was built twice from one plan sheet; the owner chose the second build (commit 2720fc3), and the other is kept and not merged. The chosen build links an address only when it is also among the finding's references. That is stricter than the plan sheet asks; no page of the fixtures differs, and the rule is kept."
)
LOOP_SPEC_V060S5_LINE = (
    "- **S5 carry-over (2026-12-25 and 2026-12-26).** P11: the corrected wording of docs/getting-started.md is approved. P12: the S3 decision record is approved, its P10 sentence included. P13: two test edits are authorized for the second S3 build: the BCHE check of tests/test_report_content.py reads the marker lines, and the README check of tests/test_contracts.py looks for the reference tag. P14: the second S3 build moves the tail pin of V050P.loop_spec_part_p by the two S3 record bullets. P15: four print forms of model-written narration and the missing word-for-word check of the user guide are known limits. The accepted-limits rows AL-072 to AL-088 record: the findings without a frequency sentence (C2, C6, E6); the missing explanation of rs1799807 (E6, E8); identifiers that are not text (D16); the sentence count after a dotted abbreviation and the merge-map refusal (D18); the observations beside the S1 fix round (D20); the reply form that is not discarded (P10); the print forms and the user guide (P15); the page left after a failed write (F3); the gnomAD link, the self-check and the kept file modes under `--force` (F16); the write behavior of `narrate` and the checks of `run`, older than this release; the direction of trait associations (O3, E5); the report encoding (F8); and the warning setting under which `narrate` now stops. AL-086 supersedes AL-049. The answers to the release plan's questions: no code change for file modes or for the writer of `narrate`; the report writer is kept and the limit recorded; only the three release data files take the new version stamp, and the four example and input files stay 0.1.0; AL-086 is added; the rows are added; the S4 record, the DESIGN.md texts, the status sentences and the checkpoint paragraph are approved as corrected; the stop for the live temp-size peak is 64,000,000 bytes; S5 is built in three tickets; only the two version strings change in scripts/loop_mutations.py; the coverage check uses one invented raw file outside the repository. F8: a report text that cannot be stored stops `narrate` and `run` before any report file is opened (checks `unstorable_narrate_refuses` and `unstorable_run_refuses` in tests/test_report_html.py)."
)

# pin move v0.6.0 S5 (owner decision G17): the release verification record is appended after the S0 run sheet section, so
# every section-order index from the end of docs/loop-spec.md above and below moved one place
# pin move v0.6.0 S5c (owner decision G26): the register bullet of the record names the version step and AL-089
LOOP_SPEC_V060RV_HEADING = '## v0.6.0 run: S5 release verification (decisions log)'
LOOP_SPEC_V060RV_LINES = (
    '- **Scope (release verification of v0.6.0).** S5 release verification: the version policy 0.6.0, the current documents and the whole-entry-point gates. It changes no schema file, no guard, no hook, no workflow, no contract document and no staged data file. The accepted-limits rows AL-086 and AL-087 are corrected (owner decisions G14 and G15); no row is added by the version step.',
    '- **Version policy (owner answer Q8).** The package version, `__version__`, `PIPELINE_VERSION` and the `panel_version` of data/targets.release.json, data/targets.release-evidence.json and data/targets.release-panel.json move to 0.6.0 together, in this release verification and nowhere earlier; `python -m snp_insights --version` prints `snp-insights 0.6.0`. The other four data files that carry a stamp stay at 0.1.0. The two version strings of the S4 mutation list in scripts/loop_mutations.py follow (verification tooling, edited for those two strings only and never run).',
    '- **Rebuild (same recipe as the v0.6.0 content data).** The targets file and the evidence file take the stamp line as their only edit. The panel is the offline rebuild of the test helper that `R255.the_three_files_reproduce_from_the_merge_and_the_rebuild` runs (the frozen inputs, the approved content list, the same flags and the same source labels); it differs from the panel of the content build in the `panel_version` line only. No change to tools/build_panel.py was needed.',
    '- **Byte diff.** `git diff -U0` of data/ between the base 987e5f3 and the version commit 4486e69 shows exactly three changed lines: the `panel_version` line of each of the three release files (0.5.1 to 0.6.0). `V060RV.release_data_files_differ_only_in_the_panel_version_line` pins the whole bytes of the three files with only that line normalized, and `V060RV.run_outputs_of_every_fixture_differ_only_in_the_stamps` pins the five output files of the fifteen fixtures with only the named stamp and findings-hash slots replaced. Both gates were committed first and were green on the base.',
    '- **Old version stamp put back (RD-81).** The historical digests that read their input through the projection of RD-85 are not edited: the projection helper of tests/test_report_content.py puts the stamp 0.5.1 back, and only that stamp. `V060RV.projection_puts_back_only_the_stamp_of_this_release` binds it.',
    '- **Classification of "0.5.1".** Every count of this bullet is the result of one exact command, `git grep -n \'0\\.5\\.1\'`, run at a named commit that cannot move (lines are its output lines, files are the distinct paths it names). No count of the final commit is stated. The command finds 201 lines in 21 tracked files at the base commit 987e5f3, and 144 lines in 12 files at the version commit 4486e69. At the version commit no line is in a code, data or packaging file: the lines are history statements of AGENTS.md, README.md and the documents under docs/ (this file included), and old values and history checks in the tests.',
    '- **Sentence coverage (V5-6).** A script outside the repository built the reports of the fifteen fixtures and of one invented raw file by the real command and compared every direction, frequency, explanation and detected-first sentence, the frequency caveat and the expected omissions in report.ir.json, report.md and report.html with the content list, the curation tables and the raw calls. It found no difference, and each of its rows has an example. No gate was added for it.',
    '- **Pin moves (release verification of v0.6.0).** Version and status pins only, each moved byte pin with its old value kept and a check that the old value is reproduced with the stamp 0.5.1: the release file and build digests and the version literals of tests/test_release_panel.py, the raw-sex and payload digests of tests/test_contracts.py that hold the pipeline version, the version line of tests/test_cli.py, and the status, version and wording pins of tests/test_docs_release.py. `POST051.current_status_is_shipped` is replaced by `V060RV.current_status_is_a_release_candidate` on the same five documents, `V060P.roadmap_planned_section` by `V060RV.roadmap_release_candidate_section`, and `V060RV.release_sentences_read_as_approved` binds the other approved sentences. One fixture line of tests/test_report_content.py now states a fixed test stamp in its legacy document.',
    '- **Register (release verification of v0.6.0).** No accepted-limits row is added by the version step. The fix that followed the review added AL-089.',
    '- **Exact-tail and section-order pins (release verification of v0.6.0).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact.',
    '- **After this record.** The owner runs the private checkpoint of docs/owner-checkpoint.md at the final commit and reports one line: the commit id, "report generated and inspected locally" and one outcome word. Push, pull request, merge and tag are owner steps.',
)


def _v060s1_loop_spec_plan_decisions():
    """D10: the S1 record and the records after it are bullets under the current last heading of docs/loop-spec.md,
    in this order, and nothing follows them."""
    text = _read(LOOP_SPEC)
    _require("the S1 record occurs once", text.count(LOOP_SPEC_V060S1_LINE) == 1
             and text.count("**S1 plan decisions") == 1)
    _require("the S2 record occurs once", text.count(LOOP_SPEC_V060S2_LINE) == 1
             and text.count("**S2 decisions") == 1)
    _require("the S2 closing record occurs once", text.count(LOOP_SPEC_V060S2_CLOSING_LINE) == 1
             and text.count("**S2 closing decisions") == 1)
    _require("the S3 record occurs once", text.count(LOOP_SPEC_V060S3_LINE) == 1
             and text.count("**S3 decisions") == 1)
    _require("the S4 record occurs once", text.count(LOOP_SPEC_V060S4_LINE) == 1
             and text.count("**S4 decisions") == 1)
    _require("the S5 carry-over record occurs once", text.count(LOOP_SPEC_V060S5_LINE) == 1
             and text.count("**S5 carry-over") == 1)
    # pin move v0.6.0 S3b (edit 13): was `text.endswith("\n" + S1 + "\n" + S2 + "\n")`, the S2 record last
    # pin move v0.6.0 S5b (G11, G13): the S4 record and the S5 carry-over record follow the S3 record
    tail = (LOOP_SPEC_V060S1_LINE, LOOP_SPEC_V060S2_LINE, LOOP_SPEC_V060S2_CLOSING_LINE, LOOP_SPEC_V060S3_LINE,
            LOOP_SPEC_V060S4_LINE, LOOP_SPEC_V060S5_LINE)
    # pin move v0.6.0 S5 (G17): was the end of the file; the release verification section follows the six records
    _require("the six records stand in their order; only the release verification and v0.7.0 sections follow them",
             text.count("\n" + "\n".join(tail) + "\n\n" + LOOP_SPEC_V060RV_HEADING + "\n") == 1
             and [ln for _, ln in _headings(text)][-3:] == [LOOP_SPEC_V060S0_HEADING, LOOP_SPEC_V060RV_HEADING, LOOP_SPEC_V070S0_HEADING])  # pin move v0.7.0 S0: the v0.7.0 run sheet record follows
    check = "TMP11.peak_bound_moved_to_60_mb_by_owner_decision_d14"
    for word in ("D11", "NQ-1", "DATASET", "60,000,000 bytes", "`%s`" % check):
        _require("the S1 record lacks %r" % word, word in LOOP_SPEC_V060S1_LINE)
    # pin move (E16): the S1 record keeps the name it was written with; the bound is pinned by the check of E16
    # pin move v0.7.0 S3: the check of the owner decision of 2026-12-31 replaces the check of E16
    _require("the named check pins the bound",
             "TMP11.peak_bound_moved_to_76_mb_by_owner_decision_2026_12_31"
             in _read(os.path.join(ROOT, "tests", "test_tmp_hygiene.py")))
    names = ["".join(parts) for parts in (("Op", "us"), ("Son", "net"), ("Cla", "ude"), ("Lu", "na"), ("S", "ol "),
                                          ("Fa", "ble"), ("Ha", "iku"), ("GP", "T-"), ("Co", "dex"))]
    for banned in names + ["/Users/", "/private/", "/home/", "$", "EUR", "USD", "https://"]:
        _require("no model name, machine path, URL or amount (%d characters)" % len(banned),
                 banned not in "".join(tail))
    return True


def _v060rv_loop_spec_section():
    """G17: the v0.6.0 S5 release verification record stands in docs/loop-spec.md word for word as approved, directly
    after the S5 carry-over record and before the v0.7.0 run sheet record; no model name, machine path, URL or amount."""
    text = _read(LOOP_SPEC)
    _require("one v0.6.0 S5 release verification heading", text.count(LOOP_SPEC_V060RV_HEADING) == 1)
    body = "\n".join(LOOP_SPEC_V060RV_LINES)
    # pin move v0.7.0 S0: was the end of the file; the v0.7.0 run sheet record follows
    _require("the S5 carry-over record, the approved record and then only the v0.7.0 run sheet record end the file",
             text.endswith("\n" + LOOP_SPEC_V060S5_LINE + "\n\n" + LOOP_SPEC_V060RV_HEADING + "\n\n" + body + "\n\n"
                           + LOOP_SPEC_V070S0_HEADING + "\n\n" + "\n".join(LOOP_SPEC_V070S0_LINES) + "\n"))
    _require("the record is the second-to-last section", [ln for _, ln in _headings(text)][-2] == LOOP_SPEC_V060RV_HEADING)  # pin move v0.7.0 S0: the v0.7.0 run sheet record follows
    names = ["".join(parts) for parts in (("Op", "us"), ("Son", "net"), ("Cla", "ude"), ("Lu", "na"), ("S", "ol "),
                                          ("Fa", "ble"), ("Ha", "iku"), ("GP", "T-"), ("Co", "dex"))]
    for banned in names + ["/Users/", "/private/", "/home/", "$", "EUR", "USD", "https://"]:
        _require("no model name, machine path, URL or amount (%d characters)" % len(banned), banned not in body)
    problems = _generic_problems_in(body, "loop-spec record")
    _require("the appended record is generic text and American English: %s" % "; ".join(problems), not problems)
    return True


LOOP_SPEC_V070S0_HEADING = '## v0.7.0 run: S0 run sheet (decisions log)'
LOOP_SPEC_V070S0_LINES = (
    '- **Scope.** The v0.7.0 run, "Panel composition", is the v0.7.0 section of docs/roadmap.md: more of the common, well-supported findings that a reader expects, on the result kinds the report already has. Six items: the array manifest search; the ancestry-informative traits; VKORC1; the carrier rows blocked by a missing source; the other trait exclusions; and the medicine index.',
    '- **Stages and risk tiers.** S0 contract (HIGH); S1 captures (STANDARD, HIGH if it changes a capture tool, a pack format or a license statement); S2 curation (HIGH); S3 panel and report (HIGH); S4 release verification (STANDARD). A change to a wording ceiling, to an existing validator rule, to the guard, or to file modes and paths raises a tier. A tier is never lowered.',
    "- **Definition of done.** The six items are built to the approved contracts, tested and independently reviewed stage by stage; every included entry, every content text and the ancestry sentence have the owner's approval; every candidate row has a recorded disposition and reason; the verification entry point and the schema pass are green at the final commit in a fresh clone with 0 new system-temp entries; mutants are rerun and survivors classified; every reviewer report passes the validator; accepted limits are approved and recorded; this file records the run; the owner reports the private checkpoint.",
    '- **Exclusions.** No new result kind; no APOE and no result read from several markers; no G6PD, CYP2B6, CYP2D6 or CYP3A5; no HFE rs1799945; no new disease association; no other raw-file kind; no report of changes between runs; no sequencing input; no polygenic score; no model-narration work; no change to how a call is made for a shipped entry. No change to scripts/guard.py, hooks/, .github/ or docs/security.md unless an approved ticket names the exact change. Issues 8 and 29 stay open.',
    '- **Owner decisions (2026-12-29).** The rulings and their reasons are in docs/proposal-v0.7.0.md. O1: the default exclusion of ancestry-informative traits is lifted; the ten rows are candidates and still have to pass every other criterion. O2: `unknown-provisional` assayability stays acceptable for new entries. O3: one fixed sentence about ancestry for the section that holds the formerly excluded traits, not a caveat on each entry. O4: all ten rows are candidates, the pigmentation rows included. O5: the hereditary-cancer rows are ruled out and are not considered. O6: a VKORC1 claim may name warfarin under the existing drug sentence, with no dose and no combination with CYP2C9, by the `guideline-excerpt` route of PGX-3; warfarin is not named under CYP2C9. O7: CYP3A5 rs776746 is excluded outright. O8: HFE rs1799945 alone is ruled out; with one copy of the rs1800562 allele it is a conditional candidate for results read from several markers, after this run. O9: a planned roadmap section needs no pin move. O10: the direction of v0.7.0 is panel composition; multi-marker results, other raw-file kinds and a report of changes are not in this run.',
    "- **Answers to the planning questions (2026-12-29).** Network use is limited to the S1 captures, from curated public sources, for curated public identifiers only, each with the owner's approval in its ticket. The package version, `__version__`, `PIPELINE_VERSION` and every `panel_version` move to 0.7.0 in S4 only; a findings schema version changes only if S0 finds that the medicine index needs a new field. The last paragraph of the v0.6.0 roadmap section is corrected as a recorded pin move. If the manifest search finds nothing, the run goes on with `unknown-provisional` assayability, records the finding, and keeps the palindromic exclusions. Ticket numbers continue the project's sequence. In S2 the builder curates by ticket and the owner approves every inclusion.",
    "- **Failure priorities, in order.** 1: a result that is wrong for the reader (a wrong effect allele, strand or direction, an entry included below its evidence bar, or a medicine named without its route). 2: wording that reads as advice, a diagnosis, a dose, a treatment change or a personal risk figure, or that infers the reader's ancestry. 3: a number or claim with no cited field, or a weaker validator. 4: a privacy slip. 5: an unintended change to a shipped finding or sentence. 6: a license breach in a tracked file. 7: a gate that cannot fail.",
    '- **Severity.** CRITICAL: the report states or implies something false about a result, or reads as advice, a dose, a diagnosis, a personal risk figure or an ancestry inference; or private data leaves the machine. HIGH: a claim or number with no cited field; a validator that accepts what it must reject; a weaker file mode or guard; an unintended change to a shipped finding or sentence; a license breach in a tracked file. MEDIUM: a defect in behavior or verification that does not yet put a wrong statement in a report, including a gate that cannot fail (HIGH when it is the only check of a CRITICAL or HIGH risk); a tracked record that misstates behavior. LOW: clarity or maintenance, with no effect on results or checks.',
    '- **Catch-up record.** One pull request of 2026-12-29 was made outside the build loop. Pull request 37 (commit 8dd2e5baa3daacadaebeb4436dec426260991ae3) added the planned v0.7.0 section of docs/roadmap.md, the gate `PLAN.roadmap_planned_sections_need_no_pin_move` (which loosened the roadmap heading and Later checks), the paragraph "Guideline without recommendation rows" of PGX-3 with its gate `V070S0.pgx3_records_the_guideline_excerpt_route`, a move of the hash pin of docs/pharmacogenomics.md in tests/test_report_content.py, and the two proposal documents.',
    '- **Pin moves (S0 run record of v0.7.0).** The last paragraph of the v0.6.0 section of docs/roadmap.md now states the direction as panel composition; `POST060.roadmap_shipped_section` pins that paragraph whole, where it pinned its closing sentence. The exact-tail, file-end and section-order pins of docs/loop-spec.md in tests/test_docs_release.py move past this record and stay exact.',
    "- **S0 contract (v0.7.0).** The contract amendments are criterion 8 of docs/panel-curation.md; PGX-1, PGX-2, PGX-3, PGX-5, PGX-13 and PGX-21 of docs/pharmacogenomics.md; and section 12 (RD-86 to RD-97) of docs/report-content.md. No code, data file or schema changes. Owner decisions of 2026-12-29 on the S0 reviews: D2, the medicine index lists only the medicines that a gene result prints by name; D3, a VKORC1 scope caveat that names no medicine, in the gene section only; D4, code adds the ancestry caveat, and that model-written trait prose in an accepted full-mode or skeleton report can imply ancestry is an accepted limit; D5, that a standalone check cannot detect an index removed by hand is an accepted limit; D6, that a gene claim can name a medicine whose CPIC pair it does not cite is an accepted limit, not fixed in this run; E1, the S1 capture records a reviewed excerpt assertion (publication id and excerpt hash, medicine, marker, source reference sequence and position, allele or a cited unambiguous alias), and S2 and S3 reconcile it and the CPIC definition independently to the same dbSNP GRCh37 placement and forward letter, with no publication text in a tracked file; E2, the index copies medicine names as the gene claim prints them, and that a hand-edited findings file can make a gene claim, and so the index, print another gene's medicine is an accepted limit (HIGH), not fixed in this run; E3, the index does not carry the `prompt_scope` caveat, which stays in the gene section; E4, an accepted full-mode report has no medicine index, and the Medicine index row of docs/roadmap.md says so. Model narration is unchanged apart from where code places its own caveats. The included-row bounds (carrier 8, trait 7) do not change in S0; if the S2 roster would cross either, the owner's decision on the bound or the roster is recorded before the merge. F01: if the S1 search finds a public array manifest, no report wording changes until a separate reviewed amendment of the report-content contract is approved. Pin moves: the method hash of docs/panel-curation.md, the hash of docs/pharmacogenomics.md, the clause range and the snapshot label of the report-content gates, the register pins, and the S0 lines of this file.",
    '- **Unrecorded pull request.** Pull request 36 (commit be0dc7ffeefb5836defef8eb9b8aab59e9b35864, "mark v0.6.0 as shipped") was made outside the build loop and had no record.',
    '- **Deferred to S3 planning.** S0 code review finding S0-R432-F01: a listed trait whose approved population-evidence record names another allele is printed without the ancestry sentence of RD-86, and no clause refuses it. The S3 plan decides the refusal and where the records are held, and is reviewed. Pin moves: the opening of section 12 of docs/report-content.md and each of its clauses are held with their Markdown whitespace, with RD-75 among the clauses that the section changes and its extension in RD-94; `V070S0.report_content_preamble_unchanged` holds the text before section 1; the record pins of this file in tests/test_docs_release.py move past this bullet and stay exact.',
    '- **S1 captures (v0.7.0).** Public sources only; no code, data file, schema or report sentence changes. Packs are kept off the repository; times are UTC. v0.7.0-manifest (16 files, manifest sha256 d37a43c6f5ad69c26550f1a45c0119e9215a237814d2f3573cacff88af5f3b93; 2026-12-31). v0.7.0-cpic (164 files, manifest sha256 0b03c637ccfce96a10dbacd95cee309d4664149f72790f7a2bdb9b8a5a2851ac; captured 2026-12-30 as 166 files, manifest sha256 f19808d1310a809b4933c3204565b94e0c8c8b054eefbeb2702361fe813f73e0). v0.7.0-cpic-supp (3 files, manifest sha256 5d646f70506c041a4c740f148bc26d8a46d915c1c262cce6127a563a7c68676c; metadata only; 2026-12-30). v0.7.0-carrier (433 files, manifest sha256 85fcd0e7ed75e0603e6871198287936dc56eacccee5b1470dbf5e6e005a05176; 2026-12-30; captured as 431 files, manifest sha256 79b7e681b34f0086bafa70459eabe9399fdf0463bfac3e706882ae6388e03cb7; one or more dispositions corrected after review). v0.7.0-trait (653 files, manifest sha256 b34dfde933a31394eb8e0d3955126e2fe0465e3e465c50bdc5f75130a974d162; 2026-12-30). v0.7.0-nongwas (903 files, manifest sha256 fa963197dbf16959b05a973ee7656ee78e0425eff79f90f71c900661a9e8e5e8; 2026-12-31). v0.7.0-frequency (135 files, manifest.json sha256 6f9bea7a8de509a2a447728a770e12131f2e2285d52dce812d8a19b324a5adc1; new requests 2026-12-30), the successor of the unchanged v0.6.0 frequency capture (manifest.json sha256 931cddbb0f5ebaeefb4c63cb7b59444ec8013b4a3bb5276c486f513ccaf214c8); the tracked list entry does not change in S1. Manifest search: for marker inventory and for forward reporting of every probe, the vendor pages, the array maker and the public repositories are inconclusive; the owner\'s web queries found no chip name or marker list and say nothing on strand. Vendor and array-maker pages were not opened because their terms on AI tools were not confirmed. None found in the searched sources (repository searches on 2026-12-31 UTC; owner web queries reported on 2026-12-30); no wording or exclusion changes. VKORC1: inconclusive. No reference sequence accession was found in either guideline publication (the owner checked the supplements), so the guideline-excerpt route derives nothing. One publisher\'s terms restrict processing by AI tools, so its copies, the excerpt and two copies of the same articles from another host were removed by owner decision; hashes stay in the pack\'s removal record. Not held: full text or supplements of any trait publication (the source\'s server failed on every request); PubMed records for the GWAS-route publications (server errors); ClinPGx annotations (terms page not readable); 11 MedlinePlus gene pages (not found). Licenses read at capture: CPIC and ClinGen CC0 1.0; gnomAD CC0 1.0 for primary data; MedlinePlus Genetics gene summaries public domain; NCBI data under NCBI policies; GWAS Catalog under EMBL-EBI terms; GeneReviews noncommercial unmodified copies, private only; other publications metadata only or private only, no text tracked. Owner decision of 2026-12-30 on finding AF-2: the clause "and other medicines in the same guideline" can state a shared guideline that does not hold for the result it is printed on; severity HIGH; it is fixed in S3 with a reviewed contract amendment of PGX-16 of docs/pharmacogenomics.md and RD-89 of docs/report-content.md that shortens the clause to "and other medicines". S1 changes no sentence.',
    # pin move v0.7.0 S2: the S2 curation record follows the S1 capture record
    '- **S2 curation record (v0.7.0): owner decisions (2026-12-31).** The decisions D1 to D14 of the S2 plan, quoted: "D1 (F01, F04) each counted association row needs a verified strand of its own; the orientation rule is a named, fail-closed check. A row that cannot be verified does not count. State for rs1801133 which structured field would verify each counted row, what the rows give, and whether it still replicates; if no structured evidence can verify a row, say so and give the resulting disposition. D2 (F02) the owner will read the Mode of Inheritance sections of the PAH, GATM and RPE65 chapters and confirm the model and the meaning of one and two copies. Without that confirmation those three entries stay excluded. The sheet gives the exact form of the confirmation and how it is recorded (facts, chapter id, capture hash; no chapter wording). The reading is pending: do not open any chapter. D3 (F06) a narrow staged-entry partition that keeps every existing check on the shipped entries. D4 (F07) tests/test_contracts.py is in the BUILD\'s scope; its existing checks are kept by explicit projections. D5 the carrier bound is raised from 8 by exactly the number of carriers the owner approves, at most 11. D6 at most one included carrier marker per gene. D7 the six dominant-looking rows stay excluded, with the reason the evidence supports (F10); no new LDLR alias or relabel. D8 rs62653012 is relabeled to the condition its ClinVar record names; each other placeholder label is decided on its own. D9 the trait matcher and the alias file stay unchanged; the two LOW matching faults (tools/evidence.py, condition_matches) are recorded as accepted limits. D10 rs1801133 label "Plasma homocysteine levels". D11 the owner approves the rs1801133 population record in S2. D12 unnamed cohorts and unread publications are recorded as not judged, never as no evidence; rs16891982 stays excluded as palindromic. D13 the ITGA2B, ITGB3, IL7R, ETHE1 and VWF rows stay excluded as unresolved. D14 the O5, O7 and O8 records as the old sheet\'s section 1.4; VKORC1 stays drug-not-named."',
    '- **S2 plan acceptance (v0.7.0, 2026-12-31).** The owner answered "accept 1-11", meaning: "the sheet is accepted and plan review is closed; the corrections above; labels rs1799970 "Phenylketonuria", rs61748485 "von Willebrand disease type 2N", rs60449251 "Alexander disease", rs363811 "Marfan syndrome"; orientation from allele letters only for the ten adjudicated markers; rs1426654 effect unresolved; rs1801133 excluded; unconfirmed candidate = inheritance-unresolved, confirmed but declined = owner-declined. Accepted limits: AL-095 and AL-096 (LOW, the two matcher faults of sheet 2d) and AL-097 (MEDIUM, the text of sheet section 5 question 6)." The corrections, quoted: "C1 (F01) join variants, evidence and build_inputs of the staged file by the approved rsID set, exactly one of each; compare the real GRCh37 build input and the RCV, condition, significance group, review status and stars with the approval and T1/T2/T5; refuse a changed coordinate or review status. C2 (F02) record the criteria 4, 7 and 8 rationale beside A3 to A5; a lookup miss is no frequency; a candidate shown to be ancestry-informative stays excluded and you stop. C3 (F03) record the final label, considered cell, outcome, T3 presence and T1 code from the label decisions below; derive the T3 addition count from that matrix. C4 (F04) a trait direction from an odds ratio only if captured structured fields identify the modeled event and the effect allele; else direction missing, and recompute the drop and code (rs1042602). C5 (F05) also keep tests/test_contracts.py near 3718-3745 (C1 cut) and give the ten-entry assertion near 2717-2718 the validated shipped projection (C4 cut). C6 (F06) resolve the rs671 cohort from the exact study of association 227838466; if it cannot be resolved, record it unknown and recompute the code." Plan text: the corrections override the plan where they differ.',
    '- **S2 chapter confirmations (v0.7.0, 2026-12-31).** The owner answered in chat, per chapter C-PAH, C-GATM and C-RPE65: question 1 "yes", question 3 "yes", and then for question 2 of all three "yes for all". All nine answers are yes.',
    '- **S2 chapter C-PAH (v0.7.0).** Entry rs1801152; genereviews:NBK1504; capture sha256 0f25ff0e2f9eb2f001cd719b661da2ef7a3916cac0896eb2632c569d6fb1f72e; model AR; one copy: carrier; two copies: phenylketonuria; answers 1 yes, 2 yes, 3 yes; confirmed by the owner from the Mode of Inheritance section, 2026-12-31.',
    '- **S2 chapter C-GATM (v0.7.0).** Entry rs80338737; genereviews:NBK3794; capture sha256 789ae1399f3e22abd38602b576d7cefdaecf77e61bfc89f22027e7844c1623d2; model AR; one copy: carrier; two copies: arginine:glycine amidinotransferase deficiency; answers 1 yes, 2 yes, 3 yes; confirmed by the owner from the Mode of Inheritance section, 2026-12-31.',
    '- **S2 chapter C-RPE65 (v0.7.0).** Entry rs62653012; genereviews:NBK549574; capture sha256 049c8f1322f6ce979dedcf5c93b3dcc4fb8a6e9a7410ae7dda139b6687210ce0; model AR; one copy: carrier; two copies: RPE65-related recessive retinopathy; answers 1 yes, 2 yes, 3 yes; confirmed by the owner from the Mode of Inheritance section, 2026-12-31.',
    '- **S2 entry lines (v0.7.0, 2026-12-31).** The owner answered "13 approve all." A3, A4 and A5 are each approve; rs62653012 takes the label "RPE65-related recessive retinopathy"; the carrier bound is 11 (8 + 3 approved).',
    '- **S2 approval A3 (v0.7.0).** rs1801152; PAH; "Phenylketonuria"; carrier_status / carrier; T; GRCh37 12:103234251 G>T; clinvar:rcv:RCV002509877 (P, 3*); approve.',
    '- **S2 approval A4 (v0.7.0).** rs80338737; GATM; "Arginine:glycine amidinotransferase deficiency"; carrier_status / carrier; T; GRCh37 15:45661562 C>T; clinvar:rcv:RCV000007725 (P, 3*); approve.',
    '- **S2 approval A5 (v0.7.0).** rs62653012; RPE65; "RPE65-related recessive retinopathy"; carrier_status / carrier; C; GRCh37 1:68903895 T>C; clinvar:rcv:RCV003764785 (P, 3*); approve.',
    '- **S2 criteria for A3 to A5 (v0.7.0).** Criterion 4: each REF and effect ALT pair (G/T, C/T, T/C) is non-palindromic. Criterion 7: the wording is carrier status only; one copy is not the condition, two copies are never worded as affected, and no diagnosis, risk figure or recommendation follows. Criterion 8: the gnomAD v2.1.1 lookup of each of the three variants answers "Variant not found", which is no frequency figure and not a zero; no captured structured record shows any of the three to be ancestry-informative, none is in the list of RD-86, and none is flagged. Assayability stays unknown-provisional.',
    '- **S2 population record rs1801133 (v0.7.0; owner decision D11).** rsID: rs1801133; placement: GRCh37 1:11856378; ref: G; effect: A; dataset: gnomAD v2.1.1 gnomad_r2_1; capture: v0.7.0-frequency, new requests 2026-12-30; manifest sha256: 6f9bea7a8de509a2a447728a770e12131f2e2285d52dce812d8a19b324a5adc1; response sha256: efc413962b7f207ee2b15a42788a6448bf1e8dcb466fa591ce6fa3b7d46c1ffd; request sha256: 2abbb18e00e8c957b9472b4ecdb78a91453135b7eef9190b7d075d92795cd35a; A exome: afr 0.1076, amr 0.5027, asj 0.4569, eas 0.2905, fin 0.2307, nfe 0.3396, sas 0.1451; A genome: afr 0.1107, amr 0.4693, asj 0.4621, eas 0.2884, fin 0.2319, nfe 0.3260.',
    '- **S2 run record (v0.7.0, 2026-12-31).** Curation only; no shipped data file, code, schema, report sentence or call behavior changes. T1 keeps 94 rows. Of the 47 rows judged again, three carrier rows are included and staged in data/targets.release-v070.json (approvals A3, A4 and A5) and 44 are excluded. Pin moves: the carrier bound goes from 8 to 11 (owner decision D5); the gates that compare T1 with the shipped files read it without the three staged rsIDs after the partition is proved (owner decision D3), until S3 merges them; the gates of earlier stages read the S2 cells and rows as they stood before; the accepted-limits register pins move by AL-095, AL-096 and AL-097; the curation release paragraph gate and one line citation gate read that earlier view; the staged file joins the pinned data files. After the two S2 code reviews the owner answered "Accept all" (2026-12-31) to four decisions: (1) Carrier limitations keep "should be confirmed by a clinical-grade test", drop "rare" (and "rare-allele") for the three staged carriers; a gate protects the wording. The shipped CFTR row is not changed. (2) S3 attaches the rare-call caution (`rare_ppv`) to the three carriers although their frequency is null. Until then the records say that it is not attached, and the fix round changes no pipeline code. (3) The rs28942080 row is corrected to the captured record and stays excluded. (4) AL-097 also names rs6544713 and rs6795970. Each difference from the accepted sheet: rs1042602 takes no-independent-confirmation, not evidence-not-in-pack, because correction C4 leaves its odds-ratio row without a direction; T4 row a15595 (rs12913832) reads no:direction-missing, not no:cohort-unknown, for the same correction; and, by decision 3, the pair of rs28942080 is eligible at 3 stars, not no-allele-condition-match, and the row stays excluded as inheritance-unresolved. Open for S3: the build inputs of the three entries hold a null gnomAD frequency; the `rare_ppv` caveat is not attached while the gnomAD frequency is null, and S3 attaches it (decision 2); docs/report-content.md cites two lines of docs/panel-curation.md by number, and those numbers no longer match the current file.',
    # pin move v0.7.0 S3: the S3 records of the first build follow the S2 run record
    '- **S3 plan acceptance (v0.7.0, 2026-12-31).** The S3 plan sheet, revision 1, was reviewed (snp-v070-S3-R-SPEC-r462). The owner answered "yes to all": the plan is accepted; F01 is an accepted limit with no narration change (AL-098); NQ2 and F02: "A section citing an unheld-frequency detected carrier may carry rare_ppv only if that same section cites a detected rare or ultra_rare finding."; F03: the guaranteed caution covers the three approved identities only, used the same way at annotation, template preflight and validation, and other custom-panel carriers with no frequency are unchanged; F05: only the new closing clause is generated, and an unedited stored v0.6.0 report with the old clause is refused; NQ1: the caution words are kept and a limit is recorded (AL-099); NQ3: the table T1 sentence "the report attaches the `array_confirm` caveat to a detected copy, because no gnomAD frequency is held" is approved; NQ4: the RD-86 wording of that review is approved, recorded here and built in the second S3 build.',
    '- **S3 decision D-F02 (v0.7.0, 2026-12-31).** "Where a carrier holds no frequency, a second caution wording, exactly: "Array calls can be inaccurate; this result should be confirmed by a clinical-grade test." The `rare_ppv` text stays unchanged on every known-rare path." This supersedes the part of the S2 run record that names `rare_ppv` for rs1801152, rs80338737 and rs62653012.',
    '- **S3 decision D-F03 (v0.7.0, 2026-12-31).** "The closing clause is exactly "and other medicines linked to this gene". It supersedes "and other medicines" (AF-2). PGX-16 and RD-89 are amended to it." AF-2 is superseded by this decision.',
    '- **S3 decision D-F06/Q8 (v0.7.0, 2026-12-31).** "RD-86 is amended: a release-format trait on a listed rsID with no matching approved record is refused at build, annotation and validation, cited or not. Records are held in code."',
    '- **S3 decision D-texts (v0.7.0, 2026-12-31).** "Explanation texts T1, T2, T3 are approved as worded (sha256 unchanged). Only their source locators change (F08)."',
    '- **S3 decision D-Q4 (v0.7.0, 2026-12-31).** "The caution is attached by rule and pinned to the three approved carriers."',
    '- **S3 decision D-Q6,7,9-14 (v0.7.0, 2026-12-31).** "Accepted as recommended: omit the gnomAD link where a release finding holds no frequency; add the 2026-12-30 capture to the dbSNP label only; build RD-86; build no part of the excerpt route; amend the RD-97 check line; cite curation bullets by name; change only the counts in docs/owner-checkpoint.md; two BUILD tickets."',
    '- **S3 RD-86 refusal wording (v0.7.0, NQ4).** "Refuse a listed release-format trait that has no approved record or differs in GRCh37 chromosome, position or forward effect allele. At annotation, the existing build check first refuses an unsupported panel build or a conflicting stated input build. At panel build, validation and Stage 3 preflight, refuse a listed trait when its panel or findings provenance is not explicitly GRCh37. A trait-record diagnostic names the finding and failed item without echoing its value. Legacy entries without result_type are unaffected. Check supported and unsupported build cases at each entry point, the matched trait, each individual record mismatch and missing record, cited and uncited at validation. The output directory remains unchanged on refusal."',
    '- **S3 text approval T1 (v0.7.0).** phenylalanine-buildup; sha256 5d82d968876e63fad872e2ce566c16102dcf7b55af77343f46b5a95063c62149; rs1801152; "Phenylketonuria"; approve; 2026-12-31.',
    '- **S3 text approval T2 (v0.7.0).** creatine-making; sha256 c062c5e1efa38d275a54fa7f0fb967f2dea94ba8172a74cc1346b573bc4b4317; rs80338737; "Arginine:glycine amidinotransferase deficiency"; approve; 2026-12-31.',
    '- **S3 text approval T3 (v0.7.0).** retina-degeneration; sha256 b9d81e651be63c39513bb93d558173486b6c67246f4db9b4765bd3ea233438a7; rs62653012; "RPE65-related recessive retinopathy"; approve; 2026-12-31.',
    # pin move v0.7.0 S3: the temp-size bound record follows the S3 text approvals
    '- **S3 temp-size bound (v0.7.0, 2026-12-31).** The owner answered "yes": `PEAK_LIVE_BYTES` in tests/test_tmp_hygiene.py moves from 66,000,000 to 76,000,000 bytes. Measured live peak of the guard suite\'s temp parent: base 65,410,032; C2 tip 66,198,598; head of the first S3 build 66,205,517.',
    # pin move v0.7.0 S3: the record of the merge follows the temp-size bound record
    '- **S3 panel merge (v0.7.0, 2026-12-31).** rs1801152, rs80338737 and rs62653012 are merged into the three release data files with the approved texts T1 to T3; the panel holds 27 entries and `panel_version` stays 0.6.0. Before the merge the entries, evidence and built panel equalled those of the v0.6.0 tag. The passages of T1 to T3 were read a second time by snp-v070-S3-R-SPEC-r462, whose recomputed passage hashes table T10 of docs/panel-curation.md records; the earlier record of snp-v070-S3-R-SPEC-r459 stays as history. The three texts are unchanged. The successor frequency capture (manifest sha256 6f9bea7a8de509a2a447728a770e12131f2e2285d52dce812d8a19b324a5adc1) was checked file by file against its manifest, and its eight stored records equal both the earlier answers and the new ones.',
    # pin move v0.7.0 S3: the AGENTS.md counts record follows the panel merge record
    '- **S3 AGENTS.md counts (v0.7.0, 2026-12-31).** The owner answered "yes": AGENTS.md states the 27-entry counts, with the sentence "Three of the carrier entries were added for v0.7.0, which is not released." The two literals of tests/test_docs_release.py that hold the AGENTS.md text move with it.',
    # pin move v0.7.0 S3: the record of the second build's test file follows the AGENTS.md counts record
    "- **S3 second-build test file (v0.7.0, 2026-12-31).** tests/test_release_panel.py is near the guard's large-file limit, so the checks of the second S3 build are in a new file, tests/test_release_s3.py, which tests/test_pipeline.py runs and which runs alone. The guard limit does not change (owner decision).",
    # pin move v0.7.0 S3: the record of the medicine index
    '- **S3 medicine index (v0.7.0, 2026-12-31).** Code inserts the index of RD-87 directly after the gene section, and rule R13 judges it as a whole, with the main claim that each line rests on. RD-96 comparison 1: with the section removed, the layout fixture gives the structure, Markdown and HTML of before the insertion, and the older pinned comparisons remove it in the same way. No expected digest moved.',
    # pin move v0.7.0 S3 fix round 1: the two owner decisions of the code review follow the medicine index record
    '- **S3 decision on the rare caution (v0.7.0, 2027-01-01; review finding r466 F01).** "The "rare" caution (rare_ppv) is allowed only in a section that itself cites a detected rare or ultra_rare result under the existing rule, in EVERY section, not only sections that cite one of the three new carriers. Standalone validation refuses it elsewhere (stored reports included) and the full route removes it from a model\'s section. Sections where the rule requires it keep it. No finding\'s caveats and no template output that is correct today may change; if a pinned output would move, stop and report." This supersedes the narrower wording of NQ2 and F02 in the S3 plan acceptance.',
    '- **S3 decision on the reader\'s guide (v0.7.0, 2027-01-01).** The owner approved that docs/getting-started.md, "Reading the report", names the gene section and the medicine index among the report\'s parts.',
    # pin move v0.7.0 S4: the owner decisions and the release verification follow the reader's guide record
    '- **S3 decision on the rare caution in legacy-format reports (v0.7.0, 2027-01-01).** The owner decided that the rule for the rare caution (rare_ppv) also applies to legacy-format reports: in a report of any document, a section holds it only if that section itself cites a detected rare or ultra_rare result. It is built.',
    '- **Deferred items (v0.7.0, 2027-01-01).** The owner accepted two limits, AL-100 and AL-101. That scripts/loop_mutations.py copies too few documents is left as it is.',
    '- **S4 owner decisions (v0.7.0, 2027-01-01).** Of the stamped data files only data/targets.release.json, data/targets.release-evidence.json and data/targets.release-panel.json take panel_version 0.7.0; data/panel.sample.json, data/targets.carrier.json, data/targets.sample.json and data/targets.traits.json stay at 0.1.0, and their bytes are pinned. The current documents call v0.7.0 a release candidate until the owner tags it. AL-101 names four counted caveat ids and covers only an otherwise-valid list. DESIGN.md gains decision D36 for the medicine index. A refused run leaving the empty output directory it created stays unchanged. Stage S4 is one build ticket. Two gate changes are owner-approved: `V030S3.release_wording` and `V030S3G.no_release_claim_in_release_docs` are kept and skip only the approved release-candidate spans, and the second pin of the report-content status paragraph, `V070S0.report_content_v070_section`, moves with that paragraph.',
    "- **S4 release verification (v0.7.0).** The package version, `__version__`, `PIPELINE_VERSION` and the three release `panel_version` lines move to 0.7.0 together, in S4 and nowhere earlier; the two version strings of scripts/loop_mutations.py follow, and the tool is not run. The findings schema version does not change. The panel is the offline rebuild and differs from the panel of the merge in the `panel_version` line only. A content comparison puts the stamp 0.6.0 back and keeps its digest; each moved hash keeps a check against its old value; no pin of RD-85 is edited. The real `run` command is checked on invented raw files for the call states of the three carriers, both caution wordings, the trait refusal, the ancestry scope caveat and the medicine index. No gene table of the release panel gives a VKORC1 result, so the VKORC1 scope caveat is checked not by `run` but by `narrate` on synthetic findings, with the HTML rendered separately. No change to scripts/guard.py, hooks/, .github/, docs/security.md, a schema file or how a call is made. Push, pull request, merge, tag and publication are the owner's, after the private checkpoint.",
    "- **S4 fix gate changes (v0.7.0, 2027-01-01).** The owner approved adding two gate changes to the S4 fix: `V070RV.stamps_are_the_only_difference` refuses a run whose files state the stamp 0.6.0, and `V070RV.guide_medicine_index_sentence` pins the sentence of docs/getting-started.md on the medicine index of an accepted full-mode report, and its place.",
    # pin move post-v0.7.0: the release record follows the S4 fix gate record
    '- **Release (v0.7.0, 2027-01-01).** The private checkpoint on commit 6982d5a67aec0f1925f9e252c0f326a1be5f2dde '
    'was reported with the outcome "ok". The owner tagged v0.7.0 and published it. It was squash-merged to main as pull '
    'request #38, commit f113ac3. The current documents call v0.7.0 shipped; the earlier records stay unchanged.',
)


def _v070s0_loop_spec_run_sheet_record():
    """r420: the v0.7.0 S0 run sheet record is the last section of docs/loop-spec.md, word for word, after one blank
    line: the scope, the stages and risk tiers, the definition of done, the exclusions, the owner decisions, the
    planning answers, the failure priorities, the severity scale, the catch-up record for pull request 37, the pin
    moves and the finding deferred to S3 planning; no model name, machine path, URL or amount."""
    text = _read(LOOP_SPEC)
    _require("one v0.7.0 S0 run sheet heading", text.count(LOOP_SPEC_V070S0_HEADING) == 1)
    body = "\n".join(LOOP_SPEC_V070S0_LINES)
    _require("the file ends with the v0.6.0 S5 record, one blank line, then this record and nothing else",
             text.endswith("\n" + LOOP_SPEC_V060RV_LINES[-1] + "\n\n" + LOOP_SPEC_V070S0_HEADING + "\n\n" + body
                           + "\n"))
    for word in ("**Scope.**", "**Stages and risk tiers.**", "**Definition of done.**", "**Exclusions.**",
                 "**Owner decisions (2026-12-29).**", "**Answers to the planning questions (2026-12-29).**",
                 "**Failure priorities, in order.**", "**Severity.**", "**Catch-up record.**",
                 "**Pin moves (S0 run record of v0.7.0).**", "Pull request 37", "**Deferred to S3 planning.**",
                 "commit 8dd2e5baa3daacadaebeb4436dec426260991ae3",
                 "`PLAN.roadmap_planned_sections_need_no_pin_move`",
                 "`V070S0.pgx3_records_the_guideline_excerpt_route`", "`POST060.roadmap_shipped_section`"):
        _require("the v0.7.0 S0 record lacks %r" % word, word in body)
    names = ["".join(parts) for parts in (("Op", "us"), ("Son", "net"), ("Cla", "ude"), ("Lu", "na"), ("S", "ol"),
                                           ("Fa", "ble"), ("Ha", "iku"), ("GP", "T-"), ("Co", "dex"))]
    for banned in names + ["/Users/", "/private/", "/home/", "$", "EUR", "USD", "https://"]:
        _require("no model name, machine path, URL or amount (%d characters)" % len(banned), banned not in body)
    problems = _generic_problems_in(body, "loop-spec record")
    _require("the appended record is generic text and American English: %s" % "; ".join(problems), not problems)
    _require("the record is the last section", [ln for _, ln in _headings(text)][-1] == LOOP_SPEC_V070S0_HEADING)
    return True


def _v060s0_loop_spec_section():
    """r295: the v0.6.0 S0 run sheet record of docs/loop-spec.md: the scope, the stages and risk
    tiers, the definition of done, the exclusions, the owner decisions, the planning answers, the failure priorities,
    the severity scale and the catch-up record for pull requests 32 and 33; no model name, machine path, URL or
    amount."""
    text = _read(LOOP_SPEC)
    _require("one v0.6.0 S0 run sheet heading", text.count(LOOP_SPEC_V060S0_HEADING) == 1)
    section = text[text.index(LOOP_SPEC_V060S0_HEADING):].splitlines()
    for line in LOOP_SPEC_V060S0_LINES:
        _require("the v0.6.0 S0 record lacks %r" % line[:60], line in section)
    body = "\n".join(LOOP_SPEC_V060S0_LINES)
    for word in ("**Scope.**", "**Stages and risk tiers.**", "**Definition of done.**", "**Exclusions.**",
                 "**Owner decisions (2026-12-22).**", "**Answers to the planning questions (2026-12-22).**",
                 "**Failure priorities, in order.**", "**Severity.**", "**Catch-up record.**", "commit 773183e",
                 "commit add2900", "`R268.current_status_is_a_release_candidate`", "`POST051.current_status_is_shipped`",
                 "`V060P.roadmap_planned_section`", "12c4079ee570511c9359a4d642d2aeaa2be87e2b"):
        _require("the v0.6.0 S0 record lacks %r" % word, word in body)
    names = ["".join(parts) for parts in (("Op", "us"), ("Son", "net"), ("Cla", "ude"), ("Lu", "na"), ("S", "ol"),
                                           ("Fa", "ble"), ("Ha", "iku"), ("GP", "T-"), ("Co", "dex"))]
    for banned in names + ["/Users/", "/private/", "/home/", "$", "EUR", "USD", "https://"]:
        _require("no model name, machine path, URL or amount (%d characters)" % len(banned), banned not in body)
    problems = _generic_problems_in("\n".join(section), "loop-spec record")
    _require("the appended record is generic text and American English: %s" % "; ".join(problems), not problems)
    _require("the record is the third-to-last section (the release verification and v0.7.0 records follow it)",
             [ln for _, ln in _headings(text)][-3] == LOOP_SPEC_V060S0_HEADING)  # pin move v0.6.0 S5 (G17), v0.7.0 S0
    return True


# v0.6.0 S5b: the sentences of the release records outside the register, as approved
V060S5_DESIGN_D32 = (
    '`run RAW PANEL [--out-dir DIR] [--force] [narrate args...]` annotates to `DIR/findings.json` then narrates to `DIR/report.md`, also writing `report.ir.json`, `report.run.json` and `report.html`. Before writing, `run` checks for existing output and refuses it unless `--force` was given. It also checks for a symlinked output and refuses it even with `--force`. It refuses `-o`/`--out`, forwards everything after a `--` untouched, creates files mode 0600 and a created directory 0700, and prints a reminder that `findings.json` is private. With `--force` an existing file other than `report.html` keeps its mode (docs/accepted-limits.md, AL-084).')
V060S5_DESIGN_D34_D35 = (
    "### D34 \u2014 Report content fields\n**Decision (User, 2026-12-22).** A finding of a release-format document can\ncarry three optional content fields, `direction`, `frequency` and `explanation`\n(findings schema 1.4.0; an older document still validates). They come from the\napproved content list `data/targets.release-content.json` through the panel\nbuild and the annotator, never from a model. Where a field is present and its\nconditions hold (a direction and a frequency only for a detected result), the\ntemplate states it in a closed sentence frame as a `cx_` claim, and a first\nsection lists the detected results. Validator rule R13 checks the fields, the\nclaims and the section. These claims and the section are code-owned: a template\nreport and a skeleton report have them, an accepted full-mode report and every\nreport of a legacy-format document do not. For a release-format document the\nMarkdown report prints each sentence first and moves its citation tags to a\nreference list at the end of the section; a legacy-format document keeps the\ninline layout. The contract is docs/report-content.md.\n\n### D35 \u2014 HTML report\n**Decision (User, 2026-12-22).** `run` also writes `report.html`: one\nself-contained page, rendered from the same report IR as `report.md` by the\nstandard library only (`tools/render_html.py`). The page holds no script and\nloads nothing from the network when it is opened. Its links to the public\ndatabases are plain links, every value is escaped, and the page carries\ndirectives that a browser applies: a content security policy that allows only\nthe page's own style, no referrer, and DNS prefetch off. The page is checked\nagainst the Markdown report before any report file is written, and it is\npublished first, as a file of mode 0600 that is created exclusively or, with\n`--force`, replaces the old one in one step. `narrate` alone writes no page.\nThe contract is docs/report-content.md, RD-57 to RD-69.")
V060S5_DESIGN_LOG_ROWS = (
    '| D34 | Report content fields (direction, frequency, explanation), detected-first section, reference lists | User | 2026-12-22 |',
    '| D35 | Self-contained HTML report written by `run` | User | 2026-12-22 |')
# pin move v0.7.0 S4: D36, the medicine index, follows D35
V070RV_DESIGN_D36 = (
    '### D36 \u2014 Medicine index\n**Decision (User, 2026-12-29).** For a release-format document, code adds the\nmedicine index after Pharmacogenomics on template and skeleton reports,\nincluding fallback reports, when a gene result names at least one medicine. The\nindex uses the names printed by the gene results and contains no dose, advice or\ngene\u2013medicine pair citation. Accepted full-mode reports and legacy reports have\nno index.')
V070RV_DESIGN_LOG_ROW = '| D36 | Medicine index after the gene results | User | 2026-12-29 |'
V060S5_CHECKPOINT_PARAGRAPH = (
    'A directory the run creates is mode `0700`, and a file the run creates is mode `0600`, so new output stays private to your user. Before writing, `run` checks for existing output and refuses it unless `--force` was given. For the checkpoint, choose a new private output directory and do not use `--force`. With `--force`, `run` replaces `report.html` at mode `0600`; existing `findings.json`, `report.md`, `report.ir.json` and `report.run.json` retain their permissions. All five files contain private health-relevant data.')
V060S5_README_BULLET = (
    'Before writing, `run` checks for existing output and refuses it unless `--force` was given (exit code 1, nothing written). It also refuses an output file that is a symlink or an `--out-dir` that is a file even with `--force`. A symlink used as `--out-dir` that points to a directory is not refused: `run` follows it, so use a normal private directory.')
V060S5_GETTING_STARTED_RUN = (
    '`narrate` writes its three files next to the `-o` path. `run` does both steps and writes all five files; `report.html` is written only by `run`. Before writing, `run` checks for existing output and refuses it unless `--force` was given.')
V060S5_GETTING_STARTED_REFUSAL = (
    '**A refusal with exit code 1: output already exists.** Before writing, `run` checks for existing output and refuses it unless `--force` was given. It prints the files in the way and writes nothing. Pick a new `--out-dir`, or add `--force` if you mean to replace them.')


def _v060s5_record_sentences():
    """S5b: DESIGN.md D32, D34, D35 and their log rows, the owner-checkpoint paragraph on modes and the three sentences
    on existing output (owner decision G5) read as approved, and no current text promises that run never overwrites."""
    design = _read(os.path.join(ROOT, "DESIGN.md"))
    for head in ("### D32 ", "### D33 ", "### D34 ", "### D35 ", "### D36 ", "## 4. "):
        _require("DESIGN.md has one heading %r" % head, design.count("\n" + head) == 1)
    d32 = design[design.index("### D32 "):design.index("### D33 ")]
    _require("D32 reads as approved", _flat(V060S5_DESIGN_D32) in _flat(d32))
    # pin move v0.7.0 S4: D36 follows D35 and ends section 3
    added = design[design.index("### D34 "):design.index("### D36 ")]
    _require("D34 and D35 read as approved", added == V060S5_DESIGN_D34_D35 + "\n\n")
    _require("D36 reads as approved and ends section 3",
             design[design.index("### D36 "):design.index("## 4. ")] == V070RV_DESIGN_D36 + "\n\n---\n\n")
    log = design.split("\n")
    at = [n for n, line in enumerate(log) if line.startswith("| D33 |")]
    _require("one D33 log row", len(at) == 1)
    _require("the D34, D35 and D36 log rows follow the D33 row and end the table",
             tuple(log[at[0] + 1:at[0] + 4]) == V060S5_DESIGN_LOG_ROWS + (V070RV_DESIGN_LOG_ROW,)
             and not log[at[0] + 4].startswith("|"))
    checkpoint = [_flat(block) for block in _read(CHECKPOINT).split("\n\n")]
    _require("the checkpoint paragraph on modes reads as approved",
             checkpoint.count(_flat(V060S5_CHECKPOINT_PARAGRAPH)) == 1)
    bullets = [_flat(b) for b in _read(README).split("\n\n**Run**")[1].split("\n\n")[1].lstrip("- ").split("\n- ")]
    _require("the README run bullet reads as approved", bullets.count(_flat(V060S5_README_BULLET)) == 1)
    guide = _read(GETTING_STARTED)
    _require("the guide paragraph on run reads as approved",
             [_flat(block) for block in guide.split("\n\n")].count(_flat(V060S5_GETTING_STARTED_RUN)) == 1)
    items = [_flat(item.split("\n\n")[0]) for item in guide.split("\n- ")]
    _require("the guide refusal item reads as approved", items.count(_flat(V060S5_GETTING_STARTED_REFUSAL)) == 1)
    for path in (README, GETTING_STARTED, CHECKPOINT, os.path.join(ROOT, "DESIGN.md")):
        flat = _flat(_read(path)).replace("**", "")
        _require("%s still says that existing output is never overwritten" % os.path.basename(path),
                 not re.search(r"never overwrites", flat))
    return True


# r308: the v0.6.0 S0 report-content contract
REPORT_CONTENT_DOC = os.path.join(DOCS, "report-content.md")


def _v060s0_report_content_contract():
    """r308: docs/report-content.md exists, defines clauses RD-1 to RD-97 once each with none missing, and its RD-82
    names DP-23 and C-42."""
    _require("docs/report-content.md exists", os.path.isfile(REPORT_CONTENT_DOC))
    text = _read(REPORT_CONTENT_DOC)
    ids = sorted(int(n) for n in re.findall(r"^\*\*RD-([0-9]+) ", text, re.M))
    # pin move v0.7.0 S0: section 12 adds RD-86 to RD-97
    missing = sorted(set(range(1, 98)) - set(ids))
    repeated = sorted({n for n in ids if ids.count(n) > 1})
    _require("clauses RD-1..RD-97 once each: missing %r, repeated %r, found %d" % (missing, repeated, len(ids)),
             ids == list(range(1, 98)))
    rd82 = text[text.index("\n**RD-82 "):text.index("\n**RD-83 ")]
    for name in ("DP-23", "C-42"):
        _require("RD-82 names %s" % name, re.search(r"\b%s\b" % name, rd82) is not None)
    return True


# r310: the corrections of review findings R309-01 to R309-03, each as (finding, clause number, phrases of that clause)
V060S0_REVIEW_FIXES = (
    ("R309-01", 79, (
        "cover the reply as received and every form of it that any route can parse",
        "before code merges, restores or drops any part of the reply",
        "every decoded key and value, those of duplicate keys included, before pairs collapse",
        "a fenced reply that holds reserved content only in escaped form, next to usable ordinary prose: the report is "
        "the built-in text, the run record holds one R13 code, and no further request is sent",
    )),
    ("R309-02", 83, (
        "the complete set or none, as stated below; a part of the set is an error",
        "In the last row the complete set is required when the findings document is 1.4.0 and `generated_by` is "
        "`template` or `model`.",
        "an accepted full-mode report (`generated_by` absent), can still be checked and rendered",
        "the section is required only on the routes with the complete set",
        "a known full route and a legacy route without the section, both accepted",
        "a template report of a 1.4.0 findings document with the whole set removed, refused",
        "a report that a release before v0.6.0 wrote, accepted",
    )),
    ("R309-03", 82, (
        "That one marked sentence is the only source-document exception to the byte guarantee of DP-30, which names "
        "this document.",
        "The rest of the document, its pattern block and its checks are unchanged.",
        "with that sentence taken out, docs/disease-associations.md equals its base text",
    )),
)


def _v060s0_report_content_review_fixes():
    """r310: each correction of review findings R309-01 to R309-03 stands in its clause of docs/report-content.md."""
    text = _read(REPORT_CONTENT_DOC)

    def clause(number):
        start = text.index("\n**RD-%d " % number) + 1
        end = re.compile(r"^(\*\*RD-[0-9]+ |## )", re.M).search(text, start + 1)
        return _flat(text[start:end.start()])

    missing = [(finding, "RD-%d" % number, phrase) for finding, number, phrases in V060S0_REVIEW_FIXES
               for phrase in phrases if phrase not in clause(number)]
    _require("corrections missing from their clauses: %r" % missing, not missing)
    _require("R309-02: RD-83 does not say that a missing section is always an error",
             "missing section is always an error" not in clause(83))
    return True


# v0.6.0 S2: the two additions to RD-26 that record the owner decisions E1 and E2, each as (item of the clause, text)
V060S2_RD26_ADDITIONS = (
    (3, "A genome `sas` group that the capture gives as exactly `ac` 0 and `an` 0 is how the capture writes a group that "
        "the dataset does not cover; it is left out of the frequency record and is not a frequency of zero. Any other "
        "genome `sas` value stops S2 (owner decision E1, 2026-12-23)."),
    (5, "For v0.6.0 the statement is the gnomAD v2.1 news page of the capture. Its relatedness section says: "
        "\"Relatedness was computed amongst all samples that passed the hard filters in both exomes and genomes "
        "together.\" and \"After running pc_relate, we used the maximal_independent_set method in Hail to get the "
        "largest set of samples with no pair of samples related at the 2nd degree or closer.\" That no person is in "
        "both sets is this project's inference from these two sentences, not a sentence of the page (owner decision "
        "E2, 2026-12-23)."),
)


def _v060s2_report_content_rd26_additions():
    """Each addition stands once in docs/report-content.md, at the end of its item of RD-26."""
    text = _read(REPORT_CONTENT_DOC)
    clause = text[text.index("\n**RD-26 "):text.index("\n**RD-27 ")]
    block = [part for part in clause.split("\n\n") if part.startswith("1. ")]
    _require("RD-26 holds one numbered list", len(block) == 1)
    items = [" ".join(item.split()) for item in re.split(r"(?m)^(?=[0-9]\. )", block[0]) if item.strip()]
    _require("RD-26 has its five items", [item[:2] for item in items] == ["1.", "2.", "3.", "4.", "5."])
    folded = " ".join(text.split())
    for number, addition in V060S2_RD26_ADDITIONS:
        _require("the addition to item %d stands once: %d" % (number, folded.count(addition)), folded.count(addition) == 1)
        _require("item %d ends with its addition" % number, items[number - 1].endswith(" " + addition))
    return True


# v0.6.0 S2a: the direction table T11, the frequency-record table and the capture bullet of docs/panel-curation.md, each
# as one whole line
V060S2_CURATION_LINES = (
    ("the T11 header", "| rsID | effect allele (fwd, GRCh37) | label | value | counted T4 rows | source ids | "
                       "owner decision |"),
    ("the frequency-record table header", "| rsID | variant id | gnomad_af dataset | dataset | found | filters | ac | "
                                          "an | af | afr | amr | asj | eas | fin | nfe | sas |"),
    ("the capture bullet", "- v0.6.0 frequency capture: gnomAD v2.1.1 (`gnomad_r2_1`) answers for eight variant ids and "
                           "the gnomAD v2.1 news page, fetched 2026-12-24 (UTC) in the one approved network step of the "
                           "run; outside the repository; manifest.json sha256 "
                           "931cddbb0f5ebaeefb4c63cb7b59444ec8013b4a3bb5276c486f513ccaf214c8. The manifest names 18 "
                           "files, the statement file gnomad-v2-1-news.html among them (sha256 "
                           "bc4626df221eafb340bc49abcf2d5c76a293190e21327194033dda46ac664a79); with the manifest the "
                           "capture holds 19 files. data/targets.release-content.json stores the manifest hash."),
)


def _v060s2_curation_content_record():
    lines = _read(CURATION).splitlines()
    for label, line in V060S2_CURATION_LINES:
        _require("%s stands once: %d" % (label, lines.count(line)), lines.count(line) == 1)
    return True


V060S2_TEXT_RECORD_LINES = (
    ("the T10 heading", "### T10 Explanation texts"),
    ("the T10 header", "| text id | kind | text (with slot) | text sha256 | applies to | source ids | fact | "
                       "support (source id or file, place) | passage sha256 | source sha256 | retrieved (UTC date) | "
                       "tier | RD-32 reviewer | owner approval |"),
    ("the omission line", "rs1799807 (\"Deficiency of butyrylcholinesterase\") has no explanation text in v0.6.0: its "
                          "only captured support is a ClinVar record, whose id form a content field does not accept "
                          "(owner decision E6, 2026-12-24)."),
    ("the hand-saved bullet", "- v0.6.0 text sources saved by hand: two GeneReviews pages that no evidence pack holds, "
                              "saved by the owner in a browser on 2026-12-23 and kept outside the repository: "
                              "NBK1148.html (\"Prothrombin Thrombophilia\", "
                              "https://www.ncbi.nlm.nih.gov/books/NBK1148/, sha256 "
                              "02589a304c43405fb94f32365c5329633bfa2597b197fd88147e9b599cb5d78c) and NBK1368.html "
                              "(\"Factor V Leiden Thrombophilia\", https://www.ncbi.nlm.nih.gov/books/NBK1368/, sha256 "
                              "8bccd9441b27005b6adc30c9750895b24268db217a34c8dd42345abb86dc8145). They are in no pack "
                              "manifest; these two hashes are their record."),
)


def _v060s2_curation_text_record():
    """RD-35: the lines that stand once around table T10 of docs/panel-curation.md (its rows are judged by the release
    panel tests)."""
    lines = _read(CURATION).splitlines()
    for label, line in V060S2_TEXT_RECORD_LINES:
        _require("%s stands once: %d" % (label, lines.count(line)), lines.count(line) == 1)
    return True


def _v060s2_reference_data_release_rebuild():
    """E12, R346-1: docs/reference-data.md says, in its fetch table and in its release-format section, what a release
    build needs beyond a cache of `fetch`. Its counts are those of the approved content list, and what it says about
    `fetch` is read back from tools/fetch_reference.py."""
    entries = json.loads(_read(os.path.join(ROOT, "data", "targets.release-content.json")))["entries"]
    datasets = [e["frequency_record"]["historical_dataset"] for e in entries if "frequency_record" in e]
    _require("the list holds eight frequency records, seven of them genome: %r" % datasets,
             len(datasets) == 8 and datasets.count("genome") == 7)
    fetch = _read(FETCH_TOOL)
    _require("fetch writes no dataset key and takes the exomes file, as the page says",
             "DATASET" not in fetch and "gnomad.exomes.r2.1.1.sites.vcf.bgz" in fetch)
    page = _read(REFERENCE_DATA)
    rows = [line for line in _section(page, "Do you need to fetch anything?").split("\n")
            if line.startswith("| Rebuild or extend the release panel")]
    _require("the fetch table holds one row for the release panel", len(rows) == 1)
    for phrase in ("`fetch` does not write", "(#release-format-targets-and-the-release-panel)"):
        _require("the release panel row lacks %r" % phrase, phrase in rows[0])
    section = _flat(_section(page, "Release-format targets and the release panel"))
    for phrase in ("A cache that `fetch` writes is not enough to build `data/targets.release.json`.",
                   "checks eight entries against the approved content list (`data/targets.release-content.json`)",
                   "`DATASET=exome` or `DATASET=genome`",
                   "hold the frequency that the list records from that dataset",
                   "A small `fetch` writes only `AF=` in that column and skips the CFTR deletion (`rs113993960`).",
                   "`fetch --full` downloads the gnomAD exomes file as it is, while seven of the eight entries need the "
                   "genome frequency.",
                   "`rs1800562: dataset`",
                   "[docs/panel-curation.md](panel-curation.md)"):
        _require("the release-format section lacks %r" % phrase, phrase in section)
    return True


def _v060s2_report_content_moved_citation():
    """E11, R346-2, pin move v0.7.0 S3: section 1 of docs/report-content.md cites the curation record by the name of its
    section and of its two bullets, not by line number. Each bullet stands exactly once in that section of the current
    file and holds what the row of the table says."""
    section = _section(_read(REPORT_CONTENT_DOC), "1. Current behavior")
    _require("section 1 opens with the commit of its line numbers and no exception",
             "Line numbers are those of commit `aa50d773b472d5180de381cd47e37d35474df153`. " in _flat(section) + " "
             and "except docs/panel-curation.md" not in section)
    _require("section 1 cites no line of the curation record for the two bullets",
             re.search(r"docs/panel-curation\.md:14[5-9][0-9]", section) is None)
    names = ("Sources for the five v0.2.0 entries", "Sources for rs10741657")
    cited = 'docs/panel-curation.md, "Release panel build", the bullets "%s" and "%s"' % names
    rows = [line for line in section.split("\n") if line.startswith("|") and cited in line]
    _require("one row of the table cites the two bullets by name", len(rows) == 1)
    build = _section(_read(CURATION), "Release panel build").split("\n")
    for name, fact in zip(names, ("rs180177314 has an exome frequency only", "this is the frequency of G")):
        found = [line for line in _read(CURATION).split("\n") if line.startswith("- %s" % name)]
        _require("the bullet %r stands once, in its section" % name, len(found) == 1 and found[0] in build)
        _require("the bullet %r holds what the row says" % name, fact in found[0] and fact in rows[0].replace(
            "rs10741657 holds the frequency of G", "this is the frequency of G"))
    return True


R292_V050_CONTEXTS = (
    r"merged for v0\.5\.0 \(tagged v0\.5\.0\) and unchanged in v0\.5\.1",
    r"merged for v0\.5\.0 and unchanged in v0\.5\.1",
    r"merged panel in v0\.5\.0 \(tagged v0\.5\.0\), unchanged in v0\.5\.1",
    r"v0\.5\.0 shipped( earlier)?( \(tag v0\.5\.0\)|; v0\.5\.1 awaiting|\s*\(tagged v0\.5\.0\)|[^.]{0,3}\. It added)",
    r"\(tagged v0\.5\.0\)\. It added",
    r"\(tag v0\.5\.0\) and added",
    r"^## v0\.5\.0 \S+ Doctor-discussion prompts",
    r"\*\*Status: shipped \(tag v0\.5\.0\)\.\*\*",
    r"were 0\.5\.0 at the tag",
    r"A patch release after v0\.5\.0:",
)
# v0.6.0 S5 (V5-5): 0.5.1 stands only as history or as the previous version. An occurrence must lie inside one of these.
R292_V051_CONTEXTS = (
    r"unchanged in v0\.5\.1( \(tag(?:ged)? v0\.5\.1\))?",
    r"v0\.5\.1 shipped( earlier)? \(tag(?:ged)? v0\.5\.1\)",
    r"of the v0\.5\.1 sections",
    r"## v0\.5\.1 \u2014 Sex-inference fix",
    r"\*\*Status: shipped \(tag v0\.5\.1\)\.\*\* The panel version and the package version were 0\.5\.1 at the tag",
)
R292_VERSION_DOCS = ("README.md", "AGENTS.md", "DESIGN.md", "docs/getting-started.md", "docs/reference-data.md",
                     "docs/owner-checkpoint.md", "docs/roadmap.md")


def _r292_stale_version_contexts(text):
    """The contexts of 0.5.0 in a flattened document that are not a history statement (v0.5.0 shipped, merged for v0.5.0)."""
    flat = " ".join(text.split())
    bad = []
    for m in re.finditer(r"0\.5\.0", flat):
        window = flat[max(0, m.start() - 45):m.start() + 80]
        # a heading is matched from its start
        line_start = flat.rfind("## ", 0, m.start() + 1)
        head = flat[line_start:m.start() + 60] if line_start >= 0 and m.start() - line_start < 8 else ""
        if not any(re.search(c, window) or (head and re.search(c, head)) for c in R292_V050_CONTEXTS):
            bad.append(window)
    return bad


def _r292_stale_v051(text):
    """The contexts of 0.5.1 in a flattened document that lie in no history statement."""
    flat = " ".join(text.split())
    spans = [m.span() for pattern in R292_V051_CONTEXTS for m in re.finditer(pattern, flat)]
    return [flat[max(0, m.start() - 45):m.start() + 80] for m in re.finditer(r"0\.5\.1", flat)
            if not any(a <= m.start() and m.end() <= b for a, b in spans)]


def _r292_version_statements():
    """v0.6.0 S5: every current-version statement of the documents and of the mutation list reads 0.6.0; 0.5.1 is history
    or the previous version. As at r292 item 2 (which read 0.5.1): DESIGN.md, the
    reference-data guide, the owner checkpoint, the getting-started guide, the README, AGENTS.md and the roadmap name 0.5.0
    only as a history statement (v0.5.0 shipped, merged for v0.5.0), and the two version strings of the S4 mutation list in
    scripts/loop_mutations.py are the real literals of pyproject.toml and snp_insights/__init__.py."""
    for rel in R292_VERSION_DOCS:
        bad = _r292_stale_version_contexts(_read(os.path.join(ROOT, *rel.split("/"))))
        _require("%s names 0.5.0 outside a history statement: %r" % (rel, bad[:2]), not bad)
        bad = _r292_stale_v051(_read(os.path.join(ROOT, *rel.split("/"))))
        _require("%s names 0.5.1 outside a history statement: %r" % (rel, bad[:2]), not bad)
    for control in ("In v0.5.1 the report is written by fixed templates.",
                    "The version command prints `snp-insights 0.5.1`.",
                    "v0.5.1 is a release candidate until the owner tags it.",
                    "v0.5.1 shipped (tag v0.5.1). The package version is 0.5.1."):
        _require("the control is refused: %r" % control, _r292_stale_v051(control))
    _require("the control is refused: a current-version sentence at 0.5.0",
             _r292_stale_version_contexts("In v0.5.0 the report is written by fixed templates.")
             and _r292_stale_version_contexts("The version command prints `snp-insights 0.5.0`."))
    design = _flat(_read(os.path.join(ROOT, "DESIGN.md")))
    _require("DESIGN.md states the version 0.7.0", "console script; version `0.7.0`." in design)
    reference = _flat(_read(REFERENCE_DATA))
    for phrase in ("If you only want to run v0.7.0 on a raw file", "| Run v0.7.0 on your own file |",
                   "to rebuild the release panel to run v0.7.0:"):
        _require("the reference-data guide lacks %r" % phrase, phrase in reference)
    checkpoint = _flat(_read(CHECKPOINT))
    _require("the owner checkpoint names the v0.7.0 release in its first paragraph",  # pin move post-v0.7.0
             "private checkpoint of the v0.7.0 release." in checkpoint)
    _require("the owner checkpoint states what v0.7.0 changes", V060RV_CHECKPOINT_CHANGES in checkpoint)
    _require("the owner checkpoint keeps the one-word report rule",
             "`ok`" in checkpoint and "`coverage-poor`" in checkpoint and "`defect-suspected`" in checkpoint
             and "report generated and inspected locally" in checkpoint)
    getting = _flat(_read(GETTING_STARTED))
    _require("getting-started states the version command output", "The last command prints `snp-insights 0.7.0`." in getting)
    _require("getting-started names the release set version", "The **release set** (panel version 0.7.0)" in getting)
    import importlib
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    mutations = importlib.import_module("loop_mutations").MUTATIONS
    wanted = {"S4 pyproject version mismatch": "pyproject.toml", "S4 __version__ changed": "snp_insights/__init__.py"}
    found = {}
    for row in mutations:
        if row[0] in wanted:
            found[row[0]] = row
    _require("the two S4 version mutations exist: %r" % sorted(found), sorted(found) == sorted(wanted))
    for name, rel in wanted.items():
        anchor = found[name][2]
        text = _read(os.path.join(ROOT, *rel.split("/")))
        _require("%s: the anchor %r is the real literal of %s (exactly once)" % (name, anchor, rel), text.count(anchor) == 1)
        _require("%s: the anchor names %s" % (name, EXPECTED_VERSION), EXPECTED_VERSION in anchor)
    return True


R294_BASE_COMMIT = "2d7eb80a0346a02a2c5407a9ad7547c99300792e"
R294_VERSION_COMMIT = "70ca99086cea75c346a018c3bfbb04d3668bc234"
R294_COMMAND = r"git grep -n '0\.5\.0'"
R294_STATED = re.compile(
    r"At the base ([0-9a-f]{7}) the command finds (\d+) lines in (\d+) tracked files; "
    r"at the version commit ([0-9a-f]{7}) it finds (\d+) lines in (\d+) files\.")


def _r294_classification_bullet():
    """r294 (F-01): the classification bullet of the r292 record is pinned exactly and once. It names the one command and
    the two commits, states no count of the tip, does not keep the first wording (the tip count of 357 and "all
    history"), names the version-statement gate and the recompute gate, and sits inside the r292 record."""
    text = _read(LOOP_SPEC)
    lines = text.splitlines()
    _require("the corrected bullet is in docs/loop-spec.md exactly once", lines.count(R294_CLASSIFICATION_BULLET) == 1)
    _require("one classification bullet in the file",
             sum(1 for ln in lines if ln.startswith('- **Classification of "0.5.0".**')) == 1)
    section = text[text.index(LOOP_SPEC_R292_HEADING):].splitlines()
    _require("the bullet is in the r292 record", R294_CLASSIFICATION_BULLET in section)
    _require("the bullet is the one pinned by the r292 record", R294_CLASSIFICATION_BULLET in LOOP_SPEC_R292_LINES)
    pinned = LOOP_SPEC_R292_LINES.index(R294_CLASSIFICATION_BULLET)
    at = lines.index(R294_CLASSIFICATION_BULLET)
    _require("the bullet stays in place, between the byte diff and the gates bullets of the r292 record",
             lines[at - 1] == LOOP_SPEC_R292_LINES[pinned - 1] and lines[at + 1] == LOOP_SPEC_R292_LINES[pinned + 1]
             and lines[at - 1].startswith("- **Byte diff.**") and lines[at + 1].startswith("- **Gates and counts"))
    for old in ("the tip keeps 357 lines", "all history", "No current-version literal exists outside the allowed files"):
        _require("the first wording is gone: %r" % old, old not in R294_CLASSIFICATION_BULLET and old not in text[text.index(LOOP_SPEC_R292_HEADING):])
    for word in (R294_COMMAND, "a named commit that cannot move", "No count of the final tip is stated",
                 "the base 2d7eb80", "the version commit 70ca990", "420 lines in 37 tracked files", "357 lines in 28 files",
                 "was the count at 70ca990", "two kinds", "Kept as history or as the shipped release",
                 "Kept as the previous version", "Current version (changed)", "says 0.5.1",
                 "`R292.version_statements_name_the_current_version`",
                 "`R294.classification_counts_are_recomputed`"):
        _require("the bullet lacks %r" % word, word in R294_CLASSIFICATION_BULLET)
    return True


def _r294_count_problems(stated_lines, stated_files, found_lines, found_files):
    """The differences between the stated counts and the counts found (lines and files are both compared)."""
    problems = []
    if int(stated_lines) != found_lines:
        problems.append("lines: stated %s, found %d" % (stated_lines, found_lines))
    if int(stated_files) != found_files:
        problems.append("files: stated %s, found %d" % (stated_files, found_files))
    return problems


def _r294_git(args):
    """Run Git in the checkout with no GIT_* variable of the host; returns (exit code, stdout)."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    done = subprocess.run(["git", "-C", ROOT] + args, env=env, capture_output=True, text=True, check=False)
    return done.returncode, done.stdout


def _r294_skip_reason():
    """Why the recompute cannot run here (None when it can): no Git, not a work tree of this repository, a commit missing."""
    if shutil.which("git") is None:
        return "no git executable"
    code, top = _r294_git(["rev-parse", "--show-toplevel"])
    if code != 0 or os.path.realpath(top.strip()) != os.path.realpath(ROOT):
        return "the checkout is not a Git work tree of its own (a Git-free export)"
    for name, full in (("base", R294_BASE_COMMIT), ("version", R294_VERSION_COMMIT)):
        if _r294_git(["cat-file", "-e", full + "^{commit}"])[0] != 0:
            return "the %s commit %s is not in this clone" % (name, full[:7])
    return None


def _r294_classification_counts_are_recomputed():
    """r294 (F-01): the counts the record states are the counts of the exact command at the two commits, lines and files
    alike. The numbers are read from the record, not from this test. The check is skipped, with its reason printed,
    where Git or either commit is not available (a Git-free export, a shallow clone)."""
    text = _read(LOOP_SPEC)
    _require("the record states the command %s" % R294_COMMAND, R294_COMMAND.replace("git grep", "`git grep") + "`" in text)
    found = R294_STATED.findall(text)
    _require("the record states the two counts in the fixed form (found %d)" % len(found), len(found) == 1)
    base_id, base_lines, base_files, ver_id, ver_lines, ver_files = found[0]
    _require("the base is named by the prefix of its commit", R294_BASE_COMMIT.startswith(base_id))
    _require("the version commit is named by the prefix of its commit", R294_VERSION_COMMIT.startswith(ver_id))
    _require("control: equal counts are accepted", not _r294_count_problems("420", "37", 420, 37))
    _require("control: a line count that differs by one is refused", _r294_count_problems("421", "37", 420, 37)
             and _r294_count_problems("419", "37", 420, 37))
    _require("control: a file count that differs by one is refused", _r294_count_problems("420", "38", 420, 37)
             and _r294_count_problems("420", "36", 420, 37))
    reason = _r294_skip_reason()
    if reason:
        print("  skip R294.classification_counts_are_recomputed: %s" % reason)
        return True
    for label, full, stated_lines, stated_files in (("base", R294_BASE_COMMIT, base_lines, base_files),
                                                    ("version", R294_VERSION_COMMIT, ver_lines, ver_files)):
        code, out = _r294_git(["grep", "-n", r"0\.5\.0", full])
        _require("git grep -n at the %s commit exits 0" % label, code == 0)
        code, files = _r294_git(["grep", "-l", r"0\.5\.0", full])
        _require("git grep -l at the %s commit exits 0" % label, code == 0)
        problems = _r294_count_problems(stated_lines, stated_files, len(out.splitlines()), len(files.splitlines()))
        _require("%s commit: the record differs from Git (%s)" % (label, "; ".join(problems)), not problems)
    return True


def _r277_loop_spec_d4_section():
    """r277: the D4 subsection (issue 26) closes the v0.5.1 S2 follow-ups section of docs/loop-spec.md after D5: the
    scope, the old behavior, the proof, the removal, the byte identity, the pins, the pin moves and the register; it is
    a level-three subsection, so no level-two heading moves; no model name, machine path, URL or amount."""
    text = _read(LOOP_SPEC)
    heading = "### D4 (issue 26, build r277)"
    _require("one r277 subsection heading", text.count(heading) == 1)
    _require("the D4 subsection follows the D5 subsection",
             text.index("### D5 (issue 27, build r276)") < text.index(heading))
    section = text[text.index(heading):].splitlines()
    body = "\n".join(section)
    for word in ("**Scope (build r277).**", "**Old behavior.**", "**Proof (build r277).**", "**Removal.**",
                 "**Byte identity.**", "**Pins (build r277).**", "**Pin moves (build r277).**",
                 "**Register (build r277).**", "`new_type_claim`", "tools/prompts.py", "`require_pgx`",
                 "`pgx_gene_claim`", "PGF-02u", "PGF-02m", "identical before and after", "`R277.loop_spec_d4_record`",
                 "No accepted-limits row is added"):
        _require("the r277 record lacks %r" % word, word in body)
    for old_line in [ln for ln in LOOP_SPEC_R276_LINES if ln.startswith(("- **", "### D4", "### D5"))]:
        _require("the r276 section pin keeps %r" % old_line[:40], old_line in text)
    names = ["".join(parts) for parts in (("Op", "us"), ("Son", "net"), ("Cla", "ude"), ("Lu", "na"), ("S", "ol"),
                                           ("Fa", "ble"), ("Ha", "iku"), ("GP", "T-"), ("Co", "dex"))]
    for banned in names + ["/Users/", "/private/", "/home/", "$", "EUR", "USD", "https://"]:
        _require("no model name, machine path, URL or amount (%d characters)" % len(banned), banned not in body)
    _require("the record claims no release (the status is a release candidate until the owner tags)",
             not re.search(r"\b(?:is|was|has been|have been|are|were) (?:released|published|tagged)\b", body))
    problems = _generic_problems_in(body, "loop-spec record")
    _require("the appended record is generic text and American English: %s" % "; ".join(problems), not problems)
    _require("the section stays the second-to-last level-two section (the S3 release verification record follows it)",
             [ln for _, ln in _headings(text)][-5] == LOOP_SPEC_R276_HEADING)  # pin move r292, r295, v0.7.0 S0
    return True


def _r279_loop_spec_d6_section():
    """r279: the D6 subsection (issue 28) follows the D2 subsection in the v0.5.1 S2 follow-ups section of
    docs/loop-spec.md: the scope, what the audit counts, the measured numbers, the cause, outcome A, the numbers after the
    change, the tests, the mutants, the limits, the pin moves and the register; a level-three subsection, so no level-two
    heading moves; the bound is stated unchanged; no model name, machine path, URL or currency amount."""
    text = _read(LOOP_SPEC)
    heading = "### D6 (issue 28, build r279)"
    _require("one r279 subsection heading", text.count(heading) == 1)
    _require("the D6 subsection follows the D2 subsection",
             text.index("### D2 (issue 24, build r278)") < text.index(heading))
    body = "\n".join(text[text.index(heading):].splitlines())
    for word in ("**Scope (build r279).**", "**Diagnosis: what is counted (build r279).**",
                 "**Diagnosis: numbers (build r279).**", "**Cause (build r279).**", "**Outcome A, isolate (build r279).**",
                 "**After the change (build r279).**", "**Tests (build r279).**", "**Mutants (build r279).**",
                 "**Limits (build r279).**", "**Pin moves (build r279).**", "**Register (build r279).**",
                 "`LIVE_TRACKER_SRC`", "`live_peak_bytes`", "`TMP11.live_peak_exact[remove]`",
                 "`TMP11.peak_bound_moved_to_54_mb_by_owner_answer_q3_s4_release_verification`",
                 "`R279.loop_spec_d6_record`", "The bound is unchanged (owner decision TMP11)",
                 "No accepted-limits row is added"):
        _require("the r279 record lacks %r" % word, word in body)
    for old_line in [ln for ln in LOOP_SPEC_R276_LINES if ln.startswith(("- **", "### D2", "### D4", "### D5"))]:
        _require("the r276 section pin keeps %r" % old_line[:40], old_line in text)
    names = ["".join(parts) for parts in (("Op", "us"), ("Son", "net"), ("Cla", "ude"), ("Lu", "na"), ("S", "ol"),
                                           ("Fa", "ble"), ("Ha", "iku"), ("GP", "T-"), ("Co", "dex"))]
    for banned in names + ["/Users/", "/private/", "/home/", "$", "EUR", "USD", "https://"]:
        _require("no model name, machine path, URL or amount (%d characters)" % len(banned), banned not in body)
    _require("the record claims no release (the status is a release candidate until the owner tags)",
             not re.search(r"\b(?:is|was|has been|have been|are|were) (?:released|published|tagged)\b", body))
    problems = _generic_problems_in(body, "loop-spec record")
    _require("the appended record is generic text and American English: %s" % "; ".join(problems), not problems)
    _require("the section stays the second-to-last level-two section (the S3 release verification record follows it)",
             [ln for _, ln in _headings(text)][-5] == LOOP_SPEC_R276_HEADING)  # pin move r292, r295, v0.7.0 S0
    return True


def _r278_loop_spec_d2_section():
    """r278: the D2 subsection (issue 24) follows the D4 subsection in the v0.5.1 S2 follow-ups section of
    docs/loop-spec.md: the scope, the old statement, the per-file evidence in words, the new statement, the pins, the pin
    moves and the register; a level-three subsection, so no level-two heading moves; no model name, machine path, URL or
    amount."""
    text = _read(LOOP_SPEC)
    heading = "### D2 (issue 24, build r278)"
    _require("one r278 subsection heading", text.count(heading) == 1)
    _require("the D2 subsection follows the D4 subsection",
             text.index("### D4 (issue 26, build r277)") < text.index(heading))
    section = text[text.index(heading):].splitlines()
    body = "\n".join(section)
    for word in ("**Scope (build r278).**", "**Old statement.**", "**Evidence (build r278).**", "**New statement.**",
                 "**Pins (build r278).**", "**Pin moves (build r278).**", "**Register (build r278).**",
                 "`tests/test_result_block.py`", "`tests/test_suggest_targets.py`", "`scripts/guard.py --full`",
                 "`R278.readme_testing_entry_points`", "`R278.loop_spec_d2_record`", "No accepted-limits row is added"):
        _require("the r278 record lacks %r" % word, word in body)
    for old_line in [ln for ln in LOOP_SPEC_R276_LINES if ln.startswith(("- **", "### D2", "### D4", "### D5"))]:
        _require("the r276 section pin keeps %r" % old_line[:40], old_line in text)
    names = ["".join(parts) for parts in (("Op", "us"), ("Son", "net"), ("Cla", "ude"), ("Lu", "na"), ("S", "ol"),
                                           ("Fa", "ble"), ("Ha", "iku"), ("GP", "T-"), ("Co", "dex"))]
    for banned in names + ["/Users/", "/private/", "/home/", "$", "EUR", "USD", "https://"]:
        _require("no model name, machine path, URL or amount (%d characters)" % len(banned), banned not in body)
    _require("the record claims no release (the status is a release candidate until the owner tags)",
             not re.search(r"\b(?:is|was|has been|have been|are|were) (?:released|published|tagged)\b", body))
    problems = _generic_problems_in(body, "loop-spec record")
    _require("the appended record is generic text and American English: %s" % "; ".join(problems), not problems)
    _require("the section stays the second-to-last level-two section (the S3 release verification record follows it)",
             [ln for _, ln in _headings(text)][-5] == LOOP_SPEC_R276_HEADING)  # pin move r292, r295, v0.7.0 S0
    return True


def _r260_loop_spec_section():
    """r260: the S4 FIX r260 record is the last section of docs/loop-spec.md: the scope, the owner answers, the F-03, F-02,
    F-01 and F-10 rules with the exact Summary lines, the pin moves and the exact-tail and section-order pin moves; no
    model name, machine path, URL or amount; no accepted-limits row."""
    text = _read(LOOP_SPEC)
    _require("one r260 heading", text.count(LOOP_SPEC_R260_HEADING) == 1)
    section = text[text.index(LOOP_SPEC_R260_HEADING):].splitlines()
    for line in LOOP_SPEC_R260_LINES:
        _require("the r260 record lacks %r" % line[:60], line in section)
    body = "\n".join(LOOP_SPEC_R260_LINES)
    for word in ("**Scope (fix r260).**", "F-03, F-02, F-01 and F-10", "\"I am willing to accept them\"",
                 "`check_pgx_tables`", "`assemble_pgx_gene`", "`require_pgx`", "`PGX_FIELDS`", "`phenotype_term`",
                 "no serial comma", "A, B, C, D and other medicines in the same guideline", "DP-16 and PGX-16 are not amended",
                 "nineteen curated markers were examined", "nineteen findings were examined",
                 "two discussion prompts were examined", "seven pharmacogenomic gene results were examined",
                 "one pharmacogenomic gene result was examined", "**Pin moves (fix r260).**", "`R256_RELEASE_PINS`",
                 "`R256_SUMMARY_NEW_TYPE_LINES`", "the r259 record becomes second to last", "No accepted-limits row is added"):
        _require("the r260 record lacks %r" % word, word in body)
    names = ["".join(parts) for parts in (("Op", "us"), ("Son", "net"), ("Cla", "ude"), ("Lu", "na"), ("S", "ol"))]
    for banned in names + ["/Users/", "/private/", "/home/", "$", "EUR", "USD", "https://"]:
        _require("no model name, machine path, URL or amount (%d characters)" % len(banned), banned not in body)
    problems = _generic_problems_in("\n".join(section), "loop-spec record")
    _require("the appended record is generic text and American English: %s" % "; ".join(problems), not problems)
    _require("the record is the third-to-last section", [ln for _, ln in _headings(text)][-12] == LOOP_SPEC_R260_HEADING)  # pin move r262, r264, r276, r295, v0.7.0 S0
    _require("AL-069 is appended to the register by the release verification (pin move r266 item 6)", "| AL-069 |" in _read(LIMITS))
    return True


def _r255_clarifying_sentences():
    """r255 item 9: the two clarifying sentences (no behavior change): PGX-20 states the RC-2 sex rule that production applies
    to AS-1 to AS-3 on chromosome X, and DP-16 names where `coverage_sentence` lives now."""
    pgx = _flat(_read(os.path.join(DOCS, "pharmacogenomics.md")))
    for phrase in ("On chromosome X production applies the RC-2 sex rule to AS-1 to AS-3",
                   "a copy count (AS-1) only for an inferred female",
                   "the single-copy statement (AS-2) only for an inferred male",
                   "any other inferred sex gives the neutral AS-3", "(amended: r255-ADJC)"):
        _require("PGX-20 lacks %r" % phrase, phrase in pgx)
    dp = _flat(_read(os.path.join(DOCS, "discussion-prompts.md")))
    for phrase in ("The function `coverage_sentence` now lives in tools/prompts.py (stage3/run.py imports it)",
                   "its text is unchanged (amended: r255-DP16)"):
        _require("DP-16 lacks %r" % phrase, phrase in dp)
    import importlib
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    _require("coverage_sentence is defined in tools/prompts.py", hasattr(importlib.import_module("prompts"), "coverage_sentence"))
    return True


def _r254_loop_spec_section():
    """r254: the S4 BUILD #13 record is the last section of docs/loop-spec.md: the scope, production R12, closed-frame
    equality and the shared frame code path, the section rules and model-made reports, the payload filter, the pin moves
    and the exact-tail and section-order pin moves; no model name, machine path or amount; no accepted-limits row."""
    text = _read(LOOP_SPEC)
    _require("one r254 heading", text.count(LOOP_SPEC_R254_HEADING) == 1)
    section = text[text.index(LOOP_SPEC_R254_HEADING):].splitlines()
    for line in LOOP_SPEC_R254_LINES:
        _require("the r254 record lacks %r" % line[:60], line in section)
    body = "\n".join(LOOP_SPEC_R254_LINES)
    for word in ("**Scope (build r254).**", "**Production R12 (DP-21).**", "`DP_FORBIDDEN_PATTERNS`", "`R12_EXACT_EXEMPT`",
                 "`r12_hits`", "WR-1", "**Closed-frame equality (DP-16 step 1).**", "tools/prompts.py", "without an import cycle",
                 "risk R-1", "redundant with the frame rule", "`notice_violations`", "model-made and unlabeled reports",
                 "**Payload filter (DP-25, DP-33, PGX-23).**", "`narration_view`", "no model client is called",
                 "**Pin moves (build r254).**", "`S2R7F.b1_build_messages_refuses_new_types`", "exact-tail assertion",
                 "section-order assertions", "second-to-last section", "sixth-to-last section",
                 "no accepted-limits row is added"):
        _require("the r254 record lacks %r" % word, word in body)
    names = ["".join(parts) for parts in (("Op", "us"), ("Son", "net"), ("Cla", "ude"), ("Lu", "na"), ("S", "ol"))]
    for banned in names + ["/Users/", "/private/", "$", "EUR", "USD", "https://"]:
        _require("no model name, machine path, URL or amount (%d characters)" % len(banned), banned not in body)
    problems = _generic_problems_in("\n".join(section), "loop-spec record")
    _require("the appended record is generic text and American English: %s" % "; ".join(problems), not problems)
    # pin move r255: the S4 BUILD #14 record follows, so the r254 record is the second-to-last section
    # pin move r256: one place, because the S4 BUILD #15 record follows it
    _require("the record is the seventh-to-last section", [ln for _, ln in _headings(text)][-16] == LOOP_SPEC_R254_HEADING)  # pin move r259, r260, r262, r264, r276, r295, v0.7.0 S0
    _require("AL-069 is appended to the register by the release verification (pin move r266 item 6)", "| AL-069 |" in _read(LIMITS))
    return True


def _v050s2r6_loop_spec_section():
    """The S2 BUILD #6 record (build r208) is one section of docs/loop-spec.md; it closes DP-13 and lists the eleven
    r186-scope clauses that remain for BUILD #7 (the Part P pin fixes the exact bytes)."""
    text = _read(LOOP_SPEC)
    _require("one S2 BUILD #6 heading", text.count(LOOP_SPEC_S2R6_HEADING) == 1)
    section = text[text.index(LOOP_SPEC_S2R6_HEADING):].splitlines()
    for line in LOOP_SPEC_S2R6_LINES:
        _require("S2 BUILD #6 record lacks %r" % line[:60], line in section)
    scope = next(ln for ln in LOOP_SPEC_S2R6_LINES if ln.startswith("- **r186-scope clauses "))
    closed, remaining = scope.split("Remaining", 1)
    ids = lambda part: re.findall(r"\b(?:DP|PGX)-\d+\b", part)
    first = next(ln for ln in LOOP_SPEC_S2F_LINES if ln.startswith("- **r186-scope clauses ")).split("Remaining", 1)[1]
    _require("DP-13 is the one clause closed: %r" % ids(closed), ids(closed) == ["DP-13"])
    _require("the eleven remaining clauses are the twelve of the S2 foundation record without DP-13",
             ids(remaining) == [i for i in ids(first) if i != "DP-13"] and len(ids(remaining)) == 11)
    register = next(ln for ln in LOOP_SPEC_S2R6_LINES if ln.startswith("- **Register "))
    _require("no accepted-limits row is added", "No accepted-limits row is added" in register)
    moves = next(ln for ln in LOOP_SPEC_S2R6_LINES if ln.startswith("- **Pin moves "))
    _require("the pin moves name the T-1 bound and the schema pin", "30 MB to 36 MB" in moves and "S2_SCHEMA_ADDITIONS_SHA256" in moves)
    return True


def _v050s1r_loop_spec_section():
    """The S1 rule-changes record is one section of docs/loop-spec.md, one line each (the Part P pin fixes the
    exact bytes)."""
    text = _read(LOOP_SPEC)
    _require("one S1 rule-changes heading", text.count(LOOP_SPEC_S1R_HEADING) == 1)
    section = text[text.index(LOOP_SPEC_S1R_HEADING):].splitlines()
    for line in LOOP_SPEC_S1R_LINES:
        _require("S1 rule-changes record lacks %r" % line[:60], line in section)
    for key in ("S1-SPEC-1 landed", "RC-5 flank", "Q-8 applied", "Q-10 applied", "Q-14 applied", "Q-18 applied",
                "S2 build order"):
        _require("%s recorded" % key, any(ln.startswith("- **%s" % key) for ln in LOOP_SPEC_S1R_LINES))
    order = next(ln for ln in LOOP_SPEC_S1R_LINES if ln.startswith("- **S2 build order"))
    where = [order.find(p) for p in ("DP-8 foundation", "RC-4 with RC-3", "RC-1 with RC-2", "RC-5 with RC-6",
                                     "haplotype caller")]
    _require("S2 build order is DP-8, RC-4+RC-3, RC-1+RC-2, RC-5+RC-6, caller: %r" % where,
             all(w >= 0 for w in where) and where == sorted(where))
    _require("the thresholds are recorded as owner-accepted proposals",
             "0.15 (band), 0.10 (agreement) and 0.30 (complement)" in " ".join(LOOP_SPEC_S1R_LINES)
             and "owner-accepted proposals" in " ".join(LOOP_SPEC_S1R_LINES))
    return True


# v0.5.0 S3 FIX r239 (round 1 for BUILD #9): the register and contract texts of the review r235 and r237 findings.
PGX_DOC = os.path.join(DOCS, "pharmacogenomics.md")


def _al_row(ident):
    return next(ln for ln in _read(LIMITS).splitlines() if ln.startswith("| %s |" % ident))


def _pgx_clause(ident, following):
    body = _read(PGX_DOC)
    start = body.index("**%s " % ident)
    return body[start:body.index("**%s " % following, start)]


def _r239_f12_texts():
    """r239 item 1 (F12): AL-061 and PGX-8 say what the caller guarantees: an allele or a term only when every
    consistent reading, superset readings included, agrees on it."""
    row = _al_row("AL-061")
    for phrase in ("never names the shared allele", "never a phenotype term",
                   "only when every consistent reading agrees on it", "`superset_alleles`"):
        _require("AL-061 says %r" % phrase, phrase in row)
    _require("AL-061 no longer promises the simplest name", "reported under that simplest name" not in row)
    pgx8 = _pgx_clause("PGX-8", "PGX-9")
    _require("PGX-8 carries the r239-1 amendment on superset alleles",
             "(amended: r239-1)" in pgx8 and "`superset_alleles`" in pgx8
             and "agrees on it" in _flat(pgx8))
    pgx10 = _pgx_clause("PGX-10", "PGX-11")
    _require("PGX-10 (d) counts the superset readings (amended: r239-1)",
             "(amended: r239-1)" in pgx10 and "superset" in pgx10)
    return True


def _r239_f8_al064():
    """r239 item 6 (F8): AL-064 states the exact partner comparison: only the `No Result` keys are read, a decisive
    comparison names the medicine even when other keys depend on the partner, and the withholding cases."""
    row = _al_row("AL-064")
    for phrase in ("the report uses no key that assumes a partner result",
                   "even when other keys of the medicine depend on the partner's result",
                   "either key has no usable text", "the normal key has more than one text"):
        _require("AL-064 says %r" % phrase, phrase in row)
    _require("AL-064 no longer says every partner-dependent medicine is withheld",
             "a medicine whose texts depend on the partner's result is not named" not in row)
    return True


def _r239_d1_texts():
    """r239 item 7 (owner ruling D1): AL-062 describes the TPMT readings with rs1800462 unresolved, and T9 says what
    the vendor record supports and that every-probe coverage is not established (no quotation)."""
    row = _al_row("AL-062")
    for phrase in ("rs1800462", "unresolved", "every TPMT result is partial", "`*2/*3A`", "no tested allele"):
        _require("AL-062 says %r" % phrase, phrase in row)
    body = _read(CURATION)
    start = body.index("### T9 Document records table")
    t9 = body[start:body.index("\n## ", start)]
    flat = _flat(t9)
    _require("T9 carries the r239-7 amendment", "(amended: r239-7)" in t9)
    _require("T9 says every-probe coverage is not established",
             "does not establish that every probe is on the forward strand of the stated build" in flat)
    _require("T9 says no marker is resolved by the record", "rs1800462 stays unresolved" in flat)
    return True


# r281 (issue 25, D3): every test source is ASCII. A literal non-ASCII character in a test is invisible in review
# (a confusable letter looks like its ASCII twin), so an intentional input is spelled with a \u escape and the
# gate fails on any literal one. The scan reads bytes and never prints the character: a finding is
# "file:line U+XXXX" (or "invalid-utf8 0xNN" for a byte that is not UTF-8).
TESTS_ASCII_KNOWN = ("test_category.py", "test_cli.py", "test_contracts.py", "test_docs_release.py", "test_evidence.py",
                     "test_guard.py", "test_interpretation.py", "test_pipeline.py", "test_release_panel.py",
                     "test_report_readability.py", "test_result_block.py", "test_suggest_targets.py",
                     "test_tmp_hygiene.py")
# (file, line, label) -> the stated reason a literal non-ASCII character cannot be converted. None is allowed.
TESTS_ASCII_EXCEPTIONS = {}


def _non_ascii_findings(name, data, exceptions=None):
    """Every non-ASCII character of the bytes `data` as "name:line U+XXXX"; only an exact (name, line, label)
    exception is skipped. Lines are counted by LF only."""
    exceptions = TESTS_ASCII_EXCEPTIONS if exceptions is None else exceptions
    found = []
    for number, line in enumerate(data.decode("utf-8", "surrogateescape").split("\n"), 1):
        if line.isascii():
            continue
        for ch in line:
            code = ord(ch)
            if code < 128:
                continue
            label = "invalid-utf8 0x%02X" % (code - 0xDC00) if 0xDC80 <= code <= 0xDCFF else "U+%04X" % code
            if (name, number, label) in exceptions:
                continue
            found.append("%s:%d %s" % (name, number, label))
    return found


def _tests_py_files(root=ROOT):
    """The path (relative to `root`) of every .py file under root/tests (a directory walk, so a new file is
    covered before it is staged and without git). A symlinked directory is refused at any depth: the walk does
    not follow it, so a source behind it would go unread (r286)."""
    out = []
    for base, dirs, files in os.walk(os.path.join(root, "tests")):
        for d in dirs:
            if os.path.islink(os.path.join(base, d)):
                shown = os.path.relpath(os.path.join(base, d), root).replace(os.sep, "/")
                raise _Gate("tests/ holds a symlinked directory (%s); the scan does not follow it, so remove it"
                            % shown.encode("ascii", "backslashreplace").decode("ascii"))
        dirs[:] = sorted(d for d in dirs if d != "__pycache__")
        for f in sorted(files):
            if f.endswith(".py"):
                out.append(os.path.relpath(os.path.join(base, f), root).replace(os.sep, "/"))
    return out


def _tests_ascii_check(rels, read):
    findings = []
    for rel in rels:
        findings.extend(_non_ascii_findings(rel, read(rel)))
    _require("a literal non-ASCII character is in a test source; write it as a \\u escape (%d: %s)"
             % (len(findings), "; ".join(findings)), not findings)


def _read_bytes(rel, root=ROOT):
    with open(os.path.join(root, rel), "rb") as fh:
        return fh.read()


def _r281_tests_are_ascii(root=ROOT):
    """r281: no test source holds a literal non-ASCII character (no exception is allowed). `root` is the
    repository root; the semantics check below runs this same function on temporary trees."""
    rels = _tests_py_files(root)
    for known in TESTS_ASCII_KNOWN:
        _require("the walk of tests/ finds %s" % known, "tests/" + known in rels)
    _tests_ascii_check(rels, lambda rel: _read_bytes(rel, root))
    return True


def _r281_tests_ascii_scan_semantics():
    """r281: the scan itself, on synthetic bytes (built with escapes, so this file stays ASCII)."""
    def scan(data, exceptions=None):
        return _non_ascii_findings("f.py", data, {} if exceptions is None else exceptions)

    long_prefix = b"a = 1\n" * 20000
    cases = (
        ("ASCII only (including 0x7f)", b"x = 1\n\x7f\n", []),
        ("the first byte of the file", b"\xc3\xa9\nx\n", ["f.py:1 U+00E9"]),
        ("the last byte of the file, no final newline", b"a\nb\nc\xe2\x80\x94", ["f.py:3 U+2014"]),
        ("after a long ASCII prefix (the whole file is read)", long_prefix + b"\xe2\x80\x94", ["f.py:20001 U+2014"]),
        ("two on one line, in order", b"\xd0\xbe\xd0\xb5\n", ["f.py:1 U+043E", "f.py:1 U+0435"]),
        ("a character above the BMP", "\U0001f600\n".encode("utf-8"), ["f.py:1 U+1F600"]),
        ("the first non-ASCII code point", b"\xc2\x80", ["f.py:1 U+0080"]),
        ("a Latin-1 code point is not allowed", b"\xc3\xa9", ["f.py:1 U+00E9"]),
        ("a byte order mark", b"\xef\xbb\xbfx = 1\n", ["f.py:1 U+FEFF"]),
        ("a line separator is not a line break, only LF is", b"a\xe2\x80\xa8b\nc\xc3\xa9\n",
         ["f.py:1 U+2028", "f.py:2 U+00E9"]),
        ("a byte that is not UTF-8", b"a\n\xff\n", ["f.py:2 invalid-utf8 0xFF"]),
    )
    for label, data, want in cases:
        got = scan(data)
        _require("%s: %r" % (label, got), got == want)
        _require("%s: a finding holds no non-ASCII character" % label, all(f.isascii() for f in got))
    both = b"\xc3\xa9\n\xc3\xa9\xd0\xbe\n"
    _require("an exact exception skips only that character",
             scan(both, {("f.py", 1, "U+00E9"): "stated reason"}) == ["f.py:2 U+00E9", "f.py:2 U+043E"])
    _require("an exception for the same line is not an exception for another code point",
             scan(b"\xc3\xa9\xd0\xbe\n", {("f.py", 1, "U+00E9"): "stated reason"}) == ["f.py:1 U+043E"])
    _require("an exception for another file is not honored",
             scan(b"\xc3\xa9\n", {("g.py", 1, "U+00E9"): "stated reason"}) == ["f.py:1 U+00E9"])
    _require("no exception is allowed", TESTS_ASCII_EXCEPTIONS == {})
    # the check raises for a bad file in any position, names it without printing the character, and passes a clean tree
    clean = b"x = 1\n"
    bad = b"y = '\xd0\xbe'\n"
    for order in ((bad, clean, clean), (clean, bad, clean), (clean, clean, bad)):
        tree = {"tests/t%d.py" % i: data for i, data in enumerate(order)}
        try:
            _tests_ascii_check(sorted(tree), tree.__getitem__)
        except _Gate as exc:
            message = str(exc)
            _require("the refusal names the file, line and code point: %s" % message, "U+043E" in message)
            _require("the refusal holds no non-ASCII character", message.isascii())
        else:
            raise _Gate("a tree with a literal non-ASCII character was accepted: %r" % (order,))
    _tests_ascii_check(["tests/a.py", "tests/b.py"], {"tests/a.py": clean, "tests/b.py": clean}.__getitem__)
    # the whole real check (walk, floor, read from disk, scan) on temporary trees: a bad character after a long
    # ASCII prefix in each known file name in turn, a file below a subdirectory, and a known file that is missing
    prefix = b"x = 1\n" * 3000

    def make(root, extra=None, missing=None, bad_name=None):
        os.makedirs(os.path.join(root, "tests"))
        for name in TESTS_ASCII_KNOWN:
            if name == missing:
                continue
            with open(os.path.join(root, "tests", name), "wb") as fh:
                fh.write(prefix + bad if name == bad_name else clean)
        for rel, data in (extra or {}).items():
            os.makedirs(os.path.dirname(os.path.join(root, rel)), exist_ok=True)
            with open(os.path.join(root, rel), "wb") as fh:
                fh.write(data)

    def refusal(root):
        try:
            _r281_tests_are_ascii(root)
        except _Gate as exc:
            _require("the refusal on a temporary tree holds no non-ASCII character", str(exc).isascii())
            return str(exc)
        return None

    with tempfile.TemporaryDirectory() as tmp:
        make(os.path.join(tmp, "clean"))
        _require("a clean temporary tree passes the real check", refusal(os.path.join(tmp, "clean")) is None)
        for i, name in enumerate(TESTS_ASCII_KNOWN):
            case = os.path.join(tmp, "bad%d" % i)
            make(case, bad_name=name)
            message = refusal(case)
            _require("the real check refuses a bad character in tests/%s (after a long prefix)" % name,
                     message is not None and "tests/%s:3001 U+043E" % name in message)
        make(os.path.join(tmp, "sub"), extra={"tests/sub/deep.py": bad})
        message = refusal(os.path.join(tmp, "sub"))
        _require("the real check refuses a bad file below a subdirectory",
                 message is not None and "tests/sub/deep.py:1 U+043E" in message)
        make(os.path.join(tmp, "gone"), missing="test_guard.py")
        message = refusal(os.path.join(tmp, "gone"))
        _require("the real check refuses a tree that lacks a known file",
                 message is not None and "finds test_guard.py" in message)
        # r286 (S2-D3-1): a source reachable under tests/ only through a symlinked directory is never read by the
        # walk, so the check refuses every symlinked directory (it does not follow one); a symlinked file is read
        hidden = b"# literal: \xc3\xa9\n"

        def linked(name, setup, extra=None):
            case = os.path.join(tmp, name)
            make(case, extra=dict({"outside/hidden.py": hidden}, **(extra or {})))
            setup(case)
            return refusal(case)

        message = linked("link-bad", lambda r: os.symlink("../outside", os.path.join(r, "tests", "linked")))
        _require("the real check refuses a non-ASCII source behind a symlinked directory of tests/",
                 message is not None and "tests/linked" in message)
        message = linked("link-ascii", lambda r: os.symlink("../outside", os.path.join(r, "tests", "linked")),
                         {"outside/hidden.py": clean})
        _require("the real check refuses a symlinked directory that holds only ASCII",
                 message is not None and "tests/linked" in message)
        message = linked("link-deep", lambda r: os.symlink("../../outside", os.path.join(r, "tests", "sub", "linked")),
                         {"tests/sub/ok.py": clean})
        _require("the real check refuses a symlinked directory below a subdirectory",
                 message is not None and "tests/sub/linked" in message)
        message = linked("link-loop", lambda r: os.symlink("..", os.path.join(r, "tests", "loop")))
        _require("the real check refuses a symlinked directory that loops back",
                 message is not None and "tests/loop" in message)
        message = linked("link-cache", lambda r: os.symlink("../outside", os.path.join(r, "tests", "__pycache__")))
        _require("the real check refuses a symlinked directory named __pycache__",
                 message is not None and "tests/__pycache__" in message)
        message = linked("link-name", lambda r: os.symlink("../outside", os.path.join(r, "tests", "link-\u00e9")))
        _require("the refusal for a link with a non-ASCII name spells the name with an escape",
                 message is not None and "tests/link-\\xe9" in message)
        message = linked("link-file", lambda r: os.symlink("../outside/hidden.py", os.path.join(r, "tests", "link.py")))
        _require("the real check still reads a symlinked .py file",
                 message is not None and "tests/link.py:1 U+00E9" in message)
        message = linked("link-none", lambda r: None)
        _require("a tree with a directory outside tests/ and no link passes the real check", message is None)
    return True


def _r281_loop_spec_d3_section():
    """r281: the D3 subsection (issue 25) follows the D6 subsection in the v0.5.1 S2 follow-ups section of
    docs/loop-spec.md: the scope, the old state, the conversion rules, the identity proof, the gate, the exception
    (none), the mutants, the pin moves and the register; a level-three subsection, so no level-two heading moves;
    no model name, machine path, URL or currency amount."""
    text = _read(LOOP_SPEC)
    heading = "### D3 (issue 25, build r281)"
    _require("one r281 subsection heading", text.count(heading) == 1)
    _require("the D3 subsection follows the D6 subsection",
             text.index("### D6 (issue 28, build r279)") < text.index(heading))
    body = "\n".join(text[text.index(heading):].splitlines())
    for word in ("**Scope (build r281).**", "**Old state (build r281).**", "**Conversion rules (build r281).**",
                 "**Identity proof (build r281).**", "**Gate (build r281).**", "**Allowed exception (build r281).**",
                 "**Mutants (build r281).**", "**Pin moves (build r281).**", "**Register (build r281).**",
                 "45 lines", "`R281.tests_are_ascii`", "`R281.tests_ascii_scan_semantics`", "`R281.loop_spec_d3_record`",
                 "`TESTS_ASCII_EXCEPTIONS`", "ast.parse(source)", "None. `TESTS_ASCII_EXCEPTIONS`",
                 "No accepted-limits row is added"):
        _require("the r281 record lacks %r" % word, word in body)
    for old_line in [ln for ln in LOOP_SPEC_R276_LINES if ln.startswith(("- **", "### D2", "### D4", "### D5", "### D6"))
                     and "(build r281)" not in ln and "### D3" not in ln]:
        _require("the r276 section pin keeps %r" % old_line[:40], old_line in text)
    names = ["".join(parts) for parts in (("Op", "us"), ("Son", "net"), ("Cla", "ude"), ("Lu", "na"), ("S", "ol"),
                                           ("Fa", "ble"), ("Ha", "iku"), ("GP", "T-"), ("Co", "dex"))]
    for banned in names + ["/Users/", "/private/", "/home/", "$", "EUR", "USD", "https://"]:
        _require("no model name, machine path, URL or amount (%d characters)" % len(banned), banned not in body)
    _require("the record claims no release (the status is a release candidate until the owner tags)",
             not re.search(r"\b(?:is|was|has been|have been|are|were) (?:released|published|tagged)\b", body))
    problems = _generic_problems_in(body, "loop-spec record")
    _require("the appended record is generic text and American English: %s" % "; ".join(problems), not problems)
    _require("the section stays the second-to-last level-two section (the S3 release verification record follows it)",
             [ln for _, ln in _headings(text)][-5] == LOOP_SPEC_R276_HEADING)  # pin move r292, r295, v0.7.0 S0
    return True


R291_DOC = os.path.join(DOCS, "test-temp-cleanup.md")
R291_TMP_HYGIENE = os.path.join(ROOT, "tests", "test_tmp_hygiene.py")
R291_SENTENCES = (
    "The child also reports the largest total it read before each outermost call of `os.remove`, `os.unlink` or "
    "`shutil.rmtree`, and once at the end.",
    "This is a sampled lower bound of the live peak: renames and replacements out of the parent, truncation, and "
    "file-system changes made by a subprocess can remove bytes between two readings, so the reported value may "
    "understate the live peak.",
    "Both figures are lower bounds of the live peak, and both are bounded by the same limit.",
    "A neighbor beside the measured parent is never counted; an entry inside it is.",
)
R291_OLD_PHRASES = ("exact live peak", "does not vary")
R291_BULLET = "- **Fix r291 (S2-X-1).**"


def _r291_comment_blocks(src):
    """Contiguous runs of comment lines of a Python source: (first line number, normalized text), by tokenize."""
    import tokenize
    rows = {}
    for tok in tokenize.generate_tokens(io.StringIO(src).readline):
        if tok.type == tokenize.COMMENT:
            rows[tok.start[0]] = tok.string.lstrip("#").strip()
    blocks, run = [], []
    for row in sorted(rows):
        if run and row != run[-1] + 1:
            blocks.append(run)
            run = []
        run.append(row)
    if run:
        blocks.append(run)
    return [(r[0], r[-1], " ".join(" ".join(rows[i] for i in r).split())) for r in blocks]


def _r291_wording_problems(doc_text, src_text):
    """Problems with the wording of the TMP11 live peak: the doc paragraph and the comments of the test file."""
    problems = []
    paras = [" ".join(p.split()) for p in doc_text.split("\n\n") if p.strip().startswith("The peak is reported twice")]
    if len(paras) != 1:
        problems.append("the doc has %d paragraphs that start 'The peak is reported twice'" % len(paras))
    para = paras[0] if paras else ""
    for sentence in R291_SENTENCES:
        if sentence not in para:
            problems.append("the doc paragraph lacks the sentence %r" % sentence[:40])
    for phrase in R291_OLD_PHRASES:
        if phrase in para.lower():
            problems.append("the doc paragraph still says %r" % phrase)
    blocks = _r291_comment_blocks(src_text)
    for first, last, text in blocks:
        for phrase in R291_OLD_PHRASES:
            if phrase in text.lower():
                problems.append("a comment (lines %d to %d) still says %r" % (first, last, phrase))
    lines = src_text.splitlines()
    for anchor in ("PEAK_LIVE_BYTES = ", "LIVE_TRACKER_SRC = "):
        rows = [i + 1 for i, ln in enumerate(lines) if ln.startswith(anchor)]
        if len(rows) != 1:
            problems.append("%d lines start with %r" % (len(rows), anchor))
            continue
        above = [text for first, last, text in blocks if last == rows[0] - 1]
        if not above:
            problems.append("no comment sits directly above %r" % anchor)
        elif "sampled lower bound" not in above[0] or "understate" not in above[0]:
            problems.append("the comment above %r does not say 'sampled lower bound' and 'understate'" % anchor)
    return problems


def _r291_tmp11_peak_wording():
    """r291 (S2-X-1): the child's live peak is a sampled lower bound, not an exact figure. The doc paragraph and the
    comments of tests/test_tmp_hygiene.py say so; the earlier words are gone; the loop-spec D6 subsection carries the
    fix bullet. The pure function is also run on synthetic texts, so a weakened scan is noticed."""
    doc = _read(R291_DOC)
    src = _read(R291_TMP_HYGIENE)
    problems = _r291_wording_problems(doc, src)
    _require("the TMP11 peak wording: %s" % "; ".join(problems), not problems)
    # the pure function on synthetic texts
    good_doc = "A.\n\n" + " ".join(("The peak is reported twice.",) + R291_SENTENCES).replace(". ", ".\n") + "\n\nB.\n"
    good_src = ("# a sampled lower bound that may understate\nPEAK_LIVE_BYTES = 1\n"
                "# a sampled lower bound; it may understate\n# the live peak\nLIVE_TRACKER_SRC = r\'\'\'x\'\'\'\n")
    _require("synthetic clean texts are accepted", not _r291_wording_problems(good_doc, good_src))
    _require("synthetic: the old phrase in the doc is refused",
             _r291_wording_problems(good_doc.replace("reported twice.", "reported twice, the exact live peak."), good_src)
             and _r291_wording_problems(good_doc.replace("reported twice.", "reported twice; it does not\nvary."),
                                        good_src))
    _require("synthetic: a missing sentence is refused",
             _r291_wording_problems(good_doc.replace("is never counted", "is counted"), good_src))
    _require("synthetic: the old phrase in a comment is refused, also across two lines",
             _r291_wording_problems(good_doc, good_src + "# the exact live peak\n")
             and _r291_wording_problems(good_doc, good_src + "# the exact live\n# peak\n")
             and _r291_wording_problems(good_doc, good_src + "x = 1  # which does not vary\n"))
    _require("synthetic: a comment above an anchor without the words is refused",
             _r291_wording_problems(good_doc, good_src.replace("sampled lower bound that may understate",
                                                                "a figure"))
             and _r291_wording_problems(good_doc, good_src.replace("a sampled lower bound; it may understate",
                                                                    "a figure")))
    # the loop-spec D6 subsection carries the fix bullet, after the Register bullet of r279 and before the next subsection
    spec = _read(LOOP_SPEC)
    start = spec.index("### D6 (issue 28, build r279)")
    end = spec.index("\n### ", start + 1)
    sub = spec[start:end]
    _require("the D6 subsection has one Fix r291 bullet, after the Register bullet",
             sub.count(R291_BULLET) == 1 and sub.index("**Register (build r279).**") < sub.index(R291_BULLET))
    bullet = [ln for ln in sub.splitlines() if ln.startswith(R291_BULLET)][0]
    for word in ("sampled lower bound", "S2-X-1", "exact", "does not vary", "synthetic", "no undercount",
                 "bound is unchanged"):
        _require("the Fix r291 bullet lacks %r" % word, word in bullet)
    return True


R239_GATES = [
    ("R239.F12_al061_and_pgx8_state_the_guarantee", _r239_f12_texts),
    ("R239.D1_al062_and_t9_state_the_ruling", _r239_d1_texts),
    ("R239.loop_spec_fix_record", _r239_loop_spec_section),
    ("R240.loop_spec_fix_record", _r240_loop_spec_section),
    ("R241.loop_spec_fix_record", _r241_loop_spec_section),
    ("R243.loop_spec_close_record", _r243_loop_spec_section),
    ("R245.loop_spec_build11_record", _r245_loop_spec_section),
    ("R246.loop_spec_build12_record", _r246_loop_spec_section),
    ("R247.loop_spec_fix_record", _r247_loop_spec_section),
    ("R251.loop_spec_fix_record", _r251_loop_spec_section),
    ("R252.loop_spec_fix_record", _r252_loop_spec_section),
    ("R254.loop_spec_build_record", _r254_loop_spec_section),
    ("R255.loop_spec_build_record", _r255_loop_spec_section),
    ("R255.clarifying_sentences", _r255_clarifying_sentences),
    ("R256.loop_spec_build_record", _r256_loop_spec_section),
    ("R259.loop_spec_fix_record", _r259_loop_spec_section),
    ("R260.loop_spec_fix_record", _r260_loop_spec_section),
    ("R262.loop_spec_fix_record", _r262_loop_spec_section),
    ("R264.loop_spec_fix_record", _r264_loop_spec_section),
    ("R266.loop_spec_release_record", _r266_loop_spec_section),
    ("R268.loop_spec_fix_record", _r268_loop_spec_section),
    ("R270.loop_spec_sex_inference_record", _r270_loop_spec_section),
    ("R274.loop_spec_fix_record", _r274_loop_spec_section),
    ("R276.loop_spec_followups_record", _r276_loop_spec_section),
    ("R292.loop_spec_release_verification_record", _r292_loop_spec_section),
    ("R292.version_statements_name_the_current_version", _r292_version_statements),
    ("R294.classification_bullet_is_pinned", _r294_classification_bullet),
    ("R294.classification_counts_are_recomputed", _r294_classification_counts_are_recomputed),
    ("R277.loop_spec_d4_record", _r277_loop_spec_d4_section),
    ("R278.loop_spec_d2_record", _r278_loop_spec_d2_section),
    ("R279.loop_spec_d6_record", _r279_loop_spec_d6_section),
    ("R281.tests_are_ascii", _r281_tests_are_ascii),
    ("R281.tests_ascii_scan_semantics", _r281_tests_ascii_scan_semantics),
    ("R281.loop_spec_d3_record", _r281_loop_spec_d3_section),
    ("R291.tmp11_peak_is_a_sampled_lower_bound", _r291_tmp11_peak_wording),
    ("R239.F8_al064_states_the_partner_comparison", _r239_f8_al064),
    # pin move post-v0.7.0: replaces V070RV.current_status_is_a_release_candidate and
    # V070RV.candidate_panel_is_not_called_shipped
    ("POST070.current_status_is_shipped", _post070_current_status_wording),
    ("V070RV.curation_release_record", _v070rv_curation_record),
    ("V030S3G.denylist_skips_no_span", _v030s3g_denylist_skips_no_span),  # pin move post-v0.7.0
    ("V070RV.guide_medicine_index_sentence", _v070rv_guide_index_sentence),
    ("V060RV.release_sentences_read_as_approved", _v060rv_release_sentences),
    ("POST060.roadmap_shipped_section", _post060_roadmap_shipped_section),  # was V060RV.roadmap_release_candidate_section
    ("V060S0.loop_spec_run_sheet_record", _v060s0_loop_spec_section),
    ("V070S0.loop_spec_run_sheet_record", _v070s0_loop_spec_run_sheet_record),
    ("V060S1.loop_spec_plan_decisions", _v060s1_loop_spec_plan_decisions),
    ("V060S5.record_sentences", _v060s5_record_sentences),
    ("V060RV.loop_spec_release_record", _v060rv_loop_spec_section),
    ("V060S0.report_content_contract", _v060s0_report_content_contract),
    ("V060S0.report_content_review_fixes", _v060s0_report_content_review_fixes),
    ("V060S2.report_content_rd26_additions", _v060s2_report_content_rd26_additions),
    ("V060S2.curation_content_record", _v060s2_curation_content_record),
    ("V060S2.curation_text_record", _v060s2_curation_text_record),
    ("V060S2.reference_data_release_rebuild", _v060s2_reference_data_release_rebuild),
    ("V060S2.report_content_moved_citation", _v060s2_report_content_moved_citation),
]


def run(check):
    def attempt(name, fn):
        try:
            result = fn()
        except Exception as exc:  # noqa: BLE001
            print(f"  detail {name}: {type(exc).__name__}: {exc}")
            check(name, False)
            return
        if not result:
            print(f"  detail {name}: gate returned false")
        check(name, bool(result))

    attempt("R4B.readme_mentions_release_panel_workflow", _readme_release_panel_workflow)
    attempt("R4B.readme_names_private_output_location_rule", _readme_private_output_rule)
    attempt("R4B.readme_template_only_command", _readme_template_only_command)
    attempt("R4B.readme_limitations_list", _readme_limitations_list)
    attempt("R4B.readme_no_real_paths_or_names", _readme_no_real_paths_or_names)
    attempt("R4B.version_consistent", _version_consistent)
    attempt("R4B.runtime_dependencies_empty", _runtime_dependencies_empty)
    attempt("R4B.readme_status_exact", _readme_status_exact)
    attempt("R4B.readme_testing_section_complete", _readme_testing_section_complete)
    attempt("R278.readme_testing_entry_points", _readme_testing_entry_points)
    attempt("R4B.agents_md_current_state", _agents_md_current_state)
    attempt("R4B.accepted_limits_rows_append_only", _accepted_limits_rows_append_only)
    attempt("R4B.release_doc_status_section", _release_doc_status_section)
    attempt("R4B.accepted_limits_rows_028_to_030_present",
            _accepted_limits_rows_028_to_030_present)
    attempt("R4B.accepted_limits_existing_rows_unchanged_after_029",
            _accepted_limits_existing_rows_unchanged_after_029)
    attempt("R4B.curation_limitations_no_reserves_sentence",
            _curation_limitations_no_reserves_sentence)
    attempt("R4B.curation_reserves_section_states_none_exist",
            _curation_reserves_section_states_none_exist)
    attempt("R4B.release_doc_dod_amendment", _release_doc_dod_amendment)

    attempt("R5.readme_pick_your_path_names_three_paths", _readme_pick_your_path)
    attempt("R5.readme_links_new_docs_and_they_exist", _readme_links_new_docs)
    attempt("R5.readme_documentation_map", _readme_documentation_map)
    attempt("R5.readme_keeps_sections_and_moves_reference_content",
            _readme_kept_sections_and_moved_content)
    attempt("R5.readme_quickstart_a_content", _readme_quickstart_a)
    attempt("R5.readme_quickstart_commands_run", _readme_quickstart_commands_run)
    attempt("R5.new_docs_have_required_headings", _new_docs_headings)
    attempt("R5.relative_links_resolve", _docs_relative_links_resolve)
    attempt("R5.new_docs_offline_commands_run", _docs_offline_commands_run)
    attempt("R5.new_docs_flags_exist_in_help", _docs_flags_exist_in_help)
    attempt("R5.reference_data_names_sources_fixtures_and_links",
            _reference_data_names_sources_fixtures_and_files)
    attempt("R5.reference_data_cache_names_match_code",
            _reference_data_cache_names_match_code)
    attempt("R5.new_docs_content_pins", _new_docs_content_pins)
    attempt("R5.report_excerpts_are_real", _report_excerpts_are_real)
    attempt("R5.docs_are_generic_text", _new_docs_generic_text)
    attempt("R5.reference_data_cache_table_matches_code",
            _reference_data_cache_table_matches_code)
    attempt("R5.reference_data_flag_rows_match_flags",
            _reference_data_flag_rows_match_flags)
    attempt("R5.readme_where_to_keep_files_pinned", _readme_where_to_keep_files_pinned)
    attempt("R5.symlink_statements_text", _symlink_statements_text)
    attempt("R5.symlink_statements_match_cli", _symlink_statements_match_cli)
    attempt("R5.docs_flags_are_real_flags", _docs_flags_are_real)
    attempt("R5.docs_fixture_paths_exist", _docs_fixture_paths_exist)
    attempt("R6.readme_opening_states_template_path_first", _r6_readme_opening_template_first)
    attempt("R6.pick_your_path_says_template_only_once", _r6_pick_your_path_says_template_only_once)
    attempt("R6.readme_how_it_works_marks_the_template_path", _r6_readme_how_it_works_marks_the_template_path)
    attempt("R6.getting_started_says_template_only_and_not_verified",
            _r6_getting_started_says_template_only_and_not_verified)
    attempt("R6.getting_started_explains_used_fallback", _r6_used_fallback_explained)
    attempt("R6.getting_started_template_failure_troubleshooting", _r6_template_failure_troubleshooting)
    attempt("R6.template_failure_example_is_real", _r6_template_failure_example_is_real)
    attempt("R6.accepted_limits_al031_al032_verbatim", _r6_accepted_limits_al031_al032_verbatim)
    attempt("S3B.docs_panel_counts_match_panel", _s3b_docs_panel_counts_match_panel)
    attempt("S3B.limitation_panel_statement_count_free",
            _s3b_limitation_panel_statement_count_free)
    attempt("S3B.multi_allelic_rows_have_note", _s3b_multi_allelic_rows_have_note)
    attempt("S3B.loop_spec_records_d8", _s3b_loop_spec_records_d8)
    attempt("S3B.curation_release_paragraph_matches_tables",
            _s3b_curation_release_paragraph_matches_tables)
    attempt("S3B.release_paragraph_gate_rejects_contradictions",
            _s3b_release_paragraph_gate_rejects_contradictions)
    attempt("L.runner_copies_guard_selftest_files", _runner_copies_guard_selftest_files)
    attempt("V030S3.release_wording", _v030s3_release_wording)
    attempt("V040S4.version_literals_agree", _v040_s4_version_literals_agree)
    attempt("V040S4.roadmap_status_exact", _v040_s4_roadmap_status_exact)
    attempt("V050P.shipped_status_texts_exact", _v050p_shipped_status_texts_exact)
    attempt("V050P.roadmap_sections", _v050p_roadmap_sections)
    attempt("V050P.roadmap_v050_section", _v050p_roadmap_v050_section)
    attempt("R292.roadmap_v051_section", _r292_roadmap_v051_section)
    attempt("V050P.roadmap_later_section", _v050p_roadmap_later_section)
    attempt("PLAN.roadmap_planned_sections_need_no_pin_move", _roadmap_planned_sections_need_no_pin_move)
    attempt("V050P.loop_spec_part_p", _v050p_loop_spec_part_p)
    attempt("V050S0.loop_spec_s0_section", _v050s0_loop_spec_s0_section)
    attempt("V050S0.loop_spec_review_dispositions", _v050s0_loop_spec_review_dispositions)
    attempt("V030S3.accepted_limits_rows", _v030s3_accepted_limits_rows)
    attempt("V030S3F.docs_excerpt_reflects_equal_reference_sentence",
            _v030s3f_excerpt_reflects_equal_reference_sentence)
    attempt("V030S3G.no_release_claim_in_release_docs", _v030s3g_no_release_claim_in_release_docs)
    attempt("DA.doc_exists_and_clause_ids", _da_doc_exists_and_clause_ids)
    attempt("DA.r158_markers_on_amended_clauses", _da_r158_markers)
    attempt("DA.owner_decisions_recorded", _da_owner_decisions_recorded)
    attempt("DA.forbidden_pattern_block_exact", _da_pattern_block_exact)
    attempt("DA.r158_corpus_classified_by_oracle", _da_corpus_classified)
    attempt("DA.pattern_examples_classified", _da_examples_classified)
    attempt("DA.exemptions_equal_production_strings", _da_exemptions_exact)
    attempt("DA.exemptions_exact_and_adjacency_scanned", _da_exemption_adjacency)
    attempt("DA.state_frames_and_caveats", _da_state_frames_and_caveats)
    attempt("DA.scope_words_equal_vocabulary", _da_scope_vocabulary)
    attempt("DA.panel_curation_records_contract", _da_panel_curation_records_contract)
    attempt("DA.loop_spec_records_s1_decisions", _da_loop_spec_s1_record)
    attempt("DA.fix_r160_r161_markers_on_amended_clauses", _da_fix_r160_r161_markers)
    attempt("DA.fix_s01_c43_scope_sentence", _da_fix_s01_scope_sentence)
    attempt("DA.fix_lf1_reassurance_and_confusables_rejected", _da_fix_lf1_reassurance_and_confusables)
    attempt("DA.fix_s04_glued_exemptions_scanned", _da_fix_s04_glued_exemptions_scanned)
    attempt("DA.fix_s10_frame_swap_rejected", _da_fix_s10_frame_swap_rejected)
    attempt("DA.fix_s07_c52_all_excluded_sentence", _da_fix_s07_c52_sentence)
    attempt("DA.fix_loop_spec_records_dispositions", _da_fix_loop_spec_dispositions)
    attempt("DA.fix_s09_registry_pinned_and_passes", _da_fix_registry_pinned)
    attempt("DA.fix_s01_mixed_report_template_text", _da_fix_mixed_report)
    attempt("DA.fix_lf1_r160_cases_rejected_as_report_text", _da_fix_r160_cases_rejected_as_report_text)
    attempt("DA.fix_s10_frame_bindings_independent", _da_fix_frame_bindings_independent)
    attempt("DA.fix_lf1_compatibility_forms_normalized", _da_fix_lf1_compatibility_forms)
    attempt("V050S1.contract_docs_exist_with_clause_ids", _v050s1_contract_docs_and_clause_ids)
    attempt("V050S1.r185_markers_present", _v050s1_r185_markers)
    attempt("V050S1.dpf_pattern_block_hash", _v050s1_dpf_block_hash)
    attempt("V050S1.r186_rulings_recorded", _v050s1_r186_rulings)
    attempt("V050S1.loop_spec_s1_contracts_section", _v050s1_loop_spec_s1_section)
    attempt("V050S1R.rule_changes_doc_exists_with_clause_ids", _v050s1r_doc_and_clause_ids)
    attempt("V050S1R.r185_markers_present", _v050s1r_markers)
    attempt("V050S1R.rc4_text_exact_and_hashed", _v050s1r_rc4_text_hash)
    attempt("V050S1R.loop_spec_s1_rule_changes_section", _v050s1r_loop_spec_section)
    attempt("V050S1D.loop_spec_s1_code_review_section", _v050s1d_loop_spec_code_review_section)
    attempt("V050S1N.dp21_identifier_grammar_and_record", _v050s1n_dp21_identifier_grammar)
    attempt("V050S2F.loop_spec_s2_foundation_record", _v050s2f_loop_spec_section)
    attempt("V050S2R4.loop_spec_s2_build4_record", _v050s2r4_loop_spec_section)
    attempt("V050S2R5.loop_spec_s2_build5_record", _v050s2r5_loop_spec_section)
    attempt("V050S2R6.loop_spec_s2_build6_record", _v050s2r6_loop_spec_section)
    attempt("V050S2C3A.loop_spec_s2_code_review2_fixes_a_record", _v050s2c3a_loop_spec_section)
    attempt("V050S2C3B.loop_spec_s2_code_review2_fixes_b_record", _v050s2c3b_loop_spec_section)
    attempt("V050S2R7.loop_spec_s2_build7_record", _v050s2r7_loop_spec_section)
    attempt("V050S2C4.loop_spec_s2_code_review3_fixes_record", _v050s2c4_loop_spec_section)
    attempt("V050S3B8.loop_spec_s3_build8_amendments_record", _v050s3b8_loop_spec_section)
    attempt("V050S3C1.loop_spec_s3_code_review1_fixes_record", _v050s3c1_loop_spec_section)
    attempt("V050S3B9.loop_spec_s3_build9_pgx_curation_record", _v050s3b9_loop_spec_section)
    attempt("V050S3B10.loop_spec_s3_build10_fast_track_record", _v050s3b10_loop_spec_section)
    for name, fn in R239_GATES:
        attempt(name, fn)


def main():
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
    import runtmp
    runtmp.activate(tool="test_docs_release")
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
