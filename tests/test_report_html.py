# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 SNP Insights contributors
"""Offline checks for the local HTML report (RD-57 through RD-69)."""
import ast
import base64
import contextlib
import copy
from datetime import datetime
import hashlib
import html
from html.parser import HTMLParser
import inspect
import io
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from unittest.mock import patch
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
for sub in ("", "tools", "stage2", "stage3", "scripts"):
    sys.path.insert(0, str(ROOT / sub))

from snp_insights import cli
import annotate
import render_report
import run as stage3_run
import runtmp

try:
    import render_html as h
except ModuleNotFoundError as exc:
    if exc.name != "render_html":
        raise
    h = None

RELEASE = ("raw.release.synthetic.txt", "targets.release-panel.json")
NAMED = ("raw.v050.release-named.synthetic.txt", RELEASE[1])
LEGACY = ("raw.sample.txt", "panel.sample.json")
STYLE = (
    "body{margin:0 auto;padding:1rem;max-width:46rem;font-family:system-ui,sans-serif;line-height:1.5;color:#1a1a1a;background:#ffffff}"
    "h1{font-size:1.6rem}"
    "h2{font-size:1.25rem;margin-top:2rem;padding-top:.5rem;border-top:1px solid}"
    "blockquote{margin:1rem 0;padding:0 1rem;border-left:4px solid}"
    "ul{padding-left:1.25rem}"
    "li{margin:.25rem 0}"
    ".label{margin-bottom:.25rem}"
    ".sub{font-size:.95rem}"
    "code{overflow-wrap:anywhere}"
    "a{overflow-wrap:anywhere}"
)
ELEMENTS = set("html head title body main h1 h2 h3 strong code blockquote style meta section li p ul ol span a".split())
SUMMARY = "This report reads array version not shown against build GRCh37."
SPECIAL = """&<>"'"""
HOSTILE = """"><script>g()</script>"""
CONDITION = "<b onclick=x>cond</b> & 'c'"


def documents(pair=RELEASE):
    raw, panel = pair
    doc = annotate.build_findings(str(ROOT / "fixtures" / raw), json.loads((ROOT / "data" / panel).read_text()),
                                  annotate.load_aliases(str(ROOT / "data/condition_aliases.json")))
    return doc, stage3_run.template_ir(doc, "0" * 64)


def small():
    doc, ir = documents()
    f = doc["findings"][0]
    doc["findings"] = [f]
    doc["contradictions"] = [{"contradiction_id": "c_test", "description": "Two records differ."}]
    sec = next(s for s in ir["sections"] if s["section_id"] == "s_summary")
    ir["sections"] = [sec]
    sec["claims"] = [next(c for c in sec["claims"] if c["claim_id"] == "cl_summary_input"),
                     {"claim_id": "cl_test", "text": "no copy", "citations": []},
                     {"claim_id": "cx_test", "text": "Explanation.", "citations": []}]
    sec["claims"][0]["citations"] = [{"finding_id": f["finding_id"], "field_path": "state"}]
    sec["caveat_ids"] = ["example"]
    sec["contradiction_ids"] = ["c_test"]
    ir["omitted_findings"] = [{"finding_id": "f_test", "reason": "Example omission."}]
    return doc, ir


class Reader(HTMLParser):
    """Collect blocks in start order, keeping a nested list out of its parent text."""

    def __init__(self, page):
        super().__init__()
        self.tags, self.rows, self.stack = [], [], []
        self.canonical = True
        self.feed(page)
        self.close()

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        self.tags.append((tag, a))
        self.canonical &= self.get_starttag_text() == "<" + tag + "".join(
            f' {k}="{html.escape(v or "")}"' for k, v in attrs) + ">"
        if tag in ("h1", "h2", "li", "blockquote", "p"):
            self.rows.append([tag, a.get("class"), ""])
            self.stack.append(self.rows[-1])

    def handle_endtag(self, tag):
        if self.stack and self.stack[-1][0] == tag:
            self.stack.pop()

    def handle_data(self, data):
        if self.stack:
            self.stack[-1][2] += data


