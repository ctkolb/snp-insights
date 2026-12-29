#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 ctkolb
"""Readable template-report gates (R4A.*): the deterministic Stage 3 report.

Run standalone:  python -B tests/test_report_readability.py
Or as part of:   python tests/test_pipeline.py

Ticket 4A-1 builds the sentence templates, the result-type sections and the
Summary. Every gate is isolated (attempt()); all inputs are synthetic and
written to temporary directories, or are the repository's synthetic release
fixtures. Assertions that need the optional jsonschema package run only when it
is importable (the semantic rules run regardless).
"""
import contextlib
import hashlib
import importlib
import io
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "stage2"))
sys.path.insert(0, os.path.join(ROOT, "stage3"))

import annotate  # noqa: E402
import caveats  # noqa: E402
import run as stage3_run  # noqa: E402
import validate_report  # noqa: E402
from render_report import render  # noqa: E402

FIX = os.path.join(ROOT, "fixtures")
DATA = os.path.join(ROOT, "data")
RELEASE_PANEL = os.path.join(DATA, "targets.release-panel.json")
ALIASES = os.path.join(DATA, "condition_aliases.json")
RELEASE_FIXTURES = ("raw.release.synthetic.txt", "raw.release.synthetic.states.txt")

# C0 characterization pins (computed on the base commit f9f0d6f, legacy path
# unchanged by this ticket).
LEGACY_FIXTURE_IR_HASH = "11a7d41940946dcaeb6a50992fa8d0ee5a8acb8cae578d83e3dbfc7524018a62"
LEGACY_FIXTURE_MD_HASH = "784e96d9a6283f1bdb640c4d2ad4fe6f081889d8dd3c53826a3023a5f8a77313"
LEGACY_SECTION_IDS = ["s_detected", "s_covered_reference", "s_covered_nocall",
                      "s_not_covered", "s_not_assayable", "s_c_000000000001"]

RESULT_SECTION_IDS = ("s_carrier_status", "s_associations", "s_traits")
ALL_ZYGOSITIES = ("hom_ref", "het", "hom_alt", "hemizygous", "homoplasmic", "unknown")


class _Gate(AssertionError):
    pass


def _require(label, cond):
    if not cond:
        raise _Gate(label)


def _load(path):
    with open(path) as fh:
        return json.load(fh)


def _write_raw(directory, rows, build="37.1", array_version="TESTARRAY-1"):
    lines = ["#synthetic raw data for report-readability tests",
             f"#Data was collected using AncestryDNA array version: {array_version}"]
    if build is not None:
        lines.append(f"#using human reference build {build} coordinates.")
    lines.append("rsid\tchromosome\tposition\tallele1\tallele2")
    lines.extend("\t".join(str(c) for c in r) for r in rows)
    path = os.path.join(directory, "raw.txt")
    with open(path, "w") as fh:
        fh.write("\n".join(lines) + "\n")
    return path


def _panel(*variants):
    return {"merges": {}, "sources": [], "variants": list(variants)}


def _variant(rsid, ref, alt, effect, result_type, gene="GENEZ", condition="Example trait one",
             association="single_study", clinvar=None, rarity="common", strand="forward"):
    return {"rsid": rsid, "chromosome": "1", "position": 1000, "gene": gene,
            "condition": condition, "category": "trait" if result_type == "trait" else "carrier",
            "result_type": result_type, "effect_allele": effect, "assayability": "snp",
            "reference_allele": ref, "alternate_allele": alt, "cls": "risk",
            "association": association, "gnomad_af": 0.2, "clinvar": clinvar,
            "snpedia": None, "strand": strand}


def _doc_from(rows, variants, build="37.1"):
    with tempfile.TemporaryDirectory() as d:
        raw = _write_raw(d, rows, build=build)
        return annotate.build_findings(raw, _panel(*variants), {})


def _nine_entry_release_panel():
    """The shipped release panel without the rsIDs of the two staged files, the pgx block and the CPIC source (D-6, r255):
    these gates read documents of the nine curated entries (no new-type finding)."""
    panel = _load(RELEASE_PANEL)
    drop = set()
    for name in ("targets.release-pgx.json", "targets.release-fast-track.json"):
        drop |= {v["rsid"] for v in _load(os.path.join(DATA, name))["variants"]}
    panel["variants"] = [v for v in panel["variants"] if v["rsid"] not in drop]
    panel.pop("pgx_genes", None)
    panel["sources"] = [x for x in panel["sources"] if x.get("source") != "CPIC"]
    return panel


def _release_doc(name):
    return annotate.build_findings(os.path.join(FIX, name), _nine_entry_release_panel(),
                                   annotate.load_aliases(ALIASES))


def _hf(finding_id, rsid, gene, condition, state, zygosity, result_type, effect="A",
        association="replicated", clinvar=None, rarity="common", strand="forward",
        ref="G"):
    """A hand-built finding (for trait and nonstandard-zygosity cases)."""
    if state == "detected":
        call = {"state": "called", "allele1": effect,
                "allele2": effect if zygosity == "hom_alt" else ref,
                "zygosity": zygosity, "strand": strand}
    elif state == "covered_reference":
        call = {"state": "called", "allele1": ref, "allele2": ref,
                "zygosity": zygosity, "strand": strand}
    elif state == "covered_nocall":
        call = {"state": "no_call", "zygosity": zygosity, "strand": strand}
    elif state == "covered_uninterpretable":
        call = {"state": "uninterpretable", "zygosity": zygosity, "strand": strand}
    else:
        call = {"state": "not_applicable"}
    finding = {
        "finding_id": finding_id, "rsid": rsid, "gene": gene, "condition": condition,
        "assayability": "snp", "chromosome": "1",  # schema-required; a detected line cites it (v0.6.0 RD-42)
        "coverage": {"state": "not_covered" if state in ("not_covered", "not_assayable")
                     else "covered", "source": "AncestryDNA TESTARRAY-1 file manifest"},
        "call": call,
        "confidence": {"annotation_mapping": {"level": "high", "basis": []},
                       "array_reliability": {"rarity_class": rarity, "ppv_note": None}},
        "evidence": {"clinvar": clinvar, "snpedia": None, "association": association},
        "state": state, "references": [],
    }
    if result_type is not None:
        finding["result_type"] = result_type
    if effect is not None:
        finding["effect_allele"] = effect
    if state == "covered_reference" and effect is not None and ref != effect:
        # r152 (G-1): like an annotated finding, carry the locus and its code-built gnomAD
        # link, which records the reference allele the two called alleles equal.
        finding.update(chromosome="1", position=1000, references=[{
            "source": "gnomAD",
            "url": "https://gnomad.broadinstitute.org/variant/1-1000-%s-%s?dataset=gnomad_r2_1" % (ref, effect)}])
    return finding


def _hdoc(fs):
    return {
        "schema_version": "1.2.0",
        "provenance": {"input_hash": "0" * 64, "array_version": "TESTARRAY-1",
                       "converter_version": "TESTCONVERTER-1", "genome_build": "GRCh37",
                       "input_build": "GRCh37", "build_basis": "file_statement",
                       "strand": "forward", "inferred_sex": "unknown",
                       "manifest_row_count": 0, "generated_at": "2026-01-01T00:00:00Z",
                       "pipeline_version": "0.1.0", "annotation_snapshots": []},
        "findings": fs, "contradictions": [],
    }


def _report(doc):
    """template_ir for a findings document plus the validator's semantic errors."""
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "findings.json")
        with open(path, "w") as fh:
            json.dump(doc, fh)
        ir = stage3_run.template_ir(doc, stage3_run.sha256_file(path))
        errors, _ = validate_report.check(path, ir, findings=doc)
    return ir, errors


def _ir_hash(ir):
    return hashlib.sha256(json.dumps(ir, sort_keys=True).encode()).hexdigest()


def _claims(ir, section_id=None):
    for sec in ir["sections"]:
        if section_id is not None and sec["section_id"] != section_id:
            continue
        for claim in sec["claims"]:
            yield sec, claim


def _section(ir, section_id):
    for sec in ir["sections"]:
        if sec["section_id"] == section_id:
            return sec
    _require(f"section {section_id!r} is missing", False)


def _texts(ir, section_id=None):
    return {cl["claim_id"]: cl["text"] for _s, cl in _claims(ir, section_id)}


def _groups(ir, sec, by):
    found = set()
    for cl in sec["claims"]:
        for cit in cl["citations"]:
            if cit["finding_id"] in by:
                found.add(by[cit["finding_id"]].get("result_type"))
    return found


def _run_characterization(attempt):
    def legacy_panel_report_unchanged():
        path = os.path.join(FIX, "findings.sample.json")
        doc = _load(path)
        ir = stage3_run.template_ir(doc, stage3_run.sha256_file(path))
        # D-74-5: the only intended differences are the generated_by label and the
        # mode-aware notice; everything else stays pinned byte for byte.
        compared = {k: v for k, v in ir.items() if k != "generated_by"}
        _require(f"legacy IR changed: {_ir_hash(compared)}", _ir_hash(compared) == LEGACY_FIXTURE_IR_HASH)
        _require("legacy section ids changed",
                 [s["section_id"] for s in ir["sections"]] == LEGACY_SECTION_IDS)
        lines = render(doc, ir).split("\n")
        notice = f"> {caveats.TEMPLATE_NOTICE}"
        _require("legacy template notice line missing", lines.count(notice) == 1)
        lines[lines.index(notice)] = f"> {OLD_STANDING_NOTICE}"
        # D-74-5 extension: the legacy report also renders the rare_ppv caveat, whose
        # text 4A-2 changes on purpose; swap it back so the rest stays pinned.
        rare = f"- {caveats.CAVEAT_REGISTRY['rare_ppv']}"
        _require("legacy rare_ppv caveat line missing", lines.count(rare) == 1)
        lines[lines.index(rare)] = f"- {OLD_RARE_PPV}"
        markdown = "\n".join(lines)
        got = hashlib.sha256(markdown.encode()).hexdigest()
        _require(f"legacy rendered report changed: {got}", got == LEGACY_FIXTURE_MD_HASH)
        return True
    attempt("R4A.legacy_panel_report_unchanged", legacy_panel_report_unchanged)

    def report_hash_binding_unchanged():
        doc = _release_doc("raw.release.synthetic.txt")
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "findings.json")
            with open(path, "w") as fh:
                json.dump(doc, fh)
            want = stage3_run.sha256_file(path)
            ir = stage3_run.template_ir(doc, want)
        _require("findings_hash not bound to the findings file", ir["findings_hash"] == want)
        return True
    attempt("R4A.report_hash_binding_unchanged", report_hash_binding_unchanged)

    def run_json_audit_unchanged():
        doc = _release_doc("raw.release.synthetic.txt")
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "findings.json")
            with open(path, "w") as fh:
                json.dump(doc, fh)
            out = os.path.join(d, "report.md")
            rc = stage3_run.main([path, "--template-only", "-o", out])
            _require(f"template-only run exit {rc}", rc == 0)
            audit = _load(os.path.join(d, "report.run.json"))
        for key in ("endpoint", "model", "mode", "findings_hash", "used_fallback",
                    "prose_claims", "fallback_claims", "payload", "generated_at"):
            _require(f"run.json lost key {key!r}", key in audit)
        _require("used_fallback not true for a template-only run", audit["used_fallback"] is True)
        _require("endpoint changed", audit["endpoint"] == "ollama")
        return True
    attempt("R4A.run_json_audit_unchanged", run_json_audit_unchanged)


