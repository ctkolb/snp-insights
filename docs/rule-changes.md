# Rule-change contract (clauses RC-0 to RC-6)

Status: approved contract for v0.5.0. It is the reviewed draft with the owner decisions
Q-1 to Q-18 (recorded 2026-11-29 in docs/discussion-prompts.md and docs/loop-spec.md) and
the corrections of the independent specification review r185. A clause changed by that
review is marked "(amended: r185-<id>)": `r185-S1` is the review finding that corrected
the RC-4 limits and no-change text, and `r185-note` is the review note that defines the
RC-5 reference window. Clause ids RC-0 to RC-6 are stable; each rule is stated in
sub-clauses `RC-n.1` to `RC-n.8` (current behavior, new behavior, limits, fixtures,
red-first shape, no-change check, interactions, enforcement), and a sub-clause added by a
review has the next free number. Every rsID, placement, row id and frequency named below
is public reference data or an invented example; none is a curation decision. Curation
decisions stay with S3.

Enforcement tags, as in docs/discussion-prompts.md: **EXISTING** (a checker already
enforces it), **NEW-CHECK** (an offline checker or test; the stage that adds it is
named), **CODE** (production change; stage named), **CURATOR** (a judgment no checker
derives), **REVIEW** (a review-time check). Stage `S1` is the build that wrote this
document (tests/test_contracts.py and tests/test_docs_release.py); `S2` builds the rule
changes; `S3` is the owner-run curation; `S4` is the report and release verification.
The enforcement table of each rule (`RC-n.8`) names, per clause, the gate and the stage
that builds it. No check is tagged S1 unless this build contains it.

Owner decisions this contract rests on (binding): D3 (all six rule changes are in scope,
each with its own tests and review, realized by Q-10); Q-8 (palindromic resolution needs
a public data-side forward-strand statement); Q-11 (the non-GWAS route admits traits with
the stricter bar); Q-14 (new accepted-limits rows land with the rule in S2; the disease
clauses C-33 and C-16 are untouched); Q-18 (the RC-1 thresholds and the RC-5 bound are
proposals, accepted by the owner as proposals for this release). The prompt contract is
docs/discussion-prompts.md (DP-n) and the pharmacogenomics contract is
docs/pharmacogenomics.md (PGX-n); this document cites them by id.

Default for every rule: **no existing finding, no existing panel entry and no existing
report byte changes**, except the five T4 row changes of RC-4.3, which change no finding.

## RC-0 Common requirements for every rule

**RC-0.1 Red first.** Each rule's BUILD commits a tests-only commit whose new tests fail
on the base for behavioral reasons (an assertion, not an import error), then the change.
Enforcement: REVIEW.

**RC-0.2 No-change check.** A characterization test (a tests-only commit that passes on
the base and is not edited in the change commit) pins the behavior of the production
checkers and of the shipped tables, so a rule is correct only if every pin still passes,
and a deliberate change appears as a pin move with its reason. S1 pins the six checker
functions on invented inputs (`_parse_p`, `check_strand`, `check_build`,
`check_chromosomes`, `check_inheritance_table`, `map_placement`); each rule's S2 BUILD
adds the table-level pins named in its `RC-n.6`. Enforcement: NEW-CHECK (S1:
characterization of the six functions; S2: table pins per rule).

**RC-0.3 Own fixtures.** Invented rows only (rsIDs of the form `rs9...`, example genes,
invented sequences). No real file and no real genotype. Enforcement: EXISTING
(`scripts/guard.py`), REVIEW.

**RC-0.4 Pinned text.** Each S2 rule BUILD edits a named section of
docs/panel-curation.md; the method-sections hash (`check_1bb_method_sections_hash`) and
the other docs pins in tests/test_docs_release.py move in the same commit with the reason
recorded. docs/panel-curation.md is not edited by S1. No change to `scripts/guard.py` or
any safety layer. Enforcement: NEW-CHECK (S2).

**RC-0.5 Register.** A rule that supersedes an accepted limit (RC-1 and AL-014, RC-2
and AUTO-1, RC-4 and AL-021 with AL-048) appends a row to docs/accepted-limits.md naming
the supersession, after the last row, in the S2 BUILD that lands the rule (Q-14). S1 adds
no accepted-limits row, except AL-056, the owner-accepted LOW limit of the S1 reference R12
checker (amended: r194-N01). Enforcement: NEW-CHECK (S2: the last-row pin moves with the first
row), EXISTING (the append-only pin).

**RC-0.6 Scope of the disease contract.** docs/disease-associations.md and its pins are
untouched. Its C-33 (no palindromic exception for a disease association) and C-16
(`p-malformed` stands for that kind) remain in force for `disease_association`, because
that kind never shipped; the RC rules apply to the existing pairs and to the two new
pairs only. Enforcement: EXISTING (the DA pins).

**RC-0.7 Build order.** The S2 builds run in this order: the DP-8 foundation (the
unknown-result-type refusal and the every-known-type-has-a-section test), then RC-4 with
RC-3, then RC-1 with RC-2, then RC-5 with RC-6, then the haplotype caller. Each group is
its own BUILD with its own tests-only red commit and mutants, and the paired reviews give
a verdict per rule (Q-10). Enforcement: NEW-CHECK (S1: the order and the no-S1-claim
rule are pinned).

**RC-0.8 Citations.** Every code and register citation in `RC-n.1` is listed in the
citation block below and resolves in the repository. Enforcement: NEW-CHECK (S1: every
cited symbol, text and accepted-limits row resolves).