def head(style):
    digest = base64.b64encode(hashlib.sha256(style.encode()).digest()).decode()
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src &#x27;none&#x27;; style-src &#x27;sha256-{digest}&#x27;; base-uri &#x27;none&#x27;; form-action &#x27;none&#x27;">
<meta name="referrer" content="no-referrer">
<meta http-equiv="x-dns-prefetch-control" content="off">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Genetic findings report</title>
<style>{style}</style>
</head>
<body>
<main>
"""


def unit(check):
    doc, ir = small()
    md = render_report.render(doc, ir)
    blocks = h.blocks(doc, ir) if h else []
    page = h.write(blocks) if h else ""
    check("exact_head", page.startswith(head(STYLE)))
    check("escape_literal", (h.escape(SPECIAL) if h else None) == "&amp;&lt;&gt;&quot;&#x27;")
    check("style_is_the_approved_text", getattr(h, "STYLE", None) == STYLE == h.escape(STYLE))
    if h is None:
        return
    reader = Reader(page)

    def codes(text, markdown=md):
        return h.check(text, doc, ir, markdown)

    check("sound_page_has_no_code", codes(page) == [])
    check("hash_of_page_style", page.startswith(head(page.split("<style>")[1].split("</style>")[0])))
    headings = [t for t, _ in reader.tags if re.fullmatch("h[1-6]", t)]
    check("structure", reader.tags[:3] == [("html", {"lang": "en"}), ("head", {}), ("meta", {"charset": "utf-8"})]
          and "<title>Genetic findings report</title>" in page and headings[0] == "h1"
          and set(headings[1:]) == {"h2"} and page.encode().decode("utf-8-sig") == page
          and STYLE.count("color:") == STYLE.count("background:") == 1)
    check("page_has_nothing_that_loads", all(t in ELEMENTS and "src" not in a for t, a in reader.tags)
          and "http" not in page.split("<style>")[1].split("</style>")[0])
    check("attributes_are_quoted", reader.canonical)
    check("element_and_class_lists", set(h.ELEMENTS) == ELEMENTS and set(h.CLASSES) ==
          set("provenance snapshots report-section claims claim sub label plain".split()))
    fixed = [h.TITLE, h.NOT_SHOWN, *h.CLASSES, h.STYLE] + [
        b["md"] for b in blocks if b["kind"] in ("label", "heading", "title")]
    check("fixed_page_text_names_no_population_group", not re.search(
        r"\b(afr|amr|asj|eas|fin|nfe|sas|oth|African|Latino|Ashkenazi|Jewish|East Asian|Finnish|European|South Asian)\b",
        " ".join(fixed), re.I))
    tree = ast.parse((ROOT / "tools/render_html.py").read_text())
    imports = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    imports.update(n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom))
    check("module_imports_standard_library_only", imports <= sys.stdlib_module_names | {
        "caveats", "prompt", "prompts", "render_report"} and "importlib" not in imports and
        not any(getattr(n, "id", "") in ("__import__", "importlib") for n in ast.walk(tree)))
    for rule, extra in {
        "script": "<script></script>", "img": "<img></img>", "onclick": '<p onclick="x"></p>',
        "style": '<p style="x"></p>', "comment": "<!--x-->", "instruction": "<?x?>",
        "duplicate": '<p class="label" class="label"></p>', "duplicate-id": '<section id="sec-1"></section>',
        "unclosed": "<li>", "class": '<p class="other"></p>', "href": '<section href="#sec-1"></section>',
        "meta": '<meta charset="utf-8">', "declaration": "<!DOCTYPE html>", "self-close": "<p/>",
        "marked": "<![CDATA[x]]>", **{t: f"<{t}></{t}>" for t in ("form", "iframe", "object", "embed", "link", "base")}
    }.items():
        check(f"self_check_refuses[{rule}]", "RD-59" in codes(page.replace("</main>", extra + "</main>")))
    # Equal numbers of opening and closing tags can still leave a list item unclosed.
    check("self_check_refuses[mismatched-close]", "RD-59" in codes(page.replace("</li>", "</p>", 1)))
    for bad in ('<p class=label>', "<p class='label'>", "<p>&copy;</p>", "<p>&#65;</p>", "<p>&amp</p>",
                "<p>'</p>", "<p>\x1b</p>", "<p>></p>"):
        check(f"self_check_refuses[escape-{ascii(bad)}]", "RD-63" in codes(page + bad))
    for part in ("Content-Security-Policy", "referrer", "x-dns-prefetch-control", "unsafe-inline"):
        changed = (page.replace("style-src", "style-src &#x27;unsafe-inline&#x27;") if part == "unsafe-inline"
                   else "".join(line for line in page.splitlines(True) if part not in line))
        check(f"self_check_refuses_a_changed_head[{part}]", "RD-61" in codes(changed))
    for change in (page + "<style></style>", page.replace(STYLE, STYLE + " ")):
        check("self_check_refuses[style-element]", "RD-60" in codes(change))
    for load in ("url(", "@import", "@font-face"):
        with patch.object(h, "STYLE", STYLE + load):
            check(f"self_check_refuses[load-{load}]", "RD-60" in codes(h.write(blocks)))
    styles = ['.plain{display:none}', 'blockquote{visibility:hidden}', 'h2::after{content:"Ask your doctor."}',
              'h2:after{content:x}', 'li{font-size:0}', 'li{font-size:.1rem}', 'p{margin:0 0 0 -9999rem}',
              'ul{color:#ffffff}', 'body{line-height:0}', 'body{max-width:0}', 'li{opacity:0}', 'li{height:0}',
              '*{margin:0}', 'li:not(.x){margin:0}', '@media print{li{margin:0}}', '/*x*/', 'li{margin:0;}',
              'li{position:absolute}', 'main{text-indent:-999rem}', '.hidden{margin:0}', 'body{color:#1a1a1a}']
    for i, css in enumerate([STYLE + x for x in styles] + [
            STYLE.replace("color:#1a1a1a;", "") + "ul{color:#1a1a1a}", STYLE.replace("#ffffff", "#000000"),
            STYLE.replace("background:#ffffff", "margin:0"), STYLE.replace("46rem", "19rem")]):
        with patch.object(h, "STYLE", css):
            check(f"self_check_refuses[style-{i}]", "RD-58" in codes(h.write(blocks)))

    for i, b in enumerate(blocks):
        changed = blocks[:i] + blocks[i + 1:]
        check(f"self_check_refuses_a_missing_block[{b['kind']}-{i}]", "RD-58" in codes(h.write(changed)))
    check("self_check_refuses_a_missing_block[marker]", "RD-58" in codes(page.replace("[ref 1]</a>", "</a>", 1)))
    for target in ("</main>", "</section>", "</ul>", "</body>", "</html>"):
        check(f"self_check_refuses_a_page_that_differs[{target}]", "RD-58" in codes(
            page.replace(target, "Extra." + target, 1)))
    for tag in ("h3", "p"):
        check(f"self_check_refuses_an_added_sentence[{tag}]", "RD-58" in codes(page + f"<{tag}>Extra.</{tag}>"))
    check("self_check_refuses_an_added_sentence[markdown]", "RD-58" in codes(page, md + "Extra."))
    check("self_check_refuses_a_changed_markdown", "RD-58" in codes(page, md.replace("no copy", "one copy")))
    for kind, value in (("claim", "one copy"), ("caveat", ""), ("reference", "[ref 1]"),
                        ("links", "Changed"), ("summary", SUMMARY.replace("not shown", "TESTARRAY-1"))):
        changed = copy.deepcopy(blocks)
        b = next(x for x in changed if x["kind"] == ("claim" if kind == "summary" else kind)
                 and (kind != "claim" or "no copy" in x["md"]))
        if kind in ("summary", "claim"):
            b["parts"][0] = ("t", value + " ")
        else:
            b["parts"] = [("t", value)]
        with patch.object(h, "blocks", return_value=changed):
            result = codes(h.write(changed))
            check(f"self_check_refuses_a_page_that_differs[{kind}]", "RD-58" in result)
            if kind == "summary":
                check("self_check_refuses_a_raw_header[summary]", "RD-66" in result)
    check("self_check_refuses_a_raw_header[array]", "RD-66" in codes(
        page.replace("Array: not shown", "Array: TESTARRAY-1")))
    check("self_check_refuses_a_foreign_href", "RD-62" in codes(page.replace("https:", "http:", 1)))
    check("self_check_refuses_a_missing_target", "RD-62" in codes(page.replace(' id="ref-1-1"', "")))
    check("self_check_refuses_a_wrong_id", "RD-62" in codes(page.replace('id="ref-1-1"', 'id="other"')))
    check("self_check_refuses_missing_rel", "RD-62" in codes(page.replace(' rel="noopener noreferrer"', "")))
    for case in ("markers", "urls", "dropped"):
        changed = copy.deepcopy(blocks)
        links = [x["parts"] for x in changed if x["kind"] == ("claim" if case == "markers" else "links")]
        if not links or (case == "markers" and len(links) < 2):
            check(f"self_check_refuses_wrong_links[{case}]", False)
            continue
        a = links[0]
        if case == "dropped":
            a[:] = [("t", part[1]) for part in a]
        else:
            b, j = (links[1], 1) if case == "markers" else (a, 3)
            anchors = a[1][0] == b[j][0] == "a"
            check(f"two_links_available[{case}]", anchors)
            if not anchors:
                continue
            a[1], b[j] = (*a[1][:2], b[j][2]), (*b[j][:2], a[1][2])
        with patch.object(h, "blocks", return_value=changed):
            check(f"self_check_refuses_wrong_links[{case}]", "RD-62" in codes(h.write(changed)))
    d, r = documents(NAMED)
    for char in "*-(_":
        if char == "_":
            # The named fixture has star alleles but no underscore in its claim texts.
            d["provenance"]["array_version"] = "TEST_ARRAY-1"
            r = stage3_run.template_ir(d, "0" * 64)
        changed = h.blocks(d, r)
        check(f"lost_character_present[{char}]", any(char in b["md"] for b in changed
              if b["kind"] in ("claim", "subclaim")))
        for b in changed:
            if b["kind"] in ("claim", "subclaim"):
                b["md"] = b["md"].replace(char, "")
                b["parts"] = [(p[0], p[1].replace(char, ""), *p[2:]) for p in b["parts"]]
        with patch.object(h, "blocks", return_value=changed):
            check(f"self_check_refuses_a_lost_character[{char}]", "RD-58" in h.check(
                h.write(changed), d, r, render_report.render(d, r)))
    links_and_headers(check)


def links_and_headers(check):
    # pin move v0.7.0 S3: six links for each of the three merged carriers (was 157)
    for pair, count in ((RELEASE, 175), (LEGACY, 62)):
        d, r = documents(pair)
        blocks = h.blocks(d, r)
        page = h.write(blocks)
        check(f"sound_page[{count}]", h.check(page, d, r, render_report.render(d, r)) == [])
        check(f"shown_text_reads_no_parts[{count}]", all(
            h.shown_text(b, d) is not None and h.shown_text(b, d) == h.shown_text(dict(b, parts=[]), d)
            for b in blocks))
        check(f"shape[{count}]", all(set(b) == {"kind", "md", "parts"} |
              {"section": {"section"}, "reference": {"ident"}, "links": {"finding_id"}}.get(b["kind"], set())
              and all(isinstance(part, tuple) for part in b["parts"]) for b in blocks))
        tags = Reader(page).tags
        ids = {a["id"] for _, a in tags if "id" in a}
        links = [a for t, a in tags if t == "a"]
        external = [a for a in links if not a["href"].startswith("#")]
        check(f"external_links_carry_rel[{count}]", all(a.get("rel") == "noopener noreferrer" for a in external))
        check(f"marker_targets_exist[{count}]", all(a["href"][1:] in ids for a in links if a not in external))
        refs = [(f, ref["url"]) for f in d["findings"] for ref in f["references"]]
        check(f"shipped_links_all_fit[{count}]", len(refs) == count and all(h.public_link(f, u) == u for f, u in refs)
              and {u for _, u in refs} == {a["href"] for a in external})
    doc, ir = small()
    f = doc["findings"][0]
    u = f["references"][0]["url"]
    g = f["references"][3]["url"]
    for i, bad in enumerate((u.replace("www.", "other."), u.replace("https:", "http:"), u.replace(".gov/", ".gov:443/"),
                             u.replace("www.", "user@www."), u + "#x", u + "/other", u + "?x",
                             u.split("/snp")[0] + "/" + "Users" + "/example/file", g.replace("/6-", "/7-"),
                             u.replace(f["rsid"], "rs6025"))):
        f["references"] = [{"source": "Public record", "url": bad}]
        page = h.write(h.blocks(doc, ir))
        check(f"link_rule[{i}]", h.public_link(f, bad) is None and ": Public record</li>" in page and bad not in page
              and h.check(page, doc, ir, render_report.render(doc, ir)) == [])
    for version in ("37", "GRCh37", "e", "report", "not shown"):
        for build in ("GRCh37", ""):
            doc["provenance"].update(array_version=version, genome_build=build)
            sentence = next(c["text"] for c in stage3_run._summary_section(doc)["claims"]
                            if c["claim_id"] == "cl_summary_input")
            prefix, middle, end = h.SUMMARY_INPUT
            check(f"summary_sentence_has_the_form_of_the_constant[{version}-{build}]",
                  sentence == prefix + version + (middle + build if build else "") + end)
            other = sentence + " A second sentence."
            check(f"only_the_header_value_is_replaced[{version}-{build}]",
                  h.summary_text(sentence, doc) == (SUMMARY if build else "This report reads array version not shown.")
                  and h.summary_text(other, doc) == other)
    for c in "\0\t\r\x1b\x7f\x85\u061c\u200e\u202e\u2066\ud800\n":
        d, r = small()
        d["provenance"]["array_version"] = "V2" + c
        s = r["sections"][0]
        s["claims"][1]["text"] = "Test" + c + "value"
        s["title"] = "Test" + c + "value"
        page = h.write(h.blocks(d, r))
        check(f"control_and_bidi_characters_become_the_placeholder[{ord(c)}]",
              page.count("Test" + (c if c == "\n" else "\ufffd") + "value") == 2
              and "<li>Array: not shown (converter not shown)</li>" in page
              and h.check(page, d, r, render_report.render(d, r)) == [])
    d, r = small()
    hostile = HOSTILE + CONDITION
    f = d["findings"][0]
    f.update(gene=HOSTILE, condition=CONDITION, rsid=None, references=[{"source": hostile, "url": hostile}])
    d["provenance"]["annotation_snapshots"][0].update(source=hostile, license=hostile)
    d["provenance"]["pipeline_version"] = hostile
    d["contradictions"][0]["description"] = hostile
    r["sections"][0]["claims"][1]["text"] = hostile
    r["sections"][0]["caveat_ids"] = [hostile]
    r["omitted_findings"][0]["reason"] = hostile
    page = h.write(h.blocks(d, r))
    check("hostile_panel_text_is_not_markup[direct]", page.count(html.escape(hostile)) == 8
          and not any(t not in ELEMENTS or "onclick" in a for t, a in Reader(page).tags)
          and h.check(page, d, r, render_report.render(d, r)) == [])
    check("escape_href", 'href="' + html.escape(SPECIAL) + '"' in h.write(
        [{"kind": "links", "md": "", "parts": [("a", "value", SPECIAL)], "finding_id": "test"}]))


def snapshot(folder):
    """Names, link destinations, modes and bytes without following links."""
    return {p.name: ("link", os.readlink(p)) if p.is_symlink() else
            (p.stat().st_mode, snapshot(p) if p.is_dir() else p.read_bytes()) for p in folder.iterdir()}


def publication(check):
    publish = getattr(h, "publish", None)
    for mask in (0, 0o777):
        for force in (False, True):
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "report.html"
                if force:
                    path.write_bytes(b"old")
                    path.chmod(0o644)
                previous = os.umask(mask)
                try:
                    if publish:
                        publish(path, b"finished", force)
                finally:
                    os.umask(previous)
                ok = (path.is_file() and path.stat().st_mode & 0o777 == 0o600
                      and path.read_bytes() == b"finished" and list(path.parent.iterdir()) == [path])
                check(f"mode_0600_under_umask_{format(mask, '04o') if mask else '000'}[{force}]", ok)
                if force and not mask:
                    check("force_over_0644_gives_0600", ok)
    if not publish:
        return
    for kind in ("file", "directory", "symlink", "dangling"):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            path = folder / "report.html"
            if kind == "file":
                path.write_bytes(b"old")
            elif kind == "directory":
                path.mkdir()
            else:
                target = folder / "target"
                if kind == "symlink":
                    target.write_bytes(b"untouched")
                path.symlink_to(target)
            before = snapshot(folder)
            try:
                publish(path, b"new", False)
            except OSError as error:
                refused = isinstance(error, FileExistsError)
            else:
                refused = False
            check(f"publish_without_force_fails_on_an_existing_name[{kind}]", refused and before == snapshot(folder))
    real_write = os.write
    for force in (False, True):
        for failure in (OSError, KeyboardInterrupt, SystemExit, None):
            with tempfile.TemporaryDirectory() as tmp:
                folder = Path(tmp)
                path = folder / "report.html"
                if force:
                    path.write_bytes(b"keep")
                before = snapshot(folder)
                descriptors = []

                def short(fd, data):
                    if descriptors and failure:
                        raise failure()
                    descriptors.append(fd)
                    return real_write(fd, data[:1])

                with patch.object(os, "write", short):
                    try:
                        publish(path, b"abc", force)
                    except (OSError, KeyboardInterrupt, SystemExit) as exc:
                        caught = type(exc)
                    else:
                        caught = None
                try:
                    os.fstat(descriptors[0])
                except OSError:
                    closed = True
                else:
                    closed = False
                check(f"failed_write_leaves_nothing[{force}-{failure}]", closed and caught is failure and
                      (snapshot(folder) == before if failure else path.read_bytes() == b"abc"))



HTML = "report.html"
OLD = {"report.md", "report.run.json", "report.ir.json"}
REPORTS = OLD | {HTML}
ALL = REPORTS | {"findings.json"}


def invoke(args, reply=None, command=cli.main, **kwargs):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), patch.object(
            stage3_run.llm, "chat", side_effect=reply or RuntimeError("offline")) as chat:
        try:
            rc = command(list(map(str, args)), **kwargs)
        except SystemExit as exc:
            rc = exc.code
    return rc, out.getvalue(), err.getvalue(), chat.call_count


def arguments(folder, pair=RELEASE, flags=("--template-only",)):
    return ["run", ROOT / "fixtures" / pair[0], ROOT / "data" / pair[1], "--out-dir", folder, *flags]


def load(folder, name):
    return json.loads((folder / name).read_text())


def canned(folder, mode, suffix=""):
    def reply(**kwargs):
        doc = load(folder, "findings.json")
        digest = stage3_run.sha256_file(str(folder / "findings.json"))
        if mode == "skeleton":
            _, fallback = stage3_run.build_skeleton(doc, digest)
            return json.dumps({next(iter(fallback)): "The array reported this marker." + suffix})
        report = stage3_run.template_ir(doc, digest)
        del report["generated_by"]
        report["sections"] = [s for s in report["sections"] if s["section_id"] != "s_detected_first"]
        for section in report["sections"]:
            section["claims"] = [c for c in section["claims"] if not c["claim_id"].startswith("cx_")]
            section["caveat_ids"] = [c for c in section["caveat_ids"] if c != "frequency_scope"]
        next(c for s in report["sections"] if s["section_id"] != "s_summary" for c in s["claims"])["text"] += suffix
        return json.dumps(report)
    return reply


def markdown_rows(markdown, doc):
    """Read the Markdown lines of the fixture reports independently of the page model."""
    rows = []
    p = doc["provenance"]
    for line in markdown.splitlines():
        if not line:
            continue
        if line.startswith("# "):
            tag, text = "h1", line[2:]
        elif line.startswith("## "):
            tag, text = "h2", line[3:]
        elif line.startswith("> "):
            tag, text = "blockquote", re.sub(r" _\((.*)\)_$", r" (\1)", line[2:])
        elif line.startswith("**"):
            tag, text = "p", line[2:-2]
        elif line.lstrip().startswith("- "):
            tag, text = "li", line.lstrip()[2:]
            if text.startswith("Array: "):
                def label(v):
                    return v if re.fullmatch(r"V[0-9]{1,3}(?:\.[0-9]{1,3}){0,3}", v) else "not shown"
                conv = label(p["converter_version"]) if p.get("converter_version") else "n/a"
                text = f"Array: {label(p['array_version'])} (converter {conv})"
            elif text.startswith("This report reads array version "):
                text = text.replace("version " + p["array_version"] + " ", "version not shown ", 1)
            elif text.startswith("Input hash: ") or text.startswith(chr(96)):
                text = text.replace(chr(96), "")
            elif text.startswith("**"):
                text = text.replace("**", "")
            elif "](https://" in text:
                text = re.sub(r"\[([^]]+)\]\(https://[^ ]+\)", r"\1", text)
        else:
            rows[-1][1] += " " + line.strip()
            continue
        rows.append([tag, text])
    return [(t, " ".join(v.split())) for t, v in rows]


def routes(check):
    for pair in (RELEASE, LEGACY, NAMED):
        modes = ["template"] if pair == NAMED else ["template", "skeleton", "full", "skeleton-fallback", "full-fallback"]
        if pair == RELEASE:
            modes += ["nothing"]
        for route in modes:
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                folder, other = root / "run", root / "narrate"
                other.mkdir()
                mode = "full" if route == "nothing" else route.split("-")[0]
                flags = ["--template-only"] if route == "template" else ["--mode", mode]
                reply = canned(folder, mode) if route in ("skeleton", "full") else None
                inputs = pair
                if route == "nothing":
                    panel = json.loads((ROOT / "data" / pair[1]).read_text())
                    panel["variants"] = [v for v in panel["variants"] if v.get("result_type") == "discussion_prompt"]
                    panel.pop("pgx_genes", None)
                    path = root / "only.json"
                    path.write_text(json.dumps(panel))
                    inputs = (pair[0], path)
                rc, out, _, calls = invoke(arguments(folder, inputs, flags), reply)
                label = f"[{pair[0]}-{route}]"
                good = rc == 0 and set(snapshot(folder)) == ALL
                check("file_list_per_command_and_mode" + label, good)
                if not good:
                    continue
                check("wrote_page" + label, out.splitlines()[-2] == f"wrote {folder / HTML}")
                audit = load(folder, "report.run.json")
                check("route" + label, audit["used_fallback"] == (reply is None)
                      and calls == int(route not in ("nothing", "template"))
                      and (route != "skeleton" or audit["prose_claims"] == 1))
                result = invoke(["narrate", folder / "findings.json", *flags, "-o", other / "report.md"], reply)
                check("narrate" + label, result[0] == 0 and set(snapshot(other)) == OLD and result[3] == calls
                      and all((folder / n).read_bytes() == (other / n).read_bytes() for n in ("report.md", "report.ir.json")))
                page = (folder / HTML).read_bytes().decode("utf-8")
                doc = load(folder, "findings.json")
                ir = load(folder, "report.ir.json")
                md = (folder / "report.md").read_text()
                parsed = Reader(page)
                check("page_and_markdown_hold_the_same_sequence" + label,
                      [(tag, " ".join(v.split())) for tag, _, v in parsed.rows] == markdown_rows(md, doc))
                check("same_claims_literal" + label, literal(parsed, ir, doc))
                check("all_modes_private" + label, all(p.stat().st_mode & 0o777 == 0o600 for p in folder.iterdir()))


def literal(parsed, ir, doc):
    claims = [c for s in ir["sections"] for c in s["claims"]]
    expected = [SUMMARY if c["claim_id"] == "cl_summary_input" and doc["provenance"]["array_version"] != "V2.0"
                else c["text"] for c in claims]
    actual = [re.sub(r"(?: \[(?:ref [0-9]+|[^]]+ \u00b7 [^]]+)\])+$", "", v.rstrip("\n"))
              for _, cls, v in parsed.rows if cls in ("claim", "claim sub")]
    return expected == actual


def hostile(check):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        raw = (ROOT / "fixtures" / RELEASE[0]).read_text()
        script = """<script>alert(1)</script> "x" 'y' &amp;"""
        image = "<img src=https://example.invalid/x.png onerror=alert(2)>\u202e"
        private = "/" + "Users" + "/example/person"
        for i, (array, conv, wanted, converted) in enumerate([
                ("V2.0", "V1.0", "V2.0", "V1.0"), ("TESTARRAY-1", None, "not shown", "n/a"),
                (private, private, "not shown", "not shown"), (script, image, "not shown", "not shown"),
                (None, "n/a", "not shown", "not shown"),
                *((v, "TEST", "not shown", "not shown") for v in ("37", "GRCh37", "e", "report", "not shown"))]):
            path = root / "copy.txt"
            path.write_text("".join(line.replace("TESTARRAY-1", array or "").replace("TESTCONVERTER-1", conv or "")
                                    for line in raw.splitlines(True) if (array or "array version:" not in line)
                                    and (conv or "converter version:" not in line)))
            folder = root / str(i)
            rc = invoke(arguments(folder, (path, RELEASE[1])))[0]
            if rc or not (folder / HTML).exists():
                check(f"header_values_are_shown_only_as_labels[{i}]", False)
                continue
            page = (folder / HTML).read_text()
            md = (folder / "report.md").read_text()
            doc, ir = load(folder, "findings.json"), load(folder, "report.ir.json")
            reader = Reader(page)
            check(f"header_values_are_shown_only_as_labels[{i}]", literal(reader, ir, doc) and
                  f"<li>Array: {wanted} (converter {converted})</li>" in page and private not in page
                  and md == render_report.render(doc, ir))
            if array == script:
                check("hostile_header_text_is_not_markup", all(t in ELEMENTS for t, _ in reader.tags)
                      and all(x not in page for x in ("<script", "<img", "onerror", "example.invalid", "\u202e"))
                      and SUMMARY in page and script in md and image in md)
        panel = json.loads((ROOT / "data" / LEGACY[1]).read_text())
        for variant in panel["variants"]:
            variant.update(gene=HOSTILE, condition=CONDITION)
        path = root / "panel.json"
        path.write_text(json.dumps(panel))
        folder = root / "panel"
        rc = invoke(arguments(folder, (LEGACY[0], path)))[0]
        page = (folder / HTML).read_text() if (folder / HTML).exists() else ""
        check("hostile_panel_text_is_not_markup", rc == 0 and page.count("&lt;script&gt;") > 0
              and html.escape(CONDITION) in page and all(t in ELEMENTS and "onclick" not in a for t, a in Reader(page).tags)
              and "MedlinePlus Genetics" in page and "medlineplus.gov" not in page
              and "books/?term=" + quote(CONDITION) in page)
        pages = []
        for marker in ("invented-one", "invented-two"):
            directory = root / marker
            directory.mkdir()
            path = directory / (marker + ".txt")
            path.write_text(raw)
            folder = directory / "out"
            rc = invoke(arguments(folder, (path, RELEASE[1])))[0]
            page = (folder / HTML).read_text() if (folder / HTML).exists() else ""
            stamp = load(folder, "findings.json")["provenance"]["generated_at"]
            check(f"page_names_no_path_user_or_host[{marker}]", rc == 0 and marker not in page
                  and str(root) not in page and "generated " + stamp in page
                  and "generated " + stamp in (folder / "report.md").read_text())
            pages.append(page.replace("generated " + stamp, "generated fixed"))
        check("two_runs_equal_bytes", bool(pages[0]) and pages[0] == pages[1])


def refusal_checks(check):
    for name in sorted(ALL):
        for case in ("existing", "linked", "linked-force"):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                folder = root / "out"
                folder.mkdir()
                if case == "existing":
                    (folder / name).write_bytes(b"old")
                else:
                    (root / "target").write_bytes(b"keep")
                    (folder / name).symlink_to(root / "target")
                before = snapshot(root)
                args = arguments(folder) + (["--force"] if case.endswith("force") else [])
                with patch.object(annotate, "main", wraps=annotate.main) as called:
                    rc, _, err, _ = invoke(args)
                title = ("existing_page_stops_the_run" if case == "existing" else "linked_page_is_refused")
                check(f"{title if name == HTML else 'other_four_keep_mode_and_overwrite_rule'}[{name}-{case}]",
                      rc == 1 and name in err and not called.called and before == snapshot(root))

    real_annotate = annotate.main
    for case, force in (("late_file", False), ("late_link", False), ("late_link", True), ("directory", True)):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "target"
            target.write_bytes(b"keep")
            folder = root / "out"
            folder.mkdir()
            path = folder / HTML
            if case == "directory":
                for n in OLD:
                    (folder / n).write_bytes(b"old")
                path.mkdir()
                (path / "child").write_bytes(b"keep")

            before = {}

            def late(argv):
                rc = real_annotate(argv)
                if case == "late_file":
                    path.write_bytes(b"late")
                if case == "late_link":
                    path.symlink_to(target)
                before.update(snapshot(root))
                return rc

            with patch.object(annotate, "main", late):
                rc, _, err, _ = invoke(arguments(folder) + (["--force"] if force else []))
            if force and case == "late_link":
                check("late_link_is_replaced", rc == 0 and not path.is_symlink() and path.is_file()
                      and target.read_bytes() == b"keep" and path.stat().st_mode & 0o777 == 0o600
                      and set(snapshot(folder)) == ALL)
            else:
                ok = (rc == 1 and before == snapshot(root) and re.fullmatch(
                    r"error: the HTML report could not be written \([A-Za-z]+Error\); no report file was written",
                    err.splitlines()[-1]))
                check(f"failed_publication_writes_nothing[{case}]", ok)
                if case != "directory":
                    check(case + "_stops_the_run", ok)
    if not hasattr(h, "publish"):
        return
    real_write, real_publish = h.write, h.publish
    for force in (False, True):
        for case in ("check", "publish", "blocks", "write", "exception", "encoding"):
            with tempfile.TemporaryDirectory() as tmp:
                folder = Path(tmp)
                if force:
                    for n in REPORTS:
                        (folder / n).write_bytes(n.encode())
                before = snapshot(folder)
                args = arguments(folder) + (["--force"] if force else [])
                reply = None
                with contextlib.ExitStack() as stack:
                    publish = stack.enter_context(patch.object(h, "publish", wraps=real_publish))
                    if case == "check":
                        stack.enter_context(patch.object(h, "write", lambda b: real_write(b) + "<script></script>"))
                        title, message = "check_runs_before_any_file", "the HTML report failed its self-check (RD-59)"
                    elif case == "publish":
                        publish.side_effect = PermissionError("private")
                        title = "failed_publication_writes_nothing"
                        message = "the HTML report could not be written (PermissionError)"
                    elif case == "encoding":
                        args.remove("--template-only")
                        reply = canned(folder, "skeleton", "\ud800")
                        title = "unstorable_report_text_stops_before_publication"
                        message = "the report text cannot be written in the encoding of this system (UnicodeEncodeError)"
                    else:
                        stack.enter_context(patch.object(h, "check" if case == "exception" else case,
                                                         side_effect=ValueError("private")))
                        title, message = "exception_in_the_page_code_is_one_code", "the HTML report failed its self-check (RD-67)"
                    try:
                        rc, _, err, _ = invoke(args, reply)
                    except UnicodeError:
                        rc, err = -1, ""
                after = snapshot(folder)
                expected = ["reminder: findings.json is private health data; it stays local on this machine "
                            "and is only sent to an online model if you opt in."]
                if "jsonschema" in sys.modules:
                    expected.append("findings.json validates against schema")
                expected.append(f"error: {message}; no report file was written")
                check(f"{title}[{case}-{force}]", rc == 1 and err.splitlines() == expected and
                      publish.called == (case == "publish") and after.pop("findings.json", None) and after == before)

    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        seen = []

        def watch(*args, **kwargs):
            seen.append(set(snapshot(folder)))
            return real_publish(*args, **kwargs)

        with patch.object(h, "publish", watch):
            rc = invoke(arguments(folder))[0]
        check("page_is_published_first", rc == 0 and seen == [{"findings.json"}])
        out = folder / "new"
        out.mkdir()
        mask = os.umask(0)
        try:
            result = (None,)
            if "html" in inspect.signature(stage3_run.main).parameters:
                result = invoke([folder / "findings.json", "--template-only", "-o", out / "report.md"],
                                command=stage3_run.main, html={"path": str(out / HTML), "force": False})
        finally:
            os.umask(mask)
        check("mode_0600_under_umask_000[main]", result[0] == 0 and set(snapshot(out)) == REPORTS
              and all((out / n).stat().st_mode & 0o777 == (0o600 if n == HTML else 0o666) for n in REPORTS))


def options(check):
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        for cmd in ("run", "narrate"):
            # argparse uses the calling program name, which here includes "html".
            program = sys.argv[0]
            try:
                sys.argv[0] = "snp-insights"
                rc, out, err, _ = invoke([cmd, "--help"])
            finally:
                sys.argv[0] = program
            check(f"no_option_names_the_page[{cmd}-help]", rc == 0 and "html" not in (out + err).lower())
            args = arguments(folder) if cmd == "run" else [cmd, folder / "findings.json", "-o", folder / "report.md"]
            result = invoke(args + ["--html", folder / HTML])
            check(f"no_option_names_the_page[{cmd}]", result[0] == 2 and set(snapshot(folder)) == {"findings.json"})
        for flag, code in ((["--print-payload"], 0), (["--endpoint", "openrouter"], 2)):
            rc, _, _, calls = invoke(arguments(folder, flags=flag + ["--force"]))
            check(f"early_return[{flag[0]}]", rc == code and not calls and set(snapshot(folder)) == {"findings.json"})


def guides(check):
    for name in ("README.md", "docs/owner-checkpoint.md", "docs/getting-started.md"):
        text = (ROOT / name).read_text()
        joined = " ".join(text.split())
        ok = (re.search(r"five (output )?files.{0,650}report\.html", joined, re.I)
              and not re.search(r"\bfour\s+(?:output\s+)?files\b", text, re.I))
        if name.endswith("checkpoint.md"):
            ok = ok and "`report.html` shows the input hash whenever `report.md` does" in joined
        if name.endswith("started.md"):
            ok = ok and all(phrase in joined for phrase in (
                "a click on one tells that site which public variant was opened", "`not shown`",
                "the HTML report failed its self-check", "the HTML report could not be written",
                "the report text cannot be written in the encoding of this system")) and any(
                    line.startswith("| 1 |") and "a `report.html` that fails its own check or cannot be written" in line
                    for line in text.splitlines())
        check(f"documents_state_five_files[{name}]", bool(ok))


class Clock(datetime):
    """One fixed time for the annotator's and the report's stamps."""

    @classmethod
    def now(cls, tz=None):
        return cls(2001, 2, 3, 4, 5, 6, tzinfo=tz)


# Bytes of a stored report (S5, V5-7). The one version or findings-hash slot of a file is verified and set aside
# (see normalized), so a version move leaves these pins standing; the input hash stays pinned.
# pin move v0.7.0 S3: the merge of the three approved carriers (comparison 2 of the release panel pins every
# difference in the outputs)
STORED_FINDINGS = "c80760341f5e67fdb61ab050034eded23c911193f4b24971303aebe56182a721"
STORED = {
    "template": {
        "findings.json": STORED_FINDINGS,
        "report.html": "a0ecfc68a5cbbed6465346267f2e3f9c42b93662037d78c41175f6f276e290a4",
        "report.ir.json": "b9e341370ef7b9b1b6e40943e6f6b3d4b30910533fe98c0bcaae4a732dac804b",
        "report.md": "f90f64cc5923801ae25a810f65cdbbb0b4125b5f861760dec2dc289a4b42ad38",
        "report.run.json": "5e0238b5dc7662ff11cdad31b0ecdf49305b69924dde1025c38f22b5a312ec61",
    },
    "skeleton": {
        "findings.json": STORED_FINDINGS,
        "report.html": "9401ce5a685c2067cfd215d9c99379718096566d0397a7462264bd1864b23f40",
        "report.ir.json": "660177036ced19555454e2f36ecdf5699ad8c07c8fa67fb868cbf92550698e19",
        "report.md": "196e498d6f6cab81e7a48fc4c936ffdfe33b626cb9076927a4de03cabd8566db",
        "report.run.json": "1f55617d276ea4bea21327b5b10cb20de5e62df1f92aba3f1ff5fda0bba6894b",
    },
    "full": {
        "findings.json": STORED_FINDINGS,
        "report.html": "5415090ee5f7114a1398db314bad3d6f78c633244d85394d99930ecdce16b82e",
        "report.ir.json": "98d9997259ded020633be928421d9785f2f6d28f66489d63d2d540ed1ad8e4b2",
        "report.md": "696d6cfd1244374bea9f1202c40edc32fa4cf7088816044bb0697f46ce6f2d7b",
        "report.run.json": "e6eca4a82c2ef78254110508ceba08e12913af386eecabf3ddbd743b18f2c4c3",
    },
}


def normalized(folder, name, findings):
    """The digest of a file whose one slot holds the current value, or None."""
    data = (folder / name).read_bytes()
    version = annotate.PIPELINE_VERSION.encode()
    digest = stage3_run.sha256_file(str(findings)).encode()
    before, value, after = {
        "findings.json": (b'"pipeline_version": "', version, b'"'),
        "report.md": (b"- Pipeline: ", version, b", generated "),
        "report.html": (b"Pipeline: ", version, b", generated "),
        "report.ir.json": (b'"findings_hash": "', digest, b'"'),
        "report.run.json": (b'"findings_hash": "', digest, b'"'),
    }[name]
    slot = before + value + after
    if data.count(slot) != 1 or data.count(digest) != int(value == digest):
        return None
    return hashlib.sha256(data.replace(slot, before + b"SLOT" + after)).hexdigest()


def stored_bytes(check):
    for route in ("template", "skeleton", "full"):
        with tempfile.TemporaryDirectory() as tmp, patch.object(annotate, "datetime", Clock), \
                patch.object(stage3_run, "datetime", Clock):
            folder, other = Path(tmp) / "run", Path(tmp) / "narrate"
            other.mkdir()
            flags = ["--template-only"] if route == "template" else ["--mode", route]
            reply = None if route == "template" else canned(folder, route)
            first = invoke(arguments(folder, flags=flags), reply)[0]
            second = invoke(["narrate", folder / "findings.json", *flags, "-o", other / "report.md"], reply)[0]
            for command, rc, out, names in (("run", first, folder, ALL), ("narrate", second, other, OLD)):
                good = rc == 0 and set(snapshot(out)) == names
                for name in sorted(names):
                    got = normalized(out, name, folder / "findings.json") if good else None
                    check(f"stored_bytes[{command}-{route}-{name}]",
                          got is not None and got == STORED[route][name])
            audit = load(folder, "report.run.json")
            check(f"stored_bytes_route[{route}]", audit["used_fallback"] == (route == "template")
                  and audit["prose_claims"] == int(route == "skeleton")
                  and load(folder, "report.ir.json").get("generated_by") ==
                  {"template": "template", "skeleton": "model", "full": None}[route])


REFUSAL = ("error: the report text cannot be written in the encoding of this system "
           "(UnicodeEncodeError); no report file was written")
MARK = " Noted."


def tried(args, reply=None):
    """invoke, watching the command's own opens and the page publication; a raised encoding error is a failure."""
    with patch.object(stage3_run, "open", create=True, wraps=open) as opened, \
            patch.object(h, "publish", wraps=h.publish) as published:
        try:
            rc, _, err, _ = invoke(args, reply)
        except UnicodeError:
            rc, err = -1, ""
    return rc, err, {Path(c.args[0]).name for c in opened.call_args_list}, published.called