def _run_behavior(attempt):
    def sections_split_by_result_type():
        fs = [
            _hf("f_000000000001", "rs9000001", "GENEA", "Condition one", "detected", "het", "carrier_status"),
            _hf("f_000000000002", "rs9000002", "GENEB", "Condition two", "detected", "hom_alt", "risk_association"),
            _hf("f_000000000003", "rs9000003", "GENEC", "Example trait one", "detected", "het", "trait"),
        ]
        ir, errors = _report(_hdoc(fs))
        _require(f"unexpected validation errors: {errors}", not errors)
        titles = {s["title"] for s in ir["sections"]}
        for want in ("Health-related: carrier status", "Health-related: associations", "Traits"):
            _require(f"missing section {want!r}", want in titles)
        by = {f["finding_id"]: f for f in fs}
        spanning = []  # v0.6.0 RD-77: the list of detected results is the one further section that spans types
        for sec in ir["sections"]:
            if sec["section_id"] == "s_summary":
                continue
            groups = _groups(ir, sec, by)
            if sec["section_id"] == "s_detected_first":
                spanning.append(len(groups) > 1)
                continue
            _require(f"section {sec['section_id']} mixes result types {groups}", len(groups) <= 1)
        _require(f"s_detected_first is there once and spans types: {spanning}", spanning == [True])
        return True
    attempt("R4A.sections_split_by_result_type", sections_split_by_result_type)

    def trait_claim_states_effect_allele_and_zygosity():
        doc = _doc_from([("rs9000001", 1, 1000, "A", "G")],
                        [_variant("rs9000001", "G", "A", "A", "trait")])
        f = doc["findings"][0]
        _require("trait finding is not a detected het", f["state"] == "detected"
                 and f["call"]["zygosity"] == "het")
        ir, errors = _report(doc)
        _require(f"unexpected validation errors: {errors}", not errors)
        texts = _texts(ir, "s_traits")
        _require("Trait section has no claim", texts)
        text = next(iter(texts.values()))
        _require(f"trait claim lacks the effect allele: {text}", "effect allele A" in text)
        _require(f"trait claim lacks zygosity: {text}", "one copy" in text)
        return True
    attempt("R4A.trait_claim_states_effect_allele_and_zygosity", trait_claim_states_effect_allele_and_zygosity)

    def health_claim_uses_association_not_carrier_language_for_risk_entries():
        fs = [
            _hf("f_000000000001", "rs9000001", "GENEB", "Condition two", "detected", "het", "risk_association"),
            _hf("f_000000000002", "rs9000002", "GENEB", "Condition two", "detected", "hom_alt", "risk_association"),
        ]
        ir, errors = _report(_hdoc(fs))
        _require(f"unexpected validation errors: {errors}", not errors)
        texts = _texts(ir, "s_associations")
        _require("association section has no claim", texts)
        for text in texts.values():
            _require(f"carrier wording on a risk association: {text}", "carrier" not in text.lower())
            _require(f"risk claim lacks association wording: {text}", "association with" in text)
        return True
    attempt("R4A.health_claim_uses_association_not_carrier_language_for_risk_entries",
            health_claim_uses_association_not_carrier_language_for_risk_entries)

    def carrier_status_claim_wording():
        fs = [
            _hf("f_000000000001", "rs9000001", "GENEA", "Condition one", "detected", "het", "carrier_status"),
            _hf("f_000000000002", "rs9000002", "GENEA", "Condition one", "detected", "hom_alt", "carrier_status"),
        ]
        ir, errors = _report(_hdoc(fs))
        _require(f"unexpected validation errors: {errors}", not errors)
        texts = _texts(ir, "s_carrier_status")
        het = texts.get("cl_000000000001", "")
        hom = texts.get("cl_000000000002", "")
        _require(f"het carrier wording: {het}", "one copy of the effect allele A was detected" in het
                 and "carrier status for Condition one; one copy is not the condition itself" in het)
        _require(f"hom_alt carrier wording: {hom}", "two copies of the effect allele A were detected" in hom
                 and "carrier status refers to one copy; this report does not diagnose Condition one" in hom)
        return True
    attempt("R4A.carrier_status_claim_wording", carrier_status_claim_wording)

    def nonstandard_zygosity_fallback_never_says_carrier():
        fs, mapping, n = [], {}, 1
        for result_type in ("carrier_status", "risk_association", "trait"):
            for zygosity in ("hemizygous", "homoplasmic", "unknown"):
                fid = f"f_{n:012d}"
                fs.append(_hf(fid, f"rs9{n:07d}", "GENEA", "Condition one", "detected",
                              zygosity, result_type))
                mapping[(result_type, zygosity)] = "cl_" + fid[2:]
                n += 1
        ir, errors = _report(_hdoc(fs))
        _require(f"unexpected validation errors: {errors}", not errors)
        texts = _texts(ir)
        for key, cid in mapping.items():
            text = texts.get(cid, "")
            _require(f"{key} fallback says carrier: {text}", "carrier" not in text.lower())
            _require(f"{key} fallback counts copies: {text}", "two copies" not in text.lower())
            _require(f"{key} fallback lacks neutral wording: {text}",
                     "does not interpret the number of copies" in text)
        return True
    attempt("R4A.nonstandard_zygosity_fallback_never_says_carrier",
            nonstandard_zygosity_fallback_never_says_carrier)

    def summary_counts_match_findings():
        fs = [
            _hf("f_000000000001", "rs9000001", "GENEA", "Condition one", "detected", "het", "carrier_status"),
            _hf("f_000000000002", "rs9000002", "GENEA", "Condition one", "not_covered", "unknown", "carrier_status"),
            _hf("f_000000000003", "rs9000003", "GENEB", "Condition two", "detected", "hom_alt", "risk_association"),
        ]
        ir, errors = _report(_hdoc(fs))
        _require(f"unexpected validation errors: {errors}", not errors)
        texts = _texts(ir, "s_summary")
        _require("totals claim missing", "cl_summary_total" in texts)
        total = texts["cl_summary_total"]
        _require(f"totals count wrong: {total}", "three curated markers were examined" in total)
        _require(f"measured count wrong: {total}", "two were measured" in total)
        _require(f"not-measured count wrong: {total}", "one was not measured" in total)
        _require("carrier per-type claim missing", "cl_summary_carrier_status" in texts)
        carrier = texts["cl_summary_carrier_status"]
        _require(f"carrier per-type counts wrong: {carrier}",
                 "two carrier status markers were examined" in carrier and "one was measured" in carrier)
        return True
    attempt("R4A.summary_counts_match_findings", summary_counts_match_findings)

    def zero_trait_markers_stated():
        fs = [_hf("f_000000000001", "rs9000001", "GENEA", "Condition one", "detected", "het", "carrier_status")]
        ir, errors = _report(_hdoc(fs))
        _require(f"unexpected validation errors: {errors}", not errors)
        texts = _texts(ir, "s_summary")
        _require("zero-trait statement missing", any("no trait markers" in t for t in texts.values()))
        _require("Traits section present with no traits",
                 all(s["section_id"] != "s_traits" for s in ir["sections"]))
        with_trait = [_hf("f_000000000001", "rs9000001", "GENEA", "Example trait one", "detected", "het", "trait")]
        ir2, _ = _report(_hdoc(with_trait))
        texts2 = _texts(ir2, "s_summary")
        _require("zero-trait statement present with traits",
                 not any("no trait markers" in t for t in texts2.values()))
        _require("Traits section missing", any(s["section_id"] == "s_traits" for s in ir2["sections"]))
        return True
    attempt("R4A.zero_trait_markers_stated", zero_trait_markers_stated)

    def not_measured_section_says_not_measured():
        fs = [_hf("f_000000000001", "rs9000001", "GENEA", "Condition one", "not_covered", "unknown", "risk_association")]
        ir, errors = _report(_hdoc(fs))
        _require(f"unexpected validation errors: {errors}", not errors)
        texts = _texts(ir, "s_associations")
        _require("not_covered finding is not in a result section", texts)
        text = next(iter(texts.values()))
        _require(f"not_covered claim must say not measured: {text}", "not measured" in text)
        return True
    attempt("R4A.not_measured_section_says_not_measured", not_measured_section_says_not_measured)

    def nocall_and_uninterpretable_wording():
        fs = [
            _hf("f_000000000001", "rs9000001", "GENEA", "Condition one", "covered_nocall", "unknown", "carrier_status"),
            _hf("f_000000000002", "rs9000002", "GENEB", "Condition two", "covered_uninterpretable", "unknown", "risk_association"),
        ]
        ir, errors = _report(_hdoc(fs))
        _require(f"unexpected validation errors: {errors}", not errors)
        texts = _texts(ir)
        _require("no-call wording", "returned no call" in texts.get("cl_000000000001", ""))
        _require("uninterpretable wording", "the call could not be interpreted, so no genotype is given"
                 in texts.get("cl_000000000002", ""))
        return True
    attempt("R4A.nocall_and_uninterpretable_wording", nocall_and_uninterpretable_wording)

    def evidence_tier_and_source_shown():
        clinvar = {"significance": "Pathogenic", "review_stars": 2,
                   "review_status_text": "criteria provided, multiple submitters, no conflicts"}
        fs = [
            _hf("f_000000000001", "rs9000001", "GENEA", "Condition one", "detected", "het",
                "risk_association", association="replicated", clinvar=clinvar),
            _hf("f_000000000002", "rs9000002", "GENEB", "Example trait one", "detected", "het",
                "trait", association="single_study"),
            _hf("f_000000000003", "rs9000003", "GENEC", "Condition three", "detected", "het",
                "carrier_status", association="unknown"),
        ]
        ir, errors = _report(_hdoc(fs))
        _require(f"unexpected validation errors: {errors}", not errors)
        texts = _texts(ir)
        clin = texts.get("cl_000000000001", "")
        _require(f"ClinVar evidence clause: {clin}", "from ClinVar's review level" in clin
                 and "two review stars" in clin)
        _require(f"GWAS evidence clause: {texts.get('cl_000000000002', '')}",
                 "from the GWAS Catalog association count" in texts.get("cl_000000000002", ""))
        _require(f"unknown evidence clause: {texts.get('cl_000000000003', '')}",
                 "No evidence tier is recorded" in texts.get("cl_000000000003", ""))
        return True
    attempt("R4A.evidence_tier_and_source_shown", evidence_tier_and_source_shown)

    def every_claim_cites_resolvable_fields():
        doc = _release_doc("raw.release.synthetic.states.txt")
        ir, errors = _report(doc)
        _require(f"unexpected validation errors: {errors}", not errors)
        by = {f["finding_id"]: f for f in doc["findings"]}
        for sec in ir["sections"]:
            for cl in sec["claims"]:
                _require(f"claim {cl['claim_id']} has no citations", bool(cl["citations"]))
                for cit in cl["citations"]:
                    fid = cit["finding_id"]
                    _require(f"claim {cl['claim_id']} cites unknown finding {fid}", fid in by)
                    try:
                        validate_report.resolve(by[fid], cit["field_path"])
                    except KeyError:
                        _require(f"claim {cl['claim_id']} field_path {cit['field_path']!r} unresolved", False)
        return True
    attempt("R4A.every_claim_cites_resolvable_fields", every_claim_cites_resolvable_fields)

    def cross_product_lint():
        states = ("detected", "covered_reference", "covered_nocall", "covered_uninterpretable",
                  "not_covered", "not_assayable")
        fs, n = [], 1
        for state in states:
            for result_type in ("carrier_status", "risk_association", "trait"):
                for zygosity in ALL_ZYGOSITIES:
                    fid = f"f_{n:012d}"
                    association = "single_study" if result_type == "trait" else "replicated"
                    fs.append(_hf(fid, f"rs9{n:07d}", "GENEA", "Condition one", state, zygosity,
                                  result_type, association=association))
                    n += 1
        doc = _hdoc(fs)
        ir, errors = _report(doc)
        _require(f"cross-product validation errors: {errors}", not errors)
        by = {f["finding_id"]: f for f in fs}
        hits = []
        for sec in ir["sections"]:
            for cl in sec["claims"]:
                cited = [by[c["finding_id"]] for c in cl["citations"] if c["finding_id"] in by]
                hits += validate_report.semantic_violations(cl["text"], cited)
        _require(f"cross-product semantic lint hits: {hits[:3]}", not hits)
        return True
    attempt("R4A.cross_product_lint", cross_product_lint)

    def no_numbers_outside_cited_fields():
        for name in RELEASE_FIXTURES:
            _ir, errors = _report(_release_doc(name))
            r1 = [e for e in errors if e[0] == "R1"]
            _require(f"{name}: R1 violations: {r1}", not r1)
        return True
    attempt("R4A.no_numbers_outside_cited_fields", no_numbers_outside_cited_fields)

    def no_prescriptive_language():
        for name in RELEASE_FIXTURES:
            ir, errors = _report(_release_doc(name))
            r4 = [e for e in errors if e[0] == "R4"]
            _require(f"{name}: R4 violations: {r4}", not r4)
            for _sec, cl in _claims(ir):
                low = cl["text"].lower()
                for phrase in validate_report.PRESCRIPTIVE:
                    _require(f"{name}: prescriptive {phrase!r} in {cl['text']}", phrase not in low)
        return True
    attempt("R4A.no_prescriptive_language", no_prescriptive_language)

    def no_internal_state_tokens_in_text():
        tokens = ("covered_", "not_covered", "_nocall", "not_assayable", "covered_uninterpretable")
        docs = [_release_doc(name) for name in RELEASE_FIXTURES]
        docs.append(_hdoc([
            _hf("f_000000000001", "rs9000001", "GENEA", "Condition one", "covered_nocall", "unknown", "carrier_status"),
            _hf("f_000000000002", "rs9000002", "GENEB", "Condition two", "covered_uninterpretable", "unknown", "risk_association"),
            _hf("f_000000000003", "rs9000003", "GENEC", "Condition three", "not_covered", "unknown", "trait"),
        ]))
        for doc in docs:
            ir, _ = _report(doc)
            for _sec, cl in _claims(ir):
                for token in tokens:
                    _require(f"internal state token {token!r} in {cl['text']}", token not in cl["text"])
        return True
    attempt("R4A.no_internal_state_tokens_in_text", no_internal_state_tokens_in_text)

    def evidence_clause_clinvar_review_level():
        ir, errors = _report(_release_doc("raw.release.synthetic.txt"))
        _require(f"unexpected validation errors: {errors}", not errors)
        texts = list(_texts(ir, "s_carrier_status").values()) + list(_texts(ir, "s_associations").values())
        hfe = next((t for t in texts if t.startswith("Hereditary hemochromatosis")), "")
        _require(f"review-level clause missing: {hfe}",
                 "from ClinVar's review level: ClinVar lists this record as Pathogenic with two review "
                 "stars (criteria provided, multiple submitters, no conflicts); this is a review level, "
                 "not a count of independent studies." in hfe)
        return True
    attempt("R4A.evidence_clause_clinvar_review_level", evidence_clause_clinvar_review_level)

    def evidence_clause_non_gwas_route():
        # RC-6.2 (S2 BUILD #6): a trait finding on the non-GWAS route says so; an absent or `gwas` route keeps the
        # GWAS Catalog clause, so no existing report changes.
        doc = _release_doc("raw.release.synthetic.txt")
        gwas = "Evidence tier: replicated, from the GWAS Catalog association count."
        new = "Evidence tier: replicated, from published clinical and functional studies."
        ir, errors = _report(doc)
        _require(f"unexpected validation errors: {errors}", not errors)
        before = [t for t in _texts(ir, "s_traits").values() if gwas in t]
        _require("the control report has a GWAS clause", before)
        routed = json.loads(json.dumps(doc))
        for f in routed["findings"]:
            if f.get("result_type") == "trait":
                f["evidence"]["route"] = "non_gwas"
        ir, errors = _report(routed)
        _require(f"unexpected validation errors: {errors}", not errors)
        texts = list(_texts(ir, "s_traits").values())
        _require(f"the route clause is missing: {texts}", any(new in t for t in texts) and not any(gwas in t for t in texts))
        for f in routed["findings"]:
            if f.get("result_type") == "trait":
                f["evidence"]["route"] = "gwas"
        ir, errors = _report(routed)
        _require("the gwas route keeps the GWAS clause", not errors and any(gwas in t for t in _texts(ir, "s_traits").values()))
        return True
    attempt("R4A.evidence_clause_non_gwas_route", evidence_clause_non_gwas_route)

    def risk_association_all_zygosities_have_association_sentence():
        fs, n = [], 1
        for zygosity in ("het", "hom_alt", "hemizygous", "homoplasmic", "unknown"):
            fs.append(_hf(f"f_{n:012d}", f"rs9{n:07d}", "GENEA", "Condition one", "detected",
                          zygosity, "risk_association"))
            n += 1
        ir, errors = _report(_hdoc(fs))
        _require(f"unexpected validation errors: {errors}", not errors)
        texts = _texts(ir, "s_associations")
        _require("association section has no claim", texts)
        sentence = "This is an association with Condition one; this report does not diagnose the condition."
        for text in texts.values():
            _require(f"risk claim lacks the association sentence: {text}", text.endswith(sentence))
        return True
    attempt("R4A.risk_association_all_zygosities_have_association_sentence",
            risk_association_all_zygosities_have_association_sentence)

    def summary_is_r9_exception():
        fs = [
            _hf("f_000000000001", "rs9000001", "GENEA", "Condition one", "detected", "het", "carrier_status"),
            _hf("f_000000000002", "rs9000002", "GENEB", "Condition two", "detected", "hom_alt", "risk_association"),
            _hf("f_000000000003", "rs9000003", "GENEC", "Example trait one", "detected", "het", "trait"),
        ]
        ir, errors = _report(_hdoc(fs))
        _require(f"unexpected validation errors: {errors}", not errors)
        by = {f["finding_id"]: f for f in fs}
        summary = _section(ir, "s_summary")
        _require(f"Summary does not span multiple result types: {_groups(ir, summary, by)}",
                 len(_groups(ir, summary, by)) > 1)
        spanning = []  # v0.6.0 RD-77: the list of detected results is the one further section that spans types
        for sec in ir["sections"]:
            if sec["section_id"] == "s_summary" or not sec["claims"]:
                continue
            if sec["section_id"] == "s_detected_first":
                spanning.append(len(_groups(ir, sec, by)) > 1)
                continue
            _require(f"section {sec['section_id']} mixes result types", len(_groups(ir, sec, by)) <= 1)
        _require(f"s_detected_first is there once and spans types: {spanning}", spanning == [True])
        return True
    attempt("R4A.summary_is_r9_exception", summary_is_r9_exception)


