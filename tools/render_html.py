# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 SNP Insights contributors
"""Build a local page from checked documents and verify it against the Markdown."""
import base64
import hashlib
import html
import html.parser
import os
import re
import tempfile
from urllib.parse import quote

import caveats
import prompt
from prompts import DETECTED_SECTION_ID, INDEX_SECTION_ID
from render_report import _tag

TITLE = "Genetic findings report"
NOT_SHOWN = "not shown"
PLACEHOLDER = "\ufffd"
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
STYLE_PROPERTIES = ("background", "border-left", "border-top", "color", "font-family", "font-size", "line-height",
                    "margin", "margin-bottom", "margin-top", "max-width", "overflow-wrap", "padding", "padding-left",
                    "padding-top")
STYLE_MINIMUM = {"font-size": 0.8, "line-height": 1.0, "max-width": 20.0}
CLASSES = ("provenance", "snapshots", "report-section", "claims", "claim", "sub", "label", "plain")
ELEMENTS = {
    **dict.fromkeys("head title body main h1 h2 h3 strong code blockquote style".split(), ()),
    "html": ("lang",), "meta": ("charset", "http-equiv", "content", "name"),
    "section": ("id", "class"), "li": ("id", "class"),
    **dict.fromkeys(("p", "ul", "ol", "span"), ("class",)),
    "a": ("href", "rel"),
}
LINK_HOSTS = ("www.ncbi.nlm.nih.gov", "www.snpedia.com", "gnomad.broadinstitute.org", "www.omim.org", "medlineplus.gov")
SUMMARY_INPUT = ("This report reads array version ", " against build ", ".")
KINDS = ("title", "notice", "heading", "hash", "array", "provenance", "snapshots", "snapshot", "section", "claim",
         "subclaim", "label", "contradiction", "caveat", "links", "reference", "omission", "tier", "limitation")
_UNSAFE = re.compile(r"[\x00-\x09\x0b-\x1f\x7f-\x9f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069\ud800-\udfff]")


def visible(value):
    return _UNSAFE.sub(PLACEHOLDER, str(value))


def escape(value):
    return html.escape(visible(value), quote=True)


def version_label(value):
    return value if isinstance(value, str) and prompt.ARRAY_VERSION_LABEL.fullmatch(value) else NOT_SHOWN


def _sentence(p, version):
    prefix, middle, end = SUMMARY_INPUT
    build = p.get("genome_build")
    return prefix + version + (middle + build if build else "") + end


def summary_text(text, findings):
    p = findings["provenance"]
    version = p.get("array_version")
    if isinstance(version, str) and version and text == _sentence(p, version):
        return _sentence(p, version_label(version))
    return text


def public_link(finding, url):
    """Only reconstructible public URLs from this finding's reference list."""
    if not isinstance(url, str) or not any(r["url"] == url for r in finding.get("references", [])):
        return None
    ncbi, snpedia, gnomad, omim, medline = LINK_HOSTS
    gene = finding.get("gene") or ""
    labels = [finding.get("condition")]
    markers = [finding.get("rsid")]
    if finding.get("result_type") == "pgx_gene":
        markers.extend(m["rsid"] for m in finding["pgx"]["defining_markers"])
        labels.append(gene + " pharmacogenomics")
    for rsid in markers:
        if rsid and re.fullmatch(r"rs[0-9]{1,12}", rsid) and url in (
                f"https://{ncbi}/snp/{rsid}", f"https://{ncbi}/clinvar/?term={quote(rsid)}",
                f"https://{snpedia}/index.php/{quote(rsid)}", f"https://{omim}/search?search={quote(rsid)}"):
            return url
    if re.fullmatch("[A-Za-z0-9-]{1,20}", gene) and url == f"https://{medline}/genetics/gene/{gene.lower()}/":
        return url
    for label in labels:
        if label and not re.search(r"[\ud800-\udfff]", label) and url == f"https://{ncbi}/books/?term={quote(label)}":
            return url
    match = re.fullmatch(re.escape(f"https://{gnomad}/variant/") +
                         r"([A-Za-z0-9]+)-[1-9][0-9]{0,9}-[ACGT]-[ACGT]\?dataset=gnomad_r2_1", url)
    if match and match[1] == finding.get("chromosome"):
        return url
    return None


