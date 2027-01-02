#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 ctkolb
"""Render a validated report IR to Markdown.

Usage:
    python tools/render_report.py <findings.json> <report_ir.json> [-o out.md] [--force]

The renderer is deterministic and authors no prose of its own: claim text comes
from the IR, caveat text from the registry, and provenance/contradiction text
from findings.json. By default it refuses to render an IR that fails validation.
"""
import argparse
import json
import re
import sys

from caveats import (CAVEAT_REGISTRY, NOTICE_RESULT_TYPES, STANDING_NOTICE, TEMPLATE_NOTICE, TIER_DEFINITIONS,
                     limitations_for)
from prompts import DETECTED_SECTION_ID, INDEX_SECTION_ID
import validate_report

# The line endings of CommonMark, and the blank lines before and after a text.
LINE_BREAK = re.compile(r"\r\n?|\n")
OUTER_BLANK_LINES = re.compile(r"\A(?:[ \t]*(?:\r\n?|\n))+|(?:(?:\r\n?|\n)[ \t]*)+\Z")


def _in_item(text, indent):
    """`text` as the text of a list item at `indent`: each later line is indented to the content of the item, so
    the marker and the sub-items stay with the claim (RD-51, RD-54). An item cannot begin with two blank lines,
    so the outer ones are not printed. A text without a line break is returned as it is."""
    lines = LINE_BREAK.split(OUTER_BLANK_LINES.sub("", text))
    if len(lines) > 1:
        first = lines[0].lstrip(" \t")
        # CommonMark reads one to four columns after a list marker as its separator and starts the content of the
        # item after them, past the indent of the later lines. With more, the first line is indented code: kept.
        if len((indent + "- " + lines[0][:len(lines[0]) - len(first)]).expandtabs(4)) <= len(indent) + 5:
            lines[0] = first
    return ("\n" + indent + "  ").join(lines)


def _tag(findings_by_id, cite):
    """One citation tag; after the two source_ids tags the ids follow (RD-52)."""
    tag = f"[{cite['finding_id']} · {cite['field_path']}]"
    group, _, name = cite["field_path"].partition(".")
    if group in ("direction", "explanation") and name == "source_ids":
        ids = findings_by_id.get(cite["finding_id"], {}).get(group, {}).get(name)
        if ids:
            tag += " = " + ", ".join(ids)
    return tag


