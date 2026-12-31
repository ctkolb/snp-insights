# Pharmacogenomics contract (clauses PGX-1 to PGX-24)

Status: approved contract for v0.5.0, with the owner decisions Q-1 to Q-18 (recorded
in docs/discussion-prompts.md, 2026-11-29) and the corrections of the specification
review r185, each changed clause marked "(amended: r185-S<n>)", and the owner rulings on
the first build attempt (r186), marked "(amended: r186-<id>)", and the code-review
corrections (r189, r190), marked "(amended: r189-<id>)" or "(amended: r190-<id>)". Every rsID,
star-allele assignment, effect allele, allele function, phenotype term, CPIC level,
guideline status, license statement and array presence below is **unverified** and a
starting point for the S3 capture; none is a curation decision. Enforcement tags and
conventions are those of the discussion-prompt contract (`DP-n`,
docs/discussion-prompts.md); the rule changes are `RC-n`.

## Checklist crosswalk (candidate text, "What the contract must settle")

| required topic | clause |
|---|---|
| gene-level result, result type, schema version | PGX-4, PGX-5, DP-3, DP-6 |
| no default to the reference allele; measured-markers statement; all-reference wording | PGX-9, PGX-10, PGX-12 |
| no phasing: unphased state or exclusion | PGX-11 |
| copy number | PGX-15 |
| orientation | PGX-7 |
| sources and licenses | PGX-17 |
| array assayability | PGX-18 |
| wording | PGX-20, PGX-21, DP-15 to DP-24 |
| coverage limits by population | PGX-19 |
| narration | PGX-23, DP-25, DP-33 |

## A. Scope, evidence bar, result shape

**PGX-1 Definition.** A *pharmacogenomic gene result* reports which tested alleles of
one named gene were detected in the genotype, from a fixed set of defining markers
(each a public GRCh37 variant), and, for the three haplotype genes (CYP2C19, CYP2C9, TPMT) (amended: r224-D-D1), the source's
phenotype term when the result is complete and unambiguous (PGX-10). It names the
medicines for which a CPIC level A or B guideline for that gene exists, only inside the
fixed sentence of DP-17 and in the medicine index of docs/report-content.md (RD-87), which
repeats in closed frames the names that sentence prints; an accepted full-mode report has no index (amended: v070-S0). It is not a clinical
pharmacogenetic test and not a dosing tool. Enforcement: CURATOR + REVIEW; wording by PGX-20.

**PGX-2 Gene scope (D4) and decisions.** Genes are `haplotype` (several markers
combine into an allele or diplotype call), `single` (one or more independent markers, each defining one named allele, reported marker by marker, never a
phenotype) (amended: r224-D-D1), or excluded.

| gene | class | defining markers (starting points, unverified) | example CPIC pairs (unverified) | notes |
|---|---|---|---|---|
| CYP2C19 | haplotype | rs4244285, rs4986893, rs12248560 | clopidogrel, several antidepressants, voriconazole | *17 is increased function; reference letter is not assumed normal (PGX-7) |
| CYP2C9 | haplotype | rs1799853, rs1057910 (more at capture) | NSAIDs, phenytoin | no dose; no combination with VKORC1 (PGX-13); warfarin is never named under CYP2C9 (amended: v070-S0) |
| TPMT | haplotype | rs1800462 (a C/G site, RC-1), rs1800460, rs1142345 | azathioprine, mercaptopurine, thioguanine | *3A needs both of two markers on one chromosome: the unphased worked example (PGX-11) |
| DPYD | single | rs3918290, rs55886062 (each defines one named allele on its own) | fluorouracil, capecitabine | detection only, marker by marker, no phenotype term; rare alleles: rare-call caveat; HapB3 and c.2846A>T are not tested (amended: r224-D-D1) |
| SLCO1B1 | single | rs4149056 | simvastatin and other statins | one marker, no phenotype term |
| ABCG2 | single | rs2231142 | rosuvastatin | level to verify |
| VKORC1 | single | rs9923231 | warfarin | no dose, no combination |
| NUDT15 | single | rs116855232 (more at capture) | thiopurines | pairs with TPMT only in the reader's conversation, never in one claim |
| CYP3A5 | single | rs776746 | tacrolimus | reference letter may be the non-expresser allele; `effect_allele_is_reference` applies |
| UGT1A1 | **excluded (Q-7)** | the common allele is a promoter repeat, not a SNP | atazanavir, irinotecan | PGX-14 |
| CYP2B6 | **deferred (Q-7)** | rs3745274 and rs2279343 together define one allele | efavirenz | PGX-14 |
| G6PD | **single, conditional include (Q-7)** | rs1050828 (X chromosome) | rasburicase and others | needs RC-2; PGX-14 |
| CYP2D6 | out (D4) | copy number, hybrid alleles | codeine, tamoxifen and others | PGX-15 |
| HLA tag SNPs | out (D5) | - | - | PGX-24 |

Genes not listed (for example CYP4F2, NAT2, mitochondrial or rare-variant genes) are
out of this release; adding one needs a contract amendment. Enforcement: NEW-CHECK
(S2: closed gene list and class) (amended: r186-scope), CURATOR.

**PGX-3 Evidence bar.** A gene is in scope only through a CPIC gene-drug pair at level
`A` or `B` (exact strings, at the capture date, owner decision Q-9) for each named drug
(DP-9). The allele definition and the allele function come from the CPIC allele
definition and functionality tables of the same gene (PGX-17). A drug is named in the
claim only if its pair meets the bar *and* CPIC lists a non-default recommendation for
at least one confirmed allele (PGX-8; the curated `actionable` flag per allele and drug,
table T7) (amended: r190-F01), or the allele and the drug are actionable by the route of the
paragraph "Guideline without recommendation rows" below (amended: v070-S0). For PGF-02u, PGX-20 applies the same CPIC bar and requires an actionable allele in each
consistent diplotype, not a confirmed allele (amended: r228-G). GWAS, ClinVar and PharmGKB level alone never suffice.
Enforcement: NEW-CHECK (S1: bar on invented rows), CURATOR + REVIEW.