def _array(p, shown):
    array, converter = p["array_version"], p.get("converter_version")
    if shown:
        array = version_label(array)
        if converter:
            converter = version_label(converter)
    return f"Array: {array} (converter {converter or 'n/a'})"


def _prefix(f):
    return f"{f.get('rsid') or f.get('gene')}: "


def _row(f, form):
    def entry(r):
        if form == "markdown":
            return f"[{r['source']}]({r['url']})"
        if form == "md":
            return f"{r['source']} {r['url']}"
        return r["source"]
    return _prefix(f) + " \u00b7 ".join(entry(r) for r in f["references"])


def _cited(section, by_id):
    if section.get("section_id") in (DETECTED_SECTION_ID, INDEX_SECTION_ID):
        return []
    ids = dict.fromkeys(c["finding_id"] for claim in section["claims"] for c in claim["citations"])
    return [by_id[i] for i in ids if by_id.get(i, {}).get("references")]


def _release(findings):
    return any("result_type" in f for f in findings["findings"])


def blocks(findings, report):
    """One block per logical Markdown line, in reading order."""
    result = []

    def add(kind, md, parts=None, **extra):
        result.append(dict(kind=kind, md=md, parts=parts if parts is not None else [("t", md)], **extra))

    p = findings["provenance"]
    by_id = {f["finding_id"]: f for f in findings["findings"]}
    contradictions = {c["contradiction_id"]: c for c in findings["contradictions"]}
    release = _release(findings)
    template = report.get("generated_by") == "template"
    add("title", TITLE)
    add("notice", caveats.TEMPLATE_NOTICE if template else caveats.STANDING_NOTICE)
    add("heading", "Provenance")
    add("hash", "Input hash: " + p["input_hash"], [("t", "Input hash: "), ("code", p["input_hash"])])
    add("array", _array(p, False), [("t", _array(p, True))])
    add("provenance", f"Build: {p['genome_build']}, strand: {p['strand']}")
    if p.get("build_basis") == "file_statement":
        add("provenance", f"Input build: {p['input_build']} (stated in the file)")
    elif p.get("build_basis") == "not_stated":
        add("provenance", f"Input build: not stated in the file; assumed to match the panel ({p['genome_build']})")
    if p.get("inferred_sex"):
        add("provenance", f"Inferred sex: {p['inferred_sex']}")
    add("provenance", f"Manifest rows: {p['manifest_row_count']}")
    add("provenance", f"Pipeline: {p['pipeline_version']}, generated {p['generated_at']}")
    add("snapshots", "Annotation snapshots:")
    for snap in p["annotation_snapshots"]:
        add("snapshot", f"{snap['source']} {snap['release']} ({snap['license']}), retrieved {snap['retrieved_at']}")

    for s, sec in enumerate(report["sections"], 1):
        add("section", str(sec["title"]), section=s)
        rows = []
        for n, claim in enumerate(sec["claims"], 1):
            text = claim["text"]
            shown = summary_text(text, findings)
            if release:
                marker = f"[ref {n}]"
                ident = f"ref-{s}-{n}"
                kind = "subclaim" if n > 1 and claim["claim_id"].startswith("cx_") else "claim"
                add(kind, text + " " + marker, [("t", shown + " "), ("a", marker, "#" + ident)])
                tags = " ".join(_tag(by_id, c) for c in claim["citations"])
                rows.append((ident, marker + " " + tags))
            else:
                tags = " ".join(f"[{c['finding_id']} \u00b7 {c['field_path']}]" for c in claim["citations"])
                add("claim", text + " " + tags, [("t", shown + " " + tags)])
        if sec.get("contradiction_ids"):
            add("label", "Contradictions reported (not reconciled):")
            for cid in sec["contradiction_ids"]:
                if cid in contradictions:
                    add("contradiction", f"{contradictions[cid]['description']} ({cid})")
        add("label", "Caveats")
        for cid in sec["caveat_ids"]:
            add("caveat", caveats.CAVEAT_REGISTRY.get(cid, cid))
        cited = _cited(sec, by_id)
        if cited:
            add("label", "Read more")
        for f in cited:
            parts = [("t", _prefix(f))]
            for i, ref in enumerate(f["references"]):
                if i:
                    parts.append(("t", " \u00b7 "))
                url = public_link(f, ref["url"])
                parts.append(("a", ref["source"], url) if url else ("t", ref["source"]))
            add("links", _row(f, "md"), parts, finding_id=f["finding_id"])
        if rows:
            add("label", "References")
        for ident, row in rows:
            add("reference", row, ident=ident)
    if report.get("omitted_findings"):
        add("heading", "Findings intentionally omitted")
        for item in report["omitted_findings"]:
            fid, reason = item["finding_id"], item["reason"]
            add("omission", f"{fid}: {reason}", [("code", fid), ("t", f": {reason}")])
    if template and release:
        add("heading", "Evidence and sources")
        for tier, text in caveats.TIER_DEFINITIONS.items():
            add("tier", f"{tier}: {text}", [("strong", tier), ("t", ": " + text)])
        add("tier", "Annotation sources and releases are listed under Provenance; each section's "
            "Read more links, where present, point to the public records.")
    if template and release or any(f.get("result_type") in caveats.NOTICE_RESULT_TYPES for f in by_id.values()):
        add("heading", "Limitations")
        for text in caveats.limitations_for(findings):
            add("limitation", text)
    return result


