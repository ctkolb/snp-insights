# Proposal: v0.7.0, panel composition

Status: **draft, not approved as a plan.** This document records six owner rulings and
sketches a release. It changes no code, no panel, no schema, no contract and no other
document. It is not the roadmap: docs/roadmap.md still says that the panel-composition
direction is not scheduled. A section moves to the roadmap only through the build loop,
with its gate.

Every rsID, gene, allele and array statement below is **unverified** and a starting
point for a capture; none is a curation decision.

## Owner rulings (2026-12-29)

1. **Ancestry-informative traits.** Inclusion criterion 8 of docs/panel-curation.md
   reads "ancestry-informative traits are excluded unless the owner decides otherwise".
   The owner decides otherwise: the default exclusion is lifted. The ten rows excluded
   with the code `ancestry-informative` become candidates and still have to pass every
   other criterion.
2. **Array presence.** `unknown-provisional` assayability stays acceptable for new
   entries, as for the twenty-four shipped ones (PGX-18, C-28). A marker absent from a
   reader's file is reported as not measured. A search for a public array manifest is
   still the first step of the release.

3. **Ancestry wording.** One fixed sentence for the section that holds the formerly
   excluded traits, not a caveat on each entry. It says that the frequency of these
   alleles differs between populations and that the report does not infer the reader's
   ancestry. The exact text is written and reviewed in S0.
4. **Pigmentation traits.** All ten rows are candidates, the eye color, red hair, skin
   pigmentation and freckling rows included.
5. **Hereditary-cancer rows.** The BRCA1, BRCA2, MLH1 and MSH2 rows are ruled out now
   and are not considered in S2. Their T1 reason changes from `evidence-not-in-pack` to
   `owner-declined` at curation.
6. **VKORC1.** A VKORC1 claim may name warfarin under the existing drug sentence
   (DP-17), with no dose and no combination with CYP2C9 (PGX-13). The CPIC bar (PGX-3)
   and the `actionable` derivation still apply.

Owner note with ruling 2: the tool will later read raw files of other kinds, whose
arrays may hold markers this one lacks. Presence on an array is therefore a property of
the array, not of the panel entry, and an entry is not excluded because one array may
lack it.

## Outcome

More of the common, well-supported findings that a reader expects, with no new result
kind and no findings schema change other than what the medicine index needs.

| Item | Outcome | Needs |
|---|---|---|
| Manifest search | A public data-side statement of the array's markers and strand, or a recorded finding that none exists | A capture only. If found: assayability rows move from `unknown-provisional`, and the palindromic exclusions (HBB rs334, TPMT rs1800462) are re-examined under RC-1 |
| Ancestry-informative traits | The ten rows (MCM6 rs4988235, ALDH2 rs671, HERC2 rs12913832, OCA2 rs1800407, MC1R rs1805007 and rs1805008, SLC24A5 rs1426654, SLC45A2 rs16891982, TYR rs1042602, MTHFR rs1801133) are curated again | Rulings 1, 3 and 4; the trait evidence bar unchanged; the one section sentence on ancestry. MTHFR is expected to stay excluded on evidence, not on this rule |
| Left out by a default or a ruling | VKORC1 rs9923231 (`drug-not-named`), CYP3A5 rs776746 (`owner-declined`), HFE rs1799945 (`no-guideline`) get a second look | Ruling 6 for VKORC1; one owner ruling each for CYP3A5 and HFE rs1799945 at curation |
| Blocked by a missing source | The rows excluded `evidence-not-in-pack`, other than the hereditary-cancer rows (ruling 5), are judged on evidence | A capture of an inheritance source per gene (the packs hold pages for five genes) |
| Other trait exclusions | The nine `no-independent-confirmation` rows and the four `single-study` rows are checked against the current GWAS Catalog | A new capture; the bar is unchanged, so a row moves only if the evidence did |
| Medicine index | The report lists, per medicine, the gene results that name it | A report-content contract amendment; code-built from the registry of DP-18; no model text |

Not in this release: APOE and any multi-marker result, G6PD, CYP2B6, the CYP2D6
statement (docs/proposal-cyp2d6.md on the branch `docs/cyp2d6-proposal`), new disease
associations, other raw-file kinds, a report of changes between runs, sequencing input,
polygenic scores.

## Proposed stages

| Stage | Outcome |
|---|---|
| S0: Contract | Amend the curation criteria for ruling 1 and write the ancestry wording; amend the report-content contract for the medicine index; independent review; owner approval |
| S1: Captures | The manifest search; inheritance sources for the blocked carrier genes; a fresh GWAS Catalog capture for the trait rows |
| S2: Curation | Owner-run curation of every candidate row, with each disposition and reason recorded in docs/panel-curation.md |
| S3: Panel and report | The staged entries merged into the release panel; explanation, direction and frequency fields for each new entry (docs/report-content.md); the medicine index |
| S4: Release verification | Synthetic fixtures for every new entry and state, the release gates, then the owner checkpoint |

Rough size: **18 to 26 builder and reviewer tickets**, driven by how many rows survive
curation. Recalculate after S0 and again after S2.

## Open question for the owner

**Roadmap gates.** tests/test_docs_release.py pins docs/roadmap.md: the exact list of
section headings, a hash of the v0.3.0 and v0.4.0 sections, the status paragraph of each
shipped release and the whole "Later" paragraph. The status pins keep the document from
claiming a release before its tag. The heading list and the "Later" pin also make every
planning edit a pin move. Proposed, as a small change before this plan moves to the
roadmap: keep the status pins and the hash of shipped sections; let a section for an
unreleased version be added, edited or removed without a pin move, provided its status
paragraph does not claim a release. A guard changes only with the owner's approval.

## After v0.7.0 (sketch only)

- **Multi-marker results:** a general contract for a result read from several markers;
  APOE behind an opt-in; G6PD and CYP2B6 if the contract covers them; the CYP2D6
  statement. These share one findings schema version.
- **Reach:** raw files of other kinds, with assayability recorded per array; a report
  of what changed since the last run.
- **Unscheduled:** the CYP2D6 marker-detection scoping ticket; sequencing input.