<!-- rc-citations:begin -->
CIT-01 tests/test_release_panel.py def check_strand
CIT-02 tests/test_release_panel.py def check_build
CIT-03 tests/test_release_panel.py def check_chromosomes
CIT-04 tests/test_release_panel.py def check_inheritance_table
CIT-05 tests/test_release_panel.py def map_placement
CIT-06 tests/test_release_panel.py def _parse_p
CIT-07 tests/test_release_panel.py def evaluate_replication
CIT-08 tests/test_release_panel.py def check_t4_cells
CIT-09 tests/test_release_panel.py def check_1bb_non_autosomal_excluded
CIT-10 tests/test_release_panel.py def check_1bb_method_sections_hash
CIT-11 tools/suggest_targets.py text PALINDROMIC
CIT-12 tools/caveats.py text "strand_ambiguous"
CIT-13 stage2/annotate.py text hemizygous
CIT-14 stage2/annotate.py text inferred_sex
CIT-15 tools/evidence.py def derive_association
CIT-16 tools/build_panel.py text "strand"
CIT-17 schema/findings.schema.json text "resolved"
CIT-18 docs/panel-curation.md text Exclusion rule AUTO-1
CIT-19 docs/panel-curation.md text No normalization is performed
CIT-20 docs/panel-curation.md text ## Inheritance gate
CIT-21 DESIGN.md text Strand ambiguity is a curator flag, not an allele rule
CIT-22 DESIGN.md text Sex-chromosome handling
CIT-23 docs/accepted-limits.md row AL-014
CIT-24 docs/accepted-limits.md row AL-021
CIT-25 docs/accepted-limits.md row AL-048
CIT-26 docs/accepted-limits.md row AL-054
CIT-27 docs/disease-associations.md text **C-33
CIT-28 docs/disease-associations.md text **C-16
<!-- rc-citations:end -->

Enforcement table of RC-0:

| clause | kind | stage | gate |
|---|---|---|---|
| RC-0.1 | REVIEW | - | - |
| RC-0.2 | NEW-CHECK | S1 | RC.characterization_pins_of_six_checker_functions |
| RC-0.2 | NEW-CHECK | S2 | RC.s2_table_pins_per_rule |
| RC-0.3 | EXISTING | - | - |
| RC-0.4 | NEW-CHECK | S2 | RC.s2_method_sections_hash_moves |
| RC-0.5 | NEW-CHECK | S2 | RC.s2_last_row_pin_moves |
| RC-0.6 | EXISTING | - | - |
| RC-0.7 | NEW-CHECK | S1 | RC.stage_tags_and_build_order |
| RC-0.8 | NEW-CHECK | S1 | RC.citations_resolve |
| RC-0 | NEW-CHECK | S1 | RC.rules_doc_exists_with_clause_ids |
| RC-0 | NEW-CHECK | S1 | RC.r185_markers_at_their_clauses |
| RC-0 | NEW-CHECK | S1 | RC.contract_text_is_final_and_generic |

## RC-1 Palindromic (A/T and C/G) resolution

**RC-1.1 Current.** Criterion 4 of docs/panel-curation.md: palindromic sites are excluded
with reason `palindromic`; the flag `strand-ambiguous` marks only an excluded row.
`check_strand` and `check_build` (tests/test_release_panel.py) enforce it, and
`tools/suggest_targets.py` drops palindromic records (the `PALINDROMIC` filter; AL-054).
DESIGN D3: strand ambiguity is a curator flag, not an allele rule. AL-014 records sickle
cell (rs334) as excluded for this reason. In the shipped T1 the excluded palindromic rows
are rs334, rs1799945 and rs11887534. The finding schema already allows `call.strand` of
`forward`, `resolved` or `ambiguous`; the annotator passes the panel entry's `strand`
through, and the caveat `strand_ambiguous` (tools/caveats.py) marks an ambiguous one.
Enforcement: NEW-CHECK (S1: the citations resolve, RC-0.8).

**RC-1.2 New behavior.** A non-palindromic marker has a safety net that a palindromic one
lacks: a reversed-strand non-palindromic genotype shows alleles outside the declared pair
and becomes `covered_uninterpretable`, while a reversed palindromic genotype is silently
read as the other allele. Two orientation questions therefore exist: (A) evidence side,
is the curator's effect letter the forward-strand letter; (B) data side, does the array
report this probe on the forward strand. A palindromic marker may be included or kept as
reserve only if **both** hold, each with typed sources in the pack:

- (A) The effect letter's forward-strand identity is established either by agreement of
  the dbSNP placement alleles and the ClinVar VCF-style alleles for the same record
  (assembly-oriented, so unambiguous: same reference letter, same alternate letter, and
  the effect letter is one of the two), or, for a GWAS row, by the frequency rule: the
  row's reported risk-allele frequency and the gnomAD v2.1.1 frequency of the same letter
  in the matching continental group both lie outside the band 0.5 plus or minus
  `T-BAND`, agree within `T-AGREE`, and the complement letter's frequency disagrees with
  the row's by more than `T-COMPLEMENT`. A site that fails (a frequency inside the band,
  a missing frequency, or disagreement) stays `palindromic`.
- (B) A public source in the pack documents that the array's raw data reports every probe
  on the forward strand of the stated build, a typed `manifest:<id>` or `doc:<id>` source
  (`doc:` is an existing typed id for a public vendor document, docs/panel-curation.md Typed ids) (amended: r224-C-5). **If no such source exists at
  capture, rule (B) fails for every marker and the rule ships as tooling with no
  palindromic entry curated; a documented all-excluded outcome is valid (owner decision
  Q-8).** The checker verifies presence and type of the source; REVIEW verifies that its
  content says what the rule needs.

The thresholds are proposals that the owner accepted as proposals for this release
(Q-18); the specification review kept them as conservative judgments, and changing one
needs a new owner decision. The machine-read values are:

<!-- rc1-thresholds:begin -->
T-BAND 0.15
T-AGREE 0.10
T-COMPLEMENT 0.30
<!-- rc1-thresholds:end -->