def shown_text(block, findings, claim_suffix=None):
    """Project the Markdown content independently of the writer's parts."""
    kind, md = block["kind"], block["md"]
    p = findings["provenance"]
    if kind == "array":
        return _array(p, True) if md == _array(p, False) else None
    if kind == "links":
        f = next((f for f in findings["findings"] if f["finding_id"] == block["finding_id"]), None)
        return _row(f, "shown") if f and f.get("references") and md == _row(f, "md") else None
    if kind in ("claim", "subclaim") and p.get("array_version"):
        raw = _sentence(p, p["array_version"])
        suffix = md[len(raw):]
        pattern = r" \[ref [1-9][0-9]*\]" if _release(findings) else r"(?: \[[^][]+ \u00b7 [^][]+\])+"
        matches = suffix == claim_suffix if claim_suffix is not None else re.fullmatch(pattern, suffix)
        if md.startswith(raw) and matches:
            return _sentence(p, version_label(p["array_version"])) + suffix
    return md


def _meta():
    digest = base64.b64encode(hashlib.sha256(STYLE.encode()).digest()).decode()
    policy = f"default-src 'none'; style-src 'sha256-{digest}'; base-uri 'none'; form-action 'none'"
    return [{"charset": "utf-8"}, {"http-equiv": "Content-Security-Policy", "content": policy},
            {"name": "referrer", "content": "no-referrer"}, {"http-equiv": "x-dns-prefetch-control", "content": "off"},
            {"name": "viewport", "content": "width=device-width, initial-scale=1"}]


def _start(tag, attrs):
    return "<" + tag + "".join(f' {k}="{escape(v)}"' for k, v in attrs) + ">"


def _head():
    return ["<!DOCTYPE html>", '<html lang="en">', "<head>", *[_start("meta", a.items()) for a in _meta()],
            f"<title>{escape(TITLE)}</title>", f"<style>{STYLE}</style>", "</head>", "<body>", "<main>"]


def _part(part):
    tag, text, *href = part
    value = escape(text)
    if tag == "t":
        return value
    if tag == "a":
        rel = "" if href[0].startswith("#") else ' rel="noopener noreferrer"'
        return f'<a href="{escape(href[0])}"{rel}>{value}</a>'
    if tag not in ("code", "strong"):
        raise ValueError("unknown part")
    return f"<{tag}>{value}</{tag}>"


_TAGS = {"title": "h1", "notice": "blockquote", "heading": "h2", "section": "h2", "contradiction": "blockquote",
         "label": "p"}
_LISTS = dict.fromkeys(("hash", "array", "provenance", "snapshots"), "provenance")
_LISTS.update(claim="claims", subclaim="claims", snapshot="snapshots")