def render(findings, report, layout=None):
    """The Markdown of one report. `layout` is None (the layout of the document: a reference list per section for a
    release-format document, RD-51, citation tags on each claim line for a legacy one, RD-56) or "inline" (tags on
    each claim line); no command has an option for it."""
    if layout not in (None, "inline"):
        raise ValueError(f"unknown layout {layout!r}")
    p = findings["provenance"]
    contra_by_id = {c["contradiction_id"]: c for c in findings["contradictions"]}
    findings_by_id = {f["finding_id"]: f for f in findings["findings"]}
    release_format = any("result_type" in f for f in findings["findings"])
    references = layout is None and release_format

    lines = ["# Genetic findings report", ""]
    template_made = report.get("generated_by") == "template"
    lines += [f"> {TEMPLATE_NOTICE if template_made else STANDING_NOTICE}", ""]

    lines += ["## Provenance", ""]
    lines.append(f"- Input hash: `{p['input_hash']}`")
    lines.append(f"- Array: {p['array_version']} (converter {p.get('converter_version') or 'n/a'})")
    lines.append(f"- Build: {p['genome_build']}, strand: {p['strand']}")
    if p.get("build_basis") == "file_statement":
        lines.append(f"- Input build: {p['input_build']} (stated in the file)")
    elif p.get("build_basis") == "not_stated":
        lines.append(f"- Input build: not stated in the file; assumed to match the panel ({p['genome_build']})")
    if p.get("inferred_sex"):
        lines.append(f"- Inferred sex: {p['inferred_sex']}")
    lines.append(f"- Manifest rows: {p['manifest_row_count']}")
    lines.append(f"- Pipeline: {p['pipeline_version']}, generated {p['generated_at']}")
    lines.append("- Annotation snapshots:")
    for s in p["annotation_snapshots"]:
        lines.append(f"  - {s['source']} {s['release']} ({s['license']}), retrieved {s['retrieved_at']}")
    lines.append("")

    for sec in report["sections"]:
        lines += [f"## {sec['title']}", ""]
        reference_rows = []
        for number, claim in enumerate(sec["claims"], 1):
            cites = " ".join(_tag(findings_by_id, c) if references else f"[{c['finding_id']} · {c['field_path']}]"
                             for c in claim["citations"])
            if references:
                indent = "  " if claim["claim_id"].startswith("cx_") else ""  # RD-54
                lines.append(f"{indent}- {_in_item(claim['text'], indent)} [ref {number}]")
                reference_rows.append(f"- [ref {number}] {cites}")
            else:
                lines.append(f"- {claim['text']} {cites}")
        if sec.get("contradiction_ids"):
            lines += ["", "**Contradictions reported (not reconciled):**"]
            for cid in sec["contradiction_ids"]:
                c = contra_by_id.get(cid)
                if c:
                    lines.append(f"> {c['description']} _({cid})_")
        lines += ["", "**Caveats**"]
        for cid in sec["caveat_ids"]:
            lines.append(f"- {CAVEAT_REGISTRY.get(cid, cid)}")

        cited = []
        # RD-48, RD-87: the list of detected results and the medicine index repeat no links; each result's own section
        # has them.
        for claim in (() if sec.get("section_id") in (DETECTED_SECTION_ID, INDEX_SECTION_ID) else sec["claims"]):
            for c in claim["citations"]:
                fid = c["finding_id"]
                if fid in findings_by_id and all(x["finding_id"] != fid for x in cited):
                    cited.append(findings_by_id[fid])
        link_rows = []
        for f in cited:
            links = " · ".join(f"[{r['source']}]({r['url']})" for r in f.get("references", []))
            if links:
                link_rows.append(f"- {f.get('rsid') or f.get('gene')}: {links}")
        if link_rows:
            lines += ["", "**Read more**"]
            lines += link_rows
        if reference_rows:
            lines += ["", "**References**"]
            lines += reference_rows
        lines.append("")

    omissions = report.get("omitted_findings", [])
    if omissions:
        lines += ["## Findings intentionally omitted", ""]
        for o in omissions:
            lines.append(f"- `{o['finding_id']}`: {o['reason']}")
        lines.append("")

    release_template = template_made and release_format
    if release_template:
        lines += ["## Evidence and sources", ""]
        lines += [f"- **{tier}**: {text}" for tier, text in TIER_DEFINITIONS.items()]
        lines += ["- Annotation sources and releases are listed under Provenance; each section's "
                  "Read more links, where present, point to the public records.", ""]
    # DP-23 (r251 F2): the Limitations block, prompt_notice last, closes every report that holds a new-type finding,
    # however it was written; without one it stays template-only, so such a report is byte-identical to before.
    if release_template or any(f.get("result_type") in NOTICE_RESULT_TYPES for f in findings["findings"]):
        lines += ["## Limitations", ""]
        lines += [f"- {item}" for item in limitations_for(findings)]  # DP-23: prompt_notice only with a new type
        lines.append("")

    return "\n".join(lines) + "\n"


def main():
    ap = argparse.ArgumentParser(description="Render a validated report IR to Markdown.")
    ap.add_argument("findings")
    ap.add_argument("report_ir")
    ap.add_argument("-o", "--out", help="output path (default: stdout)")
    ap.add_argument("--force", action="store_true", help="render even if validation fails")
    args = ap.parse_args()

    code = validate_report.main(["validate_report", args.findings, args.report_ir])
    if code != 0 and not args.force:
        print("Refusing to render: report IR failed validation.", file=sys.stderr)
        return 1

    with open(args.findings) as fh:
        findings = json.load(fh)
    with open(args.report_ir) as fh:
        report = json.load(fh)
    out = render(findings, report)

    if args.out:
        with open(args.out, "w") as fh:
            fh.write(out)
        print(f"wrote {args.out}")
    else:
        sys.stdout.write(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