# C0 pins for ticket 4A-2 (computed on the base 66a2ca7): the model-path notice and
# the rare-call caveat condition must not change, and a legacy document keeps its
# provenance block.
OLD_STANDING_NOTICE = (
    "This report was synthesized from a raw DNA file by an external language "
    "model from structured findings produced locally. It is a research and "
    "curiosity tool, not medical advice or a diagnostic test."
)


def _notice_line(markdown):
    for line in markdown.splitlines():
        if line.startswith("> "):
            return line[2:]
    return None


def _run_4a2_characterization(attempt):
    def notice_model_path_unchanged():
        doc = _load(os.path.join(FIX, "findings.sample.json"))
        ir = _load(os.path.join(FIX, "report.sample.json"))
        _require("sample report IR already carries generated_by", "generated_by" not in ir)
        got = _notice_line(render(doc, ir))
        _require(f"notice for an IR without generated_by changed: {got!r}", got == OLD_STANDING_NOTICE)
        model_ir = dict(ir, generated_by="model")
        got = _notice_line(render(doc, model_ir))
        _require(f"notice for generated_by=model changed: {got!r}", got == OLD_STANDING_NOTICE)
        _require("STANDING_NOTICE constant changed", caveats.STANDING_NOTICE == OLD_STANDING_NOTICE)
        return True
    attempt("R4A.notice_model_path_unchanged", notice_model_path_unchanged)

    def rare_ppv_applies_to_hom_alt():
        # required_caveats and the validator already attach rare_ppv for any detected
        # zygosity; this pins that behavior (only the wording changes in 4A-2).
        for zygosity in ("het", "hom_alt", "hemizygous"):
            for rarity in ("rare", "ultra_rare"):
                f = _hf("f_000000000001", "rs9000001", "GENEA", "Condition one", "detected",
                        zygosity, "carrier_status", rarity=rarity)
                _require(f"{zygosity}/{rarity}: rare_ppv not attached",
                         "rare_ppv" in stage3_run.required_caveats([f]))
        common = _hf("f_000000000001", "rs9000001", "GENEA", "Condition one", "detected",
                     "hom_alt", "carrier_status", rarity="common")
        _require("rare_ppv attached to a common call", "rare_ppv" not in stage3_run.required_caveats([common]))
        rare_ref = _hf("f_000000000001", "rs9000001", "GENEA", "Condition one", "covered_reference",
                       "hom_ref", "carrier_status", rarity="rare")
        _require("rare_ppv attached to a non-detected call",
                 "rare_ppv" not in stage3_run.required_caveats([rare_ref]))
        fs = [_hf("f_000000000001", "rs9000001", "GENEA", "Condition one", "detected", "hom_alt",
                  "carrier_status", rarity="rare")]
        ir, errors = _report(_hdoc(fs))
        _require(f"template IR for a rare hom_alt call is invalid: {errors}", not errors)
        sec = _section(ir, "s_carrier_status")
        _require("section lacks rare_ppv", "rare_ppv" in sec["caveat_ids"])
        sec["caveat_ids"] = [c for c in sec["caveat_ids"] if c != "rare_ppv"]
        with tempfile.TemporaryDirectory() as d:
            doc = _hdoc(fs)
            path = os.path.join(d, "findings.json")
            with open(path, "w") as fh:
                json.dump(doc, fh)
            ir["findings_hash"] = stage3_run.sha256_file(path)
            errors, _ = validate_report.check(path, ir, findings=doc)
        _require("validator no longer requires rare_ppv for hom_alt",
                 any(code == "R2" and "rare_ppv" in msg for code, msg in errors))
        return True
    attempt("R4A.rare_ppv_applies_to_hom_alt", rare_ppv_applies_to_hom_alt)

    def provenance_legacy_unchanged():
        doc = _load(os.path.join(FIX, "findings.sample.json"))
        ir = _load(os.path.join(FIX, "report.sample.json"))
        _require("legacy findings unexpectedly carry input_build", "input_build" not in doc["provenance"])
        lines = render(doc, ir).splitlines()
        start = lines.index("## Provenance")
        block = []
        for line in lines[start + 2:]:
            if line.startswith("## "):
                break
            block.append(line)
        _require(f"legacy provenance block gained an Input build line: {block}",
                 not any(l.startswith("- Input build") for l in block))
        _require("legacy Build line changed",
                 f"- Build: {doc['provenance']['genome_build']}, strand: {doc['provenance']['strand']}" in block)
        return True
    attempt("R4A.provenance_legacy_unchanged", provenance_legacy_unchanged)

    def sample_report_fixture_validates():
        path = os.path.join(FIX, "findings.sample.json")
        errors, _ = validate_report.check(path, _load(os.path.join(FIX, "report.sample.json")))
        _require(f"sample report fixture invalid: {errors}", not errors)
        return True
    attempt("R4A.sample_report_fixture_validates", sample_report_fixture_validates)