def write(blocks):
    lines = _head()

    def items(i, nested=False):
        group = _LISTS.get(blocks[i]["kind"], "plain")
        lines.append(f'<ul class="{group}">')
        while i < len(blocks):
            b = blocks[i]
            kind = b["kind"]
            if kind in _TAGS or _LISTS.get(kind, "plain") != group:
                break
            if nested and kind not in ("subclaim", "snapshot"):
                break
            attr = ""
            if kind == "reference":
                attr = f' id="{escape(b["ident"])}"'
            elif kind in ("claim", "subclaim"):
                attr = ' class="claim sub"' if kind == "subclaim" else ' class="claim"'
            line = f"<li{attr}>" + "".join(map(_part, b["parts"]))
            i += 1
            child = {"claim": "subclaim", "snapshots": "snapshot"}.get(kind)
            if i < len(blocks) and blocks[i]["kind"] == child:
                lines.append(line)
                i = items(i, True)
                line = ""
            lines.append(line + "</li>")
        lines.append("</ul>")
        return i

    section = False
    i = 0
    while i < len(blocks):
        b = blocks[i]
        kind = b["kind"]
        if kind not in _TAGS:
            i = items(i)
            continue
        if kind in ("heading", "section"):
            if section:
                lines.append("</section>")
            section = kind == "section"
            if section:
                lines.append(f'<section id="sec-{escape(b["section"])}" class="report-section">')
        tag = _TAGS[kind]
        text = "".join(map(_part, b["parts"]))
        lines.append(f'<p class="label"><strong>{text}</strong></p>' if kind == "label" else f"<{tag}>{text}</{tag}>")
        i += 1
    if section:
        lines.append("</section>")
    return "\n".join(lines + ["</main>", "</body>", "</html>", ""])


def _style_ok():
    if re.search(r"""[<>&"'\\@\r\n]|/\*""", STYLE):
        return False
    colors = {"color": "#1a1a1a", "background": "#ffffff"}
    pos = 0
    for rule in re.finditer(r"([^{}]+)\{([^{}]+)\}", STYLE):
        if rule.start() != pos:
            return False
        pos = rule.end()
        selectors, declarations = rule.groups()
        for name in selectors.split(","):
            if name not in ELEMENTS and not (name.startswith(".") and name[1:] in CLASSES):
                return False
        for declaration in declarations.split(";"):
            prop, _, value = declaration.partition(":")
            if prop not in STYLE_PROPERTIES or not re.fullmatch("[a-z0-9 .,%#-]+", value):
                return False
            if any(part.startswith("-") for part in value.split()):
                return False
            if prop in ("color", "background"):
                if selectors != "body" or colors.pop(prop, None) != value:
                    return False
            if prop in STYLE_MINIMUM:
                suffix = "" if prop == "line-height" else "rem"
                match = re.fullmatch(r"([0-9]*\.?[0-9]+)" + suffix, value)
                if not match or float(match[1]) < STYLE_MINIMUM[prop]:
                    return False
    return pos == len(STYLE) and not colors


def _collapse(value):
    return " ".join(value.split())


