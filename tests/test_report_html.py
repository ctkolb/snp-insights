# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 SNP Insights contributors
"""Offline checks for the local HTML report (RD-57 through RD-69)."""
import ast
import base64
import copy
import hashlib
import html
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
for sub in ("", "tools", "stage2", "stage3", "scripts"):
    sys.path.insert(0, str(ROOT / sub))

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
        a = links[0]
        if case == "dropped":
            a[:] = [("t", part[1]) for part in a]
        else:
            b, j = (links[1], 1) if case == "markers" else (a, 3)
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
    for pair, count in ((RELEASE, 157), (LEGACY, 62)):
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



def run(check):
    before = set(Path(tempfile.gettempdir()).iterdir())

    def record(name, ok):
        check("V060S4." + name, ok)

    unit(record)
    publication(record)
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
