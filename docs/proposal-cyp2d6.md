# Proposal: a CYP2D6 statement and a marker-detection scoping ticket

Status: **draft, not approved.** Nothing in this document is a contract clause, a
curation decision or a scheduled release item. It changes no code, no panel, no schema
and no other document. Part A is a draft amendment to the pharmacogenomics contract
(docs/pharmacogenomics.md, `PGX-n`) for a later release; it needs an independent
specification review and the owner's approval before any build. Part B is the text of a
scoping ticket; it asks a question and builds nothing.

Every rsID, star-allele assignment, allele function and array statement below is
**unverified** and a starting point for a capture. The CPIC levels in "Background" were
read from the public CPIC API on 2026-12-28 and are not a frozen pack.

## Background

The owner asked whether CYP2D6, OPRM1 and COMT are reasonable to pursue.

- **OPRM1 and COMT fail the evidence bar (PGX-3).** Every CPIC pair of OPRM1 (fifteen
  medicines) and of COMT (seventeen) is at level C or C/D, and the opioid pairs are
  marked as not used for a recommendation. The CPIC opioid guideline (PMID 33387367)
  gives recommendations for CYP2D6 only. No amendment is proposed for either gene. A
  later curation pass may record each as a documented exclusion row in
  docs/panel-curation.md.
- **CYP2D6 passes the evidence bar and fails assayability.** CPIC lists ten medicines at
  level A and nine at level B with a recommendation (codeine and tramadol among them).
  The gene's function depends on a whole-gene deletion, on duplications and on hybrid
  genes formed with a neighboring pseudogene. An array file shows none of these.
  PGX-15 therefore keeps CYP2D6 out, and owner ruling D6 (r231) recorded the T1 row as
  `owner-declined`.

The gap this proposal addresses: a reader sees gene results for seven pharmacogenomic
genes and no line for the gene with the most CPIC medicines. Silence can be read as
"checked, nothing found".

## Part A. Draft amendment: a statement-only gene result for CYP2D6

### A.1 Outcome

The report gains one gene result that reads, for every reader and every file, the
existing frame PGF-06:

```text
CYP2D6: this gene cannot be assessed from array data.
```

No CYP2D6 marker is read. No allele, copy count, phenotype term or medicine is printed.
The frame text of PGX-20 does not change.

### A.2 Why this is not the case that review r216 closed

Finding S2-R216-F4 made the annotator refuse a gene whose table carries the copy-number
flag, because emitting `not_assayable` over a *measured* result would hide a detected
marker. That reason stands and the refusal stays. The proposed result has **no defining
marker**, so nothing measured exists to hide. The amendment must keep these two cases
apart by construction: a gene is either read (one or more defining markers, copy-number
flag false) or stated (no defining marker, always `not_assayable`), never both.

### A.3 Clauses that would change

| clause | current text (short) | proposed change |
|---|---|---|
| PGX-1 | a gene result reports which tested alleles were detected | adds: a *statement-only* gene result reports only that the gene cannot be assessed from array data |
| PGX-2 | classes `haplotype`, `single`, or excluded; CYP2D6 `out (D4)` | adds the class `statement`; the CYP2D6 row becomes `statement`, defining markers `-`, no example pair listed |
| PGX-3 | level A or B pair for each named drug | a `statement` gene needs at least one CPIC pair at level A or B (so that not every gene gets a line) and a captured public record that the source defines a deletion, duplication or hybrid allele of the gene; it names no medicine |
| PGX-4 | `position` is the smallest GRCh37 position of the defining markers | a `statement` gene has no marker: the position rule needs a decision (A.5, question 2); the gene has one entry and no T7 row |
| PGX-5 | `defining_markers` has at least one item; `defining_total` is at least one | for the class `statement` only: `defining_markers` is empty, `defining_total` and `measured_count` are zero, `alleles_detected` and `detected_markers` are empty, `completeness` is `none`, `phasing` is `not_needed`, `phenotype_term` is null |
| PGX-6 | `not_assayable`: "never a D4 gene" | `not_assayable` is the state of a `statement` gene and of no other gene; it is first in the precedence order |
| PGX-15 | "CYP2D6 is out (D4): no gene-level result, not even a per-marker one" | CYP2D6 gets a statement-only gene result and still no per-marker result |
| PGX-21 | every section `s_pgx` carries `pgx_limits` and `pgx_population` | unchanged at section level; a possible gene caveat is question 3 of A.5 |
| PGX-24 | does not cover CYP2D6 | does not cover any CYP2D6 marker, allele, phenotype term or medicine; the statement is covered |

Unchanged on purpose: the partner-key rule of PGX-3 (a medicine keyed with CYP2D6 is
still never named, ruling D2, AL-064); PGX-23 (the model narrator never receives the
finding); the frames PGF-01 to PGF-05b; every existing finding, claim and caveat text.

### A.4 What a build would touch

- **Schema.** The `pgx` definition of schema/findings.schema.json requires one or more
  defining markers and a total of at least one. A `statement` class needs a new findings
  schema version in which that minimum depends on the class. An older document still
  validates.
- **Panel build.** tools/build_panel.py refuses a gene table whose `copy_number` is not
  false. The refusal stays for a gene with markers; a `statement` gene needs its own
  table shape (no `t7`, no `t8`, no `pairs` used for naming).
- **Annotator.** stage2/annotate.py refuses a copy-number gene before assembly. The
  refusal stays; a `statement` gene is assembled on a separate path that reads no call.
- **Caller.** stage2/haplotype.py already returns `not_assayable` with no allele and no
  term when `copy_number` is true.
- **Frames and checks.** tools/prompts.py (`require_pgx`, `pgx_field_problems`, the gene
  registry) accept the empty marker list for the class `statement` only.