class _Page(html.parser.HTMLParser):
    """Decode only the five canonical references and retain block boundaries."""

    def __init__(self, page):
        super().__init__(convert_charrefs=False)
        self.errors = set()
        self.tags, self.ids, self.declarations = [], set(), []
        self.metas, self.styles, self.links, self.references = [], [], [], []
        self.roles, self.anchors = [], []
        self.anchor = None
        self.rows, self.open_rows, self.claims, self.provenance = [], [], [], []
        self.body_started = False
        self.lines = page.split("\n")
        self.feed(page)
        self.close()
        if self.tags or self.declarations != ["DOCTYPE html"] or self.metas != _meta():
            self.errors.add("RD-59")

    def handle_decl(self, decl):
        self.declarations.append(decl)
        if self.getpos() != (1, 0):
            self.errors.add("RD-59")

    def handle_comment(self, *args):
        self.errors.add("RD-59")

    handle_pi = unknown_decl = handle_startendtag = handle_comment

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag not in ELEMENTS or set(a).difference(ELEMENTS[tag]) or len(attrs) != len(a):
            self.errors.add("RD-59")
        if any(v is None for _, v in attrs) or _start(tag, attrs) != self.get_starttag_text():
            self.errors.add("RD-63")
        classes = (a.get("class") or "").split()
        if set(classes).difference(CLASSES):
            self.errors.add("RD-59")
        if "id" in a:
            if a["id"] in self.ids:
                self.errors.add("RD-59")
            self.ids.add(a["id"])
        # RD-61 fixes the prefix. Once the body starts, no later element
        # may reopen the document or fall outside that original body.
        if self.body_started and tag in ELEMENTS:
            if self.tags[:2] != ["html", "body"] or tag in ("html", "head", "title", "style", "body"):
                self.errors.add("RD-58")
        elif tag == "body":
            self.body_started = True
        if tag == "meta":
            self.metas.append(a)
            if self.tags != ["html", "head"]:
                self.errors.add("RD-59")
        else:
            self.tags.append(tag)
        if tag == "style":
            self.styles.append("")
        if tag == "a":
            href = a.get("href") or ""
            self.links.append(href)
            if self.anchor is not None or not self.open_rows:
                self.errors.add("RD-62")
            else:
                index = self.open_rows[-1][1]
                self.anchor = (index, len("".join(self.rows[index])), href, [])
            if not href.startswith("#") and (a.get("rel") != "noopener noreferrer" or
                                              not href.startswith(tuple(f"https://{x}/" for x in LINK_HOSTS))):
                self.errors.add("RD-62")
        elif "href" in a:
            self.errors.add("RD-62")
        if tag in ("li", "p", "blockquote", "h1", "h2"):
            row = []
            self.roles.append(tag)
            self.rows.append(row)
            self.open_rows.append((len(self.tags), len(self.rows) - 1))
            if tag == "li" and "claim" in classes:
                self.claims.append(row)
            if tag == "li" and "id" in a:
                self.references.append((len(self.rows) - 1, a["id"]))
        if tag == "ul" and classes == ["provenance"]:
            self.provenance.append(len(self.rows))

    def handle_endtag(self, tag):
        if not self.tags or self.tags[-1] != tag:
            self.errors.add("RD-59")
            return
        if tag == "a" and self.anchor is not None:
            index, offset, href, caption = self.anchor
            self.anchors.append((index, offset, href, "".join(caption)))
            self.anchor = None
        if self.open_rows and self.open_rows[-1][0] == len(self.tags):
            self.open_rows.pop()
        self.tags.pop()

    def _text(self, text):
        if self.tags[:2] == ["html", "head"]:
            return
        if self.anchor is not None:
            self.anchor[3].append(text)
        if self.open_rows and not set(self.tags[self.open_rows[-1][0]:]).intersection(("ul", "ol", "h3", "section")):
            self.rows[self.open_rows[-1][1]].append(text)
        elif text.strip():
            self.errors.add("RD-58")

    def handle_data(self, data):
        if self.tags[-1:] == ["style"]:
            self.styles[-1] += data
            return
        if re.search("""[<>&"']""", data) or visible(data) != data:
            self.errors.add("RD-63")
        self._text(data)

    def handle_entityref(self, name):
        line, column = self.getpos()
        token = "&" + name + ";"
        if name not in ("amp", "lt", "gt", "quot", "#x27") or not self.lines[line - 1].startswith(token, column):
            self.errors.add("RD-63")
        self._text(html.unescape(token))

    def handle_charref(self, name):
        self.handle_entityref("#" + name)


def _claim_suffixes(findings, report):
    release = _release(findings)
    for sec in report["sections"]:
        for n, claim in enumerate(sec["claims"], 1):
            if release:
                yield f" [ref {n}]"
            else:
                yield " " + " ".join(f"[{c['finding_id']} \u00b7 {c['field_path']}]" for c in claim["citations"])


def _expected_links(findings, report, model, expected):
    """Bind each destination to its row and character range, even for repeated captions."""
    anchors, ids = [], []
    by_id = {f["finding_id"]: f for f in findings["findings"]}
    claims = iter(i for i, b in enumerate(model) if b["kind"] in ("claim", "subclaim"))
    references = iter(i for i, b in enumerate(model) if b["kind"] == "reference")
    sources = iter(i for i, b in enumerate(model) if b["kind"] == "links")
    for s, sec in enumerate(report["sections"], 1):
        if _release(findings):
            for n in range(1, len(sec["claims"]) + 1):
                ident = f"ref-{s}-{n}"
                ids.append((next(references, None), ident))
                i = next(claims, None)
                marker = f"[ref {n}]"
                offset = len(visible(expected[i])) - len(marker) if i is not None else -1
                anchors.append((i, offset, "#" + ident, marker))
        for f in _cited(sec, by_id):
            i = next(sources, None)
            offset = len(visible(_prefix(f)))
            for ref in f["references"]:
                caption = visible(ref["source"])
                if public_link(f, ref["url"]):
                    anchors.append((i, offset, ref["url"], caption))
                offset += len(caption) + len(" \u00b7 ")
    return anchors, ids


