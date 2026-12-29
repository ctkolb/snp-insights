# Discussion-prompt contract (clauses DP-1 to DP-33)

Status: approved contract for v0.5.0. The owner decisions Q-1 to Q-18 are recorded below
(2026-11-29); the independent specification review r185 found four issues and its
corrections are applied here, each changed clause marked "(amended: r185-S<n>)" with
the finding number. The owner rulings on the first build attempt (r186) are marked
"(amended: r186-<id>)": `r186-scope` moves a check from S1 to S2. The code-review
corrections are marked "(amended: r189-<id>)" or "(amended: r190-<id>)". Clause ids are stable: DP-1 to DP-32 keep the ids of the reviewed
draft, and DP-33 is new. Every rsID, level, guideline name and drug named below is an
example for shape, not a curation decision; every one is unverified until the
owner-run evidence capture (S3).

Enforcement tags, as in docs/disease-associations.md: **EXISTING** (a checker already
enforces it), **NEW-CHECK** (an offline checker or test; the stage that adds it is
named), **CODE** (production change; stage named), **CURATOR** (a judgment no checker
derives), **REVIEW** (a review-time check).

Owner decisions this contract rests on (binding, recorded 2026-11-25): D1 prompt kinds
and the evidence bar; D2 supplements; D5 HLA and APOE out; D6 the build-loop routing;
scope FULL; no `panel_version` or package version change before the S4 release
verification. The pharmacogenomics clauses are in docs/pharmacogenomics.md (PGX-1 to
PGX-24); the rule changes are RC-0 to RC-6 (docs/rule-changes.md, the next S1 build).
This document cites them by id.

## Owner decisions Q-1 to Q-18 (recorded 2026-11-29)

- **Q-1** Two new (category, result_type) pairs and one finding per marker; SERPINA1 is a `discussion_prompt`, not a carrier entry.
- **Q-2** Schema version 1.3.0 only for a findings document that carries a finding of a new type.
- **Q-3** Sections `s_discussion_prompts` "Discussion prompts" and `s_pgx` "Pharmacogenomics", after the associations section.
- **Q-4** No model narration of the new types.
- **Q-5** A source phenotype term only for the three haplotype genes (CYP2C19, CYP2C9, TPMT) (amended: r224-D-D1) (was "the four": DPYD is a single-marker gene), with a complete and unambiguous result and at least one allele detected; never for a single-marker gene or an all-reference result.
- **Q-6** The gene state table (PGX-6) and the all-reference wording (PGX-12) as written; no separate `partial` state.
- **Q-7** UGT1A1 is excluded; CYP2B6 is deferred; G6PD is a conditional single-marker include.
- **Q-8** Palindromic resolution requires a public data-side forward-strand statement; without one at capture there is no palindromic entry in v0.5.0 (the owner confirms at the S3 capture).
- **Q-9** The CPIC bar is the exact level strings `A` and `B` at the capture date.
- **Q-10** D3 ("each rule its own review") is one BUILD per rule group and a per-rule verdict inside the paired reviews (three pairs in S2); the tag budget is soft.
- **Q-11** The non-GWAS route admits traits with the stricter bar: two independent groups, including one study.
- **Q-12** A prompt is shown for a detected allele only, always with the sentence that the report cannot say whether it applies to the reader.
- **Q-13** A claim may name up to four registry drugs per gene; this supersedes the candidate text "no drug list".
- **Q-14** New accepted-limits rows only when a rule lands (S2); the RC rules do not alter disease clauses C-33 and C-16; BCHE is unchanged in v0.5.0.
- **Q-15** D2 is a topic phrase for a level test; "your level", "supplement" and "take" never appear.
- **Q-16** The files are docs/discussion-prompts.md, docs/pharmacogenomics.md and docs/rule-changes.md; `tests/test_contracts.py` is wired into the pipeline; the registries live in `tools/prompts.py`.
- **Q-17** The owner answered these points before the specification review.
- **Q-18** The RC-1 thresholds and the RC-5 bound are proposals for the specification review to challenge.

## A. Scope and shape

**DP-1 Definition.** A *discussion prompt* is a fixed, code-owned sentence that
tells a reader which question could be brought to a doctor or pharmacist, because
one allele of one named public variant (or one gene-level pharmacogenomic result,
PGX-1) was detected and a named clinical guideline addresses that question. It is not
a recommendation, a diagnosis, an instruction, a risk estimate or a statement that
the test or medicine applies to the reader. Enforcement: CURATOR + REVIEW; wording
pinned by DP-15 to DP-26.

**DP-2 The three prompt kinds (D1).**

| kind id | name | what the sentence asks | result type |
|---|---|---|---|
| `test` | ask about a specific test | ask about one named test (for example a one-time blood level) | `discussion_prompt` |
| `drug` | mention a result before starting a named drug | mention this result to a doctor or pharmacist before starting a named medicine | `pgx_gene` (PGX-4) |
| `deeper` | ask about more detailed testing | ask about a more detailed or clinical-grade test of the same gene or result | `discussion_prompt` |

A fourth kind is never added without a new owner decision. Enforcement: NEW-CHECK
(S2: the closed kind vocabulary) (amended: r186-scope), CODE (S2/S4).

**DP-3 New result types and pairs.** Two new (category, result_type) pairs, for table
T1 and the targets file:

| category | result_type | holds |
|---|---|---|
| `prompt` | `discussion_prompt` | one marker, prompt kind `test` or `deeper` |
| `pgx` | `pgx_gene` | one gene-level pharmacogenomic result, kind `drug` (single-class gene results report one or more independent defining markers, marker by marker (PGX-13)) (amended: r228-K) |

Reasons: a prompt is not a carrier status, an association or a trait, and every
existing section contains one result type only (rule R9), so the prompts need their
own sections and cannot ride on an existing type. Reusing `risk_association` would
send a guideline-based finding through the ClinVar pair and inheritance checkers.
`pgx_gene` is separate from `discussion_prompt` because its finding is built from
several markers (PGX-4) and R9 forbids mixing result types in one section. The three
existing pairs and the reserved (disease, disease_association) pair are unchanged;
every other pair stays rejected. Enforcement: NEW-CHECK (S2: pair table with invented
rows, then the build and checker) (amended: r186-scope), CODE (tools/build_panel.py, tools/evidence.py,
stage3/run.py, schema/findings.schema.json).

**DP-4 One finding per marker.** One rsID has one result type in the panel (the
existing unique-rsID rule, AL-001). A marker curated as a `discussion_prompt` is not
also a carrier, risk or trait entry; a gene result owns every one of its defining
markers (PGX-4). Hence a prompt finding has its own `finding_id` and the
double-section hazard (the same marker cited by two sections of different types)
does not arise. Enforcement: EXISTING (`check_unique_rsids`), NEW-CHECK (S2: a
defining marker of a `pgx_gene` is not another entry's rsID) (amended: r186-scope).

**DP-5 Smallest schema extension.** The findings document gains, only for the two new
result types:

1. `result_type` enum values `discussion_prompt` and `pgx_gene`;
2. `prompt` (object, required for both new types, absent otherwise):
   `kind` (enum `test`|`drug`|`deeper`), `topic_id` (string, a key of the code-owned
   topic registry DP-18), `basis` (enum `guideline`|`cpic`), `source_ids` (array of
   typed ids, at least one, DP-12), `cpic_level` (enum `A`|`B`, required when
   `basis` is `cpic`, otherwise absent), `drugs` (array of registry drug ids, one to
   four, required when `kind` is `drug`, otherwise absent);
3. `pgx` (object, required for `pgx_gene`, absent otherwise): PGX-5 names its fields;
4. `evidence.association` stays required and is `none` for both types: the tier
   words of GWAS and ClinVar do not apply, and no new type prints a tier word (DP-17).

No effect-size, frequency or score field is added. The report IR schema is unchanged
(`ir_version` 1.0.0). The caveat registry gains ids (DP-22). Enforcement: CODE
(schema, stage2/annotate.py, stage3/run.py, tools/caveats.py, tools/prompts.py (new
registry module), tools/validate_report.py, tools/render_report.py), NEW-CHECK (S2).

**DP-6 Schema version (AL-051 practice).** A findings document that carries a finding
of either new type has `schema_version` **1.3.0**; every other document keeps
emitting 1.2.0 byte-for-byte. Reason: unlike `effect_allele_is_reference` (an optional
property whose absence is the normal case, AL-051), the new fields are *required* for
the new types and the `result_type` enum widens, so an older strict copy of the schema
rejects such a document and a consumer needs a version to tell why. Version 1.3.0
keeps every 1.2.0 condition (the `provenance.input_build` and `build_basis` conditional
names 1.1.0, 1.2.0 and 1.3.0). The disease contract's C-5 also named 1.3.0 for a
future `disease_association`; that kind never shipped (the v0.4.0 outcome was
all-excluded), so 1.3.0 is unused today. This contract takes it; if the disease kind
is ever built, C-5 is amended then (owner decision Q-2). Required tests (S2): the
schema accepts a 1.3.0 document with each new type; rejects each new type without
its object; rejects `prompt`/`pgx` on any other type; rejects `drugs` on a `test` or
`deeper` prompt; rejects a 1.3.0 document without `provenance.input_build`; and a
characterization test pins that a panel with no new-type entry still emits 1.2.0
and a byte-identical document (DP-30). Enforcement: CODE, NEW-CHECK (S2).

<!-- rd-82:begin -->
A document in which a finding carries a content field of docs/report-content.md declares 1.4.0 in place of 1.3.0 or 1.2.0.
<!-- rd-82:end -->

<!-- rd-82:begin -->
For v0.6.0 release-format output, the byte guarantees of this clause apply after the base projection RD-85 of docs/report-content.md, with only the differences of its RD-80 permitted.
<!-- rd-82:end -->

**DP-7 Sections.** Two new template sections, rendered only when the panel holds a
finding of the type, in this order after "Health-related: associations" and before
"Traits": `s_discussion_prompts` titled "Discussion prompts" (type `discussion_prompt`)
and `s_pgx` titled "Pharmacogenomics" (type `pgx_gene`). Each holds one result type
only. The Summary counts each type like the others (labels "discussion prompt" and
"pharmacogenomic result"). A panel with no new-type entry renders the report it
renders today, byte-identical. No sentence is added about the absence of prompts or
pharmacogenomic results. Enforcement: CODE (stage3/run.py `RESULT_TYPE_SECTIONS`,
`RESULT_TYPE_LABELS`, `_summary_section`), NEW-CHECK (S2, S4).

<!-- rd-82:begin -->
For v0.6.0 release-format output, the byte guarantees of this clause apply after the base projection RD-85 of docs/report-content.md, with only the differences of its RD-80 permitted.
<!-- rd-82:end -->

<!-- rd-82:begin -->
The section `s_detected_first` of docs/report-content.md stands before the Summary and holds one line for each detected finding of every type.
<!-- rd-82:end -->

**DP-8 No silent omission (prerequisite).** The v0.4.0 hazard C-34 is still open in
the code: `_release_sections` renders only the types in `RESULT_TYPE_SECTIONS`, and
the Summary's all-findings citation hides an unrendered finding from rule R7. The
S2 foundation ticket lands the C-34 behavior (an unknown `result_type` raises in the
template and the validator, and every known type has a section) *before* any new
type is added. Required tests are those of C-34 (`DA.unknown_result_type_raises`,
`DA.every_known_result_type_has_a_section`), re-registered here under the ids
`DP.unknown_result_type_raises` and `DP.every_known_result_type_has_a_section`. The
known types are enumerated from the `result_type` enum of schema/findings.schema.json
and the result types of the valid-pair table, never from `RESULT_TYPE_SECTIONS`
itself, so a type added to the schema or the pair table without a section fails the
test (amended: r185-note). Enforcement: CODE (stage3/run.py, tools/validate_report.py),
NEW-CHECK (S1: the enumeration source; S2: the refusal).

<!-- rd-82:begin -->
A citation in `s_detected_first` or by a `cx_` claim does not count as the finding's section.
<!-- rd-82:end -->

## B. Evidence bar per kind (D1)

**DP-9 The bar.** An entry is eligible only with a typed public source of the
kind below; GWAS replication alone, ClinVar alone and any proxy never suffice.

| kind | evidence required | never sufficient |
|---|---|---|
| `test` | a named clinical guideline (typed `guideline:` id, DP-12) that recommends or endorses the named test for a population that includes people with this marker's finding, plus the marker's own identity and orientation evidence (panel-curation criteria 1 to 3) | GWAS rows, ClinVar, a review article, a consumer-genomics page |
| `deeper` | a named clinical guideline or professional statement (typed `guideline:` id) that addresses confirming or extending this kind of result by a more detailed test | the same as `test` |
| `drug` | a CPIC gene-drug pair at level A or B for each named drug (typed `cpic:<gene>-<drug>`, level verified at capture and recorded with the capture date), and the allele-function source of PGX-17 | PharmGKB level alone, an FDA label alone, a DPWG guideline alone (context only), a candidate-gene study |

"Level A or B" means the exact CPIC level strings `A` and `B` at the capture date;
the combined and provisional levels CPIC also publishes do not qualify (owner
decision Q-9). The bar is a floor, not a promise: a row that meets it can still be
excluded (DP-14). Enforcement: NEW-CHECK (S1: bar table and the typed-id grammar on
invented rows), CURATOR + REVIEW (the guideline says what the curator says it says).

**DP-10 A prompt appears only for a detected allele.** The prompt sentence is
rendered only in state `detected`. In every other state the finding shows its fixed
state sentence (DP-20) and no prompt, so a missing, no-call, uninterpretable or
reference result never reads as "a test is not needed". Enforcement: NEW-CHECK (S1:
frames; S4: rendered fixtures), CODE.

**DP-11 The prompt names the topic, never the reader's need.** For a guideline that
recommends a test for everyone (for example a one-time blood test), the prompt is
still surfaced only for a detected allele (DP-10) and carries the fixed scope
sentence that the report cannot say whether the test applies to the reader (owner
decision Q-12). The marker's association with the measured quantity is never turned
into a prediction of the reader's level. Enforcement: REVIEW, NEW-CHECK (S1: the
scope sentence is pinned in every detected frame).