def ascii_system(route):
    """For the codec route, a system whose text encoding cannot store the template report's middle dot."""
    if route != "codec":
        return contextlib.nullcontext()
    return patch.object(stage3_run.locale, "getpreferredencoding", return_value="ascii")


def earlier_files(folder, names):
    for name in names:
        (folder / name).write_bytes(name.encode())
        (folder / name).chmod(0o640)


def unstorable_narrate(check):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        source = root / "source"
        invoke(arguments(source))
        findings = source / "findings.json"
        kept = snapshot(source)
        for route in ("skeleton", "full", "codec"):
            flags = ["--template-only"] if route == "codec" else ["--mode", route]
            for custom in (False, True):
                stem = "custom" if custom else "report"
                names = {stem + suffix for suffix in (".md", ".ir.json", ".run.json")}
                for earlier in (False, True):
                    out = root / f"{route}-{custom}-{earlier}"
                    out.mkdir()
                    if earlier:
                        earlier_files(out, names | {HTML})
                    before = snapshot(out)
                    args = ["narrate", findings, *flags] + (["-o", out / (stem + ".md")] if custom else [])
                    reply = None if route == "codec" else canned(source, route, MARK + "\ud800")
                    with contextlib.chdir(out), ascii_system(route):
                        rc, err, opened, published = tried(args, reply)
                    label = f"[{route}-{custom}-{earlier}]"
                    check("unstorable_narrate_refuses" + label, rc == 1 and err == REFUSAL + "\n")
                    check("unstorable_narrate_opens_no_report" + label, not opened & names and not published)
                    check("unstorable_narrate_changes_nothing" + label,
                          snapshot(out) == before and snapshot(source) == kept)
            if route == "codec":
                continue
            # The same reply without the surrogate is accepted on this route and its text reaches the report.
            out = root / (route + "-storable")
            out.mkdir()
            rc, _, opened, _ = tried(["narrate", findings, *flags, "-o", out / "report.md"],
                                     canned(source, route, MARK))
            good = rc == 0 and set(snapshot(out)) == OLD
            check(f"storable_reply_is_accepted[narrate-{route}]", good and OLD <= opened
                  and not load(out, "report.run.json")["used_fallback"]
                  and load(out, "report.ir.json").get("generated_by") == (None if route == "full" else "model")
                  and MARK in (out / "report.md").read_text())