def _line(block, by_id):
    kind, md = block["kind"], block["md"]
    if kind == "label":
        return f"**{md}**"
    if kind == "contradiction":
        text, sep, cid = md.rpartition(" (")
        return f"> {text} _({cid}_" if sep else ""
    if kind == "links":
        return "- " + _row(by_id[block["finding_id"]], "markdown")
    if kind == "hash":
        md = "Input hash: `" + md.removeprefix("Input hash: ") + "`" if md.startswith("Input hash: ") else ""
    if kind == "omission":
        fid, _, reason = md.partition(": ")
        md = f"`{fid}`: {reason}"
    if kind == "tier":
        tier, sep, text = md.partition(": ")
        if sep:
            md = f"**{tier}**: {text}"
    return {"title": "# ", "section": "## ", "heading": "## ", "notice": "> "}.get(kind, "- ") + md


def _headers_ok(parsed, findings, suffixes):
    if len(parsed.provenance) != 1 or parsed.provenance[0] + 1 >= len(parsed.rows):
        return False
    line = "".join(parsed.rows[parsed.provenance[0] + 1])
    label = prompt.ARRAY_VERSION_LABEL.pattern
    if not re.fullmatch(rf"Array: (?:{label}|not shown) \(converter (?:{label}|not shown|n/a)\)", line):
        return False
    p = findings["provenance"]
    version = p.get("array_version")
    if version and version != version_label(version):
        raw = _collapse(visible(_sentence(p, version)))
        # A whitespace variant of the placeholder has the same visible form.
        if raw == _collapse(visible(_sentence(p, NOT_SHOWN))):
            return True
        for row, suffix in zip(parsed.claims, suffixes):
            if _collapse("".join(row)) == _collapse(raw + visible(suffix)):
                return False
    return True


def check(page, findings, report, markdown):
    parsed = _Page(page)
    errors = parsed.errors
    if parsed.styles != [STYLE] or re.search(r"url\(|@import|@font-face", STYLE, re.I):
        errors.add("RD-60")
    if not page.startswith("\n".join(_head()) + "\n"):
        errors.add("RD-61")
    model = blocks(findings, report)
    suffixes = list(_claim_suffixes(findings, report))
    remaining = iter(suffixes)
    expected = [shown_text(b, findings, next(remaining, None) if b["kind"] in ("claim", "subclaim") else None)
                for b in model]
    anchors, ids = _expected_links(findings, report, model, expected)
    if parsed.anchors != anchors or parsed.references != ids:
        errors.add("RD-62")
    if any(x.startswith("#") and x[1:] not in parsed.ids for x in parsed.links):
        errors.add("RD-62")
    if not _headers_ok(parsed, findings, suffixes):
        errors.add("RD-66")
    roles = {"title": "h1", "heading": "h2", "section": "h2", "notice": "blockquote",
             "contradiction": "blockquote", "label": "p"}
    if parsed.roles != [roles.get(b["kind"], "li") for b in model]:
        errors.add("RD-58")
    actual = [_collapse("".join(row)) for row in parsed.rows]
    if None in expected or actual != [_collapse(visible(t)) for t in expected]:
        errors.add("RD-58")
    by_id = {f["finding_id"]: f for f in findings["findings"]}
    rebuilt = "".join(_line(b, by_id) for b in model)
    if "".join(rebuilt.split()) != "".join(markdown.split()):
        errors.add("RD-58")
    if not _style_ok():
        errors.add("RD-58")
    return sorted(errors)


def publish(path, data, force):
    """Create exclusively or replace with a complete private file in the same directory."""
    if force:
        fd, created = tempfile.mkstemp(prefix=".report.html.", suffix=".tmp", dir=os.path.dirname(path) or ".")
    else:
        created = path
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        try:
            os.fchmod(fd, 0o600)
            remaining = memoryview(data)
            while remaining:
                written = os.write(fd, remaining)
                if not written:
                    raise OSError("short write")
                remaining = remaining[written:]
        finally:
            os.close(fd)
        if force:
            os.replace(created, path)
    except BaseException:
        os.unlink(created)
        raise