# --- ticket 4A-2: mode-aware notice, caveat text, provenance line, validator
# rules R8-R10, registries (red at C1, green at C2) ---------------------------
TEMPLATE_NOTICE_TEXT = (
    "This report was generated by fixed templates on this machine from structured "
    "findings; no language model was used to write it. It is a research and curiosity "
    "tool, not medical advice or a diagnostic test."
)
OLD_RARE_PPV = ("Rare heterozygous array calls have low positive predictive value and warrant "
                "clinical-grade confirmation.")
NEW_RARE_PPV = ("Rare array calls can be inaccurate; a rare result should be confirmed by a "
                "clinical-grade test.")
TIER_KEYS = ("established", "replicated", "single study", "conflicting", "unknown")
# key phrase (present in the registry item, lower case) -> must appear in the docs
LIMITATION_KEYS = ("0.02%", "forward-strand", "small public panel", "no result is a diagnosis",
                   "clinical-grade test", "template-only narration", "no public array manifest",
                   "owner's aggregate judgment")
DOC_FILES = ("panel-curation.md", "owner-checkpoint.md")
STATE_PROSE = {
    "detected": "This entry was detected on the array.",
    "covered_reference": "The reference genotype was observed at this position.",
    "covered_nocall": "The array returned no call at this position.",
    "covered_uninterpretable": "The alleles at this position could not be interpreted.",
    "not_covered": "This marker was not measured by the array.",
    "not_assayable": "This locus cannot be assessed from array data.",
}


class _FakeChat:
    """Replace llm.chat for one block (no network); restores it on exit."""

    def __init__(self, reply):
        self.reply, self.calls = reply, 0

    def __enter__(self):
        self.orig = stage3_run.llm.chat

        def chat(**kwargs):
            self.calls += 1
            if isinstance(self.reply, Exception):
                raise self.reply
            return self.reply(kwargs) if callable(self.reply) else self.reply
        stage3_run.llm.chat = chat
        return self

    def __exit__(self, *exc):
        stage3_run.llm.chat = self.orig


def _main_run(doc, argv, reply=None):
    """Run stage3 main on a findings doc; returns (rc, markdown, ir, audit)."""
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "findings.json")
        with open(path, "w") as fh:
            json.dump(doc, fh)
        out = os.path.join(d, "report.md")
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                if reply is None:
                    rc = stage3_run.main([path] + argv + ["-o", out])
                else:
                    with _FakeChat(reply):
                        rc = stage3_run.main([path] + argv + ["-o", out])
        except SystemExit as exc:  # a stage3 abort is a gate failure, not a crashed run
            raise _Gate(f"stage3 main exited: {exc}") from None
        with open(out) as fh:
            markdown = fh.read()
        return rc, markdown, _load(os.path.join(d, "report.ir.json")), _load(os.path.join(d, "report.run.json"))


def _prose_for(doc, only=None):
    base, _fallback = stage3_run.build_skeleton(doc, "0" * 64)
    by_id = {f["finding_id"]: f for f in doc["findings"]}
    prose = {}
    for cl in stage3_run._state_claims(base):
        if cl["text"]:
            continue  # code-owned claim, not sent to the model (r152, G-3)
        if only is not None and cl["claim_id"] not in only:
            continue
        prose[cl["claim_id"]] = STATE_PROSE[by_id[cl["citations"][0]["finding_id"]]["state"]]
    return prose


def _validate_ir(doc, ir):
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "findings.json")
        with open(path, "w") as fh:
            json.dump(doc, fh)
        ir = dict(ir, findings_hash=stage3_run.sha256_file(path))
        errors, _ = validate_report.check(path, ir, findings=doc)
    return errors


def _mixed_doc():
    return _hdoc([
        _hf("f_000000000001", "rs9000001", "GENEA", "Condition one", "detected", "het", "carrier_status"),
        _hf("f_000000000002", "rs9000002", "GENEB", "Condition two", "detected", "hom_alt", "risk_association"),
        _hf("f_000000000003", "rs9000003", "GENEC", "Example trait one", "detected", "het", "trait"),
        _hf("f_000000000004", "rs9000004", "GENED", "Condition four", "not_covered", "unknown", "carrier_status"),
    ])