**Partner key (amended: r224-C-7).** CPIC keys the recommendation rows of four medicine groups on two
genes together: rosuvastatin (ABCG2 and SLCO1B1), fluvastatin (CYP2C9 and SLCO1B1), thiopurines (TPMT and
NUDT15) and phenytoin (CYP2C9 and HLA-B). The report never combines genes (PGX-13), so the partner gene is
treated as unknown: the T7 `actionable drugs` cell of a gene lists a medicine only when CPIC's recommendation
text for the allele's result, with the partner gene at CPIC's `No Result`, differs from the text for the default
(normal) result with the partner gene at `No Result`. A row with the partner at a normal result is never used,
because it would assume a result the report does not have; a key with no `No Result` row for the gene derives
nothing and the medicine is not named. (amended: r231-D3) A key may hold several texts (CPIC rows per population
or indication): the medicine is named when every recommendation text of the key differs from the normal text, and
is not named when the key's only text equals it; a key whose texts differ among themselves where one equals the
normal text derives nothing, and the derivation needs that the normal key holds exactly one text. The same rule
reads a one-gene key. Beyond the four groups, the capture also keys CYP2C19 with CYP2D6 (the tricyclic
antidepressants) and CYP2C19 with CYP2B6 (sertraline); CYP2D6 and HLA-B are out of scope, so the medicines keyed
with them are not named (r231-D2), while sertraline is derived with CYP2B6 as the partner. (amended: r228-B) The derivation takes the
declared partner gene as an input and reads a recommendation row only when its key is exactly the gene's result and the
declared partner at `No Result`; a missing partner, a different partner, a third gene and a conflicting duplicate derive
nothing. (amended: r239-3) Every recommendation text of the allele's key and of the normal key must be a non-blank
string: a key with a missing, null, blank, whitespace-only or non-string text derives nothing, so the medicine is not
named. A conflicting duplicate is a key whose texts differ among themselves where one equals the normal text (r231-D3);
a key whose several texts all differ from the normal text derives the medicine. (amended: r239-2) A gene-level pair never makes a medicine actionable for an allele: the derivation for each T7
allele's result key is recorded in tools/prompts.py (`PGX_ACTIONABLE`, keyed by gene, rsID and allele name), and the
staged merge refuses a T7 `actionable drugs` cell that differs from it, an added or an omitted medicine alike.
Enforcement: NEW-CHECK (S3 BUILD r224:
`actionable_derived` in stage2/haplotype.py and its gate), CURATOR + REVIEW.

**Guideline without recommendation rows (amended: v070-R6).** Owner ruling of 2026-12-29, for v0.7.0; reviewed in
v0.7.0 S0 (amended: v070-S0). CPIC publishes the warfarin guideline as a dosing algorithm: the pair
of VKORC1 and warfarin is at level A and CPIC uses it for a recommendation, and the CPIC recommendation table holds no
row for warfarin (all of this read from the public CPIC API on 2026-12-29 and unverified until the capture). The derivation above
therefore derives nothing, and the VKORC1 row of T1 was excluded `drug-not-named`. For a pair of the closed list
below, a medicine is actionable for an allele by a second route, `guideline-excerpt`, when all of these hold: (a) the
CPIC pair of the gene and the medicine is at level `A` or `B` at the capture date, and the capture records that CPIC
uses it for a recommendation; (b) the capture records that the CPIC recommendation table holds no row for the medicine
(a table with a row for the medicine keeps the derivation above, and this route derives nothing; for a pair of the closed
list neither route then derives the medicine, and the gene stays excluded until the owner approves the ordinary
derivation for it by an amendment). The absence in (b) is established for the exact medicine only: the medicine key is
resolved from the captured CPIC pair and verified in the drug table of the same release, the complete recommendation
result for that key is read, every page, with no filter on population or any other field, and the capture records the
release, the exact request, the resolved key, the status, the schema and completeness checks and the total row count. An
unknown key, an added filter, a missing page, records of different releases, an error or an ambiguous answer derives
nothing. A separate positive control shows that the same request form returns rows for a medicine that has them. (c) The
guideline record that CPIC cites for this pair (a `guideline:` source, DP-9) carries an excerpt with a hash, and
the capture records beside it an excerpt assertion, reviewed against the publication: the publication
id, the excerpt hash, the medicine, the marker, the reference sequence and position that the source uses, and the allele
as the source writes it, or an alias that names that allele without ambiguity, with the record that cites the alias. The
excerpt names the medicine and that allele or alias, and states that this allele changes the response to the medicine or
the dose it needs; an excerpt that names only the other allele, or only the locus, derives nothing. The assertion, the
hash and the record metadata may be tracked; the excerpt and other publication text never are (PGX-17). The assertion
and the CPIC allele definition are reconciled independently of each other to the same dbSNP GRCh37 placement and forward
letter (PGX-7), at curation and again by the merge; a missing or unequal binding derives nothing. The route needs the
CPIC allele definition and allele function records as every pair does, and derives nothing when either is missing or
unverified; a `function term` or `phenotype contribution` cell reads `-` only when the function record was captured and
gives no value for that cell. (d) The T7 row lists the medicine in its `actionable drugs` cell, `PGX_ACTIONABLE` holds
the same medicine for the same key, and a code registry beside it, `PGX_ROUTE`, records for that key and medicine the
route, the guideline record id, the publication id, the excerpt hash, the asserted reference sequence accession,
position and allele, the orientation, and the forward GRCh37 effect letter. That letter equals the one derived from the
assertion, the one derived from the captured allele definition and dbSNP records, the T7 effect allele cell and the
effect allele of the staged marker. The derivation builds these records from the frozen capture; the merge requires
equality in both directions between them, T7, `PGX_ACTIONABLE` and `PGX_ROUTE`, and refuses a wrong or missing
assertion, allele, orientation, guideline, hash, route or record, also where the medicine lists agree. A claim, a
caveat or an index line names a medicine of the closed list only with a matching route record; a findings file edited by
hand is outside this rule (accepted limit, RD-89 of docs/report-content.md). The T7 columns do not change. The v0.7.0 S1 capture takes, under
its own ticket, the dated CPIC pair, the complete recommendation result, the allele definition, placement and function
records, and the guideline record metadata with the reviewed excerpt assertion and its hash; no later stage fetches evidence, and a
failed or inconclusive capture is recorded as an exclusion with its reason. The S3 gate of the route holds, on invented
rows and each refused: an empty successful answer for a wrong medicine key while the right key has rows; a marker on the
reverse strand that is not palindromic, with the wrong forward letter; an excerpt that names only the other allele or only
the locus; an excerpt assertion that does not match, beside an unchanged T7 row and registry entry; a missing, wrong or
swapped route record; recommendation rows for the medicine; and a T7 cell and a registry entry edited together. The
closed list is one pair:
VKORC1 (rs9923231) with warfarin. Adding a pair needs a contract amendment. The claim is a frame of PGX-20 with the
sentence of DP-17 unchanged: it names the medicine and states no dose, no direction of a dose change, no algorithm and
no combination with CYP2C9 (PGX-13); the excerpt is never copied into a claim. The route applies to VKORC1 only:
warfarin is not named under CYP2C9 by this amendment. Warfarin is never named under CYP2C9, by either route, also if a
later capture holds recommendation rows for it (owner ruling of 2026-12-29) (amended: v070-S0). Until the v0.7.0 build that adds the route, the derivation is
unchanged and the VKORC1 row stays excluded `drug-not-named`. Enforcement: NEW-CHECK (v0.7.0 S0: this paragraph;
v0.7.0 S3: the route in the derivation and its gate, on invented rows first), CURATOR + REVIEW.