The comparisons are exact (decimal values, not binary floats). "Outside the band" is
strict (a frequency of exactly 0.5 plus or minus `T-BAND` is inside it), "within
`T-AGREE`" is inclusive, and "more than `T-COMPLEMENT`" is strict. A resolved marker has
the T1 build/strand cell `GRCh37/forward;strand-resolved`, panel entry `strand`
`resolved`, `call.strand` `resolved`, and the new caveat `strand_resolved`: `This marker
is a palindromic base pair. Its orientation was set from public frequency and reference
data, not from the array.` The old flag `strand-ambiguous` stays valid only on an
excluded row with reason `palindromic`; `strand-resolved` is valid only on an included or
reserve row; an entry `strand` of `ambiguous` is rejected. Enforcement: NEW-CHECK (S1:
the decision table, the data-side gate, the fallback and the cell grammar on invented
rows; S2: `check_strand`, `check_build` and `tools/build_panel.py` accept `resolved`),
CODE (S2: the caveat registry).

**RC-1.3 Limits.** No automatic resolution at run time (never from the user's file); no
resolution for `disease_association` (C-33); no resolution on chromosome X in this
release (RC-2); an indel is never palindromic (RC-5); a marker inside a haplotype
definition that stays unresolved is "not measured" for that gene (PGX-7). Q-8 fallback:
**no palindromic entry without a public data-side forward-strand statement.** The
candidate finder keeps excluding palindromic records (AL-054 unchanged), because it never
picks alleles. Enforcement: NEW-CHECK (S1: the limits on the reference decision).

**RC-1.4 Fixtures.** Invented palindromic rows:

| id | case | outcome |
|---|---|---|
| RC1-a | GWAS row 0.80, gnomAD same letter 0.78, complement 0.22, data-side source present | `resolved` |
| RC1-b | GWAS row 0.55 and gnomAD 0.52, data-side source present (inside the band) | `palindromic` |
| RC1-c | GWAS row 0.90, gnomAD same letter 0.75 (disagree by more than `T-AGREE`), data-side source present | `palindromic` |
| RC1-d | dbSNP and ClinVar alleles agree, data-side source present | `resolved` |
| RC1-e | dbSNP and ClinVar alleles agree, data-side source absent | `palindromic` |
| RC1-f | a missing frequency, data-side source present | `palindromic` |
| RC1-g | a kept row carrying `strand-ambiguous`, or an excluded row carrying `strand-resolved` | cell rejected |
| RC1-h | rule (A) and (B) hold on chromosome X, or for a `disease_association` | `palindromic` |
| RC1-i | a genotype whose stored and complement alleles differ | read as stated, with `strand_resolved` |

Fixture RC1-i is a genotype-level check of the caller and is built in S2. Enforcement:
NEW-CHECK (S1: RC1-a to RC1-h run through the reference decision; S2: RC1-i).

**RC-1.5 Red-first shape.** Tests that require inclusion under (A) and (B) fail on the
base, because the checker rejects `strand-resolved` and a `resolved` entry. Tests (b),
(e) and (f) pass on the base for the wrong reason (everything palindromic is excluded);
they stay as characterization. Mutants: drop the data-side requirement; widen the band;
accept a missing frequency; drop the caveat; allow `ambiguous`. Enforcement: REVIEW.

**RC-1.6 No-change check.** Every excluded palindromic row of the shipped T1 (rs334,
rs1799945 and rs11887534) keeps reason `palindromic` and its `strand-ambiguous` flag
until a curation decision in S3 includes one. No finding of the nine shipped entries
changes. Enforcement: NEW-CHECK (S1: the three rows and the characterization of
`check_strand` and `check_build`; S2: the table pin).

**RC-1.7 Interactions.** RC-2: palindromic markers on X stay excluded in this release.
RC-5: indels are never palindromic. The haplotype caller (PGX-7, PGX-8): an unresolved
palindromic defining marker makes the gene `partial`. RC-6: the frequency rule needs a
GWAS risk frequency, so a non-GWAS route cannot resolve a marker by frequency; it can by
dbSNP and ClinVar agreement. Risks: public data-side evidence may not exist (Q-8);
gnomAD v2.1.1 groups are not the study's ancestry; a silent strand flip is the failure
this rule must never allow. Enforcement: NEW-CHECK (S1: the interaction matrix rows,
RC-0 table below).

**RC-1.8 Enforcement.**

| clause | kind | stage | gate |
|---|---|---|---|
| RC-1.1 | NEW-CHECK | S1 | RC.citations_resolve |
| RC-1.2 | NEW-CHECK | S1 | RC.rc1_decision_table_on_invented_rows |
| RC-1.2 | NEW-CHECK | S1 | RC.rc1_cell_grammar_and_entry_strand |
| RC-1.2 | NEW-CHECK | S2 | RC.s2_checkers_accept_strand_resolved |
| RC-1.2 | CODE | S2 | RC.s2_strand_resolved_caveat_registered |
| RC-1.3 | NEW-CHECK | S1 | RC.rc1_limits_and_q8_fallback |
| RC-1.4 | NEW-CHECK | S1 | RC.rc1_decision_table_on_invented_rows |
| RC-1.4 | NEW-CHECK | S2 | RC.s2_resolved_genotype_read_as_stated |
| RC-1.5 | REVIEW | - | - |
| RC-1.6 | NEW-CHECK | S1 | RC.rc1_no_change_on_shipped_rows |
| RC-1.6 | NEW-CHECK | S2 | RC.s2_t1_palindromic_rows_pinned |
| RC-1.7 | NEW-CHECK | S1 | RC.interaction_matrix_rows |

## RC-2 Chromosome X (sex-aware wording)

**RC-2.1 Current.** AUTO-1 (docs/panel-curation.md, "Exclusion rule AUTO-1"): X, Y, PAR
and MT markers are excluded with reason `non-autosomal-out-of-scope`;
`check_chromosomes` rejects an entry whose chromosome is not autosomal and
`check_1bb_non_autosomal_excluded` pins the excluded rows (in the shipped T1: rs1050828
and rs6152, both on X). The annotator already infers sex (`inferred_sex`: Y calls and X
heterozygosity), marks an X call `hemizygous` in an inferred male, and marks a Y call in
an inferred female `covered_uninterpretable`; the schema allows `X`; no release entry
exercises it (DESIGN D19). Enforcement: NEW-CHECK (S1: the citations resolve).

**RC-2.2 New behavior.** AUTO-1 gains one exception: chromosome **X only** (not Y, PAR or
MT), and only for result types `discussion_prompt` and `pgx_gene` (G6PD in the starting
set). Carrier, risk and trait markers on X stay excluded. Wording is chosen by
`call.zygosity`, never by naming the reader's sex: `hemizygous` uses the single-copy
frame of DPF-03 and the PGX frames ("the effect allele was detected on the single X
chromosome copy"); `het` ("one copy") and `hom_alt` ("two copies") read as for an
autosome; `unknown` (sex not inferable) uses the neutral frame DPF-04. The report's
existing Provenance line states the inferred sex; no new statement of sex is added. For X
markers, interpretation is limited to allele counts: no phenotype term (PGX-13), and a
heterozygous X result states only the count. Enforcement: NEW-CHECK (S1: the contract
text is pinned; S2: the checker exception), CODE (S2: the new hemizygous frame in
`stage3/run.py`).

**RC-2.3 Limits (amended: r270-SX).** Y, PAR and MT stay out. A call at a Y probe in an inferred female
stays uninterpretable. The sex inference can be wrong (few X calls, mosaic): when
`inferred_sex` is `unknown` the wording is neutral and a hemizygous claim is never
produced. No claim depends on a sex word. The amendment changes one clause, the
conflicting-evidence clause of the inference: a Y call together with a heterozygous X
call anywhere in the file used to infer `unknown`; now, with at least one Y call, the
file infers `unknown` only when it has at least 20 X calls and more than 5% of them are
heterozygous (the threshold the inference already uses when the file has no Y call), or
when it has fewer than 20 X calls and any one of them is heterozygous (the conservative
rule stays for a small file). A file with no Y call is unchanged. Otherwise the file
infers `male`. The reason: real male files carry a few heterozygous X calls (genotyping
noise at an X probe), and the old clause turned them into `unknown`, so a clearly male
file lost its hemizygous reading for an X marker. No clause is removed; the safeguard
stays: a file that is not clearly male, such as a female-like file with a few spurious Y
calls, never makes an X call hemizygous. Enforcement: NEW-CHECK (S2).

**RC-2.4 Fixtures (amended: r270-SX).** An invented X marker with a male-like file
(hemizygous), a female-like file (het, hom_alt), an unknown-sex file (too few X calls) and
a conflicting file, each in the detected, not_covered and no_call states; a Y marker still
excluded; an X carrier entry still rejected. The amendment adds invented files for the
new rule: with Y calls and 2000 X calls, 0, 1, 5 and 60 heterozygous X calls read male and
400 read unknown; a file with no Y call and 400 of 2000 heterozygous reads female; the
20-call edge (20 X calls with 1 heterozygous is male, with 2 is unknown, 19 with 1 is
unknown, 20 with 0 is male); and a female-like file with a few spurious Y calls stays
unknown. The conflicting fixtures of the small files keep their results. Enforcement:
NEW-CHECK (S2).

**RC-2.5 Red-first shape.** Tests that require acceptance of an X `discussion_prompt` row
fail on the base (AUTO-1 rejects it); tests that require rejection of an X `trait` row
pass on the base and stay as characterization. Mutants: allow all pairs on X; allow
Y, PAR or MT; drop the hemizygous frame; print the sex. Enforcement: REVIEW.

**RC-2.6 No-change check.** The nine shipped entries are autosomal; the `raw.sex.txt`
outputs are byte-identical. S1 pins the behavior of `check_chromosomes` on invented
rows (RC-0.2). Enforcement: NEW-CHECK (S1: the characterization of `check_chromosomes`;
S2: the table pin and the byte comparison).

**RC-2.7 Interactions.** RC-1 (an X palindromic marker stays excluded), PGX-13 (the G6PD
frames), the D19 sex-inference reliability, DP-27. Risks: a wrong sex inference producing
a hemizygous claim; a hemizygous female-like file; X-linked wording read as a diagnosis
(the frames carry no phenotype). Enforcement: NEW-CHECK (S1: the interaction matrix
rows).

**RC-2.8 Enforcement.**

| clause | kind | stage | gate |
|---|---|---|---|
| RC-2.1 | NEW-CHECK | S1 | RC.citations_resolve |
| RC-2.2 | NEW-CHECK | S1 | RC.contract_key_text_of_rc2_rc3_rc6 |
| RC-2.2 | NEW-CHECK | S2 | RC.s2_check_chromosomes_x_exception |
| RC-2.2 | CODE | S2 | RC.s2_hemizygous_frame |
| RC-2.3 | NEW-CHECK | S2 | RC.s2_y_par_mt_stay_excluded |
| RC-2.4 | NEW-CHECK | S2 | RC.s2_x_sex_fixtures |
| RC-2.5 | REVIEW | - | - |
| RC-2.6 | NEW-CHECK | S1 | RC.characterization_pins_of_six_checker_functions |
| RC-2.6 | NEW-CHECK | S2 | RC.s2_raw_sex_outputs_byte_identical |
| RC-2.7 | NEW-CHECK | S1 | RC.interaction_matrix_rows |

## RC-3 Inheritance source precedence

**RC-3.1 Current.** The inheritance gate (docs/panel-curation.md, "Inheritance gate";
table T3): each health row needs at least one source of type `genereviews`, `medgen`,
`clingen` or `pmid`; `UNRESOLVED` (sources conflict or are missing) excludes the row
with `inheritance-unresolved`; there is no order among sources, so any disagreement
stays unresolved. `check_inheritance_table` enforces it. In the shipped T1 the rows
excluded `inheritance-unresolved` are rs33930165, rs28929474 and six MEFV rows. The
build never reads T3. Enforcement: NEW-CHECK (S1: the citations resolve).

**RC-3.2 New behavior.** A fixed precedence among source types when sources disagree on
the model for the same gene-condition pair, recorded in the T3 row as
`precedence:<winner-type>><loser-type>=<reason>`: 1. `genereviews` (an expert-authored
chapter for the gene and condition), then 2. `clingen` (a gene-disease curation), then
3. `pmid` (a peer-reviewed review or guideline cited by id), then 4. `medgen` (an
aggregator). A higher source decides only if it is in the pack and explicitly states the
model for the same condition; if it is silent, or two sources of the same rank disagree,
the row stays `UNRESOLVED`. The decision is recorded, never silent: a row without the
`precedence:` token and with disagreeing sources is an error. The model vocabulary (`AR`,
`AD-IP`, `SUSC`, `AD`, `n/a`) is unchanged; a codominant condition (alpha-one
antitrypsin) is routed as a `discussion_prompt` (kind `test`, no inheritance gate)
instead of widening the vocabulary, because "carrier" wording would be wrong for it
(Q-1). Enforcement: NEW-CHECK (S1: the contract text is pinned; S2: the checker), no
production change.

**RC-3.3 Limits.** MEFV mixes recessive and dominant forms by variant, so precedence at
gene level cannot decide: the row must be variant-specific or stay unresolved. MedGen is
itself derived from other sources, so it ranks last. A source that is not in the pack
never wins. Enforcement: NEW-CHECK (S2).

**RC-3.4 Fixtures.** Invented T3 worlds: genereviews against medgen disagree (resolves),
same-rank disagreement (unresolved), a silent higher source (unresolved), a missing
token (error), a precedence that names a source not in the pack (error). Enforcement:
NEW-CHECK (S2).

**RC-3.5 Red-first shape.** Tests that expect the resolved outcome fail on the base (it
reports unresolved). Mutants: invert the order; resolve a silent higher source; accept a
missing token; resolve same-rank ties. Enforcement: REVIEW.

**RC-3.6 No-change check.** The T3 outcomes of the seven shipped health rows and of the
excluded `inheritance-unresolved` rows are unchanged until a curation decision applies
the precedence (S3 re-evaluates SERPINA1, MEFV and the HBB rs33930165 row). S1 pins the
behavior of `check_inheritance_table` on invented rows (RC-0.2). Enforcement: NEW-CHECK
(S1: the characterization of `check_inheritance_table`; S2: the table pin).

**RC-3.7 Interactions.** RC-6 (the typed sources include `clingen`); PGX has no T3 gate
(the allele function is the source); RC-1: none. Risk: GeneReviews coverage gaps.
Enforcement: NEW-CHECK (S1: the interaction matrix rows).

**RC-3.8 Enforcement.**

| clause | kind | stage | gate |
|---|---|---|---|
| RC-3.1 | NEW-CHECK | S1 | RC.citations_resolve |
| RC-3.2 | NEW-CHECK | S1 | RC.contract_key_text_of_rc2_rc3_rc6 |
| RC-3.2 | NEW-CHECK | S2 | RC.s2_t3_precedence_checker |
| RC-3.3 | NEW-CHECK | S2 | RC.s2_t3_precedence_limits |
| RC-3.4 | NEW-CHECK | S2 | RC.s2_t3_precedence_fixtures |
| RC-3.5 | REVIEW | - | - |
| RC-3.6 | NEW-CHECK | S1 | RC.characterization_pins_of_six_checker_functions |
| RC-3.6 | NEW-CHECK | S2 | RC.s2_t3_outcomes_pinned |
| RC-3.7 | NEW-CHECK | S1 | RC.interaction_matrix_rows |

## RC-4 P-value underflow

**RC-4.1 Current.** `_parse_p` (tests/test_release_panel.py) and the Replication section
of docs/panel-curation.md: a p-value cell is a decimal string in `(0, 1]`; a string that
is nonzero as text but whose float value underflows to `0.0` is `p-malformed` (AL-048);
and a value within one unit of the 5e-8 threshold at about seventeen significant digits
rounds onto the boundary (AL-021). The two Lp(a) rows of the shipped T4 with p-values
`6e-22136` and `2e-456` were dropped in v0.3.0 for this reason. Enforcement: NEW-CHECK
(S1: the citations resolve).

**RC-4.2 New behavior.** Parse the cell with exact decimal arithmetic instead of binary
floats. The grammar is `mantissa [eE] [sign] digits`: a mantissa of ASCII digits with at
least one digit (`5`, `5.`, `.5`, `5.25`), an optional exponent of at most `X-MAX` ASCII
digits with an optional sign; the whole cell must match, with no sign on the mantissa, no
spaces and no other character. Compare `0 < p <= 1` and the inclusive significance
threshold `P-THRESHOLD` exactly (`decimal.Decimal`, arbitrary exponent range, no
underflow). Any other string stays `p-malformed`; `p-missing` (the cell `-`) is
unchanged. A value of `0` or `0.0` stays malformed (a true zero is not a reported value),
and a value above 1 by any amount is malformed. This closes the boundary rounding of
AL-021. The machine-read constants are:

<!-- rc4-grammar:begin -->
X-MAX 7
P-THRESHOLD 5e-8
<!-- rc4-grammar:end -->

Enforcement: NEW-CHECK (S1: the grammar and the boundary on the contract's reference
implementation; S2: `_parse_p` and the `check_t4_cells` grammar), no production change
(the production build counts studies, not p-values).

**RC-4.3 Limits and expected row changes (amended: r185-S1).** Parsing only; no row is
re-expressed, and the `p-value` cell grammar is otherwise unchanged.

The exact parser recalculates rows previously dropped only because a positive decimal p-value underflowed as a float. In the frozen T4, a64204762 (rs10455872, 6e-22136) becomes counted and changes the candidate status from single-study to replicated; a87278698 (rs3798220, 2e-456) becomes counted and changes no-counted-evidence to single-study. Rows a93377763, a93518615 and a101329191 for rs11591147 also become p-eligible; their group/status result remains replicated after overlap clustering. Pin these five expected row changes. All other T4 drops/statuses, all nine currently included findings and the rendered nine-entry report remain unchanged. T1 inclusion or exclusion changes still require the S3 curation decision.

Enforcement: NEW-CHECK (S1: the base facts and the five row changes, computed by the
production replication function with the reference parser).

**RC-4.4 Fixtures.** `6e-22136`, `2e-456` and `1e-400` (underflow: parsed, significant),
`5e-8` (the boundary: significant), `5.00000000000000001e-8` and `5.0000000000000001e-8`
(above the boundary by one unit in the last digit: not significant), `1` (valid, not
significant), `0`, `0.0`, `-1e-9`, `1e+2` and `1.00000000000000001` (malformed), an
exponent of eight digits and a million-digit exponent (malformed), text. The pack must
keep the original string of the p-value, never a serialized float. Enforcement: NEW-CHECK
(S1: the fixtures on the reference implementation; S2: on `_parse_p`).

**RC-4.5 Red-first shape.** The underflow and the 17-digit boundary tests fail on the
base. Mutants: revert to float; make the threshold exclusive; accept zero; accept an
unbounded exponent. Enforcement: REVIEW.

**RC-4.6 No-change check (amended: r185-S1).** The expected row changes are exactly the
five named in RC-4.3; every other T4 row keeps its drop code and every other T4 status is
unchanged; no shipped entry of the nine changes. S1 pins the five changes by running the
production replication function over the shipped T4 once with the production parser and
once with the reference parser, and comparing the per-row drop codes and the per-rsID
statuses. Enforcement: NEW-CHECK (S1: the comparison and the characterization of
`_parse_p`; S2: the same pin on the new `_parse_p`, with the five rows moved).

**RC-4.7 Interactions.** RC-6 (non-GWAS rows carry no p-value); the disease contract C-16
(`p-malformed`, including AL-048, stands for that kind, RC-0.6). Risk: an exponent so
large that `Decimal` is slow, which the exponent bound prevents. Enforcement: NEW-CHECK
(S1: the interaction matrix rows).

**RC-4.8 Enforcement.**

| clause | kind | stage | gate |
|---|---|---|---|
| RC-4.1 | NEW-CHECK | S1 | RC.citations_resolve |
| RC-4.2 | NEW-CHECK | S1 | RC.rc4_exact_decimal_grammar_and_boundary |
| RC-4.2 | NEW-CHECK | S1 | RC.rc4_mantissa_sentence_pinned |
| RC-4.2 | NEW-CHECK | S2 | RC.s2_parse_p_exact_decimal |
| RC-4.3 | NEW-CHECK | S1 | RC.rc4_limits_text_exact |
| RC-4.3 | NEW-CHECK | S1 | RC.rc4_five_row_changes_on_the_shipped_t4 |
| RC-4.4 | NEW-CHECK | S1 | RC.rc4_exact_decimal_grammar_and_boundary |
| RC-4.4 | NEW-CHECK | S2 | RC.s2_parse_p_fixtures |
| RC-4.5 | REVIEW | - | - |
| RC-4.6 | NEW-CHECK | S1 | RC.rc4_five_row_changes_on_the_shipped_t4 |
| RC-4.6 | NEW-CHECK | S1 | RC.characterization_pins_of_six_checker_functions |
| RC-4.6 | NEW-CHECK | S2 | RC.s2_t4_row_changes_pinned |
| RC-4.7 | NEW-CHECK | S1 | RC.interaction_matrix_rows |

## RC-5 Indel normalization

**RC-5.1 Current.** `map_placement` (tests/test_release_panel.py) and the "Allele
mapping" text of docs/panel-curation.md: a ClinVar record and the dbSNP placement are
compared as written ("No normalization is performed": a representation that is not
left-anchored is `complex`); a mismatch is `?` with a reason from a closed list (among
them `span-mismatch`, `position-or-ref-mismatch`, `kind-mismatch`, `complex`); the effect
allele of an indel is
`I` or `D`. The annotator already supports `I` and `D` calls. In the shipped T1, CFTR
F508del (rs113993960) is excluded `allele-not-mappable`. Enforcement: NEW-CHECK (S1: the
citations resolve).

**RC-5.2 New behavior.** Before comparison, both records are put in one canonical form:
*trim* the shared suffix and then the shared prefix (parsimonious), then *left-align*
against a reference window from the pack (a typed `refseq:<accession>:<start>-<end>`
record captured with the other evidence and never fetched while checking). If the two
canonical forms are equal the mapping succeeds with letter `D` for a deletion or `I` for
an insertion; the kind (deletion or insertion) must agree. A pair equal as written and
accepted as a left-anchored indel by the base placement rule needs no reference window.
Any equal pair that needs normalization must pass RC-5.9 (amended: r190-F05). Anything else keeps the existing `?`
reasons, with two new reasons: `no-reference-window` (normalization is needed but no
usable window is in the pack, RC-5.9) and `normalization-mismatch` (a usable window is
present and the canonical forms differ, or a record's reference allele differs from the
window). Normalization is a pure function in `tools/evidence.py` (S2), used by the
checker and by the finder if ever extended; it never reads a genome over the network.
Enforcement: NEW-CHECK (S1: the contract's reference implementation against a
brute-force oracle; S2: `map_placement`), CODE (S2: the function in `tools/evidence.py`).

**RC-5.3 Limits.** Short indels only: the event length (the longer of the deleted and the
inserted sequence after trimming) is at most `E-MAX` bases, an owner-accepted proposal
(Q-18); a longer event, a complex event and a repeat expansion stay `?` (`complex`) or
`not_assayable`. There is no run-time normalization of the user's file: AncestryDNA raw
alleles are already `I` and `D` symbols (or absent); whether the array reports the probe
at all is a capture question (assayability stays provisional), so CFTR F508del may be
`not_covered` for every array version even when the mapping works. The machine-read bound
is:

<!-- rc5-bounds:begin -->
E-MAX 50
<!-- rc5-bounds:end -->

Enforcement: NEW-CHECK (S1: the bound on the reference implementation).

**RC-5.4 Fixtures.** An invented sequence with a repeat so that the same deletion has two
representations (left-shifted and right-shifted) plus a padded form; an insertion; a
deletion against an insertion; a window missing; a window with the wrong accession; an
event beyond the bound; and the window cases of RC-5.9. Enforcement: NEW-CHECK (S1: on
the reference implementation; S2: on `map_placement`).

**RC-5.5 Red-first shape.** The two-representations-equal test fails on the base (it
reports `span-mismatch`). Mutants: left-align to the right; skip trimming; ignore the
kind; ignore the bound; ignore the edge rule of RC-5.9. Enforcement: REVIEW.

**RC-5.6 No-change check.** Every shipped indel-free mapping outcome and every `?` reason
of the shipped tables is unchanged; a SNV record is mapped exactly as today. S1 pins the
behavior of `map_placement` on invented placements (RC-0.2). Enforcement: NEW-CHECK (S1:
the characterization of `map_placement`; S2: the table pin).

**RC-5.7 Interactions.** Call states: an `I` or `D` call outside the declared pair stays
`covered_uninterpretable`; `not_assayable` large indels stay. RC-1: indels are never
palindromic. RC-6: ClinVar-typed evidence rows use the mapped letter. Risk: a wrong
window silently produces a wrong equal; the window record carries its own hash in the
pack manifest and the checker verifies the window's accession and coordinates against the
dbSNP placement. Enforcement: NEW-CHECK (S1: the interaction matrix rows).

**RC-5.8 Enforcement.**

| clause | kind | stage | gate |
|---|---|---|---|
| RC-5.1 | NEW-CHECK | S1 | RC.citations_resolve |
| RC-5.2 | NEW-CHECK | S1 | RC.rc5_normalization_against_a_brute_force_oracle |
| RC-5.2 | NEW-CHECK | S1 | RC.rc5_equal_pair_needs_a_base_anchor |
| RC-5.2 | NEW-CHECK | S2 | RC.s2_map_placement_normalizes |
| RC-5.2 | CODE | S2 | RC.s2_normalize_function_in_evidence |
| RC-5.3 | NEW-CHECK | S1 | RC.rc5_bound_and_kind_on_the_reference |
| RC-5.4 | NEW-CHECK | S1 | RC.rc5_bound_and_kind_on_the_reference |
| RC-5.4 | NEW-CHECK | S2 | RC.s2_map_placement_fixtures |
| RC-5.5 | REVIEW | - | - |
| RC-5.6 | NEW-CHECK | S1 | RC.characterization_pins_of_six_checker_functions |
| RC-5.6 | NEW-CHECK | S2 | RC.s2_indel_free_outcomes_pinned |
| RC-5.7 | NEW-CHECK | S1 | RC.interaction_matrix_rows |
| RC-5.9 | NEW-CHECK | S1 | RC.rc5_window_edge_and_flank_rule |
| RC-5.9 | NEW-CHECK | S2 | RC.s2_checker_verifies_window_accession |

**RC-5.9 Reference window, required flank and edge (amended: r185-note).** The `E-MAX`
bound is an event-length maximum, not a guarantee of left context. The window is usable
for a record pair only if all of these hold: (i) its accession is the accession of both
records; (ii) it covers the whole span of each record, from `pos` to `pos` plus the
length of `ref` minus one; (iii) the left alignment of each record ends at a *stop base*,
a base inside the window that differs from the last base of the event, found left of the
leftmost position the event can reach; alignment that would need a base to the left of
the window's first base has no stop base. The required left flank is therefore the
distance from the record to the stop base, which depends on the repeat tract and is not
fixed; the capture takes a left flank of at least `E-MAX` bases and is repeated with a
longer window when the stop base is not inside it. No right flank is required beyond the
span of (ii), because trimming and left alignment read nothing to the right. A window
that fails (i), (ii) or (iii), including a window that is truncated at the reference
edge, is **treated as missing** (`no-reference-window`), never as a canonical mismatch; a
window that is usable and shows a reference allele that differs from a record, or two
canonical forms that differ, is `normalization-mismatch`. Enforcement: NEW-CHECK (S1: the
window cases on the reference implementation; S2: the checker verifies the window's
accession and coordinates against the dbSNP placement).

## RC-6 Non-GWAS evidence route

**RC-6.1 Current.** The evidence derivation is by category (`derive_association` in
`tools/evidence.py`): `carrier` uses ClinVar only; `trait` prefers GWAS rows (the
Replication rule over T4) and falls back to a matched ClinVar record only for the tier;
a "no GWAS row for the label" outcome excludes lactase persistence, ALDH2, ADH1B, CYP1A2
and earwax. Enforcement: NEW-CHECK (S1: the citations resolve).

**RC-6.2 New behavior.** A typed evidence row (table T6, DP-13) with source kind in
`clinvar`, `pharmgkb`, `cpic`, `guideline` or `functional`, counted by category:

| category | what counts | bar |
|---|---|---|
| `prompt`, `pgx` | `guideline` and `cpic` rows | DP-9 and PGX-3 (a guideline, or CPIC level A or B); `pharmgkb`, `clinvar` and `functional` rows are recorded as context and never count alone |
| `trait` (curiosity traits) | a *non-GWAS group*: a peer-reviewed functional or clinical study of the exact phenotype (`pmid`) or a PharmGKB clinical annotation of level 1A or 1B (typed `pharmgkb:`) | at least two independent groups, independence derived by the existing cluster rule (same PMID, cohort id or declared overlap), orientation verified (non-palindromic, or RC-1), exact label match (no proxies), and at least one group a published study; a `trait` with one group is `single_study` and excluded by the trait bar |
| `carrier` | unchanged (the ClinVar pair rule) | unchanged |

The route is a *second* way to meet the trait bar, never a way around it: a trait entry
needs GWAS replication *or* the non-GWAS bar, never a mix of one GWAS group and one weak
non-GWAS row. A finding from the route says so: `evidence.route` (an optional enum
`gwas` or `non_gwas`, absent for existing entries), and the evidence clause reads
`Evidence tier: <tier>, from published clinical and functional studies.` instead of "from
the GWAS Catalog association count" (S2 fixes the exact frame, pinned like the other
clauses). The route admits traits with the stricter bar above (owner decision Q-11).
Enforcement: NEW-CHECK (S1: the contract text is pinned; S2: the T6 grammar and checker), CODE (S2:
`derive_association` takes a `route` argument; `tools/build_panel.py`, `stage3/run.py`
and the schema field `evidence.route`).

**RC-6.3 Limits.** No p-value on non-GWAS rows; no LD proxies; no eQTL or
expression-only evidence; candidate-gene association studies without a functional
readout do not count; ClinVar `drug response` or `association` records count only as
`clinvar` context. Enforcement: NEW-CHECK (S2).

**RC-6.4 Fixtures.** Invented rows per kind and category: a guideline-only prompt
(passes), a GWAS-only prompt (fails `no-guideline`), a pharmgkb-only row (fails), two
functional groups for a trait (passes), one group (fails), overlapping groups (one
cluster), a proxy phenotype (mismatch), a palindromic marker (needs RC-1). Enforcement:
NEW-CHECK (S2).

**RC-6.5 Red-first shape.** Tests that require a `trait` or `prompt` to pass through the
route fail on the base. Mutants: let `pharmgkb` alone count; skip the independence
clustering; count a mixed GWAS and non-GWAS pair; drop the route field. Enforcement:
REVIEW.

**RC-6.6 No-change check.** `derive_association` outputs for the nine entries and for
every legacy call are unchanged; the carrier path is byte-identical. Enforcement:
NEW-CHECK (S2).

**RC-6.7 Interactions.** RC-3 (the typed inheritance sources), RC-4 (no p-values here),
RC-1 (orientation), DP-9, PGX-3. The route is the evidence interface of the new prompt
and pharmacogenomic types. Risk: it is the largest rule, because it widens what evidence
can include a marker; mitigations are the independence rule, the exact-label equality
used for disease rows, a review of the bar before code, and no trait admitted without
the owner's S3 triage. Enforcement: NEW-CHECK (S1: the interaction matrix rows).

**RC-6.8 Enforcement.**

| clause | kind | stage | gate |
|---|---|---|---|
| RC-6.1 | NEW-CHECK | S1 | RC.citations_resolve |
| RC-6.2 | NEW-CHECK | S1 | RC.contract_key_text_of_rc2_rc3_rc6 |
| RC-6.2 | NEW-CHECK | S2 | RC.s2_t6_grammar_and_checker |
| RC-6.2 | CODE | S2 | RC.s2_derive_association_route |
| RC-6.3 | NEW-CHECK | S2 | RC.s2_t6_limits |
| RC-6.4 | NEW-CHECK | S2 | RC.s2_t6_fixtures |
| RC-6.5 | REVIEW | - | - |
| RC-6.6 | NEW-CHECK | S2 | RC.s2_derive_association_outputs_pinned |
| RC-6.7 | NEW-CHECK | S1 | RC.interaction_matrix_rows |

## Interaction matrix (rules that touch one entry)

<!-- rc-interaction-matrix:begin -->
| entry kind | rules involved | note |
|---|---|---|
| G6PD A- (rs1050828) | `RC-2`, `RC-6` | on X, not palindromic (C/T, unverified), single marker, no phenotype term; the CPIC bar applies through RC-6 |
| HFE H63D (rs1799945) | `RC-1`, `RC-6` | a C/G site; needs the data-side source (Q-8); a prompt of kind `test` pairs with the existing C282Y entry only in the reader's conversation |
| HBB sickle (rs334) | `RC-1` | an A/T site; the carrier pair rule; the same data-side dependency |
| CFTR F508del (rs113993960) | `RC-5` | an indel; `not_covered` is likely; assayability unverified |
| LPA (rs10455872, rs3798220) | `RC-4`, `RC-6` | the prompt rests on a guideline; the GWAS rows only support the marker's identity and association; the exact parser makes the underflowing rows countable (RC-4.3) |
| SERPINA1 (rs28929474, rs17580) | `RC-3`, `RC-6` | codominant: a `discussion_prompt`, not a carrier entry (Q-1) |
| TPMT (rs1800462 C/G) | `RC-1` | an unresolved defining marker makes the gene `partial` (PGX-7, PGX-8) |
<!-- rc-interaction-matrix:end -->

Enforcement: NEW-CHECK (S1: each row's rule set is pinned, and the rows that the
reference implementations can decide are run through them).

## Definition-of-done map

V3: RC-0 to RC-6 with the fixtures, red-first tests, mutants and no-change checks named
above. Each rule group is its own S2 BUILD (RC-0.7) and has its own review scope, with a
verdict per rule inside the paired reviews (Q-10). S1 delivers this contract, the
characterization pins, and the reference implementations of RC-1, RC-4 and RC-5 that the
S2 checkers must agree with.