def _run_4a2_behavior(attempt):
    def notice_template_only_has_no_llm_claim():
        _require("TEMPLATE_NOTICE constant missing or wrong",
                 getattr(caveats, "TEMPLATE_NOTICE", None) == TEMPLATE_NOTICE_TEXT)
        docs = [_release_doc(n) for n in RELEASE_FIXTURES] + [_load(os.path.join(FIX, "findings.sample.json"))]
        for doc in docs:
            rc, markdown, ir, _audit = _main_run(doc, ["--template-only"])
            _require(f"template-only run exit {rc}", rc == 0)
            _require("template-only IR is not labeled template", ir.get("generated_by") == "template")
            got = _notice_line(markdown)
            _require(f"template-only notice wrong: {got!r}", got == TEMPLATE_NOTICE_TEXT)
            _require("template-only report still says it was synthesized by an external model",
                     "synthesized" not in markdown and "external language model" not in markdown)
        return True
    attempt("R4A.notice_template_only_has_no_llm_claim", notice_template_only_has_no_llm_claim)

    def fallback_after_model_failure_uses_template_notice():
        doc = _release_doc("raw.release.synthetic.txt")
        cases = [("skeleton request failure", ["--mode", "skeleton"], RuntimeError("connection refused")),
                 ("skeleton unparseable", ["--mode", "skeleton", "--attempts", "1"], "not json"),
                 ("full request failure", ["--mode", "full"], RuntimeError("connection refused")),
                 ("full unparseable", ["--mode", "full", "--attempts", "1"], "not json")]
        for label, argv, reply in cases:
            rc, markdown, ir, audit = _main_run(doc, argv, reply)
            _require(f"{label}: exit {rc}", rc == 0)
            if "request failure" in label:
                _require(f"{label}: not reported as a fallback", audit["used_fallback"] is True)
            _require(f"{label}: IR not labeled template", ir.get("generated_by") == "template")
            got = _notice_line(markdown)
            _require(f"{label}: notice wrong: {got!r}", got == TEMPLATE_NOTICE_TEXT)
        return True
    attempt("R4A.fallback_after_model_failure_uses_template_notice",
            fallback_after_model_failure_uses_template_notice)

    def skeleton_success_uses_model_notice():
        doc = _release_doc("raw.release.synthetic.states.txt")
        reply = json.dumps(_prose_for(doc))
        rc, markdown, ir, audit = _main_run(doc, ["--mode", "skeleton"], reply)
        _require(f"skeleton run exit {rc}", rc == 0)
        _require(f"skeleton run was not accepted: {audit}", audit["used_fallback"] is False)
        _require("no model prose was used", audit["prose_claims"] > 0)
        _require(f"accepted skeleton IR not labeled model: {ir.get('generated_by')!r}",
                 ir.get("generated_by") == "model")
        got = _notice_line(markdown)
        _require(f"model-path notice wrong: {got!r}", got == OLD_STANDING_NOTICE)
        _require("model-path report gained the registry sections",
                 "## Limitations" not in markdown and "## Evidence and sources" not in markdown)
        # one accepted sentence is enough to make the text model-written
        first = next(iter(_prose_for(doc)))
        rc, markdown, ir, audit = _main_run(doc, ["--mode", "skeleton"],
                                            json.dumps(_prose_for(doc, only={first})))
        _require("single accepted sentence did not label the report model",
                 ir.get("generated_by") == "model" and _notice_line(markdown) == OLD_STANDING_NOTICE)
        # model prose that fails validation is reverted; if every sentence is
        # reverted the final text is the template text again
        bad = {cid: "Entry 12345 was observed." for cid in _prose_for(doc)}
        rc, markdown, ir, audit = _main_run(doc, ["--mode", "skeleton"], json.dumps(bad))
        _require(f"all-reverted skeleton exit {rc}", rc == 0)
        _require(f"all-reverted skeleton still labeled {ir.get('generated_by')!r}",
                 ir.get("generated_by") == "template")
        _require("all-reverted skeleton kept the model notice", _notice_line(markdown) == TEMPLATE_NOTICE_TEXT)
        return True
    attempt("R4A.skeleton_success_uses_model_notice", skeleton_success_uses_model_notice)

    def skeleton_model_prose_not_subject_to_r8_r10():
        doc = _release_doc("raw.release.synthetic.states.txt")
        by_id = {f["finding_id"]: f for f in doc["findings"]}
        prose = _prose_for(doc)
        target = next(cid for cid, text in prose.items()
                      if by_id["f_" + cid[3:]]["state"] == "not_covered")
        prose[target] = "This entry is unavailable from the array."
        rc, markdown, ir, audit = _main_run(doc, ["--mode", "skeleton"], json.dumps(prose))
        text = _texts(ir)[target]
        _require(f"model sentence was rewritten or reverted: {text!r}",
                 text == "This entry is unavailable from the array.")
        _require("model-labeled report was not accepted", ir.get("generated_by") == "model")
        return True
    attempt("R4A.skeleton_model_prose_not_subject_to_r8_r10", skeleton_model_prose_not_subject_to_r8_r10)

    def full_mode_ir_never_labeled_template():
        doc = _release_doc("raw.release.synthetic.txt")
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "findings.json")
            with open(path, "w") as fh:
                json.dump(doc, fh)
            ir = stage3_run.template_ir(doc, stage3_run.sha256_file(path))
        # v0.6.0 RD-79: a model reply holds none of the reserved content that only code writes
        ir = importlib.import_module("test_report_content").strip_reserved(ir)
        ir["sections"] = [s for s in ir["sections"] if s["section_id"] != "s_summary"]
        ir["generated_by"] = "template"  # a model claiming the template label
        rc, markdown, out_ir, audit = _main_run(doc, ["--mode", "full", "--attempts", "1"], json.dumps(ir))
        _require(f"full-mode IR was not accepted: {audit}", audit["used_fallback"] is False)
        _require("accepted full-mode IR kept generated_by", "generated_by" not in out_ir)
        got = _notice_line(markdown)
        _require(f"full-mode notice wrong: {got!r}", got == OLD_STANDING_NOTICE)
        return True
    attempt("R4A.full_mode_ir_never_labeled_template", full_mode_ir_never_labeled_template)

    def rare_ppv_text():
        got = caveats.CAVEAT_REGISTRY["rare_ppv"]
        _require(f"rare_ppv text wrong: {got!r}", got == NEW_RARE_PPV)
        fs = [_hf("f_000000000001", "rs9000001", "GENEA", "Condition one", "detected", "hom_alt",
                  "carrier_status", rarity="rare")]
        doc = _hdoc(fs)
        ir, errors = _report(doc)
        _require(f"template IR invalid: {errors}", not errors)
        markdown = render(doc, ir)
        _require("rendered report lacks the new rare caveat", f"- {NEW_RARE_PPV}" in markdown)
        _require("rendered report still has the old rare caveat", "Rare heterozygous" not in markdown)
        return True
    attempt("R4A.rare_ppv_text", rare_ppv_text)

    def provenance_line_states_input_build():
        fs = _mixed_doc()["findings"]
        stated = _hdoc(fs)
        lines = render(stated, stage3_run.template_ir(stated, "0" * 64)).splitlines()
        i = lines.index(f"- Build: {stated['provenance']['genome_build']}, strand: {stated['provenance']['strand']}")
        _require(f"stated-build line wrong: {lines[i + 1]!r}",
                 lines[i + 1] == "- Input build: GRCh37 (stated in the file)")
        assumed = _hdoc(fs)
        assumed["provenance"].update(input_build="unknown", build_basis="not_stated")
        lines = render(assumed, stage3_run.template_ir(assumed, "0" * 64)).splitlines()
        i = lines.index("- Build: GRCh37, strand: forward")
        _require(f"assumed-build line wrong: {lines[i + 1]!r}",
                 lines[i + 1] == "- Input build: not stated in the file; assumed to match the panel (GRCh37)")
        for name, want in (("raw.release.synthetic.txt", "- Input build: GRCh37 (stated in the file)"),):
            doc = _release_doc(name)
            _require("release fixture provenance changed",
                     doc["provenance"]["build_basis"] == "file_statement")
            _require(f"{name}: no input build line",
                     want in render(doc, stage3_run.template_ir(doc, "0" * 64)).splitlines())
        legacy = _load(os.path.join(FIX, "findings.sample.json"))
        _require("legacy report gained an Input build line",
                 "Input build" not in render(legacy, _load(os.path.join(FIX, "report.sample.json"))))
        return True
    attempt("R4A.provenance_line_states_input_build", provenance_line_states_input_build)

    def validator_rejects_missing_coverage_summary():
        doc = _mixed_doc()
        ir, errors = _report(doc)
        _require(f"pristine template IR invalid: {errors}", not errors)
        _require("template IR not labeled template", ir.get("generated_by") == "template")
        for label, mutate in (
                ("Summary section removed", lambda i: i.update(
                    sections=[s for s in i["sections"] if s["section_id"] != "s_summary"])),
                ("Summary section emptied", lambda i: _section(i, "s_summary").update(claims=[]))):
            bad = json.loads(json.dumps(ir))
            mutate(bad)
            codes = [c for c, _m in _validate_ir(doc, bad)]
            _require(f"{label}: R8 not raised ({codes})", "R8" in codes)
        return True
    attempt("R4A.validator_rejects_missing_coverage_summary", validator_rejects_missing_coverage_summary)

    def validator_rejects_mixed_result_type_section():
        doc = _mixed_doc()
        ir, errors = _report(doc)
        _require(f"pristine template IR invalid: {errors}", not errors)
        bad = importlib.import_module("test_report_content").strip_reserved(ir)
        moved = _section(bad, "s_traits")["claims"].pop()
        _section(bad, "s_carrier_status")["claims"].append(moved)
        errors = _validate_ir(doc, bad)
        _require(f"R9 not raised: {errors}", any(c == "R9" for c, _m in errors))
        _require(f"unexpected extra errors: {errors}", all(c == "R9" for c, _m in errors))
        return True
    attempt("R4A.validator_rejects_mixed_result_type_section", validator_rejects_mixed_result_type_section)

    def validator_not_covered_keeps_phrase():
        doc = _mixed_doc()
        ir, errors = _report(doc)
        _require(f"pristine template IR invalid: {errors}", not errors)
        bad = json.loads(json.dumps(ir))
        claim = next(cl for _s, cl in _claims(bad, "s_carrier_status") if cl["claim_id"].endswith("000000000004"))
        _require("not_covered claim lacks 'not measured'", "not measured" in claim["text"])
        claim["text"] = "Condition four (GENED): this entry is unavailable on this array."
        errors = _validate_ir(doc, bad)
        _require(f"R10 not raised: {errors}", any(c == "R10" for c, _m in errors))
        # a not_covered anchor in the Summary must not trip R10 on a pristine report
        first_missing = _hdoc([
            _hf("f_000000000001", "rs9000001", "GENEA", "Condition one", "not_covered", "unknown", "carrier_status"),
            _hf("f_000000000002", "rs9000002", "GENEB", "Condition two", "detected", "het", "risk_association")])
        _ir, errors = _report(first_missing)
        _require(f"pristine report with a not_covered anchor invalid: {errors}", not errors)
        return True
    attempt("R4A.validator_not_covered_keeps_phrase", validator_not_covered_keeps_phrase)

    def legacy_and_model_reports_still_validate():
        errors, _ = validate_report.check(os.path.join(FIX, "findings.sample.json"),
                                          _load(os.path.join(FIX, "report.sample.json")))
        _require(f"sample report fixture invalid: {errors}", not errors)
        doc = _mixed_doc()
        ir, _errors = _report(doc)
        model = importlib.import_module("test_report_content").strip_reserved(ir)
        model["sections"] = [s for s in model["sections"] if s["section_id"] != "s_summary"]
        moved = _section(model, "s_traits")["claims"].pop()
        _section(model, "s_carrier_status")["claims"].append(moved)
        _claim = next(cl for _s, cl in _claims(model, "s_carrier_status") if cl["claim_id"].endswith("000000000004"))
        _claim["text"] = "Condition four (GENED): this entry is unavailable on this array."
        for label, value in (("model", "model"), ("absent", None)):
            candidate = dict(model)
            candidate.pop("generated_by", None)
            if value is not None:
                candidate["generated_by"] = value
            errors = _validate_ir(doc, candidate)
            _require(f"generated_by={label}: model-shaped IR rejected: {errors}", not errors)
        legacy = _load(os.path.join(FIX, "findings.sample.json"))
        lir, errors = _report(legacy)
        _require(f"legacy template IR invalid: {errors}", not errors)
        _require("legacy template IR not labeled template", lir.get("generated_by") == "template")
        return True
    attempt("R4A.legacy_and_model_reports_still_validate", legacy_and_model_reports_still_validate)

    def limitations_section_present():
        limitations = getattr(caveats, "LIMITATIONS", None)
        _require("caveats.LIMITATIONS missing", isinstance(limitations, list) and len(limitations) == 8)
        for name in RELEASE_FIXTURES:
            doc = _release_doc(name)
            markdown = render(doc, stage3_run.template_ir(doc, "0" * 64))
            headings = [l for l in markdown.splitlines() if l.startswith("## ")]
            _require(f"{name}: last sections are {headings[-2:]}",
                     headings[-2:] == ["## Evidence and sources", "## Limitations"])
            tail = markdown[markdown.index("## Limitations"):]
            for item in limitations:
                _require(f"{name}: limitation not rendered: {item!r}", f"- {item}" in tail)
        # only a template-generated release-format report gets them
        legacy = _load(os.path.join(FIX, "findings.sample.json"))
        legacy_md = render(legacy, stage3_run.template_ir(legacy, "0" * 64))
        _require("legacy template report gained the registry sections",
                 "## Limitations" not in legacy_md and "## Evidence and sources" not in legacy_md)
        doc = _release_doc("raw.release.synthetic.txt")
        model_ir = dict(stage3_run.template_ir(doc, "0" * 64), generated_by="model")
        model_md = render(doc, model_ir)
        _require("model report gained the registry sections",
                 "## Limitations" not in model_md and "## Evidence and sources" not in model_md)
        return True
    attempt("R4A.limitations_section_present", limitations_section_present)

    def tier_definitions_present():
        tiers = getattr(caveats, "TIER_DEFINITIONS", None)
        _require("caveats.TIER_DEFINITIONS missing", isinstance(tiers, dict))
        _require(f"tier keys wrong: {sorted(tiers)}", sorted(tiers) == sorted(TIER_KEYS))
        replicated = tiers["replicated"]
        for phrase in ("two review stars", "two or more matching GWAS",
                       "does not by itself mean independent replication studies"):
            _require(f"replicated definition lacks {phrase!r}", phrase in replicated)
        for key in TIER_KEYS:
            _require(f"definition for {key!r} is empty", isinstance(tiers[key], str) and tiers[key].strip())
        # the registry tier words are the words the claims use
        for word in stage3_run.TIER_WORDS.values():
            _require(f"claim tier word {word!r} has no definition",
                     word in tiers or word == "none")
        doc = _release_doc("raw.release.synthetic.txt")
        markdown = render(doc, stage3_run.template_ir(doc, "0" * 64))
        section = markdown[markdown.index("## Evidence and sources"):markdown.index("## Limitations")]
        for key in TIER_KEYS:
            _require(f"{key!r} definition not rendered", tiers[key] in section)
        _require("Evidence and sources section carries claims or citations", "[f_" not in section)
        return True
    attempt("R4A.tier_definitions_present", tier_definitions_present)

    def limitations_agree_with_docs():
        limitations = getattr(caveats, "LIMITATIONS", None)
        _require("caveats.LIMITATIONS missing", isinstance(limitations, list) and limitations)
        docs = ""
        for name in DOC_FILES:
            with open(os.path.join(ROOT, "docs", name)) as fh:
                docs += " " + fh.read()
        docs = " ".join(docs.lower().split())
        for item in limitations:
            hits = [k for k in LIMITATION_KEYS if k in item.lower()]
            _require(f"limitation has no key phrase: {item!r}", len(hits) == 1)
            _require(f"key phrase {hits[0]!r} not found in the docs", hits[0] in docs)
        for key in LIMITATION_KEYS:
            _require(f"key phrase {key!r} matches {sum(key in i.lower() for i in limitations)} items",
                     sum(key in i.lower() for i in limitations) == 1)
        return True
    attempt("R4A.limitations_agree_with_docs", limitations_agree_with_docs)

    def covered_reference_wording():
        for result_type, section_id in (("carrier_status", "s_carrier_status"),
                                        ("risk_association", "s_associations"),
                                        ("trait", "s_traits")):
            finding = _hf("f_000000000001", "rs9000001", "GENEA", "Condition one",
                          "covered_reference", "hom_ref", result_type)
            ir, errors = _report(_hdoc([finding]))
            _require(f"{result_type}: unexpected validation errors: {errors}", not errors)
            texts = list(_texts(ir, section_id).values())
            _require(f"{result_type}: no claim in {section_id}", len(texts) == 1)
            text = texts[0]
            _require(f"{result_type}: reference claim must say the effect allele was not found "
                     f"in the genotype: {text!r}",
                     "the effect allele was not found in the genotype" in text)
            for word in ("variant", "absent", "negative", "ruled out"):
                _require(f"{result_type}: reference claim must not say {word!r}: {text!r}",
                         word not in text.lower())
        return True
    attempt("R4A.covered_reference_wording", covered_reference_wording)

    def limitations_trait_statement_matches_docs():
        limitations = getattr(caveats, "LIMITATIONS", None)
        _require("caveats.LIMITATIONS missing", isinstance(limitations, list) and limitations)
        phrases = ("small public panel", "the summary counts its markers by kind")
        items = [i for i in limitations if "small public panel" in i.lower()]
        _require(f"{len(items)} limitation items state the panel contents", len(items) == 1)
        for phrase in phrases:
            _require(f"panel limitation lacks {phrase!r}: {items[0]!r}", phrase in items[0].lower())
        docs = ""
        for name in DOC_FILES:
            with open(os.path.join(ROOT, "docs", name)) as fh:
                docs += " " + fh.read()
        docs = " ".join(docs.lower().split())
        for phrase in phrases[:1]:
            _require(f"docs lack {phrase!r}", phrase in docs)
        return True
    attempt("R4A.limitations_trait_statement_matches_docs", limitations_trait_statement_matches_docs)

    def schema_accepts_generated_by():
        try:
            import jsonschema
        except ImportError:
            return True  # schema checks run only where jsonschema is installed
        with open(os.path.join(ROOT, "schema", "report_ir.schema.json")) as fh:
            schema = json.load(fh)
        props = schema["properties"]
        _require(f"generated_by property wrong: {props.get('generated_by')}",
                 props.get("generated_by", {}).get("enum") == ["template", "model"])
        _require("generated_by became required", "generated_by" not in schema["required"])
        validator = jsonschema.Draft202012Validator(schema)
        base = _load(os.path.join(FIX, "report.sample.json"))
        _require("existing IR without generated_by rejected", not list(validator.iter_errors(base)))
        for value in ("template", "model"):
            errs = list(validator.iter_errors(dict(base, generated_by=value)))
            _require(f"generated_by={value!r} rejected: {[e.message for e in errs]}", not errs)
        _require("generated_by='other' accepted",
                 bool(list(validator.iter_errors(dict(base, generated_by="other")))))
        return True
    attempt("R4A.schema_accepts_generated_by", schema_accepts_generated_by)