**PGX-4 Result type and finding identity.** Result type `pgx_gene`, category `pgx`
(DP-3). One finding per gene. `rsid` is `null`; `gene` is the symbol; `chromosome` is
the gene's chromosome; `position` is the smallest GRCh37 position of the defining
markers; `finding_id` is derived from (gene, chromosome, position) by the existing rule.
`condition` is `null`; the T1 label is the fixed text `<gene> pharmacogenomics`.
`effect_allele` is absent (alleles are in `pgx`). A defining marker belongs to one gene
result only and is not another entry's rsID (DP-4). (amended: r239-7) Every T7 defining marker has exactly one entry,
except a marker the gene table lists as unresolved (PGX-7), which has none. Enforcement: NEW-CHECK (S2: T1/T7
bijection) (amended: r186-scope), CODE (S2).

**PGX-5 The `pgx` object (names and meanings; schema 1.3.0, DP-5).**

| field | type | meaning |
|---|---|---|
| `gene` | string | gene symbol |
| `class` | enum `haplotype`\|`single` | PGX-2 |
| `defining_markers` | array, at least one | one object per defining marker: `rsid`, `effect_allele` (forward GRCh37 letter), `allele_name` (the source name, for example `*2`), `state` (the six existing states), `zygosity` (existing enum) |
| `defining_total` | integer | number of defining markers (fixed by the panel) |
| `measured_count` | integer | markers in state `detected` or `covered_reference` |
| `alleles_detected` | array of strings | the confirmed set (PGX-8): source allele names, one entry per confirmed copy; empty when no named allele is established |
| `detected_markers` | array of strings | the rsIDs of the defining markers in state `detected`, recorded whether or not they establish a named allele (PGX-8) |
| `completeness` | enum `complete`\|`partial`\|`none` | all, some or no defining markers measured |
| `phasing` | enum `not_needed`\|`resolved`\|`unphased_ambiguous` | PGX-11 |
| `phenotype_term` | string or null | PGX-10; null unless all conditions hold |
| `function_source_id` | typed id | the CPIC allele-definition record used |

`alleles_detected` and `detected_markers` are defined in PGX-8 (amended: r190-F01). `allele_name` is the star-allele
name of the source: the source name, or, when the source name is a variant description that ends in one star name in
parentheses, that star name (for example `*2A` from `c.1905+1G>A (*2A)`); the T7 row records the full source name in
its column `source_allele_name`, which is `-` when the allele name is the source name (amended: r224-D-D1). (amended: r228-J) A short star token and a
recorded full source name have one exact form: a non-blank description of one line with no leading or trailing space,
exactly one space, then the star token in parentheses.