def unstorable_run(check):
    real = annotate.main
    reminder = ["reminder: findings.json is private health data; it stays local on this machine "
                "and is only sent to an online model if you opt in."]
    for route in ("skeleton", "full", "codec"):
        flags = ("--template-only",) if route == "codec" else ("--mode", route)
        for force in (False, True):
            with tempfile.TemporaryDirectory() as tmp:
                out = Path(tmp)
                if force:
                    earlier_files(out, ALL)
                before = snapshot(out)
                before.pop("findings.json", None)
                written = []

                def annotator(argv):
                    rc = real(argv)
                    written.append((out / "findings.json").read_bytes())
                    return rc

                reply = None if route == "codec" else canned(out, route, MARK + "\ud800")
                args = arguments(out, flags=flags) + (["--force"] if force else [])
                with patch.object(annotate, "main", annotator), ascii_system(route):
                    rc, err, opened, published = tried(args, reply)
                after = snapshot(out)
                findings = after.pop("findings.json", None)
                schema = ["findings.json validates against schema"] if "jsonschema" in sys.modules else []
                label = f"[{route}-{force}]"
                check("unstorable_run_refuses" + label, rc == 1 and err.splitlines() == reminder + schema + [REFUSAL])
                check("unstorable_run_opens_no_report" + label, not opened & OLD and not published)
                check("unstorable_run_changes_no_report" + label, after == before)
                check("unstorable_run_keeps_the_findings" + label, bool(findings) and written == [findings[1]])
        if route == "codec":
            continue
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            rc, _, opened, published = tried(arguments(out, flags=flags), canned(out, route, MARK))
            check(f"storable_reply_is_accepted[run-{route}]", rc == 0 and set(snapshot(out)) == ALL
                  and OLD <= opened and published and not load(out, "report.run.json")["used_fallback"]
                  and load(out, "report.ir.json").get("generated_by") == (None if route == "full" else "model")
                  and MARK in (out / "report.md").read_text())