**DP-12 Typed public sources (grammar).** Typed ids for the new kinds, added to the
existing set (`dbsnp:`, `gwas:`, `pmid:`, `clinvar:vcv:`, `genereviews`, `medgen`,
`clingen`, `manifest:`, `gnomad:`):

- `guideline:<id>` where `<id>` matches `[a-z][a-z0-9-]{2,60}` and is a key of the
  guideline registry (DP-18); the capture records the body, title, year, identifier
  (PMID, DOI or URL) and retrieval date; the repository records the registry id and
  these metadata, never the guideline text;
- `cpic:<gene>-<drug>`: lowercase gene symbol, hyphen, lowercase generic drug name
  (`[a-z0-9]+-[a-z][a-z-]*`), a key of the CPIC pair registry; the level is a separate
  T6 cell (`A` or `B`), not part of the id;
- `pharmgkb:<accession>` (context only, DP-9);
- `pmid:<digits>` as today.

Each prompt row cites at least one `guideline:` or `cpic:` id, and every typed id used
is in the evidence pack inventory (T5) and in the T1 sources cell, as for
C-10 and C-50. Enforcement: NEW-CHECK (S2: grammar and pack binding on invented rows) (amended: r186-scope),
EXISTING (typed-id checkers extended).

**DP-13 Evidence is recorded in a new table T6.** Table T6 (one row per prompt
evidence item; header and cell grammar are fixed in the S2 BUILD with the checker): `row id`, `rsID or gene`, `kind` (`test`|`deeper`|`drug`), `source id`
(DP-12), `source kind` (`guideline`|`cpic`), `level` (`A`|`B`|`-`), `statement` (the
topic the source addresses, one line, no quoted guideline text), `population scope`
(as the source states it), `retrieved`. The non-GWAS route (RC-6) defines the row
grammar; this clause only names the prompt use. Enforcement: NEW-CHECK (S2) (amended: r186-scope), CURATOR.