# ---------------------------------------------------------------------------
# R83: header-derived values in a real-format file must survive the validator
# ---------------------------------------------------------------------------

R83_OUTPUTS = ("findings.json", "report.md", "report.ir.json", "report.run.json")
R83_BUILD_LINE = "#using human reference build {} coordinates."
# (array version, converter version, text after "human reference build")
R83_HEADERS = (
    ("V1.0", "V1.0", "37.1"),
    ("V2.0", "V1.0", "37.1"),
    ("V2.0", "V2.0", "37.1"),
    ("V10.0", "V1.0", "37.1"),
    ("V2.10", "V2.0", "37"),
    ("V2.0.1", "V10.0.1", "37.1 coordinates, converted from an earlier release"),
    ("V2.0-rc1", "V1.0", "37.1"),
    ("V2.0 (beta)", "V1.0", "37"),
    ("TESTARRAY2.0", "TESTCONVERTER-1", "37.1"),
    ("2.0", "1.0", "37.1"),
    ("TESTARRAY-1", "TESTCONVERTER-1", "37.1"),
)
R83_RAW_FIXTURES = ("raw.release.synthetic.txt", "raw.release.synthetic.states.txt", "raw.sex.txt")


def _r83_raw(directory, fixture, array_version, converter_version, build):
    """Derive a raw file from a synthetic fixture with different header values."""
    lines = []
    with open(os.path.join(FIX, fixture)) as fh:
        for line in fh.read().splitlines():
            if line.startswith("#") and "array version:" in line:
                line = line.split("array version:", 1)[0] + f"array version: {array_version}"
            elif line.startswith("#") and "converter version:" in line:
                line = line.split("converter version:", 1)[0] + f"converter version: {converter_version}"
            elif line.startswith("#") and "human reference build" in line:
                line = R83_BUILD_LINE.format(build)
            lines.append(line)
    path = os.path.join(directory, "raw.txt")
    with open(path, "w") as fh:
        fh.write("\n".join(lines) + "\n")
    return path


def _r83_cli(argv):
    """Run snp_insights.cli.main(argv); returns (exit code, stdout, stderr)."""
    import snp_insights.cli as cli
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = cli.main(argv)
        except SystemExit as exc:
            code = exc.code if isinstance(exc.code, int) else (0 if exc.code is None else 1)
            if isinstance(exc.code, str):
                err.write(exc.code + "\n")
    return code, out.getvalue(), err.getvalue()


def _r83_ir_errors(findings_path, ir_path):
    errors, _ = validate_report.check(findings_path, _load(ir_path), findings=_load(findings_path))
    return errors


def _r83_broken_template(findings, findings_hash):
    """A template report that carries an invented number (a deliberate defect)."""
    ir = _R83_REAL_TEMPLATE(findings, findings_hash)
    for sec in ir["sections"]:
        for claim in sec["claims"]:
            if claim["claim_id"] == "cl_summary_coverage":
                claim["text"] = "The array covers 42% of the genome."
    return ir


_R83_REAL_TEMPLATE = stage3_run.template_ir


class _R83BrokenTemplate:
    """Make stage3's template_ir return a report that fails validation."""

    def __enter__(self):
        stage3_run.template_ir = _r83_broken_template
        return self

    def __exit__(self, *exc):
        stage3_run.template_ir = _R83_REAL_TEMPLATE