def binding_checks(check):
    doc, ir = small()
    page = h.write(h.blocks(doc, ir))
    md = render_report.render(doc, ir)
    marker = '<a href="#ref-1-2">[ref 2]</a>'
    moved = page.replace(' id="ref-1-1"', '').replace('<li class="claim">', '<li id="ref-1-1" class="claim">', 1)
    merged = re.sub(r'(<a href="https:[^>]+>)([^<]+)</a>( \u00b7 )(<a [^>]+>)([^<]+)</a>',
                    r'\1\2\3\5</a>\4</a>', page, count=1)
    for name, changed in (
        ("marker_caption", page.replace("no copy " + marker, '<a href="#ref-1-2">no copy</a> [ref 2]')),
        ("reference_row", moved), ("source_caption", merged),
        ("reference_order", page.replace('id="ref-1-1"', 'id="temp"').replace('id="ref-1-2"', 'id="ref-1-1"')
         .replace('id="temp"', 'id="ref-1-2"')),
    ):
        check(name, changed != page and "RD-62" in h.check(changed, doc, ir, md))
    for name, changed in (
        ("heading_role", page.replace("<h2>Provenance</h2>", "<p>Provenance</p>")),
        ("second_head", page.replace("</main>", "<head>Extra sentence.</head></main>")),
        ("second_head_after_body", page.replace("</body>", "</body>\n<head>Extra sentence.</head>")),
        ("line_order", re.sub(r"(<li>Build: .*?</li>)\n(<li>.*?</li>)", r"\2\n\1", page, count=1)),
    ):
        check(name, changed != page and "RD-58" in h.check(changed, doc, ir, md))
    for boundary in ("</body>", "</html>"):
        for tag in ("html", "head", "body", "title", "style", "main", "strong", "section"):
            extra = f"<{tag}></{tag}>"
            changed = page.replace(boundary, boundary + extra)
            check(f"outside_body[{boundary},{tag}]", changed != page and "RD-58" in h.check(changed, doc, ir, md))
        for text in ("Extra sentence.", "&amp;"):
            changed = page.replace(boundary, boundary + text)
            check(f"outside_text[{boundary},{text}]", changed != page and "RD-58" in h.check(changed, doc, ir, md))
    for tag in ("html", "body", "title", "style"):
        changed = page.replace("</main>", f"<{tag}></{tag}></main>")
        check(f"nested_shell[{tag}]", changed != page and "RD-58" in h.check(changed, doc, ir, md))
    for boundary in ("<!DOCTYPE html>", '<html lang="en">', "<head>", "</head>"):
        changed = page.replace(boundary, boundary + "<strong>Extra sentence.</strong>")
        check(f"before_body[{boundary}]", changed != page and "RD-61" in h.check(changed, doc, ir, md))
    repeated = page.replace("no copy " + marker, "[ref 2] " + marker)
    ir["sections"][0]["claims"][1]["text"] = "[ref 2]"
    check("marker_position", "RD-62" in h.check(repeated.replace("[ref 2] " + marker, marker + " [ref 2]"),
                                               doc, ir, render_report.render(doc, ir)))
    partial = repeated.replace(marker, '<a href="#ref-1-2">[ref</a> 2]')
    check("partial_marker", "RD-62" in h.check(partial, doc, ir, render_report.render(doc, ir)))
    misplaced = repeated.replace(marker, "[ref 2]").replace("Explanation.", "12345678" + marker)
    ir["sections"][0]["claims"][2]["text"] = "12345678[ref 2]"
    check("marker_row", "RD-62" in h.check(misplaced, doc, ir, render_report.render(doc, ir)))
    ir["sections"][0]["claims"][2]["text"] = "Explanation."
    ir["sections"][0]["claims"][1]["text"] = "no copy"
    check("unattached_link", "RD-62" in h.check(page.replace("</main>", '<a href="#ref-1-2"></a></main>'),
                                                doc, ir, md))
    check("head_inside_row", "RD-58" in h.check(page.replace("no copy", "<head>no copy</head>"), doc, ir, md))
    check("li_attribute", "RD-59" in h.check(page.replace("<li>", '<li style="color:red">', 1), doc, ir, md))
    check("converter_format", "RD-66" in h.check(page.replace("converter not shown", "converter private"), doc, ir, md))
    for pair in (LEGACY, RELEASE):
        d, r = documents(pair)
        d["provenance"]["array_version"] = "not   shown"
        claim = r["sections"][0]["claims"][0]
        claim["text"] = SUMMARY.replace("not shown", "not   shown")
        rendered = h.write(h.blocks(d, r))
        check("placeholder_spacing_" + pair[0], SUMMARY in rendered and "not   shown" not in rendered
              and h.check(rendered, d, r, render_report.render(d, r)) == [])
        d["provenance"]["array_version"] = "unknown"
        for suffix in (" More text.", " [f_test \u00b7 state]"):
            claim["text"] = SUMMARY.replace("not shown", "unknown") + suffix
            rendered = h.write(h.blocks(d, r))
            check("summary_prefix_" + pair[0] + suffix, claim["text"] in rendered
                  and h.check(rendered, d, r, render_report.render(d, r)) == [])

    for field in ("title", "reason"):
        for value in (None, 7):
            d, r = small()
            target = r["sections"] if field == "title" else r["omitted_findings"]
            target[0][field] = value
            try:
                rendered = h.write(h.blocks(d, r))
                ok = h.check(rendered, d, r, render_report.render(d, r)) == []
            except TypeError:
                ok = False
            check(f"model_{field}_{value}", ok and (f"<h2>{value}</h2>" if field == "title"
                                                   else f"</code>: {value}</li>") in rendered)