For a `single` gene whose defining marker is carried by more than one source allele, `allele_name` is the marker
label `the <rsid> variant`, a closed registry entry of tools/prompts.py (`MARKER_LABELS`); the rsID is a cited
field and the label holds no digit other than the cited rsID. The T7 row lists the source alleles that carry the
marker in `source_alleles` (star names joined by `;` in star order, or `-` when the source names are not star
names, and then `source_allele_name` holds the source name). No claim prints a star name for such a marker. The
star-allele grammar and the DP-21 scan stay unchanged, because the label is a registry entry and not an allele
name. The T7 `function term` of such a marker may not assert "No function" unless every allele that carries the
marker has no function (amended: r224-D-D2). A marker for which the source gives no star-allele name takes the same
closed marker label, with `-` in `source_alleles` and the source's description in `source_allele_name`; `the rs9923231
variant` of VKORC1 is registered so (amended: v070-S0). (amended: r228-C) A registered shared marker accepts only its registered
label; a star-named row for it is an error; a `-` in `source_alleles` needs a `source_allele_name` that is not a star
name; and a "No function" term needs the verified function of every carrier, because a missing carrier list cannot support
it (the row is refused). (amended: r239-4) The gene table's verified carrier functions are the full carrier set of the
labelled marker: a "No function" row whose carrier list omits one of them is refused, whatever the omitted allele's
function. Enforcement: CODE
(schema, stage2/annotate.py, the haplotype caller), NEW-CHECK (S2).

**PGX-6 State of a gene result (derived, never inferred by a model).**

| state | condition |
|---|---|
| `detected` | at least one defining marker is `detected` (any completeness) |
| `covered_reference` | `completeness` is `complete` and no marker is `detected` |
| `covered_nocall` | no marker detected; some marker is `covered_nocall`; none is `not_covered` or `covered_uninterpretable` |
| `covered_uninterpretable` | no marker detected; some marker is `covered_uninterpretable` (takes precedence over no-call) |
| `not_covered` | `completeness` is `none` (no defining marker measured), or no marker detected and some marker `not_covered` |
| `not_assayable` | the gene's function depends on copy number or hybrid alleles (PGX-15); never a D4 gene |

Precedence when several conditions hold: `detected` > `covered_uninterpretable` >
`covered_nocall` > `not_covered` > `covered_reference`. A `partial` result with nothing
detected is therefore never `covered_reference`. The per-marker states stay in
`defining_markers` so nothing is hidden (owner decision Q-6: this table, with no
separate `partial` state). Enforcement: NEW-CHECK (S1: table pinned and an invented-row
truth table; S2: caller truth table), CODE.

## B. Orientation and the reference allele

**PGX-7 Orientation.** Each defining marker's effect allele is the forward-strand
GRCh37 letter from the captured dbSNP record, taken to be the allele the CPIC
allele-definition table names after strand reconciliation recorded in T7 (the CPIC
tables use a reference-sequence HGVS position; the reconciliation to the GRCh37
forward letter is a recorded curation step with both records cited). The reference
allele is not assumed to be the normal-function allele: for a marker whose genomic
reference letter is the *variant* allele of the source (a known case for some
genes), `effect_allele_is_reference` is true and the existing A7 wording rules apply.
A palindromic marker needs RC-1; if RC-1 does not resolve it, that marker is a
defining marker the report cannot measure and the gene is `partial` (its row says
`unresolved-strand`). (amended: r239-7) Such a marker keeps its T7 rows and is listed in the gene table's
`unresolved_markers`; it has no panel entry, so the release build never places or reads it, and the caller gives it
the state `not_covered` whatever call it is handed. Its T1 row is a strand-ambiguous exclusion with the reason code the
strand gate (`check_strand`) requires, `palindromic`. (amended: r240-6) The reason code of that row is `unresolved-strand`: the gate
accepts it only for a pgx row of an included gene whose table lists the marker in `unresolved_markers`, and every other
strand-ambiguous exclusion still needs `palindromic`. TPMT rs1800462 is such a marker (owner ruling D1 on review
r237): TPMT `*2` is not callable and every TPMT result is `partial`. Enforcement: EXISTING (`check_effect_alleles`, `check_strand`),
NEW-CHECK (S2: reconciliation tokens) (amended: r186-scope).

## C. Haplotype and phenotype calls (CYP2C19, CYP2C9, TPMT) (amended: r228-K)

**PGX-8 What the caller computes.** For one gene: given the defining markers' calls
(unordered allele pairs) and the allele-definition table (allele name to the set of
marker letters), compute the set of *diplotypes consistent with the genotype*. The
caller (S2, `stage2/haplotype.py`, pure, offline) returns: the alleles detected with
copy counts; whether the consistent set is a single diplotype; the set of phenotype
terms over the consistent set. It uses only measured markers. The *confirmed set*
`alleles_detected` holds each named non-reference allele with its minimum copy count across
all consistent diplotypes; an allele missing from any consistent diplotype is not
confirmed. The defining markers in state `detected` are recorded separately in
`detected_markers`, so a detected marker is never hidden when no named allele is
confirmed (amended: r190-F01). (amended: r239-1) The consistent set includes the gene's superset alleles: CPIC source
alleles that carry exactly the tested letters of a T7 allele plus positions the array does not test, listed in the gene
table's `superset_alleles` map (source name to that T7 allele; empty for a single-marker gene, PGX-13). A superset allele
is never named and a diplotype holding one has no recorded term, so the caller names an allele or a phenotype term only
when every consistent diplotype, superset readings included, agrees on it; otherwise the result is `unphased_ambiguous`
with no term, and PGX-20 selects the frame. Enforcement: CODE (S2),
NEW-CHECK (S2: synthetic fixtures built from invented allele tables).

**PGX-9 No default to the reference allele.** The caller never asserts the reference
allele (`*1`) for an unmeasured, no-call or uninterpretable marker, and the report
never prints `*1` or a diplotype string such as `*1/*2`: it prints *detected alleles
with copy counts* and the measured-markers statement (PGX-12). A phenotype term is
printed only under PGX-10. Enforcement: NEW-CHECK (S1: frames; S2: caller; S4:
rendered).

**PGX-10 When the phenotype term is printed (owner decision Q-5).** All of: (a) the
gene is a `haplotype` gene; (b) `completeness` is `complete`; (c) at least one named
allele is confirmed (`alleles_detected` is not empty, PGX-8) (amended: r190-F01); (d) the consistent diplotype set maps to exactly one phenotype term
of the closed vocabulary of the CPIC diplotype-to-phenotype table (PGX-17), that is
`phasing` is `not_needed` or `resolved`, the consistent set including the superset readings of PGX-8 (amended: r239-1); (e) the capture records the term in the T8
row (amended: r228-O). T8 holds the diplotype-to-phenotype term (PGX-22). Otherwise `phenotype_term` is null and the frame states why (PGF-02). In the
all-reference and no-detection cases no term is printed (PGX-12). The term is
introduced by the fixed phrase "The source term for this tested combination is" and
the whole sentence `The source term for this tested combination is "<term>".`, with a
term of the vocabulary below, is exempt from R12 by whole-sentence exact equality
(DP-21); it is never paraphrased. Single-marker genes never print a term. The
vocabulary (starting points, unverified until the S3 capture; S3 replaces it with the
captured CPIC terms through an owner decision):

<!-- pgx-phenotype-terms:begin -->
```text
PT-01 poor metabolizer
PT-02 intermediate metabolizer
PT-03 possible intermediate metabolizer
PT-04 rapid metabolizer
PT-05 ultrarapid metabolizer
```
<!-- pgx-phenotype-terms:end -->

Enforcement: NEW-CHECK (S1: frame and vocabulary; S2: caller; S4), CODE.

**PGX-11 Phasing.** The array genotype is unphased. Two heterozygous defining markers
of one gene cannot be assigned to chromosomes. The caller enumerates the cis and trans
assignments; if they give more than one phenotype term the gene gets
`phasing = unphased_ambiguous` and no phenotype term (PGX-10 (d)); the report says the
markers cannot be assigned to a chromosome from array data. The worked example in the
contract (invented letters): a gene whose allele X needs markers M1 and M2 together, and
whose alleles Y and Z need M1 alone and M2 alone: genotype het at M1 and het at M2 is
`X/reference` (cis) or `Y/Z` (trans), which have different phenotypes, so the result is
`unphased_ambiguous`. No named allele is in both diplotypes, so the confirmed set is
empty: the claim is PGF-02m and names no medicine (amended: r190-F01). That sentence holds before the current selection
of PGX-20 applies (amended: r228-G). When the genotype is unphased-ambiguous and a
registered medicine is actionable in every consistent diplotype, the claim is PGF-02u when `<drugs>` is not empty,
otherwise PGF-02m (amended: r224-D-D3); PGX-20 holds the current selection. The same applies to the real TPMT markers if the capture
confirms the definitions. DPYD is not part of this discussion (amended: r224-D-D1): its markers are two independent
single-marker alleles, so two heterozygous markers give two alleles, one copy each, with no ambiguity. A gene whose every plausible genotype is ambiguous at the
common alleles is excluded at curation (reason `unphased-not-supported`). Enforcement:
NEW-CHECK (S1: the worked example on invented rows; S2 fixtures: het/het ambiguous,
het/het unambiguous because both assignments give one term, hom/het resolved), CODE.

**PGX-12 The measured-markers statement and the all-reference case.** Every gene
result states, in the fixed frames of PGX-20, how many defining markers were measured
of the total and which alleles were detected. For `covered_reference` (all defining
markers measured, none detected) the claim says that none of the tested alleles was
detected, that other alleles and copy-number changes were not assessed, and that no
statement about the gene's overall function is made. It never says or implies normal,
typical, standard, functional, rapid or intermediate function, never prints a
phenotype term and never lists a medicine as unaffected or fine. Enforcement:
NEW-CHECK (S1: frames and patterns; S4: both directions), EXISTING (R2 lints).

## D. Single-marker genes and decisions

**PGX-13 Single-marker genes (SLCO1B1, ABCG2, VKORC1, NUDT15, CYP3A5, DPYD).** Reported
marker by marker: the allele name, the copy count (one, two, or the hemizygous or
unknown-copy allele statement of PGX-20, (amended: r190-F03)) and the drug sentence of DP-17 when the detected allele has a CPIC non-default
recommendation, or is actionable by the second route of PGX-3 (T7 `actionable`) (amended: v070-S0). No phenotype term. Genes that CPIC combines in one
guideline (CYP2C9 with VKORC1 for warfarin; TPMT with NUDT15 for thiopurines) are
separate findings and are never combined into a dose, a score or one claim; the report
may name the same medicine under two genes. DPYD joins this class (amended: r224-D-D1): each of its markers is
reported as its own named allele, and no phenotype term is ever printed for it. Enforcement: NEW-CHECK (S1: frames; S4).

**PGX-14 Decisions for the three undecided genes (owner decision Q-7).**
- **UGT1A1: excluded.** The allele that matters most (*28) is a TA-repeat length
  variant, not a SNP; the usual array tag is a proxy whose linkage differs by ancestry
  (a proxy never substitutes, the C-12 principle), and the SNP-defined *6 is rare
  outside East Asian ancestry, so an all-reference message would mislead. Recorded as a
  documented exclusion (`proxy-marker`).
- **CYP2B6: deferred.** The common reduced-function allele is defined only when both of
  two markers sit on one chromosome, which the array cannot show, and the medicine
  has a narrow audience. The unphased machinery (PGX-11) can express it, but the value
  is low; revisit after the D4 genes are proven. Recorded as `deferred`, not an
  exclusion for evidence.
- **G6PD: included conditionally, as a single marker.** Candidate rs1050828 (the common
  A- allele) on chromosome X, sex-aware wording per RC-2, no phenotype term, and the
  "does not rule out G6PD deficiency" scope line carried as the fixed registered caveat
  `g6pd_scope` (PGX-21), never as a sentence of the claim (amended: r185-S2); the gene
  has many causative variants an array does not measure. It is the only X-linked
  entry, so it is excluded if RC-2's wording cannot be pinned for all inferred-sex
  outcomes, if the capture cannot verify the defining allele on a public source, or if
  array presence cannot be established as a public statement.
Enforcement: CURATOR, REVIEW.

**PGX-15 Copy number and hybrid alleles.** Gene deletions, duplications and hybrid
alleles are `not_assayable`. CYP2D6 is out (D4): no gene-level result, not even a
per-marker one. For a D4 gene whose clinically important events are rare deletions
(DPYD exon deletions, for example) the caveat `pgx_limits` says copy-number changes
are not assessed. Enforcement: EXISTING (not_assayable path), NEW-CHECK (S2) (amended: r186-scope).

## E. Sources, assayability, accuracy, populations

**PGX-16 Gene-drug pairs carried through to the claim.** The drugs a claim names are
the registry drugs (DP-18) whose `cpic:` pair meets the bar for that gene and whose
T7 row is `actionable` for a confirmed allele (PGX-8) (amended: r190-F01). For PGF-02u, PGX-20 applies the same CPIC
bar and requires an actionable allele in each consistent diplotype (amended: r228-G). At most four drugs per gene claim (owner
decision Q-13), ordered by CPIC level then alphabetically; if more qualify the claim
ends with the fixed clause "and other medicines linked to this gene" (registry
phrase). (amended: v070-S3) Enforcement: NEW-CHECK (S2: ordering and cap on invented rows) (amended: r186-scope), CODE.

**PGX-17 Sources and licenses (all to be confirmed at capture; flag each).**

| source | used for | license as known offline | action |
|---|---|---|---|
| CPIC guidelines and tables (allele definition, allele function, diplotype to phenotype, gene-drug levels) | the bar, allele definitions, phenotype terms | published as open data; the project states a public-domain style dedication (CC0 1.0) | **to confirm in capture**; record the license text and date in the pack |
| PharmVar | nomenclature authority behind the CYP tables | unknown; may carry attribution or non-commercial terms | **to confirm**; do not redistribute its tables; cite by identifier |
| PharmGKB / ClinPGx | context only | share-alike open license (CC BY-SA 4.0 as known) | **to confirm**; never copied into tracked files beyond typed ids; share-alike would bind a derived panel |
| DPWG guidelines | context only | publisher copyright | cite only, never counted |
| FDA table of pharmacogenetic associations | context only | US government work | cite only |
| dbSNP, ClinVar | identity, placement, context | public domain | as v0.4.0 |
| gnomAD (GRCh37, v2.1.1) | allele frequency, rarity | open data terms | as v0.4.0 |
| guideline publications (journals) | the `guideline:` sources | publisher copyright | record metadata and the registry phrase; never copy text |

DESIGN.md D5 deferred "CPIC/PharmGKB": this contract lifts the deferral for CPIC (the
sole counted source) and for PharmGKB (context). The release panel then carries
derived facts only (allele to marker to function term to phenotype term), with the
source id and the license recorded in `annotation_snapshots`. Enforcement: NEW-CHECK
(S2: the source table is present and each row has a license-confirmed column in
T1/T7) (amended: r186-scope), CURATOR, REVIEW (owner confirms licenses at capture).

**PGX-18 Array assayability and accuracy.** `assayability_status` stays
`unknown-provisional` with source `-` unless a public array manifest is in the pack
(C-28); no tracked file says a marker is on the array; per-marker coverage from a
private file is never used; the S0 finder's `--array-manifest` filter may be used if a
public manifest is found. Public reviews are reported to find that arrays call common
alleles well and rare alleles poorly, and that vendors test different allele sets;
therefore: every detected rare or ultra-rare allele (rarity class from the effect
allele frequency, C-35 rule extended to the new types) carries the existing `rare_ppv`
caveat and, for a gene result, the caveat `pgx_limits`. The caveat says the result is
not a clinical pharmacogenetic test, that the markers are a subset, and that a rare
result should be confirmed by a clinical-grade test before it is relied on for a
medicine. Enforcement: EXISTING (check_assayability), CODE (annotate: `rare_ppv` for
a detected rare allele of the new types without a ClinVar record), NEW-CHECK (S2, S4).

**PGX-19 Population coverage limits.** The tested alleles are those CPIC lists as
defining; they do not capture every allele that matters in every ancestry, and several
important alleles are more common in particular populations and may be absent from the
array. The caveat `pgx_population` (fixed text, PGX-21) says a result showing none of
the tested alleles does not describe alleles that are more common in other
populations, and the report does not infer the reader's ancestry. Enforcement: CODE,
NEW-CHECK (S4).

## F. Wording, caveats, narration

**PGX-20 Gene-level frames (exact text).** Placeholders: `<gene>`, `<measured>` and
`<total>` (counts as words, the fields `pgx.measured_count` and `pgx.defining_total`
are cited), `<alleles>` (confirmed allele names with copy counts: "one copy of *2 and
two copies of *3" style, built by code from `pgx.alleles_detected`, PGX-8), `<allele
statement>` (the exact binding below), `<term>` (closed
vocabulary, PGX-10), `<drugs>` (DP-17), `<reason>` (closed list below).

| frame | state / condition | claim text |
|---|---|---|
| PGF-01 | detected, complete, phenotype term printed (haplotype gene) | `<gene>: <measured> of <total> defining markers were measured. Detected: <alleles>. The source term for this tested combination is "<term>". Mention this result to your doctor or pharmacist before starting <drugs>. This statement covers the tested markers only; other alleles and copy-number changes were not assessed.` |
| PGF-02 | detected, confirmed named allele, no term | `<gene>: <measured> of <total> defining markers were measured. <allele statement> No source phenotype term is given because <reason>. Mention this result to your doctor or pharmacist before starting <drugs>. This statement covers the tested markers only; other alleles and copy-number changes were not assessed.` |
| PGF-02m | detected, no confirmed named allele | `<gene>: <measured> of <total> defining markers yielded usable calls. Tested marker alleles were detected, but no named allele can be established from these calls. This statement covers the tested markers only; other alleles and copy-number changes were not assessed.` |
| PGF-02u | detected, unphased ambiguous, no confirmed named allele, a medicine actionable in every consistent diplotype | `<gene>: <measured> of <total> defining markers were measured. Tested marker alleles were detected, but the markers cannot be assigned to a chromosome from array data, so no named allele and no source phenotype term can be given. Mention this result to your doctor or pharmacist before starting <drugs>. This statement covers the tested markers only; other alleles and copy-number changes were not assessed.` |
| PGF-03 | covered_reference (complete, none detected) | `<gene>: all <total> defining markers were measured and none showed a tested allele. This covers the tested markers only; other alleles and copy-number changes were not assessed, so no statement about the gene's overall function is made.` |
| PGF-04 | covered_nocall or covered_uninterpretable, nothing detected | `<gene>: <measured> of <total> defining markers were measured and none of those showed a tested allele; the others were not measured or returned no usable call. No statement about the gene's overall function is made.` |
| PGF-05a | not_covered, completeness none | `<gene>: none of the defining markers yielded a usable call; at least one defining marker was not measured by this array. That gives no information about whether the tested alleles are present.` |
| PGF-05b | not_covered, partial | `<gene>: <measured> of <total> defining markers were measured and none showed a tested allele; at least one other defining marker was not measured. That gives no information about whether the tested alleles are present at the markers that were not measured.` |
| PGF-06 | not_assayable | `<gene>: this gene cannot be assessed from array data.` |

PGF-05 is split into PGF-05a (`not_covered` with completeness `none`) and PGF-05b
(`not_covered` with completeness `partial`, which PGX-6 also assigns to
`not_covered`), and PGF-04 therefore covers only `covered_nocall` and
`covered_uninterpretable` (amended: r185-S3). PGF-05a separates markers that returned no usable call from markers this array did
not measure and keeps "not measured", so the existing rule R10 (a claim for a
`not_covered` finding says "not measured") applies unchanged; PGF-05b's last sentence
speaks only of the markers that were not measured (amended: r190-F02, r186-B3).

A gene with one defining marker (`<total>` is one) uses the singular form of PGF-03,
so no claim reads "all one defining markers":
`<gene>: the one defining marker was measured and showed no tested allele. This covers the tested markers only; other alleles and copy-number changes were not assessed, so no statement about the gene's overall function is made.`
Every other PGF-03 claim uses the row above (amended: r245-D5).

A gene with one defining marker (`<total>` is one) also uses singular forms in the frames that print `<measured> of <total> defining markers`, so no claim reads "one of one defining markers were measured". Every other word of each frame is kept, and a gene with two or more defining markers keeps the plural. PGF-03, PGF-05a, PGF-06 and PGF-02u are unchanged. The singular wording replaces the counts of the frame as follows:

- PGF-01 and PGF-02 open `<gene>: the one defining marker was measured.`
- PGF-02m opens `<gene>: the one defining marker yielded a usable call.` and its second sentence ends `from this call.`
- PGF-04 opens `<gene>: the one defining marker was measured and showed no tested allele.` when the marker was measured, and `<gene>: the one defining marker was not measured or returned no usable call, so no tested allele was shown.` when `<measured>` is zero; the sentence "No statement about the gene's overall function is made." follows.
- PGF-05b opens `<gene>: the one defining marker was measured and showed no tested allele.` when the marker was measured, and `<gene>: the one defining marker was not measured, so no tested allele was shown.` when `<measured>` is zero; the sentence "That gives no information about whether the tested alleles are present at the markers that were not measured." follows. The clause "at least one other defining marker was not measured" is dropped, because a gene with one defining marker has no other marker (amended: r247-F3).

A gene with two or more defining markers of which exactly one was measured also uses the singular verb in the frames that print `<measured> of <total> defining markers` with `<measured>` one, so no claim reads "one of two defining markers were measured" (amended: r266-PV). Every other word of each frame is kept:

- PGF-01 and PGF-02 read `<gene>: one of <total> defining markers was measured.`
- PGF-02m reads `<gene>: one of <total> defining markers yielded a usable call.`; its second sentence is kept.
- PGF-04 reads `<gene>: one of <total> defining markers was measured and none of those showed a tested allele;` and continues as the row above.
- PGF-05b reads `<gene>: one of <total> defining markers was measured and none showed a tested allele;` and continues as the row above.

A count of zero, and every count of two or more, keeps the plural ("zero of two defining markers were measured", "two of three defining markers were measured"). The singular forms for a gene with one defining marker above are unchanged, and so are PGF-03, PGF-05a, PGF-06 and PGF-02u.

Allele statement of PGF-02 (exact text, bound to the call of the detected defining
marker) (amended: r190-F03):

| binding | call | allele statement |
|---|---|---|
| AS-1 | `het` or `hom_alt`, copy count established | `Detected: <alleles>.` |
| AS-2 | `hemizygous` (chromosome X, RC-2) | `The effect allele was detected on the single X chromosome copy.` |
| AS-3 | any other zygosity | `The effect allele was detected; this report does not interpret the number of copies for this call.` |

On chromosome X production applies the RC-2 sex rule to AS-1 to AS-3: a copy count (AS-1) only for an inferred
female, the single-copy statement (AS-2) only for an inferred male, and any other inferred sex gives the neutral AS-3
(amended: r255-ADJC).

PGF-01 is written with AS-1 and is used only when every detected defining marker is
`het` or `hom_alt`. AS-2 and AS-3 occur only for a single-marker gene (PGF-02 with the
reason `this gene is reported marker by marker`); for a haplotype gene a detected marker
whose call is not `het` or `hom_alt` gives no counted copy, so no named allele is
confirmed and the claim is PGF-02m unless the current selection of PGX-20 gives PGF-02u for an unphased-ambiguous genotype
(amended: r228-G). AS-2 applies only to an included X-linked
single-marker gene; if the RC-2 wording or the capture gate fails, the gene stays
excluded (PGX-14).

Marker label (amended: r224-D-D2): for a marker that has a closed marker label (PGX-5), `<alleles>` prints the label
as the allele name, for example "one copy of the rs4149056 variant", and never a source star name; DP-21 is unchanged
because the rsID of the label is a cited field.

Before amendment r224-D-D3: Frame selection for a `detected` gene result, in this order (amended: r190-F01): (1) the confirmed
set is empty: PGF-02m; (2) a phenotype term is printed (PGX-10): PGF-01; (3) otherwise
PGF-02 with its allele statement. The marker-only check runs first, so no detected frame
renders an empty `<alleles>` list, and PGF-02m never names a medicine. Only PGF-02u can name a medicine when the
confirmed set is empty (amended: r228-G).

Current frame selection (amended: r224-D-D3), for a `detected` gene result: (1) the confirmed set is empty, `phasing` is
`unphased_ambiguous` and `<drugs>` is not empty: PGF-02u; (2) the confirmed set is empty: PGF-02m; (3) a phenotype term is
printed (PGX-10): PGF-01; (4) otherwise PGF-02 with its allele statement. For PGF-02u, `<drugs>` are the registry drugs
actionable in every consistent diplotype of the genotype (PGX-3, PGX-16: the T7 row of an allele of each reading marks the
drug actionable, and its CPIC pair meets the bar). The claim names no allele, never a phenotype term and never one reading
of the genotype; the markers cannot be assigned to a chromosome, and that is all it says about them. When no registered
medicine is actionable in every reading, the claim is PGF-02m.

`<reason>` closed list: `some defining markers were not measured or returned no
usable call`; `the markers cannot be assigned to a chromosome from array data`; `this
gene is reported marker by marker`;
`the source table gives no phenotype term for this tested combination` (amended: r247-F2), for a complete,
unambiguous haplotype result with a confirmed allele and no printable term (no staged gene can reach it);
`this report does not interpret phenotype terms for chromosome X` (amended: r252-F4), for the same result on chromosome X,
where PGX-10 prints no term whatever the source table holds; it is chosen before the reason above, and after the reasons
for the gene class, completeness and phasing (no staged gene can reach it). A gene-specific scope line is never part of a
claim; it is a registered caveat (`g6pd_scope`, PGX-21) (amended: r185-S2). A frame
never lists a medicine in a state without a confirmed allele; PGF-01 and PGF-02 list
drugs only if `<drugs>` (the drugs actionable for a confirmed allele) is non-empty, otherwise the drug sentence is omitted and the
claim ends after the scope sentence. Numbers in words (R1), no digit outside rsIDs,
gene symbols and star names (cited). The frames embed the sentence of DP-17, and R12
(DP-21) scans the whole claim: the only exemption inside a claim is the whole
phenotype-term sentence of PGX-10, by exact equality (amended: r185-S2). Enforcement:
NEW-CHECK (S1: frames pinned and bound to state, completeness and phenotype presence;
S4 rendered both ways).

<!-- rd-82:begin -->
A detected finding also has one line in `s_detected_first`, which is a closed frame of docs/report-content.md; it states the detected allele and nothing else, and it changes no frame of this clause.
<!-- rd-82:end -->

<!-- rd-82:begin -->
One explanation claim of docs/report-content.md may follow the main claim; R12 scans it in full, and it names no medicine, allele or phenotype term.
<!-- rd-82:end -->

**PGX-21 Caveats of a gene result.** Registry ids (fixed text): `array_limits`
(existing), `prompt_scope` (DP-22), `pgx_limits`, `pgx_population` (PGX-19),
`g6pd_scope` (G6PD only, PGX-14), `dpyd_coverage` (DPYD only, amended: r224-D-D1), `tpmt_coverage` (TPMT only, amended: r246-D4), `rare_ppv` (existing, for a detected rare allele),
and the state caveats; `strand_resolved` (RC-1) when a marker was resolved by RC-1.
Every section `s_pgx` carries `array_limits`, `prompt_scope`, `pgx_limits` and
`pgx_population`; a G6PD gene result also carries `g6pd_scope`; a DPYD gene result also carries `dpyd_coverage`
(amended: r224-D-D1); a TPMT gene result also carries `tpmt_coverage` in every state (amended: r246-D4). Each of these fixed
texts is registered for `pgx_gene` in the R12 exact-equality registry (DP-21) and is
exempt only by exact equality of its whole text; a text that differs in any character,
or a sentence of one glued into a claim, is scanned (amended: r185-S2). In v0.7.0, s_pgx carries vkorc1_scope
exactly as specified by RD-97. The existing fixed texts retain their exact-text exemptions. R12 scans vkorc1_scope
as an ordinary caveat with cited identifiers. R6 refuses it in the Summary or the detected-first section even when
that section cites VKORC1, and refuses a missing or doubled one in s_pgx (amended: v070-S0).

| id | text |
|---|---|
| `pgx_limits` | `This result covers only the tested markers. It is not a clinical pharmacogenetic test, it cannot show which chromosome each marker is on, and gene copy-number changes are not assessed. A rare result should be confirmed by a clinical-grade test.` |
| `pgx_population` | `The tested alleles do not include every allele that matters in every population. A result showing none of the tested alleles does not describe alleles that are more common in other populations, and this report does not infer your ancestry.` |
| `g6pd_scope` | `G6PD deficiency has many causes, and this array tests only some of them.` |
| `dpyd_coverage` | `This result covers two of the twenty-one DPYD alleles that CPIC lists as having no function. The common decreased-function haplotype HapB3 is not tested.` |
| `tpmt_coverage` | `This result does not read the TPMT rs1800462 marker, because its orientation on this array cannot be established from public records. The TPMT *2 allele is therefore not assessed.` |

Enforcement: CODE (tools/caveats.py, stage3/run.py), NEW-CHECK (S1: texts pinned and
registered; S4).

**PGX-22 Evidence tables.** T6 (DP-13) holds the guideline and CPIC rows; table T7
holds one row per defining marker and allele: `gene`, `rsID`, `allele name`,
`effect allele (fwd, GRCh37)`, `strand reconciliation` (record ids), `function term`
(source vocabulary), `phenotype contribution` (as the table states), `actionable
drugs` (registry ids), `source id`, `retrieved`; and table T8 the diplotype-to-phenotype
rows used by the caller. All derived cells are recomputed by checkers (the established
design: nothing derivable is trusted). Enforcement: NEW-CHECK (S2: grammar, invented
rows and the real tables) (amended: r186-scope).

**PGX-23 Narration.** Decision (owner decision Q-4): the model narrator never receives
`pgx_gene` findings; the claims and caveats are code-owned (DP-25, DP-33). Reasons:
the highest-stakes text in the report (a gene beside a drug), no guard knows the kind,
and the exact frames already carry everything. If a later release wants narration it
needs its own contract. The exclusion covers the frame PGF-02u like every other frame (amended: r224-D-D3).
Enforcement: CODE, NEW-CHECK (S4).

## G. Not covered

**PGX-24 This contract does not cover:** CYP2D6 and any copy-number or hybrid-allele
gene; HLA tag SNPs and HLA-dependent pairs (D5); APOE (D5); UGT1A1 (excluded) and
CYP2B6 (deferred) unless the owner reverses the decision; mitochondrial genes
(MT-RNR1; AUTO-1 keeps MT out); RYR1 and CACNA1S (rare, array false positives);
combination or dosing algorithms (warfarin or others); any dose, switch, stop, avoid or
diagnosis statement; ancestry-specific interpretation; the CPIC "no result"
recommendation text; drug interactions; response prediction; non-GRCh37 coordinates;
and the markers of genes outside PGX-2.

## H. Definition-of-done map

V2: this document with DP and RC. V3: PGX-8 to PGX-11 (the caller) with S2 fixtures.
V4: PGX-3, PGX-16 to PGX-17, T6 to T8. V5: PGX-12, PGX-20, DP-27 and the S4 fixtures
(every gene state, the unphased case, the all-reference case, the all-excluded case).