def _run_r83(attempt):
    def check_run(raw, directory):
        out_dir = os.path.join(directory, "out")
        code, _out, err = _r83_cli(["run", raw, RELEASE_PANEL, "--out-dir", out_dir, "--template-only"])
        _require(f"run --template-only exit {code}; stderr {err.strip()[:300]!r}", code == 0)
        for name in R83_OUTPUTS:
            _require(f"run --template-only did not write {name}", os.path.isfile(os.path.join(out_dir, name)))
        errors = _r83_ir_errors(os.path.join(out_dir, "findings.json"), os.path.join(out_dir, "report.ir.json"))
        _require(f"run template report fails its validator: {errors[:2]}", not errors)

    def check_narrate(raw, directory):
        findings = os.path.join(directory, "findings.json")
        code, _out, err = _r83_cli(["annotate", raw, RELEASE_PANEL, "-o", findings])
        _require(f"annotate exit {code}; stderr {err.strip()[:300]!r}", code == 0)
        report = os.path.join(directory, "report.md")
        code, _out, err = _r83_cli(["narrate", findings, "--template-only", "-o", report])
        _require(f"narrate --template-only exit {code}; stderr {err.strip()[:300]!r}", code == 0)
        for name in R83_OUTPUTS[1:]:
            _require(f"narrate --template-only did not write {name}", os.path.isfile(os.path.join(directory, name)))
        errors = _r83_ir_errors(findings, os.path.join(directory, "report.ir.json"))
        _require(f"narrate template report fails its validator: {errors[:2]}", not errors)

    def run_template_only_real_headers():
        for fixture in R83_RAW_FIXTURES:
            for version, converter, build in R83_HEADERS:
                with tempfile.TemporaryDirectory() as d:
                    try:
                        check_run(_r83_raw(d, fixture, version, converter, build), d)
                    except _Gate as exc:
                        raise _Gate(f"{fixture} version={version!r} converter={converter!r} "
                                    f"build={build!r}: {exc}") from None
        return True
    attempt("R83.run_template_only_real_headers", run_template_only_real_headers)

    def narrate_template_only_real_headers():
        for fixture in R83_RAW_FIXTURES:
            for version, converter, build in R83_HEADERS:
                with tempfile.TemporaryDirectory() as d:
                    try:
                        check_narrate(_r83_raw(d, fixture, version, converter, build), d)
                    except _Gate as exc:
                        raise _Gate(f"{fixture} version={version!r} converter={converter!r} "
                                    f"build={build!r}: {exc}") from None
        return True
    attempt("R83.narrate_template_only_real_headers", narrate_template_only_real_headers)

    def numbers_in_version_tokens():
        n = validate_report.numbers_in
        _require("V2.0 sentence yields a stray 0",
                 n("This report reads array version V2.0 against build GRCh37.") == ["2"])
        _require("V2.0 at the end of a sentence", n("This report reads array version V2.0.") == ["2"])
        _require("V2.10 keeps its minor part", n("version V2.10 here") == ["2.1"])
        _require("V10.0 keeps its major part", n("version V10.0 here") == ["10"])
        _require("a gene symbol is still not a number", n("The BRCA1 gene and TP53 were examined.") == [])
        _require("a gene symbol at a sentence end is still not a number", n("It lies in BRCA1.") == [])
        _require("an invented percentage is still a number", n("The array covers 42% of it.") == ["42"])
        return True
    attempt("R83.numbers_in_version_tokens", numbers_in_version_tokens)

    def invented_numbers_and_versions_still_rejected():
        with tempfile.TemporaryDirectory() as d:
            raw = _r83_raw(d, "raw.release.synthetic.txt", "V2.0", "V1.0", "37.1")
            doc = annotate.build_findings(raw, _load(RELEASE_PANEL), annotate.load_aliases(ALIASES))
        base = stage3_run.template_ir(doc, "0" * 64)

        def with_text(ir, claim_id, text):
            ir = json.loads(json.dumps(ir))
            for sec in ir["sections"]:
                for claim in sec["claims"]:
                    if claim["claim_id"] == claim_id:
                        claim["text"] = text
            return ir

        def r1(ir, document=doc):
            return [m for c, m in _validate_ir(document, ir) if c == "R1"]

        _require("the V2.0 summary of a V2.0 file was rejected", r1(base) == [])
        _require("an invented percentage was accepted",
                 any("'42'" in m for m in r1(with_text(
                     base, "cl_summary_coverage", "The array covers 42% of the genome."))))
        _require("a different version was accepted",
                 r1(with_text(base, "cl_summary_input",
                              "This report reads array version V3.0 against build GRCh37.")))
        _require("a longer minor version was accepted",
                 r1(with_text(base, "cl_summary_input",
                              "This report reads array version V2.10 against build GRCh37.")))
        other = json.loads(json.dumps(doc))
        for f in other["findings"]:
            f["coverage"]["source"] = "AncestryDNA V3.0 file manifest"
        _require("a version absent from the cited field was accepted",
                 r1(base, other))
        return True
    attempt("R83.invented_numbers_and_versions_still_rejected", invented_numbers_and_versions_still_rejected)

    def broken_template_prints_violations():
        with tempfile.TemporaryDirectory() as d:
            raw = _r83_raw(d, "raw.release.synthetic.txt", "V2.0", "V1.0", "37.1")
            findings = os.path.join(d, "findings.json")
            code, _out, _err = _r83_cli(["annotate", raw, RELEASE_PANEL, "-o", findings])
            _require("annotate for the broken-template gate failed", code == 0)
            with _R83BrokenTemplate():
                out_dir = os.path.join(d, "out")
                code, _out, err = _r83_cli(["run", raw, RELEASE_PANEL, "--out-dir", out_dir, "--template-only"])
                _require(f"run exit {code}, want 1", code == 1)
                _require("run printed no violation code", "R1" in err)
                _require("run printed no claim id", "cl_summary_coverage" in err)
                _require("run printed no violation message", "number '42' not found" in err)
                _require("run lost the header line", "template IR failed validation (bug)" in err)
                _require("run wrote a report anyway", not os.path.exists(os.path.join(out_dir, "report.md")))
                report = os.path.join(d, "narrate.md")
                code, _out, err = _r83_cli(["narrate", findings, "--template-only", "-o", report])
                _require(f"narrate exit {code}, want 1", code == 1)
                _require("narrate printed no violation code", "R1" in err)
                _require("narrate printed no violation message", "number '42' not found" in err)
                _require("narrate wrote a report anyway", not os.path.exists(report))
        return True
    attempt("R83.broken_template_prints_violations", broken_template_prints_violations)

    def fallback_paths_print_violations():
        doc = _release_doc("raw.release.synthetic.txt")
        for mode in ("skeleton", "full"):
            with tempfile.TemporaryDirectory() as d:
                path = os.path.join(d, "findings.json")
                with open(path, "w") as fh:
                    json.dump(doc, fh)
                err, exit_value = io.StringIO(), None
                with _R83BrokenTemplate(), _FakeChat("not json"), \
                        contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                    try:
                        stage3_run.main([path, "--mode", mode, "--attempts", "1",
                                         "-o", os.path.join(d, "report.md")])
                    except SystemExit as exc:
                        exit_value = exc.code
                _require(f"{mode}: no abort when the template fallback is invalid",
                         exit_value == "template IR failed validation (bug)")
                _require(f"{mode}: printed no violation code", "R1" in err.getvalue())
                _require(f"{mode}: printed no violation message", "number '42' not found" in err.getvalue())
                _require(f"{mode}: wrote a report anyway", not os.path.exists(os.path.join(d, "report.md")))
        return True
    attempt("R83.fallback_paths_print_violations", fallback_paths_print_violations)

    def violation_list_is_capped():
        doc = _release_doc("raw.release.synthetic.txt")
        many = [("R1", "x" * 1000)] * 25
        orig = stage3_run.validate_report.check
        stage3_run.validate_report.check = lambda *a, **k: (many, [])
        try:
            with tempfile.TemporaryDirectory() as d:
                path = os.path.join(d, "findings.json")
                with open(path, "w") as fh:
                    json.dump(doc, fh)
                err = io.StringIO()
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                    rc = stage3_run.main([path, "--template-only", "-o", os.path.join(d, "report.md")])
        finally:
            stage3_run.validate_report.check = orig
        lines = err.getvalue().splitlines()
        _require(f"exit {rc}, want 1", rc == 1)
        shown = [ln for ln in lines if ln.startswith("  R1: ")]
        _require(f"{len(shown)} violations shown, want 20", len(shown) == 20)
        _require("a long message was not truncated", all(len(ln) <= len("  R1: ") + 300 for ln in shown))
        _require("the omitted count is missing", "  ... and 5 more" in lines)
        return True
    attempt("R83.violation_list_is_capped", violation_list_is_capped)


# S3-A (owner decisions D-2(a), D-3, D-4, D-5 on r103): a trait's tier never comes
# from ClinVar, the trait association sentence, and the rare-call caveat for a
# composite pathogenic record.
S3A_CLINVAR = {"significance": "Pathogenic", "review_stars": 2,
               "review_status_text": "criteria provided, multiple submitters, no conflicts"}
S3A_DIRECTION_WORDS = ("lower", "higher", "increase", "decrease", "raise", "reduce", "elevat",
                       "protect", "risk of", "more likely", "less likely")


def _s3a_trait_sentence(label):
    return (f"This is a statistical association with {label} in published studies; it is not a "
            f"measurement of {label} and not a diagnosis.")


def _s3a_release_trait(doc):
    traits = [f for f in doc["findings"] if f.get("result_type") == "trait" and f.get("rsid") == "rs11591147"]
    _require(f"want one trait finding in the release fixture, got {len(traits)}", len(traits) == 1)
    return traits[0]


def _s3a_rare_variant(rsid, significance):
    # effect allele = panel alternate, so release rarity is rarity_class(gnomad_af)
    v = _variant(rsid, "G", "A", "A", "carrier_status", condition="Condition one",
                 clinvar={**S3A_CLINVAR, "significance": significance})
    v["gnomad_af"] = 0.0001
    return v