def boundary_checks(check):
    d, r = small()
    for c in "\u200f\u202a\u202b\u202c\u2069\x9f":
        check(f"control_boundary_{ord(c)}", h.visible(c) == "\ufffd")
    for tag in ("code", "strong"):
        check("escaped_" + tag, h._part((tag, SPECIAL)) == f"<{tag}>{html.escape(SPECIAL)}</{tag}>")
    f = d["findings"][0]
    url = f["references"][0]["url"]
    check("requires_own_reference", h.public_link(dict(f, references=[]), url) is None)
    for bad in ("rs1/../x", "rs1234567890123"):
        other = url.replace(f["rsid"], bad)
        check("rsid_form_" + bad, h.public_link(dict(f, rsid=bad, references=[{"url": other}]), other) is None)
    for tail in ("private", "123-A-X", "0-A-T", "123-A-T/extra"):
        other = f"https://gnomad.broadinstitute.org/variant/{f['chromosome']}-{tail}?dataset=gnomad_r2_1"
        check("variant_form_" + tail, h.public_link(dict(f, references=[{"url": other}]), other) is None)
    d["provenance"]["build_basis"] = "not_stated"
    r["sections"][0]["contradiction_ids"].append("absent")
    rows = h.blocks(d, r)
    check("unknown_contradiction", [b["md"] for b in rows if b["kind"] == "contradiction"] ==
          ["Two records differ. (c_test)"])
    check("unstated_build", "<li>Input build: not stated in the file; assumed to match the panel (GRCh37)</li>"
          in h.write(rows))
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp) / "out"
        folder.mkdir()
        path = folder / HTML
        path.write_bytes(b"old")
        replace = os.replace
        seen = []

        def observe(src, dst):
            seen.append((Path(src).parent == folder, path.exists() and path.read_bytes(), Path(src).read_bytes()))
            replace(src, dst)

        with patch.object(os, "replace", observe):
            h.publish(str(path), b"new", True)
        check("atomic_sibling", seen == [(True, b"old", b"new")] and path.read_bytes() == b"new")
        before = snapshot(folder)
        with patch.object(stage3_run.locale, "getpreferredencoding", return_value="ascii"):
            rc, _, err, _ = invoke(arguments(folder) + ["--force"])
        after = snapshot(folder)
        check("system_encoding", rc == 1 and "UnicodeEncodeError" in err and after.pop("findings.json", None)
              and before == after)


def run(check):
    before = set(Path(tempfile.gettempdir()).iterdir())

    def record(name, ok):
        check("V060S4." + name, ok)

    unit(record)
    # Before the in-process encoding check below, so a refusal that raises is first reported here by name.
    unstorable_narrate(record)
    binding_checks(record)
    boundary_checks(record)
    publication(record)
    routes(record)
    stored_bytes(record)
    unstorable_run(record)
    options(record)
    hostile(record)
    refusal_checks(record)
    guides(record)
    record("no_temp_entry_left", set(Path(tempfile.gettempdir()).iterdir()) == before)


def main():
    runtmp.activate(tool="test_report_html")
    results = []

    def check(name, ok):
        results.append(bool(ok))
        print("  ok  " if ok else "  FAIL", name)

    run(check)
    print(f"{sum(results)} passed, {results.count(False)} failed")
    return int(not all(results))


if __name__ == "__main__":
    sys.exit(main())
