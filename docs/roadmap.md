# Release roadmap

## v0.3.0 — Test cleanup and biomarker panel expansion

**Status: shipped.** Released as v0.3.0 (merged to main in pull request #17, commit 97b1869, tagged v0.3.0). The panel version is 0.3.0. The package reported 0.2.0 at the tag; the post-release prep corrects it to 0.3.0.

### S0 — Stop test temporary-directory leaks (GitHub issue #14)

Fix test and build-loop scratch cleanup first. Close this stage with independent review before planning biomarker work or capturing public references.

- Give each run one owned temporary root, clean up test fixtures on normal exit and handled failures, and keep the history-guard fixtures isolated while reducing repeated repository copies.
- Add a regression check that detects a deliberately leaked directory. Verify that the full pipeline suite and full privacy guard leave zero new entries in a controlled system temp directory.
- Verify that an interrupted run leaves at most one project-owned temporary directory and that the next sweep identifies it. Document the sweep and its dry-run and explicit approval requirements for deletion. Existing leftovers are owner-managed.

### S1–S3 — Biomarker panel expansion

Approved scope. Evaluate these public markers under the existing [panel curation rules](panel-curation.md) and admit the pairs that meet every applicable gate. A documented exclusion is a valid outcome. Candidate rsIDs are starting points for evidence capture.

| Priority | Gene or locus | Candidate | Reported phenotype |
|---|---|---|---|
| Core | LPA | rs10455872, with rs3798220 evaluated separately | Circulating lipoprotein(a) |
| Core | ABCG8 | rs6544713 | LDL cholesterol |
| Core | GC | rs2282679 | Circulating 25-hydroxyvitamin D |
| Core | CYP2R1 | rs10741657 | Circulating 25-hydroxyvitamin D |
| Core | FUT2 | rs601338 | Total circulating vitamin B12 |
| Core | SCN10A | rs6795970 | ECG PR interval |
| Conditional | FADS1/FADS2 | rs174537 | Circulating arachidonic acid |
| Conditional | MTHFR | rs1801133 | Plasma total homocysteine |

- Evaluate **FADS1/FADS2** as one linked locus and document how the candidate meets the ancestry criterion before admission.
- Evaluate **MTHFR** under the trait rules for total homocysteine. This endpoint supersedes the health-marker scope for rs1801133 from the [v0.2.0 plan](loop-spec.md#v020-run-panel-expansion-decisions-log) for this release.
- Keep **FUT2** wording specific to total circulating B12 and document the evidence on the measured B12 fractions. Keep the other findings specific to their named study phenotypes as well.

Proposed stages

| Stage | Outcome |
|---|---|
| S1 — Evidence and curation | Capture and freeze public evidence. Check GRCh37 coordinates, effect allele, direction, comparison cohorts, independence, and array assayability. Document a disposition for each candidate and obtain owner approval before changing the panel. |
| S2 — Panel rebuild | Apply approved curation decisions, rebuild from pinned public inputs, and verify the resulting snapshot and release-panel tests. Record source provenance and the release version. |
| S3 — Report and release verification | Verify the findings and coverage states end to end with synthetic fixtures. Review wording against the exact phenotypes and run the release gates before the owner checkpoint. |

Baseline estimate is **11–16 builder and reviewer tickets**, with **3–5 for S0** and **8–11 for the panel expansion**. Recalculate the estimate after the stage tiers and paired reviews are set. The panel keeps the current result types and deterministic template report. The owner handles the private checkpoint and release tagging.

## v0.4.0 — Disease associations

**Status: shipped.** Released as v0.4.0 (merged to main in pull request #21, commit 44963f5, tagged v0.4.0). It added the disease-association contract and its checkers. No disease association met the contract (all four candidates were excluded, with the reasons recorded in docs/panel-curation.md), so the release panel is the unchanged nine-entry panel (seven health entries, two trait entries) at panel version 0.4.0, package version 0.4.0. The report template is unchanged and renders no disease section.

Approved direction. Define and independently review a disease-association evidence and reporting contract before curating markers. The contract must cover protective and susceptibility findings, cohort and ancestry limitations, and wording that stays at the association level. Marker inclusion depends on the approved contract and source verification.

| Gene or locus | Starting candidate | Condition |
|---|---|---|
| CDKN2B-AS1 / 9p21 | rs10757278 | Coronary artery disease |
| PITX2 | rs2200733 | Atrial fibrillation |
| IL23R | rs11209026 | Crohn's disease |
| ABCG8 | rs4245791 | Gallstone disease |

For ABCG8, apply the existing default exclusion for the palindromic rs11887534 pair. The v0.3.0 LDL finding and v0.4.0 gallstone candidate require their own phenotype-specific evidence.

Estimate **9–13 builder and reviewer tickets**, including contract review and release verification. APOE, pharmacogenomics, and HLA-dependent findings remain separate potential projects.

## v0.5.0 — Doctor-discussion prompts and pharmacogenomics

**Status: shipped (tag v0.5.0).** The twenty-four-entry panel is merged, and the panel version and the package version were 0.5.0 at the tag.

Approved direction. Add result kinds that help a user decide what to ask a doctor or pharmacist,
backed by a reviewed contract: prompts to ask about a specific test, prompts to mention a result
before starting a named drug (pharmacogenomics), and prompts to ask about more detailed testing.
Prompts never give a dose, a treatment change, a diagnosis or supplement advice. First, add the
issue #9 candidate finder so curation effort goes to variants arrays can measure.

Re-evaluate earlier exclusions whose reason was a default rule or a capture gap rather than the
evidence, after the matching rule change is approved:

| Gene or locus | Candidate | Earlier reason | Prompt kind |
|---|---|---|---|
| LPA | rs10455872, rs3798220 | p-value underflow (AL-048) | Ask about a one-time Lp(a) test |
| HFE | rs1799945 (H63D) | palindromic default | Ask about iron studies (with C282Y) |
| SERPINA1 | rs28929474 (PiZ), rs17580 (PiS) | inheritance sources disagree | Ask about an alpha-1 antitrypsin level |
| G6PD | rs1050828 | chromosome X out of scope | Mention before named drugs |
| HBB | rs334 | palindromic default | Carrier status |
| CFTR | rs113993960 (F508del) | indel not normalized | Carrier status |

Pharmacogenomics starting set (CPIC gene-drug pairs; levels verified at capture): CYP2C19,
SLCO1B1, ABCG2, CYP2C9 with VKORC1, DPYD, TPMT with NUDT15, CYP3A5, UGT1A1, CYP2B6, G6PD.
CYP2D6 (copy number) and HLA-dependent pairs stay out.

Estimate **25–35 builder and reviewer tickets**. APOE remains a separate potential project.

## v0.5.1 — Sex-inference fix and small follow-ups

**Status: release candidate until the owner tags it.** The panel version and the package version are 0.5.1, and the owner's real-data checkpoint (docs/owner-checkpoint.md) is pending.

A patch release after v0.5.0: the sex-inference rule (issue 23) and the small follow-ups (issues 24 to 28). It adds no result kind and no panel entry, so the panel stays at twenty-four entries. Issue 29 and issue #8 stay deferred.

## Later

Not scheduled; may not happen. Full reference-file builds (dbSNP, gnomAD and RsMergeArch full
dumps), issue #8 (choose which full reference sets to download, and the partial-download fix).