- **Curation record.** The CYP2D6 row of T1 in docs/panel-curation.md moves from
  `excluded`/`owner-declined` to included with the class `statement`; ruling D6 is
  superseded for this gene by a new, dated owner ruling. HLA-B is untouched.
- **Report.** The panel grows by one entry with no new marker. The Summary count lines
  change. The detected-first section never lists the gene. Whether the gene gets an
  explanation text (docs/report-content.md) is question 4 of A.5.
- **Accepted limits.** One new row: the line is the same for every reader and gives no
  information about the reader's genotype; reopen if a reader takes it as a test result.

Tests, red first: the two refusals still hold for a gene with markers; a `statement`
gene with a marker, a T7 row or a `copy_number` of false is refused; the claim equals
PGF-06 exactly; no route sends the finding to a model; the existing findings and claims
are byte-identical; the pins that list CYP2D6 as a non-member of the gene registry move.

Rough size: **five to eight builder and reviewer tickets**, most of it the schema
version and the pins. Recalculate after the specification review.

### A.5 Decisions the owner would need to make

1. **Reverse ruling D6 for CYP2D6?** The ruling declined any gene-level result. This
   proposal asks for the statement only.
2. **Identity of a gene result with no marker.** `finding_id` is derived from gene,
   chromosome and position. Options: the gene's start position from a captured public
   gene record, or a null position with a rule that a `statement` finding is keyed by
   gene alone.
3. **A gene caveat?** The registered caveat `not_assayable` already reads "This locus
   cannot be assessed from SNP-array data." A fixed gene caveat could say why, for
   example: "CYP2D6 function depends on gene deletions, duplications and hybrid genes,
   which array data cannot show. This report reads no CYP2D6 marker." The text would
   need a captured source and registration for R12 exact equality.
4. **An explanation text?** One code-owned sentence on what the gene is, under the
   report-content contract, or none.
5. **Only CYP2D6, or a class open to other genes?** The draft adds a class but admits
   one gene; any other gene would need its own amendment.

### A.6 Risks

- The line reads the same in every report. It prevents a false reassurance and adds no
  personal information; a reader may still take it as a result.
- It widens the state `not_assayable` from a caller path that no shipped gene reaches to
  a state every report prints, so its wording and caveat get read far more often.
- A statement about a gene the report does not read invites the next request (Part B).

## Part B. Scoping ticket (text for the issue tracker)

**Title:** Scope a marker-detection result for CYP2D6: is any honest claim possible
from array calls?

**Question.** Can the report state, for one or more CYP2D6 markers, that a no-function
allele was detected, without a copy count, a diplotype or a phenotype term, and without
misleading a reader whose file shows no tested allele? The answer may be no.

**Not in scope.** Any code, panel, schema or contract change; diplotype or phenotype
calls; copy-number inference; any private file, private coverage or private genotype.
The ticket ends in a written recommendation.

**Work.**

1. Capture the CPIC allele definition and allele function tables for CYP2D6 into a
   pack, with the license text and date (PGX-17).
2. List the SNP markers whose variant letter is carried *only* by no-function alleles.
   Starting points, unverified: rs3892097 (`*4`). Record the markers that fail this
   test and why: a letter shared with a decreased-function allele (rs1065852, `*10` and
   `*4`, unverified) needs a marker label (PGX-5) and can assert no function term;
   insertion and deletion alleles (`*3`, `*6`, `*9`, unverified) may not be readable
   from the raw file format.
3. State what each call can support under an unknown copy number:
   - a heterozygous call at a no-function marker: at least one no-function copy; the
     phenotype is not determined (the other copy may be absent, normal or duplicated);
   - a homozygous call at a no-function marker: every copy that was read carries the
     allele; check against the source whether any consistent genotype is other than
     the CPIC poor-metabolizer group, hybrid genes and duplications included;
   - a reference call at every tested marker: nothing about deletion, duplication or
     untested alleles. Judge whether PGF-03 with the existing caveats is honest enough
     for this gene, or whether the all-reference case alone rules the result out.
4. Work out whether a medicine could ever be named. CPIC keys CYP2D6 recommendations on
   phenotype, not on one allele, so the `actionable` derivation of PGX-3 may derive
   nothing for a single detected copy. Say whether the homozygous case needs a new
   frame and a new derivation rule.
5. Search for a public array manifest or another public data-side statement that the
   candidate markers are on the array (PGX-18, C-28). A wiki listing is not a manifest
   and is not redistributable. Without one, the status stays `unknown-provisional`.
6. Review the public literature on false calls caused by the neighboring pseudogene in
   probe-based assays, and say whether `pgx_limits` and `rare_ppv` cover it or a new
   caveat is needed.

**Deliverable.** A recommendation of one of: (a) do not pursue, with the reasons to
record in docs/panel-curation.md; (b) pursue as a `single`-class gene with named
markers, listing the contract clauses that would change; (c) pursue only the homozygous
case. Include the estimated ticket count for (b) or (c).

**Exit rule.** If step 3 finds that the all-reference line cannot be worded without
implying that the gene was assessed, or step 5 finds no public array statement and the
owner does not accept `unknown-provisional` for this gene, the recommendation is (a).

**Depends on.** Nothing. It is more useful after the owner has ruled on Part A,
because a per-marker result and a "cannot be assessed" statement for one gene cannot
both ship.

## Sources read for this draft (public, retrieved 2026-12-28)

- CPIC API, gene-drug pair levels and the codeine and tramadol recommendations by
  phenotype: `https://api.cpicpgx.org/v1/pair_view`, `/v1/recommendation_view`,
  `/v1/allele`.
- CPIC guideline for CYP2D6, OPRM1 and COMT genotypes and select opioid therapy,
  PMID 33387367 (abstract only; the full text was not read).