def _run_s3a(attempt):
    def trait_tier_not_from_clinvar():
        pcsk9 = _s3a_release_trait(_release_doc("raw.release.synthetic.txt"))
        _require("release trait has no ClinVar block (test premise)", pcsk9["evidence"]["clinvar"])
        text = stage3_run.readable_claim(pcsk9)["text"]
        _require(f"trait tier attributed to ClinVar: {text}", "ClinVar" not in text)
        _require(f"trait tier not attributed to GWAS: {text}",
                 "Evidence tier: replicated, from the GWAS Catalog association count." in text)
        return True
    attempt("S3A.trait_tier_not_from_clinvar", trait_tier_not_from_clinvar)

    def trait_claim_no_clinvar_significance():
        pcsk9 = _s3a_release_trait(_release_doc("raw.release.synthetic.txt"))
        text = stage3_run.readable_claim(pcsk9)["text"].lower()
        for word in ("benign", "pathogenic", "review star", "review level", "clinvar"):
            _require(f"trait claim prints {word!r}: {text}", word not in text)
        return True
    attempt("S3A.trait_claim_no_clinvar_significance", trait_claim_no_clinvar_significance)

    def trait_claim_cites_no_clinvar_field():
        pcsk9 = _s3a_release_trait(_release_doc("raw.release.synthetic.txt"))
        paths = [c["field_path"] for c in stage3_run.readable_claim(pcsk9)["citations"]]
        _require(f"trait claim cites ClinVar: {paths}",
                 not any(p.startswith("evidence.clinvar") for p in paths))
        _require(f"trait claim does not cite its tier: {paths}", "evidence.association" in paths)
        return True
    attempt("S3A.trait_claim_cites_no_clinvar_field", trait_claim_cites_no_clinvar_field)

    def trait_pathogenic_record_not_printed():
        # hand-built: no `category` key, one-star and two-star Pathogenic records
        for stars in (1, 2, 4):
            f = _hf("f_000000000001", "rs9000001", "GENEA", "Example trait one", "detected", "het",
                    "trait", association="replicated", clinvar={**S3A_CLINVAR, "review_stars": stars})
            ir, errors = _report(_hdoc([f]))
            _require(f"unexpected validation errors: {errors}", not errors)
            texts = _texts(ir, "s_traits")
            _require("trait section has no claim", len(texts) == 1)
            text = next(iter(texts.values()))
            _require(f"{stars} stars: trait prints a ClinVar record: {text}",
                     "pathogenic" not in text.lower() and "ClinVar" not in text)
            _require(f"{stars} stars: trait tier not from GWAS: {text}",
                     "from the GWAS Catalog association count" in text)
            cites = [c["field_path"] for _s, cl in _claims(ir, "s_traits") for c in cl["citations"]]
            _require(f"{stars} stars: trait cites ClinVar: {cites}",
                     not any(p.startswith("evidence.clinvar") for p in cites))
        return True
    attempt("S3A.trait_pathogenic_record_not_printed", trait_pathogenic_record_not_printed)

    def trait_unknown_tier_no_clinvar():
        for association in ("unknown", None):
            f = _hf("f_000000000001", "rs9000001", "GENEA", "Example trait one", "detected", "het",
                    "trait", association=association, clinvar=S3A_CLINVAR)
            text = stage3_run.readable_claim(f)["text"]
            _require(f"{association}: unknown tier sentence: {text}",
                     text.count("No evidence tier is recorded for this marker.") == 1)
            _require(f"{association}: ClinVar printed: {text}", "ClinVar" not in text)
        return True
    attempt("S3A.trait_unknown_tier_no_clinvar", trait_unknown_tier_no_clinvar)

    def skeleton_item_trait_has_no_clinvar():
        f_trait = _hf("f_000000000001", "rs9000001", "GENEA", "Example trait one", "detected", "het",
                      "trait", clinvar=S3A_CLINVAR)
        f_carrier = _hf("f_000000000002", "rs9000002", "GENEB", "Condition two", "detected", "het",
                        "carrier_status", clinvar=S3A_CLINVAR)
        for doc in (_release_doc("raw.release.synthetic.txt"), _hdoc([f_trait, f_carrier])):
            ir, _ = stage3_run.build_skeleton(doc, "0" * 64)
            msgs = stage3_run.skeleton_prompt(doc, ir, "0" * 64)
            items = json.loads(msgs[1]["content"].split("\n")[-1])["claims"]
            by_rsid = {f["rsid"]: f for f in doc["findings"]}
            trait_items = [i for i in items if by_rsid[i["rsid"]].get("result_type") == "trait"]
            other_items = [i for i in items if by_rsid[i["rsid"]].get("result_type") != "trait"
                           and by_rsid[i["rsid"]]["evidence"].get("clinvar")]
            _require("no trait item in the skeleton prompt", trait_items)
            _require("no ClinVar-backed health item in the skeleton prompt", other_items)
            for i in trait_items:
                _require(f"trait skeleton item carries ClinVar: {i}", i["clinvar"] is None)
                _require(f"trait skeleton item lost its tier: {i}",
                         i["association"] == by_rsid[i["rsid"]]["evidence"]["association"])
            for i in other_items:
                _require(f"health skeleton item lost its ClinVar block: {i}",
                         i["clinvar"] == by_rsid[i["rsid"]]["evidence"]["clinvar"])
            _require("prompt text names the trait's ClinVar significance",
                     "Benign/Likely benign" not in msgs[1]["content"])
        return True
    attempt("S3A.skeleton_item_trait_has_no_clinvar", skeleton_item_trait_has_no_clinvar)

    def release_fixtures_traits_section_has_no_clinvar():
        seen = 0
        for name in RELEASE_FIXTURES:
            doc = _release_doc(name)
            ir, errors = _report(doc)
            _require(f"{name}: unexpected validation errors: {errors}", not errors)
            for _sec, cl in _claims(ir, "s_traits"):
                seen += 1
                low = cl["text"].lower()
                _require(f"{name}: traits claim prints ClinVar: {cl['text']}",
                         "clinvar" not in low and "benign" not in low and "review star" not in low)
                _require(f"{name}: traits claim cites ClinVar: {cl['citations']}",
                         not any(c["field_path"].startswith("evidence.clinvar") for c in cl["citations"]))
            md = render(doc, ir)
            start = md.index("## Traits")
            end = md.find("\n## ", start + 1)
            traits_md = md[start:end if end != -1 else len(md)]
            _require(f"{name}: rendered Traits section prints ClinVar text",
                     "Benign/Likely benign" not in traits_md and "evidence.clinvar" not in traits_md)
        _require("no traits claim in the release fixtures", seen >= 2)
        return True
    attempt("S3A.release_fixtures_traits_section_has_no_clinvar",
            release_fixtures_traits_section_has_no_clinvar)

    def carrier_tier_still_from_clinvar():
        # characterization: health lines keep the ClinVar review-level clause and citations
        doc = _release_doc("raw.release.synthetic.txt")
        health = [f for f in doc["findings"] if f["state"] == "detected"
                  and f.get("result_type") in ("carrier_status", "risk_association")]
        _require("no detected health finding", len(health) >= 2)
        for f in health:
            cl = stage3_run.readable_claim(f)
            cv = f["evidence"]["clinvar"]
            _require(f"{f['rsid']}: tier not from ClinVar: {cl['text']}",
                     "from ClinVar's review level: ClinVar lists this record as "
                     f"{cv['significance']} with two review stars" in cl["text"])
            paths = [c["field_path"] for c in cl["citations"]]
            _require(f"{f['rsid']}: ClinVar citations missing: {paths}",
                     paths[-3:] == ["evidence.clinvar.significance", "evidence.clinvar.review_stars",
                                    "evidence.clinvar.review_status_text"])
        hfe = next(f for f in health if f["rsid"] == "rs1800562")
        _require("HFE carrier line changed", stage3_run.readable_claim(hfe)["text"] == (
            "Hereditary hemochromatosis (HFE): one copy of the effect allele A was detected (carrier "
            "status for Hereditary hemochromatosis; one copy is not the condition itself). Evidence "
            "tier: replicated, from ClinVar's review level: ClinVar lists this record as Pathogenic "
            "with two review stars (criteria provided, multiple submitters, no conflicts); this is a "
            "review level, not a count of independent studies."))
        return True
    attempt("S3A.carrier_tier_still_from_clinvar", carrier_tier_still_from_clinvar)

    def rare_ppv_for_composite_pathogenic():
        rows = [("rs9100001", "1", 1000, "G", "A"), ("rs9100002", "1", 1000, "A", "A"),
                ("rs9100003", "1", 1000, "G", "A"), ("rs9100004", "1", 1000, "G", "A"),
                ("rs9100005", "1", 1000, "G", "A"), ("rs9100006", "1", 1000, "G", "G"),
                ("rs9100007", "1", 1000, "G", "A")]
        common = _s3a_rare_variant("rs9100007", "Pathogenic/Likely pathogenic")
        common["gnomad_af"] = 0.2
        variants = [_s3a_rare_variant("rs9100001", "Pathogenic/Likely pathogenic"),
                    _s3a_rare_variant("rs9100002", "Pathogenic/Likely pathogenic"),
                    _s3a_rare_variant("rs9100003", "Pathogenic"),
                    _s3a_rare_variant("rs9100004", "Likely pathogenic"),
                    _s3a_rare_variant("rs9100005", "Benign/Likely benign"),
                    _s3a_rare_variant("rs9100006", "Pathogenic/Likely pathogenic"),
                    common]
        for i, v in enumerate(variants):
            v["position"] = 1000 + i
        rows = [(r[0], r[1], 1000 + i, r[3], r[4]) for i, r in enumerate(rows)]
        doc = _doc_from(rows, variants)
        by = {f["rsid"]: f for f in doc["findings"]}
        note = caveats.CAVEAT_REGISTRY["rare_ppv"]
        want = {"rs9100001": True, "rs9100002": True, "rs9100003": True, "rs9100004": True,
                "rs9100005": False, "rs9100006": False, "rs9100007": False}
        for rsid, expect in want.items():
            f = by[rsid]
            rel = f["confidence"]["array_reliability"]
            got = rel["ppv_note"] == note and note in f["caveats"]
            _require(f"{rsid} ({f['state']}, {rel['rarity_class']}, "
                     f"{f['evidence']['clinvar']['significance']}): rare_ppv {got}, want {expect}",
                     got == expect and (expect or (rel["ppv_note"] is None and note not in f["caveats"])))
        _require("rs9100001 is not a rare het (test premise)",
                 by["rs9100001"]["call"]["zygosity"] == "het"
                 and by["rs9100001"]["confidence"]["array_reliability"]["rarity_class"] in ("rare", "ultra_rare"))
        _require("rs9100002 is not a rare hom_alt (test premise)", by["rs9100002"]["call"]["zygosity"] == "hom_alt")
        # the release fixture's rare GRHPR het ("Pathogenic/Likely pathogenic") gets the caveat
        grhpr = next(f for f in _release_doc("raw.release.synthetic.txt")["findings"]
                     if f["rsid"] == "rs180177314")
        _require("GRHPR premise", grhpr["state"] == "detected" and grhpr["call"]["zygosity"] == "het")
        _require("GRHPR rare het lacks the rare-call caveat",
                 grhpr["confidence"]["array_reliability"]["ppv_note"] == note and note in grhpr["caveats"])
        return True
    attempt("S3A.rare_ppv_for_composite_pathogenic", rare_ppv_for_composite_pathogenic)

    def trait_association_sentence():
        for label in ("Example trait one", "Another trait two"):
            f = _hf("f_000000000001", "rs9000001", "GENEA", label, "detected", "het", "trait")
            for zygosity in ("het", "hom_alt", "unknown"):
                f["call"]["zygosity"] = zygosity
                text = stage3_run.readable_claim(f)["text"]
                _require(f"trait sentence wrong: {text}", text.endswith(" " + _s3a_trait_sentence(label)))
                _require(f"old trait sentence kept: {text}", "does not diagnose the condition" not in text)
        pcsk9 = _s3a_release_trait(_release_doc("raw.release.synthetic.txt"))
        text = stage3_run.readable_claim(pcsk9)["text"]
        _require(f"PCSK9 line wrong: {text}", text == (
            "LDL cholesterol levels (PCSK9): one copy of the effect allele T was detected. Evidence "
            "tier: replicated, from the GWAS Catalog association count. This is a statistical "
            "association with LDL cholesterol levels in published studies; it is not a measurement "
            "of LDL cholesterol levels and not a diagnosis."))
        risk = _hf("f_000000000002", "rs9000002", "GENEB", "Condition one", "detected", "het",
                   "risk_association")
        risk_text = stage3_run.readable_claim(risk)["text"]
        _require(f"risk sentence changed: {risk_text}", risk_text.endswith(
            " This is an association with Condition one; this report does not diagnose the condition."))
        _require(f"risk line uses the trait sentence: {risk_text}", "statistical" not in risk_text)
        carrier = _hf("f_000000000003", "rs9000003", "GENEC", "Condition three", "detected", "het",
                      "carrier_status")
        _require("carrier line gained an association sentence",
                 "association" not in stage3_run.readable_claim(carrier)["text"])
        return True
    attempt("S3A.trait_association_sentence", trait_association_sentence)

    def trait_line_has_no_direction_word():
        docs = [_release_doc(name) for name in RELEASE_FIXTURES]
        docs.append(_hdoc([_hf("f_000000000001", "rs9000001", "GENEA", "Example trait one", "detected",
                               zygosity, "trait") for zygosity in ("het",)]))
        seen = 0
        for doc in docs:
            for f in doc["findings"]:
                if f.get("result_type") != "trait":
                    continue
                seen += 1
                low = stage3_run.readable_claim(f)["text"].lower()
                for word in S3A_DIRECTION_WORDS:
                    _require(f"trait line has direction word {word!r}: {low}", word not in low)
        _require("no trait line checked", seen >= 3)
        return True
    attempt("S3A.trait_line_has_no_direction_word", trait_line_has_no_direction_word)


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

    _run_characterization(attempt)
    _run_4a2_characterization(attempt)
    _run_behavior(attempt)
    _run_4a2_behavior(attempt)
    _run_r83(attempt)
    _run_s3a(attempt)


def main():
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
    import runtmp
    runtmp.activate(tool="test_report_readability")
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
