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

**Status: shipped (tag v0.5.1).** The panel version and the package version were 0.5.1 at the tag.

A patch release after v0.5.0: the sex-inference rule (issue 23) and the small follow-ups (issues 24 to 28). It adds no result kind and no panel entry, so the panel stays at twenty-four entries. Issue 29 and issue #8 stay deferred.

## v0.6.0 — Readable report

**Status: shipped (tag v0.6.0).** The panel version and the package version were 0.6.0 at the tag, and the six items below are built. The panel stays at twenty-four entries.

Approved direction. Make the template report say more about each finding and make it easier to read, without adding a panel entry or a result kind. Every new sentence is built by code from a field of the findings document, so the validator rules keep holding: a number appears only when a cited field holds it, and every claim cites a finding and a field. First, define and independently review a report-content contract; no template change comes before its approval.

| Item | Outcome | Needs |
|---|---|---|
| Detected-first section | A section at the top lists only the findings where an effect allele or a tested pharmacogenomic allele was detected, one line each, before the counts | A closed sentence frame and an ordering rule; the remaining findings keep their absence wording |
| Trait direction | A trait finding states whether the effect allele goes with higher or lower values of the named measure | A curated direction value per trait entry, taken from the T1 and T4 records of docs/panel-curation.md; supersedes decision D-6 of the v0.3.0 plan and closes AL-049 |
| Frequency context | A detected finding states how common the effect allele is | The gnomAD frequency carried into the findings document as a cited field; wording that does not infer the reader's ancestry |
| Explanation | One or two fixed sentences say what the condition, measure or gene is | A registry of code-owned texts, each tied to a typed public source id and approved by the owner |
| Citations out of the reading flow | The sentence comes first; its citation tags move to a reference list at the end of the section | A renderer change only; the report IR and its citations are unchanged |
| HTML report | `run` also writes one self-contained HTML file beside the Markdown report | The standard library only; no script, font, image or stylesheet that loads from the network when the file is opened |

- Keep every new sentence at the level of the evidence: no advice, no diagnosis, no dose, no treatment change, and no absolute or personal risk figure.
- Decide the frequency wording in the contract: one overall figure, a range across the gnomAD population groups, or the rarity class in words. The report still never infers ancestry.
- Keep "not detected" and "not measured" apart in the detected-first section: a finding left out of the list is not a reassurance, and the section says so.
- Add the new finding fields as optional fields under a new findings schema version; an older findings document still validates.
- Model narration stays outside the verified scope. The new sentences are template text, and the HTML file is rendered from the same report IR as the Markdown file.

Proposed stages

| Stage | Outcome |
|---|---|
| S0 — Contract | Write and independently review the report-content contract: the closed sentence frames, the direction vocabulary, the frequency wording and its population rule, the source bar and the banned wording for explanations, the ordering of the detected-first section, and the safety rules of the HTML file. Obtain owner approval. |
| S1 — Data fields | Carry direction, frequency and explanation fields from the curated targets through the panel build into the findings document. Add the schema version, the validator rules and the synthetic fixtures. |
| S2 — Curated texts | Curate the direction of the two trait entries and the explanation texts for the conditions, measures, prompts and genes of the shipped panel, each with its typed source. Obtain owner approval of every text. |
| S3 — Template and layout | Add the detected-first section and the new sentences, and move the citation tags to the reference lists of the Markdown report. |
| S4 — HTML report | Render the HTML file from the report IR, with checks that it holds no network reference and the same claims as the Markdown report. |
| S5 — Release verification | Verify the report end to end with synthetic fixtures, review every new sentence against its source, and run the release gates before the owner checkpoint. |

Estimate **14–20 builder and reviewer tickets**. Recalculate after the contract review. The owner handles the private checkpoint and release tagging.

After v0.6.0 the direction is panel composition; the v0.7.0 section describes it and states what it leaves out.

## v0.7.0 — Panel composition

**Status: release candidate until the owner tags it.** The panel version and the package version are 0.7.0. Three carrier entries were added, for twenty-seven entries in all, and the report has the medicine index. No trait row and no VKORC1 row was added; docs/panel-curation.md records why. No public array manifest is held, so array presence stays unverified.

Approved direction. Add more of the common, well-supported findings that a reader expects, on the result kinds the report already has. First, amend and independently review the contracts that the owner decisions below change; no curation comes before that approval.

| Item | Outcome | Needs |
|---|---|---|
| Manifest search | A public data-side statement of the array's markers and strand, or a recorded finding that none exists | A capture only; if one is found, the assayability rows and the palindromic exclusions are examined again |
| Ancestry-informative traits | The ten rows excluded as ancestry-informative are curated again, the pigmentation rows included | The owner decision that lifts the default exclusion; the trait evidence bar unchanged; one fixed section sentence that says the report does not infer ancestry |
| VKORC1 | The VKORC1 row is curated again, and its claim may name warfarin with no dose and no combination | An amendment to the evidence bar of the pharmacogenomics contract for a guideline without recommendation rows |
| Blocked by a missing source | The carrier rows excluded only because the packs hold no inheritance source are judged on evidence | A capture of an inheritance source per gene; the hereditary-cancer rows are ruled out and are not considered |
| Other trait exclusions | The trait rows excluded for a single study or for no independent confirmation are checked against a new capture | The bar is unchanged, so a row moves only if the evidence did |
| Medicine index | The report lists, per medicine, the gene results that name it; a report that a model wrote in full and that was accepted has no such list | An amendment to the report-content contract; built by code from the medicine registry |

- Keep array presence as it is: an entry may be included while its presence on the array is unverified, and a marker absent from a file is reported as not measured.
- Keep every new claim at the level of the evidence: no advice, no diagnosis, no dose, no treatment change, and no absolute or personal risk figure.
- CYP3A5 is excluded outright, and HFE rs1799945 on its own is ruled out. HFE rs1799945 together with the HFE marker of the panel is a conditional candidate for the results read from several markers.
- Add no result kind. APOE, G6PD, CYP2B6, CYP2D6 and any result read from several markers are outside this plan.
- Model narration stays outside the verified scope.

Proposed stages

| Stage | Outcome |
|---|---|
| S0 — Contract | Amend the curation criteria and write the ancestry sentence, amend the pharmacogenomics evidence bar for VKORC1, and amend the report-content contract for the medicine index. Independent review. Obtain owner approval. |
| S1 — Captures | Run the manifest search, capture an inheritance source for each blocked carrier gene, and capture the trait evidence again. |
| S2 — Curation | Curate every candidate row and record each disposition and its reason in docs/panel-curation.md. Obtain owner approval of every inclusion. |
| S3 — Panel and report | Merge the staged entries into the release panel, curate the content fields of each new entry, and add the medicine index. |
| S4 — Release verification | Verify the report end to end with synthetic fixtures and run the release gates before the owner checkpoint. |

Estimate **18–26 builder and reviewer tickets**. Recalculate after the contract review and again after curation. The owner handles the private checkpoint and release tagging.

After v0.7.0 the candidate directions are results read from several markers (APOE behind an explicit opt-in among them), raw files of other kinds, and a report of what changed between two runs. They are not scheduled and need their own approval.

## Later

Not scheduled; may not happen. Full reference-file builds (dbSNP, gnomAD and RsMergeArch full
dumps), issue #8 (choose which full reference sets to download, and the partial-download fix).