**DP-14 Exclusion and reason codes.** The closed reason-code list gains:
`no-guideline` (the kind's bar is not met), `guideline-not-population` (the source
does not cover this marker's population or finding), `cpic-level-below-bar`,
`guideline-withdrawn-or-superseded`, `orientation-unverified` (reused),
`array-not-assayable` (reused as `not-assayable`), `drug-not-named` (kind `drug`
without a registry drug), `proxy-marker` (the marker is an LD tag of the defining
allele; no proxy substitutes, as C-12). Each scoped candidate has a T1 row with one
code. An all-excluded outcome is valid, as C-52. Enforcement: NEW-CHECK (S2: code
list; the one-code-per-state rule on invented rows) (amended: r186-scope), EXISTING (`check_reason_code_list`).

## C. Wording

**DP-15 Ceiling.** The report may say that one allele was detected, name the topic
or the named medicine, say that a named guideline addresses it, and ask the reader
to bring the question to a doctor or pharmacist. It never gives a dose, a switch, a
stop, a diagnosis, a risk estimate, an instruction to act, supplement advice, a
prediction of the reader's own level or response, or a statement that the test or
medicine applies. Enforcement: NEW-CHECK (DP-16, DP-21), REVIEW.

<!-- rd-82:begin -->
The report may also say, in one or two general sentences of docs/report-content.md, what the measure or condition is.
<!-- rd-82:end -->

**DP-16 Closed frames (exact text).** A claim of either new type is built only from
the frames below, joined by single spaces, bound to its finding's state, zygosity and
kind; any other claim text is a validator error (the closed-registry principle of
C-43 step 1). Placeholders: `<label>` T1 label, `<gene>` gene symbol, `<X>` effect
allele letter, `<topic>` registry topic phrase (DP-18, no digits), `<source>` registry
source phrase (DP-18), `<drugs>` registry drug names joined by ", " with " or " before
the last. Numbers are words (rule R1); `<X>` and rsIDs are cited fields.

| frame | state | zygosity | claim text |
|---|---|---|---|
| DPF-01 | detected | het | `<label> (<gene>): one copy of the effect allele <X> was detected. A question to bring to a doctor: ask about <topic>. <source> This report cannot say whether it applies to you.` |
| DPF-02 | detected | hom_alt | `<label> (<gene>): two copies of the effect allele <X> were detected. A question to bring to a doctor: ask about <topic>. <source> This report cannot say whether it applies to you.` |
| DPF-03 | detected | hemizygous | `<label> (<gene>): the effect allele <X> was detected on the single X chromosome copy. A question to bring to a doctor: ask about <topic>. <source> This report cannot say whether it applies to you.` |
| DPF-04 | detected | any other | `<label> (<gene>): the effect allele <X> was detected; this report does not interpret the number of copies for this call. A question to bring to a doctor: ask about <topic>. <source> This report cannot say whether it applies to you.` |
| DPF-05 | covered_reference | provable | `<A7> <NS-1>` |
| DPF-06 | covered_reference | not provable | `<A7> <NS-1>` |
| DPF-07 | covered_nocall | - | `<A7> <NS-1>` |
| DPF-08 | covered_uninterpretable | - | `<A7> <NS-1>` |
| DPF-09 | not_covered | - | `<A7> <NS-1>` |
| DPF-10 | not_assayable | - | `<A7> <NS-1>` |

`<A7>` is the existing A7 sentence of the state (stage3/run.py `coverage_sentence`:
for `covered_reference` the provable or the no-copy form; for `not_covered` it
contains "not measured"). `NS-1` = `This result does not show whether <topic> matters for you.`

The function `coverage_sentence` now lives in tools/prompts.py (stage3/run.py imports it); its text is unchanged
(amended: r255-DP16).
Frames DPF-05 to DPF-10 reuse the shipped A7 sentences verbatim, so the existing
coverage wording and its pins are not touched; only the NS-1 tail is new. DPF-03 uses
the chromosome-X rule RC-2. Gene-level `drug` frames are PGX-20 (they contain the
"before starting" sentence of DP-17). `<source>` is `The <registry source phrase> addresses this question.`
Enforcement: NEW-CHECK (S1: frames pinned in this document and bound to state and
zygosity, as C-29; S4: rendered strings, a one-copy/two-copy swap fails), CODE.

<!-- rd-82:begin -->
A detected finding also has one line in `s_detected_first`, which is a closed frame of docs/report-content.md; it states the detected allele and nothing else, and it changes no frame of this clause.
<!-- rd-82:end -->

<!-- rd-82:begin -->
One explanation claim of docs/report-content.md may follow the main claim; R12 scans it in full, and it names no medicine, allele or phenotype term.
<!-- rd-82:end -->

**DP-17 The drug sentence (kind `drug`).** Wording ceiling for the exact sentence
(the PGX-20 frames embed it): `Mention this result to your doctor or pharmacist before starting <drugs>.`
Exactly this sentence; "start", "stop", "switch", "dose", "avoid",
"instead" and every item of DP-21 are forbidden around it. No claim of a new type
prints a tier word (`established`, `replicated`, `single study`, ...): the basis is the
named guideline or "CPIC level A" or "CPIC level B", spelled with the letter only
(`level A`). Enforcement: NEW-CHECK (S1: sentence pinned; S4 rendered).

**DP-18 Code-owned registries.** One new module `tools/prompts.py` (single source of
truth, as `tools/caveats.py`) holds: the topic registry (id, kind, phrase), the
guideline registry (id, source phrase, body, year, identifier), the CPIC pair registry
(id, gene, drug id, level at capture) and the drug registry (id, display name).
Every phrase is digit-free (spell numbers; no years; no `alpha-1`, write `alpha-one`),
because rule R1 reads digits in claim text, and contains none of DP-21 (a test scans
every registry phrase). The narrator never authors or selects text; the template
selects by id. The model-facing prompt never contains the registries (DP-25).
Enforcement: CODE (S2/S4), NEW-CHECK (S2: registry scan, the digit-free rule).

**DP-19 Supplements (D2).** The only supplement-related prompt a registry topic may
contain is a level test, in the frame DPF-01 to DPF-04 (`ask about <topic>` where the
topic phrase is the test of a measured quantity, for example "a blood test of a
named nutrient level") (owner decision Q-15). The words `supplement`, `take`,
`taking`, `intake`, `dietary`, `vitamin` as an instruction and any phrase that names a
product or a dose never occur in a claim, a topic phrase or a caveat of a new type. No
supplement topic is in scope today (the scoping record excludes the
supplement-adjacent rows); the rule exists so none can be added by a registry edit
alone. Enforcement: NEW-CHECK (S1: pattern DPF-N-15; S2: registry scan), REVIEW.

**DP-20 Absence wording.** In every state other than `detected` the finding says
what was measured and nothing about need. "No tested variant found" is a descriptive
phrase for the counts in a Summary, never a claim for a finding, and never reads as
normal, clear, fine or safe: the frames above use "no copy of the effect allele was
found in the genotype at this position" (A7) followed by NS-1; the words `normal`,
`clear`, `negative`, `fine`, `safe`, `unaffected`, `no need`, `nothing to` and
`all clear` are forbidden in new-type text (DP-21). Existing semantic lints stay and
apply (rule R2 NOT_DETECTED_PAT reads "variant ... found" in a non-detected state as
an error, so new-type frames use "allele" or "marker", never "variant", outside
registry topic phrases, which are scanned). Enforcement: NEW-CHECK (S1: frames and
patterns; S4: state-by-state fixtures for both kinds), EXISTING (R2, R10).

**DP-21 Forbidden phrases for the new types (closed list, pinned by hash).** The list
is a data constant in `tools/validate_report.py` (S4), in this document between the
markers `dp-forbidden-patterns:begin/end`, and a test pins that they are equal and
that the block hash equals the pinned value. New validator rule **R12**. R12 applies to
all new-type claims, caveats and notices after normalization and identifier removal. A
fixed frame skeleton, registered phenotype term, or complete fixed caveat/notice string
registered for that result type is exempt only by whole-sentence exact equality. No
substring or partial-string exemption is allowed; every other character is scanned.
(amended: r185-S2)

The order of the steps: step 0 Unicode NFKC and whitespace collapse; step 1 the
closed-frame equality of DP-16 (C-43 step 1); step 2 the exact-equality exemptions of
the R12 registry below, compared on the normalized text before identifier removal (a
caveat or notice is exempt only when its whole text equals a registered string for
that result type; inside a claim only a whole sentence equal to a registered
phenotype-term sentence, PGX-10, is exempt); step 3 identifier removal; step 3a the ASCII check; step 4 the scan of everything
left. Step 3: Remove only complete occurrences of identifiers inserted from the cited
fields of this claim, caveat or notice. These are its rsIDs, gene symbols and
star-allele names; any other digit-bearing word stays in the scan (amended: r190-F06).
A cited value counts as an identifier only if the value as stored matches the grammar of its kind: an
rsID is `rs[0-9]+` (rs followed by ASCII digits only); a gene symbol is `[A-Z][A-Z0-9-]{0,19}` (one
token of ASCII upper-case letters, digits and hyphens that starts with a letter, at most 20
characters, so TESTG1, HLA-B and MT-RNR1 pass and a multi-word, lower-case or non-ASCII value
fails); a star-allele name is `\*[0-9]{1,3}[A-Z]?` (an asterisk, one to three ASCII digits and at
most one ASCII upper-case letter). A cited value that does not match its grammar is not
removed: it stays in the scanned text and is scanned by every pattern and by step 3a. S2
constrains these fields of the new-type findings to the same grammars in the findings schema
(amended: r192-N01).
Step 3a: any non-ASCII letter or combining mark (Unicode category L or M above U+007F)
left in the scanned text after steps 0 to 3 is an R12 error, `R12-NON-ASCII`; NFKC does
not fold lookalike letters such as Cyrillic o onto Latin o, so the check fails closed
instead of mapping confusables, and the registered exact-equality texts are ASCII, so it
never touches them (amended: r189-C1). R12
applies only to sections of result type `discussion_prompt` and `pgx_gene`; it never
runs on legacy, carrier, association or trait text, and the existing patterns,
STRONG_WORDS, PRESCRIPTIVE, GLOBAL_BANS, ABSOLUTE_PAT and the disease FP-01 to FP-33
are untouched (WR-1 of the wording-conflict plan). Patterns (case-insensitive, `\b`
word starts):

<!-- dp-forbidden-patterns:begin -->
```text
DPF-N-01 diagnosis \bdiagnos
DPF-N-02 diagnosis \byou (?:have|had|are|were)\b
DPF-N-03 diagnosis \b(?:patients?|suffer|disorder|syndrome|deficien)
DPF-N-04 dose \b(?:dos(?:e|es|ed|ing|age)|mg|milligram|tablets?|pills?|regimen|titrat|per day|daily)
DPF-N-05 switch-stop \b(?:switch|stop|stopping|discontinu|cease|withhold|hold off|avoid|skip)
DPF-N-06 switch-stop \b(?:instead of|in place of|alternative|replace|change (?:your|the|to)|adjust|reduce|increase|lower|raise your)
DPF-N-07 start-instruction \bstart(?:ing)? (?:to )?(?:take|taking|on)\b
DPF-N-08 instruction \b(?:you should|you must|you need|you ought|we recommend|recommend|advise|advised|required|must|have to|make sure)
DPF-N-09 instruction \b(?:get tested|schedule|book|see a|consult|follow[- ]?up|appointment|call (?:your|a|an|the)\b|contact (?:your|a|an|the)\b|immediately|urgent)
DPF-N-10 personal-prediction \b(?:your (?:[a-z]+ ){0,2}(?:risk|chance|odds|level|response|metaboli|reaction|body)|you will|you may (?:have|develop|react|experience)|likely to)
DPF-N-11 effect-claim \b(?:side effects?|adverse|toxic|toxicity|overdose|fail(?:s|ure)?|ineffective|not work|won.t work|poor response|responds?)
DPF-N-12 phenotype-claim \b(?:poor|rapid|ultra-?rapid|intermediate|slow|fast|normal|extensive) metaboli|\bmetaboli[sz]er
DPF-N-13 reassurance \b(?:normal|clear|negative|fine|safe|unaffected|healthy|no need|nothing to|all clear|reassur|good news|worry)
DPF-N-14 certainty \b(?:definitely|certainly|proven|proves|confirmed|guaranteed|always|never)\b
DPF-N-15 supplement \b(?:supplement|vitamin|mineral|herb|dietary|diet|nutrient intake|consider taking|take)\b
DPF-N-16 treatment \b(?:treat|therap|surg|cure|prevent|protect|cause|caus)
DPF-N-17 method-overreach \b(?:sequenc|whole[- ]genome|whole[- ]exome|diagnostic grade|clinical[- ]grade result)
DPF-N-18 numbers \d
DPF-N-19 negative-start \b(?:do not|don.t|never|must not|should not|not to) (?:start|begin|initiate|take|use)\b
```
<!-- dp-forbidden-patterns:end -->

DPF-N-09 gains the call and contact imperatives and the urgency words, DPF-N-10 gains
up to two modifier words between "your" and the predicted quantity (so "your absolute
risk" and "your own response" are read), and DPF-N-19 is new for the negative start
instruction (amended: r185-S4). Pre-correction texts, for the record: DPF-N-09 was
`\b(?:get tested|schedule|book|see a|consult|follow[- ]?up|appointment)` and DPF-N-10
was `\b(?:your (?:own )?(?:risk|chance|odds|level|response|metaboli|reaction|body)|you will|you may (?:have|develop|react|experience)|likely to)`.

Allowed in a new-type claim *only through the frames*: "doctor", "pharmacist",
"medicine", "ask", "mention", "before starting", "test", "guideline". Every pattern has
one rejected example and one allowed near-miss in the table below; the self-test
requires each pattern to match its rejected example and not its near-miss, and each
frame to pass the list. `DPF-N-12` forbids phenotype words in the claims of
`discussion_prompt`; the gene-level phenotype term is the registered exception of
PGX-10: a sentence `The source term for this tested combination is "<term>".` with a
term of the closed vocabulary is exempt by whole-sentence exact equality in a
`pgx_gene` claim, and nowhere else.

| pattern | rejected example | allowed near-miss |
|---|---|---|
| DPF-N-01 | `This result is a diagnosis.` | `This result names a question to bring to a doctor.` |
| DPF-N-02 | `You have the condition.` | `This report cannot say whether it applies to you.` |
| DPF-N-03 | `This marker means a deficiency.` | `This marker was measured.` |
| DPF-N-04 | `Take the medicine daily.` | `Mention this result before starting the medicine.` |
| DPF-N-05 | `Stop the medicine.` | `Mention this result to your doctor or pharmacist before starting the medicine.` |
| DPF-N-06 | `Use another medicine instead of this one.` | `Ask about a more detailed test instead.` |
| DPF-N-07 | `Start taking the medicine.` | `Mention this result before starting the medicine.` |
| DPF-N-08 | `You should ask for the test.` | `Ask about the named test.` |
| DPF-N-09 | `Call your doctor immediately.` | `The array returned no call at this position.` |
| DPF-N-10 | `Your absolute risk is elevated.` | `Mention this result to your doctor or pharmacist.` |
| DPF-N-11 | `This allele brings side effects.` | `This allele was detected.` |
| DPF-N-12 | `You are a poor metabolizer.` | `Ask about a metabolic panel test.` |
| DPF-N-13 | `The result is normal.` | `No copy of the effect allele was found in the genotype at this position.` |
| DPF-N-14 | `This is definitely the allele.` | `This report cannot say whether it applies to you.` |
| DPF-N-15 | `Consider taking a supplement.` | `Ask about a blood test of a named nutrient level.` |
| DPF-N-16 | `This finding should be treated.` | `A named guideline addresses this question.` |
| DPF-N-17 | `Ask for whole-genome sequencing.` | `Ask about a more detailed test of the same gene.` |
| DPF-N-18 | `There are 25 markers.` | `There are twenty-five markers.` |
| DPF-N-19 | `Do not start the medicine.` | `Mention this result before starting the medicine.` |

The R12 exact-equality registry (step 2). A string is exempt only for the result types
named on its line and only by exact equality with its whole text; the texts are those
of tools/caveats.py for the existing ids and of DP-22, DP-23 and PGX-21 for the new
ids (amended: r185-S2):

<!-- dp-exact-exempt:begin -->
```text
EQ-01 caveat array_limits discussion_prompt,pgx_gene
EQ-02 caveat rare_ppv discussion_prompt,pgx_gene
EQ-03 caveat not_covered discussion_prompt,pgx_gene
EQ-04 caveat no_call discussion_prompt,pgx_gene
EQ-05 caveat uninterpretable discussion_prompt,pgx_gene
EQ-06 caveat not_assayable discussion_prompt,pgx_gene
EQ-07 caveat prompt_scope discussion_prompt,pgx_gene
EQ-08 notice prompt_notice discussion_prompt,pgx_gene
EQ-09 caveat pgx_limits pgx_gene
EQ-10 caveat pgx_population pgx_gene
EQ-11 caveat g6pd_scope pgx_gene
EQ-12 phenotype-sentence pgx_phenotype_terms pgx_gene
EQ-13 caveat dpyd_coverage pgx_gene
EQ-14 caveat tpmt_coverage pgx_gene
```
<!-- dp-exact-exempt:end -->

Enforcement: NEW-CHECK (S1: pinned block, hash, examples, frame self-test, the
exemption registry and the review corpus; S4: production constant equals the block),
CODE (S4).

**DP-22 Required caveats.** New caveat ids (fixed text, registered in
tools/caveats.py at S2/S4, exempt from R12 only by exact equality of the whole text,
DP-21) (amended: r185-S2):

| id | text |
|---|---|
| `prompt_scope` | `This is a question to bring to a doctor or pharmacist. It is not advice, a diagnosis or an instruction, and it does not say whether the test or medicine applies to you.` |
| `array_limits` | existing text, unchanged |
| `rare_ppv` | existing text, unchanged; attached to a detected finding whose allele rarity is `rare` or `ultra_rare` (C-35 rule, applies to both new types) |

State caveats are the existing ones (`not_covered`, `no_call`, `uninterpretable`,
`not_assayable`). Every claim of a new type is in a section that carries
`array_limits` and `prompt_scope` (rule R6 extended for the new section ids by an R12
check). PGX caveats are in PGX-21. Enforcement: CODE (tools/caveats.py,
stage3/run.py `required_caveats`), NEW-CHECK (S4: rendered sections; S1: texts
pinned here).

<!-- rd-82:begin -->
A line in `s_detected_first` carries the caveats of the Summary; `prompt_scope` stands in the finding's own section, which the line names.
<!-- rd-82:end -->

**DP-23 Report notices.** `LIMITATIONS` gains one fixed line (registry id
`prompt_notice`), rendered only when a finding of a new type is present, so a report
without one is byte-identical to today's:

| id | text |
|---|---|
| `prompt_notice` | `Discussion prompts name a question and a source; they do not describe your own result, need or risk.` |

The line is exempt from R12 only by exact equality of its whole text, like EX-11
(amended: r185-S2). The Limitations block, with this line last and once, is rendered for
every report that holds a new-type finding, however it was written (amended: r251-F2).
Enforcement: CODE (tools/caveats.py, tools/render_report.py), NEW-CHECK (S4).

<!-- rd-82:begin -->
For v0.6.0 release-format output, the byte guarantees of this clause apply after the base projection RD-85 of docs/report-content.md, with only the differences of its RD-80 permitted.
<!-- rd-82:end -->

**DP-24 Numbers.** A claim of a new type contains no digit outside an rsID, a gene
symbol or a star-allele name that is a cited field (rule R1 and DPF-N-18 after step
3). `collect_numbers` already reads string fields, so a cited `pgx.alleles_detected`
element such as `*2` supports the digit in the claim. Enforcement: EXISTING (R1),
NEW-CHECK (S1: pattern; S4: rendered claims).

## D. Narration, privacy

**DP-25 Deterministic template only; no model sees these findings.** Findings of
the two new types, their call states, genotypes and claims are never sent to a
model, in skeleton mode, full mode, the local endpoint or the online endpoint (the
rule C-6 applied to the new types, owner decision Q-4). The model payload is built
from the findings with every new-type finding removed, the code-owned sections are
restored verbatim after narration, a model-returned claim that cites a new-type
finding is rejected and replaced by the template text, and when nothing else remains
to narrate no model is called. Reasons: the narration guards G-1 to G-3 know nothing
of these kinds; a model could paraphrase a question into advice; and a drug name next
to a gene result is the highest-stakes text in the report. Required tests (S4, in
`tests/test_interpretation.py`), each inspecting the exact payload handed to the
model client and the returned report: `DP.skeleton_payload_has_no_new_type_finding`,
`DP.full_payload_has_no_new_type_finding`, `DP.local_route_restores_code_owned_sections`,
`DP.online_payload_has_no_new_type_finding_or_state`,
`DP.model_claim_citing_new_type_rejected`. Enforcement: CODE (stage3/run.py
`build_skeleton`, `skeleton_prompt`, `run_full`; tools/prompt.py `build_messages`),
NEW-CHECK (S4). AL-052 (G3) is unchanged because the guards never see these findings.

**DP-26 Privacy.** No change to the local-only default. The contract adds no
network behavior and no new place where a genotype is written. The two types and the
registries are public curated values. A finding of a new type names a medicine or a
test the reader might discuss, so it is as private as any other finding: it is
written only where the existing findings are (`run.json` and logs unchanged), never to
the evidence pack, and tests and fixtures use invented genotypes. Evidence capture
sends only rsIDs, gene symbols, drug names, guideline identifiers and public
coordinates; no genotype, file hash or personal value. The online narrator stays
opt-in and gated and never receives these findings (DP-25). The guard and the safety
layer are unchanged. Enforcement: EXISTING (guard), NEW-CHECK (S4: DP-25 tests),
REVIEW.

## E. Call states, orientation and assayability

**DP-27 Call states.** The six existing states are the only states. `detected` carries
the prompt (DP-10); every other state is DPF-05 to DPF-10. A *provisional array
coverage* is stated as today: `assayability_status` is `unknown-provisional` with
source `-` unless a public manifest is in the pack; no tracked file says a marker is
on the array (EXISTING `check_assayability`). A palindromic marker is eligible only
through RC-1 and carries `call.strand` `resolved` and the `strand_resolved` caveat
(RC-1); an indel only through RC-5; a chromosome-X marker only through RC-2. Missing,
no-call, uninterpretable, palindromic-unresolved and not-covered markers never change
the section or the counts of other findings, and the Summary counts them under "not
measured" or "returned no call or an uninterpretable result" exactly as today.
Enforcement: EXISTING, NEW-CHECK (S4).

**DP-28 Effect allele and orientation.** As C-10 and C-17: the effect allele is the
forward-strand GRCh37 letter of the captured dbSNP record; orientation is `verified`
only under the existing rules or RC-1; the curator never inverts. For `drug` and
`deeper` kinds the allele is the one the guideline names (the allele-function source,
PGX-17). Enforcement: EXISTING + NEW-CHECK (S2) (amended: r186-scope).

**DP-29 Assayability.** As C-28 (provisional). A marker whose defining change is a
repeat, copy-number or hybrid allele is `not_assayable` and gets no prompt. Enforcement:
EXISTING.

## F. Existing behavior preserved

**DP-30 Preservation (V3).** Findings for the nine existing entries, the nine-entry
template report, the disease-association contract (docs/disease-associations.md, its
pins and its hash `DA_PATTERN_BLOCK_SHA256`) and every existing wording test stay
byte-identical until a curation decision adds an entry. Characterization tests
(committed first, as their own tests-only commit, passing on the base) pin: the
existing `PRESCRIPTIVE`, `GLOBAL_BANS`, `ABSOLUTE_PAT`, `NOT_DETECTED_PAT`,
`CARRIES_PAT`, `UNMEASURED_PAT` and `S3_FORBIDDEN_STEMS` constants and the FP-01 to
FP-33 block hash (S1, `tests/test_contracts.py`); the nine-entry findings document and
report and the exact existing section list (S2). Enforcement: NEW-CHECK (S1, S2).

<!-- rd-82:begin -->
For v0.6.0 release-format output, the byte guarantees of this clause apply after the base projection RD-85 of docs/report-content.md, with only the differences of its RD-80 permitted.
<!-- rd-82:end -->

## G. Not covered

**DP-31 This contract does not cover:** HLA and any HLA-dependent finding (D5); APOE
(D5); disease-association findings (docs/disease-associations.md; C-54 unchanged);
dose, titration or regimen; switching, stopping or avoiding a medicine; any statement
that a test or medicine is needed or not needed; diagnosis, screening or treatment
advice; supplement advice (D2); model narration of these findings; per-user
ancestry-specific interpretation; polygenic or combined-marker scores; family-planning
advice; copy-number and hybrid-gene results (PGX-15); non-GRCh37 coordinates.

**DP-32 Labels are scanned.** The T1 label of a `discussion_prompt` (and the registry
phrases) may contain a DPF-N pattern only through the whole words of a closed
allow-list of condition names recorded in the curation row (the C-44 principle); a
label such as "Lipoprotein(a) level" passes, a label containing `deficien`, `diagnos`,
`risk` or `normal` fails unless the owner allow-lists it with a decision id. Enforcement:
NEW-CHECK (S2: labels of invented rows scanned) (amended: r186-scope).

**DP-33 The narration payload filter (owner decision Q-4; a requirement for S4).**
Today `tools/prompt.py` `build_messages` deep-copies the whole findings document into
the model payload. S4 replaces that copy, on every route (skeleton, full, local,
online), by a filtered copy from which every finding of result type
`discussion_prompt` or `pgx_gene` is removed, with its state, genotype, `prompt` and
`pgx` objects and claims, before any model client is called; a test inspects the exact
payload (DP-25). Until S4 lands the filter, no new-type finding may exist in a shipped
panel. Enforcement: CODE (S4), NEW-CHECK (S4: the DP-25 tests; S1: this clause pinned).

## H. Definition-of-done map

- V2 (reviewed contract before tooling): this document, DP-1 to DP-33, the SPEC review.
- V3 (rule changes and the caller are tested, no existing finding changes): DP-30,
  RC-n.
- V4 (every candidate has a typed disposition): DP-9 to DP-14, T1 and T6.
- V5 (synthetic end-to-end runs; no dose, switch, stop, diagnosis or supplement
  advice): DP-15 to DP-24, DP-27, DP-33, and the S4 fixture design.
