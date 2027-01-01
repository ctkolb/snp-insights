# Release panel curation

Status: curated, 94 rows

This document defines how markers are chosen for the release panel
(`data/targets.release.json`) and how each decision is recorded so that it can be
checked offline. It contains the method, the fixed record tables and their rules.
Its tables hold the curated rows for real public markers; every identifier in
the method examples is invented. The consistency suite is
`tests/test_release_panel.py` (run it with `python -B tests/test_release_panel.py`).
The suite runs the same checkers on invented fixtures, which prove that each rule
can fail, and on this document's tables.

## Method

Goals, not quotas: about five everyday traits and about five health-related
markers, fewer when evidence or verification is insufficient. No particular
positive finding is required. A marker enters the panel only when every
criterion below is met from a captured public source; anything unresolved is
excluded and the exclusion keeps a row and a reason code. Two to three ranked
reserves per group are recorded but never placed in the targets file.

Every decision is a row in table T1. Health-related rows carry an additional
ClinVar pair row (T2), an inheritance row (T3) and an inventory row (T5);
trait rows carry evidence rows (T4). Rows are joined by rsID. In the targets
file, an included entry's `condition` equals that row's T1 `label used in
report` and its `gene` equals that row's T1 `gene`, exactly (case sensitive,
non-null; the T1 cell is the text left after the table parser strips
surrounding spaces, the same rule as the T2 `pair condition`). An entry has
exactly these keys: `rsid`, `gene`, `condition`, `category`, `result_type`,
`effect_allele`, `assayability` and `strand`; the evidence tier is derived by
the build and never written in the targets file, and placement fields come from
the dbSNP map supplied at build time. A checker error
in any table fails the suite, and a table that is absent, duplicated or
malformed is an error, never an empty result.

## Criteria

Every criterion must be satisfied from a captured primary source.

1. Identity: the rsID is current in dbSNP, with a GRCh37 chromosome, position
   and a single clear reference and alternate allele (`snp`), or an unambiguous
   `I` or `D` convention (`indel`).
2. Condition or trait mapping: the exact label the report will use is named in
   at least one primary source for that variant.
3. Effect allele and direction: the allele is written as the forward-strand
   GRCh37 letter (or `I` or `D`), the strand is stated, and the direction (which
   genotype raises or lowers the phenotype, or marks carrier status) is recorded.
4. Strand: palindromic sites (A/T and C/G) are excluded by default with reason
   code `palindromic`; the curator flag `strand-ambiguous` may only mark an
   excluded row. A palindromic marker may be included or kept as a reserve only
   when both orientation questions of docs/rule-changes.md RC-1 are answered by
   typed sources in the pack and recorded in one row of the Strand resolution
   table: (A) the evidence side, either the dbSNP and ClinVar alleles agree
   (same `REF>ALT`, with the effect letter one of the two; route `alleles`,
   citing a `dbsnp:` and a `clinvar:` id) or the frequency rule holds (route
   `frequency`, citing a `gwas:` id and exactly one `gnomad:` record of the same
   marker, on the row's chromosome with the two letters of the pair: the
   risk-allele frequency and the gnomAD v2.1.1 frequency of the same letter, both
   in the same continental group (`AFR`, `AMR`, `EAS`, `EUR` or `SAS`, recorded
   for each frequency), both lie strictly outside
   the band 0.5 plus or minus `T-BAND`, differ by at most `T-AGREE`, and the
   complement letter's frequency differs from the risk-allele frequency by more
   than `T-COMPLEMENT`, compared as exact decimals with the values of the
   `rc1-thresholds` block); and (B) the data side, one `manifest:` or `doc:` id,
   in the typed-id grammar of its type, for a public source stating that the
   array reports every probe on the forward strand of the stated build. Such a row has the build/strand cell
   `GRCh37/forward;strand-resolved`, its targets entry has `strand` `resolved`,
   and the report carries the caveat `strand_resolved`. `strand-resolved` never
   marks an excluded row, and an entry `strand` of `ambiguous` is rejected. No
   marker is resolved on a chromosome other than 1 to 22, for a
   `disease_association`, or at an indel; without a data-side source no
   palindromic marker is resolved (owner decision Q-8).
5. Assayability is recorded (section Assayability). It is not a verified
   inclusion criterion unless a public array manifest is in the evidence pack.
6. Evidence threshold. Health-related entries: a ClinVar pair that is eligible
   under the ClinVar pair rule, plus one independent clinical source. Trait
   entries: replicated under the Replication rule.
7. Report safety: the entry can be reported without implying a diagnosis or an
   absolute risk, and its only honest wording is not a recommendation.
8. Not ancestry inference: no text that code writes infers or states the
   reader's ancestry; for a sentence that a model writes, see the accepted limit
   of RD-86 of docs/report-content.md. A trait is not excluded for being
   ancestry-informative alone (owner decision O1 of the v0.7.0 run, 2026-12-29);
   it still passes every other criterion. An included entry whose rsID is in the list of RD-86 of
   docs/report-content.md cites `v070-O1` in its `limitations` cell, its
   population difference is verified from approved population evidence before
   inclusion, and its section carries the ancestry sentence of RD-86. Another
   scoped entry that turns out to be ancestry-informative during curation has
   that evidence recorded, and the owner decides its disposition and any change
   to the list of RD-86. A row excluded as `ancestry-informative` keeps that
   record until it is curated again.
9. Genericity: records contain public identifiers only (rsIDs, ClinVar ids,
   PMIDs, dates); no private paths, names or data.
10. Autosomal: the GRCh37 chromosome from the captured dbSNP record is `1` to
    `22` (rule AUTO-1).
11. Allele- and condition-specific clinical evidence for every health entry
    (the ClinVar pair rule).
12. Criterion 12, inheritance model for every health entry: the record cites an
    inheritance model, the meaning of one effect-allele copy and the meaning of
    two copies, each supported by at least one typed source that is not the
    ClinVar classification record itself (section Inheritance gate).

Criteria 4, 7 and 8 are curator judgments that no checker derives: the T1
`rationale` cell states the basis for each, the DATA review reassesses all three
independently for every row, and an ancestry exception cites an owner decision
id in the `limitations` cell.

## Source hierarchy

Tier P1 counts as primary: the dbSNP record (GRCh37 placement and merge
history) for identity; the ClinVar record (accession, review status,
submitters, condition, allele) for the clinical assertion; the GWAS Catalog
association row and the publication it points to for a trait association.
Tier P2 confirms but is never sufficient alone: curated clinical gene
resources, guideline or consensus statements, population frequency data, target
and disease summaries. Tier P3 is never sufficient: consumer-genomics sites,
encyclopedic pages and any source with redistribution limits. An entry needs P1
for criteria 1 to 3 and one independent P1 or P2 confirmation for criterion 6.

A guideline, review or clinical gene resource is the independent confirmation
of an otherwise eligible pair and the source of the inheritance model. It never
changes a ClinVar pair outcome.

## Result types

Each entry declares `category` (how evidence is derived) and `result_type` (how
the report words it). Exactly three pairs are allowed:

| result type | category | meaning |
|---|---|---|
| `trait` | `trait` | non-medical phenotype association; wording counts copies of the effect allele |
| `carrier_status` | `carrier` | autosomal recessive condition; one copy is worded as carrier status, two copies are never worded as affected; never a diagnosis |
| `risk_association` | `carrier` | susceptibility or dominant condition with incomplete penetrance; association wording that never says carrier |

Every other pair, a missing field, or a value outside these vocabularies
(including case variants) is rejected. The allowed pairs apply to every row of
table T1 whatever its decision (`included`, `reserve` or `excluded`), not only
to the entries placed in the targets file.

The disease-association contract ([disease-associations.md](disease-associations.md),
C-3) defines one more pair for table T1 only:

| result type | category | meaning |
|---|---|---|
| `disease_association` | `disease` | GWAS association of one allele with higher or lower odds of one named disease; population-level association wording only, never a diagnosis, a personal risk or carrier wording |

A T1 row may carry this pair now. The targets file and the build still reject it
until the production support of stage S3 lands; the section Disease
associations below holds its rules.

## Exclusion rule AUTO-1

The release panel is autosomal only. No marker whose GRCh37 chromosome from the
captured dbSNP record is X, Y, PAR or MT is included or kept as a reserve. For a
sex-chromosome or mitochondrial marker the same effect allele means different
things by sex or ploidy, the sex is inferred from the file, and the wording
contract (copies of the effect allele; carrier status) cannot state that
distinction without an interpretation this release does not make. The
hemizygous handling in the annotator stays and stays tested, but no release
entry exercises it. Such a row is recorded as excluded with reason code
`non-autosomal-out-of-scope`.

| token | verdict | row treatment |
|---|---|---|
| `1` to `22` (canonical decimal, no leading zero, no `chr` prefix) | autosomal | may be included, reserved or excluded for other reasons |
| `X`, `Y`, `PAR`, `MT` (exact upper case) | recognized non-autosomal | decision must be excluded with the code above |
| anything else (empty, `0`, `01`, `23` to `26`, `M`, `XY`, `chr1`, lower case, padded) | malformed | checker error for the whole table |

Exception (docs/rule-changes.md RC-2): a marker on chromosome `X` only, never `Y`,
`PAR` or `MT`, may be included or kept as a reserve when its result type is
`discussion_prompt` or `pgx_gene`; carrier, risk, trait and disease markers on X
stay excluded with the code above. Its wording is chosen by the call's zygosity,
never by naming the reader's sex: a `hemizygous` call (an inferred male file whose
two letters agree) uses the single-copy wording, `het` and `hom_alt` in an inferred
female file read as for an autosome, and every other call, including any call in a
file whose sex cannot be inferred, uses the neutral wording. An X result states
allele counts only, with no phenotype term; the report's Provenance line is the
only place the inferred sex is printed. A palindromic marker on X is never
resolved (criterion 4).

## ClinVar pair rule

The clinical assertion for a health entry is evaluated per (allele, condition)
pair: the allele is the entry's forward-strand GRCh37 effect allele and the
condition is the curated label. In table T2 the pair allele equals the T1
effect allele, and the T2 `pair condition` cell must equal the T1 `label used in
report` exactly (the cell text after the table parser strips surrounding spaces;
no case folding). The steps below run in order and are checked by the function
that computes the pair outcome from the considered-records cell.

### Considered set

All ClinVar VariationIDs that the frozen evidence pack associates with the
entry's rsID, for every assembly. Every id is listed in the record, whatever its
disposition, and the list must equal the pack inventory (table T5) as a set.

### Allele mapping

For each considered record the alternate allele is derived on the forward
GRCh37 strand from the captured genomic placement (position, reference,
alternate in VCF style) and cross-checked against the captured dbSNP placement.
A letter is never taken from coding-strand notation or from a display name.
No normalization is performed without a typed reference window from the pack: a
representation that is not left-anchored is complex.

| record kind | requires (the dbSNP placement of the same rsID) | letter |
|---|---|---|
| single-nucleotide | dbSNP kind single-nucleotide; same chromosome, position and reference | the record's alternate letter |
| deletion (reference starts with alternate) | dbSNP deletion; same chromosome, position, reference and alternate, hence the same span | `D` |
| insertion (alternate starts with reference) | dbSNP insertion; same chromosome, position, reference and alternate, hence the same inserted sequence | `I` |
| anything else | none | `?` with a reason |

The reasons for `?` are a closed list: `no-grch37-placement`,
`position-or-ref-mismatch`, `kind-mismatch`, `span-mismatch`, `complex`,
`malformed`, `notation-only`. An ambiguous indel is rejected explicitly as `?`,
never matched silently.

With a typed reference window (docs/rule-changes.md RC-5) two indel placements
are put in one canonical form before they are compared: both are trimmed (the
shared suffix, then the shared prefix) and then left-aligned against the window,
a typed `refseq:<accession>:<start>-<end>` record of the pack with its captured
sequence, never fetched while checking. If the two canonical forms are equal the
letter is `D` for a deletion or `I` for an insertion; the kind must agree. A pair
equal as written that the rule above accepts as left-anchored needs no window.
The window is usable only if its accession is the accession of both placements,
it covers the span of each, and the left alignment of each ends at a stop base
inside it; a window that fails this, or is truncated at the reference edge, is
treated as missing. Two reasons are added to the closed list:
`no-reference-window` (normalization is needed and no usable window is in the
pack) and `normalization-mismatch` (a usable window shows a different canonical
form, or a reference allele that differs from a placement). The event length, the
longer of the deleted and the inserted sequence after trimming, is at most
`E-MAX` (50) bases; a longer or complex event `E-MAX` (50) bases; a longer or complex event stays `complex`, and an indel is never
palindromic. A SNV is mapped exactly as above.

### Qualifying record

A record qualifies for the pair when its mapped letter equals the effect
allele, its condition list contains the curated label by the alias-file
semantics, and its classification can be attributed to that condition (a
per-condition record or a single-condition record). A record whose
classification is shared by several conditions does not qualify (disposition
`other-condition`).

### No carry-over

Review stars, significance and conflict status are computed from qualifying
records only. Stars from a record for another allele or another condition are
never used. A record that does not qualify is listed with its disposition
(`other-allele`, `other-condition` or `unmapped`) and ignored. Supersession is
derived, never written.

### Significance groups

Case-insensitive prefix match on the ClinVar term, first hit wins, unknown terms
map to `AP`: `P` is pathogenic, likely pathogenic or a composite beginning with
pathogenic; `B` is benign or likely benign; `U` is uncertain significance; `RF`
is risk factor or risk allele; `AP` is association, protective, drug response,
affects, other or not provided; `CF` is an aggregate conflicting-classifications
term.

### Grammar G-1

The `considered records` cell of table T2 is `-` (empty) or items separated by
`;` with no spaces:

```
<VariationID>=<letter>/<disposition>/<group>/<stars>
9001001=A/match/P/2;9001002=C/other-allele/B/1;9001003=?/unmapped/AP/0
```

The VariationID is one or more digits and unique within the cell; the letter is
one of `A C G T I D ?`; the disposition is `match`, `other-allele`,
`other-condition` or `unmapped`; the group is `P B U RF AP CF`; the stars are
`0` to `4`. Cross-field errors have named codes: `letter-disp-mismatch` (the
letter is `?` if and only if the disposition is `unmapped`),
`match-letter-not-pair-allele`, `other-condition-letter`, `other-allele-letter`
(different from the pair allele and not `?`) and `letter-class-mismatch` (`I` or
`D` only with a pair allele of `I` or `D`, and the reverse for `A C G T`).

### Conflict

Let Q be the `match` items and G the set of their groups. The pair is in
conflict when `CF` is in G, or when at least two of `P`, `B`, `U` are in G.
`RF` and `AP` never create a conflict and never contribute stars to a result
based on `P`.

### Resolution

A conflict is resolved only by a qualifying ClinVar record of the same pair,
named in the `resolution` cell as the typed id `clinvar:vcv:<VariationID>`.
Rule R-RES: the resolution is valid when (a) the id is a `match` item, (b) its
group is `P`, (c) its stars are at least 3 (expert panel is 3, practice
guideline is 4), (d) the pair is in conflict, and (e) it is not contested: no
other `match` item of group `B` or `U` has stars at least equal to the
resolver's. A `CF` item never contests. The violations are checker errors, not
outcomes: `resolution-not-typed` (a bare number), `resolution-wrong-type` (any
other type, including a PubMed, GeneReviews or guideline id, or a different
ClinVar record type), `resolution-not-matched`, `resolution-not-p`,
`resolution-low-stars`, `resolution-without-conflict` and
`resolution-contested`. A guideline, review or chapter can never resolve a
ClinVar conflict; an unresolved conflict is excluded.

### Supporting group

The supporting group S is the only source of the pair's stars. For
`carrier_status` it is `P` when `P` is present, otherwise undefined. For
`risk_association` it is `P` when present, otherwise `RF` when present,
otherwise undefined (precedence `P` over `RF`). A resolved pair has the
resolver, group `P`, as S. Records outside S are listed and ignored: they never
raise or lower the stars. The pair's stars are the maximum within S. The table
lists every non-conflicting group set; every other non-empty set of the six
groups is a conflict.

| group set | carrier_status supporting group | risk_association supporting group |
|---|---|---|
| P | P | P |
| P, RF | P | P |
| P, AP | P | P |
| P, RF, AP | P | P |
| RF | - | RF |
| RF, AP | - | RF |
| AP | - | - |
| B | - | - |
| B, AP | - | - |
| U | - | - |
| U, AP | - | - |
| B, RF | - | RF |
| B, RF, AP | - | RF |
| U, RF | - | RF |
| U, RF, AP | - | RF |

### Pair outcome

Evaluated top-down, first hit wins:

| step | condition | outcome |
|---|---|---|
| 0 | the considered cell is `-` | `excluded:no-allele-condition-match` |
| 1 | the cell is not empty and every item has letter `?` | `excluded:allele-not-mappable` |
| 2 | Q is empty | `excluded:no-allele-condition-match` |
| 3 | conflict and resolution is `-` | `excluded:conflicting-evidence` |
| 4 | S is undefined | `excluded:ineligible-significance` |
| 5 | the stars of S are below 2 | `excluded:insufficient-review-status` |
| 6 | otherwise | `eligible` |

The cells `matched record ids` (the `match` items), `matched significance`
(the group of S, or `-`), `stars` (the stars of S, or `-`) and `pair outcome`
must equal the computed values. `matched review status` is informational text.
Any health entry kept as included or reserve requires `eligible`. Trait entries
do not use ClinVar for eligibility.

## Inheritance gate

Criterion 12 is checked per health entry with table T3. The closed vocabulary
of models:

| model | meaning | allowed result type |
|---|---|---|
| `AR` | autosomal recessive | `carrier_status` only |
| `AD-IP` | dominant with reduced penetrance, or a susceptibility allele | `risk_association` only |
| `SUSC` | susceptibility, modifier or complex | `risk_association` only |
| `AD` | dominant with high penetrance | none; excluded with `inheritance-out-of-scope` |
| `UNRESOLVED` | sources conflict or are missing | none; excluded with `inheritance-unresolved` |
| `n/a` | trait entries only | `trait` only |

When the sources of a row disagree on the model for the same gene-condition pair, a fixed
precedence among source types decides, and the decision is recorded in the sources cell, never silent. The
order is `genereviews` (an expert-authored chapter for the gene and condition), then `clingen` (a
gene-disease curation), then `pmid` (a peer-reviewed review or guideline cited by id), then `medgen` (an
aggregator derived from other sources, so it ranks last). A source records the model it states with a token
`states:<typed-id>=<MODEL>`, where the typed id is one of the row's own sources and the model is `AR`,
`AD-IP`, `SUSC`, `AD`, `n/a` or `MIXED` (the source says the forms differ by variant, as for MEFV, so it
never decides at gene level). The decision is one token `precedence:<winner>><loser>=<reason>` with two
source types and a lowercase hyphenated reason. A higher source decides only if it is one of the row's
sources and states the row's model for the condition, it is the highest ranked source that states a model,
and the loser states a different one. If it is silent or `MIXED`, or two sources of its rank disagree, the
row stays `UNRESOLVED` (excluded with `inheritance-unresolved`). A resolved row with disagreeing sources and
no `precedence:` token is an error, and so is a token or a statement that names a source that is not among
the row's sources. The model vocabulary above is unchanged.

Allowed combinations of model, result type and supporting group: `AR` with
`carrier_status` and `P`; `AD-IP` or `SUSC` with `risk_association` and `P` or
`RF`; `n/a` with `trait`; `SUSC` with `disease_association` and no
supporting group (`-`; contract C-31). Every other combination is an error. Each health row
needs at least one inheritance source of type `genereviews`, `medgen`, `clingen`
or `pmid` (a ClinVar id alone never qualifies). For `AR` the one-copy meaning
contains the word carrier and the two-copy meaning is not empty. For `AD-IP`
and `SUSC` neither meaning contains the word carrier (whole-word match, any
case). Empty copy-meaning cells on a kept health row are errors.

## Assayability

The T1 columns `assayability_status` and `assayability_source` record whether
the marker's presence on the genotyping array was verified. The status is
`verified-from-public-manifest`, which requires a typed `manifest:<id>` source,
or `unknown-provisional`, which carries `-` as source and is not a verified
criterion. No public array manifest is in the evidence pack, so no entry may be
worded as being on the array in any tracked file. The owner's aggregate
coverage decision, with reserves as the remedy, decides whether the panel is
adequate; no per-marker coverage is ever shared.

## Replication

Trait entries need replicated evidence, evaluated by one function over table
T4. Constants: at least two independent groups, a significance threshold of
5e-8 (inclusive), and at most one functional group.

A row is dropped, in this order, with the first failing code:
`trait-mismatch` (the reported trait is not the label or an alias-file
equivalent), `allele-mismatch` (the row's effect allele is not the entry's),
`orientation-unverified` (palindromic and other rows need verified orientation),
`evidence-not-in-pack` (the orientation source is absent or not in the evidence
pack; a functional row also needs its publication in the pack),
`direction-missing`, `p-missing` or `p-malformed` (association rows only; a
functional row has no p-value). A `p-value` cell is a decimal string in
`(0, 1]`, parsed exactly with decimal arithmetic and never as a binary float:
a mantissa of ASCII digits (`5`, `5.`, `.5`, `5.25`) and an optional exponent of at most seven ASCII
digits with an optional sign, the whole cell and nothing else. An underflowing value such as `1e-400`
parses, and the 5e-8 threshold is compared exactly, so a value above it by one unit in the last digit is
not significant. Zero, a value above 1 by any amount, a sign on the mantissa, a space, a longer exponent
and any other string are rejected as `p-malformed`. Rows that pass are
direction-eligible. Two more
checks decide whether a row can form an independent group: `cohort-unknown` and
`evidence-not-in-pack` (the cohort source). Unknown independence, unverified
orientation or an unrecorded direction therefore never count. A publication
detail missing from the pack is never filled from memory.

Independent groups are derived, never written: rows with the same PMID, the
same cohort id, or a declared overlap in either direction form one cluster, and
each cluster is one group. A functional paper counts as at most one group, only
when at least one GWAS group is present (functional-only evidence is zero
groups), needs a distinct cohort and verified orientation, and never supplies
the p-value requirement.

| status | condition |
|---|---|
| `conflicting-evidence` | direction-eligible rows include both up and down |
| `no-counted-evidence` | zero groups |
| `single-study` | exactly one group |
| `not-significant` | two or more groups but no eligible association row with p at or below the threshold |
| `replicated` | two or more groups, all directions equal, and at least one eligible association row at or below the threshold |

An entry that is not `replicated` is excluded with `conflicting-evidence`,
`single-study` or `no-independent-confirmation`; the code `evidence-not-in-pack`
applies only when the status is `no-counted-evidence` and some rows were dropped
for unverified orientation, unknown cohort or missing evidence.
The `counted` cell of T4 is a claim the checker recomputes.

### Non-GWAS route

A trait entry meets the trait bar in one of two ways, never a mix of the two: the
GWAS replication above, or the non-GWAS route (docs/rule-changes.md RC-6), a
second way to meet the trait bar that is evaluated over table T6. A GWAS group and
a non-GWAS row are never added together, so one GWAS group with one weak non-GWAS
row is single-study and excluded. The non-GWAS route needs at least two
independent groups, derived by the same cluster rule (the same source id, the same
cohort id or a declared overlap), and at least one group is a published study (a
`functional` row, source kind `pmid`). A row counts only as a `functional` row (a
peer-reviewed study of the exact phenotype) or a `pharmgkb` row (a PharmGKB
clinical annotation of level `1A` or `1B`), with the exact label or an alias-file
equivalent (no proxy phenotype), the entry's effect allele, verified orientation
(a palindromic marker needs its strand resolved, RC-1), its sources in the pack, a
direction and a known cohort. A `clinvar`, `cpic` or `guideline` row is context
for a trait. For `prompt` and `pgx` entries a `guideline` row, or a `cpic` row of
level A or B, is the bar; `pharmgkb`, `clinvar` and `functional` rows are context.
No p-value is recorded on a non-GWAS row, and a row whose design is `ld-proxy`,
`eqtl`, `expression-only` or `candidate-gene` (a candidate-gene study without a
functional readout) never counts; only `clinical-study` and `functional-readout`
do. A ClinVar `drug response` or `association` record is `clinvar` context only.
An entry that meets the bar by this route carries `route` `non_gwas` and the
checker's own group count `non_gwas_groups` in its targets entry; the finding then
carries `evidence.route`, and its evidence clause reads `Evidence tier: <tier>,
from published clinical and functional studies.` An entry on the GWAS route
carries no route.

## Typed ids

Evidence is cited by typed id, `<type>:<id>`, separated by `;`. Types:
`dbsnp:rs<digits>`, `clinvar:vcv:<digits>`, `clinvar:rcv:RCV<digits>`,
`gwas:GCST<digits>`, `pmid:<digits>`, `genereviews:NBK<digits>`,
`medgen:<id>`, `clingen:<id>`, `manifest:<id>`,
`gnomad:<chrom>-<pos>-<ref>-<alt>` (grammar `[0-9XY]+-\d+-[ACGT]+-[ACGT]+`
after the prefix; the gnomAD answer behind a recorded allele frequency,
contract C-50), and `doc:<id>` (grammar `[a-z0-9][a-z0-9-]{1,60}` after the
prefix; a public vendor document, the data-side source of a strand
resolution, RC-1). Dates are ISO calendar dates
(`YYYY-MM-DD`, UTC). An id without a type, with an unknown type, or an invalid
date is an error on any included or reserve row.

Four more typed ids are cited outside the T1 sources cell (amended: r224-S-6). Each has the grammar
after its prefix that the code uses: `guideline:<id>` (grammar `[a-z][a-z0-9-]{2,60}`; a guideline record of
DP-12, also the allele-definition source of a gene, PGX-5), `cpic:<gene>-<drug>` (grammar
`[a-z0-9]+-[a-z][a-z-]*`; a CPIC gene-drug pair), `pharmgkb:<accession>` (grammar `[A-Za-z0-9]+`; a PharmGKB
clinical annotation) and `refseq:<accession>:<start>-<end>` (grammar
`[A-Z]{2}_[0-9]{6,9}\.[0-9]{1,3}:[1-9][0-9]*-[1-9][0-9]*`; the reference window of RC-5: positions are 1-based
and inclusive, the end is not before the start, and the pack sequence holds exactly end minus start plus one
letters; only `parse_window` in tools/evidence.py reads it). (amended: r228-I) T6 uses guideline:, cpic: and
pharmgkb: by source kind. T7 and T8 use guideline: for the gene allele-definition source. The pack stores refseq:
reference windows for RC-5. A T1 sources cell accepts only the first list above, and the `doc:` id also needs a
record (RC-1.2).
(amended: r240-1) The one addition is the `guideline:<id>` id of DP-12: the T1 sources cell of an included
discussion-prompt row cites every guideline id of its staged prompt (the `source_ids` of its entry in
data/targets.release-fast-track.json), no row of another kind cites one, and each cited id is a registered
guideline (grammar `[a-z][a-z0-9-]{2,60}`, the same grammar as in T6). The checker compares the T1 cell with the
staged entry; a malformed, unregistered, missing or extra guideline id is an error.

A `doc:` id must name a record in the Document records table (T9) with a pack file (the queries-file row that
found the document), the saved page hash and the scope the page states. The checker verifies that the id, the
pack file and both hashes are present and well formed, and that a palindromic row citing a `doc:` source cites
a recorded one. REVIEW verifies that the saved page matches the recorded hash and reads the located sentences:
the pack holds the hash only and the page text stays outside the pack and this repository, so the check that the
sentences say what RC-1 (B) needs is a reviewer step, never an automated one (amended: r224-D-A).

## Reason codes

Excluded rows carry exactly one code; included and reserve rows carry a dash.

- `conflicting-evidence`
- `single-study`
- `palindromic`
- `unclear-allele`
- `not-assayable` (repeat expansions and large indels only)
- `label-mismatch`
- `ancestry-informative`
- `owner-declined`
- `non-autosomal-out-of-scope`
- `allele-not-mappable`
- `no-allele-condition-match`
- `ineligible-significance`
- `insufficient-review-status`
- `inheritance-unresolved`
- `inheritance-out-of-scope`
- `no-independent-confirmation`
- `evidence-not-in-pack`
- `proxy-only` (disease rows: the candidate has no T4 row under its own rsID,
  and the pack holds rows only for rsIDs linked to it; never used when any row
  exists under the candidate rsID, which is `label-mismatch` when every such
  row reports a different phenotype; contract C-12, C-49)
- `ancestry-unrecorded` (disease rows: the rows that would count lack a
  recorded ancestry or sample size for their stage, so fewer than the required
  groups remain; contract C-25, C-49)
- `x-linked-out-of-scope` (retired; replaced by the autosomal code above)
- `no-guideline` (prompt rows: the kind's bar of DP-9 is not met: no typed guideline record with identifier, class excerpt hash and a recommendation that addresses the topic) (amended: r224-D-B)
- `drug-not-named` (pgx rows: no registry drug meets PGX-3) (amended: r224-D-B)
- `proxy-marker` (the marker is an LD tag or a partial definition of the defining allele) (amended: r224-D-B)
- `guideline-not-population` (prompt rows: the guideline record exists but does not cover this marker's population or finding) (amended: r224-D-B)
- `guideline-withdrawn-or-superseded` (prompt rows: the guideline record is withdrawn or replaced by a later statement) (amended: r224-D-B)
- `definition-needs-multiple-markers` (pgx rows: the source allele definition needs markers the row cannot measure together) (amended: r224-D-B)
- `unresolved-strand` (pgx rows: a defining marker is palindromic and RC-1 does not resolve it; PGX-7) (amended: r224-D-B)
- `unphased-not-supported` (pgx rows: every plausible genotype at the common alleles is unphased-ambiguous; PGX-11, PGX-14) (amended: r224-D-B)
- `allele-name-unsupported` (pgx rows: the source allele name does not fit the registered grammar and the owner declines to widen it) (amended: r224-D-B)

The nine codes marked "(amended: r224-D-B)" are the closed-list additions of docs/discussion-prompts.md
DP-14 and docs/pharmacogenomics.md PGX-7, PGX-11 and PGX-14; the existing codes keep their meaning, and a
code outside this list is an error. The evaluation outcomes cpic-level-below-bar and orientation-unverified
stay the outcomes of table T6 (RC-6); they are not T1 reason codes.

## Disease associations

Rows of the pair `disease_association` / `disease` follow the contract in
[disease-associations.md](disease-associations.md) (clauses C-1 to C-54). Its
curation rules use the existing tables T1, T3, T4 and T5 (no new table, no new
column); `tests/test_release_panel.py` checks each rule below on invented
fixtures.

Phenotype: a T4 row counts only when its reported trait equals the label or an
alias-file member after normalization; containment never counts, so a
composite such as "X or Y" is dropped `trait-mismatch` (C-7).

Own pack records (C-10, C-50): a counted row's `orientation source` is `dbsnp:`
plus the row's own rsID, and its `gwas:<study accession>` and `pmid:<PMID>` are
in the evidence pack; otherwise the row is dropped `evidence-not-in-pack`. The
T1 sources cite `gwas:` and `pmid:` for every own-rsID GWAS row, counted or
dropped.

Evidence groups: an entry needs two independent groups, each holding a counted
association row with p at or below 5e-8; a functional row never counts and
is dropped `functional-not-counted` (C-15). Disease cohort ids start with a
kind prefix: `meta-` (a meta-analysis),
`consortium-` (one consortium lineage), `biobank-` (one biobank) or `study-`
(any other cohort). By default every `meta-` row is clustered with every other
`meta-`, `consortium-` and `biobank-` row; only an `independence:` token for
that cohort pair separates them. A status of `not-significant` maps to
`no-independent-confirmation`. Only counted rows decide `conflicting-evidence`;
a dropped row never vetoes the counted groups (C-13).

Stage, ancestry and size (C-22): the `sample ancestry` cell is
`<stage>:<code>[+<code>...]` and the `sample size` cell is
`<stage>:<cases>/<controls>` or `<stage>:n=<total>`, where `<stage>` is
`discovery`, `replication` or `combined` and is the same in both cells, and
each code is from the closed vocabulary `european`, `east-asian`,
`south-asian`, `african`, `hispanic-latino`, `middle-eastern`, `oceanian`,
`mixed`, `other`. A row with `-` in either cell is dropped
`ancestry-unrecorded`; when fewer than two significant groups remain because of
such rows, the entry is excluded `ancestry-unrecorded`.

T1 `direction/meaning` of an included or reserve disease row is exactly
`susceptibility: each copy of the <X> allele is associated with higher odds of <label> in studies; association wording only`
or
`protective: each copy of the <X> allele is associated with lower odds of <label> in studies; association wording only`,
with the T1 effect allele and label; the word equals the direction of the
counted rows (`up` is susceptibility, `down` is protective).

Tokens on an included or reserve disease row, each a `; `-separated item:

- rationale `independence:<cohort-a>|<cohort-b>=<typed id>[,<typed id>...] (<basis>)`,
  one for every pair of counted groups; each typed id is in the evidence pack;
- rationale `or:<row id>=<value> (<low>-<high>)` for every counted row, as
  published per copy; the value is above one for `up` and below one for `down`,
  and lies within its interval; the token of the strongest counted row (lowest
  p) of each group is that group's summary (C-20);
- rationale `af-spread:<number> over <group>[,<group>...]`, a number from 0 to 1
  over two or more of `afr`, `amr`, `asj`, `eas`, `fin`, `nfe`, `sas`; a spread
  at or above 0.20 is flagged and the row may only be included, never kept as
  reserve, with limitations `owner-decision:<id>` equal to the approved
  exception for that rsID (C-25, C-26, owner decision O-5);
- rationale `alias-review:<alias>=<sameness reason>` for every alias a counted
  row used;
- limitations `ancestry-scope:<code>[,<code>...]`, in vocabulary order, equal to
  the codes of the counted rows at p at or below 5e-8.

T3: a kept disease row has model `SUSC`, the copy meanings
`one copy: higher association with <label>` and
`two copies: further higher association with <label>` (`lower` for a
protective row), and a `pmid`, `genereviews`, `medgen` or `clingen` source. A
disease row has no T2 row.

Exclusions: exactly one reason code fits each evidence state (C-12, C-49).
`label-mismatch` needs at least one T4 row under the candidate rsID, every one
dropped `trait-mismatch`; `proxy-only` needs no own row and a rationale token
`proxy:rs<digits>` naming a linked rsID whose dbSNP record is in the pack and
which has an exact-label T4 row; with neither, the code is
`no-independent-confirmation`.
A disease label matching a forbidden report pattern of contract C-43, other
than through the word "disease", is an error (C-44).

Scope (C-52): the candidates rs10757278, rs2200733, rs11209026 and rs4245791
each have a disease T1 row with a decision, and the existing rs11887534 row has
a decision; included disease rows and disease entries of the targets file are
the same set. An all-excluded outcome is valid; it ships no production code,
schema or template change (C-52).

## Tables

Each table below has a fixed header. A test parses them; a header that differs
by one character, a duplicated table, a ragged row or a missing table is an
error.

### T1 Decision table

The `decision` cell is `included`, `excluded`, `reserve` or `deferred` (amended: r224-D-B). A `deferred` row
(PGX-14: CYP2B6 is recorded as deferred, not as an exclusion for evidence) carries the reason code `-`, as an
included or reserve row does; only an `excluded` row carries a code from the Reason codes list.

A gene-level row records a pharmacogenomics gene decision that has no defining marker row (amended: r232-R1): its
`rsID` cell is the gene symbol (equal to its `gene` cell), its category is `pgx` and its decision is `excluded` or
`deferred`. Such a row may carry `-` in the `build/strand` and `effect allele (fwd, GRCh37)` cells, and `-` in the
`chrom (GRCh37)` cell only when the frozen pack holds no gene record for it (a gene record's chromosome is used when it
exists). Every marker row, and every gene-level row with another decision or category, keeps all three cells.

| rsID | gene | chrom (GRCh37) | label used in report | result type | category | effect allele (fwd, GRCh37) | direction/meaning | build/strand | assayability_status | assayability_source | sources (typed ids) | retrieved (UTC date) | rationale | limitations | decision | reason code |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| rs334 | HBB | 11 | Sickle cell disease | carrier_status | carrier | A | one copy: carrier of sickle cell trait; two copies: sickle cell disease | GRCh37/forward;strand-ambiguous | unknown-provisional | - | dbsnp:rs334;clinvar:vcv:15333;clinvar:rcv:RCV000016574;gnomad:11-5248232-T-A;genereviews:NBK1377;medgen:C0002895;manifest:n0d-dbsnp-rs334;manifest:n0d-alleles | 2026-11-09 | strand: palindromic T/A (dbSNP NC_000011.9 11:5248232 T>A,C,G, effect allele A); RC-1 (A) passes (dbSNP T>A and VCV 15333 T>A agree); RC-1 (B) is not met (amended: r240-7): the vendor record doc:vendor-raw-data-strand (T9) does not establish that every probe is on the forward strand of the stated build (owner ruling D1 on review r237), so the strand stays unresolved until a public source states it, and the row is excluded under `palindromic` and flagged strand-ambiguous; no strand resolution row is written (strand-resolved never marks an excluded row); inheritance (RC-3): GeneReviews NBK1377 (supplement 2 capture/owner-saved/NBK1377.html, sha256 31d52723294a84eeb0b456c402d5d84bffccec3438ae399d66c54f314d4172c9) states that sickle cell disease is inherited in an autosomal recessive manner; MedGen C0002895 gives a hierarchy placement only; ClinVar pair rule: the frozen supplement 3 (evidence/v0.5.0-supp3) holds VCV 15333 (version 185, last updated 2026-11-29, retrieved 2026-12-08) with its 17 RCV records; the owner-stated ClinVar label "Hb SS disease" (MedGen C0002895, owner ruling S-1) is the sole condition of RCV000016574, Pathogenic, criteria provided, multiple submitters, no conflicts (two stars), so the earlier gap (the per-condition record absent from the frozen packs) is closed and the T2 row (15333=A/match/P/2, eligible) stands; the strand gap remains and keeps the row excluded; gnomAD A 0.0044 rare; report-safety: carrier wording; not ancestry-informative | array presence not verified; palindromic site (reference/effect T/A) whose strand is unresolved (RC-1 (B) not met), flagged strand-ambiguous | excluded | palindromic |
| rs33930165 | HBB | 11 | Hemoglobin C disease | carrier_status | carrier | T | one copy: carrier of hemoglobin C trait; two copies: hemoglobin C disease | GRCh37/forward | unknown-provisional | - | dbsnp:rs33930165;clinvar:vcv:15126;clinvar:rcv:RCV000016284;manifest:n0d-dbsnp-rs33930165;manifest:n0d-alleles | - | strand: non-palindromic C/T; report-safety: carrier wording; not ancestry-informative; O-3: RCV000016284 names the curated condition (HEMOGLOBIN C); D-54-3: the attributing record RCV000016284 has no assertion criteria (0 stars), so the pair is ineligible; the pair is eligible in neither the RCV nor the aggregate; O-4: no independent inheritance source names hemoglobin C disease, so the row is also inheritance-unresolved; O-1: N0d alleles C>A,G,T, effect allele T | array presence not verified; the attributing record carries no assertion criteria and no GeneReviews or MedGen inheritance source names hemoglobin C disease | excluded | inheritance-unresolved |
| rs113993960 | CFTR | 7 | Cystic fibrosis | carrier_status | carrier | D | one copy: carrier; two copies: cystic fibrosis | GRCh37/forward | unknown-provisional | - | dbsnp:rs113993960;clinvar:vcv:7105;clinvar:rcv:RCV000007523;gnomad:7-117199644-ATCT-A;genereviews:NBK1250;medgen:C0010674;manifest:n0d-dbsnp-rs113993960;manifest:n0d-alleles | 2026-12-08 | strand: deletion; identity (RC-5): the pack window refseq:NC_000007.13:117199544-117199707 normalizes the ClinVar record (VCF 7:117199644 ATCT>A) and the dbSNP placement (7:117199645 TCTT>T) to the same deletion at 117199645, so the letter is D and the record 7105 maps; inheritance (RC-3): GeneReviews NBK1250 (supplement 2 capture/owner-saved/NBK1250.html, sha256 2649749ef6e998fbee004102d1e4ce61820b42a9a2aac377cfacd97e073c0fe0) states that CF is inherited in an autosomal recessive manner; MedGen C0010674 states no model; ClinVar pair rule (amended: r241-2): the frozen supplement 3 (evidence/v0.5.0-supp3, manifest digest 7d74affa19847cc048a249e8ad11c899504a30196e95e37cf9e8149bbb1086d4, 9 files) holds VCV 7105 (version 216, last updated 2026-11-29, retrieved 2026-12-08) with its 18 RCV records; the one RCV whose sole condition is the curated label, RCV000007523 (Cystic fibrosis, label exact), is Pathogenic with review status practice guideline (four stars, last evaluated 2004-03-03), so the classification is attributed to the curated condition and, with the deletion mapped to D by RC-5, the T2 pair is eligible (7105=D/match/P/4): the earlier gap of a per-condition record that no frozen pack held is closed and the earlier exclusion no longer applies; the independent clinical source is GeneReviews NBK1250 (criterion 6); strand: a deletion is never palindromic, so criterion 4 raises no strand issue; autosomal: chromosome 7; array presence stays unknown-provisional (no public manifest); gnomAD 0.0080 (the genome frequency, 251 of 31374 alleles, as the build rule takes it; the exome frequency is 0.0071) is rare, and the annotator gives the deletion effect allele the rarity `rare` from the one shorter alternate of the record (owner answer R2, amended: r255-CFTR), so a detected copy carries the rare-allele caveat (`rare_ppv`), which the limitations cell states, and the genome continental spread 0.013 (eas 0.000 to nfe 0.013) is far below the 0.20 screen; report-safety: carrier wording, no diagnosis; not ancestry-informative; merged into the shipped panel at S4 (amended: r255-CFTR); data/targets.release-fast-track.json stays as the staged provenance record (owner ruling S-1 on code review 2, owner answer C1 and owner decision D-6) | array presence not verified; the deletion is one of many CFTR variants, so a result without it does not exclude carrier status; a detected copy is a rare-allele array call that should be confirmed by a clinical-grade test, and the report attaches the `rare_ppv` caveat to it (the deletion is rare by owner answer R2, amended: r255-CFTR) | included | - |
| rs1800562 | HFE | 6 | Hereditary hemochromatosis | carrier_status | carrier | A | one copy: carrier of the C282Y allele; two copies: hereditary hemochromatosis | GRCh37/forward | unknown-provisional | - | dbsnp:rs1800562;clinvar:vcv:9;genereviews:NBK1440;medgen:C3469186;clinvar:rcv:RCV000000019;manifest:n0d-dbsnp-rs1800562;manifest:n0d-alleles | 2026-11-09 | strand: non-palindromic G/A; report-safety: carrier wording, no diagnosis; not ancestry-informative; O-3: RCV000000019 (Hemochromatosis type 1) names the curated label through the alias "hemochromatosis type 1"; D-54-3: the attributing record RCV000000019 is Pathogenic with multiple submitters (2 stars), not the one-star RCV000308358; O-1: N0d alleles G>A,T, effect allele A | array presence not verified; the record classification is shared across several conditions but an RCV names the curated one; multi-allelic site (dbSNP alternates A, T): criteria 1 and 4 are read for the reference/effect pair (D8) | included | - |
| rs1799945 | HFE | 6 | Hereditary hemochromatosis iron studies | discussion_prompt | prompt | G | a prompt candidate for iron studies; no entry | GRCh37/forward | unknown-provisional | - | dbsnp:rs1799945;clinvar:vcv:10;gnomad:6-26091179-C-G;genereviews:NBK1440;medgen:C3469186;clinvar:rcv:RCV000394716;manifest:n0d-dbsnp-rs1799945;manifest:n0d-alleles | 2026-12-07 | strand: palindromic C/G (dbSNP NC_000006.11 6:26091179 C>G,T); RC-1 (A) passes (dbSNP C>G and VCV 10 C>G agree), (B) rests on the vendor record doc:vendor-raw-data-strand; the row is excluded, so no strand resolution row is written; no-guideline: the guideline record hfe-easl-2022 (supplement 1 guidelines/hfe-easl-2022.json) is citation-only, its class text hash is null, so the bar of DP-9 is not met; GeneReviews NBK1440 states autosomal recessive with low clinical penetrance, and a markedly lower penetrance for H63D genotypes, so a carrier or prompt reading would also overstate; owner decision: excluded unless the evidence changes (r223 answer list, E-3 of r221), and it did not; the carrier route of v0.4.0 (palindromic, 1 star, insufficient-review-status) is superseded and its T2 and T3 rows are removed; gnomAD G 0.108; v0.7.0 S2: owner decision O8 (docs/proposal-v0.7.0.md): this allele alone is ruled out; with one copy of the rs1800562 allele it is a conditional candidate for results read from several markers, after this run | array presence not verified; palindromic marker (the strand-ambiguous flag marks only a palindromic exclusion); no guideline record with a class excerpt hash | excluded | no-guideline |
| rs6025 | F5 | 1 | Factor V Leiden thrombophilia | risk_association | carrier | T | one copy: increased association; two copies: further increased association | GRCh37/forward | unknown-provisional | - | dbsnp:rs6025;clinvar:vcv:642;genereviews:NBK1368;clinvar:rcv:RCV000454249;manifest:n0d-dbsnp-rs6025;manifest:n0d-alleles | 2026-11-09 | strand: reference/effect pair T/T, not A/T or C/G, non-palindromic; report-safety: association wording without carrier; not ancestry-informative; O-3: RCV000454249 names the curated condition by alias (thrombophilia due to activated protein C resistance); D-54-3: the attributing record RCV000454249 is Pathogenic with multiple submitters (2 stars), not the expert-panel drug-response aggregate; O-1: N0d alleles T>C,A,G, effect allele T | array presence not verified; dominant reduced-penetrance association, never a diagnosis; multi-allelic site (dbSNP alternates C, A, G): criteria 1 and 4 are read for the reference/effect pair (D8) | included | - |
| rs1799963 | F2 | 11 | Prothrombin thrombophilia | risk_association | carrier | A | one copy: increased association; two copies: further increased association | GRCh37/forward | unknown-provisional | - | dbsnp:rs1799963;clinvar:vcv:13310;genereviews:NBK1148;clinvar:rcv:RCV005419865;manifest:n0d-dbsnp-rs1799963;manifest:n0d-alleles | 2026-11-09 | strand: non-palindromic G/A; report-safety: association wording without carrier; not ancestry-informative; O-3: RCV005419865 (Thrombophilia due to thrombin defect) names the curated label through the alias "thrombophilia due to thrombin defect"; the substring alias "prothrombin deficiency" that produced the wrong RCV000205022 (Congenital prothrombin deficiency, a different bleeding disorder) was removed per D-54-2; D-54-3: the attributing record RCV005419865 is Pathogenic with multiple submitters (2 stars); O-1: N0d reference G with alternate A, effect allele A | array presence not verified; dominant reduced-penetrance association, never a diagnosis | included | - |
| rs1050828 | G6PD | X | G6PD deficiency | carrier_status | carrier | - | not applicable | - | unknown-provisional | - | - | - | strand: n/a; report-safety: n/a; ancestry-informative: n/a; the dbSNP placement is chromosome X and the release panel is autosomal only (AUTO-1) | array presence not verified; sex-chromosome marker out of scope for this release | excluded | non-autosomal-out-of-scope |
| rs28929474 | SERPINA1 | 14 | Alpha-one antitrypsin PiZ marker | discussion_prompt | prompt | T | a detected copy of the effect allele opens the question of an independent test of this gene result; it says nothing about carrier status or disease | GRCh37/forward | unknown-provisional | - | dbsnp:rs28929474;gnomad:14-94844947-C-T;guideline:serpina1-alpha1-foundation-2016 | 2026-12-07 | strand: non-palindromic C/T (dbSNP NC_000014.8 14:94844947 C>A,G,T), forward-strand effect letter T; prompt kind deeper (DP-2), topic serpina1-independent-test; guideline record serpina1-alpha1-foundation-2016 (supplement 2 guidelines/serpina1-alpha1-foundation-2016.json, doi:10.15326/jcopdf.3.3.2015.0182, excerpt hash cb052100114509018d02641d7e47ec44c487297501fd30d1afe432321ea704bd), recommendation 1g (located by the r223 survey in the excerpt that the hash covers; the pack holds the hash only): a positive result of diagnostic testing in symptomatic individuals should be confirmed by an independent method; population judgment (DP-9, DP-14): the recommendation is worded for symptomatic individuals and the reader's symptoms are unknown, so the report cannot say whether it applies (the fixed scope sentence, DP-11 and Q-12) and the reviewers may reject the row for population (owner decision r223 answer 5); recommendation 1f (an AAT level alone is not recommended for family testing) rules out kind test; RC-3.2: GeneReviews NBK1519 states autosomal codominant, outside the T3 vocabulary, so the prompt route applies and the T2 and T3 rows of the earlier carrier route are removed; gnomAD T 0.0121 low_frequency (14-94844947-C-T, genome); merged into the shipped panel at S4 (amended: r255-MERGE); data/targets.release-fast-track.json stays as the staged provenance record (DP-33, owner ruling D1 of r230, owner decision D-6) | array presence not verified; the guideline population is symptomatic individuals (AL proposal in the report of S3 BUILD #10); the label spells the gene result without a digit or the word deficiency (DP-32); multi-allelic site (dbSNP alternates A, G, T): criteria 1 and 4 are read for the reference/effect pair (D8) | included | - |
| rs12913832 | HERC2 | 15 | Eye color | trait | trait | A | not applicable | GRCh37/forward | unknown-provisional | - | dbsnp:rs12913832;gwas:GCST000685;gwas:GCST000710;gwas:GCST001929;gwas:GCST007457;gwas:GCST007453;gwas:GCST007455;gwas:GCST007456;pmid:20463881;pmid:20585627;pmid:23548203;pmid:30664655 | 2026-12-30 | strand: forward (dbSNP NC_000015.9 15:28365618 A>C,G); evidence effect allele A (rows a15590, a34051); report-safety: association wording; v0.7.0 S2 orientation: A is verified (T is not listed), G is not (C is listed); replication: the A rows with a direction name no cohort in a structured field (cohort: not judged) and a15595 gives an odds ratio whose modeled event no captured structured field identifies (direction missing), so no counted group: evidence-not-in-pack; non-GWAS route: not judged, publication text not read; ancestry-informative: eye color is a pigmentation trait strongly correlated with ancestry; the screen record is kept (owner decision O1 of the v0.7.0 run lifts the default exclusion) | array presence not verified; ancestry-informative trait; no counted study group | excluded | evidence-not-in-pack |
| rs1805007 | MC1R | 16 | Red hair | trait | trait | - | not applicable | - | unknown-provisional | - | dbsnp:rs1805007;gwas:GCST000115;gwas:GCST90255681;pmid:17952075;pmid:36672889 | 2026-12-30 | strand: n/a (dbSNP NC_000016.9 16:89986117 C>A,G,T); report-safety: association wording; replication: no row reports the curated label (Red vs non-red hair color is another name), so no independent confirmation; non-GWAS route: not judged, publication text not read; ancestry-informative: red hair is a pigmentation trait strongly correlated with ancestry; the screen record is kept (owner decision O1 of the v0.7.0 run lifts the default exclusion) (ClinVar RCV names red hair/fair skin) | array presence not verified; ancestry-informative trait; no row with the label | excluded | no-independent-confirmation |
| rs1805008 | MC1R | 16 | Red hair | trait | trait | - | not applicable | - | unknown-provisional | - | dbsnp:rs1805008 | - | strand: n/a (dbSNP NC_000016.9 16:89986144 C>A,T); report-safety: association wording; replication: no captured association row reports the curated label, so no independent confirmation; non-GWAS route: not judged, publication text not read; ancestry-informative: red hair is a pigmentation trait strongly correlated with ancestry; the screen record is kept (owner decision O1 of the v0.7.0 run lifts the default exclusion) (ClinVar RCV names red hair/fair skin) | array presence not verified; ancestry-informative trait; no row with the label | excluded | no-independent-confirmation |
| rs17822931 | ABCC11 | 16 | Earwax type | trait | trait | - | not applicable | - | unknown-provisional | - | dbsnp:rs17822931 | - | strand: n/a; report-safety: association wording; not ancestry-informative (no captured source ties earwax type to ancestry); no GWAS association row in the pack reports the curated label, so there is no replicated evidence | array presence not verified; no replicated GWAS evidence for the curated label | excluded | no-independent-confirmation |
| rs4988235 | MCM6 | 2 | Lactose intolerance | trait | trait | - | not applicable | - | unknown-provisional | - | dbsnp:rs4988235 | - | strand: n/a (dbSNP NC_000002.11 2:136608646 G>A,C,T); report-safety: association wording; replication: no captured association row reports the curated label, so no independent confirmation; non-GWAS route: not judged, publication text not read; ancestry screen (D-3): gnomAD v2.1.1 A frequency 0.001 (eas) to 0.601 (nfe), spread 0.6005, at or above the 0.20 threshold, flagged (genome and exome, groups of at least 500 alleles; pack file capture/gnomad-2-136608646-G-A.json); the screen record is kept (owner decision O1) | array presence not verified; flagged by the ancestry screen (spread 0.6005); no row with the label | excluded | no-independent-confirmation |
| rs671 | ALDH2 | 12 | Alcohol flush reaction | trait | trait | A | not applicable | GRCh37/forward | unknown-provisional | - | dbsnp:rs671;gwas:GCST90444449;pmid:37875790 | 2026-12-30 | strand: forward (dbSNP NC_000012.11 12:112241766 G>A); evidence effect allele A; report-safety: association wording; v0.7.0 S2 orientation: A is verified (T is not listed); replication: one verified row, a227838466, so one group (cohort ckb), single-study; cohort source: the cohort field of study GCST90444449, the study of association 227838466; the capture table calls the sample an unnamed Korean and Chinese meta-analysis, and the Korean replication sample is not covered by the cohort field (not judged); non-GWAS route: not judged, publication text not read; ancestry screen (D-3): gnomAD v2.1.1 A frequency 0.000 (asj) to 0.255 (eas), spread 0.2554, at or above the 0.20 threshold, flagged (genome and exome, groups of at least 500 alleles; main capture pack file capture/gnomad-12-112241766-G-A.json); the screen record is kept (owner decision O1) | array presence not verified; flagged by the ancestry screen (spread 0.2554); one counted study group | excluded | single-study |
| rs1229984 | ADH1B | 4 | Alcohol metabolism | trait | trait | - | not applicable | - | unknown-provisional | - | dbsnp:rs1229984 | - | strand: n/a; report-safety: association wording; not ancestry-informative (no captured source ties alcohol metabolism to ancestry); no GWAS association row in the pack reports the curated label, so there is no replicated evidence | array presence not verified; no replicated GWAS evidence for the curated label | excluded | no-independent-confirmation |
| rs762551 | CYP1A2 | 15 | Caffeine metabolism | trait | trait | - | not applicable | - | unknown-provisional | - | dbsnp:rs762551 | - | strand: n/a; report-safety: association wording; not ancestry-informative (no captured source ties caffeine metabolism to ancestry); the single GWAS association row reports a lipid trait, not caffeine metabolism | array presence not verified; no replicated GWAS evidence for the curated label | excluded | no-independent-confirmation |
| rs72921001 | OR2M7 | 11 | Cilantro taste perception | trait | trait | - | not applicable | - | unknown-provisional | - | dbsnp:rs72921001 | - | strand: n/a; report-safety: association wording; not ancestry-informative (no captured source ties cilantro taste perception to ancestry); the GWAS association page holds no rows for this rsID | array presence not verified; no GWAS evidence in the pack | excluded | no-independent-confirmation |
| rs1426654 | SLC24A5 | 15 | Skin pigmentation | trait | trait | - | not applicable | - | unknown-provisional | - | dbsnp:rs1426654;gwas:GCST005188;gwas:GCST007452;gwas:GCST008519;gwas:GCST008518;gwas:GCST90100219;pmid:29195075;pmid:30664655;pmid:31315583;pmid:34570997 | 2026-12-30 | strand: n/a (dbSNP NC_000015.9 15:48426484 A>C,G,T); report-safety: association wording; v0.7.0 S2: the rows under the label state G and A, both with an increase, and the site lists the complement of each, so neither is verified and the effect is unresolved; no counted group and no effect allele chosen, so no independent confirmation; cohort: not judged; non-GWAS route: not judged, publication text not read; ancestry-informative: skin pigmentation is a pigmentation trait strongly correlated with ancestry; the screen record is kept (owner decision O1 of the v0.7.0 run lifts the default exclusion) | array presence not verified; ancestry-informative trait; effect allele unresolved | excluded | no-independent-confirmation |
| rs16891982 | SLC45A2 | 5 | Skin pigmentation | trait | trait | - | not applicable | - | unknown-provisional | - | dbsnp:rs16891982;gwas:GCST000114;gwas:GCST004219;gwas:GCST007452;gwas:GCST007488;gwas:GCST008519;gwas:GCST90255689;gwas:GCST90255690;gwas:GCST90448682;pmid:17999355;pmid:28300201;pmid:30664655;pmid:30166351;pmid:31315583;pmid:36672889;pmid:37963177 | 2026-12-30 | strand: palindromic C/G (dbSNP NC_000005.9 5:33951693 C>A,G); report-safety: association wording; v0.7.0 S2: the rows under the label that state a letter state C or G, a palindromic pair, so the row stays excluded as palindromic (owner decision D12); no effect allele chosen; cohort: not judged where a study record names none; non-GWAS route: not judged, publication text not read; ancestry-informative: skin pigmentation is a pigmentation trait strongly correlated with ancestry; the screen record is kept (owner decision O1 of the v0.7.0 run lifts the default exclusion) | array presence not verified; ancestry-informative trait; palindromic marker | excluded | palindromic |
| rs1800407 | OCA2 | 15 | Eye color | trait | trait | - | not applicable | - | unknown-provisional | - | dbsnp:rs1800407;gwas:GCST007457;gwas:GCST007453;gwas:GCST007455;gwas:GCST007456;pmid:30664655 | 2026-12-30 | strand: n/a (dbSNP NC_000015.9 15:28230318 C>T); report-safety: association wording; replication: the one row under the label states no allele, so no independent confirmation; cohort: not judged; non-GWAS route: not judged, publication text not read; ancestry-informative: eye color is a pigmentation trait strongly correlated with ancestry; the screen record is kept (owner decision O1 of the v0.7.0 run lifts the default exclusion) | array presence not verified; ancestry-informative trait; no row with the label and a known allele | excluded | no-independent-confirmation |
| rs1042602 | TYR | 11 | Freckling | trait | trait | C | not applicable | GRCh37/forward | unknown-provisional | - | dbsnp:rs1042602;gwas:GCST000119;pmid:17952075 | 2026-12-30 | strand: forward (dbSNP NC_000011.9 11:88911696 C>A); evidence effect allele C; report-safety: association wording; v0.7.0 S2 orientation: C is verified (G is not listed); replication: the one row (a11754) gives odds ratio 1.32 for allele C, and the captured structured fields name the trait but not the modeled event, so its direction is missing and it does not count: no independent confirmation; cohort: not judged; non-GWAS route: not judged, publication text not read; ancestry-informative: freckling is a pigmentation trait strongly correlated with ancestry; the screen record is kept (owner decision O1 of the v0.7.0 run lifts the default exclusion) | array presence not verified; ancestry-informative trait; no counted study group | excluded | no-independent-confirmation |
| rs6152 | AR | X | Male pattern baldness | trait | trait | - | not applicable | - | unknown-provisional | - | - | - | strand: n/a; report-safety: n/a; ancestry-informative: n/a; the dbSNP placement is chromosome X and the release panel is autosomal only (AUTO-1) | array presence not verified; sex-chromosome marker out of scope for this release | excluded | non-autosomal-out-of-scope |
| rs61752717 | MEFV | 16 | Familial Mediterranean fever | risk_association | carrier | C | model unresolved: no one-copy or two-copy meaning recorded | GRCh37/forward | unknown-provisional | - | dbsnp:rs61752717;clinvar:vcv:2538;clinvar:rcv:RCV000002647;medgen:C0031069 | 2026-11-14 | strand: non-palindromic T/C pair (dbSNP alts A, C, G; the A alt is palindromic and is the other-allele item VCV 97487); O-3: RCV000002647 (Familial Mediterranean fever) names the curated label exactly (alias not needed); D-54-3: the attributing record RCV000002647 is Pathogenic/Likely pathogenic with multiple submitters (2 stars); report-safety: no one-copy or two-copy wording can be fixed while the model is unresolved (a carrier wording would contradict the dominant submissions, an association wording needs a model source); ancestry: no captured source ties the marker to ancestry (curator judgment, not rule-checked); D8: criteria 1 and 4 read on the reference/effect pair; D-54-4a style: MedGen C0031069 lists both autosomal recessive and autosomal dominant inheritance, the separate concept C1851347 (autosomal dominant label) lists none, and GeneReviews NBK1227 (trait review citation in the VCV) is captured in supplement 2 (owner-saved page capture/owner-saved/NBK1227.html, sha256 d3b5317d9c367819afc683dbaef5a18026637fdb8cb681ac02946369c7d9e5b6) and addresses both inheritance patterns (biallelic recessive disease, and a distinct dominant pyrin-associated disease for some heterozygotes), so no one source fixes the model; owner decision r223 answer 7 leaves the RC-3.2 and RC-3.3 precedence open for this release, so the model is UNRESOLVED (amended: r240-5) | array presence not verified; multi-allelic site (D8): other alleles at the site are other-allele items and are not counted; the palindromic T>A alt (VCV 97487, uncertain significance) is not the effect allele; inheritance sources conflict (MedGen C0031069 lists autosomal recessive and autosomal dominant), so the model is unresolved | excluded | inheritance-unresolved |
| rs28940579 | MEFV | 16 | Familial Mediterranean fever | risk_association | carrier | G | model unresolved: no one-copy or two-copy meaning recorded | GRCh37/forward | unknown-provisional | - | dbsnp:rs28940579;clinvar:vcv:2540;clinvar:rcv:RCV000002649;medgen:C0031069 | 2026-11-14 | strand: non-palindromic A/G pair (dbSNP alts C, G, T; the T alt is palindromic and is the other-allele item VCV 2637664); O-3: RCV000002649 (Familial Mediterranean fever) names the curated label exactly (alias not needed); D-54-3: the attributing record RCV000002649 is Pathogenic/Likely pathogenic with multiple submitters (2 stars); report-safety: no one-copy or two-copy wording can be fixed while the model is unresolved (a carrier wording would contradict the dominant submissions, an association wording needs a model source); ancestry: no captured source ties the marker to ancestry (curator judgment, not rule-checked); D8: criteria 1 and 4 read on the reference/effect pair; D-54-4a style: MedGen C0031069 lists both autosomal recessive and autosomal dominant inheritance, the separate concept C1851347 (autosomal dominant label) lists none, and GeneReviews NBK1227 (trait review citation in the VCV) is captured in supplement 2 (owner-saved page capture/owner-saved/NBK1227.html, sha256 d3b5317d9c367819afc683dbaef5a18026637fdb8cb681ac02946369c7d9e5b6) and addresses both inheritance patterns (biallelic recessive disease, and a distinct dominant pyrin-associated disease for some heterozygotes), so no one source fixes the model; owner decision r223 answer 7 leaves the RC-3.2 and RC-3.3 precedence open for this release, so the model is UNRESOLVED (amended: r240-5) | array presence not verified; multi-allelic site (D8): other alleles at the site are other-allele items and are not counted; the palindromic A>T alt (VCV 2637664, uncertain significance) is not the effect allele; inheritance sources conflict (MedGen C0031069 lists autosomal recessive and autosomal dominant), so the model is unresolved | excluded | inheritance-unresolved |
| rs28940578 | MEFV | 16 | Familial Mediterranean fever | risk_association | carrier | T | model unresolved: no one-copy or two-copy meaning recorded | GRCh37/forward | unknown-provisional | - | dbsnp:rs28940578;clinvar:vcv:2539;clinvar:rcv:RCV000002648;medgen:C0031069 | 2026-11-14 | strand: non-palindromic C/T pair (dbSNP alt T only); O-3: RCV000002648 (Familial Mediterranean fever) names the curated label exactly (alias not needed); D-54-3: the attributing record RCV000002648 is Pathogenic/Likely pathogenic with multiple submitters (2 stars); report-safety: no one-copy or two-copy wording can be fixed while the model is unresolved (a carrier wording would contradict the dominant submissions, an association wording needs a model source); ancestry: no captured source ties the marker to ancestry (curator judgment, not rule-checked); D8: criteria 1 and 4 read on the reference/effect pair; D-54-4a style: MedGen C0031069 lists both autosomal recessive and autosomal dominant inheritance, the separate concept C1851347 (autosomal dominant label) lists none, and GeneReviews NBK1227 (trait review citation in the VCV) is captured in supplement 2 (owner-saved page capture/owner-saved/NBK1227.html, sha256 d3b5317d9c367819afc683dbaef5a18026637fdb8cb681ac02946369c7d9e5b6) and addresses both inheritance patterns (biallelic recessive disease, and a distinct dominant pyrin-associated disease for some heterozygotes), so no one source fixes the model; owner decision r223 answer 7 leaves the RC-3.2 and RC-3.3 precedence open for this release, so the model is UNRESOLVED (amended: r240-5) | array presence not verified; multi-allelic site (D8): other alleles at the site are other-allele items and are not counted; ClinVar also holds haplotype record VCV 2555 (c.[442G>C;2082G>A], no assertion criteria) that variant_summary does not list, so it is outside the pack inventory; inheritance sources conflict (MedGen C0031069 lists autosomal recessive and autosomal dominant), so the model is unresolved | excluded | inheritance-unresolved |
| rs104895097 | MEFV | 16 | Familial Mediterranean fever | risk_association | carrier | T | model unresolved: no one-copy or two-copy meaning recorded | GRCh37/forward | unknown-provisional | - | dbsnp:rs104895097;clinvar:vcv:2549;clinvar:rcv:RCV000002658;medgen:C0031069 | 2026-11-14 | strand: non-palindromic C/T pair (dbSNP alts A, G, T; the G alt is palindromic and has no ClinVar record in the pack); O-3: RCV000002658 (Familial Mediterranean fever) names the curated label exactly (alias not needed); D-54-3: the attributing record RCV000002658 is Pathogenic/Likely pathogenic with multiple submitters (2 stars); report-safety: no one-copy or two-copy wording can be fixed while the model is unresolved (a carrier wording would contradict the dominant submissions, an association wording needs a model source); ancestry: no captured source ties the marker to ancestry (curator judgment, not rule-checked); D8: criteria 1 and 4 read on the reference/effect pair; D-54-4a style: MedGen C0031069 lists both autosomal recessive and autosomal dominant inheritance, the separate concept C1851347 (autosomal dominant label) lists none, and GeneReviews NBK1227 (trait review citation in the VCV) is captured in supplement 2 (owner-saved page capture/owner-saved/NBK1227.html, sha256 d3b5317d9c367819afc683dbaef5a18026637fdb8cb681ac02946369c7d9e5b6) and addresses both inheritance patterns (biallelic recessive disease, and a distinct dominant pyrin-associated disease for some heterozygotes), so no one source fixes the model; owner decision r223 answer 7 leaves the RC-3.2 and RC-3.3 precedence open for this release, so the model is UNRESOLVED (amended: r240-5) | array presence not verified; multi-allelic site (D8): other alleles at the site are other-allele items and are not counted; inheritance sources conflict (MedGen C0031069 lists autosomal recessive and autosomal dominant), so the model is unresolved | excluded | inheritance-unresolved |
| rs28940580 | MEFV | 16 | Familial Mediterranean fever | risk_association | carrier | T | model unresolved: no one-copy or two-copy meaning recorded | GRCh37/forward | unknown-provisional | - | dbsnp:rs28940580;clinvar:vcv:2550;clinvar:rcv:RCV000002659;medgen:C0031069 | 2026-11-14 | strand: non-palindromic C/T pair (dbSNP alts A, G, T; the G alt is palindromic and is the other-allele item VCV 36507); O-3: RCV000002659 (Familial Mediterranean fever) names the curated label exactly (alias not needed); D-54-3: the attributing record RCV000002659 is Pathogenic with multiple submitters (2 stars); report-safety: no one-copy or two-copy wording can be fixed while the model is unresolved (a carrier wording would contradict the dominant submissions, an association wording needs a model source); ancestry: no captured source ties the marker to ancestry (curator judgment, not rule-checked); D8: criteria 1 and 4 read on the reference/effect pair; D-54-4a style: MedGen C0031069 lists both autosomal recessive and autosomal dominant inheritance, the separate concept C1851347 (autosomal dominant label) lists none, and GeneReviews NBK1227 (trait review citation in the VCV) is captured in supplement 2 (owner-saved page capture/owner-saved/NBK1227.html, sha256 d3b5317d9c367819afc683dbaef5a18026637fdb8cb681ac02946369c7d9e5b6) and addresses both inheritance patterns (biallelic recessive disease, and a distinct dominant pyrin-associated disease for some heterozygotes), so no one source fixes the model; owner decision r223 answer 7 leaves the RC-3.2 and RC-3.3 precedence open for this release, so the model is UNRESOLVED (amended: r240-5) | array presence not verified; multi-allelic site (D8): other alleles at the site are other-allele items and are not counted; the C>G (VCV 36507) and C>A (VCV 234365) alleles are also pathogenic classifications at this site and are not counted; inheritance sources conflict (MedGen C0031069 lists autosomal recessive and autosomal dominant), so the model is unresolved | excluded | inheritance-unresolved |
| rs104895085 | MEFV | 16 | Familial Mediterranean fever | risk_association | carrier | T | model unresolved: no one-copy or two-copy meaning recorded | GRCh37/forward | unknown-provisional | - | dbsnp:rs104895085;clinvar:vcv:2553;clinvar:rcv:RCV000002662;medgen:C0031069 | 2026-11-14 | strand: non-palindromic C/T pair (dbSNP alts A, G, T; the G alt is palindromic and has no ClinVar record in the pack); O-3: RCV000002662 (Familial Mediterranean fever) names the curated label exactly (alias not needed); D-54-3: the attributing record RCV000002662 is Pathogenic/Likely pathogenic with multiple submitters (2 stars); report-safety: no one-copy or two-copy wording can be fixed while the model is unresolved (a carrier wording would contradict the dominant submissions, an association wording needs a model source); ancestry: no captured source ties the marker to ancestry (curator judgment, not rule-checked); D8: criteria 1 and 4 read on the reference/effect pair; D-54-4a style: MedGen C0031069 lists both autosomal recessive and autosomal dominant inheritance, the separate concept C1851347 (autosomal dominant label) lists none, and GeneReviews NBK1227 (trait review citation in the VCV) is captured in supplement 2 (owner-saved page capture/owner-saved/NBK1227.html, sha256 d3b5317d9c367819afc683dbaef5a18026637fdb8cb681ac02946369c7d9e5b6) and addresses both inheritance patterns (biallelic recessive disease, and a distinct dominant pyrin-associated disease for some heterozygotes), so no one source fixes the model; owner decision r223 answer 7 leaves the RC-3.2 and RC-3.3 precedence open for this release, so the model is UNRESOLVED (amended: r240-5) | array presence not verified; multi-allelic site (D8): other alleles at the site are other-allele items and are not counted; inheritance sources conflict (MedGen C0031069 lists autosomal recessive and autosomal dominant), so the model is unresolved | excluded | inheritance-unresolved |
| rs1799807 | BCHE | 3 | Deficiency of butyrylcholinesterase | carrier_status | carrier | C | one copy: carrier; two copies: deficiency of butyrylcholinesterase | GRCh37/forward | unknown-provisional | - | dbsnp:rs1799807;clinvar:vcv:13215;clinvar:rcv:RCV000277104;medgen:C1283400 | 2026-11-14 | strand: non-palindromic T/C pair (dbSNP alts A, C; the A alt is palindromic and has no ClinVar record in the pack); report-safety: carrier wording, no diagnosis; the drug-response label "Postanesthetic apnea" (RCV000014102, no assertion criteria, 0 stars) is not used; not ancestry-informative (no captured source ties the marker to ancestry; curator judgment); O-3: RCV000277104 (Deficiency of butyrylcholinesterase) names the curated label exactly (alias not needed); D-54-3: the attributing record RCV000277104 is Pathogenic/Likely pathogenic with multiple submitters (2 stars), not the 0-star RCV000014102; D8: criteria 1 and 4 read on the reference/effect pair; inheritance: MedGen C1283400 lists autosomal recessive inheritance | array presence not verified; the clinical relevance of this concept is a drug response, which the report does not state; the record classification is shared across several conditions but an RCV names the curated one; the MedGen text defines the recessive model by two pathogenic alleles and does not itself state the one-copy carrier meaning; multi-allelic site (dbSNP alternates A, C): criteria 1 and 4 are read for the reference/effect pair (D8) | included | - |
| rs121908529 | AGXT | 2 | Primary hyperoxaluria, type I | carrier_status | carrier | A | one copy: carrier; two copies: primary hyperoxaluria, type I | GRCh37/forward | unknown-provisional | - | dbsnp:rs121908529;clinvar:vcv:40166;clinvar:rcv:RCV000032681;medgen:C0268164 | 2026-11-14 | strand: non-palindromic G/A pair (dbSNP alts A, C, T; the C alt is palindromic and is the other-allele item VCV 2710435); report-safety: carrier wording, no diagnosis; not ancestry-informative (no captured source ties the marker to ancestry; curator judgment); O-3: RCV000032681 (Primary hyperoxaluria, type I) names the curated label exactly (alias not needed); D-54-3: the attributing record RCV000032681 is Pathogenic/Likely pathogenic with multiple submitters (2 stars); D8: criteria 1 and 4 read on the reference/effect pair; inheritance: MedGen C0268164 lists autosomal recessive inheritance | array presence not verified; multi-allelic site (D8): the G>C allele (VCV 2710435) is also a pathogenic classification and is not counted; the MedGen text defines the recessive model by two pathogenic alleles and does not itself state the one-copy carrier meaning; multi-allelic site (dbSNP alternates A, C, T): criteria 1 and 4 are read for the reference/effect pair (D8) | included | - |
| rs185803104 | HOGA1 | 10 | Primary hyperoxaluria type 3 | carrier_status | carrier | T | one copy: carrier; two copies: primary hyperoxaluria type 3 | GRCh37/forward | unknown-provisional | - | dbsnp:rs185803104;clinvar:vcv:204285;clinvar:rcv:RCV000186492;medgen:C3150878 | 2026-11-14 | strand: non-palindromic G/T pair (dbSNP alt T only); report-safety: carrier wording, no diagnosis; not ancestry-informative (no captured source ties the marker to ancestry; curator judgment); O-3: RCV000186492 (Primary hyperoxaluria type 3) names the curated label exactly (alias not needed); D-54-3: the attributing record RCV000186492 is Pathogenic with multiple submitters (2 stars); D8: criteria 1 and 4 read on the reference/effect pair; inheritance: MedGen C3150878 lists autosomal recessive inheritance | array presence not verified; intronic splice-region change (c.700+5G>T), not a protein change; the MedGen text defines the recessive model by two pathogenic alleles and does not itself state the one-copy carrier meaning | included | - |
| rs180177314 | GRHPR | 9 | Primary hyperoxaluria, type II | carrier_status | carrier | A | one copy: carrier; two copies: primary hyperoxaluria, type II | GRCh37/forward | unknown-provisional | - | dbsnp:rs180177314;clinvar:vcv:204235;clinvar:rcv:RCV000186442;medgen:C0268165 | 2026-11-14 | strand: non-palindromic G/A pair (dbSNP alt A only); report-safety: carrier wording, no diagnosis; not ancestry-informative (no captured source ties the marker to ancestry; curator judgment); O-3: RCV000186442 (Primary hyperoxaluria, type II) names the curated label exactly (alias not needed); D-54-3: the attributing record RCV000186442 is Pathogenic/Likely pathogenic with multiple submitters (2 stars); D8: criteria 1 and 4 read on the reference/effect pair; inheritance: MedGen C0268165 lists autosomal recessive inheritance | array presence not verified; the MedGen text defines the recessive model by two pathogenic alleles and does not itself state the one-copy carrier meaning | included | - |
| rs11591147 | PCSK9 | 1 | LDL cholesterol levels | trait | trait | T | each copy of the T allele is associated with lower LDL cholesterol in studies; no more than association wording | GRCh37/forward | unknown-provisional | - | dbsnp:rs11591147;clinvar:vcv:2878;gwas:GCST000134;gwas:GCST006612;gwas:GCST90239659;gwas:GCST90827842;pmid:18193044;pmid:30275531;pmid:34887591;pmid:39091897 | 2026-11-14 | strand: non-palindromic G/T (dbSNP GRCh37 SPDI alleles G>A,T; reference G, effect T); report-safety: association wording, no diagnosis, no absolute risk, not a recommendation; not ancestry-informative (no captured source ties LDL cholesterol to ancestry; the T-allele frequency in the captured association rows ranges 0.007-0.033 and is not verified by ancestry; judged not ancestry-informative under criterion 8, owner decision P-4); replicated under the Replication rule: 3 independent groups, all direction down for the T allele, rows a14755030,a80057298,a101331236,a216839734; orientation: effect allele letter T or G equals a dbSNP forward allele and no row reports the complement letter A or C (source dbsnp:rs11591147); ClinVar VCV 2878 (Benign/Likely benign, 2 stars) is not used for trait eligibility; label alias-file groups: {"LDL cholesterol levels": ["low density lipoprotein cholesterol levels", "ldl cholesterol"]} | array presence not verified; study sample ancestry and size not captured (T4 cells hold -); cohort independence derived from PubMed abstract text only; multi-allelic site (dbSNP alternates A, T): criteria 1 and 4 are read for the reference/effect pair (D8) | included | - |
| rs10455872 | LPA | 6 | Lipoprotein(a) levels | discussion_prompt | prompt | G | a detected copy of the effect allele opens the question of a one-time blood test; it says nothing about the reader's own level | GRCh37/forward | unknown-provisional | - | dbsnp:rs10455872;gnomad:6-161010118-A-G;guideline:lpa-acc-aha-2026 | 2026-12-07 | strand: non-palindromic A/G (dbSNP NC_000006.11 6:161010118 A>G), forward-strand effect letter G; prompt kind test (DP-2), topic lpa-blood-test, the one-time blood test only; guideline record lpa-acc-aha-2026 (supplement 2 guidelines/lpa-acc-aha-2026.json, doi:10.1016/j.jacc.2025.11.016, class of recommendation COR 1, which the r223 survey located in the excerpt that the hash f3c3142eeb9a9ac7c86276402dfda5ec58c767d39aa7444fd512f92644fc004d covers (the pack holds the hash and the length only, not the text), measurement at least once, adults); the same page advises against genetic testing for Lp(a), a sentence outside the hashed excerpt that the owner's saved page holds, so the prompt asks about the blood test and never names a genetic test; DP-4 one marker one route: owner decision r223 answer 6 picks the prompt route, the trait route of v0.4.0 (single-study) is closed and its T4 rows stay as unused evidence; D-3: gnomAD v2.1.1 G frequency 0.001 (eas) to 0.070 (nfe), spread 0.070, below the 0.20 threshold, not flagged (6-161010118-A-G, genome, overall 0.0444 low_frequency); merged into the shipped panel at S4 (amended: r255-MERGE); data/targets.release-fast-track.json stays as the staged provenance record (DP-33, owner ruling D1 of r230, owner decision D-6) | array presence not verified; the report cannot say whether the test applies to the reader (the guideline recommends it for adults, scope sentence of DP-11 and Q-12); no genetic test is named | included | - |
| rs3798220 | LPA | 6 | Lipoprotein(a) levels | trait | trait | C | not applicable | GRCh37/forward | unknown-provisional | - | dbsnp:rs3798220;gwas:GCST90019513;pmid:33462484 | 2026-11-23 | strand: non-palindromic T/C (dbSNP NC_000006.11 6:160961137 T>C; gene LPA minus, gene-strand A>G); evidence effect allele C, higher Lp(a) (a87278698); report-safety: association wording; D-3: gnomAD v2.1.1 C frequency 0.002 (asj) to 0.277 (amr), spread 0.275, at or above the 0.20 threshold, flagged; replication: one counted group (a87278698, UK Biobank, exact p string 2e-456), so single-study; the other seven association records for this rsID are other phenotypes; the replication code is given first and the screen flag is recorded here (owner decision T-3); owner decision r223 answer 6: excluded; reason code moved from no-independent-confirmation to single-study by S3 BUILD #10 (the T4 row counts since the RC-4 exact p strings) | array presence not verified; one counted study group (UK Biobank); flagged by the ancestry screen | excluded | single-study |
| rs6544713 | ABCG8 | 2 | LDL cholesterol levels | trait | trait | T | not applicable | GRCh37/forward | unknown-provisional | - | dbsnp:rs6544713;gwas:GCST008676;gwas:GCST000287;gwas:GCST008037;gwas:GCST008045;pmid:30926973;pmid:19060906;pmid:31217584 | 2026-11-23 | strand: the effect allele T is the reference allele and the other observed allele is C (dbSNP NC_000002.11 2:44073881 T>A,C; non-palindromic T/C, the palindromic alt A is absent in gnomAD); evidence effect allele T, higher LDL (a47738071, a12280); report-safety: LDL finding only, association wording, no gallstone wording; D-3: gnomAD v2.1.1 T frequency 0.004 (eas) to 0.319 (nfe), spread 0.314, at or above the 0.20 threshold, flagged; replication: no counted group, both T rows name no cohort in the captured abstracts (cohort-unknown) and the PAGE rows report allele ?; the replication code is given first and the screen flag is recorded here (owner decision T-3) | array presence not verified; flagged by the ancestry screen; cohorts of the two usable rows not named in captured text; shares the label with rs11591147 (D-5) | excluded | evidence-not-in-pack |
| rs2282679 | GC | 4 | 25-hydroxyvitamin D levels | trait | trait | T | not applicable | GRCh37/forward | unknown-provisional | - | dbsnp:rs2282679;gwas:GCST005782;gwas:GCST005366;gwas:GCST000664;gwas:GCST90020244;gwas:GCST90837321;gwas:GCST001560;gwas:GCST000697;pmid:29325163;pmid:29343764;pmid:20418485;pmid:34308111;pmid:42509370;pmid:22673963;pmid:20541252 | 2026-11-23 | strand: pair T/G non-palindromic (dbSNP NC_000004.11 4:72608383 T>A,C,G; alts A, C absent in gnomAD; gene GC minus); evidence effect allele T, higher 25(OH)D (a30522242, a30522310); report-safety: circulating 25(OH)D only, not intake, supplement response or insufficiency; D-3: gnomAD v2.1.1 T frequency 0.712 (nfe) to 0.914 (afr), spread 0.202 over afr, amr, eas, fin and nfe, at or above the 0.20 threshold, flagged (borderline, genome only); replication: single-study, the only counted group is TRANSCEN-D (29325163), whose text declares the SUNLIGHT European sample as a component (overlaps 29343764); a30522325 has no direction in the pack (direction-missing); rows with allele C (a15179, complement of G), G (insufficiency, pregnancy) or ? do not count; the replication code is given first and the screen flag is recorded here (owner decision T-3) | array presence not verified; flagged by the ancestry screen; one counted group; shares the label with rs10741657 (D-5) | excluded | single-study |
| rs10741657 | CYP2R1 | 11 | 25-hydroxyvitamin D levels | trait | trait | A | each copy of the A allele is associated with higher 25-hydroxyvitamin D levels in studies; no more than association wording | GRCh37/forward | unknown-provisional | - | dbsnp:rs10741657;gwas:GCST005367;gwas:GCST005366;gwas:GCST005782;gwas:GCST012014;gwas:GCST000697;pmid:29343764;pmid:29325163;pmid:33382404;pmid:20541252 | 2026-11-23 | included by owner decision T-1; promoted to `included` in S2 together with the targets entry and panel rebuild; strand: A/G non-palindromic (raw dbSNP record NC_000011.9 11:14914878 A>C,G; gene CYP2R1 minus, gene-strand T>G, T>C; the pack's placements.tsv row for this rsID names an alternate scaffold and is not used); report-safety: circulating 25-hydroxyvitamin D only, association wording, no intake, supplement or deficiency wording; D-3: gnomAD v2.1.1 genome answer for 11-14914878-A-G in the v0.3.0 supplement (the A>C allele is not found and counts as zero), A frequency 0.265 (afr) to 0.427 (fin), spread 0.162 over afr, amr, eas, fin and nfe, below the 0.20 threshold, not flagged (asj has 288 alleles, below the 500-allele floor; sas not covered); replication: replicated under the Replication rule, 2 independent groups, a27362261 (sunlight, p 2e-46) and a64666345 (finnish-health-2011, p 3e-11), both up for the A allele; a30522333 (transcend, declared overlap with SUNLIGHT) has no direction in the pack (direction-missing); a27438761 (intake interaction) and a15417 (insufficiency) are different traits; label alias-file groups: {"25-hydroxyvitamin D levels": ["serum 25-hydroxyvitamin d levels", "vitamin d levels"]} | array presence not verified; the counted evidence covers European-ancestry samples (SUNLIGHT) and a Finnish sample (Finnish Health 2011), so results may not transfer to other populations; possible overlap of the Finnish Health 2011 cohort with SUNLIGHT (whose study records list Finland) is neither shown nor ruled out by captured text and is accepted by owner decision T-1 (D-4a); if the two overlap, the evidence is a single study; multi-allelic site (dbSNP alternates C, G): criteria 1 and 4 are read for the reference/effect pair (D8) | included | - |
| rs601338 | FUT2 | 19 | Total vitamin B12 levels | trait | trait | - | not applicable | GRCh37/forward | unknown-provisional | - | dbsnp:rs601338;gwas:GCST90475776;pmid:39024449 | 2026-11-23 | strand: non-palindromic G/A (dbSNP NC_000019.9 19:49206674 G>A; gene FUT2 plus); no evidence effect allele for the label; report-safety: association wording; D-3: gnomAD v2.1.1 A frequency 0.002 (eas) to 0.497 (afr), spread 0.495, at or above the 0.20 threshold, flagged; replication: no row for total B12 levels or any B12 fraction exists among the 205 rows for this rsID; the only B12 row is a PheCode B12 deficiency anemia (a228361273), a disease phenotype, dropped trait-mismatch; the replication code is given first and the screen flag is recorded here (owner decision T-3) | array presence not verified; no evidence in the pack for the label; flagged by the ancestry screen | excluded | no-independent-confirmation |
| rs6795970 | SCN10A | 3 | ECG PR interval | trait | trait | A | not applicable | GRCh37/forward | unknown-provisional | - | dbsnp:rs6795970;gwas:GCST008042;gwas:GCST000561;gwas:GCST000564;pmid:31217584;pmid:20062063;pmid:20062061 | 2026-11-23 | strand: A/G non-palindromic (dbSNP NC_000003.11 3:38766675 A>G,T; alt T palindromic with ref A, absent in gnomAD; gene SCN10A minus, gene-strand T>C); evidence effect allele A, longer PR interval (a14399, a14396); report-safety: PR interval only, no arrhythmia wording; D-3: gnomAD v2.1.1 A frequency 0.089 (afr) to 0.455 (fin), spread 0.366, at or above the 0.20 threshold, flagged; replication: no counted group, the only row with the reported trait PR interval (a47265313, PAGE) reports allele ? and does not match the label text; the A rows are reported as Electrocardiographic traits, a string the same study also uses for QRS duration, so it is not aliased (owner decision T-5) and both rows name no cohort; the replication code is given first and the screen flag is recorded here (owner decision T-3) | array presence not verified; flagged by the ancestry screen; no row with the label and a known allele | excluded | no-independent-confirmation |
| rs174537 | MYRF | 11 | Arachidonic acid levels | trait | trait | T | not applicable | GRCh37/forward | unknown-provisional | - | dbsnp:rs174537;gwas:GCST90060580;gwas:GCST90277304;pmid:34503513;pmid:37907536 | 2026-11-23 | strand: G/T non-palindromic (dbSNP NC_000011.9 11:61552680 G>C,T; alt C palindromic with ref G, absent in gnomAD); gene cell: dbSNP annotates MYRF and the GWAS rows map MYRF and TMEM258; no captured record names FADS1 or FADS2, so the roadmap's gene pair is not used (owner decision T-6); evidence effect allele T, lower 20:4-containing lipid species (all rows down); report-safety: association wording; D-3: gnomAD v2.1.1 T frequency 0.081 (afr) to 0.604 (amr), spread 0.523, at or above the 0.20 threshold, flagged; replication: no row names arachidonic acid; the rows are phospholipid, glyceride and cholesteryl-ester species with a 20:4 chain, plus one free fatty acid (20:4) row (allele C, South Asian cohort); the replication code is given first and the screen flag is recorded here (owner decision T-3) | array presence not verified; the roadmap names this locus FADS1/FADS2 but captured annotations name MYRF; strongly ancestry-differentiated | excluded | no-independent-confirmation |
| rs1801133 | MTHFR | 1 | Plasma homocysteine levels | trait | trait | A | not applicable | GRCh37/forward | unknown-provisional | - | dbsnp:rs1801133;gwas:GCST90429184;gwas:GCST90319530;gwas:GCST002087;gwas:GCST000367;gwas:GCST90090974;gwas:GCST009171;gwas:GCST007578;pmid:38626723;pmid:37479695;pmid:23824729;pmid:20031578;pmid:34707639;pmid:23696881;pmid:30339177 | 2026-11-23 | strand: G/A non-palindromic (dbSNP NC_000001.10 1:11856378 G>A,C,T; alt C palindromic with ref G, absent in gnomAD; gene MTHFR minus; the 677T name is the gene-strand letter for forward A); evidence effect allele A; report-safety: association wording, no folate or supplement wording; v0.7.0 S2 orientation: the site lists T, the complement of A, so no A row is verified from its own letter (gnomAD answers Variant not found for G-T and G-C, which is not a measured zero) and no captured structured field verifies a row; replication: no counted group, so evidence-not-in-pack; the earlier record, before the per-row rule: replication: replicated by three groups (korea4k, stromics, wghs), all up; non-GWAS route: not judged, publication text not read; D-3: gnomAD v2.1.1 A frequency 0.109 (afr) to 0.502 (amr), spread 0.393, at or above the 0.20 threshold, flagged; the screen record is kept (owner decision O1) | array presence not verified; no row verified per row; the measured form (total) of the rows is not stated in captured structured fields; flagged by the ancestry screen | excluded | evidence-not-in-pack |
| rs11887534 | ABCG8 | 2 | LDL cholesterol levels | trait | trait | - | not applicable | GRCh37/forward;strand-ambiguous | unknown-provisional | - | dbsnp:rs11887534 | 2026-11-23 | strand: G/C palindromic reference/effect pair (dbSNP NC_000002.11 2:44066247 G>A,C; alt C is the common alt), excluded per the palindromic rule (D-54-1); identity-only record (D-1), no GWAS rows were captured; report-safety: n/a; D-3: gnomAD v2.1.1 C frequency 0.013 (eas) to 0.098 (amr), spread 0.085, below the 0.20 threshold, not flagged | array presence not verified; palindromic site (reference/effect G/C), excluded by default | excluded | palindromic |
| rs10757278 | CDKN2B-AS1 | 9 | Coronary artery disease | disease_association | disease | - | not applicable | GRCh37/forward | unknown-provisional | - | dbsnp:rs10757278;gwas:GCST000030;gwas:GCST90132303;gwas:GCST90475925;gwas:GCST90480206;pmid:17478679;pmid:35915156;pmid:39024449;gnomad:9-22124477-A-G | 2026-11-25 | replication: no-counted-evidence (no counted group); gene: CDKN2B-AS1 from the request list, because dbSNP carries no gene for this rsID and the Catalog maps CDKN2B-AS1; strand: A/G non-palindromic (dbSNP NC_000009.11 9:22124477 A>C,G,T, forward strand, GRCh38 22124478 equals the Catalog locus), the T alt is palindromic with ref A and is absent in gnomAD; report-safety: association wording; ancestry: no counted row; the only row with the exact label (a119069972, GCST90132303) reports allele ? with p 6e-6 and a beta, and its study record is not in the pack; the myocardial infarction row (a6123, GCST000030) is a different phenotype and is not aliased; the rows that carry the label's evidence are reported under the linked rsIDs rs1333049 and rs4977574 and are never borrowed (C-12); the GCST and PMID of each dropped row are cited from its Catalog association row; frequency cross-check C-11: not applicable (no counted row); af-spread:0.303 over afr,amr,eas,fin,nfe; screened allele: G, taken from the uncounted myocardial infarction row (a6123, GCST000030), is the gnomAD alt of the typed gnomAD id and is not an effect-allele frequency under C-26; owner-decision:S2-T1; owner-decision:S2-Q6; owner-decision:S2-Q8; owner-decision:S2-Q9 | array presence not verified; flagged by the frequency screen (spread at or above 0.20), so inclusion would need an owner decision id; no counted evidence | excluded | no-independent-confirmation |
| rs2200733 | PITX2 | 4 | Atrial fibrillation | disease_association | disease | - | not applicable | GRCh37/forward | unknown-provisional | - | dbsnp:rs2200733;gwas:GCST000051;gwas:GCST000239;gwas:GCST000446;gwas:GCST003257;gwas:GCST90018766;gwas:GCST90137437;pmid:17603472;pmid:18991354;pmid:19597491;pmid:26708676;pmid:34594039;pmid:34727735;gnomad:4-111710169-C-T | 2026-11-25 | replication: no-counted-evidence (no counted group); gene: PITX2 from the request list, because dbSNP carries no gene for this rsID, the Catalog maps LINC01438 and the 2007 abstract places the variant adjacent to PITX2; strand: C/T non-palindromic (dbSNP NC_000004.11 4:111710169 C>G,T, forward strand, GRCh38 110789013 equals the Catalog locus), the G alt is palindromic with ref C and is absent in gnomAD; report-safety: association wording, no stroke or anticoagulation wording; ancestry: no counted row; the only row with the exact label (a13600, GCST000446) reports allele ? and an odds ratio without an interval; the T-allele row a6065 (GCST000051) reports the composite 'Atrial fibrillation/atrial flutter', which is not the label and is not aliased; the second 4q25 signal rs10033464 is a context rsID whose only row is that composite and is never borrowed (C-12); the GCST and PMID of each dropped row are cited from its Catalog association row; af-spread:0.378 over afr,amr,eas,fin,nfe; screened allele: T, taken from the uncounted atrial fibrillation/atrial flutter row (a6065, GCST000051), is the gnomAD alt of the typed gnomAD id and is not an effect-allele frequency under C-26; owner-decision:S2-T2; owner-decision:S2-Q6; owner-decision:S2-Q8; owner-decision:S2-Q9 | array presence not verified; flagged by the frequency screen (spread at or above 0.20), so inclusion would need an owner decision id; no counted evidence | excluded | no-independent-confirmation |
| rs11209026 | IL23R | 1 | Crohn's disease | disease_association | disease | G | not applicable | GRCh37/forward | unknown-provisional | - | dbsnp:rs11209026;gwas:GCST000014;gwas:GCST000071;gwas:GCST000225;gwas:GCST000311;gwas:GCST000527;gwas:GCST000563;gwas:GCST000833;gwas:GCST000879;gwas:GCST000964;gwas:GCST001149;gwas:GCST001396;gwas:GCST001438;gwas:GCST001652;gwas:GCST001725;gwas:GCST002740;gwas:GCST003958;gwas:GCST005529;gwas:GCST90101197;gwas:GCST90302862;gwas:GCST90468121;gwas:GCST90825977;gwas:GCST90825978;gwas:GCST90994001;pmid:17447842;pmid:17804789;pmid:18758464;pmid:19122664;pmid:19915572;pmid:20062062;pmid:20953190;pmid:21102463;pmid:21297633;pmid:21743469;pmid:22293688;pmid:22412388;pmid:22936669;pmid:23128233;pmid:23749187;pmid:25574825;pmid:28008999;pmid:28240269;pmid:37377963;pmid:39789286;pmid:41661118;pmid:42305533;gnomad:1-67705958-G-A | 2026-11-25 | replication: single-study (one cluster: a23836 meta-cd-gwas-2010, a11989582 study-ashkenazi-cd-2012 and a24661 study-spain-cd-2013 are one evidence group, because the meta-analysis components are not listed in the captured text and disjointness cannot be shown, C-15 item 3); overlap: declared on a23836, a11989582 and a24661 in both directions, recorded as an owner decision and not as pack text; a24661 reports an odds ratio of 2.84 without an interval, which is not a usable per-copy ratio, so it is dropped direction-missing; a11989582 samples are Ashkenazi Jewish (study record GCST001438, initial and replication sample text), mapped to other; stage: the Catalog row does not state its analysis stage, so the counted rows are recorded as discovery by curator judgment; strand: G/A non-palindromic (dbSNP NC_000001.10 1:67705958 G>A,T, forward strand, GRCh38 67240275 equals the Catalog locus), the T alt is not a row's allele and is absent in gnomAD; effect allele G is the dbSNP reference allele and the majority allele (about 0.94 in nfe), excluded by owner decision, and the rows that report A are not countable: a216760354 and a216759872 are qualifier phenotypes and a188116226 is a beta row on 'Crohns disease', spelled without the apostrophe and not aliased; report-safety: association wording; frequency cross-check C-11: risk frequencies 0.932 (a23836) and 0.921 (a11989582) are consistent with gnomAD G in nfe 0.941 and asj 0.931; or:a23836=2.66 (2.36-3.0); or:a11989582=2.2 (2.1-2.35); af-spread:0.068 over afr,amr,asj,eas,fin,nfe,sas; owner-decision:S2-T3; owner-decision:S2-Q1; owner-decision:S2-Q2; owner-decision:S2-Q3; owner-decision:S2-Q4; owner-decision:S2-Q5; owner-decision:S2-Q8; owner-decision:S2-Q9 | array presence not verified; majority effect allele, so a two-copy call is expected for most people; one evidence group; not flagged by the frequency screen | excluded | single-study |
| rs4245791 | ABCG8 | 2 | Gallstone disease | disease_association | disease | T | not applicable | GRCh37/forward | unknown-provisional | - | dbsnp:rs4245791;gwas:GCST000694;gwas:GCST002042;gwas:GCST003725;gwas:GCST006612;gwas:GCST006614;gwas:GCST008037;gwas:GCST008045;gwas:GCST008593;gwas:GCST009365;gwas:GCST90092842;gwas:GCST90092857;gwas:GCST90092867;gwas:GCST90092905;gwas:GCST90092915;gwas:GCST90092957;gwas:GCST90093029;gwas:GCST90093031;gwas:GCST90104003;gwas:GCST90104007;gwas:GCST90132314;gwas:GCST90177132;gwas:GCST90179147;gwas:GCST90239655;gwas:GCST90239656;gwas:GCST90239659;gwas:GCST90239661;gwas:GCST90239667;gwas:GCST90239671;gwas:GCST90239673;gwas:GCST90239674;gwas:GCST90239677;gwas:GCST90244653;gwas:GCST90244655;gwas:GCST90269698;gwas:GCST90269702;gwas:GCST90269703;gwas:GCST90269704;gwas:GCST90269710;gwas:GCST90269715;gwas:GCST90269720;gwas:GCST90269722;gwas:GCST90277248;gwas:GCST90292529;gwas:GCST90296292;gwas:GCST90299945;gwas:GCST90301957;gwas:GCST90301958;gwas:GCST90301978;gwas:GCST90301991;gwas:GCST90302007;gwas:GCST90302008;gwas:GCST90302009;gwas:GCST90302013;gwas:GCST90302014;gwas:GCST90302016;gwas:GCST90302018;gwas:GCST90302032;gwas:GCST90302034;gwas:GCST90302040;gwas:GCST90302043;gwas:GCST90302044;gwas:GCST90302045;gwas:GCST90302047;gwas:GCST90302049;gwas:GCST90302052;gwas:GCST90302080;gwas:GCST90302082;gwas:GCST90302087;gwas:GCST90302088;gwas:GCST90302091;gwas:GCST90302092;gwas:GCST90302093;gwas:GCST90302094;gwas:GCST90302095;gwas:GCST90302097;gwas:GCST90302100;gwas:GCST90309350;gwas:GCST90432175;gwas:GCST90454489;gwas:GCST90475411;gwas:GCST90475415;gwas:GCST90475714;gwas:GCST90475717;gwas:GCST90476419;gwas:GCST90476423;gwas:GCST90479547;gwas:GCST90479660;gwas:GCST90479661;gwas:GCST90479662;gwas:GCST90479927;gwas:GCST90480133;gwas:GCST90480714;gwas:GCST90480715;gwas:GCST90480716;gwas:GCST90501143;gwas:GCST90501147;gwas:GCST90501151;gwas:GCST90501319;gwas:GCST90501321;gwas:GCST90501329;gwas:GCST90528077;gwas:GCST90528078;gwas:GCST90570653;gwas:GCST90570687;gwas:GCST90570705;gwas:GCST90827792;gwas:GCST90827823;gwas:GCST90827843;gwas:GCST90827857;gwas:GCST90827888;gwas:GCST90827938;gwas:GCST90828038;gwas:GCST90828040;gwas:GCST90828044;pmid:20529992;pmid:23726366;pmid:27094239;pmid:30275531;pmid:31217584;pmid:31393916;pmid:31719535;pmid:34887591;pmid:34906840;pmid:35213538;pmid:35995766;pmid:36220816;pmid:36376304;pmid:36474045;pmid:36764567;pmid:37253714;pmid:37524825;pmid:37669986;pmid:37907536;pmid:38072966;pmid:38448586;pmid:38965376;pmid:39024449;pmid:39091897;pmid:40210677;pmid:40307439;pmid:40537477;pmid:41044249;gnomad:2-44074431-C-T | 2026-11-25 | replication: single-study (one counted group, a17524500, meta-gallstone-gwas-2016); strand: C/T non-palindromic (dbSNP NC_000002.11 2:44074431 C>A,G,T, forward strand, GRCh38 43847292 equals the Catalog locus), the G alt is palindromic with ref C and is absent in gnomAD; report-safety: association wording; ancestry: one counted row with a European discovery sample in the study record GCST003725, and the Catalog row does not state its analysis stage, so the stage is recorded as discovery by curator judgment; the 113 other own-rsID rows are lipid, biomarker, cardiovascular or other phenotypes and not the label; the rs11887534 gallstone rows are never borrowed (C-12) and its record is unchanged; frequency cross-check C-11: risk frequency 0.69 is consistent with gnomAD T in nfe 0.681; or:a17524500=1.28 (1.25-1.32); af-spread:0.315 over afr,amr,eas,fin,nfe; owner-decision:S2-T4; owner-decision:S2-Q5; owner-decision:S2-Q7; owner-decision:S2-Q9 | array presence not verified; one counted group; flagged by the frequency screen (spread at or above 0.20), so inclusion would need an owner decision id | excluded | single-study |
| rs4244285 | CYP2C19 | 10 | CYP2C19 pharmacogenomics | pgx_gene | pgx | A | defining marker of *2 (No function); reported only inside the CYP2C19 gene result | GRCh37/forward | unknown-provisional | - | dbsnp:rs4244285;gnomad:10-96541616-G-A | 2026-12-07 | strand: non-palindromic G/A, orientation same (the CPIC GRCh38 location and the dbSNP GRCh38 reference letter agree); gene class haplotype (PGX-2); allele *2 from guideline:cpic-cyp2c19-alleles; CPIC pairs in T6; merged into the shipped panel at S4 (amended: r255-MERGE); data/targets.release-pgx.json stays as the staged provenance record (owner ruling D1, owner decision D-6) | array presence not verified; reported in a gene result only from S4; multi-allelic site (dbSNP alternates A, C, T): criteria 1 and 4 are read for the reference/effect pair (D8) | included | - |
| rs4986893 | CYP2C19 | 10 | CYP2C19 pharmacogenomics | pgx_gene | pgx | A | defining marker of *3 (No function); reported only inside the CYP2C19 gene result | GRCh37/forward | unknown-provisional | - | dbsnp:rs4986893;gnomad:10-96540410-G-A | 2026-12-07 | strand: non-palindromic G/A, orientation same (the CPIC GRCh38 location and the dbSNP GRCh38 reference letter agree); gene class haplotype (PGX-2); allele *3 from guideline:cpic-cyp2c19-alleles; CPIC pairs in T6; merged into the shipped panel at S4 (amended: r255-MERGE); data/targets.release-pgx.json stays as the staged provenance record (owner ruling D1, owner decision D-6) | array presence not verified; reported in a gene result only from S4; multi-allelic site (dbSNP alternates A, T): criteria 1 and 4 are read for the reference/effect pair (D8) | included | - |
| rs12248560 | CYP2C19 | 10 | CYP2C19 pharmacogenomics | pgx_gene | pgx | T | defining marker of *17 (Increased function); reported only inside the CYP2C19 gene result | GRCh37/forward | unknown-provisional | - | dbsnp:rs12248560;gnomad:10-96521657-C-T | 2026-12-07 | strand: non-palindromic C/T, orientation same (the CPIC GRCh38 location and the dbSNP GRCh38 reference letter agree); gene class haplotype (PGX-2); allele *17 from guideline:cpic-cyp2c19-alleles; CPIC pairs in T6; merged into the shipped panel at S4 (amended: r255-MERGE); data/targets.release-pgx.json stays as the staged provenance record (owner ruling D1, owner decision D-6) | array presence not verified; reported in a gene result only from S4; multi-allelic site (dbSNP alternates A, T): criteria 1 and 4 are read for the reference/effect pair (D8) | included | - |
| rs1799853 | CYP2C9 | 10 | CYP2C9 pharmacogenomics | pgx_gene | pgx | T | defining marker of *2 (Decreased function); reported only inside the CYP2C9 gene result | GRCh37/forward | unknown-provisional | - | dbsnp:rs1799853;gnomad:10-96702047-C-T | 2026-12-07 | strand: non-palindromic C/T, orientation same (the CPIC GRCh38 location and the dbSNP GRCh38 reference letter agree); gene class haplotype (PGX-2); allele *2 from guideline:cpic-cyp2c9-alleles; CPIC pairs in T6; merged into the shipped panel at S4 (amended: r255-MERGE); data/targets.release-pgx.json stays as the staged provenance record (owner ruling D1, owner decision D-6) | array presence not verified; reported in a gene result only from S4; multi-allelic site (dbSNP alternates A, T): criteria 1 and 4 are read for the reference/effect pair (D8) | included | - |
| rs1057910 | CYP2C9 | 10 | CYP2C9 pharmacogenomics | pgx_gene | pgx | C | defining marker of *3 (No function); reported only inside the CYP2C9 gene result | GRCh37/forward | unknown-provisional | - | dbsnp:rs1057910;gnomad:10-96741053-A-C | 2026-12-07 | strand: non-palindromic A/C, orientation same (the CPIC GRCh38 location and the dbSNP GRCh38 reference letter agree); gene class haplotype (PGX-2); allele *3 from guideline:cpic-cyp2c9-alleles; CPIC pairs in T6; merged into the shipped panel at S4 (amended: r255-MERGE); data/targets.release-pgx.json stays as the staged provenance record (owner ruling D1, owner decision D-6) | array presence not verified; reported in a gene result only from S4; multi-allelic site (dbSNP alternates C, G): criteria 1 and 4 are read for the reference/effect pair (D8) | included | - |
| rs1800462 | TPMT | 6 | TPMT pharmacogenomics | pgx_gene | pgx | G | defining marker of *2 (No function); never read, so TPMT *2 is not callable | GRCh37/forward;strand-ambiguous | unknown-provisional | - | dbsnp:rs1800462;gnomad:6-18143955-C-G;clinvar:vcv:12721;doc:vendor-raw-data-strand | 2026-12-07 | strand: palindromic C/G, not resolved: the evidence side agrees (dbSNP and ClinVar alleles C>G), but the vendor record (T9) does not establish that every probe is on the forward strand of the stated build, so RC-1 (B) is not met and the marker stays unresolved until a public source states it (owner ruling D1 on review r237, r239); the reason code is `unresolved-strand`, which PGX-7 names for this case and which the strand gate accepts only for a pgx row of an included gene whose staged table lists the marker as unresolved (amended: r240-6); orientation same (the CPIC GRCh38 location and the dbSNP GRCh38 reference letter agree); gene class haplotype (PGX-2); allele *2 from guideline:cpic-tpmt-alleles stays a TPMT defining marker in T7 that the report never reads (PGX-7: the table lists it in `unresolved_markers`, it has no entry, and every TPMT result is partial); CPIC pairs in T6 | array presence not verified; the marker is not read, so a TPMT result never names *2 or a phenotype term | excluded | unresolved-strand |
| rs1800460 | TPMT | 6 | TPMT pharmacogenomics | pgx_gene | pgx | T | defining marker of *3A and *3B (No function); reported only inside the TPMT gene result | GRCh37/forward | unknown-provisional | - | dbsnp:rs1800460;gnomad:6-18139228-C-T | 2026-12-07 | strand: non-palindromic C/T, orientation same (the CPIC GRCh38 location and the dbSNP GRCh38 reference letter agree); gene class haplotype (PGX-2); allele *3A and *3B from guideline:cpic-tpmt-alleles; CPIC pairs in T6; merged into the shipped panel at S4 (amended: r255-MERGE); data/targets.release-pgx.json stays as the staged provenance record (owner ruling D1, owner decision D-6) | array presence not verified; reported in a gene result only from S4; multi-allelic site (dbSNP alternates A, G, T): criteria 1 and 4 are read for the reference/effect pair (D8) | included | - |
| rs1142345 | TPMT | 6 | TPMT pharmacogenomics | pgx_gene | pgx | C | defining marker of *3A and *3C (No function); reported only inside the TPMT gene result | GRCh37/forward | unknown-provisional | - | dbsnp:rs1142345;gnomad:6-18130918-T-C | 2026-12-07 | strand: non-palindromic T/C, orientation same (the CPIC GRCh38 location and the dbSNP GRCh38 reference letter agree); gene class haplotype (PGX-2); allele *3A and *3C from guideline:cpic-tpmt-alleles; CPIC pairs in T6; merged into the shipped panel at S4 (amended: r255-MERGE); data/targets.release-pgx.json stays as the staged provenance record (owner ruling D1, owner decision D-6) | array presence not verified; reported in a gene result only from S4; multi-allelic site (dbSNP alternates A, C, G): criteria 1 and 4 are read for the reference/effect pair (D8) | included | - |
| rs3918290 | DPYD | 1 | DPYD pharmacogenomics | pgx_gene | pgx | T | defining marker of *2A (No function); reported only inside the DPYD gene result | GRCh37/forward | unknown-provisional | - | dbsnp:rs3918290;gnomad:1-97915614-C-T | 2026-12-07 | strand: non-palindromic C/T, orientation same (the CPIC GRCh38 location and the dbSNP GRCh38 reference letter agree); gene class single (PGX-2); allele *2A from guideline:cpic-dpyd-alleles; CPIC pairs in T6; merged into the shipped panel at S4 (amended: r255-MERGE); data/targets.release-pgx.json stays as the staged provenance record (owner ruling D1, owner decision D-6) | array presence not verified; reported in a gene result only from S4; multi-allelic site (dbSNP alternates A, G, T): criteria 1 and 4 are read for the reference/effect pair (D8) | included | - |
| rs55886062 | DPYD | 1 | DPYD pharmacogenomics | pgx_gene | pgx | C | defining marker of *13 (No function); reported only inside the DPYD gene result | GRCh37/forward | unknown-provisional | - | dbsnp:rs55886062;gnomad:1-97981343-A-C | 2026-12-07 | strand: non-palindromic A/C, orientation same (the CPIC GRCh38 location and the dbSNP GRCh38 reference letter agree); gene class single (PGX-2); allele *13 from guideline:cpic-dpyd-alleles; CPIC pairs in T6; merged into the shipped panel at S4 (amended: r255-MERGE); data/targets.release-pgx.json stays as the staged provenance record (owner ruling D1, owner decision D-6) | array presence not verified; reported in a gene result only from S4; multi-allelic site (dbSNP alternates C, T): criteria 1 and 4 are read for the reference/effect pair (D8) | included | - |
| rs4149056 | SLCO1B1 | 12 | SLCO1B1 pharmacogenomics | pgx_gene | pgx | C | defining marker of the rs4149056 variant (No function or Uncertain function); reported only inside the SLCO1B1 gene result | GRCh37/forward | unknown-provisional | - | dbsnp:rs4149056;gnomad:12-21331549-T-C | 2026-12-07 | strand: non-palindromic T/C, orientation same (the CPIC GRCh38 location and the dbSNP GRCh38 reference letter agree); gene class single (PGX-2); allele the rs4149056 variant from guideline:cpic-slco1b1-alleles; CPIC pairs in T6; merged into the shipped panel at S4 (amended: r255-MERGE); data/targets.release-pgx.json stays as the staged provenance record (owner ruling D1, owner decision D-6) | array presence not verified; reported in a gene result only from S4; multi-allelic site (dbSNP alternates A, C): criteria 1 and 4 are read for the reference/effect pair (D8) | included | - |
| rs2231142 | ABCG2 | 4 | ABCG2 pharmacogenomics | pgx_gene | pgx | T | defining marker of the rs2231142 variant (Decreased function); reported only inside the ABCG2 gene result | GRCh37/forward | unknown-provisional | - | dbsnp:rs2231142;gnomad:4-89052323-G-T | 2026-12-07 | strand: non-palindromic G/T, orientation same (the CPIC GRCh38 location and the dbSNP GRCh38 reference letter agree); gene class single (PGX-2); allele the rs2231142 variant from guideline:cpic-abcg2-alleles; CPIC pairs in T6; merged into the shipped panel at S4 (amended: r255-MERGE); data/targets.release-pgx.json stays as the staged provenance record (owner ruling D1, owner decision D-6) | array presence not verified; reported in a gene result only from S4; multi-allelic site (dbSNP alternates A, C, T): criteria 1 and 4 are read for the reference/effect pair (D8) | included | - |
| rs116855232 | NUDT15 | 13 | NUDT15 pharmacogenomics | pgx_gene | pgx | T | defining marker of *3 (No function); reported only inside the NUDT15 gene result | GRCh37/forward | unknown-provisional | - | dbsnp:rs116855232;gnomad:13-48619855-C-T | 2026-12-07 | strand: non-palindromic C/T, orientation same (the CPIC GRCh38 location and the dbSNP GRCh38 reference letter agree); gene class single (PGX-2); allele *3 from guideline:cpic-nudt15-alleles; CPIC pairs in T6; merged into the shipped panel at S4 (amended: r255-MERGE); data/targets.release-pgx.json stays as the staged provenance record (owner ruling D1, owner decision D-6) | array presence not verified; reported in a gene result only from S4 | included | - |
| rs9923231 | VKORC1 | 16 | VKORC1 pharmacogenomics | pgx_gene | pgx | - | not applicable | - | unknown-provisional | - | dbsnp:rs9923231 | 2026-12-07 | PGX-3: the CPIC warfarin pair has no recommendation rows in the capture, so no registry drug meets the bar; v0.7.0 S1 outcome: the guideline-excerpt route is inconclusive: no reference sequence accession was found in either guideline publication, so the route derives nothing and drug-not-named stands (owner decision D14) | array presence not verified; no medicine can be named | excluded | drug-not-named |
| rs776746 | CYP3A5 | 7 | CYP3A5 pharmacogenomics | pgx_gene | pgx | - | not applicable | - | unknown-provisional | - | dbsnp:rs776746 | 2026-12-07 | owner decision r221 E-7: CYP3A5 is declined for this release; v0.7.0 S2: owner decision O7 (docs/proposal-v0.7.0.md): CYP3A5 is excluded outright | array presence not verified; owner-declined | excluded | owner-declined |
| G6PD | G6PD | X | G6PD pharmacogenomics | pgx_gene | pgx | - | not applicable | - | unknown-provisional | - | dbsnp:rs1050828;dbsnp:rs1050829 | 2026-12-07 | the common CPIC deficiency allele is defined by two markers (rs1050828 and rs1050829) that a row cannot measure together (PGX-14 condition; owner decision r221 E-14); the carrier row of rs1050828 stays as recorded | array presence not verified; gene-level row | excluded | definition-needs-multiple-markers |
| UGT1A1 | UGT1A1 | 2 | UGT1A1 pharmacogenomics | pgx_gene | pgx | - | not applicable | - | unknown-provisional | - | - | - | PGX-14 (owner decision Q-7): the allele that matters most is a promoter repeat; the array tag is a proxy | array presence not verified; gene-level row | excluded | proxy-marker |
| CYP2B6 | CYP2B6 | 19 | CYP2B6 pharmacogenomics | pgx_gene | pgx | - | not applicable | - | unknown-provisional | - | - | - | PGX-14 (owner decision Q-7): deferred, not an exclusion for evidence; sertraline keeps CYP2B6 as its partner gene | array presence not verified; gene-level row | deferred | - |
| CYP2D6 | CYP2D6 | - | CYP2D6 pharmacogenomics | pgx_gene | pgx | - | not applicable | - | unknown-provisional | - | - | - | owner ruling D6 (r231): out of scope (PGX-15, copy number and hybrid alleles); the CYP2C19 medicines keyed with CYP2D6 are not in T6 (ruling D2) | array presence not verified; gene-level row | excluded | owner-declined |
| HLA-B | HLA-B | - | HLA-B pharmacogenomics | pgx_gene | pgx | - | not applicable | - | unknown-provisional | - | - | - | owner ruling D6 (r231): HLA tag markers are out of scope (PGX-24); the CYP2C9 medicines keyed with HLA-B are not in T6 (ruling D2) | array presence not verified; gene-level row | excluded | owner-declined |
| rs17580 | SERPINA1 | 14 | Alpha-one antitrypsin PiS marker | discussion_prompt | prompt | A | a prompt candidate for an independent test of this gene result; no entry | GRCh37/forward | unknown-provisional | - | dbsnp:rs17580;clinvar:vcv:17969;gnomad:14-94847262-T-A;genereviews:NBK1519 | 2026-12-07 | strand: palindromic T/A (dbSNP NC_000014.8 14:94847262 T>A); RC-1 (A) passes (dbSNP T>A and VCV 17969 T>A agree), (B) rests on the vendor record doc:vendor-raw-data-strand; the row is excluded, so no strand resolution row is written; guideline-not-population: recommendation 1g of serpina1-alpha1-foundation-2016 concerns confirming a positive result in symptomatic individuals and addresses no lone S allele; GeneReviews NBK1519 says PI*S is usually of clinical consequence only with another pathogenic allele (for example PI*SZ); owner decision r223 answer 5: PiS stays excluded; gnomAD A 0.0238 | array presence not verified; palindromic marker (the strand-ambiguous flag marks only a palindromic exclusion); no guideline covers a lone S allele | excluded | guideline-not-population |
| rs363811 | FBN1 | 15 | Marfan syndrome | carrier_status | carrier | T | - | GRCh37/forward | unknown-provisional | - | dbsnp:rs363811;clinvar:vcv:178034;clinvar:rcv:RCV000208039;clingen:assertion_d3fc0bea-4d6e-449e-885c-b204e6a0b2bf-2025-12-19T170000.000Z | 2026-12-30 | strand: non-palindromic C/T (dbSNP NC_000015.9 15:48714179 C>A,G,T); S0 carrier-batch finder row (r221 survey Part B): ClinVar VCV 178034, Pathogenic, reviewed by expert panel, 15 submitters, label 'not specified' from its condition list; label 'not specified' replaced by 'Marfan syndrome' (owner label decision of 2026-12-31): RCV000208039 (Pathogenic, reviewed by expert panel) attributes the classification to it; other submissions name aortic conditions, which do not count for this pair; pair eligible at 3 stars; ClinGen states AD for Marfan syndrome, a dominant condition outside the result types: inheritance-out-of-scope | array presence not verified; dominant condition, outside the result types | excluded | inheritance-out-of-scope |
| rs1799970 | PAH | 12 | Phenylketonuria | carrier_status | carrier | G | - | GRCh37/forward | unknown-provisional | - | dbsnp:rs1799970;clinvar:vcv:102588;clinvar:rcv:RCV000169029;genereviews:NBK1504;clingen:assertion_5a617cb4-94ec-4f34-b97e-10d9808a1581-2020-04-24T160000.000Z | 2026-12-30 | strand: non-palindromic A/G (dbSNP NC_000012.11 12:103234176 A>G,T); S0 carrier-batch finder row (r221 survey Part B): ClinVar VCV 102588, Likely pathogenic, reviewed by expert panel, 7 submitters, label 'not provided' from its condition list; label 'not provided' replaced by 'Phenylketonuria' (owner label decision of 2026-12-31): RCV000169029 (Likely pathogenic, reviewed by expert panel) attributes the classification to it, where 'not provided' was a placeholder and not a condition; pair eligible at 3 stars; AR (ClinGen, and GeneReviews NBK1504 as the owner confirmed); excluded as owner-declined: at most one carrier marker per gene, and rs1801152 is the included PAH marker (owner decision D6) | array presence not verified; one carrier marker per gene | excluded | owner-declined |
| rs1801152 | PAH | 12 | Phenylketonuria | carrier_status | carrier | T | one copy: carrier; two copies: phenylketonuria | GRCh37/forward | unknown-provisional | - | dbsnp:rs1801152;clinvar:vcv:1810390;clinvar:rcv:RCV002509877;genereviews:NBK1504;clingen:assertion_5a617cb4-94ec-4f34-b97e-10d9808a1581-2020-04-24T160000.000Z | 2026-12-30 | strand: non-palindromic G/T (dbSNP NC_000012.11 12:103234251 G>A,C,T); S0 carrier-batch finder row (r221 survey Part B): ClinVar VCV 1810390, Pathogenic, reviewed by expert panel, 1 submitters, label 'Phenylketonuria' from its condition list; v0.7.0 S2 (owner approval A3, 2026-12-31): ClinVar RCV002509877, Pathogenic, reviewed by expert panel (VariationID 1810390); AR from GeneReviews NBK1504, confirmed by the owner from its Mode of Inheritance section, with a ClinGen gene-disease record; criterion 4: the G/T reference and effect pair is non-palindromic; criterion 7: carrier status only, one copy is not the condition, two copies are never worded as affected, and no diagnosis, risk figure or recommendation follows; criterion 8: the gnomAD v2.1.1 lookup of the variant answers Variant not found, which is no frequency figure and not a zero; no captured structured record shows the variant to be ancestry-informative, it is not in the list of RD-86 and it is not flagged; assayability stays unknown-provisional | array presence not verified; one of many PAH variants, so a result without it does not exclude carrier status; a detected copy is an array call that should be confirmed by a clinical-grade test; the report attaches the `array_confirm` caveat to a detected copy, because no gnomAD frequency is held; multi-allelic site (dbSNP alternates A, C, T): criteria 1 and 4 are read for the reference/effect pair (D8) | included | - |
| rs4987049 | BRCA2 | 13 | Breast-ovarian cancer, familial, susceptibility to, 2 | carrier_status | carrier | G | - | GRCh37/forward | unknown-provisional | - | dbsnp:rs4987049;clinvar:vcv:52916;gnomad:13-32972574-C-G | 2026-12-07 | strand: palindromic C/G (dbSNP NC_000013.10 13:32972574 C>A,G,T); RC-1 (A) passes (dbSNP C>G and VCV 52916 C>G agree), (B) rests on the vendor record doc:vendor-raw-data-strand; the row is excluded, so no strand resolution row is written; S0 carrier-batch finder row (r221 survey Part B): ClinVar VCV 52916, Pathogenic, reviewed by expert panel, 19 submitters, label 'Breast-ovarian cancer, familial, susceptibility to, 2' from its condition list; v0.7.0 S2: not considered: the hereditary-cancer rows are ruled out (owner decision O5 of docs/proposal-v0.7.0.md), so no inheritance source was judged and no inheritance row is written; hereditary-cancer wording hazard | array presence not verified; not considered | excluded | owner-declined |
| rs28730670 | PIK3CD | 1 | Immunodeficiency 14 | carrier_status | carrier | A | - | GRCh37/forward | unknown-provisional | - | dbsnp:rs28730670;clinvar:vcv:132806;clinvar:rcv:RCV000119275;clingen:assertion_c37954fd-7d7c-4ca9-9cd0-7681c1edf8d3-2022-04-19T150547.546Z | 2026-12-30 | strand: non-palindromic C/A (dbSNP NC_000001.10 1:9777666 C>A,G,T); S0 carrier-batch finder row (r221 survey Part B): ClinVar VCV 132806, Likely pathogenic, reviewed by expert panel, 3 submitters, label 'Immunodeficiency 14' from its condition list; v0.7.0 S2: pair eligible at 3 stars (RCV000119275); ClinGen states AD for immunodeficiency 14, a dominant condition outside the result types: inheritance-out-of-scope | array presence not verified; dominant condition, outside the result types | excluded | inheritance-out-of-scope |
| rs28940289 | ETHE1 | 19 | Ethylmalonic encephalopathy | carrier_status | carrier | A | - | GRCh37/forward | unknown-provisional | - | dbsnp:rs28940289;clinvar:vcv:2317;gnomad:19-44015607-G-A;clinvar:rcv:RCV000002407 | 2026-12-30 | strand: non-palindromic G/A (dbSNP NC_000019.9 19:44015607 G>A,C); S0 carrier-batch finder row (r221 survey Part B): ClinVar VCV 2317, Pathogenic, reviewed by expert panel, 11 submitters, label 'Ethylmalonic encephalopathy' from its condition list; v0.7.0 S2: pair eligible at 3 stars (RCV000002407); the cited ClinVar record states autosomal recessive inheritance, but ClinVar is not an accepted inheritance source; no captured record of an accepted inheritance source states a model for the gene-disease pair, so inheritance-unresolved (owner decision D13) | array presence not verified; no resolved inheritance model | excluded | inheritance-unresolved |
| rs28942080 | LDLR | 19 | Hypercholesterolemia, familial, 1 | carrier_status | carrier | A | - | GRCh37/forward | unknown-provisional | - | dbsnp:rs28942080;clinvar:vcv:3696;gnomad:19-11224419-G-A;clinvar:rcv:RCV000003884;clingen:assertion_81788cfe-7520-4821-b80b-3ee0b2018909-2021-02-24T170000.000Z | 2026-12-30 | strand: non-palindromic G/A (dbSNP NC_000019.9 19:11224419 G>A,C,T); S0 carrier-batch finder row (r221 survey Part B): ClinVar VCV 3696, Pathogenic, reviewed by expert panel, 34 submitters, label 'Hypercholesterolemia, familial, 1' from its condition list; v0.7.0 S2: the pair is eligible at 3 stars (RCV000003884: the expert-panel record has one condition, preferred name Fredrickson type IIa hyperlipoproteinemia, and lists the label Hypercholesterolemia, familial, 1 as an alternate name of it; corrected to the captured record by owner decision of 2026-12-31); ClinGen states SD, outside the model vocabulary, so inheritance-unresolved (owner decision D7: no new alias or relabel) | array presence not verified; no resolved inheritance model | excluded | inheritance-unresolved |
| rs60449251 | GFAP | 17 | Alexander disease | carrier_status | carrier | C | - | GRCh37/forward | unknown-provisional | - | dbsnp:rs60449251;clinvar:vcv:66478;clinvar:rcv:RCV000192119;clingen:assertion_1da6d658-360e-4097-95a9-0b6838638e31-2024-01-10T170000.000Z | 2026-12-30 | strand: non-palindromic A/C (dbSNP NC_000017.10 17:42992595 A>C); S0 carrier-batch finder row (r221 survey Part B): ClinVar VCV 66478, Likely pathogenic, reviewed by expert panel, 3 submitters, label 'not provided' from its condition list; label 'not provided' replaced by 'Alexander disease' (owner label decision of 2026-12-31): RCV000192119 (Likely pathogenic, reviewed by expert panel) attributes the classification to it; pair eligible at 3 stars; ClinGen states AD for Alexander disease, a dominant condition outside the result types: inheritance-out-of-scope | array presence not verified; dominant condition, outside the result types | excluded | inheritance-out-of-scope |
| rs61622935 | GFAP | 17 | Alexander disease | carrier_status | carrier | A | - | GRCh37/forward | unknown-provisional | - | dbsnp:rs61622935;clinvar:vcv:16172;clinvar:rcv:RCV000017555;clingen:assertion_1da6d658-360e-4097-95a9-0b6838638e31-2024-01-10T170000.000Z | 2026-12-30 | strand: non-palindromic G/A (dbSNP NC_000017.10 17:42992593 G>A,T); S0 carrier-batch finder row (r221 survey Part B): ClinVar VCV 16172, Pathogenic, reviewed by expert panel, 12 submitters, label 'Alexander disease' from its condition list; v0.7.0 S2: pair eligible at 3 stars (RCV000017555); ClinGen states AD for Alexander disease, a dominant condition outside the result types: inheritance-out-of-scope | array presence not verified; dominant condition, outside the result types | excluded | inheritance-out-of-scope |
| rs61748478 | VWF | 12 | von Willebrand disease type 2N | carrier_status | carrier | C | - | GRCh37/forward | unknown-provisional | - | dbsnp:rs61748478;clinvar:vcv:312;clinvar:rcv:RCV000000340 | 2026-12-30 | strand: non-palindromic T/C (dbSNP NC_000012.11 12:6153515 T>C,G); S0 carrier-batch finder row (r221 survey Part B): ClinVar VCV 312, Pathogenic, reviewed by expert panel, 3 submitters, label 'von Willebrand disease type 2N' from its condition list; v0.7.0 S2: pair eligible at 3 stars (RCV000000340, which names Hereditary von Willebrand disease type 2N; the label is matched inside that name by tools/evidence.py condition_matches, accepted limit AL-095); the cited ClinVar record states autosomal recessive inheritance, but ClinVar is not an accepted inheritance source; no captured record of an accepted inheritance source states a model for the gene-disease pair, so inheritance-unresolved (owner decision D13) | array presence not verified; no resolved inheritance model | excluded | inheritance-unresolved |
| rs61748485 | VWF | 12 | von Willebrand disease type 2N | carrier_status | carrier | T | - | GRCh37/forward | unknown-provisional | - | dbsnp:rs61748485;clinvar:vcv:100231;gnomad:12-6143904-C-T;clinvar:rcv:RCV004812300 | 2026-12-30 | strand: non-palindromic C/T (dbSNP NC_000012.11 12:6143904 C>A,T); S0 carrier-batch finder row (r221 survey Part B): ClinVar VCV 100231, Pathogenic, reviewed by expert panel, 2 submitters, label 'not provided' from its condition list; label 'not provided' replaced by 'von Willebrand disease type 2N' (owner label decision of 2026-12-31): RCV004812300 names Hereditary von Willebrand disease type 2N, and the label is matched inside that name by tools/evidence.py condition_matches, accepted limit AL-095; pair eligible at 3 stars; the cited ClinVar record states autosomal recessive inheritance, but ClinVar is not an accepted inheritance source; no captured record of an accepted inheritance source states a model for the gene-disease pair, so inheritance-unresolved (owner decision D13) | array presence not verified; no resolved inheritance model | excluded | inheritance-unresolved |
| rs62653012 | RPE65 | 1 | RPE65-related recessive retinopathy | carrier_status | carrier | C | one copy: carrier; two copies: RPE65-related recessive retinopathy | GRCh37/forward | unknown-provisional | - | dbsnp:rs62653012;clinvar:vcv:98826;clinvar:rcv:RCV003764785;genereviews:NBK549574;clingen:assertion_375ffa04-a8d9-427e-8948-f913bc8ff68d-2022-05-24T214158.160Z | 2026-12-30 | strand: non-palindromic T/C (dbSNP NC_000001.10 1:68903895 T>C); S0 carrier-batch finder row (r221 survey Part B): ClinVar VCV 98826, Pathogenic, reviewed by expert panel, 2 submitters, label 'not provided' from its condition list; v0.7.0 S2 (owner approval A5, 2026-12-31): ClinVar RCV003764785, Pathogenic, reviewed by expert panel (VariationID 98826); AR from GeneReviews NBK549574, confirmed by the owner from its Mode of Inheritance section, with a ClinGen gene-disease record; criterion 4: the T/C reference and effect pair is non-palindromic; criterion 7: carrier status only, one copy is not the condition, two copies are never worded as affected, and no diagnosis, risk figure or recommendation follows; criterion 8: the gnomAD v2.1.1 lookup of the variant answers Variant not found, which is no frequency figure and not a zero; no captured structured record shows the variant to be ancestry-informative, it is not in the list of RD-86 and it is not flagged; assayability stays unknown-provisional | array presence not verified; one of many RPE65 variants, so a result without it does not exclude carrier status; a detected copy is an array call that should be confirmed by a clinical-grade test; the report attaches the `array_confirm` caveat to a detected copy, because no gnomAD frequency is held | included | - |
| rs63749991 | MSH2 | 2 | Lynch syndrome | carrier_status | carrier | A | - | GRCh37/forward | unknown-provisional | - | dbsnp:rs63749991;clinvar:vcv:91229 | 2026-12-07 | strand: non-palindromic C/A (dbSNP NC_000002.11 2:47641457 C>A,G,T); S0 carrier-batch finder row (r221 survey Part B): ClinVar VCV 91229, Pathogenic, reviewed by expert panel, 1 submitters, label 'Lynch syndrome' from its condition list; v0.7.0 S2: not considered: the hereditary-cancer rows are ruled out (owner decision O5 of docs/proposal-v0.7.0.md), so no inheritance source was judged and no inheritance row is written | array presence not verified; not considered | excluded | owner-declined |
| rs63750894 | MSH2 | 2 | Lynch syndrome | carrier_status | carrier | G | - | GRCh37/forward | unknown-provisional | - | dbsnp:rs63750894;clinvar:vcv:90621 | 2026-12-07 | strand: non-palindromic T/G (dbSNP NC_000002.11 2:47630459 T>A,C,G); S0 carrier-batch finder row (r221 survey Part B): ClinVar VCV 90621, Pathogenic, reviewed by expert panel, 1 submitters, label 'Lynch syndrome' from its condition list; v0.7.0 S2: not considered: the hereditary-cancer rows are ruled out (owner decision O5 of docs/proposal-v0.7.0.md), so no inheritance source was judged and no inheritance row is written | array presence not verified; not considered | excluded | owner-declined |
| rs63751012 | MLH1 | 3 | Lynch syndrome | carrier_status | carrier | A | - | GRCh37/forward | unknown-provisional | - | dbsnp:rs63751012;clinvar:vcv:89640 | 2026-12-07 | strand: non-palindromic G/A (dbSNP NC_000003.11 3:37035147 G>A,C,T); S0 carrier-batch finder row (r221 survey Part B): ClinVar VCV 89640, Pathogenic/Likely pathogenic, criteria provided, multiple submitters, no conflicts, 4 submitters, label 'Lynch syndrome' from its condition list; v0.7.0 S2: not considered: the hereditary-cancer rows are ruled out (owner decision O5 of docs/proposal-v0.7.0.md), so no inheritance source was judged and no inheritance row is written | array presence not verified; not considered | excluded | owner-declined |
| rs63751415 | MLH1 | 3 | Lynch syndrome | carrier_status | carrier | G | - | GRCh37/forward | unknown-provisional | - | dbsnp:rs63751415;clinvar:vcv:89914 | 2026-12-07 | strand: non-palindromic T/G (dbSNP NC_000003.11 3:37089153 T>A,C,G); S0 carrier-batch finder row (r221 survey Part B): ClinVar VCV 89914, Pathogenic, reviewed by expert panel, 1 submitters, label 'Lynch syndrome' from its condition list; v0.7.0 S2: not considered: the hereditary-cancer rows are ruled out (owner decision O5 of docs/proposal-v0.7.0.md), so no inheritance source was judged and no inheritance row is written | array presence not verified; not considered | excluded | owner-declined |
| rs74602141 | ITGA2B | 17 | Glanzmann thrombasthenia | carrier_status | carrier | A | - | GRCh37/forward | unknown-provisional | - | dbsnp:rs74602141;clinvar:vcv:996196;clinvar:rcv:RCV001290490;clingen:assertion_9fa894f5-f9e4-4b6d-bdde-eeb7ad9507e2-2019-09-04T040000.000Z | 2026-12-30 | strand: non-palindromic G/A (dbSNP NC_000017.10 17:42457450 G>A,T); S0 carrier-batch finder row (r221 survey Part B): ClinVar VCV 996196, Pathogenic, reviewed by expert panel, 1 submitters, label 'Glanzmann thrombasthenia' from its condition list; v0.7.0 S2: pair eligible at 3 stars (RCV001290490); the ClinGen record of the gene-disease pair states AR, and the row stays excluded as inheritance-unresolved (owner decision D13) | array presence not verified; no resolved inheritance model | excluded | inheritance-unresolved |
| rs77229108 | ITGA2B | 17 | Glanzmann thrombasthenia | carrier_status | carrier | C | - | GRCh37/forward | unknown-provisional | - | dbsnp:rs77229108;clinvar:vcv:996194;clinvar:rcv:RCV001290488;clingen:assertion_9fa894f5-f9e4-4b6d-bdde-eeb7ad9507e2-2019-09-04T040000.000Z | 2026-12-30 | strand: non-palindromic T/C (dbSNP NC_000017.10 17:42456080 T>C); S0 carrier-batch finder row (r221 survey Part B): ClinVar VCV 996194, Pathogenic, reviewed by expert panel, 1 submitters, label 'Glanzmann thrombasthenia' from its condition list; v0.7.0 S2: pair eligible at 3 stars (RCV001290488); the ClinGen record of the gene-disease pair states AR, and the row stays excluded as inheritance-unresolved (owner decision D13) | array presence not verified; no resolved inheritance model | excluded | inheritance-unresolved |
| rs75354240 | ITGB3 | 17 | Glanzmann thrombasthenia | carrier_status | carrier | G | - | GRCh37/forward | unknown-provisional | - | dbsnp:rs75354240;clinvar:vcv:996186;clinvar:rcv:RCV001290480;clingen:assertion_e16b727e-c4c6-4d1d-8e66-8acab2b605fa-2019-08-28T040000.000Z | 2026-12-30 | strand: non-palindromic A/G (dbSNP NC_000017.10 17:45360718 A>G); S0 carrier-batch finder row (r221 survey Part B): ClinVar VCV 996186, Pathogenic, reviewed by expert panel, 2 submitters, label 'Glanzmann thrombasthenia' from its condition list; v0.7.0 S2: pair eligible at 3 stars (RCV001290480); the ClinGen record of the gene-disease pair states AR, and the row stays excluded as inheritance-unresolved (owner decision D13) | array presence not verified; no resolved inheritance model | excluded | inheritance-unresolved |
| rs80338737 | GATM | 15 | Arginine:glycine amidinotransferase deficiency | carrier_status | carrier | T | one copy: carrier; two copies: arginine:glycine amidinotransferase deficiency | GRCh37/forward | unknown-provisional | - | dbsnp:rs80338737;clinvar:vcv:7302;clinvar:rcv:RCV000007725;genereviews:NBK3794;clingen:assertion_d63bfeff-882d-400f-af17-277a702fd09b-2019-03-08T170000.000Z | 2026-12-30 | strand: non-palindromic C/T (dbSNP NC_000015.9 15:45661562 C>A,T); S0 carrier-batch finder row (r221 survey Part B): ClinVar VCV 7302, Pathogenic, reviewed by expert panel, 4 submitters, label 'Arginine:glycine amidinotransferase deficiency' from its condition list; v0.7.0 S2 (owner approval A4, 2026-12-31): ClinVar RCV000007725, Pathogenic, reviewed by expert panel (VariationID 7302); AR from GeneReviews NBK3794, confirmed by the owner from its Mode of Inheritance section, with a ClinGen gene-disease record; criterion 4: the C/T reference and effect pair is non-palindromic; criterion 7: carrier status only, one copy is not the condition, two copies are never worded as affected, and no diagnosis, risk figure or recommendation follows; criterion 8: the gnomAD v2.1.1 lookup of the variant answers Variant not found, which is no frequency figure and not a zero; no captured structured record shows the variant to be ancestry-informative, it is not in the list of RD-86 and it is not flagged; assayability stays unknown-provisional | array presence not verified; one of many GATM variants, so a result without it does not exclude carrier status; a detected copy is an array call that should be confirmed by a clinical-grade test; the report attaches the `array_confirm` caveat to a detected copy, because no gnomAD frequency is held; multi-allelic site (dbSNP alternates A, T): criteria 1 and 4 are read for the reference/effect pair (D8) | included | - |
| rs80356655 | GCK | 7 | Maturity-onset diabetes of the young type 2 | carrier_status | carrier | A | - | GRCh37/forward | unknown-provisional | - | dbsnp:rs80356655;clinvar:vcv:16134;gnomad:7-44187429-G-A;clinvar:rcv:RCV000020167;clingen:assertion_8a4a40fe-471c-4e9a-a28b-7db3a21cffa6-2026-06-02T160000.000Z | 2026-12-30 | strand: non-palindromic G/A (dbSNP NC_000007.13 7:44187429 G>A,C,T); S0 carrier-batch finder row (r221 survey Part B): ClinVar VCV 16134, Pathogenic, reviewed by expert panel, 17 submitters, label 'Maturity-onset diabetes of the young type 2' from its condition list; v0.7.0 S2: pair eligible at 2 stars (RCV000020167); the shared-condition record RCV006978316 does not qualify and the neonatal-diabetes record RCV001269032 is another condition; ClinGen monogenic diabetes states SD, outside the model vocabulary, so inheritance-unresolved (owner decision D7) | array presence not verified; no resolved inheritance model | excluded | inheritance-unresolved |
| rs80356891 | BRCA1 | 17 | Breast-ovarian cancer, familial, susceptibility to, 1 | carrier_status | carrier | T | - | GRCh37/forward | unknown-provisional | - | dbsnp:rs80356891;clinvar:vcv:54217 | 2026-12-07 | strand: non-palindromic G/T (dbSNP NC_000017.10 17:41246196 G>A,C,T); S0 carrier-batch finder row (r221 survey Part B): ClinVar VCV 54217, Pathogenic, reviewed by expert panel, 3 submitters, label 'Breast-ovarian cancer, familial, susceptibility to, 1' from its condition list; v0.7.0 S2: not considered: the hereditary-cancer rows are ruled out (owner decision O5 of docs/proposal-v0.7.0.md), so no inheritance source was judged and no inheritance row is written | array presence not verified; not considered | excluded | owner-declined |
| rs80356907 | BRCA1 | 17 | Breast-ovarian cancer, familial, susceptibility to, 1 | carrier_status | carrier | A | - | GRCh37/forward | unknown-provisional | - | dbsnp:rs80356907;clinvar:vcv:54408 | 2026-12-07 | strand: non-palindromic C/A (dbSNP NC_000017.10 17:41245603 C>A,G,T); S0 carrier-batch finder row (r221 survey Part B): ClinVar VCV 54408, Pathogenic, reviewed by expert panel, 3 submitters, label 'Breast-ovarian cancer, familial, susceptibility to, 1' from its condition list; v0.7.0 S2: not considered: the hereditary-cancer rows are ruled out (owner decision O5 of docs/proposal-v0.7.0.md), so no inheritance source was judged and no inheritance row is written | array presence not verified; not considered | excluded | owner-declined |
| rs80358461 | BRCA2 | 13 | Breast-ovarian cancer, familial, susceptibility to, 2 | carrier_status | carrier | T | - | GRCh37/forward | unknown-provisional | - | dbsnp:rs80358461;clinvar:vcv:51194 | 2026-12-07 | strand: non-palindromic G/T (dbSNP NC_000013.10 13:32907404 G>A,C,T); S0 carrier-batch finder row (r221 survey Part B): ClinVar VCV 51194, Pathogenic, reviewed by expert panel, 2 submitters, label 'Breast-ovarian cancer, familial, susceptibility to, 2' from its condition list; v0.7.0 S2: not considered: the hereditary-cancer rows are ruled out (owner decision O5 of docs/proposal-v0.7.0.md), so no inheritance source was judged and no inheritance row is written | array presence not verified; not considered | excluded | owner-declined |
| rs104893894 | IL7R | 5 | Immunodeficiency 104 | carrier_status | carrier | T | - | GRCh37/forward | unknown-provisional | - | dbsnp:rs104893894;clinvar:vcv:14843;gnomad:5-35871172-C-T;clinvar:rcv:RCV000015968;clingen:assertion_6bab0c36-592e-439c-bedf-4ec095fd47e8-2021-06-22T164843.040Z | 2026-12-30 | strand: non-palindromic C/T (dbSNP NC_000005.9 5:35871172 C>G,T); S0 carrier-batch finder row (r221 survey Part B): ClinVar VCV 14843, Likely pathogenic, reviewed by expert panel, 2 submitters, label 'Immunodeficiency 104' from its condition list; v0.7.0 S2: pair eligible at 3 stars (RCV000015968); the ClinGen record of the gene-disease pair states AR, and the row stays excluded as inheritance-unresolved (owner decision D13) | array presence not verified; no resolved inheritance model | excluded | inheritance-unresolved |

For the four v0.4.0 disease rows, the `af-spread` basis is gnomAD v2.1.1 genome and exome allele counts combined per group (afr, amr, asj, eas, fin, nfe, sas), with groups of fewer than 500 combined alleles omitted.

The `decision` is `included`, `excluded` or `reserve`. The `build/strand` cell
is `GRCh37/forward`, optionally followed by `;strand-ambiguous` on an excluded
palindromic row; an excluded row may carry `-`.

### T2 ClinVar pair table

One row per health-related rsID; trait rows do not appear.

| rsID | pair allele (fwd GRCh37) | pair condition | matched record ids | matched significance | matched review status | stars | considered records | resolution | pair outcome |
|---|---|---|---|---|---|---|---|---|---|
| rs334 | A | Sickle cell disease | 15333 | P | criteria provided, multiple submitters, no conflicts | 2 | 15175=G/other-allele/B/1;15333=A/match/P/2 | - | eligible |
| rs33930165 | T | Hemoglobin C disease | 15126 | P | no assertion criteria provided | 0 | 15126=T/match/P/0;15243=G/other-allele/U/1;869230=A/other-allele/P/0 | - | excluded:insufficient-review-status |
| rs113993960 | D | Cystic fibrosis | 7105 | P | practice guideline | 4 | 7105=D/match/P/4 | - | eligible |
| rs1800562 | A | Hereditary hemochromatosis | 9 | P | criteria provided, multiple submitters, no conflicts | 2 | 9=A/match/P/2 | - | eligible |
| rs6025 | T | Factor V Leiden thrombophilia | 642 | P | criteria provided, multiple submitters, no conflicts | 2 | 642=T/match/P/2;226007=C/other-allele/CF/1 | - | eligible |
| rs1799963 | A | Prothrombin thrombophilia | 13310 | P | criteria provided, multiple submitters, no conflicts | 2 | 13310=A/match/P/2 | - | eligible |
| rs1050828 | - | G6PD deficiency | - | - | - | - | - | - | excluded:no-allele-condition-match |
| rs61752717 | C | Familial Mediterranean fever | 2538 | P | criteria provided, multiple submitters, no conflicts | 2 | 2538=C/match/P/2;97487=A/other-allele/U/1 | - | eligible |
| rs28940579 | G | Familial Mediterranean fever | 2540 | P | criteria provided, multiple submitters, no conflicts | 2 | 2540=G/match/P/2;2011491=C/other-allele/U/1;2637664=T/other-allele/U/1 | - | eligible |
| rs28940578 | T | Familial Mediterranean fever | 2539 | P | criteria provided, multiple submitters, no conflicts | 2 | 2539=T/match/P/2 | - | eligible |
| rs104895097 | T | Familial Mediterranean fever | 2549 | P | criteria provided, multiple submitters, no conflicts | 2 | 2549=T/match/P/2 | - | eligible |
| rs28940580 | T | Familial Mediterranean fever | 2550 | P | criteria provided, multiple submitters, no conflicts | 2 | 2550=T/match/P/2;36507=G/other-allele/P/2;234365=A/other-allele/P/2 | - | eligible |
| rs104895085 | T | Familial Mediterranean fever | 2553 | P | criteria provided, multiple submitters, no conflicts | 2 | 2553=T/match/P/2 | - | eligible |
| rs1799807 | C | Deficiency of butyrylcholinesterase | 13215 | P | criteria provided, multiple submitters, no conflicts | 2 | 13215=C/match/P/2 | - | eligible |
| rs121908529 | A | Primary hyperoxaluria, type I | 40166 | P | criteria provided, multiple submitters, no conflicts | 2 | 40166=A/match/P/2;2710435=C/other-allele/P/2 | - | eligible |
| rs185803104 | T | Primary hyperoxaluria type 3 | 204285 | P | criteria provided, multiple submitters, no conflicts | 2 | 204285=T/match/P/2 | - | eligible |
| rs180177314 | A | Primary hyperoxaluria, type II | 204235 | P | criteria provided, multiple submitters, no conflicts | 2 | 204235=A/match/P/2 | - | eligible |
| rs1799970 | G | Phenylketonuria | 102588 | P | reviewed by expert panel | 3 | 102588=G/match/P/3 | - | eligible |
| rs74602141 | A | Glanzmann thrombasthenia | 996196 | P | reviewed by expert panel | 3 | 996196=A/match/P/3 | - | eligible |
| rs77229108 | C | Glanzmann thrombasthenia | 996194 | P | reviewed by expert panel | 3 | 996194=C/match/P/3 | - | eligible |
| rs75354240 | G | Glanzmann thrombasthenia | 996186 | P | reviewed by expert panel | 3 | 996186=G/match/P/3 | - | eligible |
| rs104893894 | T | Immunodeficiency 104 | 14843 | P | reviewed by expert panel | 3 | 14843=T/match/P/3 | - | eligible |
| rs28940289 | A | Ethylmalonic encephalopathy | 2317 | P | reviewed by expert panel | 3 | 2317=A/match/P/3;504500=C/other-allele/AP/0 | - | eligible |
| rs61748478 | C | von Willebrand disease type 2N | 312 | P | reviewed by expert panel | 3 | 312=C/match/P/3 | - | eligible |
| rs61748485 | T | von Willebrand disease type 2N | 100231 | P | reviewed by expert panel | 3 | 100231=T/match/P/3 | - | eligible |
| rs363811 | T | Marfan syndrome | 178034 | P | reviewed by expert panel | 3 | 178034=T/match/P/3;2506018=A/other-allele/P/3 | - | eligible |
| rs28730670 | A | Immunodeficiency 14 | 132806 | P | reviewed by expert panel | 3 | 132806=A/match/P/3;541092=T/other-allele/B/2;578525=G/other-allele/P/3 | - | eligible |
| rs60449251 | C | Alexander disease | 66478 | P | reviewed by expert panel | 3 | 66478=C/match/P/3 | - | eligible |
| rs61622935 | A | Alexander disease | 16172 | P | reviewed by expert panel | 3 | 16172=A/match/P/3;16173=T/other-allele/P/0 | - | eligible |
| rs28942080 | A | Hypercholesterolemia, familial, 1 | 3696 | P | reviewed by expert panel | 3 | 3696=A/match/P/3;251900=T/other-allele/P/3;993226=C/other-allele/P/3 | - | eligible |
| rs80356655 | A | Maturity-onset diabetes of the young type 2 | 16134 | P | criteria provided, multiple submitters, no conflicts | 2 | 16134=A/match/P/2;3024420=C/other-allele/P/3;3024421=T/other-allele/P/3 | - | eligible |
| rs1801152 | T | Phenylketonuria | 1810390 | P | reviewed by expert panel | 3 | 102577=A/other-allele/B/3;1810390=T/match/P/3 | - | eligible |
| rs80338737 | T | Arginine:glycine amidinotransferase deficiency | 7302 | P | reviewed by expert panel | 3 | 7302=T/match/P/3;3251330=A/other-allele/U/1 | - | eligible |
| rs62653012 | C | RPE65-related recessive retinopathy | 98826 | P | reviewed by expert panel | 3 | 98826=C/match/P/3 | - | eligible |

### T3 Inheritance table

| rsID | model | one-copy meaning | two-copy meaning | inheritance sources (typed ids) |
|---|---|---|---|---|
| rs334 | AR | one copy: carrier of sickle cell trait | two copies: sickle cell disease | genereviews:NBK1377;medgen:C0002895;states:genereviews:NBK1377=AR |
| rs33930165 | UNRESOLVED | - | - | - |
| rs113993960 | AR | one copy: carrier | two copies: cystic fibrosis | genereviews:NBK1250;medgen:C0010674;states:genereviews:NBK1250=AR |
| rs1800562 | AR | one copy: carrier | two copies: hereditary hemochromatosis | genereviews:NBK1440;medgen:C3469186 |
| rs6025 | AD-IP | one copy: increased association | two copies: further increased association | genereviews:NBK1368 |
| rs1799963 | AD-IP | one copy: increased association | two copies: further increased association | genereviews:NBK1148 |
| rs61752717 | UNRESOLVED | - | - | medgen:C0031069 |
| rs28940579 | UNRESOLVED | - | - | medgen:C0031069 |
| rs28940578 | UNRESOLVED | - | - | medgen:C0031069 |
| rs104895097 | UNRESOLVED | - | - | medgen:C0031069 |
| rs28940580 | UNRESOLVED | - | - | medgen:C0031069 |
| rs104895085 | UNRESOLVED | - | - | medgen:C0031069 |
| rs1799807 | AR | one copy: carrier | two copies: deficiency of butyrylcholinesterase | medgen:C1283400 |
| rs121908529 | AR | one copy: carrier | two copies: primary hyperoxaluria, type I | medgen:C0268164 |
| rs185803104 | AR | one copy: carrier | two copies: primary hyperoxaluria type 3 | medgen:C3150878 |
| rs180177314 | AR | one copy: carrier | two copies: primary hyperoxaluria, type II | medgen:C0268165 |
| rs1799970 | AR | one copy: carrier | two copies: phenylketonuria | genereviews:NBK1504;clingen:assertion_5a617cb4-94ec-4f34-b97e-10d9808a1581-2020-04-24T160000.000Z;states:genereviews:NBK1504=AR |
| rs74602141 | UNRESOLVED | - | - | clingen:assertion_9fa894f5-f9e4-4b6d-bdde-eeb7ad9507e2-2019-09-04T040000.000Z |
| rs77229108 | UNRESOLVED | - | - | clingen:assertion_9fa894f5-f9e4-4b6d-bdde-eeb7ad9507e2-2019-09-04T040000.000Z |
| rs75354240 | UNRESOLVED | - | - | clingen:assertion_e16b727e-c4c6-4d1d-8e66-8acab2b605fa-2019-08-28T040000.000Z |
| rs104893894 | UNRESOLVED | - | - | clingen:assertion_6bab0c36-592e-439c-bedf-4ec095fd47e8-2021-06-22T164843.040Z |
| rs28940289 | UNRESOLVED | - | - | - |
| rs61748478 | UNRESOLVED | - | - | - |
| rs61748485 | UNRESOLVED | - | - | - |
| rs363811 | AD | - | - | clingen:assertion_d3fc0bea-4d6e-449e-885c-b204e6a0b2bf-2025-12-19T170000.000Z;states:clingen:assertion_d3fc0bea-4d6e-449e-885c-b204e6a0b2bf-2025-12-19T170000.000Z=AD |
| rs28730670 | AD | - | - | clingen:assertion_c37954fd-7d7c-4ca9-9cd0-7681c1edf8d3-2022-04-19T150547.546Z;states:clingen:assertion_c37954fd-7d7c-4ca9-9cd0-7681c1edf8d3-2022-04-19T150547.546Z=AD |
| rs60449251 | AD | - | - | clingen:assertion_1da6d658-360e-4097-95a9-0b6838638e31-2024-01-10T170000.000Z;states:clingen:assertion_1da6d658-360e-4097-95a9-0b6838638e31-2024-01-10T170000.000Z=AD |
| rs61622935 | AD | - | - | clingen:assertion_1da6d658-360e-4097-95a9-0b6838638e31-2024-01-10T170000.000Z;states:clingen:assertion_1da6d658-360e-4097-95a9-0b6838638e31-2024-01-10T170000.000Z=AD |
| rs28942080 | UNRESOLVED | - | - | clingen:assertion_81788cfe-7520-4821-b80b-3ee0b2018909-2021-02-24T170000.000Z |
| rs80356655 | UNRESOLVED | - | - | clingen:assertion_8a4a40fe-471c-4e9a-a28b-7db3a21cffa6-2026-06-02T160000.000Z |
| rs1801152 | AR | one copy: carrier | two copies: phenylketonuria | genereviews:NBK1504;clingen:assertion_5a617cb4-94ec-4f34-b97e-10d9808a1581-2020-04-24T160000.000Z;states:genereviews:NBK1504=AR |
| rs80338737 | AR | one copy: carrier | two copies: arginine:glycine amidinotransferase deficiency | genereviews:NBK3794;clingen:assertion_d63bfeff-882d-400f-af17-277a702fd09b-2019-03-08T170000.000Z;states:genereviews:NBK3794=AR |
| rs62653012 | AR | one copy: carrier | two copies: RPE65-related recessive retinopathy | genereviews:NBK549574;clingen:assertion_375ffa04-a8d9-427e-8948-f913bc8ff68d-2022-05-24T214158.160Z;states:genereviews:NBK549574=AR |

### T4 Trait evidence table

| rsID | row id | study accession | PMID | trait (reported) | effect allele (fwd, GRCh37) | orientation | orientation source | direction | p-value | sample ancestry | sample size | cohort id | cohort source | overlap with | counted |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| rs11591147 | a14755030 | GCST000134 | 18193044 | LDL cholesterol | T | verified | dbsnp:rs11591147 | down | 2e-44 | - | - | dgi-fusion-sardinia | pmid:18193044 | - | yes |
| rs11591147 | a14981271 | GCST002898 | 25961943 | LDL cholesterol | G | verified | dbsnp:rs11591147 | up | 2e-92 | - | - | engage-consortium | pmid:25961943 | - | no:allele-mismatch |
| rs11591147 | a35811859 | GCST007141 | 29507422 | Low density lipoprotein cholesterol levels | G | verified | dbsnp:rs11591147 | up | 6e-70 | - | - | kaiser-permanente | pmid:29507422 | a35811864;a35811869;a80057298;a101329191;a101331236 | no:allele-mismatch |
| rs11591147 | a35811864 | GCST007141 | 29507422 | Low density lipoprotein cholesterol levels | G | verified | dbsnp:rs11591147 | up | 2e-12 | - | - | kaiser-permanente | pmid:29507422 | a35811859;a35811869;a80057298;a101329191;a101331236 | no:allele-mismatch |
| rs11591147 | a35811869 | GCST007141 | 29507422 | Low density lipoprotein cholesterol levels | G | verified | dbsnp:rs11591147 | up | 3e-12 | - | - | kaiser-permanente | pmid:29507422 | a35811859;a35811864;a80057298;a101329191;a101331236 | no:allele-mismatch |
| rs11591147 | a80057298 | GCST006612 | 30275531 | LDL cholesterol | T | verified | dbsnp:rs11591147 | down | 3e-257 | - | - | million-veteran-program | pmid:30275531 | a35811859;a35811864;a35811869;a101329191;a101331236 | yes |
| rs11591147 | a47293835 | GCST008077 | 30698716 | LDL cholesterol levels | T | verified | dbsnp:rs11591147 | down | 7e-52 | - | - | unknown | pmid:30698716 | - | no:cohort-unknown |
| rs11591147 | a47294023 | GCST008077 | 30698716 | LDL cholesterol levels | T | verified | dbsnp:rs11591147 | down | 9e-50 | - | - | unknown | pmid:30698716 | - | no:cohort-unknown |
| rs11591147 | a47738023 | GCST008676 | 30926973 | LDL cholesterol levels | T | verified | dbsnp:rs11591147 | down | 1e-51 | - | - | unknown | pmid:30926973 | - | no:cohort-unknown |
| rs11591147 | a56273805 | GCST010245 | 32203549 | LDL cholesterol levels | G | verified | dbsnp:rs11591147 | up | 2e-421 | - | - | uk-biobank | pmid:32203549 | - | no:allele-mismatch |
| rs11591147 | a93377763 | GCST90019512 | 33462484 | Low density lipoprotein cholesterol levels | T | verified | dbsnp:rs11591147 | down | 9e-591 | - | - | uk-biobank | pmid:33462484 | - | yes |
| rs11591147 | a93518615 | GCST90018961 | 34594039 | LDL cholesterol | T | verified | dbsnp:rs11591147 | down | 2e-335 | - | - | biobank-japan | pmid:34594039 | - | yes |
| rs11591147 | a101329191 | GCST90239658 | 34887591 | Low density lipoprotein cholesterol levels | T | verified | dbsnp:rs11591147 | down | 7e-1039 | - | - | global-lipids-genetics-consortium | pmid:34887591 | a35811859;a35811864;a35811869;a80057298;a101331236 | yes |
| rs11591147 | a101331236 | GCST90239659 | 34887591 | Low density lipoprotein cholesterol levels | T | verified | dbsnp:rs11591147 | down | 3e-38 | - | - | global-lipids-genetics-consortium | pmid:34887591 | a35811859;a35811864;a35811869;a80057298;a101329191 | yes |
| rs11591147 | a96224439 | GCST90092883 | 35213538 | LDL cholesterol levels | G | verified | dbsnp:rs11591147 | up | 2e-83 | - | - | uk-biobank | pmid:35213538 | - | no:allele-mismatch |
| rs11591147 | a216839734 | GCST90827842 | 39091897 | LDL cholesterol levels | T | verified | dbsnp:rs11591147 | down | 6e-81 | - | - | uk-biobank | pmid:39091897 | - | yes |
| rs10455872 | a64204762 | GCST011087 | 33115273 | Lipoprotein (a) levels | G | verified | dbsnp:rs10455872 | up | 6e-22136 | White British (UK) | 293274 (+replication) | uk-biobank | pmid:33115273 | - | yes |
| rs10455872 | a19037 | GCST001218 | 21900290 | Lp (a) levels | G | verified | dbsnp:rs10455872 | up | 5e-39 | European, type 2 diabetes cohorts | 1450 | nhs-hpfs-diabetes | pmid:21900290 | - | yes |
| rs10455872 | a80642320 | GCST012232 | 33730874 | Lipoprotein (a) levels | A | verified | dbsnp:rs10455872 | down | 4e-19380 | European+African+Asian (UK) | 348591+ | unknown | pmid:33730874 | - | no:allele-mismatch |
| rs10455872 | a214359134 | GCST90453146 | 39972214 | LPA protein levels | ? | unverified | dbsnp:rs10455872 | up | 2e-120 | - | - | unknown | pmid:39972214 | - | no:trait-mismatch |
| rs3798220 | a87278698 | GCST90019513 | 33462484 | Lipoprotein (a) levels | C | verified | dbsnp:rs3798220 | up | 2e-456 | European+African+South Asian (UK) | 272573+ | uk-biobank | pmid:33462484 | - | yes |
| rs6544713 | a47738071 | GCST008676 | 30926973 | LDL cholesterol levels | T | verified | dbsnp:rs6544713 | up | 3e-24 | multi-ancestry | up to 82522 European | unknown | pmid:30926973 | - | no:cohort-unknown |
| rs6544713 | a12280 | GCST000287 | 19060906 | LDL cholesterol | T | verified | dbsnp:rs6544713 | up | 2e-20 | European | 19840 | unknown | pmid:19060906 | - | no:cohort-unknown |
| rs6544713 | a47264660 | GCST008037 | 31217584 | Low density lipoprotein cholesterol levels | ? | unverified | dbsnp:rs6544713 | down | 2e-14 | non-European (PAGE) | - | page | pmid:31217584 | - | no:allele-mismatch |
| rs6544713 | a47266158 | GCST008045 | 31217584 | Total cholesterol levels | ? | unverified | dbsnp:rs6544713 | down | 1e-12 | non-European (PAGE) | - | page | pmid:31217584 | - | no:trait-mismatch |
| rs2282679 | a30522242 | GCST005782 | 29325163 | Serum 25-Hydroxyvitamin D levels | T | verified | dbsnp:rs2282679 | up | 4e-63 | African+Hispanic+European | 28150 | transcend | pmid:29325163 | a27438753 | yes |
| rs2282679 | a30522325 | GCST005782 | 29325163 | Serum 25-Hydroxyvitamin D levels | T | verified | dbsnp:rs2282679 | - | 4e-62 | African+Hispanic+European | 28150 | transcend | pmid:29325163 | a27438753 | no:direction-missing |
| rs2282679 | a30522310 | GCST005782 | 29325163 | Serum 25-Hydroxyvitamin D levels | T | verified | dbsnp:rs2282679 | up | 1e-6 | African+Hispanic+European | 28150 | transcend | pmid:29325163 | a27438753 | yes |
| rs2282679 | a27438753 | GCST005366 | 29343764 | Vitamin D levels (dietary vitamin D intake interaction) | T | verified | dbsnp:rs2282679 | - | 1e-187 | European | 39868+2113 | sunlight | pmid:29343764 | a30522242;a30522325;a30522310 | no:trait-mismatch |
| rs2282679 | a15179 | GCST000664 | 20418485 | Vitamin D levels | C | unverified | dbsnp:rs2282679 | down | 2e-49 | European | 4501+2221 | unknown | pmid:20418485 | - | no:allele-mismatch |
| rs2282679 | a90525434 | GCST90020244 | 34308111 | Vitamin D insufficiency | G | verified | dbsnp:rs2282679 | up | 1e-200 | European | 175977 | uk-biobank | pmid:34308111 | - | no:trait-mismatch |
| rs2282679 | a222905244 | GCST90837321 | 42509370 | 25-hydroxyvitamin D (D2+D3) in pregnancy | G | verified | dbsnp:rs2282679 | down | 3e-38 | Chinese (pregnancy) | 53285+25214 | unknown | pmid:42509370 | - | no:trait-mismatch |
| rs2282679 | a21734 | GCST001560 | 22673963 | Vitamin D levels | ? | unverified | dbsnp:rs2282679 | - | 2e-14 | European asthmatic children | 1416 | unknown | pmid:22673963 | - | no:allele-mismatch |
| rs2282679 | a15415 | GCST000697 | 20541252 | Vitamin D insufficiency | ? | unverified | dbsnp:rs2282679 | - | 2e-109 | European | 16125+17871 | unknown | pmid:20541252 | - | no:trait-mismatch |
| rs10741657 | a27362261 | GCST005367 | 29343764 | Vitamin D levels | A | verified | dbsnp:rs10741657 | up | 2e-46 | European discovery, European or unknown-ancestry replication | 79366+42757 | sunlight | pmid:29343764 | a30522333 | yes |
| rs10741657 | a27438761 | GCST005366 | 29343764 | Vitamin D levels (dietary vitamin D intake interaction) | A | verified | dbsnp:rs10741657 | - | 2e-38 | European | 39868+2113 | sunlight | pmid:29343764 | - | no:trait-mismatch |
| rs10741657 | a30522333 | GCST005782 | 29325163 | Serum 25-Hydroxyvitamin D levels | A | verified | dbsnp:rs10741657 | - | 2e-6 | African+Hispanic+European | 28150 | transcend | pmid:29325163 | a27362261;a27438761 | no:direction-missing |
| rs10741657 | a64666345 | GCST012014 | 33382404 | Serum 25-Hydroxyvitamin D levels | A | verified | dbsnp:rs10741657 | up | 3e-11 | Finnish | 3339 | finnish-health-2011 | pmid:33382404 | - | yes |
| rs10741657 | a15417 | GCST000697 | 20541252 | Vitamin D insufficiency | ? | unverified | dbsnp:rs10741657 | - | 3e-20 | European | 16125+17871 | unknown | pmid:20541252 | - | no:trait-mismatch |
| rs601338 | a228361273 | GCST90475776 | 39024449 | Other vitamin B12 deficiency anemia (PheCode 281.12) | G | verified | dbsnp:rs601338 | up | 5e-34 | multi-ancestry (US veterans) | 442192 | million-veteran-program | pmid:39024449 | - | no:trait-mismatch |
| rs6795970 | a47265313 | GCST008042 | 31217584 | PR interval | ? | unverified | dbsnp:rs6795970 | down | 1e-46 | non-European (PAGE) | - | page | pmid:31217584 | - | no:trait-mismatch |
| rs6795970 | a14399 | GCST000561 | 20062063 | Electrocardiographic traits | A | verified | dbsnp:rs6795970 | up | 1e-58 | European (Iceland) | 12670+10352 | unknown | pmid:20062063 | - | no:trait-mismatch |
| rs6795970 | a14396 | GCST000564 | 20062061 | Electrocardiographic traits | A | verified | dbsnp:rs6795970 | up | 3e-15 | Indian Asian + European | 6543+11613 | unknown | pmid:20062061 | - | no:trait-mismatch |
| rs174537 | a94377554 | GCST90060580 | 34503513 | Fatty acid(20:4)_[M-H]1- levels | C | unverified | dbsnp:rs174537 | down | 3e-20 | Pakistani (South Asian) | 5662 | promis | pmid:34503513 | - | no:trait-mismatch |
| rs174537 | a118833149 | GCST90277304 | 37907536 | Phosphatidylcholine (18:0_20:4) levels | T | verified | dbsnp:rs174537 | down | 1e-386 | Finnish | 7174 | unknown | pmid:37907536 | - | no:trait-mismatch |
| rs1801133 | a134087602 | GCST90429184 | 38626723 | Homocysteine levels | A | unverified | dbsnp:rs1801133 | up | 2e-21 | Korean | 1804 | korea4k | pmid:38626723 | - | no:orientation-unverified |
| rs1801133 | a129422187 | GCST90319530 | 37479695 | Homocysteine levels | A | unverified | dbsnp:rs1801133 | up | 6e-69 | Han Chinese ischemic stroke patients | 9947+294 | stromics | pmid:37479695 | - | no:orientation-unverified |
| rs1801133 | a34417 | GCST002087 | 23824729 | Homocysteine levels | A | unverified | dbsnp:rs1801133 | up | 4e-104 | European | 44147 | unknown | pmid:23824729 | - | no:orientation-unverified |
| rs1801133 | a14036 | GCST000367 | 20031578 | Homocysteine levels | A | unverified | dbsnp:rs1801133 | up | 8e-35 | European (white women) | 13974+840 | wghs | pmid:20031578 | - | no:orientation-unverified |
| rs1801133 | a93405495 | GCST90090974 | 34707639 | Homocysteine levels | T | unverified | dbsnp:rs1801133 | up | 1e-120 | Han Chinese | 5175+688 | unknown | pmid:34707639 | - | no:allele-mismatch |
| rs1801133 | a49910257 | GCST009171 | 23696881 | Homocysteine levels | ? | unverified | dbsnp:rs1801133 | - | 2e-11 | European (Italy) | 1208 | inchianti | pmid:23696881 | - | no:allele-mismatch |
| rs1801133 | a35667363 | GCST007578 | 30339177 | Plasma homocysteine levels | ? | unverified | dbsnp:rs1801133 | up | 1e-19 | Irish | 2232 | unknown | pmid:30339177 | - | no:allele-mismatch |
| rs10757278 | a6123 | GCST000030 | 17478679 | Myocardial infarction | G | verified | dbsnp:rs10757278 | up | 1e-20 | - | - | study-iceland-us-mi-2007 | pmid:17478679 | - | no:trait-mismatch |
| rs10757278 | a119069972 | GCST90132303 | 35915156 | Coronary artery disease | ? | unverified | dbsnp:rs10757278 | - | 6e-6 | - | - | biobank-million-veteran-2022 | pmid:35915156 | - | no:allele-mismatch |
| rs10757278 | a228194993 | GCST90480206 | 39024449 | Other aneurysm (PheCode 442) | A | verified | dbsnp:rs10757278 | - | 3e-42 | - | - | biobank-phecode-2024 | pmid:39024449 | - | no:trait-mismatch |
| rs10757278 | a228339712 | GCST90475925 | 39024449 | Hypertensive heart disease (PheCode 401.21) | A | verified | dbsnp:rs10757278 | - | 3e-11 | - | - | biobank-phecode-2024 | pmid:39024449 | - | no:trait-mismatch |
| rs2200733 | a6065 | GCST000051 | 17603472 | Atrial fibrillation/atrial flutter | T | verified | dbsnp:rs2200733 | up | 3e-41 | - | - | study-iceland-af-2007 | pmid:17603472 | - | no:trait-mismatch |
| rs2200733 | a11994 | GCST000239 | 18991354 | Stroke (ischemic) | T | verified | dbsnp:rs2200733 | up | 2e-10 | - | - | unknown | pmid:18991354 | - | no:trait-mismatch |
| rs2200733 | a13600 | GCST000446 | 19597491 | Atrial fibrillation | ? | unverified | dbsnp:rs2200733 | up | 1e-14 | - | - | study-iceland-af-2009 | pmid:19597491 | - | no:allele-mismatch |
| rs2200733 | a14859542 | GCST003257 | 26708676 | Ischemic stroke (cardioembolic) | T | verified | dbsnp:rs2200733 | up | 3e-32 | - | - | unknown | pmid:26708676 | - | no:trait-mismatch |
| rs2200733 | a93477424 | GCST90018766 | 34594039 | Medication use (beta blocking agents) | T | verified | dbsnp:rs2200733 | - | 1e-12 | - | - | unknown | pmid:34594039 | - | no:trait-mismatch |
| rs2200733 | a118824737 | GCST90137437 | 34727735 | Ischemic stroke | T | verified | dbsnp:rs2200733 | up | 5e-8 | - | - | unknown | pmid:34727735 | - | no:trait-mismatch |
| rs11209026 | a6035 | GCST000071 | 17804789 | Crohn's disease | ? | unverified | dbsnp:rs11209026 | up | 1e-8 | - | - | study-quebec-founder-cd-2007 | pmid:17804789 | - | no:allele-mismatch |
| rs11209026 | a6036 | GCST000071 | 17804789 | Crohn's disease | ? | unverified | dbsnp:rs11209026 | up | 2e-7 | - | - | study-quebec-founder-cd-2007 | pmid:17804789 | - | no:allele-mismatch |
| rs11209026 | a11322 | GCST000014 | 17447842 | Crohn's disease | ? | unverified | dbsnp:rs11209026 | up | 2e-18 | - | - | study-belgium-france-cd-2007 | pmid:17447842 | - | no:allele-mismatch |
| rs11209026 | a11629 | GCST000225 | 18758464 | Inflammatory bowel disease | ? | unverified | dbsnp:rs11209026 | up | 7e-11 | - | - | unknown | pmid:18758464 | - | no:trait-mismatch |
| rs11209026 | a12518 | GCST000311 | 19122664 | Ulcerative colitis | ? | unverified | dbsnp:rs11209026 | up | 1e-8 | - | - | unknown | pmid:19122664 | - | no:trait-mismatch |
| rs11209026 | a14217 | GCST000527 | 19915572 | Ulcerative colitis | ? | unverified | dbsnp:rs11209026 | - | 3e-10 | - | - | unknown | pmid:19915572 | - | no:trait-mismatch |
| rs11209026 | a14408 | GCST000563 | 20062062 | Ankylosing spondylitis | ? | unverified | dbsnp:rs11209026 | up | 9e-14 | - | - | unknown | pmid:20062062 | - | no:trait-mismatch |
| rs11209026 | a17176 | GCST000833 | 20953190 | Psoriasis | ? | unverified | dbsnp:rs11209026 | up | 7e-7 | - | - | unknown | pmid:20953190 | - | no:trait-mismatch |
| rs11209026 | a17530 | GCST000964 | 21297633 | Ulcerative colitis | G | verified | dbsnp:rs11209026 | up | 5e-28 | - | - | unknown | pmid:21297633 | - | no:trait-mismatch |
| rs11209026 | a18609 | GCST001149 | 21743469 | Ankylosing spondylitis | G | verified | dbsnp:rs11209026 | - | 2e-17 | - | - | unknown | pmid:21743469 | - | no:trait-mismatch |
| rs11209026 | a20696 | GCST001396 | 22293688 | Crohn's disease | ? | unverified | dbsnp:rs11209026 | up | 4e-21 | - | - | study-wtccc1-2012 | pmid:22293688 | - | no:allele-mismatch |
| rs11209026 | a23836 | GCST000879 | 21102463 | Crohn's disease | G | verified | dbsnp:rs11209026 | up | 1e-64 | discovery:european | discovery:6333/15056 | meta-cd-gwas-2010 | pmid:21102463 | a11989582;a24661 | yes |
| rs11209026 | a24661 | GCST001652 | 22936669 | Crohn's disease | G | verified | dbsnp:rs11209026 | - | 4e-14 | discovery:european | discovery:1277/1488 | study-spain-cd-2013 | pmid:22936669 | a23836 | no:direction-missing |
| rs11209026 | a10861900 | GCST002740 | 25574825 | Inflammatory skin disease | ? | unverified | dbsnp:rs11209026 | - | 2e-10 | - | - | unknown | pmid:25574825 | - | no:trait-mismatch |
| rs11209026 | a11989582 | GCST001438 | 22412388 | Crohn's disease | G | verified | dbsnp:rs11209026 | up | 1e-18 | discovery:other | discovery:737/2257 | study-ashkenazi-cd-2012 | pmid:22412388 | a23836 | yes |
| rs11209026 | a12719926 | GCST001725 | 23128233 | Inflammatory bowel disease | G | verified | dbsnp:rs11209026 | up | 8e-161 | - | - | unknown | pmid:23128233 | - | no:trait-mismatch |
| rs11209026 | a19308291 | GCST003958 | 28008999 | Inflammatory bowel disease | ? | unverified | dbsnp:rs11209026 | up | 2e-6 | - | - | unknown | pmid:28008999 | - | no:trait-mismatch |
| rs11209026 | a19308350 | GCST003958 | 28008999 | Inflammatory bowel disease | ? | unverified | dbsnp:rs11209026 | up | 2e-6 | - | - | unknown | pmid:28008999 | - | no:trait-mismatch |
| rs11209026 | a24671823 | GCST005529 | 23749187 | Ankylosing spondylitis | G | verified | dbsnp:rs11209026 | up | 2e-27 | - | - | unknown | pmid:23749187 | - | no:trait-mismatch |
| rs11209026 | a24913680 | GCST005529 | 23749187 | Ankylosing spondylitis | G | verified | dbsnp:rs11209026 | up | 6e-28 | - | - | unknown | pmid:23749187 | - | no:trait-mismatch |
| rs11209026 | a96078806 | GCST90101197 | 28240269 | Interleukin-23 receptor levels | A | verified | dbsnp:rs11209026 | - | 3e-16 | - | - | unknown | pmid:28240269 | - | no:trait-mismatch |
| rs11209026 | a165704280 | GCST90302862 | 37377963 | Rheumatoid arthritis or inflammatory bowel disease | ? | unverified | dbsnp:rs11209026 | - | 7e-21 | - | - | unknown | pmid:37377963 | - | no:trait-mismatch |
| rs11209026 | a188116226 | GCST90468121 | 39789286 | Crohns disease | A | verified | dbsnp:rs11209026 | - | 4e-18 | - | - | unknown | pmid:39789286 | - | no:trait-mismatch |
| rs11209026 | a216759872 | GCST90825977 | 41661118 | Inflammatory bowel disease (Tractor method with European ancestry) | A | verified | dbsnp:rs11209026 | down | 5e-13 | - | - | unknown | pmid:41661118 | - | no:trait-mismatch |
| rs11209026 | a216760354 | GCST90825978 | 41661118 | Crohn's disease (Tractor method with European ancestry) | A | verified | dbsnp:rs11209026 | down | 5e-11 | - | - | unknown | pmid:41661118 | - | no:trait-mismatch |
| rs11209026 | a223073388 | GCST90994001 | 42305533 | Ankylosing spondylitis | A | verified | dbsnp:rs11209026 | - | 4e-17 | - | - | unknown | pmid:42305533 | - | no:trait-mismatch |
| rs4245791 | a15389 | GCST000694 | 20529992 | Phytosterol levels | C | verified | dbsnp:rs4245791 | - | 2e-50 | - | - | unknown | pmid:20529992 | - | no:trait-mismatch |
| rs4245791 | a33811 | GCST002042 | 23726366 | LDL cholesterol | G | unverified | dbsnp:rs4245791 | - | 1e-9 | - | - | unknown | pmid:23726366 | - | no:trait-mismatch |
| rs4245791 | a17524500 | GCST003725 | 27094239 | Gallstone disease | T | verified | dbsnp:rs4245791 | up | 5e-31 | discovery:european | discovery:8720/55152 | meta-gallstone-gwas-2016 | pmid:27094239 | - | yes |
| rs4245791 | a47264566 | GCST008037 | 31217584 | Low density lipoprotein cholesterol levels | ? | unverified | dbsnp:rs4245791 | - | 8e-17 | - | - | unknown | pmid:31217584 | - | no:trait-mismatch |
| rs4245791 | a47266056 | GCST008045 | 31217584 | Total cholesterol levels | ? | unverified | dbsnp:rs4245791 | - | 2e-14 | - | - | unknown | pmid:31217584 | - | no:trait-mismatch |
| rs4245791 | a47711931 | GCST008593 | 31393916 | Low density lipoprotein cholesterol levels | ? | unverified | dbsnp:rs4245791 | - | 5e-8 | - | - | unknown | pmid:31393916 | - | no:trait-mismatch |
| rs4245791 | a55280382 | GCST009365 | 31719535 | LDL cholesterol levels x short total sleep time interaction (2df test) | ? | unverified | dbsnp:rs4245791 | - | 8e-34 | - | - | unknown | pmid:31719535 | - | no:trait-mismatch |
| rs4245791 | a80055669 | GCST006614 | 30275531 | Total cholesterol levels | T | verified | dbsnp:rs4245791 | - | 1e-72 | - | - | unknown | pmid:30275531 | - | no:trait-mismatch |
| rs4245791 | a80057482 | GCST006612 | 30275531 | LDL cholesterol | T | verified | dbsnp:rs4245791 | - | 6e-94 | - | - | unknown | pmid:30275531 | - | no:trait-mismatch |
| rs4245791 | a96142807 | GCST90092842 | 35213538 | Triglycerides to total lipids ratio in IDL | C | verified | dbsnp:rs4245791 | - | 5e-15 | - | - | unknown | pmid:35213538 | - | no:trait-mismatch |
| rs4245791 | a96149970 | GCST90092857 | 35213538 | Cholesterol to total lipids ratio in large LDL | C | verified | dbsnp:rs4245791 | - | 1e-17 | - | - | unknown | pmid:35213538 | - | no:trait-mismatch |
| rs4245791 | a96153480 | GCST90092867 | 35213538 | Triglycerides to total lipids ratio in large LDL | C | verified | dbsnp:rs4245791 | - | 7e-16 | - | - | unknown | pmid:35213538 | - | no:trait-mismatch |
| rs4245791 | a96166588 | GCST90092905 | 35213538 | Cholesterol to total lipids ratio in medium LDL | C | verified | dbsnp:rs4245791 | - | 1e-10 | - | - | unknown | pmid:35213538 | - | no:trait-mismatch |
| rs4245791 | a96169713 | GCST90092915 | 35213538 | Triglycerides to total lipids ratio in medium LDL | C | verified | dbsnp:rs4245791 | - | 2e-14 | - | - | unknown | pmid:35213538 | - | no:trait-mismatch |
| rs4245791 | a96184008 | GCST90092957 | 35213538 | Cholesterol to total lipids ratio in small LDL | C | verified | dbsnp:rs4245791 | - | 3e-13 | - | - | unknown | pmid:35213538 | - | no:trait-mismatch |
| rs4245791 | a96211858 | GCST90093029 | 35213538 | Cholesterol to total lipids ratio in very small VLDL | C | verified | dbsnp:rs4245791 | - | 9e-18 | - | - | unknown | pmid:35213538 | - | no:trait-mismatch |
| rs4245791 | a96212667 | GCST90093031 | 35213538 | Cholesteryl esters to total lipids ratio in very small VLDL | C | verified | dbsnp:rs4245791 | - | 2e-16 | - | - | unknown | pmid:35213538 | - | no:trait-mismatch |
| rs4245791 | a97300381 | GCST90104003 | 34906840 | Familial combined hyperlipidemia defined by Brunzell criteria | C | verified | dbsnp:rs4245791 | - | 1e-9 | - | - | unknown | pmid:34906840 | - | no:trait-mismatch |
| rs4245791 | a97301330 | GCST90104007 | 34906840 | Familial combined hyperlipidemia defined by Mexico criteria | C | verified | dbsnp:rs4245791 | - | 2e-7 | - | - | unknown | pmid:34906840 | - | no:trait-mismatch |
| rs4245791 | a101326476 | GCST90239655 | 34887591 | Low density lipoprotein cholesterol levels | ? | unverified | dbsnp:rs4245791 | - | 1e-488 | - | - | unknown | pmid:34887591 | - | no:trait-mismatch |
| rs4245791 | a101328700 | GCST90239656 | 34887591 | Low density lipoprotein cholesterol levels | T | verified | dbsnp:rs4245791 | - | 3e-30 | - | - | unknown | pmid:34887591 | - | no:trait-mismatch |
| rs4245791 | a101331261 | GCST90239659 | 34887591 | Low density lipoprotein cholesterol levels | T | verified | dbsnp:rs4245791 | - | 1e-21 | - | - | unknown | pmid:34887591 | - | no:trait-mismatch |
| rs4245791 | a101331661 | GCST90239661 | 34887591 | Triglyceride levels | ? | unverified | dbsnp:rs4245791 | - | 1e-9 | - | - | unknown | pmid:34887591 | - | no:trait-mismatch |
| rs4245791 | a101336887 | GCST90239667 | 34887591 | Non-HDL cholesterol levels | ? | unverified | dbsnp:rs4245791 | - | 2e-351 | - | - | unknown | pmid:34887591 | - | no:trait-mismatch |
| rs4245791 | a101341015 | GCST90239671 | 34887591 | Non-HDL cholesterol levels | T | verified | dbsnp:rs4245791 | - | 5e-15 | - | - | unknown | pmid:34887591 | - | no:trait-mismatch |
| rs4245791 | a101341480 | GCST90239673 | 34887591 | Total cholesterol levels | ? | unverified | dbsnp:rs4245791 | - | 5e-436 | - | - | unknown | pmid:34887591 | - | no:trait-mismatch |
| rs4245791 | a101344375 | GCST90239674 | 34887591 | Total cholesterol levels | T | verified | dbsnp:rs4245791 | - | 2e-26 | - | - | unknown | pmid:34887591 | - | no:trait-mismatch |
| rs4245791 | a101353892 | GCST90239677 | 34887591 | Total cholesterol levels | T | verified | dbsnp:rs4245791 | - | 3e-17 | - | - | unknown | pmid:34887591 | - | no:trait-mismatch |
| rs4245791 | a101409280 | GCST90177132 | 35995766 | Metabolite peak levels (QI15517) | T | verified | dbsnp:rs4245791 | - | 3e-17 | - | - | unknown | pmid:35995766 | - | no:trait-mismatch |
| rs4245791 | a101954476 | GCST90179147 | 36376304 | High-density lipoprotein levels (MTAG) | T | verified | dbsnp:rs4245791 | - | 6e-9 | - | - | unknown | pmid:36376304 | - | no:trait-mismatch |
| rs4245791 | a101976800 | GCST90132314 | 36474045 | Coronary artery disease | T | verified | dbsnp:rs4245791 | down | 1e-19 | - | - | unknown | pmid:36474045 | - | no:trait-mismatch |
| rs4245791 | a102682237 | GCST90244653 | 36220816 | Low density lipoprotein cholesterol levels | ? | unverified | dbsnp:rs4245791 | - | 2e-34 | - | - | unknown | pmid:36220816 | - | no:trait-mismatch |
| rs4245791 | a102682401 | GCST90244655 | 36220816 | Total cholesterol levels | ? | unverified | dbsnp:rs4245791 | - | 4e-31 | - | - | unknown | pmid:36220816 | - | no:trait-mismatch |
| rs4245791 | a106427402 | GCST90269698 | 36764567 | Cholesteryl esters to total lipids in small VLDL percentage (UKB data field 23601) | C | verified | dbsnp:rs4245791 | - | 2e-13 | - | - | unknown | pmid:36764567 | - | no:trait-mismatch |
| rs4245791 | a106432492 | GCST90269702 | 36764567 | Cholesterol to total lipids in very small VLDL percentage (UKB data field 23605) | C | verified | dbsnp:rs4245791 | - | 7e-13 | - | - | unknown | pmid:36764567 | - | no:trait-mismatch |
| rs4245791 | a106433760 | GCST90269703 | 36764567 | Cholesteryl esters to total lipids in very small VLDL percentage (UKB data field 23606) | C | verified | dbsnp:rs4245791 | - | 8e-12 | - | - | unknown | pmid:36764567 | - | no:trait-mismatch |
| rs4245791 | a106435333 | GCST90269704 | 36764567 | Free cholesterol to total lipids in very small VLDL percentage (UKB data field 23607) | C | verified | dbsnp:rs4245791 | - | 2e-13 | - | - | unknown | pmid:36764567 | - | no:trait-mismatch |
| rs4245791 | a106441556 | GCST90269710 | 36764567 | Triglycerides to total lipids in IDL percentage (UKB data field 23613) | C | verified | dbsnp:rs4245791 | - | 4e-11 | - | - | unknown | pmid:36764567 | - | no:trait-mismatch |
| rs4245791 | a106443974 | GCST90269715 | 36764567 | Triglycerides to total lipids in large LDL percentage (UKB data field 23618) | C | verified | dbsnp:rs4245791 | - | 4e-12 | - | - | unknown | pmid:36764567 | - | no:trait-mismatch |
| rs4245791 | a106444759 | GCST90269720 | 36764567 | Triglycerides to total lipids in medium LDL percentage (UKB data field 23623) | C | verified | dbsnp:rs4245791 | - | 8e-11 | - | - | unknown | pmid:36764567 | - | no:trait-mismatch |
| rs4245791 | a106445063 | GCST90269722 | 36764567 | Cholesterol to total lipids in small LDL percentage (UKB data field 23625) | C | verified | dbsnp:rs4245791 | - | 4e-11 | - | - | unknown | pmid:36764567 | - | no:trait-mismatch |
| rs4245791 | a117711254 | GCST90292529 | 37669986 | Total cholesterol levels (MTAG) | C | verified | dbsnp:rs4245791 | - | 6e-19 | - | - | unknown | pmid:37669986 | - | no:trait-mismatch |
| rs4245791 | a117970173 | GCST90296292 | 37524825 | Eicosanoid 8-iso-PGF1a, Eicosanoid 8-iso-PGF1b, Eicosanoid PGF1beta a levels | ? | unverified | dbsnp:rs4245791 | - | 5e-13 | - | - | unknown | pmid:37524825 | - | no:trait-mismatch |
| rs4245791 | a118831969 | GCST90277248 | 37907536 | Sterol ester (27:1/20:2) levels | C | verified | dbsnp:rs4245791 | - | 9e-32 | - | - | unknown | pmid:37907536 | - | no:trait-mismatch |
| rs4245791 | a119623833 | GCST90299945 | 37253714 | Metabolite levels (campesterol; Campesterol) | T | verified | dbsnp:rs4245791 | - | 3e-27 | - | - | unknown | pmid:37253714 | - | no:trait-mismatch |
| rs4245791 | a133851301 | GCST90301957 | 38448586 | Esterified cholesterol levels | T | verified | dbsnp:rs4245791 | - | 3e-34 | - | - | unknown | pmid:38448586 | - | no:trait-mismatch |
| rs4245791 | a133851557 | GCST90301958 | 38448586 | Estimated description of fatty acid chain length not actual carbon number | T | verified | dbsnp:rs4245791 | - | 5e-12 | - | - | unknown | pmid:38448586 | - | no:trait-mismatch |
| rs4245791 | a133855244 | GCST90301978 | 38448586 | Cholesteryl esters to total lipids ratio in IDL | T | verified | dbsnp:rs4245791 | - | 5e-16 | - | - | unknown | pmid:38448586 | - | no:trait-mismatch |
| rs4245791 | a133857972 | GCST90301991 | 38448586 | Total cholesterol levels in LDL | T | verified | dbsnp:rs4245791 | - | 2e-42 | - | - | unknown | pmid:38448586 | - | no:trait-mismatch |
| rs4245791 | a133861483 | GCST90302007 | 38448586 | Total cholesterol in large LDL | T | verified | dbsnp:rs4245791 | - | 5e-43 | - | - | unknown | pmid:38448586 | - | no:trait-mismatch |
| rs4245791 | a133861744 | GCST90302008 | 38448586 | Total cholesterol to total lipids ratio in large LDL | T | verified | dbsnp:rs4245791 | - | 4e-35 | - | - | unknown | pmid:38448586 | - | no:trait-mismatch |
| rs4245791 | a133861980 | GCST90302009 | 38448586 | Cholesterol esters in large LDL | T | verified | dbsnp:rs4245791 | - | 1e-42 | - | - | unknown | pmid:38448586 | - | no:trait-mismatch |
| rs4245791 | a133863009 | GCST90302013 | 38448586 | Total lipids in large LDL | T | verified | dbsnp:rs4245791 | - | 4e-41 | - | - | unknown | pmid:38448586 | - | no:trait-mismatch |
| rs4245791 | a133863285 | GCST90302014 | 38448586 | Concentration of large LDL particles | T | verified | dbsnp:rs4245791 | - | 6e-40 | - | - | unknown | pmid:38448586 | - | no:trait-mismatch |
| rs4245791 | a133863827 | GCST90302016 | 38448586 | Phospholipids to total lipids ratio in large LDL | T | verified | dbsnp:rs4245791 | - | 1e-43 | - | - | unknown | pmid:38448586 | - | no:trait-mismatch |
| rs4245791 | a133864334 | GCST90302018 | 38448586 | Triglycerides to total lipids ratio in large LDL | T | verified | dbsnp:rs4245791 | - | 2e-13 | - | - | unknown | pmid:38448586 | - | no:trait-mismatch |
| rs4245791 | a133866723 | GCST90302032 | 38448586 | Total cholesterol to total lipids ratio in medium HDL | T | verified | dbsnp:rs4245791 | - | 1e-10 | - | - | unknown | pmid:38448586 | - | no:trait-mismatch |
| rs4245791 | a133867095 | GCST90302034 | 38448586 | Cholesteryl esters to total lipids ratio in medium HDL | T | verified | dbsnp:rs4245791 | - | 6e-13 | - | - | unknown | pmid:38448586 | - | no:trait-mismatch |
| rs4245791 | a133868096 | GCST90302040 | 38448586 | Phospholipids to total lipids ratio in medium HDL | T | verified | dbsnp:rs4245791 | - | 1e-12 | - | - | unknown | pmid:38448586 | - | no:trait-mismatch |
| rs4245791 | a133868669 | GCST90302043 | 38448586 | Total cholesterol in medium LDL | T | verified | dbsnp:rs4245791 | - | 6e-40 | - | - | unknown | pmid:38448586 | - | no:trait-mismatch |
| rs4245791 | a133868930 | GCST90302044 | 38448586 | Total cholesterol to total lipids ratio in medium LDL | T | verified | dbsnp:rs4245791 | - | 3e-27 | - | - | unknown | pmid:38448586 | - | no:trait-mismatch |
| rs4245791 | a133869156 | GCST90302045 | 38448586 | Cholesterol esters in medium LDL | T | verified | dbsnp:rs4245791 | - | 1e-38 | - | - | unknown | pmid:38448586 | - | no:trait-mismatch |
| rs4245791 | a133869638 | GCST90302047 | 38448586 | Free cholesterol in medium LDL | T | verified | dbsnp:rs4245791 | - | 7e-42 | - | - | unknown | pmid:38448586 | - | no:trait-mismatch |
| rs4245791 | a133870170 | GCST90302049 | 38448586 | Total lipid levels in medium LDL | T | verified | dbsnp:rs4245791 | - | 6e-39 | - | - | unknown | pmid:38448586 | - | no:trait-mismatch |
| rs4245791 | a133870993 | GCST90302052 | 38448586 | Phospholipids to total lipids ratio in medium LDL | T | verified | dbsnp:rs4245791 | - | 3e-31 | - | - | unknown | pmid:38448586 | - | no:trait-mismatch |
| rs4245791 | a133876560 | GCST90302080 | 38448586 | Total cholesterol to total lipids ratio in small HDL | T | verified | dbsnp:rs4245791 | - | 2e-15 | - | - | unknown | pmid:38448586 | - | no:trait-mismatch |
| rs4245791 | a133876942 | GCST90302082 | 38448586 | Cholesteryl esters to total lipids ratio in small HDL | T | verified | dbsnp:rs4245791 | - | 2e-15 | - | - | unknown | pmid:38448586 | - | no:trait-mismatch |
| rs4245791 | a133877652 | GCST90302087 | 38448586 | Phospholipids in small HDL | T | verified | dbsnp:rs4245791 | - | 1e-16 | - | - | unknown | pmid:38448586 | - | no:trait-mismatch |
| rs4245791 | a133877818 | GCST90302088 | 38448586 | Phospholipids to total lipids ratio in small HDL | T | verified | dbsnp:rs4245791 | - | 7e-23 | - | - | unknown | pmid:38448586 | - | no:trait-mismatch |
| rs4245791 | a133878526 | GCST90302091 | 38448586 | Total Cholesterol in small LDL | T | verified | dbsnp:rs4245791 | - | 1e-40 | - | - | unknown | pmid:38448586 | - | no:trait-mismatch |
| rs4245791 | a133878787 | GCST90302092 | 38448586 | Total cholesterol to total lipids ratio in small LDL | T | verified | dbsnp:rs4245791 | - | 5e-30 | - | - | unknown | pmid:38448586 | - | no:trait-mismatch |
| rs4245791 | a133879048 | GCST90302093 | 38448586 | Cholesterol esters in small LDL | T | verified | dbsnp:rs4245791 | - | 3e-39 | - | - | unknown | pmid:38448586 | - | no:trait-mismatch |
| rs4245791 | a133879304 | GCST90302094 | 38448586 | Cholesteryl esters to total lipids ratio in small LDL | T | verified | dbsnp:rs4245791 | - | 7e-29 | - | - | unknown | pmid:38448586 | - | no:trait-mismatch |
| rs4245791 | a133879550 | GCST90302095 | 38448586 | Free cholesterol in small LDL | T | verified | dbsnp:rs4245791 | - | 6e-41 | - | - | unknown | pmid:38448586 | - | no:trait-mismatch |
| rs4245791 | a133880092 | GCST90302097 | 38448586 | Total lipids in small LDL | T | verified | dbsnp:rs4245791 | - | 7e-39 | - | - | unknown | pmid:38448586 | - | no:trait-mismatch |
| rs4245791 | a133880910 | GCST90302100 | 38448586 | Phospholipids to total lipids ratio in small LDL | T | verified | dbsnp:rs4245791 | - | 3e-35 | - | - | unknown | pmid:38448586 | - | no:trait-mismatch |
| rs4245791 | a136013663 | GCST90309350 | 38965376 | Coronary artery disease (confirmatory factor analysis Factor 16) | ? | unverified | dbsnp:rs4245791 | - | 2e-16 | - | - | unknown | pmid:38965376 | - | no:trait-mismatch |
| rs4245791 | a165688904 | GCST90528077 | 40210677 | Low density lipoprotein cholesterol levels | C | verified | dbsnp:rs4245791 | - | 2e-27 | - | - | unknown | pmid:40210677 | - | no:trait-mismatch |
| rs4245791 | a165689027 | GCST90528078 | 40210677 | Total cholesterol levels | C | verified | dbsnp:rs4245791 | - | 1e-18 | - | - | unknown | pmid:40210677 | - | no:trait-mismatch |
| rs4245791 | a188006921 | GCST90570653 | 40537477 | LDL x depression interaction (2df test) | T | verified | dbsnp:rs4245791 | - | 3e-11 | - | - | unknown | pmid:40537477 | - | no:trait-mismatch |
| rs4245791 | a188008215 | GCST90570687 | 40537477 | LDL x depression interaction (2df test) | T | verified | dbsnp:rs4245791 | - | 1e-9 | - | - | unknown | pmid:40537477 | - | no:trait-mismatch |
| rs4245791 | a188009419 | GCST90570705 | 40537477 | LDL x low social support interaction (2df test) | T | verified | dbsnp:rs4245791 | - | 1e-29 | - | - | unknown | pmid:40537477 | - | no:trait-mismatch |
| rs4245791 | a189843862 | GCST90454489 | 40307439 | Triglyceride percentage of total lipids in intermediate-density lipoprotein | C | verified | dbsnp:rs4245791 | - | 2e-16 | - | - | unknown | pmid:40307439 | - | no:trait-mismatch |
| rs4245791 | a214467467 | GCST90432175 | 38072966 | Myocardial infarction | ? | unverified | dbsnp:rs4245791 | up | 2e-7 | - | - | unknown | pmid:38072966 | - | no:trait-mismatch |
| rs4245791 | a215487444 | GCST90501143 | 41044249 | Phospholipids to Total Lipids in Large HDL percentage | T | verified | dbsnp:rs4245791 | - | 9e-29 | - | - | unknown | pmid:41044249 | - | no:trait-mismatch |
| rs4245791 | a215490843 | GCST90501147 | 41044249 | Cholesterol to Total Lipids in Large LDL percentage | T | verified | dbsnp:rs4245791 | - | 5e-27 | - | - | unknown | pmid:41044249 | - | no:trait-mismatch |
| rs4245791 | a215492933 | GCST90501151 | 41044249 | Free Cholesterol to Total Lipids in Large LDL percentage | T | verified | dbsnp:rs4245791 | - | 9e-13 | - | - | unknown | pmid:41044249 | - | no:trait-mismatch |
| rs4245791 | a215594922 | GCST90501319 | 41044249 | Cholesterol to Total Lipids in Very Small VLDL percentage | T | verified | dbsnp:rs4245791 | - | 5e-29 | - | - | unknown | pmid:41044249 | - | no:trait-mismatch |
| rs4245791 | a215596239 | GCST90501321 | 41044249 | Cholesteryl Esters to Total Lipids in Very Small VLDL percentage | T | verified | dbsnp:rs4245791 | - | 8e-26 | - | - | unknown | pmid:41044249 | - | no:trait-mismatch |
| rs4245791 | a215600202 | GCST90501329 | 41044249 | Triglycerides to Total Lipids in Very Small VLDL percentage | T | verified | dbsnp:rs4245791 | - | 1e-32 | - | - | unknown | pmid:41044249 | - | no:trait-mismatch |
| rs4245791 | a216822528 | GCST90827792 | 39091897 | Triglycerides to Total Lipids in IDL percentage | C | verified | dbsnp:rs4245791 | - | 4e-9 | - | - | unknown | pmid:39091897 | - | no:trait-mismatch |
| rs4245791 | a216834742 | GCST90827823 | 39091897 | Triglycerides to Total Lipids in Large LDL percentage | C | verified | dbsnp:rs4245791 | - | 7e-10 | - | - | unknown | pmid:39091897 | - | no:trait-mismatch |
| rs4245791 | a216840067 | GCST90827843 | 39091897 | Cholesterol to Total Lipids in LDL percentage | C | verified | dbsnp:rs4245791 | - | 4e-11 | - | - | unknown | pmid:39091897 | - | no:trait-mismatch |
| rs4245791 | a216843595 | GCST90827857 | 39091897 | Triglycerides to Total Lipids in LDL percentage | C | verified | dbsnp:rs4245791 | - | 9e-9 | - | - | unknown | pmid:39091897 | - | no:trait-mismatch |
| rs4245791 | a216851810 | GCST90827888 | 39091897 | Triglycerides to Total Lipids in Medium LDL percentage | C | verified | dbsnp:rs4245791 | - | 3e-9 | - | - | unknown | pmid:39091897 | - | no:trait-mismatch |
| rs4245791 | a216868503 | GCST90827938 | 39091897 | Cholesterol to Total Lipids in Small LDL percentage | C | verified | dbsnp:rs4245791 | - | 1e-9 | - | - | unknown | pmid:39091897 | - | no:trait-mismatch |
| rs4245791 | a216897586 | GCST90828038 | 39091897 | Cholesterol to Total Lipids in Very Small VLDL percentage | C | verified | dbsnp:rs4245791 | - | 2e-11 | - | - | unknown | pmid:39091897 | - | no:trait-mismatch |
| rs4245791 | a216898194 | GCST90828040 | 39091897 | Cholesteryl Esters to Total Lipids in Very Small VLDL percentage | C | verified | dbsnp:rs4245791 | - | 3e-10 | - | - | unknown | pmid:39091897 | - | no:trait-mismatch |
| rs4245791 | a216899485 | GCST90828044 | 39091897 | Free Cholesterol to Total Lipids in Very Small VLDL percentage | C | verified | dbsnp:rs4245791 | - | 3e-13 | - | - | unknown | pmid:39091897 | - | no:trait-mismatch |
| rs4245791 | a228172975 | GCST90479660 | 39024449 | low density lipoprotein cholesterol (LDLC, maximum, inv-norm transformed) | C | verified | dbsnp:rs4245791 | - | 5e-87 | - | - | unknown | pmid:39024449 | - | no:trait-mismatch |
| rs4245791 | a228175086 | GCST90479661 | 39024449 | low density lipoprotein cholesterol (LDLC, mean, inv-norm transformed) | C | verified | dbsnp:rs4245791 | - | 8e-71 | - | - | unknown | pmid:39024449 | - | no:trait-mismatch |
| rs4245791 | a228176416 | GCST90479547 | 39024449 | High cholesterol | C | verified | dbsnp:rs4245791 | - | 8e-59 | - | - | unknown | pmid:39024449 | - | no:trait-mismatch |
| rs4245791 | a228177837 | GCST90479662 | 39024449 | low density lipoprotein cholesterol (LDLC, minimum, inv-norm transformed) | C | verified | dbsnp:rs4245791 | - | 1e-39 | - | - | unknown | pmid:39024449 | - | no:trait-mismatch |
| rs4245791 | a228188186 | GCST90480133 | 39024449 | Other chronic ischemic heart disease, unspecified (PheCode 411.8) | C | verified | dbsnp:rs4245791 | - | 6e-12 | - | - | unknown | pmid:39024449 | - | no:trait-mismatch |
| rs4245791 | a228222795 | GCST90480714 | 39024449 | total cholesterol (maximum, inv-norm transformed) | C | verified | dbsnp:rs4245791 | - | 6e-78 | - | - | unknown | pmid:39024449 | - | no:trait-mismatch |
| rs4245791 | a228225134 | GCST90480715 | 39024449 | total cholesterol (mean, inv-norm transformed) | C | verified | dbsnp:rs4245791 | - | 5e-66 | - | - | unknown | pmid:39024449 | - | no:trait-mismatch |
| rs4245791 | a228227157 | GCST90480716 | 39024449 | total cholesterol (minimum, inv-norm transformed) | C | verified | dbsnp:rs4245791 | - | 2e-39 | - | - | unknown | pmid:39024449 | - | no:trait-mismatch |
| rs4245791 | a228256032 | GCST90475411 | 39024449 | low density lipoprotein cholesterol (LDLC, maximum, inv-norm transformed) | C | verified | dbsnp:rs4245791 | - | 6e-25 | - | - | unknown | pmid:39024449 | - | no:trait-mismatch |
| rs4245791 | a228257532 | GCST90475415 | 39024449 | low density lipoprotein cholesterol (LDLC, mean, inv-norm transformed) | C | verified | dbsnp:rs4245791 | - | 2e-22 | - | - | unknown | pmid:39024449 | - | no:trait-mismatch |
| rs4245791 | a228268519 | GCST90475714 | 39024449 | Disorders of lipid metabolism (PheCode 272) | C | verified | dbsnp:rs4245791 | - | 3e-19 | - | - | unknown | pmid:39024449 | - | no:trait-mismatch |
| rs4245791 | a228272326 | GCST90475717 | 39024449 | Hyperlipidemia (PheCode 272.1) | C | verified | dbsnp:rs4245791 | - | 3e-19 | - | - | unknown | pmid:39024449 | - | no:trait-mismatch |
| rs4245791 | a228302462 | GCST90479927 | 39024449 | Hyperlipidemia (PheCode 272.1) | C | verified | dbsnp:rs4245791 | - | 7e-63 | - | - | unknown | pmid:39024449 | - | no:trait-mismatch |
| rs4245791 | a228360852 | GCST90476419 | 39024449 | total cholesterol (maximum, inv-norm transformed) | C | verified | dbsnp:rs4245791 | - | 1e-20 | - | - | unknown | pmid:39024449 | - | no:trait-mismatch |
| rs4245791 | a228366976 | GCST90476423 | 39024449 | total cholesterol (mean, inv-norm transformed) | C | verified | dbsnp:rs4245791 | - | 4e-19 | - | - | unknown | pmid:39024449 | - | no:trait-mismatch |
| rs12913832 | a15409 | GCST000685 | 20463881 | Eye color traits | ? | unverified | dbsnp:rs12913832 | - | 1e-300 | - | - | unknown | pmid:20463881 | - | no:trait-mismatch |
| rs12913832 | a15590 | GCST000710 | 20585627 | Eye color | A | verified | dbsnp:rs12913832 | up | 1e-300 | - | - | unknown | pmid:20585627 | - | no:cohort-unknown |
| rs12913832 | a15595 | GCST000710 | 20585627 | Eye color | A | verified | dbsnp:rs12913832 | - | 3e-52 | - | - | unknown | pmid:20585627 | - | no:direction-missing |
| rs12913832 | a34051 | GCST001929 | 23548203 | Eye color | A | verified | dbsnp:rs12913832 | up | 1e-177 | - | - | unknown | pmid:23548203 | - | no:cohort-unknown |
| rs12913832 | a34069 | GCST001929 | 23548203 | Eye color | G | unverified | dbsnp:rs12913832 | down | 1e-158 | - | - | unknown | pmid:23548203 | - | no:allele-mismatch |
| rs12913832 | a37790206 | GCST007457 | 30664655 | Eye color (saturation) | ? | unverified | dbsnp:rs12913832 | - | 6e-7 | - | - | unknown | pmid:30664655 | - | no:trait-mismatch |
| rs12913832 | a37790245 | GCST007453 | 30664655 | Eye color | ? | unverified | dbsnp:rs12913832 | - | 1e-200 | - | - | unknown | pmid:30664655 | - | no:allele-mismatch |
| rs12913832 | a37790315 | GCST007455 | 30664655 | Eye color (brightness) | ? | unverified | dbsnp:rs12913832 | - | 1e-200 | - | - | unknown | pmid:30664655 | - | no:trait-mismatch |
| rs12913832 | a37790344 | GCST007456 | 30664655 | Eye color (hue) | ? | unverified | dbsnp:rs12913832 | - | 1e-92 | - | - | unknown | pmid:30664655 | - | no:trait-mismatch |
| rs1800407 | a37790198 | GCST007457 | 30664655 | Eye color (saturation) | ? | unverified | dbsnp:rs1800407 | - | 1e-7 | - | - | unknown | pmid:30664655 | - | no:trait-mismatch |
| rs1800407 | a37790261 | GCST007453 | 30664655 | Eye color | ? | unverified | dbsnp:rs1800407 | - | 6e-17 | - | - | unknown | pmid:30664655 | - | no:allele-mismatch |
| rs1800407 | a37790335 | GCST007455 | 30664655 | Eye color (brightness) | ? | unverified | dbsnp:rs1800407 | - | 1e-19 | - | - | unknown | pmid:30664655 | - | no:trait-mismatch |
| rs1800407 | a37790340 | GCST007456 | 30664655 | Eye color (hue) | ? | unverified | dbsnp:rs1800407 | - | 5e-6 | - | - | unknown | pmid:30664655 | - | no:trait-mismatch |
| rs1805007 | a11763 | GCST000115 | 17952075 | Red vs non-red hair color | T | unverified | dbsnp:rs1805007 | - | 2e-142 | - | - | unknown | pmid:17952075 | - | no:trait-mismatch |
| rs1805007 | a104178444 | GCST90255681 | 36672889 | Red vs non-red hair color | T | unverified | dbsnp:rs1805007 | up | 4e-27 | - | - | gcat | pmid:36672889 | - | no:trait-mismatch |
| rs671 | a227838466 | GCST90444449 | 37875790 | Alcohol flushing | A | verified | dbsnp:rs671 | up | 1e-507 | East Asian discovery, East Asian replication | 13456+1560 | ckb | pmid:37875790 | - | yes |
| rs1426654 | a27275252 | GCST005188 | 29195075 | Skin pigmentation | ? | unverified | dbsnp:rs1426654 | down | 1e-8 | - | - | unknown | pmid:29195075 | - | no:allele-mismatch |
| rs1426654 | a37790106 | GCST007452 | 30664655 | Skin pigmentation | ? | unverified | dbsnp:rs1426654 | - | 2e-130 | - | - | unknown | pmid:30664655 | - | no:allele-mismatch |
| rs1426654 | a47462287 | GCST008519 | 31315583 | Skin pigmentation | G | unverified | dbsnp:rs1426654 | up | 6e-39 | - | - | unknown | pmid:31315583 | - | no:allele-mismatch |
| rs1426654 | a47687928 | GCST008518 | 31315583 | Skin pigmentation | ? | unverified | dbsnp:rs1426654 | up | 3e-7 | - | - | unknown | pmid:31315583 | - | no:allele-mismatch |
| rs1426654 | a95937934 | GCST90100219 | 34570997 | Skin pigmentation | A | unverified | dbsnp:rs1426654 | up | 5e-10 | - | - | unknown | pmid:34570997 | - | no:allele-mismatch |
| rs16891982 | a5948 | GCST000114 | 17999355 | Skin pigmentation | C | unverified | dbsnp:rs16891982 | - | 3e-11 | - | - | unknown | pmid:17999355 | - | no:allele-mismatch |
| rs16891982 | a21412795 | GCST004219 | 28300201 | Skin pigmentation | G | unverified | dbsnp:rs16891982 | down | 1e-9 | - | - | unknown | pmid:28300201 | - | no:allele-mismatch |
| rs16891982 | a37790066 | GCST007452 | 30664655 | Skin pigmentation | ? | unverified | dbsnp:rs16891982 | - | 1e-117 | - | - | unknown | pmid:30664655 | - | no:allele-mismatch |
| rs16891982 | a41334254 | GCST007488 | 30166351 | Skin pigmentation traits | ? | unverified | dbsnp:rs16891982 | up | 9e-92 | - | - | unknown | pmid:30166351 | - | no:trait-mismatch |
| rs16891982 | a41334320 | GCST007488 | 30166351 | Skin pigmentation traits | ? | unverified | dbsnp:rs16891982 | up | 1e-122 | - | - | unknown | pmid:30166351 | - | no:trait-mismatch |
| rs16891982 | a41334340 | GCST007488 | 30166351 | Skin pigmentation traits | ? | unverified | dbsnp:rs16891982 | up | 7e-128 | - | - | unknown | pmid:30166351 | - | no:trait-mismatch |
| rs16891982 | a41334372 | GCST007488 | 30166351 | Skin pigmentation traits | ? | unverified | dbsnp:rs16891982 | down | 2e-130 | - | - | unknown | pmid:30166351 | - | no:trait-mismatch |
| rs16891982 | a41334382 | GCST007488 | 30166351 | Skin pigmentation traits | ? | unverified | dbsnp:rs16891982 | down | 2e-36 | - | - | unknown | pmid:30166351 | - | no:trait-mismatch |
| rs16891982 | a41334397 | GCST007488 | 30166351 | Skin pigmentation traits | ? | unverified | dbsnp:rs16891982 | down | 2e-48 | - | - | unknown | pmid:30166351 | - | no:trait-mismatch |
| rs16891982 | a41334417 | GCST007488 | 30166351 | Skin pigmentation traits | ? | unverified | dbsnp:rs16891982 | up | 4e-55 | - | - | unknown | pmid:30166351 | - | no:trait-mismatch |
| rs16891982 | a41334442 | GCST007488 | 30166351 | Skin pigmentation traits | ? | unverified | dbsnp:rs16891982 | up | 6e-55 | - | - | unknown | pmid:30166351 | - | no:trait-mismatch |
| rs16891982 | a47462263 | GCST008519 | 31315583 | Skin pigmentation | C | unverified | dbsnp:rs16891982 | down | 2e-23 | - | - | unknown | pmid:31315583 | - | no:allele-mismatch |
| rs16891982 | a104180521 | GCST90255689 | 36672889 | Skin color (Fitzpatrick scale) | C | unverified | dbsnp:rs16891982 | up | 1e-111 | - | - | gcat | pmid:36672889 | - | no:trait-mismatch |
| rs16891982 | a104180921 | GCST90255690 | 36672889 | Skin color | C | unverified | dbsnp:rs16891982 | down | 1e-140 | - | - | gcat | pmid:36672889 | - | no:allele-mismatch |
| rs16891982 | a134454558 | GCST90448682 | 37963177 | 25-hydroxyvitamin D levels (skin colour stratified) | C | unverified | dbsnp:rs16891982 | down | 7e-30 | - | - | ukb | pmid:37963177 | - | no:trait-mismatch |
| rs1042602 | a11754 | GCST000119 | 17952075 | Freckles | C | verified | dbsnp:rs1042602 | - | 2e-11 | - | - | unknown | pmid:17952075 | - | no:direction-missing |

Cell grammar: `orientation` is `verified` or `unverified`; `direction` is `up`,
`down` or `-`; `orientation source` and `cohort source` are typed ids or `-`;
`cohort id` is lower-case letters, digits and hyphens, or `unknown`;
`overlap with` is `-` or row ids separated by `;`; `counted` is `yes` or
`no:<drop code>`. The row kind is derived: a `GCST` accession is an association
row; `-` with a PMID is a functional row.

### T5 Pack inventory table

Copied by the curator from the frozen pack index; ids are public identifiers.

| rsID | ClinVar VariationIDs in pack (all assemblies) | pack file index id |
|---|---|---|
| rs334 | 15175;15333 | dbsnp:rs334;clinvar:vcv:15175;clinvar:vcv:15333;clinvar:rcv:RCV000016574;genereviews:NBK1377;medgen:C0002895;manifest:n0d-dbsnp-rs334;manifest:n0d-alleles;gnomad:11-5248232-T-A |
| rs33930165 | 15126;15243;869230 | dbsnp:rs33930165;clinvar:vcv:15126;clinvar:vcv:15243;clinvar:vcv:869230;clinvar:rcv:RCV000016284;manifest:n0d-dbsnp-rs33930165;manifest:n0d-alleles |
| rs113993960 | 7105 | dbsnp:rs113993960;clinvar:vcv:7105;clinvar:rcv:RCV000007523;genereviews:NBK1250;medgen:C0010674;manifest:n0d-dbsnp-rs113993960;manifest:n0d-alleles;gnomad:7-117199644-ATCT-A |
| rs1800562 | 9 | dbsnp:rs1800562;clinvar:vcv:9;genereviews:NBK1440;medgen:C3469186;clinvar:rcv:RCV000000019;manifest:n0d-dbsnp-rs1800562;manifest:n0d-alleles |
| rs1799945 | 10 | dbsnp:rs1799945;clinvar:vcv:10;genereviews:NBK1440;medgen:C3469186;clinvar:rcv:RCV000394716;manifest:n0d-dbsnp-rs1799945;manifest:n0d-alleles;gnomad:6-26091179-C-G |
| rs6025 | 642;226007 | dbsnp:rs6025;clinvar:vcv:642;clinvar:vcv:226007;genereviews:NBK1368;clinvar:rcv:RCV000454249;manifest:n0d-dbsnp-rs6025;manifest:n0d-alleles |
| rs1799963 | 13310 | dbsnp:rs1799963;clinvar:vcv:13310;genereviews:NBK1148;clinvar:rcv:RCV005419865;manifest:n0d-dbsnp-rs1799963;manifest:n0d-alleles |
| rs1050828 | - | dbsnp:rs1050828;manifest:n0d-dbsnp-rs1050828;manifest:n0d-alleles |
| rs28929474 | 17967;1492979 | dbsnp:rs28929474;clinvar:vcv:17967;clinvar:vcv:1492979;genereviews:NBK1519;medgen:C0221757;clinvar:rcv:RCV000148877;manifest:n0d-dbsnp-rs28929474;manifest:n0d-alleles;gnomad:14-94844947-C-T;guideline:serpina1-alpha1-foundation-2016 |
| rs12913832 | 4745 | dbsnp:rs12913832;clinvar:vcv:4745;manifest:n0d-dbsnp-rs12913832;manifest:n0d-alleles;gwas:GCST000685;gwas:GCST000710;gwas:GCST001929;gwas:GCST007457;gwas:GCST007453;gwas:GCST007455;gwas:GCST007456;pmid:20463881;pmid:20585627;pmid:23548203;pmid:30664655 |
| rs1805007 | 14312 | dbsnp:rs1805007;clinvar:vcv:14312;manifest:n0d-dbsnp-rs1805007;manifest:n0d-alleles;gwas:GCST000115;gwas:GCST90255681;pmid:17952075;pmid:36672889 |
| rs1805008 | 14310 | dbsnp:rs1805008;clinvar:vcv:14310;manifest:n0d-dbsnp-rs1805008;manifest:n0d-alleles |
| rs17822931 | 3558 | dbsnp:rs17822931;clinvar:vcv:3558;manifest:n0d-dbsnp-rs17822931;manifest:n0d-alleles |
| rs4988235 | 7685 | dbsnp:rs4988235;clinvar:vcv:7685;manifest:n0d-dbsnp-rs4988235;manifest:n0d-alleles |
| rs671 | 18390 | dbsnp:rs671;clinvar:vcv:18390;manifest:n0d-dbsnp-rs671;manifest:n0d-alleles;gwas:GCST90444449;pmid:37875790 |
| rs1229984 | 18182 | dbsnp:rs1229984;clinvar:vcv:18182;manifest:n0d-dbsnp-rs1229984;manifest:n0d-alleles |
| rs762551 | 511079 | dbsnp:rs762551;clinvar:vcv:511079;manifest:n0d-dbsnp-rs762551;manifest:n0d-alleles |
| rs72921001 | - | dbsnp:rs72921001;manifest:n0d-dbsnp-rs72921001;manifest:n0d-alleles |
| rs1426654 | 1487;263273 | dbsnp:rs1426654;clinvar:vcv:1487;clinvar:vcv:263273;manifest:n0d-dbsnp-rs1426654;manifest:n0d-alleles;gwas:GCST005188;gwas:GCST007452;gwas:GCST008519;gwas:GCST008518;gwas:GCST90100219;pmid:29195075;pmid:30664655;pmid:31315583;pmid:34570997 |
| rs16891982 | 4505;197829 | dbsnp:rs16891982;clinvar:vcv:4505;clinvar:vcv:197829;manifest:n0d-dbsnp-rs16891982;manifest:n0d-alleles;gwas:GCST000114;gwas:GCST004219;gwas:GCST007452;gwas:GCST007488;gwas:GCST008519;gwas:GCST90255689;gwas:GCST90255690;gwas:GCST90448682;pmid:17999355;pmid:28300201;pmid:30664655;pmid:30166351;pmid:31315583;pmid:36672889;pmid:37963177 |
| rs1800407 | 963 | dbsnp:rs1800407;clinvar:vcv:963;manifest:n0d-dbsnp-rs1800407;manifest:n0d-alleles;gwas:GCST007457;gwas:GCST007453;gwas:GCST007455;gwas:GCST007456;pmid:30664655 |
| rs1042602 | 3778 | dbsnp:rs1042602;clinvar:vcv:3778;manifest:n0d-dbsnp-rs1042602;manifest:n0d-alleles;gwas:GCST000119;pmid:17952075 |
| rs6152 | - | dbsnp:rs6152;manifest:n0d-dbsnp-rs6152;manifest:n0d-alleles |
| rs61752717 | 2538;97487 | dbsnp:rs61752717;clinvar:vcv:2538;clinvar:vcv:97487;clinvar:rcv:RCV000002647;medgen:C0031069 |
| rs28940579 | 2540;2011491;2637664 | dbsnp:rs28940579;clinvar:vcv:2011491;clinvar:vcv:2540;clinvar:vcv:2637664;clinvar:rcv:RCV000002649;medgen:C0031069 |
| rs28940578 | 2539 | dbsnp:rs28940578;clinvar:vcv:2539;clinvar:rcv:RCV000002648;medgen:C0031069 |
| rs104895097 | 2549 | dbsnp:rs104895097;clinvar:vcv:2549;clinvar:rcv:RCV000002658;medgen:C0031069 |
| rs28940580 | 2550;36507;234365 | dbsnp:rs28940580;clinvar:vcv:2550;clinvar:vcv:36507;clinvar:vcv:234365;clinvar:rcv:RCV000002659;medgen:C0031069 |
| rs104895085 | 2553 | dbsnp:rs104895085;clinvar:vcv:2553;clinvar:rcv:RCV000002662;medgen:C0031069 |
| rs1799807 | 13215 | dbsnp:rs1799807;clinvar:vcv:13215;clinvar:rcv:RCV000277104;medgen:C1283400 |
| rs121908529 | 40166;2710435 | dbsnp:rs121908529;clinvar:vcv:40166;clinvar:vcv:2710435;clinvar:rcv:RCV000032681;medgen:C0268164 |
| rs185803104 | 204285 | dbsnp:rs185803104;clinvar:vcv:204285;clinvar:rcv:RCV000186492;medgen:C3150878 |
| rs180177314 | 204235 | dbsnp:rs180177314;clinvar:vcv:204235;clinvar:rcv:RCV000186442;medgen:C0268165 |
| rs11591147 | 2878 | clinvar:vcv:2878;dbsnp:rs11591147;gwas:GCST000134;gwas:GCST002898;gwas:GCST006612;gwas:GCST007141;gwas:GCST008077;gwas:GCST008676;gwas:GCST010245;gwas:GCST90018961;gwas:GCST90019512;gwas:GCST90092883;gwas:GCST90239658;gwas:GCST90239659;gwas:GCST90827842;pmid:18193044;pmid:25961943;pmid:29507422;pmid:30275531;pmid:30698716;pmid:30926973;pmid:32203549;pmid:33462484;pmid:34594039;pmid:34887591;pmid:35213538;pmid:39091897 |
| rs10455872 | - | dbsnp:rs10455872;gwas:GCST011087;pmid:33115273;gwas:GCST001218;pmid:21900290;gwas:GCST012232;pmid:33730874;gwas:GCST90453146;pmid:39972214;gnomad:6-161010118-A-G;guideline:lpa-acc-aha-2026 |
| rs3798220 | - | dbsnp:rs3798220;gwas:GCST90019513;pmid:33462484 |
| rs6544713 | - | dbsnp:rs6544713;gwas:GCST008676;pmid:30926973;gwas:GCST000287;pmid:19060906;gwas:GCST008037;pmid:31217584;gwas:GCST008045 |
| rs2282679 | - | dbsnp:rs2282679;gwas:GCST005782;pmid:29325163;gwas:GCST005366;pmid:29343764;gwas:GCST000664;pmid:20418485;gwas:GCST90020244;pmid:34308111;gwas:GCST90837321;pmid:42509370;gwas:GCST001560;pmid:22673963;gwas:GCST000697;pmid:20541252 |
| rs10741657 | - | dbsnp:rs10741657;gwas:GCST005367;pmid:29343764;gwas:GCST005366;gwas:GCST005782;pmid:29325163;gwas:GCST012014;pmid:33382404;gwas:GCST000697;pmid:20541252 |
| rs601338 | - | dbsnp:rs601338;gwas:GCST90475776;pmid:39024449 |
| rs6795970 | - | dbsnp:rs6795970;gwas:GCST008042;pmid:31217584;gwas:GCST000561;pmid:20062063;gwas:GCST000564;pmid:20062061 |
| rs174537 | - | dbsnp:rs174537;gwas:GCST90060580;pmid:34503513;gwas:GCST90277304;pmid:37907536 |
| rs1801133 | - | dbsnp:rs1801133;gwas:GCST90429184;pmid:38626723;gwas:GCST90319530;pmid:37479695;gwas:GCST002087;pmid:23824729;gwas:GCST000367;pmid:20031578;gwas:GCST90090974;pmid:34707639;gwas:GCST009171;pmid:23696881;gwas:GCST007578;pmid:30339177 |
| rs11887534 | - | dbsnp:rs11887534 |
| rs10757278 | - | dbsnp:rs10757278;gwas:GCST000030;gwas:GCST90132303;gwas:GCST90475925;gwas:GCST90480206;pmid:17478679;pmid:35915156;pmid:39024449;gnomad:9-22124477-A-G |
| rs2200733 | - | dbsnp:rs2200733;gwas:GCST000051;gwas:GCST000239;gwas:GCST000446;gwas:GCST003257;gwas:GCST90018766;gwas:GCST90137437;pmid:17603472;pmid:18991354;pmid:19597491;pmid:26708676;pmid:34594039;pmid:34727735;gnomad:4-111710169-C-T |
| rs11209026 | - | dbsnp:rs11209026;gwas:GCST000014;gwas:GCST000071;gwas:GCST000225;gwas:GCST000311;gwas:GCST000527;gwas:GCST000563;gwas:GCST000833;gwas:GCST000879;gwas:GCST000964;gwas:GCST001149;gwas:GCST001396;gwas:GCST001438;gwas:GCST001652;gwas:GCST001725;gwas:GCST002740;gwas:GCST003958;gwas:GCST005529;gwas:GCST90101197;gwas:GCST90302862;gwas:GCST90468121;gwas:GCST90825977;gwas:GCST90825978;gwas:GCST90994001;pmid:17447842;pmid:17804789;pmid:18758464;pmid:19122664;pmid:19915572;pmid:20062062;pmid:20953190;pmid:21102463;pmid:21297633;pmid:21743469;pmid:22293688;pmid:22412388;pmid:22936669;pmid:23128233;pmid:23749187;pmid:25574825;pmid:28008999;pmid:28240269;pmid:37377963;pmid:39789286;pmid:41661118;pmid:42305533;gnomad:1-67705958-G-A |
| rs4245791 | - | dbsnp:rs4245791;gwas:GCST000694;gwas:GCST002042;gwas:GCST003725;gwas:GCST006612;gwas:GCST006614;gwas:GCST008037;gwas:GCST008045;gwas:GCST008593;gwas:GCST009365;gwas:GCST90092842;gwas:GCST90092857;gwas:GCST90092867;gwas:GCST90092905;gwas:GCST90092915;gwas:GCST90092957;gwas:GCST90093029;gwas:GCST90093031;gwas:GCST90104003;gwas:GCST90104007;gwas:GCST90132314;gwas:GCST90177132;gwas:GCST90179147;gwas:GCST90239655;gwas:GCST90239656;gwas:GCST90239659;gwas:GCST90239661;gwas:GCST90239667;gwas:GCST90239671;gwas:GCST90239673;gwas:GCST90239674;gwas:GCST90239677;gwas:GCST90244653;gwas:GCST90244655;gwas:GCST90269698;gwas:GCST90269702;gwas:GCST90269703;gwas:GCST90269704;gwas:GCST90269710;gwas:GCST90269715;gwas:GCST90269720;gwas:GCST90269722;gwas:GCST90277248;gwas:GCST90292529;gwas:GCST90296292;gwas:GCST90299945;gwas:GCST90301957;gwas:GCST90301958;gwas:GCST90301978;gwas:GCST90301991;gwas:GCST90302007;gwas:GCST90302008;gwas:GCST90302009;gwas:GCST90302013;gwas:GCST90302014;gwas:GCST90302016;gwas:GCST90302018;gwas:GCST90302032;gwas:GCST90302034;gwas:GCST90302040;gwas:GCST90302043;gwas:GCST90302044;gwas:GCST90302045;gwas:GCST90302047;gwas:GCST90302049;gwas:GCST90302052;gwas:GCST90302080;gwas:GCST90302082;gwas:GCST90302087;gwas:GCST90302088;gwas:GCST90302091;gwas:GCST90302092;gwas:GCST90302093;gwas:GCST90302094;gwas:GCST90302095;gwas:GCST90302097;gwas:GCST90302100;gwas:GCST90309350;gwas:GCST90432175;gwas:GCST90454489;gwas:GCST90475411;gwas:GCST90475415;gwas:GCST90475714;gwas:GCST90475717;gwas:GCST90476419;gwas:GCST90476423;gwas:GCST90479547;gwas:GCST90479660;gwas:GCST90479661;gwas:GCST90479662;gwas:GCST90479927;gwas:GCST90480133;gwas:GCST90480714;gwas:GCST90480715;gwas:GCST90480716;gwas:GCST90501143;gwas:GCST90501147;gwas:GCST90501151;gwas:GCST90501319;gwas:GCST90501321;gwas:GCST90501329;gwas:GCST90528077;gwas:GCST90528078;gwas:GCST90570653;gwas:GCST90570687;gwas:GCST90570705;gwas:GCST90827792;gwas:GCST90827823;gwas:GCST90827843;gwas:GCST90827857;gwas:GCST90827888;gwas:GCST90827938;gwas:GCST90828038;gwas:GCST90828040;gwas:GCST90828044;pmid:20529992;pmid:23726366;pmid:27094239;pmid:30275531;pmid:31217584;pmid:31393916;pmid:31719535;pmid:34887591;pmid:34906840;pmid:35213538;pmid:35995766;pmid:36220816;pmid:36376304;pmid:36474045;pmid:36764567;pmid:37253714;pmid:37524825;pmid:37669986;pmid:37907536;pmid:38072966;pmid:38448586;pmid:38965376;pmid:39024449;pmid:39091897;pmid:40210677;pmid:40307439;pmid:40537477;pmid:41044249;gnomad:2-44074431-C-T |
| rs4244285 | 16897;1703261 | dbsnp:rs4244285;gnomad:10-96541616-G-A |
| rs4986893 | 16899 | dbsnp:rs4986893;gnomad:10-96540410-G-A |
| rs12248560 | 39357 | dbsnp:rs12248560;gnomad:10-96521657-C-T |
| CYP2C19 | - | cpic:cyp2c19-citalopram;cpic:cyp2c19-clopidogrel;cpic:cyp2c19-dexlansoprazole;cpic:cyp2c19-escitalopram;cpic:cyp2c19-lansoprazole;cpic:cyp2c19-omeprazole;cpic:cyp2c19-pantoprazole;cpic:cyp2c19-sertraline;cpic:cyp2c19-voriconazole |
| rs1799853 | 8409;242622 | dbsnp:rs1799853;gnomad:10-96702047-C-T |
| rs1057910 | 8408;242623 | dbsnp:rs1057910;gnomad:10-96741053-A-C |
| CYP2C9 | - | cpic:cyp2c9-celecoxib;cpic:cyp2c9-flurbiprofen;cpic:cyp2c9-fluvastatin;cpic:cyp2c9-ibuprofen;cpic:cyp2c9-lornoxicam;cpic:cyp2c9-meloxicam;cpic:cyp2c9-piroxicam;cpic:cyp2c9-tenoxicam |
| rs1800462 | 12721 | dbsnp:rs1800462;gnomad:6-18143955-C-G;clinvar:vcv:12721;doc:vendor-raw-data-strand |
| rs1800460 | 37126 | dbsnp:rs1800460;gnomad:6-18139228-C-T |
| rs1142345 | 12725 | dbsnp:rs1142345;gnomad:6-18130918-T-C |
| TPMT | - | cpic:tpmt-azathioprine;cpic:tpmt-mercaptopurine;cpic:tpmt-thioguanine |
| rs3918290 | 432;2429124 | dbsnp:rs3918290;gnomad:1-97915614-C-T |
| rs55886062 | 88975 | dbsnp:rs55886062;gnomad:1-97981343-A-C |
| DPYD | - | cpic:dpyd-capecitabine;cpic:dpyd-fluorouracil |
| rs4149056 | 37346 | dbsnp:rs4149056;gnomad:12-21331549-T-C |
| SLCO1B1 | - | cpic:slco1b1-atorvastatin;cpic:slco1b1-fluvastatin;cpic:slco1b1-lovastatin;cpic:slco1b1-pitavastatin;cpic:slco1b1-pravastatin;cpic:slco1b1-rosuvastatin;cpic:slco1b1-simvastatin |
| rs2231142 | 30389 | dbsnp:rs2231142;gnomad:4-89052323-G-T |
| ABCG2 | - | cpic:abcg2-rosuvastatin |
| rs116855232 | 225201 | dbsnp:rs116855232;gnomad:13-48619855-C-T |
| NUDT15 | - | cpic:nudt15-azathioprine;cpic:nudt15-mercaptopurine;cpic:nudt15-thioguanine |
| rs9923231 | 2211;166563 | dbsnp:rs9923231 |
| rs776746 | 5066;226021 | dbsnp:rs776746 |
| G6PD | - | dbsnp:rs1050828;dbsnp:rs1050829 |
| rs17580 | 17969 | dbsnp:rs17580;clinvar:vcv:17969;gnomad:14-94847262-T-A;genereviews:NBK1519 |
| rs363811 | 178034;2506018 | dbsnp:rs363811;clinvar:vcv:178034;clinvar:vcv:2506018;clinvar:rcv:RCV000208039;clingen:assertion_d3fc0bea-4d6e-449e-885c-b204e6a0b2bf-2025-12-19T170000.000Z |
| rs1799970 | 102588 | dbsnp:rs1799970;clinvar:vcv:102588;clinvar:rcv:RCV000169029;genereviews:NBK1504;clingen:assertion_5a617cb4-94ec-4f34-b97e-10d9808a1581-2020-04-24T160000.000Z |
| rs1801152 | 102577;1810390 | dbsnp:rs1801152;clinvar:vcv:102577;clinvar:vcv:1810390;clinvar:rcv:RCV002509877;genereviews:NBK1504;clingen:assertion_5a617cb4-94ec-4f34-b97e-10d9808a1581-2020-04-24T160000.000Z |
| rs4987049 | 52916;52917;267177 | dbsnp:rs4987049;clinvar:vcv:52916;clinvar:vcv:52917;clinvar:vcv:267177;gnomad:13-32972574-C-G |
| rs28730670 | 132806;541092;578525 | dbsnp:rs28730670;clinvar:vcv:132806;clinvar:vcv:541092;clinvar:vcv:578525;clinvar:rcv:RCV000119275;clingen:assertion_c37954fd-7d7c-4ca9-9cd0-7681c1edf8d3-2022-04-19T150547.546Z |
| rs28940289 | 2317;504500 | dbsnp:rs28940289;clinvar:vcv:2317;clinvar:vcv:504500;gnomad:19-44015607-G-A;clinvar:rcv:RCV000002407 |
| rs28942080 | 3696;251900;993226 | dbsnp:rs28942080;clinvar:vcv:3696;clinvar:vcv:251900;clinvar:vcv:993226;gnomad:19-11224419-G-A;clinvar:rcv:RCV000003884;clingen:assertion_81788cfe-7520-4821-b80b-3ee0b2018909-2021-02-24T170000.000Z |
| rs60449251 | 66478 | dbsnp:rs60449251;clinvar:vcv:66478;clinvar:rcv:RCV000192119;clingen:assertion_1da6d658-360e-4097-95a9-0b6838638e31-2024-01-10T170000.000Z |
| rs61622935 | 16172;16173 | dbsnp:rs61622935;clinvar:vcv:16172;clinvar:vcv:16173;clinvar:rcv:RCV000017555;clingen:assertion_1da6d658-360e-4097-95a9-0b6838638e31-2024-01-10T170000.000Z |
| rs61748478 | 312 | dbsnp:rs61748478;clinvar:vcv:312;clinvar:rcv:RCV000000340 |
| rs61748485 | 100231 | dbsnp:rs61748485;clinvar:vcv:100231;gnomad:12-6143904-C-T;clinvar:rcv:RCV004812300 |
| rs62653012 | 98826 | dbsnp:rs62653012;clinvar:vcv:98826;clinvar:rcv:RCV003764785;genereviews:NBK549574;clingen:assertion_375ffa04-a8d9-427e-8948-f913bc8ff68d-2022-05-24T214158.160Z |
| rs63749991 | 91229;219909;2798450 | dbsnp:rs63749991;clinvar:vcv:91229;clinvar:vcv:219909;clinvar:vcv:2798450 |
| rs63750894 | 90621;428526 | dbsnp:rs63750894;clinvar:vcv:90621;clinvar:vcv:428526 |
| rs63751012 | 89640;89641;231565 | dbsnp:rs63751012;clinvar:vcv:89640;clinvar:vcv:89641;clinvar:vcv:231565 |
| rs63751415 | 89914;820243;1781767 | dbsnp:rs63751415;clinvar:vcv:89914;clinvar:vcv:820243;clinvar:vcv:1781767 |
| rs74602141 | 996196 | dbsnp:rs74602141;clinvar:vcv:996196;clinvar:rcv:RCV001290490;clingen:assertion_9fa894f5-f9e4-4b6d-bdde-eeb7ad9507e2-2019-09-04T040000.000Z |
| rs77229108 | 996194 | dbsnp:rs77229108;clinvar:vcv:996194;clinvar:rcv:RCV001290488;clingen:assertion_9fa894f5-f9e4-4b6d-bdde-eeb7ad9507e2-2019-09-04T040000.000Z |
| rs75354240 | 996186 | dbsnp:rs75354240;clinvar:vcv:996186;clinvar:rcv:RCV001290480;clingen:assertion_e16b727e-c4c6-4d1d-8e66-8acab2b605fa-2019-08-28T040000.000Z |
| rs80338737 | 7302;3251330 | dbsnp:rs80338737;clinvar:vcv:7302;clinvar:vcv:3251330;clinvar:rcv:RCV000007725;genereviews:NBK3794;clingen:assertion_d63bfeff-882d-400f-af17-277a702fd09b-2019-03-08T170000.000Z |
| rs80356655 | 16134;3024420;3024421 | dbsnp:rs80356655;clinvar:vcv:16134;clinvar:vcv:3024420;clinvar:vcv:3024421;gnomad:7-44187429-G-A;clinvar:rcv:RCV000020167;clingen:assertion_8a4a40fe-471c-4e9a-a28b-7db3a21cffa6-2026-06-02T160000.000Z |
| rs80356891 | 54217;54218 | dbsnp:rs80356891;clinvar:vcv:54217;clinvar:vcv:54218 |
| rs80356907 | 54407;54408;2011023 | dbsnp:rs80356907;clinvar:vcv:54407;clinvar:vcv:54408;clinvar:vcv:2011023 |
| rs80358461 | 51194;1721748 | dbsnp:rs80358461;clinvar:vcv:51194;clinvar:vcv:1721748 |
| rs104893894 | 14843 | dbsnp:rs104893894;clinvar:vcv:14843;gnomad:5-35871172-C-T;clinvar:rcv:RCV000015968;clingen:assertion_6bab0c36-592e-439c-bedf-4ec095fd47e8-2021-06-22T164843.040Z |

The `pack file index id` cell holds the typed ids that identify the pack files
for the rsID; together they form the set of evidence ids the replication check
accepts.

### Strand resolution table

One row per palindromic T1 row whose build/strand cell is
`GRCh37/forward;strand-resolved` (criterion 4, docs/rule-changes.md RC-1), and no
other row. `allele pair` is the two letters of the site (`A/T` or `C/G`); `route`
is `alleles` or `frequency`; the two allele cells hold `REF>ALT` on the `alleles`
route and `-` otherwise; the three frequency cells hold decimals from 0 to 1 on
the `frequency` route and `-` otherwise; the two continental group cells name
the one group (`AFR`, `AMR`, `EAS`, `EUR` or `SAS`) of the risk-allele and the
gnomAD frequency on the `frequency` route and hold `-` otherwise; on the
`frequency` route the evidence sources hold exactly one `gnomad:` record, on the
row's chromosome with the two letters of the pair; every typed id is in the T5
pack file index cell of the rsID. No palindromic marker is resolved in this release, so the
table has no row (owner decision Q-8; a curation decision of S3).

| rsID | allele pair | route | dbSNP alleles | ClinVar alleles | risk-allele frequency | gnomAD frequency | complement frequency | evidence sources (typed ids) | data-side source | gwas continental group | gnomAD continental group |
|---|---|---|---|---|---|---|---|---|---|---|---|

### T6 Evidence rows table

One row per typed evidence item of a `prompt`, `pgx` or non-GWAS `trait` entry
(docs/discussion-prompts.md DP-13; docs/rule-changes.md RC-6). `category` is
`prompt`, `pgx` or `trait`; `kind` is `test` or `deeper` for a prompt, `drug` for
a pgx entry and `-` for a trait; `source kind` is `clinvar`, `pharmgkb`, `cpic`,
`guideline` or `functional`, and `source id` is the typed id of that kind
(`clinvar:vcv:<digits>` or `clinvar:rcv:RCV<digits>`, `pharmgkb:<accession>`,
`cpic:<gene>-<drug>`, `guideline:<id>`, `pmid:<digits>`); `level` is the CPIC
level (`A` to `D`) or the PharmGKB level (`1A` to `4`) and `-` for every other
kind; `design` is `clinical-study`, `functional-readout`, `candidate-gene`,
`ld-proxy`, `eqtl`, `expression-only` or `-`; `statement` is one line naming the
topic, with no p-value and no quoted source text. The trait columns (`phenotype
(reported)`, `effect allele`, `orientation`, `orientation source`, `direction`,
`cohort id`, `overlap with`) follow T4 and are `-` for a prompt or a pgx entry.
Every typed id is in the T5 pack file index cell of the rsID or gene. No entry
uses the non-GWAS route in this release, so the table has no row.

| row id | rsID or gene | category | kind | source id | source kind | level | design | statement | population scope | retrieved | phenotype (reported) | effect allele (fwd, GRCh37) | orientation | orientation source | direction | cohort id | overlap with |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| pgx-cyp2c19-citalopram | CYP2C19 | pgx | drug | cpic:cyp2c19-citalopram | cpic | A | - | CPIC gene-drug pair of CYP2C19 and citalopram at level A, with a guideline and recommendation rows | the populations of the CPIC guideline | 2026-12-07 | - | - | - | - | - | - | - |
| pgx-cyp2c19-clopidogrel | CYP2C19 | pgx | drug | cpic:cyp2c19-clopidogrel | cpic | A | - | CPIC gene-drug pair of CYP2C19 and clopidogrel at level A, with a guideline and recommendation rows | the populations of the CPIC guideline | 2026-12-07 | - | - | - | - | - | - | - |
| pgx-cyp2c19-dexlansoprazole | CYP2C19 | pgx | drug | cpic:cyp2c19-dexlansoprazole | cpic | B | - | CPIC gene-drug pair of CYP2C19 and dexlansoprazole at level B, with a guideline and recommendation rows | the populations of the CPIC guideline | 2026-12-07 | - | - | - | - | - | - | - |
| pgx-cyp2c19-escitalopram | CYP2C19 | pgx | drug | cpic:cyp2c19-escitalopram | cpic | A | - | CPIC gene-drug pair of CYP2C19 and escitalopram at level A, with a guideline and recommendation rows | the populations of the CPIC guideline | 2026-12-07 | - | - | - | - | - | - | - |
| pgx-cyp2c19-lansoprazole | CYP2C19 | pgx | drug | cpic:cyp2c19-lansoprazole | cpic | A | - | CPIC gene-drug pair of CYP2C19 and lansoprazole at level A, with a guideline and recommendation rows | the populations of the CPIC guideline | 2026-12-07 | - | - | - | - | - | - | - |
| pgx-cyp2c19-omeprazole | CYP2C19 | pgx | drug | cpic:cyp2c19-omeprazole | cpic | A | - | CPIC gene-drug pair of CYP2C19 and omeprazole at level A, with a guideline and recommendation rows | the populations of the CPIC guideline | 2026-12-07 | - | - | - | - | - | - | - |
| pgx-cyp2c19-pantoprazole | CYP2C19 | pgx | drug | cpic:cyp2c19-pantoprazole | cpic | A | - | CPIC gene-drug pair of CYP2C19 and pantoprazole at level A, with a guideline and recommendation rows | the populations of the CPIC guideline | 2026-12-07 | - | - | - | - | - | - | - |
| pgx-cyp2c19-sertraline | CYP2C19 | pgx | drug | cpic:cyp2c19-sertraline | cpic | A | - | CPIC gene-drug pair of CYP2C19 and sertraline at level A, with a guideline and recommendation rows | the populations of the CPIC guideline | 2026-12-07 | - | - | - | - | - | - | - |
| pgx-cyp2c19-voriconazole | CYP2C19 | pgx | drug | cpic:cyp2c19-voriconazole | cpic | A | - | CPIC gene-drug pair of CYP2C19 and voriconazole at level A, with a guideline and recommendation rows | the populations of the CPIC guideline | 2026-12-07 | - | - | - | - | - | - | - |
| pgx-cyp2c9-celecoxib | CYP2C9 | pgx | drug | cpic:cyp2c9-celecoxib | cpic | A | - | CPIC gene-drug pair of CYP2C9 and celecoxib at level A, with a guideline and recommendation rows | the populations of the CPIC guideline | 2026-12-07 | - | - | - | - | - | - | - |
| pgx-cyp2c9-flurbiprofen | CYP2C9 | pgx | drug | cpic:cyp2c9-flurbiprofen | cpic | A | - | CPIC gene-drug pair of CYP2C9 and flurbiprofen at level A, with a guideline and recommendation rows | the populations of the CPIC guideline | 2026-12-07 | - | - | - | - | - | - | - |
| pgx-cyp2c9-fluvastatin | CYP2C9 | pgx | drug | cpic:cyp2c9-fluvastatin | cpic | A | - | CPIC gene-drug pair of CYP2C9 and fluvastatin at level A, with a guideline and recommendation rows | the populations of the CPIC guideline | 2026-12-07 | - | - | - | - | - | - | - |
| pgx-cyp2c9-ibuprofen | CYP2C9 | pgx | drug | cpic:cyp2c9-ibuprofen | cpic | A | - | CPIC gene-drug pair of CYP2C9 and ibuprofen at level A, with a guideline and recommendation rows | the populations of the CPIC guideline | 2026-12-07 | - | - | - | - | - | - | - |
| pgx-cyp2c9-lornoxicam | CYP2C9 | pgx | drug | cpic:cyp2c9-lornoxicam | cpic | A | - | CPIC gene-drug pair of CYP2C9 and lornoxicam at level A, with a guideline and recommendation rows | the populations of the CPIC guideline | 2026-12-07 | - | - | - | - | - | - | - |
| pgx-cyp2c9-meloxicam | CYP2C9 | pgx | drug | cpic:cyp2c9-meloxicam | cpic | A | - | CPIC gene-drug pair of CYP2C9 and meloxicam at level A, with a guideline and recommendation rows | the populations of the CPIC guideline | 2026-12-07 | - | - | - | - | - | - | - |
| pgx-cyp2c9-piroxicam | CYP2C9 | pgx | drug | cpic:cyp2c9-piroxicam | cpic | A | - | CPIC gene-drug pair of CYP2C9 and piroxicam at level A, with a guideline and recommendation rows | the populations of the CPIC guideline | 2026-12-07 | - | - | - | - | - | - | - |
| pgx-cyp2c9-tenoxicam | CYP2C9 | pgx | drug | cpic:cyp2c9-tenoxicam | cpic | A | - | CPIC gene-drug pair of CYP2C9 and tenoxicam at level A, with a guideline and recommendation rows | the populations of the CPIC guideline | 2026-12-07 | - | - | - | - | - | - | - |
| pgx-tpmt-azathioprine | TPMT | pgx | drug | cpic:tpmt-azathioprine | cpic | A | - | CPIC gene-drug pair of TPMT and azathioprine at level A, with a guideline and recommendation rows | the populations of the CPIC guideline | 2026-12-07 | - | - | - | - | - | - | - |
| pgx-tpmt-mercaptopurine | TPMT | pgx | drug | cpic:tpmt-mercaptopurine | cpic | A | - | CPIC gene-drug pair of TPMT and mercaptopurine at level A, with a guideline and recommendation rows | the populations of the CPIC guideline | 2026-12-07 | - | - | - | - | - | - | - |
| pgx-tpmt-thioguanine | TPMT | pgx | drug | cpic:tpmt-thioguanine | cpic | A | - | CPIC gene-drug pair of TPMT and thioguanine at level A, with a guideline and recommendation rows | the populations of the CPIC guideline | 2026-12-07 | - | - | - | - | - | - | - |
| pgx-dpyd-capecitabine | DPYD | pgx | drug | cpic:dpyd-capecitabine | cpic | A | - | CPIC gene-drug pair of DPYD and capecitabine at level A, with a guideline and recommendation rows | the populations of the CPIC guideline | 2026-12-07 | - | - | - | - | - | - | - |
| pgx-dpyd-fluorouracil | DPYD | pgx | drug | cpic:dpyd-fluorouracil | cpic | A | - | CPIC gene-drug pair of DPYD and fluorouracil at level A, with a guideline and recommendation rows | the populations of the CPIC guideline | 2026-12-07 | - | - | - | - | - | - | - |
| pgx-slco1b1-atorvastatin | SLCO1B1 | pgx | drug | cpic:slco1b1-atorvastatin | cpic | A | - | CPIC gene-drug pair of SLCO1B1 and atorvastatin at level A, with a guideline and recommendation rows | the populations of the CPIC guideline | 2026-12-07 | - | - | - | - | - | - | - |
| pgx-slco1b1-fluvastatin | SLCO1B1 | pgx | drug | cpic:slco1b1-fluvastatin | cpic | A | - | CPIC gene-drug pair of SLCO1B1 and fluvastatin at level A, with a guideline and recommendation rows | the populations of the CPIC guideline | 2026-12-07 | - | - | - | - | - | - | - |
| pgx-slco1b1-lovastatin | SLCO1B1 | pgx | drug | cpic:slco1b1-lovastatin | cpic | A | - | CPIC gene-drug pair of SLCO1B1 and lovastatin at level A, with a guideline and recommendation rows | the populations of the CPIC guideline | 2026-12-07 | - | - | - | - | - | - | - |
| pgx-slco1b1-pitavastatin | SLCO1B1 | pgx | drug | cpic:slco1b1-pitavastatin | cpic | A | - | CPIC gene-drug pair of SLCO1B1 and pitavastatin at level A, with a guideline and recommendation rows | the populations of the CPIC guideline | 2026-12-07 | - | - | - | - | - | - | - |
| pgx-slco1b1-pravastatin | SLCO1B1 | pgx | drug | cpic:slco1b1-pravastatin | cpic | A | - | CPIC gene-drug pair of SLCO1B1 and pravastatin at level A, with a guideline and recommendation rows | the populations of the CPIC guideline | 2026-12-07 | - | - | - | - | - | - | - |
| pgx-slco1b1-rosuvastatin | SLCO1B1 | pgx | drug | cpic:slco1b1-rosuvastatin | cpic | A | - | CPIC gene-drug pair of SLCO1B1 and rosuvastatin at level A, with a guideline and recommendation rows | the populations of the CPIC guideline | 2026-12-07 | - | - | - | - | - | - | - |
| pgx-slco1b1-simvastatin | SLCO1B1 | pgx | drug | cpic:slco1b1-simvastatin | cpic | A | - | CPIC gene-drug pair of SLCO1B1 and simvastatin at level A, with a guideline and recommendation rows | the populations of the CPIC guideline | 2026-12-07 | - | - | - | - | - | - | - |
| pgx-abcg2-rosuvastatin | ABCG2 | pgx | drug | cpic:abcg2-rosuvastatin | cpic | A | - | CPIC gene-drug pair of ABCG2 and rosuvastatin at level A, with a guideline and recommendation rows | the populations of the CPIC guideline | 2026-12-07 | - | - | - | - | - | - | - |
| pgx-nudt15-azathioprine | NUDT15 | pgx | drug | cpic:nudt15-azathioprine | cpic | A | - | CPIC gene-drug pair of NUDT15 and azathioprine at level A, with a guideline and recommendation rows | the populations of the CPIC guideline | 2026-12-07 | - | - | - | - | - | - | - |
| pgx-nudt15-mercaptopurine | NUDT15 | pgx | drug | cpic:nudt15-mercaptopurine | cpic | A | - | CPIC gene-drug pair of NUDT15 and mercaptopurine at level A, with a guideline and recommendation rows | the populations of the CPIC guideline | 2026-12-07 | - | - | - | - | - | - | - |
| pgx-nudt15-thioguanine | NUDT15 | pgx | drug | cpic:nudt15-thioguanine | cpic | A | - | CPIC gene-drug pair of NUDT15 and thioguanine at level A, with a guideline and recommendation rows | the populations of the CPIC guideline | 2026-12-07 | - | - | - | - | - | - | - |
| prompt-lpa-test | rs10455872 | prompt | test | guideline:lpa-acc-aha-2026 | guideline | - | - | the guideline recommends measuring lipoprotein(a) at least once, the one-time blood test of the topic, and advises no genetic test | adults | 2026-12-07 | - | - | - | - | - | - | - |
| prompt-serpina1-deeper | rs28929474 | prompt | deeper | guideline:serpina1-alpha1-foundation-2016 | guideline | - | - | recommendation 1g: confirm a positive result of diagnostic testing by an independent method, the topic of a more detailed test of this gene result | symptomatic individuals undergoing diagnostic testing; the reader's symptoms are unknown | 2026-12-07 | - | - | - | - | - | - | - |

### T7 Allele definition table

One row per defining marker and allele of a pharmacogenomics gene (docs/pharmacogenomics.md PGX-22), the
input of the haplotype caller. `allele name` is the star-allele name of the source (PGX-5); `source id` is the
`guideline:` record of the gene's allele definitions; `strand reconciliation` holds the orientation token, the
`dbsnp:` record and the source id (PGX-7); `function term` and `phenotype contribution` are the source's own
words; `actionable drugs` are registry drug ids or `-` (PGX-3); `license confirmed` is `yes` or `no`, and a
`no` row refuses the gene (PGX-17). The two source columns are `source allele name`, the full source name when it
holds a star name inside a variant description (for example `c.1905+1G>A (*2A)` gives the allele name `*2A`),
and `source alleles`, the source star names that carry a marker whose `allele name` is a closed marker label
(PGX-5); each is `-` otherwise. No row is curated by this amendment; the S3 curation fills the table (amended:
r224-S-6).

| gene | rsID | allele name | effect allele (fwd, GRCh37) | strand reconciliation | function term | phenotype contribution | actionable drugs | source id | license confirmed | retrieved | source allele name | source alleles |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| CYP2C19 | rs4244285 | *2 | A | orientation:same;dbsnp:rs4244285;guideline:cpic-cyp2c19-alleles | No function | Intermediate Metabolizer | citalopram,clopidogrel,dexlansoprazole,escitalopram,lansoprazole,omeprazole,pantoprazole,sertraline | guideline:cpic-cyp2c19-alleles | yes | 2026-12-07 | - | - |
| CYP2C19 | rs4986893 | *3 | A | orientation:same;dbsnp:rs4986893;guideline:cpic-cyp2c19-alleles | No function | Intermediate Metabolizer | citalopram,clopidogrel,dexlansoprazole,escitalopram,lansoprazole,omeprazole,pantoprazole,sertraline | guideline:cpic-cyp2c19-alleles | yes | 2026-12-07 | - | - |
| CYP2C19 | rs12248560 | *17 | T | orientation:same;dbsnp:rs12248560;guideline:cpic-cyp2c19-alleles | Increased function | Rapid Metabolizer | citalopram,escitalopram,sertraline,voriconazole | guideline:cpic-cyp2c19-alleles | yes | 2026-12-07 | - | - |
| CYP2C9 | rs1799853 | *2 | T | orientation:same;dbsnp:rs1799853;guideline:cpic-cyp2c9-alleles | Decreased function | activity value 0.5 | fluvastatin,meloxicam | guideline:cpic-cyp2c9-alleles | yes | 2026-12-07 | - | - |
| CYP2C9 | rs1057910 | *3 | C | orientation:same;dbsnp:rs1057910;guideline:cpic-cyp2c9-alleles | No function | activity value 0.0 | celecoxib,flurbiprofen,fluvastatin,ibuprofen,lornoxicam,meloxicam,piroxicam,tenoxicam | guideline:cpic-cyp2c9-alleles | yes | 2026-12-07 | - | - |
| TPMT | rs1800462 | *2 | G | orientation:same;dbsnp:rs1800462;guideline:cpic-tpmt-alleles | No function | Intermediate Metabolizer | azathioprine,mercaptopurine,thioguanine | guideline:cpic-tpmt-alleles | yes | 2026-12-07 | - | - |
| TPMT | rs1800460 | *3A | T | orientation:same;dbsnp:rs1800460;guideline:cpic-tpmt-alleles | No function | Intermediate Metabolizer | azathioprine,mercaptopurine,thioguanine | guideline:cpic-tpmt-alleles | yes | 2026-12-07 | - | - |
| TPMT | rs1142345 | *3A | C | orientation:same;dbsnp:rs1142345;guideline:cpic-tpmt-alleles | No function | Intermediate Metabolizer | azathioprine,mercaptopurine,thioguanine | guideline:cpic-tpmt-alleles | yes | 2026-12-07 | - | - |
| TPMT | rs1800460 | *3B | T | orientation:same;dbsnp:rs1800460;guideline:cpic-tpmt-alleles | No function | Intermediate Metabolizer | azathioprine,mercaptopurine,thioguanine | guideline:cpic-tpmt-alleles | yes | 2026-12-07 | - | - |
| TPMT | rs1142345 | *3C | C | orientation:same;dbsnp:rs1142345;guideline:cpic-tpmt-alleles | No function | Intermediate Metabolizer | azathioprine,mercaptopurine,thioguanine | guideline:cpic-tpmt-alleles | yes | 2026-12-07 | - | - |
| DPYD | rs3918290 | *2A | T | orientation:same;dbsnp:rs3918290;guideline:cpic-dpyd-alleles | No function | activity value 0.0 | capecitabine,fluorouracil | guideline:cpic-dpyd-alleles | yes | 2026-12-07 | c.1905+1G>A (*2A) | - |
| DPYD | rs55886062 | *13 | C | orientation:same;dbsnp:rs55886062;guideline:cpic-dpyd-alleles | No function | activity value 0.0 | capecitabine,fluorouracil | guideline:cpic-dpyd-alleles | yes | 2026-12-07 | c.1679T>G (*13) | - |
| SLCO1B1 | rs4149056 | the rs4149056 variant | C | orientation:same;dbsnp:rs4149056;guideline:cpic-slco1b1-alleles | No function or Uncertain function | Decreased Function or Indeterminate | atorvastatin,fluvastatin,lovastatin,pitavastatin,pravastatin,rosuvastatin,simvastatin | guideline:cpic-slco1b1-alleles | yes | 2026-12-07 | - | *5;*15;*40;*47 |
| ABCG2 | rs2231142 | the rs2231142 variant | T | orientation:same;dbsnp:rs2231142;guideline:cpic-abcg2-alleles | Decreased function | Decreased Function | rosuvastatin | guideline:cpic-abcg2-alleles | yes | 2026-12-07 | rs2231142 variant (T) | - |
| NUDT15 | rs116855232 | *3 | T | orientation:same;dbsnp:rs116855232;guideline:cpic-nudt15-alleles | No function | Intermediate Metabolizer | azathioprine,mercaptopurine,thioguanine | guideline:cpic-nudt15-alleles | yes | 2026-12-07 | - | - |

### T8 Diplotype table

One row per diplotype of a `haplotype` gene that maps to a source phenotype term (PGX-22): `alleles` lists the
named non-reference alleles of the diplotype, joined by `;` (at most two; the rest is the reference haplotype),
`term` is a term of the closed vocabulary of PGX-10 and `source id` is the gene's allele-definition record. A
`single` gene has no T8 row (PGX-13). No row is curated by this amendment (amended: r224-S-6).

| gene | alleles | term | source id |
|---|---|---|---|
| CYP2C19 | *2 | intermediate metabolizer | guideline:cpic-cyp2c19-alleles |
| CYP2C19 | *3 | intermediate metabolizer | guideline:cpic-cyp2c19-alleles |
| CYP2C19 | *17 | rapid metabolizer | guideline:cpic-cyp2c19-alleles |
| CYP2C19 | *2;*2 | poor metabolizer | guideline:cpic-cyp2c19-alleles |
| CYP2C19 | *2;*3 | poor metabolizer | guideline:cpic-cyp2c19-alleles |
| CYP2C19 | *2;*17 | intermediate metabolizer | guideline:cpic-cyp2c19-alleles |
| CYP2C19 | *3;*3 | poor metabolizer | guideline:cpic-cyp2c19-alleles |
| CYP2C19 | *3;*17 | intermediate metabolizer | guideline:cpic-cyp2c19-alleles |
| CYP2C19 | *17;*17 | ultrarapid metabolizer | guideline:cpic-cyp2c19-alleles |
| CYP2C9 | *2 | intermediate metabolizer | guideline:cpic-cyp2c9-alleles |
| CYP2C9 | *3 | intermediate metabolizer | guideline:cpic-cyp2c9-alleles |
| CYP2C9 | *2;*2 | intermediate metabolizer | guideline:cpic-cyp2c9-alleles |
| CYP2C9 | *2;*3 | poor metabolizer | guideline:cpic-cyp2c9-alleles |
| CYP2C9 | *3;*3 | poor metabolizer | guideline:cpic-cyp2c9-alleles |
| TPMT | *2 | intermediate metabolizer | guideline:cpic-tpmt-alleles |
| TPMT | *3A | intermediate metabolizer | guideline:cpic-tpmt-alleles |
| TPMT | *3B | intermediate metabolizer | guideline:cpic-tpmt-alleles |
| TPMT | *3C | intermediate metabolizer | guideline:cpic-tpmt-alleles |
| TPMT | *2;*2 | poor metabolizer | guideline:cpic-tpmt-alleles |
| TPMT | *2;*3A | poor metabolizer | guideline:cpic-tpmt-alleles |
| TPMT | *2;*3B | poor metabolizer | guideline:cpic-tpmt-alleles |
| TPMT | *2;*3C | poor metabolizer | guideline:cpic-tpmt-alleles |
| TPMT | *3A;*3A | poor metabolizer | guideline:cpic-tpmt-alleles |
| TPMT | *3A;*3B | poor metabolizer | guideline:cpic-tpmt-alleles |
| TPMT | *3A;*3C | poor metabolizer | guideline:cpic-tpmt-alleles |
| TPMT | *3B;*3B | poor metabolizer | guideline:cpic-tpmt-alleles |
| TPMT | *3B;*3C | poor metabolizer | guideline:cpic-tpmt-alleles |
| TPMT | *3C;*3C | poor metabolizer | guideline:cpic-tpmt-alleles |

### T9 Document records table

One row per `doc:` id (Typed ids; docs/rule-changes.md RC-1.2). `pack file` is the file of the evidence pack
that records the document and `pack row` names the row of it; `pack file sha256` and `saved page sha256` are the
hashes of that file and of the page as the owner saved it. No page text, quotation or excerpt is stored here.
The record below was found by the public array-manifest search of the supplement pack: the only source
searched was the vendor help center, which states that the raw-data download reports the SNPs on the
forward strand of build GRCh37. It lists no array content and gives no chip version, date or exception list. This
record supplies the vendor statement for RC-1 (B). Review must establish that the statement applies to every probe
in the array version used for a resolved row. That judgment belongs to the reviewers, as the owner decision records
(amended: r228-H). (amended: r239-7) Owner ruling D1 on review r237: the record supports a forward-strand, build
GRCh37 convention for the SNP calls of the raw-data download, and nothing more; it does not establish that every probe
is on the forward strand of the stated build, so it does not meet RC-1 (B) for any marker. rs1800462 stays unresolved
until a public source states that every probe is on the forward strand of the stated build. No palindromic entry is created by this
record (amended: r224-D-A).

| doc id | title | url | retrieved (UTC date) | pack file | pack row | pack file sha256 | saved page sha256 | scope the record states | review step |
|---|---|---|---|---|---|---|---|---|---|
| doc:vendor-raw-data-strand | Downloading DNA Data (vendor help center page) | https://help.ancestry.com/hc/en-us/articles/53933317283603-Downloading-DNA-Data | 2026-12-07 | evidence/v0.5.0-supp2/array-manifest-search-queries.tsv | source name Ancestry help center, result found-forward-strand-statement | ee95eb493e0140780ca9ea5620ca754c049b6c4e0d1db749b12c478fa15b4953 | d84047776a81615a4d23a0007f72a0191a91bd5592096920738bdc951a4203a7 | forward strand, build GRCh37, as the convention for the SNP calls; no chip version, no date, no exception list; it does not establish coverage of every probe | the reviewer compares the saved page hash and reads the located sentences (the pack holds the hash only) |

### T10 Explanation texts

The explanation texts that the content list may name (RD-33 to RD-36), bound to their exact wording. One row per
fact, per item and per place. `text sha256` is the SHA-256 of the exact text with its slot. `passage sha256` is the
SHA-256 of the supporting passage after case folding and reduction to alphanumeric words joined by one space; no
passage text is stored here. Words are runs of the letters a to z and the digits 0 to 9; every other character separates
them. `text line N` counts, from 1, the non-empty lines of the text of a saved HTML page: the character data outside
`script`, `style` and `noscript`, with character references decoded, broken at every line feed and at the start and end
of the elements `p`, `div`, `li`, `h1` to `h6`, `tr`, `br`, `section`, `dt`, `dd`, `table`, `ul`, `ol`, `title`,
`caption`, `article` and `header`, with each run of white space made one space and both ends trimmed. The passage hash,
not the number, identifies the passage. A `-` in place of a source id marks extra support that has no typed id: it never
stands alone. The NUDT15 fact is one contrast of two places of one file, so it has one row for each place; the passage of
each of those rows is the TPMT phenotype, the NUDT15 phenotype and the NUDT15 implication of the place, in this order.
A source id that the entry's T1 sources cell does not name (`guideline:lpa-acc-aha-2026` for rs11591147;
`pmid:37963177`) is recorded in this table only, and T1 is not edited. For a saved PDF, `text line N` counts, from 1, the non-empty lines of the output of `pdftotext -layout` (poppler 26.12.0), a line feed or a form feed ending a line, with each line trimmed; `text lines N-M` is an inclusive range whose passage is those lines joined by one space. The passage sha256 of such a row is the SHA-256 of the UTF-8 bytes of that passage, with no trailing newline and without the case folding and word reduction above.

| text id | kind | text (with slot) | text sha256 | applies to | source ids | fact | support (source id or file, place) | passage sha256 | source sha256 | retrieved (UTC date) | tier | RD-32 reviewer | owner approval |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| iron-uptake | condition | `<label> is an inherited condition in which the gut takes up more iron.` | 385686f230f047d26aff26d4531eaa4bc6340acc832000f23230c508defb1d83 | rs1800562 Hereditary hemochromatosis | genereviews:NBK1440;medgen:C3469186 | the gut takes up more iron | medgen:C3469186; C3469186.html; text line 77 | 5fb1b37fa2b1f64fb9224b1dbb53170c02f832873a4799a5cdfb6c2c7809f2a6 | 51ae40a746dddc85a23ef1faca52937312cfb20f4ea11f870c7c82a8add4b2c5 | 2026-12-07 | P2 | snp-v060-S2-R-SPEC-r339 | E4, 2026-12-24 |
| iron-uptake | condition | `<label> is an inherited condition in which the gut takes up more iron.` | 385686f230f047d26aff26d4531eaa4bc6340acc832000f23230c508defb1d83 | rs1800562 Hereditary hemochromatosis | genereviews:NBK1440;medgen:C3469186 | inherited | genereviews:NBK1440; NBK1440.html; text line 73 | f5f94f22fdecf7678d8c007e7e21598e9444053555227b2826e40e4709969c28 | dc5cba555cec8077c5d663b4cf8a70fd3ac3e7fb86a31010eeb8b1d2e28605bb | 2026-12-07 | P2 | snp-v060-S2-R-SPEC-r339 | E4, 2026-12-24 |
| vein-clot-tendency | condition | `<label> is an inherited tendency to form blood clots in the veins.` | 1c892b7d23cb6ec90998b7e0d85c87e2f9e2a54c101386d2a88bba5212e39370 | rs1799963 Prothrombin thrombophilia | genereviews:NBK1148 | blood clots in the veins | genereviews:NBK1148; NBK1148.html; text line 58 | 1e970267f66910317e66a938f900be31aa880e08e9c007c2418ddf067a1a5659 | 02589a304c43405fb94f32365c5329633bfa2597b197fd88147e9b599cb5d78c | 2026-12-23 | P2 | snp-v060-S2-R-SPEC-r339 | E4, 2026-12-24 |
| vein-clot-tendency | condition | `<label> is an inherited tendency to form blood clots in the veins.` | 1c892b7d23cb6ec90998b7e0d85c87e2f9e2a54c101386d2a88bba5212e39370 | rs1799963 Prothrombin thrombophilia | genereviews:NBK1148 | a tendency, not a certainty | genereviews:NBK1148; NBK1148.html; text line 58 | 047153b0c0433b709da98721a768c597afbc6921c717c6007773e46285ee14da | 02589a304c43405fb94f32365c5329633bfa2597b197fd88147e9b599cb5d78c | 2026-12-23 | P2 | snp-v060-S2-R-SPEC-r339 | E4, 2026-12-24 |
| vein-clot-tendency | condition | `<label> is an inherited tendency to form blood clots in the veins.` | 1c892b7d23cb6ec90998b7e0d85c87e2f9e2a54c101386d2a88bba5212e39370 | rs1799963 Prothrombin thrombophilia | genereviews:NBK1148 | inherited | genereviews:NBK1148; NBK1148.html; text line 67 | efa0f0fd82823246efe1defcd3e4007f67ca88056399e49a181afea3cff2d3bc | 02589a304c43405fb94f32365c5329633bfa2597b197fd88147e9b599cb5d78c | 2026-12-23 | P2 | snp-v060-S2-R-SPEC-r339 | E4, 2026-12-24 |
| vein-clot-tendency | condition | `<label> is an inherited tendency to form blood clots in the veins.` | 1c892b7d23cb6ec90998b7e0d85c87e2f9e2a54c101386d2a88bba5212e39370 | rs6025 Factor V Leiden thrombophilia | genereviews:NBK1368 | blood clots in the veins | genereviews:NBK1368; NBK1368.html; text line 69 | ed8de60b5b1dfe50033aa2da0f87707f4a727ddff095babda3b964ab4ae85dbc | 8bccd9441b27005b6adc30c9750895b24268db217a34c8dd42345abb86dc8145 | 2026-12-23 | P2 | snp-v060-S2-R-SPEC-r339 | E4, 2026-12-24 |
| vein-clot-tendency | condition | `<label> is an inherited tendency to form blood clots in the veins.` | 1c892b7d23cb6ec90998b7e0d85c87e2f9e2a54c101386d2a88bba5212e39370 | rs6025 Factor V Leiden thrombophilia | genereviews:NBK1368 | a tendency, not a certainty | genereviews:NBK1368; NBK1368.html; text line 80 | 2714fcb34d9200920657333ab5f649894918479a461d1e87737043cfdf24b030 | 8bccd9441b27005b6adc30c9750895b24268db217a34c8dd42345abb86dc8145 | 2026-12-23 | P2 | snp-v060-S2-R-SPEC-r339 | E4, 2026-12-24 |
| vein-clot-tendency | condition | `<label> is an inherited tendency to form blood clots in the veins.` | 1c892b7d23cb6ec90998b7e0d85c87e2f9e2a54c101386d2a88bba5212e39370 | rs6025 Factor V Leiden thrombophilia | genereviews:NBK1368 | inherited | genereviews:NBK1368; NBK1368.html; text line 80 | e388c785f9811068c5b686f2e4097420306b031075265e9dad091baa4ec71fb2 | 8bccd9441b27005b6adc30c9750895b24268db217a34c8dd42345abb86dc8145 | 2026-12-23 | P2 | snp-v060-S2-R-SPEC-r339 | E4, 2026-12-24 |
| oxalate-stones | condition | `<label> is a condition in which stones made of calcium oxalate form.` | 6edc089966ce05ec45ede6e9a1b54438788d01e742b6b7a80a45c364796d6211 | rs121908529 Primary hyperoxaluria, type I | medgen:C0268164 | stones made of calcium oxalate form | medgen:C0268164; medgen-esummary-r89.xml; C0268164 Definition | c32a108fcaf9b185fb193cd6af35f9b7891765db7d9e598104f6fff3505ded9e | b3046d9d7359d72bbc85af8c53c047fcd4baa305ae0e7b96cda90462eb4961b4 | 2026-11-14 | P2 | snp-v060-S2-R-SPEC-r339 | E4, 2026-12-24 |
| oxalate-stones | condition | `<label> is a condition in which stones made of calcium oxalate form.` | 6edc089966ce05ec45ede6e9a1b54438788d01e742b6b7a80a45c364796d6211 | rs185803104 Primary hyperoxaluria type 3 | medgen:C3150878 | stones made of calcium oxalate form | medgen:C3150878; medgen-esummary-r89.xml; C3150878 Definition | ab4d85dfef1b8252e5d0f228587929c0e2d4eeb2d555f895804fda87dda62700 | b3046d9d7359d72bbc85af8c53c047fcd4baa305ae0e7b96cda90462eb4961b4 | 2026-11-14 | P2 | snp-v060-S2-R-SPEC-r339 | E4, 2026-12-24 |
| oxalate-stones | condition | `<label> is a condition in which stones made of calcium oxalate form.` | 6edc089966ce05ec45ede6e9a1b54438788d01e742b6b7a80a45c364796d6211 | rs180177314 Primary hyperoxaluria, type II | medgen:C0268165 | stones made of calcium oxalate form | medgen:C0268165; medgen-esummary-r89.xml; C0268165 Definition | bb6ef00f5ca280712ef852f6be97118bb5b2ba7113987498a05feb56befcfeca | b3046d9d7359d72bbc85af8c53c047fcd4baa305ae0e7b96cda90462eb4961b4 | 2026-11-14 | P2 | snp-v060-S2-R-SPEC-r339 | E4, 2026-12-24 |
| ldl-cholesterol | measure | `<label> are a measure of the cholesterol that LDL particles hold.` | 870b3982cb621844eeb522d07a1d3476a96c429337256cd7cb523d32f63815b8 | rs11591147 LDL cholesterol levels | guideline:lpa-acc-aha-2026 | the cholesterol that LDL particles hold | guideline:lpa-acc-aha-2026; acc_aha_2026.html; text line 517 | dc077d4c37412dd7a204dc164c55f4ad34e7f236d71713bde7ba95bd9a2e3958 | e64559b60badb1d7b2d2d2c1d5c3d02196cd5e30eeb71fa37cfeb2cc778b645b | 2026-12-07 | P2 | snp-v060-S2-R-SPEC-r339 | E4, 2026-12-24 |
| ldl-cholesterol | measure | `<label> are a measure of the cholesterol that LDL particles hold.` | 870b3982cb621844eeb522d07a1d3476a96c429337256cd7cb523d32f63815b8 | rs11591147 LDL cholesterol levels | guideline:lpa-acc-aha-2026 | the cholesterol that LDL particles hold | guideline:lpa-acc-aha-2026; acc_aha_2026.html; text line 521 | 64f6f240d5f13e86467b6a935961b60f20a5bea66dcefe718bed4338b3ff9473 | e64559b60badb1d7b2d2d2c1d5c3d02196cd5e30eeb71fa37cfeb2cc778b645b | 2026-12-07 | P2 | snp-v060-S2-R-SPEC-r339 | E4, 2026-12-24 |
| hormone-precursor-form | measure | `<label> are a measure of a hormone precursor in its main circulating form.` | 780bb83c269cb6599cecbd090d3f65591e3fb2067f3387c52232285fd526c9bd | rs10741657 25-hydroxyvitamin D levels | pmid:29343764;pmid:37963177 | a hormone precursor | pmid:29343764; pubmed-pmid-batch-aa.xml; PMID 29343764 abstract | 2fa11c32d7b4789564b7db157cd3bbb3fcb998087c1ce485f9ef5c7369b760ba | 1ae663e09a9efe62b7bd515cd047c937c9df7ba6ab5536f73fb2e264a0e3a4ef | 2026-11-23 | P1 | snp-v060-S2-R-SPEC-r339 | E4, 2026-12-24 |
| hormone-precursor-form | measure | `<label> are a measure of a hormone precursor in its main circulating form.` | 780bb83c269cb6599cecbd090d3f65591e3fb2067f3387c52232285fd526c9bd | rs10741657 25-hydroxyvitamin D levels | pmid:29343764;pmid:37963177 | its main circulating form | pmid:37963177; pubmed-gwas.xml; PMID 37963177 abstract | 9816e0d6c3b58d2d316fc61c37def9779a066c1a2aebe4bc579989aaf26a13be | d7e44678c94b8016ce57d4e580c4ea58d3b22453ae7b2ccdc5dde8068ad46d0b | 2026-11-14 | P1 | snp-v060-S2-R-SPEC-r339 | E4, 2026-12-24 |
| lpa-particle | measure | `<label> are a measure of a particle that is similar to LDL and has one added protein strand. Its amount is set mostly by the LPA gene.` | 81590bf4809f6314ba7c009db101f4a1c45bca0df9dd7d223e503b90e4ca8c2c | rs10455872 Lipoprotein(a) levels | guideline:lpa-acc-aha-2026 | a particle similar to LDL with one added protein strand | guideline:lpa-acc-aha-2026; acc_aha_2026.html; text line 538 | afcf41b04dbc0086af4c9fad8ca07bce31ed4d46cf2a573c062778e21a94ee4c | e64559b60badb1d7b2d2d2c1d5c3d02196cd5e30eeb71fa37cfeb2cc778b645b | 2026-12-07 | P2 | snp-v060-S2-R-SPEC-r339 | E4, 2026-12-24 |
| lpa-particle | measure | `<label> are a measure of a particle that is similar to LDL and has one added protein strand. Its amount is set mostly by the LPA gene.` | 81590bf4809f6314ba7c009db101f4a1c45bca0df9dd7d223e503b90e4ca8c2c | rs10455872 Lipoprotein(a) levels | guideline:lpa-acc-aha-2026 | its amount is set mostly by the LPA gene | guideline:lpa-acc-aha-2026; acc_aha_2026.html; text line 538 | 55482a377a76d83a2726275cfce68f26ae2b297869eb77a128c0850b1da01e28 | e64559b60badb1d7b2d2d2c1d5c3d02196cd5e30eeb71fa37cfeb2cc778b645b | 2026-12-07 | P2 | snp-v060-S2-R-SPEC-r339 | E4, 2026-12-24 |
| lpa-particle | measure | `<label> are a measure of a particle that is similar to LDL and has one added protein strand. Its amount is set mostly by the LPA gene.` | 81590bf4809f6314ba7c009db101f4a1c45bca0df9dd7d223e503b90e4ca8c2c | rs10455872 Lipoprotein(a) levels | guideline:lpa-acc-aha-2026 | the Lp(a) of the passages is the Lipoprotein(a) of the label | guideline:lpa-acc-aha-2026; acc_aha_2026.html; text lines 334-335 | 789a198d41409b0826724af447ab8a0bdd858ba1db37b116be0a139852d19ba3 | e64559b60badb1d7b2d2d2c1d5c3d02196cd5e30eeb71fa37cfeb2cc778b645b | 2026-12-07 | P2 | snp-v060-S2-R-SPEC-r339 | E4, 2026-12-24 |
| aat-protein | measure | `<label> concerns alpha-one antitrypsin, a protein that circulates in the blood and blocks some enzymes.` | e355df0f5252ec4fdd71dd8d0b957edf1ef380eb4bff56ce8434f872ad860be3 | rs28929474 Alpha-one antitrypsin PiZ marker | guideline:serpina1-alpha1-foundation-2016 | a protein that circulates in the blood and blocks some enzymes | guideline:serpina1-alpha1-foundation-2016; alpha1_foundation_2016.html; text line 135 | 74c1311bc4cddf40f26c37e79e7640406f1b2f6f01d8e7a19ebad09348fcc4ed | 16d2755df76fde450730176c17071999d341e4a0ddd36f6bfd986d64e9d24fa8 | 2026-12-07 | P2 | snp-v060-S2-R-SPEC-r339 | E4, 2026-12-24 |
| cf-organs | condition | `<label> is a condition that affects several organ systems, among them the airways, the pancreas, the intestine and the sweat glands.` | d28a54bca252c2a91749ae4e38a5574a915ad65dbc8c48e9fa1328fe5f468bf1 | rs113993960 Cystic fibrosis | medgen:C0010674 | several organ systems: airways, pancreas, intestine, sweat glands | medgen:C0010674; C0010674.html; text line 75 | 3ac75c2615e74cc8658028387ac3aaed334dc085e03770ccc82714eb244bb592 | 6bb6fa8d873aac2f2a352e44cc2b5b65d4c9504a34fb3ba7b3f16e38e3baca1b | 2026-12-07 | P2 | snp-v060-S2-R-SPEC-r339 | E4, 2026-12-24 |
| gene-enzyme-medicines | gene | `<gene> is a gene for an enzyme that helps the body process some medicines.` | 5fb377d52e9edd634dcd9137f6ac2585536d92d400d32ea4b0832d0a74cb441c | CYP2C19 | guideline:cpic-cyp2c19-alleles;cpic:cyp2c19-lansoprazole | an enzyme | guideline:cpic-cyp2c19-alleles; allele-CYP2C19.json; $[0].findings | 4ab6c4a66a3eabf057bae602f6ad2a29528de0f500660481c7da52a24ebb40d5 | 86c76fe35fbb6f1f48eb9b2c22c99c2c3eda01fbe6192d271699c1f2d7dae08c | 2026-12-07 | P2 | snp-v060-S2-R-SPEC-r339 | E4, 2026-12-24 |
| gene-enzyme-medicines | gene | `<gene> is a gene for an enzyme that helps the body process some medicines.` | 5fb377d52e9edd634dcd9137f6ac2585536d92d400d32ea4b0832d0a74cb441c | CYP2C19 | guideline:cpic-cyp2c19-alleles;cpic:cyp2c19-lansoprazole | helps the body process some medicines | cpic:cyp2c19-lansoprazole; recommendation-CYP2C19-RxNorm_17128.json; $[2].implications.CYP2C19 | 25d39eba3930afc8e1bcf1c46132a296dbbb3655691975b02971c20e641198af | 9ffe420f28aaabfa0ef6f540fc172cd777183019045e633b3e3cea2947dfca65 | 2026-12-07 | P2 | snp-v060-S2-R-SPEC-r339 | E4, 2026-12-24 |
| gene-enzyme-medicines | gene | `<gene> is a gene for an enzyme that helps the body process some medicines.` | 5fb377d52e9edd634dcd9137f6ac2585536d92d400d32ea4b0832d0a74cb441c | CYP2C9 | guideline:cpic-cyp2c9-alleles;cpic:cyp2c9-celecoxib | an enzyme | guideline:cpic-cyp2c9-alleles; allele-CYP2C9.json; $[22].findings | 35b564593e056439977d0b0d8ecd5e64dd4889817ac10811fa4b6d4aefc6623a | 3c9a2d260b716151b6a421c48bbfa5d421914c386fa33dac3c36c58e0a678244 | 2026-12-07 | P2 | snp-v060-S2-R-SPEC-r339 | E4, 2026-12-24 |
| gene-enzyme-medicines | gene | `<gene> is a gene for an enzyme that helps the body process some medicines.` | 5fb377d52e9edd634dcd9137f6ac2585536d92d400d32ea4b0832d0a74cb441c | CYP2C9 | guideline:cpic-cyp2c9-alleles;cpic:cyp2c9-celecoxib | helps the body process some medicines | cpic:cyp2c9-celecoxib; recommendation-CYP2C9-RxNorm_140587.json; $[2].implications.CYP2C9 | 11ca9f9fbe1200b105915f2b971522e405afe27a6d5785aeab48a1de44906cd5 | a265f3338b4a6efd3007dbb32dc91e62fd914455fe630ec0b0325e1305a87a09 | 2026-12-07 | P2 | snp-v060-S2-R-SPEC-r339 | E4, 2026-12-24 |
| gene-enzyme-medicines | gene | `<gene> is a gene for an enzyme that helps the body process some medicines.` | 5fb377d52e9edd634dcd9137f6ac2585536d92d400d32ea4b0832d0a74cb441c | TPMT | guideline:cpic-tpmt-alleles;cpic:tpmt-mercaptopurine | an enzyme | guideline:cpic-tpmt-alleles; allele-TPMT.json; $[0].findings | 6e6f9d81e160228aaa6b9030b6480d51316d765b5b153694e2bbf4817d13a64d | 45ff0d8ddf19ee123efc39ebf50a2af508ddb31049a7ff4ecf9ec9a7af543b51 | 2026-12-07 | P2 | snp-v060-S2-R-SPEC-r339 | E4, 2026-12-24 |
| gene-enzyme-medicines | gene | `<gene> is a gene for an enzyme that helps the body process some medicines.` | 5fb377d52e9edd634dcd9137f6ac2585536d92d400d32ea4b0832d0a74cb441c | TPMT | guideline:cpic-tpmt-alleles;cpic:tpmt-mercaptopurine | helps the body process some medicines | cpic:tpmt-mercaptopurine; recommendation-TPMT-RxNorm_103.json; $[0].implications.TPMT | 1f19cc3289368f945513d7f850eb8829b7354f84ede9e3df06ccabb42b976147 | d23f61483e2ba15e95b34803708badcff96278b03997aa328b789887a3843ba6 | 2026-12-07 | P2 | snp-v060-S2-R-SPEC-r339 | E4, 2026-12-24 |
| gene-enzyme-medicines | gene | `<gene> is a gene for an enzyme that helps the body process some medicines.` | 5fb377d52e9edd634dcd9137f6ac2585536d92d400d32ea4b0832d0a74cb441c | TPMT | guideline:cpic-tpmt-alleles;cpic:tpmt-mercaptopurine | helps the body process some medicines | -; gene-result-TPMT.json; $[0].consultationtext | cfe97ae97aa506d5b824a063a393424a1ecced57b3ed14c3dd51e4ebee9e7db1 | 834681db6a701035d2cf990e6063c18369c7c21785ed2f994790abcd28393b9a | 2026-12-07 | P2 | snp-v060-S2-R-SPEC-r339 | E4, 2026-12-24 |
| gene-transport-medicines | gene | `<gene> is a gene for a protein that transports some medicines.` | 84840d798ae9dde09360f0d76dea81bb54d9753b55510728ed3302eede872adc | SLCO1B1 | guideline:cpic-slco1b1-alleles | a protein that transports some medicines | guideline:cpic-slco1b1-alleles; allele-SLCO1B1.json; $[1].findings | 35316103763b368bf07b01edd9fb05d0f26858ad2b3455afa67d7bb21daacbba | 3e23e9acdfca3d34411c16c6972f91018c3c0b70a9c0342798336c48a0848d06 | 2026-12-07 | P2 | snp-v060-S2-R-SPEC-r339 | E4, 2026-12-24 |
| gene-transport-medicines | gene | `<gene> is a gene for a protein that transports some medicines.` | 84840d798ae9dde09360f0d76dea81bb54d9753b55510728ed3302eede872adc | SLCO1B1 | guideline:cpic-slco1b1-alleles | a protein that transports some medicines | guideline:cpic-slco1b1-alleles; allele-SLCO1B1.json; $[41].findings | ab9e6f03b170ed6ac43bfe9220846dc8e9ac962218e5656b857fe720728eb971 | 3e23e9acdfca3d34411c16c6972f91018c3c0b70a9c0342798336c48a0848d06 | 2026-12-07 | P2 | snp-v060-S2-R-SPEC-r339 | E4, 2026-12-24 |
| gene-medicine-effect | gene | `<gene> is a gene that influences what some medicines do in the body.` | 7703a9a6b56001d4cfe4da005dfded6e3de645eaa3948435bb5e748042b27d02 | DPYD | cpic:dpyd-fluorouracil | influences what some medicines do in the body | cpic:dpyd-fluorouracil; recommendation-DPYD-RxNorm_4492.json; $[3].implications.DPYD | 813d189d9d864dc515f1d7307c70c20cc4723d5691486eaf8254b684ef74a44e | 0d8a5a15a769bb8d43c8f539595ef512f65764f717f5b950b7da23f82c4202c8 | 2026-12-07 | P2 | snp-v060-S2-R-SPEC-r339 | E4, 2026-12-24 |
| gene-medicine-effect | gene | `<gene> is a gene that influences what some medicines do in the body.` | 7703a9a6b56001d4cfe4da005dfded6e3de645eaa3948435bb5e748042b27d02 | DPYD | cpic:dpyd-fluorouracil | influences what some medicines do in the body | -; gene-result-DPYD.json; $[1].consultationtext | 55fac43c7048747abc9bcb3d6265bb4151ee024709c090f48e5888ecdb0c9137 | 7006a1953897c840ab4330e1aedf4f9faf80927d014ed18776be63bb956db494 | 2026-12-07 | P2 | snp-v060-S2-R-SPEC-r339 | E4, 2026-12-24 |
| gene-medicine-effect | gene | `<gene> is a gene that influences what some medicines do in the body.` | 7703a9a6b56001d4cfe4da005dfded6e3de645eaa3948435bb5e748042b27d02 | NUDT15 | cpic:nudt15-mercaptopurine | influences what some medicines do in the body: one contrast of the two places $[0] and $[1] of one file | cpic:nudt15-mercaptopurine; recommendation-NUDT15-RxNorm_103.json; $[0] | 21fd6cccf6d92249086a704e7e64a51b4c49e1f42a3234a370766d1d63d702c4 | d23f61483e2ba15e95b34803708badcff96278b03997aa328b789887a3843ba6 | 2026-12-07 | P2 | snp-v060-S2-R-SPEC-r339 | E4, 2026-12-24 |
| gene-medicine-effect | gene | `<gene> is a gene that influences what some medicines do in the body.` | 7703a9a6b56001d4cfe4da005dfded6e3de645eaa3948435bb5e748042b27d02 | NUDT15 | cpic:nudt15-mercaptopurine | influences what some medicines do in the body: one contrast of the two places $[0] and $[1] of one file | cpic:nudt15-mercaptopurine; recommendation-NUDT15-RxNorm_103.json; $[1] | 3d699098c0540508fac438927978e6eacbcd2afaf234511f98175b4ab477d50a | d23f61483e2ba15e95b34803708badcff96278b03997aa328b789887a3843ba6 | 2026-12-07 | P2 | snp-v060-S2-R-SPEC-r339 | E4, 2026-12-24 |
| gene-medicine-effect | gene | `<gene> is a gene that influences what some medicines do in the body.` | 7703a9a6b56001d4cfe4da005dfded6e3de645eaa3948435bb5e748042b27d02 | NUDT15 | cpic:nudt15-mercaptopurine | influences what some medicines do in the body | -; gene-result-NUDT15.json; $[2].consultationtext | 0dc19a8f669af175b613842a39c9630f391db0fe1ef66573b02e02eaacf673c3 | f90b938bb42e678d194f5471066e4131c54e9a84b7783463a15ea80802a6603c | 2026-12-07 | P2 | snp-v060-S2-R-SPEC-r339 | E4, 2026-12-24 |
| gene-medicine-effect | gene | `<gene> is a gene that influences what some medicines do in the body.` | 7703a9a6b56001d4cfe4da005dfded6e3de645eaa3948435bb5e748042b27d02 | ABCG2 | guideline:cpic-abcg2-alleles;cpic:abcg2-rosuvastatin | influences what some medicines do in the body | guideline:cpic-abcg2-alleles; allele-ABCG2.json; $[1].findings | de9f1a9d94badbe74ba0ec981e78e97a338c05dfd4b794eacf8fa86c5639ab88 | 99d24317f2013b6b207db9782d44a16e2ce3c0e4e8effb09123ffdd180a85e52 | 2026-12-07 | P2 | snp-v060-S2-R-SPEC-r339 | E4, 2026-12-24 |
| gene-medicine-effect | gene | `<gene> is a gene that influences what some medicines do in the body.` | 7703a9a6b56001d4cfe4da005dfded6e3de645eaa3948435bb5e748042b27d02 | ABCG2 | guideline:cpic-abcg2-alleles;cpic:abcg2-rosuvastatin | influences what some medicines do in the body | cpic:abcg2-rosuvastatin; recommendation-ABCG2-RxNorm_301542.json; $[1].implications.ABCG2 | cfb45a72fdbd8f6fc4eee964cb8bb2602a997ade79bd14e04132348d6ca2ddcf | 5ef4853e1b6eed1ae6d316250422028a03e9f9f551c3ca025dcefb9dd29fcd87 | 2026-12-07 | P2 | snp-v060-S2-R-SPEC-r339 | E4, 2026-12-24 |
| phenylalanine-buildup | condition | `<label> is an inherited condition in which the amino acid phenylalanine builds up in the blood.` | 5d82d968876e63fad872e2ce566c16102dcf7b55af77343f46b5a95063c62149 | rs1801152 Phenylketonuria | genereviews:NBK1504 | builds up in the blood | genereviews:NBK1504; 217-genereviews-NBK1504.pdf; text lines 358-359 | 320386414a49b1ae2c6094f061bdb2f284203f5bb9a9a82fe8d9426ac15a4ba8 | 0f25ff0e2f9eb2f001cd719b661da2ef7a3916cac0896eb2632c569d6fb1f72e | 2026-12-30 | P2 | snp-v070-S3-R-SPEC-r462 | D-texts, 2026-12-31 |
| phenylalanine-buildup | condition | `<label> is an inherited condition in which the amino acid phenylalanine builds up in the blood.` | 5d82d968876e63fad872e2ce566c16102dcf7b55af77343f46b5a95063c62149 | rs1801152 Phenylketonuria | genereviews:NBK1504 | inherited | genereviews:NBK1504; 217-genereviews-NBK1504.pdf; text line 72 | ffb81d3e26ad6d7fcce9bfc7db28b6c5bc09ce88e6b2c753b35a10c83dcb4f1d | 0f25ff0e2f9eb2f001cd719b661da2ef7a3916cac0896eb2632c569d6fb1f72e | 2026-12-30 | P2 | snp-v070-S3-R-SPEC-r462 | D-texts, 2026-12-31 |
| phenylalanine-buildup | condition | `<label> is an inherited condition in which the amino acid phenylalanine builds up in the blood.` | 5d82d968876e63fad872e2ce566c16102dcf7b55af77343f46b5a95063c62149 | rs1801152 Phenylketonuria | genereviews:NBK1504 | phenylalanine is an amino acid | genereviews:NBK1504; 217-genereviews-NBK1504.pdf; text line 541 | d62b0474bcbbfa56f716f1c19cfac95610b3675b7900f2bb2598e6fe048613b0 | 0f25ff0e2f9eb2f001cd719b661da2ef7a3916cac0896eb2632c569d6fb1f72e | 2026-12-30 | P2 | snp-v070-S3-R-SPEC-r462 | D-texts, 2026-12-31 |
| creatine-making | condition | `<label> is an inherited condition that disturbs how the body makes creatine.` | c062c5e1efa38d275a54fa7f0fb967f2dea94ba8172a74cc1346b573bc4b4317 | rs80338737 Arginine:glycine amidinotransferase deficiency | genereviews:NBK3794 | a disorder of creatine synthesis | genereviews:NBK3794; 209-genereviews-NBK3794.pdf; text lines 12-13 | a96f095059233260b967e142960233f91d87e24ebbcfc155441e305092bed966 | 789ae1399f3e22abd38602b576d7cefdaecf77e61bfc89f22027e7844c1623d2 | 2026-12-30 | P2 | snp-v070-S3-R-SPEC-r462 | D-texts, 2026-12-31 |
| creatine-making | condition | `<label> is an inherited condition that disturbs how the body makes creatine.` | c062c5e1efa38d275a54fa7f0fb967f2dea94ba8172a74cc1346b573bc4b4317 | rs80338737 Arginine:glycine amidinotransferase deficiency | genereviews:NBK3794 | inherited | genereviews:NBK3794; 209-genereviews-NBK3794.pdf; text lines 38-39 | 999c8f0a74d3934345167f0aa4c402caa66fc36e95759e954fa10795330ac703 | 789ae1399f3e22abd38602b576d7cefdaecf77e61bfc89f22027e7844c1623d2 | 2026-12-30 | P2 | snp-v070-S3-R-SPEC-r462 | D-texts, 2026-12-31 |
| retina-degeneration | condition | `<label> is an inherited condition in which the retina of the eye degenerates over time.` | b9d81e651be63c39513bb93d558173486b6c67246f4db9b4765bd3ea233438a7 | rs62653012 RPE65-related recessive retinopathy | genereviews:NBK549574 | degeneration of the retina | genereviews:NBK549574; 208-genereviews-NBK549574.pdf; text line 5 | 274a74035b1ae6ed940db8f00f8cdbc820e7749844fa03680b820c3fbd3afce6 | 049c8f1322f6ce979dedcf5c93b3dcc4fb8a6e9a7410ae7dda139b6687210ce0 | 2026-12-30 | P2 | snp-v070-S3-R-SPEC-r462 | D-texts, 2026-12-31 |
| retina-degeneration | condition | `<label> is an inherited condition in which the retina of the eye degenerates over time.` | b9d81e651be63c39513bb93d558173486b6c67246f4db9b4765bd3ea233438a7 | rs62653012 RPE65-related recessive retinopathy | genereviews:NBK549574 | inherited | genereviews:NBK549574; 208-genereviews-NBK549574.pdf; text lines 61-62 | 484280c71218baec7542f46b45742362c3532219cacf95ff7a7563e1ec7409a3 | 049c8f1322f6ce979dedcf5c93b3dcc4fb8a6e9a7410ae7dda139b6687210ce0 | 2026-12-30 | P2 | snp-v070-S3-R-SPEC-r462 | D-texts, 2026-12-31 |
| retina-degeneration | condition | `<label> is an inherited condition in which the retina of the eye degenerates over time.` | b9d81e651be63c39513bb93d558173486b6c67246f4db9b4765bd3ea233438a7 | rs62653012 RPE65-related recessive retinopathy | genereviews:NBK549574 | over time | genereviews:NBK549574; 208-genereviews-NBK549574.pdf; text lines 228-230 | f3cd8398af7978baa4f11540715590ef58e6eb96449cc966a927587e2e59ca12 | 049c8f1322f6ce979dedcf5c93b3dcc4fb8a6e9a7410ae7dda139b6687210ce0 | 2026-12-30 | P2 | snp-v070-S3-R-SPEC-r462 | D-texts, 2026-12-31 |

rs1799807 ("Deficiency of butyrylcholinesterase") has no explanation text in v0.6.0: its only captured support is a ClinVar record, whose id form a content field does not accept (owner decision E6, 2026-12-24).

### T11 Direction table

One row per panel entry that carries `direction` (RD-12). `value` is derived from the T4 rows of the entry that count
for its effect allele and label: all of them must give one direction. `counted T4 rows` names those rows and
`source ids` holds the GWAS Catalog accessions and PubMed ids of those rows that the entry's T1 sources cell names.
The owner approves each value (`owner decision`). An entry without a row has no `direction` field.

| rsID | effect allele (fwd, GRCh37) | label | value | counted T4 rows | source ids | owner decision |
|---|---|---|---|---|---|---|
| rs11591147 | T | LDL cholesterol levels | lower | a14755030;a80057298;a93377763;a93518615;a101329191;a101331236;a216839734 | gwas:GCST000134;gwas:GCST006612;gwas:GCST90239659;gwas:GCST90827842;pmid:18193044;pmid:30275531;pmid:34887591;pmid:39091897 | E5, 2026-12-24 |
| rs10741657 | A | 25-hydroxyvitamin D levels | higher | a27362261;a64666345 | gwas:GCST005367;gwas:GCST012014;pmid:29343764;pmid:33382404 | E5, 2026-12-24 |

### Frequency records

One record per entry whose captured gnomAD v2.1.1 answer the content list stores (RD-26, RD-84): the variant id, the
dataset that supplied `gnomad_af`, and for each of the two datasets whether the variant was found, its filters, `ac`,
`an`, the `af` text as captured and `ac`/`an` of each group. `-` marks a value that the answer does not hold. The
genome `sas` group is left out of a record where the capture gives it as 0 and 0 (RD-26 item 3). The values are
checked against the capture by an offline check outside the repository, and the list is checked against this table.

| rsID | variant id | gnomad_af dataset | dataset | found | filters | ac | an | af | afr | amr | asj | eas | fin | nfe | sas |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| rs1800562 | 6-26093141-G-A | genome | exome | yes | none | 8344 | 251236 | 0.033211800856565145 | 174/16256 | 469/34588 | 118/10076 | 2/18394 | 755/21636 | 6518/113534 | 68/30616 |
| rs1800562 | 6-26093141-G-A | genome | genome | yes | none | 1200 | 31372 | 0.038250669386714266 | 86/8706 | 25/842 | 6/290 | 1/1558 | 124/3472 | 917/15416 | - |
| rs1799963 | 11-46761055-G-A | genome | exome | no | - | - | - | - | - | - | - | - | - | - | - |
| rs1799963 | 11-46761055-G-A | genome | genome | yes | none | 265 | 31396 | 0.008440565677156326 | 24/8716 | 15/848 | 4/290 | 0/1558 | 16/3476 | 192/15422 | - |
| rs1799807 | 3-165548529-T-C | genome | exome | yes | none | 3044 | 250996 | 0.012127683309694179 | 60/16250 | 312/34480 | 175/10068 | 1/18382 | 265/21602 | 2026/113498 | 99/30606 |
| rs1799807 | 3-165548529-T-C | genome | genome | yes | none | 341 | 31396 | 0.01086125621098229 | 25/8712 | 12/848 | 3/290 | 0/1560 | 36/3476 | 251/15422 | - |
| rs121908529 | 2-241810850-G-A | genome | exome | yes | none | 118 | 210718 | 0.0005599901289875569 | 1/12844 | 4/30630 | 2/9260 | 0/15948 | 3/18020 | 102/92618 | 3/26078 |
| rs121908529 | 2-241810850-G-A | genome | genome | yes | none | 18 | 31366 | 0.000573869795319773 | 3/8698 | 0/848 | 0/290 | 0/1560 | 1/3474 | 14/15410 | - |
| rs185803104 | 10-99359925-G-T | genome | exome | yes | none | 312 | 251412 | 0.0012409908834900482 | 7/16252 | 45/34592 | 0/10078 | 0/18394 | 13/21644 | 239/113698 | 0/30616 |
| rs185803104 | 10-99359925-G-T | genome | genome | yes | none | 25 | 31368 | 0.0007969905636317266 | 3/8696 | 1/846 | 0/290 | 0/1554 | 1/3476 | 18/15418 | - |
| rs180177314 | 9-37429729-G-A | exome | exome | yes | none | 29 | 251456 | 0.00011532832781878341 | 0/16254 | 0/34592 | 0/10078 | 0/18392 | 0/21646 | 1/113738 | 28/30616 |
| rs180177314 | 9-37429729-G-A | exome | genome | no | - | - | - | - | - | - | - | - | - | - | - |
| rs11591147 | 1-55505647-G-T | genome | exome | yes | none | 2341 | 196220 | 0.011930486188971563 | 28/11560 | 189/29350 | 42/9042 | 0/14742 | 717/17188 | 1270/84162 | 29/25034 |
| rs11591147 | 1-55505647-G-T | genome | genome | yes | none | 441 | 31400 | 0.014044585987261146 | 25/8710 | 4/848 | 2/290 | 0/1560 | 163/3476 | 231/15430 | - |
| rs113993960 | 7-117199644-ATCT-A | genome | exome | yes | none | 1776 | 251256 | 0.007068487916706467 | 48/16248 | 127/34578 | 56/10078 | 0/18392 | 48/21600 | 1394/113626 | 61/30608 |
| rs113993960 | 7-117199644-ATCT-A | genome | genome | yes | none | 251 | 31374 | 0.008000254988206796 | 17/8710 | 8/848 | 2/290 | 0/1556 | 13/3474 | 204/15408 | - |

## Reserves and goals

Two to three reserves per group are fully sourced rows with decision `reserve`.
They satisfy every inclusion criterion and are never in the targets file, so a
poor coverage outcome can be answered by swapping reserves in without learning
which markers were missing.

Reserves recorded for v0.2.0:

- Health group: none. Every health-candidate row in the pool is either included or excluded above; no further row reaches every inclusion criterion.
- Trait group: none. No pool trait row has replicated, orientation-verified evidence under the curated label, so none is a fully sourced reserve.

For v0.3.0 no `reserve` row remains: rs10741657 (CYP2R1, trait group) was a staged inclusion (owner decision T-1) and is now `included` with its targets entry. The CYP2R1 build input is derived from eligible main-effect rows only, so no intake-interaction or other-trait accession (such as GCST005366) is in the build input, and a test covers the one-publication case; the `vitamin d levels` alias stays (owner decision on review finding R141-F2).

For v0.1.0 no candidate remained that met every criterion for a reserve, so the record holds no reserve rows; the reserve rules above apply to later panels.

## Limitations

This record documents public-database evidence only.
For every marker, array presence is not verified: no public array manifest is in the evidence pack.
The report must never state that a marker is on the array.
Whether the panel is adequate is the owner's aggregate coverage judgment (counts only). No reserves exist for v0.1.0, so a coverage-poor outcome has no reserve swap. The pair rule trusts the captured placements and the
curated alias file; an unmapped record is listed but cannot be judged by the
checker, so a human reviewer reads every `?` item. Independence of cohorts is
conservative: when it cannot be shown from captured text, rows form one group.
Nothing here is medical advice, and no result is a diagnosis.

For the v0.1.0 curation the pool was the 23 DRAFT rsIDs of `data/targets.carrier.json` and `data/targets.traits.json`; no marker was added. The health rows keep carrier or association wording only, and no entry states a diagnosis or an absolute risk. Effect alleles were re-derived from the complete dbSNP GRCh37 allele set in N0d; the curated condition is attributed through a per-condition ClinVar record (RCV) whose condition names the curated label by the alias-file semantics, and that record's significance and stars are used, never the VCV aggregate (D-54-3); the strict other-condition outcome applies when no RCV names it. The alias file was extended with three reviewed synonyms and two aliases that named a different, bleeding disorder were removed (D-54-2). Palindromic reference/effect pairs (A/T or C/G) are excluded by default with reason code `palindromic` (D-54-1). In the v0.1.0 curation every trait row was excluded: each pigmentation trait is ancestry-informative, and no other trait has a replicated, orientation-verified association under the curated label. For v0.2.0 the pool grew by eleven candidates to 34 T1 rows, of which five were included and six excluded. Included as `carrier_status` (category `carrier`): rs1799807 (BCHE), rs121908529 (AGXT), rs185803104 (HOGA1) and rs180177314 (GRHPR). Included as `trait` (category `trait`): rs11591147 (PCSK9); the inclusion rests on the Replication rule rows in T4 (three independent groups), and the marker is judged not ancestry-informative under criterion 8. Excluded with reason code `inheritance-unresolved`: rs61752717, rs28940579, rs28940578, rs104895097, rs28940580 and rs104895085 (MEFV). No reserves exist for v0.2.0 either: none of its rows is a `reserve`. For v0.3.0 the pool grew by ten candidates to 44 T1 rows, of which two were included, none is a reserve and eight were excluded. Included as `trait` (category `trait`): rs10741657 (CYP2R1), by owner decision T-1; the inclusion rests on the Replication rule rows in T4 (two independent groups), and the marker is judged not ancestry-informative under criterion 8 (spread 0.162, below the 0.20 threshold). Included as `discussion_prompt` (category `prompt`): rs10455872 (LPA), as the one-time blood test prompt of the guideline record lpa-acc-aha-2026 (owner decision r223 answer 6), staged in `data/targets.release-fast-track.json` and not shipped. Excluded with reason code `single-study`: rs3798220 (LPA) and rs2282679 (GC). Excluded with reason code `no-independent-confirmation`: rs601338 (FUT2), rs6795970 (SCN10A) and rs174537 (MYRF). Excluded with reason code `evidence-not-in-pack`: rs6544713 (ABCG8). Excluded with reason code `ancestry-informative`: rs1801133 (MTHFR). Excluded with reason code `palindromic`: rs11887534 (ABCG8). For v0.4.0 the pool grew by four candidates to 48 T1 rows, of which none was included, none is a reserve and four were excluded. Excluded with reason code `no-independent-confirmation`: rs10757278 (CDKN2B-AS1) and rs2200733 (PITX2). Excluded with reason code `single-study`: rs11209026 (IL23R) and rs4245791 (ABCG8). No disease association met the disease-association contract, so the release panel has no disease entry. For v0.5.0 the pool grew by twenty pharmacogenomics rows to 68 T1 rows: the twelve defining markers of seven genes were included and are staged in `data/targets.release-pgx.json`, which the shipped panel does not read until S4; seven rows were excluded and one is deferred. For v0.5.0 the fast-track and carrier-batch curation added twenty-six rows to 94 T1 rows, all excluded: one discussion-prompt candidate and the twenty-five carrier rows of the S0 batch; it also moved the decisions of eight earlier rows, and the two included discussion prompts are staged in `data/targets.release-fast-track.json`, which the shipped panel does not read until S4. S4 merge item (owner answer C1 of S3 fix round 1, r241): the gates that count or compare shipped rows ignore the T1 rows of the entries staged in `data/targets.release-fast-track.json`, keyed by that file's rsIDs, so a staged entry does not count toward the included-row bound of seven per category; the carrier bound and the shipped-row pins apply again to the merged panel; the owner decides whether to raise the bound or drop an entry. Whether the resulting panel is adequate is the owner's aggregate coverage judgment (counts only).

For v0.7.0 no candidate was added and T1 keeps 94 rows; 47 of them were judged again, and what the paragraphs above say about those rows describes the versions they name. Three carrier rows are included and merged into the release panel from `data/targets.release-v070.json`: rs1801152 (PAH), rs80338737 (GATM) and rs62653012 (RPE65). Each reads one allele of its gene, so a result without it does not exclude carrier status. No gnomAD frequency figure is held for any of the three: each lookup answered "Variant not found", which is not a zero. None of the other 44 rows is included: thirteen as `no-independent-confirmation`, ten as `owner-declined`, nine as `inheritance-unresolved`, four as `inheritance-out-of-scope`, three as `single-study`, two as `evidence-not-in-pack`, and one as `palindromic`, one as `no-guideline` and one as `drug-not-named`. rs1801133 is one of the two `evidence-not-in-pack` rows. The non-GWAS replication route was not judged for the trait rows, because publication text was not read. A trait row that is ancestry-informative keeps that screen record in its rationale; owner decision O1 of the v0.7.0 run lifts the default exclusion, so it is no longer the reason code.

## Provenance block

Facts for the whole panel, recorded once for each evidence pack.

- Evidence pack ids: N0a (netpack-N0-review), N0b (netpack-N0b-review), N0c (netpack-N0c-review), N0d (netpack-N0d-review)
- Pack manifest sha256: N0a 0f14e7ae0e18b3ccbaf8914c951033aa4d2742a0e394b5e2857ee99fed15e908; N0b 13e94d7a39f38b148e821cc4ed692bb4b75fcb90f5445ffe05d37f63d34069dd; N0c bc47ad43c6a2ad1b3622df65a17a93a0335455485fe951d8e3d75a88148c4b48; N0d 2a69bcfbbabb2b10da5882f2c914ca62528352783e1f7aaf6b6dcad75b1dbb77
- Retrieval dates (UTC, ISO): 2026-11-09; v0.2.0 pack 2026-11-14; v0.3.0 pack 2026-11-23; v0.4.0 pack 2026-11-25
- v0.2.0 evidence pack: evidence/v0.2.0 (outside the repository), frozen manifest MANIFEST.sha256 sha256 0966f825ba9dcb7a9eb01761bd1f77c731ceca70a05dbb9d1ca47425ff04c4f0 (62 entries); captured 2026-11-14 (UTC); used for the five v0.2.0 candidates
- v0.3.0 evidence pack: evidence/v0.3.0 (outside the repository), frozen manifest MANIFEST.sha256 sha256 a67ffeea8f69210b9e79816a5e4b357f052a62a7b82e563e88825725dd704882 (121 entries); captured 2026-11-23T02:52:26Z to 2026-11-23T03:21:33Z (UTC; frozen 2026-11-22 at the owner's -05:00 offset); dbSNP variation-API records, GWAS Catalog REST v2 association pages and study records, gnomAD v2.1.1 GraphQL answers and one PubMed abstract batch; the GWAS Catalog release was not recorded; no public array manifest was found; used for the ten v0.3.0 rows
- v0.3.0 supplement: evidence/v0.3.0-supp1 (outside the repository), MANIFEST.sha256 sha256 945768a5ffa75ea9906c895eff18d7125d0bf46bbcb409d8fccd913270719567 (2 entries): gnomAD v2.1.1 answers for 11-14914878-A-G (sha256 207e51d597bd10f6054b70fe6b00c0bbf5ed85630dec04782afdf7eafac4fb25) and 11-14914878-A-C (sha256 4fb38a733d7e6f1b61444803ec5f9a8266004115c963e1b80aacb4cd8df77e2e, "Variant not found"), used for the rs10741657 ancestry screen
- v0.3.0 pack defect: the derived file placements.tsv gives rs10741657 on an alternate scaffold, and gnomad-variant-ids.tsv follows it; the T1 row uses the raw dbSNP record (NC_000011.9) and takes no value from either derived file; the pack is not edited
- v0.4.0 evidence pack: evidence/v0.4.0 (outside the repository), frozen manifest MANIFEST.sha256 sha256 8895f896ccba13e1f9dfbd7bd1d23b38357cda1aa3386608003dffb0b8870802 (81 entries); captured 2026-11-25 (UTC); dbSNP variation-API records, GWAS Catalog REST v2 association pages and study records, PubMed abstracts and gnomAD v2.1.1 GraphQL answers for the four disease candidates, their context rsIDs and the rs11887534 identity record; the GWAS Catalog release is not recorded and no public array manifest was found; used only for the four excluded disease rows (decisions S2-T1 to S2-T4 in docs/loop-spec.md)
- v0.5.0 evidence packs (outside the repository, read-only, each verified with `shasum -a 256 -c MANIFEST.sha256` before use): `evidence/v0.5.0` (762 entries), frozen manifest sha256 7831cd381d84bff9bf4b543eb10bf75d2338895f8cb57f7bec99183a4fb30133, captured 2026-12-07T03:00:44Z to 2026-12-07T03:37:46Z; `evidence/v0.5.0-supp1` (5 entries), ee53afbf0c8f3a328400d1ab7a62c54e6ba319e24d3ae44a5cd994738db028a3, the CPIC license statement; `evidence/v0.5.0-supp2` (144 entries), 3e35093618e42ce8a037a9b824fb3e53dd3cb4918609eed6d29bfbd343432fa1, captured 2026-12-07T13:51:41Z to 2026-12-07T21:31:12Z, with the guideline records of the two staged discussion prompts (identifier and hashes only, record sha256 cfda83a04ad520191ad1705e609d64430330878cd7030d6fd65a45f1d73b45cb for lpa-acc-aha-2026 and c01c7d2d21c2eeb1e1875ffa6286897705248fe8ede2ff45baebdc21835875e5 for serpina1-alpha1-foundation-2016; no guideline text is stored). They back the PGx rows staged in `data/targets.release-pgx.json` and the fast-track and carrier-batch rows, whose two included prompts are staged in `data/targets.release-fast-track.json`; the shipped panel reads neither file
- v0.5.0 supplement 3 (outside the repository, read-only, verified with `shasum -a 256 -c MANIFEST.sha256` before use): `evidence/v0.5.0-supp3` (9 entries), frozen manifest sha256 7d74affa19847cc048a249e8ad11c899504a30196e95e37cf9e8149bbb1086d4, captured 2026-12-08T13:10:21Z to 2026-12-08T13:11:19Z, holds the per-condition ClinVar records of VCV 15333 and VCV 7105 and the derived evidence entries; the staged CFTR evidence entry in `data/targets.release-fast-track.json` derives from it, and the shipped panel reads neither
- v0.3.0 panel rebuild (S2): the ninth entry rs10741657 was added to the release panel from the packs above, with the eight v0.2.0 entries unchanged; the build inputs, cache assembly, capture times and pack digests are recorded under "Release panel build"
- v0.6.0 frequency capture: gnomAD v2.1.1 (`gnomad_r2_1`) answers for eight variant ids and the gnomAD v2.1 news page, fetched 2026-12-24 (UTC) in the one approved network step of the run; outside the repository; manifest.json sha256 931cddbb0f5ebaeefb4c63cb7b59444ec8013b4a3bb5276c486f513ccaf214c8. The manifest names 18 files, the statement file gnomad-v2-1-news.html among them (sha256 bc4626df221eafb340bc49abcf2d5c76a293190e21327194033dda46ac664a79); with the manifest the capture holds 19 files. data/targets.release-content.json stores the manifest hash.
- v0.7.0 successor frequency capture: `v0.7.0-frequency` (135 files; outside the repository; read-only), manifest.json sha256 6f9bea7a8de509a2a447728a770e12131f2e2285d52dce812d8a19b324a5adc1, the successor of the unchanged v0.6.0 capture; its statement file gnomad-v2-1-news.html is the same file (sha256 bc4626df221eafb340bc49abcf2d5c76a293190e21327194033dda46ac664a79). data/targets.release-content.json stores this manifest hash. Its answers for the eight stored frequency records equal them and the v0.6.0 answers, and its lookups of rs1801152, rs80338737 and rs62653012 answer "Variant not found".
- v0.6.0 text sources saved by hand: two GeneReviews pages that no evidence pack holds, saved by the owner in a browser on 2026-12-23 and kept outside the repository: NBK1148.html ("Prothrombin Thrombophilia", https://www.ncbi.nlm.nih.gov/books/NBK1148/, sha256 02589a304c43405fb94f32365c5329633bfa2597b197fd88147e9b599cb5d78c) and NBK1368.html ("Factor V Leiden Thrombophilia", https://www.ncbi.nlm.nih.gov/books/NBK1368/, sha256 8bccd9441b27005b6adc30c9750895b24268db217a34c8dd42345abb86dc8145). They are in no pack manifest; these two hashes are their record.
- Source release identifiers: dbSNP GRCh37 placements and full refsnp allele sets (N0d), ClinVar variant_summary + VCV/RCV records, GWAS Catalog associations and study records, GeneReviews chapters and MedGen concepts, all captured 2026-11-09
- v0.7.0 S1 captures (outside the repository, read-only; recorded in `docs/loop-spec.md`): `v0.7.0-carrier` (433 files), manifest sha256 85fcd0e7ed75e0603e6871198287936dc56eacccee5b1470dbf5e6e005a05176, 2026-12-30; `v0.7.0-trait` (653 files), manifest sha256 b34dfde933a31394eb8e0d3955126e2fe0465e3e465c50bdc5f75130a974d162, 2026-12-30; `v0.7.0-frequency` (135 files), manifest.json sha256 6f9bea7a8de509a2a447728a770e12131f2e2285d52dce812d8a19b324a5adc1, new requests 2026-12-30. The S2 curation read structured database records of these captures and no publication text; `data/targets.release-v070.json` derives from the carrier and frequency captures.

## Curated evidence file

`data/targets.release-evidence.json` mirrors, for each included carrier target,
the attributing per-condition ClinVar record (RCV) already cited in that row's
T1 sources and T5 index: the curated condition label, the RCV id, that RCV's
classification text and review status exactly as captured, and its star count.
The release build reads it with `--curated-evidence`, uses that record in place
of the `variant_summary` aggregate for the entry's ClinVar block, and never
marks a trait target's ClinVar evidence matched. A release-format targets file
with a carrier entry refuses to build without the flag.

## Release panel build

The release panel is the reproducible build of the curated targets
`data/targets.release.json` against frozen public-evidence packs, committed
byte-for-byte as `data/targets.release-panel.json`. The file is a built
artifact, not a hand-edited curation record; its `targets.*`-style name is a
documented limitation (it shares the curated-targets naming pattern only).

The v0.1.0 build had three entries (pack N1). The v0.2.0 build had eight: the
three v0.1.0 entries (rs1800562, rs1799963, rs6025) reuse the N1 cache rows
unchanged, and the five new entries (rs1799807, rs121908529, rs185803104,
rs180177314, rs11591147) take their data from the v0.2.0 evidence pack. The
three v0.1.0 entries are identical to the v0.1.0 panel. The v0.3.0 build has
nine entries: the eight v0.2.0 entries, unchanged and in their order, and
rs10741657 (CYP2R1), appended as the ninth entry from the v0.3.0 packs.

- Evidence packs: N1 (public-reference request list approved 2026-11-11; the pack stays outside the repository) for the three v0.1.0 entries; the v0.2.0 evidence pack (`evidence/v0.2.0`, outside the repository) for the five v0.2.0 entries; the v0.3.0 evidence pack (`evidence/v0.3.0`) and its supplement (`evidence/v0.3.0-supp1`), both outside the repository, for rs10741657
- Pack manifest sha256: N1 63a702401febcb722ef9795e0a27ab2dc26ad3aaedf04c3e9f9dba721865cab0; v0.2.0 0966f825ba9dcb7a9eb01761bd1f77c731ceca70a05dbb9d1ca47425ff04c4f0; v0.3.0 a67ffeea8f69210b9e79816a5e4b357f052a62a7b82e563e88825725dd704882 (121 of 121 entries verified before the build); v0.3.0 supplement 945768a5ffa75ea9906c895eff18d7125d0bf46bbcb409d8fccd913270719567 (2 of 2 entries verified)
- Capture time (UTC, ISO): N1 2026-11-11T19:57:14Z; v0.2.0 dbSNP records 2026-11-14T04:43:29Z, GWAS Catalog associations 2026-11-14T04:50:49Z, ClinVar variant_summary 2026-11-14T00:30:32Z, gnomAD and Open Targets answers 2026-11-14T14:16:36Z to 2026-11-14T14:16:47Z (from file times, converted with the owner's -06:00 offset; the owner confirms); v0.3.0 pack 2026-11-23T02:52:26Z to 2026-11-23T03:21:33Z; v0.3.0 supplement gnomAD answers 2026-11-23T19:21:46Z (11-14914878-A-C) and 2026-11-23T19:22:03Z (11-14914878-A-G), from file times at the owner's -06:00 offset (the supplement has no capture log). The build `--retrieved-at` is the latest capture time among the inputs, the supplement file time of the A-G answer, 2026-11-23T19:22:03Z.
- Built from commit 8a6dc1bbb3743e04d7d1b4a8cdd8a9077240749e (tools and alias file unchanged) with the data edits of this change: the ninth targets entry and `panel_version` 0.3.0 in the three data files
- Sources for the five v0.2.0 entries: dbSNP placements parsed from the pack's variation-API records with the repo's own parser (`fetch_dbsnp_small`); ClinVar from the pack's `variant_summary.txt.gz` (carrier entries use the curated evidence file instead); gnomAD allele frequency of the effect allele, genome frequency else exome frequency, from the captured answers (rs180177314 has an exome frequency only); Open Targets GWAS rows for the four carriers exactly as captured (rs1799807 8 rows, rs185803104 2 rows, rs121908529 and rs180177314 returned none and are recorded as absent); for rs11591147, rows from the pack's GWAS Catalog REST associations, one row per accession and reported trait (741 rows), because the captured Open Targets answer (25 rows) matches no LDL-level trait
- Sources for rs10741657 (ninth entry): dbSNP placement parsed with the repo's own parser (`fetch_dbsnp_small`) from the raw dbSNP record in the v0.3.0 pack (NC_000011.9 11:14914878, reference A, alternates C and G; the derived placements.tsv row is not used); no ClinVar record is used (the entry is a trait entry with no curated evidence entry, and `data/targets.release-evidence.json` takes no entry for it, only the version); gnomAD genome frequency 0.6375207349751181 of the `11-14914878-A-G` answer in the v0.3.0 supplement, stored as `gnomad_af` (this is the frequency of G; the A>C allele is not found in gnomAD and no value is invented for it, so the annotator derives the frequency of the effect allele A as one minus that value, 0.3625 (19985 of 31348 alleles are G; the other 11363 are counted as A), which assumes that the C allele is absent from gnomAD); GWAS rows from the eligible main-effect T4 rows only (`counted` is `yes`): GCST005367 "Vitamin D levels" and GCST012014 "Serum 25-Hydroxyvitamin D levels". The intake-interaction accession GCST005366 (same publication as GCST005367), GCST005782 (no direction) and GCST000697 (insufficiency) are not in the build input (owner decision on review finding R141-F2)
- Cache assembly (offline, no network): dbSNP, gnomAD and GWAS rows of the three v0.1.0 entries are copied from the N1 cache without change; the rows of the five v0.2.0 entries are copied from the v0.2.0 cache without change (dbSNP rows compared, gnomAD and GWAS lines unchanged, `variant_summary.txt.gz` read from the v0.2.0 pack); the rs10741657 rows are appended as described above
- Source labels in the panel name every capture date: dbSNP "variation-api-2026-11-11 (3 entries), 2026-11-14 (5 entries) and 2026-11-23 (1 entry)"; ClinVar "variant_summary-2026-11-14"; gnomAD "graphql-2026-11-11 (3 entries), 2026-11-14 (5 entries) and 2026-11-23 (1 entry)"; GWAS Catalog "opentargets-2026-11-11 (3 entries); opentargets-2026-11-14 (4 carriers); gwas-catalog-rest-2026-11-14 (rs11591147); gwas-catalog-rest-2026-11-23 (rs10741657)"
- Build command (run from that export, no network; `<CACHE>` is the assembled cache directory):

```
python3.12 -B tools/build_panel.py --targets data/targets.release.json \
  --curated-evidence data/targets.release-evidence.json --cache <CACHE> \
  --retrieved-at 2026-11-23T19:22:03Z \
  --dbsnp-release "variation-api-2026-11-11 (3 entries), 2026-11-14 (5 entries) and 2026-11-23 (1 entry)" \
  --clinvar-release "variant_summary-2026-11-14" \
  --gnomad-release "graphql-2026-11-11 (3 entries), 2026-11-14 (5 entries) and 2026-11-23 (1 entry)" \
  --gwas-release "opentargets-2026-11-11 (3 entries); opentargets-2026-11-14 (4 carriers); gwas-catalog-rest-2026-11-14 (rs11591147); gwas-catalog-rest-2026-11-23 (rs10741657)" \
  -o data/targets.release-panel.json
```

- Determinism: two builds from the same cache were byte-identical (`cmp`), and the first eight entries equal the v0.2.0 entries field for field. The test suite rebuilds the panel twice from a cache reconstructed from in-repository data (the panel's coordinates and frequencies and the main-effect T4 rows) and requires both builds to equal the committed file.
- v0.4.0 verification: the three data files change only in `panel_version`, now 0.4.0; the nine entries are byte-identical to the v0.3.0 entries and no disease entry is added, because all four v0.4.0 candidates are excluded. The build inputs, cache and command above are unchanged, and the `--retrieved-at` time is unchanged.
- v0.5.0 merge (amended: r255-MERGE; the merge of the release candidate): the shipped panel holds 24 entries: the nine curated entries above, unchanged and in their order, then the twelve pharmacogenomics markers of seven genes, the two discussion prompts (rs10455872, rs28929474) and the carrier CFTR rs113993960. The three data files `data/targets.release.json`, `data/targets.release-evidence.json` and this panel changed only by the merge (`merge_staged_pgx`, then `merge_staged_fast_track`, in `tools/build_panel.py`) and the offline rebuild with the command above, from the cache of the nine entries plus the build inputs of each staged file and the same `--retrieved-at` time and source labels; the test `R255.the_three_files_reproduce_from_the_merge_and_the_rebuild` redoes both from the nine-entry base and compares the three files byte for byte. `data/targets.release-pgx.json` and `data/targets.release-fast-track.json` stay byte-identical as the provenance record of the merge (owner decision D-6); the tests build the nine-entry base by dropping their rsIDs. The carrier bound is 8 and the trait bound stays 7 (owner decision D-1). `panel_version` stayed 0.4.0 until the release verification (the next bullet).
- v0.5.0 release verification (amended: r266-RV; release candidate until the owner tags): `panel_version` is 0.5.0 in the three data files, and the package and pipeline versions are 0.5.0. The dbSNP and gnomAD source labels of the panel state what each source served: the three captures of the nine curated entries, then the frozen pack of 2026-12-07 with fifteen entries (the twelve pharmacogenomics entries, the two prompts and the carrier CFTR); the rebuild passes them through `--dbsnp-release` and `--gnomad-release`, and the test `R266.source_labels_count_the_entries_each_source_served` pins the counts (3, 5, 1 and 15) against the 24 entries of the panel. The panel is the offline rebuild with the same recipe as the merge (the test helper that `R255.the_three_files_reproduce_from_the_merge_and_the_rebuild` runs), and its only differences from the merged panel are the version stamp and those two labels.
- v0.5.1 release verification (amended: r292-RV; release candidate until the owner tags): `panel_version` is 0.5.1 in the three data files, and the package and pipeline versions are 0.5.1. The panel is the offline rebuild with the same recipe as v0.5.0 (the test helper that `R255.the_three_files_reproduce_from_the_merge_and_the_rebuild` runs: the frozen inputs, the same flags and the same source labels), and its only difference from the v0.5.0 panel is the version stamp; the entries, the sources and the build command above are unchanged. `data/targets.release-pgx.json` and `data/targets.release-fast-track.json` and every other data file are byte-identical to v0.5.0, and the test `R292C.the_three_release_data_files_differ_from_their_bytes_only_in_panel_version` pins the bytes of the three release files with only `panel_version` removed.
- v0.6.0 content data: the panel is rebuilt offline with the approved content list `data/targets.release-content.json` among its inputs (the tool reads it from that path and has no flag for it). `panel_version` is unchanged, the entries and the gene tables differ only by their content fields (the explanations of table T10 among them) and the sources by one added row. The gnomAD input rows of the eight entries with a captured answer name their dataset in `DATASET=` (exome for rs180177314, genome for the other seven) (D11), and the CFTR row is written in its VCF form `7 117199644 ATCT A`. The command (no network; `<CACHE>` is the assembled cache directory):

```
python3.12 -B tools/build_panel.py --targets data/targets.release.json \
  --curated-evidence data/targets.release-evidence.json --cache <CACHE> \
  --retrieved-at 2026-11-23T19:22:03Z \
  --dbsnp-release "variation-api-2026-11-11 (3 entries), 2026-11-14 (5 entries), 2026-11-23 (1 entry), 2026-12-07 (15 entries) and 2026-12-30 (3 entries)" \
  --clinvar-release "variant_summary-2026-11-14" \
  --gnomad-release "graphql-2026-11-11 (3 entries), 2026-11-14 (5 entries), 2026-11-23 (1 entry) and 2026-12-07 (15 entries)" \
  --gwas-release "opentargets-2026-11-11 (3 entries); opentargets-2026-11-14 (4 carriers); gwas-catalog-rest-2026-11-14 (rs11591147); gwas-catalog-rest-2026-11-23 (rs10741657)" \
  -o data/targets.release-panel.json
```

- v0.6.0 release verification (amended: r408-RV; release candidate until the owner tags): `panel_version` is 0.6.0 in the three data files, and the package and pipeline versions are 0.6.0. The panel is the offline rebuild with the same recipe as the v0.6.0 content data above (the test helper that `R255.the_three_files_reproduce_from_the_merge_and_the_rebuild` runs: the frozen inputs, the approved content list, the same flags and the same source labels), and its only difference from the panel of the v0.6.0 content build is the version stamp; the entries, the gene tables, the sources and the build command above are unchanged.
- v0.7.0 panel merge (S3): `merge_staged_fast_track` appends the three entries of `data/targets.release-v070.json` and their evidence entries to `data/targets.release.json` and `data/targets.release-evidence.json`, and the panel is rebuilt offline by the recipe above with three more dbSNP rows and build inputs. No gnomAD row is written for the three, because no frequency is held. The dbSNP source label adds "2026-12-30 (3 entries)"; the gnomAD and ClinVar labels and `--retrieved-at` are unchanged, and `panel_version` stays 0.6.0. The panel holds 27 entries: the 24 earlier ones, unchanged and in their order, then rs1801152, rs80338737 and rs62653012.
- v0.7.0 release verification (release candidate until the owner tags): `panel_version` is 0.7.0 in the three data files, and the package and pipeline versions are 0.7.0. The panel is the offline rebuild with the same recipe as the v0.7.0 panel merge above, and its only difference from that panel is the version stamp; the entries, the gene tables, the sources and the build command are unchanged.

- Panel file sha256: 2654d9ab30f70d44feb8867fe4364a71daa55d16c4591b5bab82943f7a1dc3c7
