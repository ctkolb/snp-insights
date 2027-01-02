# Report-content contract (clauses RD-1 to RD-97)

Status: the owner approved this contract for v0.6.0 on 2026-12-22; v0.6.0 shipped (tag v0.6.0) with clauses RD-1 to
RD-85. Section 12 (RD-86 to RD-97) is the v0.7.0 amendment; v0.7.0 shipped (tag v0.7.0). Its stages are stages of the
v0.7.0 run. Each clause binds the stage it names.

This contract covers the six items of the v0.6.0 section of docs/roadmap.md: the detected-first section, trait
direction, frequency context, explanation texts, reference lists, and the HTML file. Its fixed inputs are the owner
decisions O1 to O7 and the planning answers in docs/loop-spec.md ("v0.6.0 run: S0 run sheet"), and the owner decisions C1
to C9 of 2026-12-22.

Conventions:

- Each clause is testable. "Check" names the kind of evidence, and the stage in brackets is where that check lands.
- `<slot>` marks a value that code fills from a findings field. The field is named next to the frame.
- Every frequency number and every explanation text in an example is **invented** and is not a curation decision.
- "Release-format document" means a findings document in which at least one finding has a `result_type`. "Legacy
  document" means a document in which none has. "Single-marker finding" means every finding that is not a `pgx_gene`
  finding. "Untyped finding" means a finding without `result_type`; a release-format document may hold some.
- "Main claim" means the claim `cl_<hex>` that a finding has today. "Reserved" means the claim-id prefixes `cx_` and
  `dl_`, the section id `s_detected_first` and the caveat id `frequency_scope`. "Content field" means one of the three
  finding fields of RD-70.
- "Code-owned report" is defined by the route table of RD-83, not by the wording of a report.
- "Accepted by R13" means that every check of RD-75 passes for that claim or section.
- The wording ceiling of each existing result type binds the new sentences. Nothing here permits advice, a diagnosis, a
  dose, a treatment change, or an absolute or personal risk figure.
- When a condition for a sentence is not met, the sentence is not printed, and nothing is printed in its place.

## 1. Current behavior this contract starts from

Line numbers are those of commit `aa50d773b472d5180de381cd47e37d35474df153`.

| behavior | evidence |
|---|---|
| Stage 2 reads the panel's `gnomad_af` and puts only `rarity_class` in the finding, so a finding holds no frequency number | stage2/annotate.py:334-341, 373-376 |
| The rarity class of an entry whose effect allele is the reference allele uses one minus the alternate frequency | stage2/annotate.py:112-113 |
| The build copies `gnomad_af` from the supplied record of the rsID and does not check which record it was | tools/build_panel.py:811 |
| The fetch route for small variants asks for the genome frequency and takes the exome frequency only without it | tools/fetch_reference.py:396-405 |
| The curation record names the source per entry: rs180177314 has an exome frequency only; rs10741657 holds the frequency of G, although the panel names C as its alternate | docs/panel-curation.md, "Release panel build", the bullets "Sources for the five v0.2.0 entries" and "Sources for rs10741657"; stage2/annotate.py:117-122 |
| Trait direction is recorded only in the curation record: T1 (prose) and T4 (a `direction` cell per row) | docs/panel-curation.md:688, 693, 801-843 |
| The Replication rule counts only rows with the entry's trait, effect allele, verified orientation and a direction, and refuses mixed directions | docs/panel-curation.md:394-439; tests/test_release_panel.py:1219-1286 |
| Each finding of a result-type section gets exactly one claim | stage3/run.py:223-244, 367-393 |
| The Summary comes first; sections follow result-type order, then state order, then document order | stage3/run.py:367-393 |
| The section id `s_detected` is taken by the legacy layout | stage3/run.py:333 |
| `generated_by` is `template` or `model` for template and skeleton reports, and code removes it from every full-mode reply | stage3/run.py:412, 504, 518, 528 |
| In full mode the template's `s_discussion_prompts` and `s_pgx` sections are inserted whole | stage3/run.py:535-572 |
| Citation tags are printed inline after each sentence | tools/render_report.py:50-52 |
| "Read more" links are printed per section, once per cited finding | tools/render_report.py:63-76 |
| "Evidence and sources" is printed only for a template-made release report; "Limitations" also for every report with a new-type finding | tools/render_report.py:86-97 |
| A claim in a new-type section must equal the closed frame of its one finding | tools/validate_report.py:650-654 |
| A claim outside the two new-type sections and the Summary may not cite a new-type finding | tools/validate_report.py:655-659 |
| R1 accepts a number that occurs in any cited field of the claim; it does not check the place of the number | tools/validate_report.py:592-613, 641-643 |
| Any citation in a section other than the Summary counts as a finding's own section | tools/validate_report.py:336-356 |
| The full-mode request holds the SHA-256 of the findings file and every caveat id that is not on an exclusion list | tools/prompt.py:140-145 |
| The findings schema accepts versions 1.0.0, 1.1.0, 1.2.0 and 1.3.0; stage 2 writes the last three | schema/findings.schema.json:10; stage2/annotate.py:697-700 |
| 1.0.0 does not need the two build fields; the later versions do | schema/findings.schema.json:16-23; tests/test_interpretation.py:688-692 |
| A finding with an unknown field is invalid | schema/findings.schema.json:249 |
| `run` writes four files with fixed names and refuses to overwrite them without `--force` | snp_insights/cli.py:46, 250-257 |
| `run` sets umask 077 and refuses a symbolic link in place of an output | snp_insights/cli.py:224-228, 244-248 |
| The array version and converter version are free text from comments of the raw file, and the array version is also in the Summary | stage2/ancestry.py:48-52; stage3/run.py:289-295 |
| Links are built from seven fixed forms on five hosts; nothing checks a link afterwards | tools/references.py:15-30; schema/findings.schema.json:288-299 |

## 2. How the new sentences are added

**RD-1 Existing sentences stay whole.** A new sentence is always a separate claim. No text is appended to, inserted in
or removed from an existing claim. Check: for every synthetic fixture, the base projection of RD-85 gives today's claims
byte for byte [S3].

**RD-2 Claim ids.** With `<hex>` the part of the finding id after `f_`, the new ids are `cx_about_<hex>`,
`cx_direction_<hex>`, `cx_frequency_<hex>`, `dl_<hex>`, `dl_counts`, `dl_scope` and `dl_empty`. No other claim id starts
with `cx_` or `dl_`. Check: the validator rejects another id with either prefix, in every report [S3].

**RD-3 Place of a `cx_` claim.** A `cx_` claim stands in the result-type section of its finding, directly after that
finding's main claim, in the order about, direction, frequency. Check: order test, and one mutant per swapped
pair [S3].

**RD-4 One finding per `cx_` claim.** All citations of a `cx_` claim name the one finding whose id it carries. Check:
the validator rejects a second finding id [S3].

**RD-5 Only `cx_` claims cite content fields.** In every report, R13 rejects a citation whose first path component is
`direction`, `frequency` or `explanation`, bare or with anything after it, unless the citation belongs to the exact
ordered citation list of the `cx_` claim of that kind (RD-13, RD-21, RD-31). The path is split as the validator splits it,
so `frequency`, `frequency.low`, `frequency[0]` and `frequency.groups[0].count` all start with `frequency`. Check: for each
of the three fields, the bare object, a child and a deeper path, each in an ordinary claim, in a Summary claim, in a `dl_`
claim, in a `cx_` claim of another kind, and added to the right `cx_` claim, on every route of RD-83 [S3].

**RD-6 Code-owned.** A `cx_` or `dl_` claim is never written, changed or read by a model, and it is never in the list
of claims that skeleton mode sends, blanks or reverts. An accepted full-mode report has no reserved id: the sections that
code puts back after narration hold the main claims only. Check: captured requests of every route, and a test in each
narration mode in which a model reply tries to replace such a claim and is discarded (RD-79) [S3].

**RD-7 Closed frames.** Every `cx_` and `dl_` claim equals, character for character, a frame of clauses RD-10 to RD-49
filled from the cited fields. There is no free wording. A frame is one claim, with one marker and one reference line,
also when it has several sentences. Check: rule R13 by exact equality, plus literal expected strings in the tests that are
not produced by the frame code [S3].

**RD-8 Frame inventory.** The complete list of new frames is below. A sentence outside it needs a contract change.
Check: the frame table of the code has exactly these ids [S3].

| id | frame | clause | when |
|---|---|---|---|
| RDF-01 | detected line, one copy | RD-42 | second row of the selection table of RD-42 |
| RDF-02 | detected line, two copies | RD-42 | third row |
| RDF-03 | detected line, no count | RD-42 | last row |
| RDF-04 | detected line, no effect allele | RD-42 | first row |
| RDF-05 | gene line, named alleles | RD-43 | second row of the selection table of RD-43 |
| RDF-06 | gene line, uncounted | RD-43 | last row |
| RDF-07 | gene line, no named allele | RD-43 | first row |
| RDF-08 | not-listed counts | RD-46 | at least one finding is not detected |
| RDF-09 | empty list | RD-45 | no finding is detected |
| RDF-10 | scope sentence | RD-47 | always |
| RDF-11 | direction | RD-13 | detected `trait` finding with `direction` |
| RDF-12 | frequency range | RD-20 | detected finding with `frequency`, bounds print differently |
| RDF-13 | frequency, same rounded share | RD-21 | bounds print as the same number |
| RDF-14 | explanation | RD-31 | finding with `explanation`, every state |
| RDF-15 | frequency, same limit | RD-21 | both bounds print as the same limit |

**RD-9 Numbers and citations.** A claim cites every field that it prints and every field that selected its frame, in the
order the clause gives. A number written in digits occurs in a cited field of the same finding (rule R1). Counts of
findings and of groups are written as words. R1 is not amended. R1 cannot show that a number stands in the right place,
so R13 checks each slot. Check: a number that is in no cited field is rejected by R1 and by R13; a repeated bound, two
swapped bounds and a changed "less than" are each rejected by R13 [S3].

## 3. Trait direction

**RD-10 Scope.** Only a `trait` finding may carry the field `direction`. The sentence appears only when the finding's
state is `detected`. Check: rejected on each other result type; no sentence in each other state [S1, S3].

**RD-11 Vocabulary.** `direction.value` is exactly `higher` or `lower`. Other words, including "raises", "reduces",
"increased", "better", "worse", "good", "bad", "protective" and "harmful", are not values and do not occur in the frame.
Check: closed enum in the schema and in the validator [S1].

**RD-12 Evidence.** The value describes the effect allele of the finding, never the other allele. It exists only if all
of these hold:

1. The entry has the GWAS route, and the Replication rule of docs/panel-curation.md, calculated again over T4 for this
   rsID, effect allele and label, gives `replicated`. This needs at least two independent groups, each for this effect
   allele, with a verified orientation, a matching trait and a direction, and no eligible row with the other direction.
2. The value follows from the one direction of those rows: `up` gives `higher` and `down` gives `lower`.
3. A new curation table (T11) has one row for the entry: rsID, effect allele, label, value, the ids of the counted T4
   rows, the source ids and the owner decision that approves the value. The source ids are the `gwas:` and `pmid:` ids of
   counted rows that the T1 sources cell also names, in T1 order.
4. A reviewer confirms that the T1 prose says the same. No test reads a direction out of T1 prose.

A T4 row for the other allele is never inverted and never used. The entry is found by rsID, not by label, because two
curated markers can share a label (AL-050). If one condition fails, there is no field. Check: the value is derived again
from T4; one refusal each for no counted row, one counted group, mixed directions, a row for the other allele only, a
different measure, and another rsID with the same label [S2].

**RD-13 Frame (RDF-11).**

```text
In published studies, the effect allele <effect_allele> is associated with <direction.value> <condition>, on average across the people studied. This is not a measurement or a prediction of your own value.
```

Citations, in order: `state`, `direction.value`, `direction.source_ids`, `effect_allele`, `condition`. The second
sentence is part of the frame and is never dropped. Check: literal strings for both values [S3].

**RD-14 Label condition.** The frame is used only when `condition` ends in the word "levels". A trait with another label
gets no direction until a contract change adds a frame. Check: the panel build refuses it [S1].

**RD-15 No amount and no per-copy claim.** An effect size, unit, beta, confidence interval or p-value never enters a
content field or a sentence. No new sentence, caveat or explanation says what one copy, each copy or a further copy does,
and none compares one copy with two. The lines of RD-42 and RD-43 state how many copies were detected and nothing about
an effect. Check: the field has no such key and refuses additional keys [S1]; every frame, the caveat of RD-30 and every
text are scanned for `\b(?:each|per|every|additional|extra|second) cop(?:y|ies)\b` [S1, S3].

## 4. Frequency context

**RD-16 Scope.** Only a finding of the types `carrier_status`, `risk_association` and `trait` may carry `frequency`. It
also needs an `rsid`, an autosome (chromosomes 1 to 22), strand `forward`, and an `effect_allele` that is not the
reference allele. A `discussion_prompt` finding (C2), a `pgx_gene` finding and a finding with
`effect_allele_is_reference` never carry it. The sentence appears only when the state is `detected`. Check: one refusal
for each excluded kind, in the build, in the schema where it can say so, and in R13; no sentence in each other
state [S1, S3].

**RD-17 Source.** The numbers come from one frozen capture of the gnomAD v2.1.1 population-group counts for the curated
public variants of the shipped entries that RD-16 allows. No run, build or test downloads them. Check: the build works
without a network, and the input's hash is recorded [S1, S2].

**RD-18 Not about the reader.** The report never infers, asks for or stores the reader's ancestry. No new sentence,
caveat or HTML label says which group applies, picks a group or names a group. The groups are named only in the findings
field and in the documentation. The clause changes no existing sentence and no clause of another contract. Check: scan
of every new claim, the new caveat and the fixed HTML labels for the group codes and names [S3, S4].

**RD-19 No single overall figure.** The panel's overall `gnomad_af` is never printed. Check: the field `frequency` has
no overall value, and the frame has no slot for one [S1].

**RD-20 Frame for different bounds (RDF-12).**

```text
In the gnomAD database, the effect allele <effect_allele> makes up from <frequency.low> to <frequency.high> of the recorded copies at this position, depending on the population group. These shares are rounded, and <frequency.groups_counted in words> population groups were counted.
```

Check: literal strings, one with `less than 0.1%` as the low bound and one with `more than 99%` as the high
bound [S3].

**RD-21 Frames for bounds that print alike (RDF-13, RDF-15).** RDF-13 is for two bounds that print as the same number.
It never says that the groups are equal. RDF-15 is for two bounds that both print `less than 0.1%`, or both
`more than 99%`; that statement is exact and needs no "about".

```text
In the gnomAD database, the effect allele <effect_allele> makes up about <frequency.low> of the recorded copies at this position in each population group that was counted. This share is rounded, and <frequency.groups_counted in words> population groups were counted.
In the gnomAD database, the effect allele <effect_allele> makes up <frequency.low> of the recorded copies at this position in each population group that was counted. In all, <frequency.groups_counted in words> population groups were counted.
```

Citations of the three frequency frames, in order: `state`, `effect_allele`, `frequency.low`, `frequency.high`,
`frequency.groups_counted`. Check: literal strings, with 996/10000 and 1004/10000 (both print `10%`), and with 0/500
and 1/2000 (both print `less than 0.1%`) [S3].

**RD-22 Unit.** The frames speak of recorded copies of the position, never of people, carriers, patients or "one in
<n>". An allele frequency is not a share of people, so those words would misstate it. Check: literal strings [S3].

**RD-23 Groups that count.** The seven groups are the gnomAD v2.1.1 codes afr, amr, asj, eas, fin, nfe and sas, as in
clause C-26 of docs/disease-associations.md. The group `oth`, every subgroup, and every sex-specific or subset count
never count. A group is counted when its total allele number after RD-26 is at least 500. The floor is inclusive. Check:
totals of 499 and 500 [S1].

**RD-24 A group with no data.** All seven groups are recorded in the field, always, once each, in the order of RD-23. A
group with no record has `count` 0 and `total` 0. A group with a total below 500 keeps its real numbers. Neither is
counted, and neither is treated as a frequency of zero. A counted group in which the allele was not seen has frequency
zero and does count. Check: one test for each of these three cases [S1].

**RD-25 Too few groups.** With fewer than two counted groups there is no `frequency` field and no sentence. Check: one
counted group gives no field in the build, and R13 refuses a field with one [S1].

**RD-26 Counts are added only where the datasets are comparable (C4).** `count` and `total` of a group are the sums of
the exome and genome datasets. The entry has a `frequency` field only if all of these hold:

1. The capture holds an exome record and a genome record for the pinned variant of RD-27. If one dataset has no record,
   there is no field. "Not found" is not a zero.
2. Neither record has a gnomAD filter flag.
3. The exome record has all seven groups, and the genome record has the six groups without `sas`, which that dataset does
   not cover (docs/panel-curation.md:693). Each group has whole numbers with 0 <= count <= total. If the capture shows
   another set of groups, S2 stops. A genome `sas` group that the capture gives as exactly `ac` 0 and `an` 0 is how the
   capture writes a group that the dataset does not cover; it is left out of the frequency record and is not a frequency
   of zero. Any other genome `sas` value stops S2 (owner decision E1, 2026-12-23).
4. In each dataset, the sums over the groups are not above the overall count and the overall total of the record.
5. The capture holds a public gnomAD statement that the exome and genome samples of this release are different people.
   For v0.6.0 the statement is the gnomAD v2.1 news page of the capture. Its relatedness section says: "Relatedness was
   computed amongst all samples that passed the hard filters in both exomes and genomes together." and "After running
   pc_relate, we used the maximal_independent_set method in Hail to get the largest set of samples with no pair of
   samples related at the 2nd degree or closer." That no person is in both sets is this project's inference from these
   two sentences, not a sentence of the page (owner decision E2, 2026-12-23).

If one condition fails, there is no field for the entry. No dataset is used alone. Check: one case for each condition,
and one complete case whose sums are written as literals [S1]; condition 5 is a recorded source with its hash [S2].

**RD-27 Which allele.** The numbers describe the finding's effect allele, which is the alternate allele of one pinned
GRCh37 variant id `<chromosome>-<position>-<ref>-<alt>` on the forward strand.

1. For a one-letter allele, the chromosome, position, reference and alternate of the id equal those of the panel entry,
   the alternate equals the effect allele, and the two letters are not a palindromic pair.
2. For a deletion (`D`), the id and the panel entry may write the change at different positions. The two reference strings,
   laid at their positions, must agree where they overlap and cover one unbroken stretch. Applying each change to that
   stretch must give the same sequence. The change must be a deletion.
3. An insertion, another alternate at the position and a variant that only shares the rsID never qualify.
4. The finding's `effect_allele` equals `frequency.effect_allele`. A mismatch is an error, not a missing field.

An entry whose effect allele is the reference allele has no field (RD-16). The count of a reference allele would need
proof of every other allele at the position in each dataset, and the captured per-variant answers do not give it. Check:
7-117199644-ATCT-A and the panel's 117199645 TCTT>T are accepted as one deletion; a deletion of other letters, an
insertion, a wrong alternate, a complement letter and a reference effect allele are refused [S1].

**RD-28 Cross-check with the recorded frequency.** For each entry the content record names the dataset that supplied the
panel's `gnomad_af`. The overall frequency of that dataset in the capture equals the panel's `gnomad_af` exactly, as the
same number. A difference stops the build. The check never writes to `gnomad_af` or to a rarity class, and it does not
show that the datasets are comparable. Check: a changed value, the wrong dataset, a wrong alternate and an answer
without a record are each refused [S1]; the record of each shipped entry [S2].

**RD-29 Rounding.** `low` and `high` are the smallest and the largest exact fraction among the counted groups, each then
printed by this rule. The arithmetic is exact (integers or fractions, never binary floating point), and a tie rounds up.

| exact share | printed |
|---|---|
| below 0.1% (zero included) | `less than 0.1%` |
| 0.1% to below 10% | one decimal: `0.1%`, `4.6%`; a value that rounds to 10.0 is printed `10%` |
| 10% to 99% | whole percent: `11%`, `99%` |
| above 99% | `more than 99%` |

`0%` and `100%` are never printed, because a count in a sample does not show that an allele is absent or fixed. Check:
the values 0/500, 1/1001, 1/1000, 994/10000, 995/10000, 9.95%, 10.5%, 98.9%, 99.0% and 99.1% [S1].

**RD-30 Caveat.** A section carries the caveat `frequency_scope`, once, exactly when it holds a frequency claim that R13
accepts:

```text
A frequency range describes groups of people in a public database, not the reader. Groups with few recorded copies are left out, and not every detected result has a range. This report does not infer ancestry, and it does not say which group applies.
```

The caveat id is never offered to a model, and it never stands in `s_discussion_prompts` or `s_pgx`. Check: both
directions, and one changed character of the text [S3].

## 5. Explanation texts

**RD-31 Frame (RDF-14).** An explanation claim is the registered text of the finding's `explanation.text_id` with its
one slot filled. Citations, in order: `condition` (for a gene result `gene`), `explanation.text_id`,
`explanation.source_ids`. It appears in every call state, because it describes the condition, measure or gene and not
the result. Carrier, association and trait findings may have one. A `discussion_prompt` or `pgx_gene` finding may have one
only if the owner approves the explanation rows of RD-82; without that approval these two types have no explanation.
Check: exact equality with the registry, and one fixture per state [S3].

**RD-32 What a text says.** One text says what one condition, measure or gene is, in general terms. It says nothing
about the marker, the genotype, the reader, how often something occurs, how serious it is, what follows from a result,
or what to do. The automatic checks of RD-33 to RD-38 are the minimum. They cannot show that a text obeys this clause, so
a reviewer and the owner each read the whole text against it, and the record names both. Check: the record of both
readings for every shipped text [S2].

**RD-33 Form.** One or two sentences; at most 240 characters without the slot; printable ASCII; no digits, no link, no
citation tag, no Markdown or HTML markup, no line break; it ends in a period. A text starts with its one slot: `<label>`,
filled from `condition`, or `<gene>`, filled from `gene`. A second sentence starts with "It", "Its", "The", "This" or
"These". Digits reach the sentence only through the slot, whose field is cited. Check: self-test over the registry; the
sentences "Seek medical help." and "Have a clinician review this." are rejected [S1].

**RD-34 Ownership.** Each text has an id, a kind (`condition`, `measure` or `gene`) and a closed `applies_to` list. An
item of the list is one rsID with its exact label, or one gene symbol for a gene result. Every item belongs to at most one
text. Several items may share one text only if all the facts in it hold for each of them. A gene result has at most one
explanation. It is stored once for the gene, not on a marker, and it is attached when the gene result is made, in every
state. Content on a marker of a gene result is refused. Check: one mismatch each for rsID, label and gene; a gene with
two markers in both orders and in every state gives the same explanation; injected marker content is refused [S1].

**RD-35 Source bar.**

1. Every fact in a text is supported by at least one public source of tier P1 or P2 of docs/panel-curation.md. A P3
   source never supports a text, and neither do SNPedia or OMIM.
2. The curation record holds, for each text, the typed source ids, the place in the source that supports each fact,
   the retrieval date, and the SHA-256 of the captured source.
3. The text is written in the project's own words. A run of eight or more consecutive words shared with the source is
   not allowed, except for a label.
4. Only sources that are already captured count (C4). If one is missing, S2 stops and names it. The owner then decides
   whether the fact or the text is dropped.
5. Each text has the owner's recorded approval of the exact text with its slot, pinned by its SHA-256. A changed text
   loses it.

Check: the record is complete for every shipped text, and the hash gate fails on a changed letter [S2]. Items 1 and 3
also need a reviewer who has the captured source.

**RD-36 Existing bans apply to every text, for every result type.** These lists of tools/validate_report.py apply to
every explanation text, although some apply today only to some result types: `STRONG_WORDS`, `PRESCRIPTIVE`,
`GLOBAL_BANS`, `NOT_DETECTED_PAT`, `CARRIES_PAT`, `UNMEASURED_PAT`, `ABSOLUTE_PAT` and the patterns DPF-N-01 to
DPF-N-19 of docs/discussion-prompts.md. A text also names no phenotype term, no star allele and no medicine of the
registry. Check: self-test over the registry, with one rejected example per list [S1].

**RD-37 New bans.** The patterns below apply to explanation texts only. They are case-insensitive. The block is pinned
by hash, as the DP-21 block is.

<!-- rd-forbidden-patterns:begin -->
```text
RDX-01 reader \b(?:you|your|yours|reader|patients?)\b
RDX-02 risk \b(?:risk|chance|odds|probab|improbab|likel|unlikel)
RDX-03 severity \b(?:severe|severity|serious|mild|fatal|deadly|lethal|death|die[sd]?\b|dying|dangerous|harm|life[- ]threatening)
RDX-04 judgment \b(?:abnormal|faulty|defective|mutat|mutant|good\b|bad\b)
RDX-05 how-often \b(?:common|uncommon|rare|percent|frequen|infrequen|prevalen|inciden|often\b|seldom\b|usual|unusual|one in\b|most people|many people|few people)|%
RDX-06 ancestry \b(?:ancestr|ethnic|descent|population|european|african|asian|hispanic|jewish|finnish)
RDX-07 genotype \b(?:variants?|alleles?|genotypes?|cop(?:y|ies)|carriers?|carr(?:y|ies)|markers?|reference)\b
RDX-08 link https?:|www\.|\.(?:org|gov|com)\b
RDX-09 advice \b(?:clinicians?|doctors?|physicians?|pharmacists?|medical (?:help|care|advice)|ask|seek|talk to|speak to)\b
```
<!-- rd-forbidden-patterns:end -->

| pattern | rejected example | allowed near-miss |
|---|---|---|
| RDX-01 | `This affects your blood.` | `This affects the blood.` |
| RDX-02 | `It raises the chance of clots.` | `It is a tendency to form clots.` |
| RDX-03 | `It is a serious condition.` | `It is an inherited condition.` |
| RDX-04 | `It comes from a faulty gene.` | `It is a gene for a liver enzyme.` |
| RDX-05 | `Its prevalence varies.` | `Its amount varies.` |
| RDX-05 | `It occurs frequently.` | `It occurs in the liver.` |
| RDX-06 | `It is seen in European groups.` | `It is seen in the blood.` |
| RDX-07 | `One copy makes a carrier.` | `The body makes the protein in the liver.` |
| RDX-08 | `See www.example.org.` | `The source is listed below.` |
| RDX-09 | `The next step is medical help.` | `The enzyme is made in the liver.` |

Check: each pattern matches its rejected example and not its near-miss, and the same holds for "prevalent",
"frequent", "commonly" and "rarely" [S1].

**RD-38 No exceptions.** The scans of RD-36 and RD-37 read the whole registered text without its slot. The slot is the
only part that is not scanned there. There is no allow-list and no removal of matched words. A text that meets a ban is
rewritten or dropped. In `s_discussion_prompts` and `s_pgx`, rule R12 also scans the finished claim with the slot filled,
as it does for every claim there. Check: a banned word beside the slot is still found, and an occurrence of the label's
words elsewhere in the text is scanned [S1, S3].

**RD-39 Shape examples.** Invented, and not approved texts:

```text
<label> is an inherited condition in which the body absorbs more iron from food than it uses.
<label> is an inherited tendency of the blood to form clots.
<gene> is a gene whose product helps the body process some medicines.
```

Check: the three examples pass RD-33, RD-36 and RD-37 [S1].

## 6. Detected-first section

**RD-40 Section.** Every code-owned report of a release-format document has a section with id `s_detected_first` and
title "Results with a detected allele". It stands directly before the Summary. A legacy document never has it. The
section exists also when its list is empty. Its claims are, in order: the lines or RDF-09; RDF-08 when RD-46 calls for
it; RDF-10. It holds nothing else. Check: presence, position, content and absence tests [S3].

**RD-41 Membership and order.** The section has exactly one line for each finding whose state is `detected`, of every
result type, and no line for any other finding. Lines follow the section order of the report (carrier status,
associations, discussion prompts, pharmacogenomics, traits, then untyped findings), and inside a type the document
order. There is no order by importance, tier or rarity, and the section does not suggest one. Check: set equality in
both directions, one fixture per state, a document with typed and untyped findings, and a mutant that adds a
`covered_reference` finding [S3].

**RD-42 Line of a single-marker finding (RDF-01 to RDF-04).**

```text
<label> (<gene>): one copy of the effect allele <effect_allele> was detected. Details: <section title>.
<label> (<gene>): two copies of the effect allele <effect_allele> were detected. Details: <section title>.
<label> (<gene>): the effect allele <effect_allele> was detected. Details: <section title>.
<label> (<gene>): a tested allele was detected. Details: <section title>.
```

The first row that fits selects the frame:

| case | frame |
|---|---|
| the finding has no `effect_allele` | RDF-04 |
| chromosome 1 to 22 and `call.zygosity` is `het` | RDF-01 |
| chromosome 1 to 22 and `call.zygosity` is `hom_alt` | RDF-02 |
| every other case, chromosome X in every inferred sex and a finding without `call.zygosity` included | RDF-03 |

A count is stated only on an autosome, so no line rests on the inferred sex, and no count is guessed when the zygosity is
missing. `<label>` and `(<gene>)` of a typed finding are built by the functions that build its main claim. For an untyped
finding `<label>` is its rsID, else its gene, else the fixed word `locus`, as in its main claim, and the title is that of
the legacy section "Detected variants". `(<gene>)` is left out when the finding has no gene. Citations, in order: `state`;
`call.zygosity`, `chromosome` and `effect_allele` (not in RDF-04), with `call` in the place of `call.zygosity` when the
finding has no zygosity; the one field that supplied the label, and none for `locus`; `gene` when it is printed and is not
already cited; `result_type` when the finding has one. Check: literal strings; one case per table row and per label source;
chromosome X with each inferred sex; each citation removed; and an older document (version 1.1.0 or 1.2.0) with typed and
untyped findings, in which one detected finding has no `call.zygosity` and one has neither rsID nor gene [S3].

**RD-43 Line of a gene result (RDF-05 to RDF-07).**

```text
<gene>: tested alleles detected: <pgx.alleles_detected>. Details: Pharmacogenomics.
<gene>: a tested allele was detected. Details: Pharmacogenomics.
<gene>: tested marker alleles were detected, but no named allele can be given. Details: Pharmacogenomics.
```

`pgx.detected_markers` must be the non-empty list of the defining markers in state `detected`; otherwise the report is
refused, and no line is printed for a result without a detected marker. This is checked first, for every gene line, so
every gene line cites both marker lists. Then the first row that fits selects the frame:

| case | frame | citations, in order |
|---|---|---|
| `pgx.alleles_detected` is empty | RDF-07 | `state`, `gene`, `pgx.alleles_detected`, `pgx.detected_markers`, `pgx.defining_markers`, `result_type` |
| chromosome 1 to 22, and every defining marker in state `detected` is `het` or `hom_alt` | RDF-05 | `state`, `gene`, `chromosome`, `pgx.alleles_detected`, `pgx.detected_markers`, `pgx.defining_markers`, `result_type` |
| every other case, chromosome X included | RDF-06 | as RDF-05 |

The alleles are listed as in the main claim. A line never holds a phenotype term, a medicine, a diplotype or a dose word.
Check: one fixture per row, an empty marker list, a marker list that differs from the marker states, each citation of each
of the three lines removed in turn, and rejection of an added phenotype term [S3].

**RD-44 What a line leaves out.** A line holds no tier, frequency, direction, explanation or caveat text. These stay in
the result's own section, which the line names. Check: exact equality [S3].

**RD-45 Empty list (RDF-09).** With no detected finding the section holds this sentence in place of lines. It cites the
`state` of every finding. The counts of RD-46 follow directly, so the reader sees why nothing is listed.

```text
No line is listed, because no result in this report has a detected tested allele.
```

Check: a fixture with no detected finding, one in which nothing was measured, and rejection of this sentence beside a
line [S3].

**RD-46 Results not listed (RDF-08).** When at least one finding is not detected, this sentence follows the lines:

```text
<Seven> of the <nineteen> results in this report are not in this list. Each result is counted once by its report state. The counts are <four> classified as fully measured with no tested allele detected, <two> classified as having a marker that was not measured, <one> classified as having a marker with no call or with a call that could not be interpreted, and <zero> classified as not assessable by array data. A gene can also have other missing or unusable markers.
```

The numbers are counts of `state` over all findings, in words, in this order: `covered_reference`; `not_covered`;
`covered_nocall` plus `covered_uninterpretable`; `not_assayable`. The four counts add up to the first number. A gene result
can hold measured, missing and unusable markers at the same time, but it has one state (PGX-6) and is counted only there.
So the claim says that it counts report states, the second and third counts say "a marker" and never that nothing was
measured, and the last sentence is always printed: a count of zero never says that no marker failed in that way. The
second count keeps the words "not measured". "is/are" in the first sentence follows the count. With one result in the
report the first sentence is "The one result in this report is not in this list." The claim cites the `state` of every
finding. The four counts are never merged. Check: sums; singular, plural and one result; one fixture per state; a gene
with one `covered_reference` and one `covered_nocall` marker; a gene with one `covered_reference` and one `not_covered`
marker; as literal strings, a gene with one `covered_uninterpretable` and one `not_covered` marker (second count zero, third
count one) and a gene with one `covered_nocall` and one `not_covered` marker (second count one, third count zero); a
covered position in state `not_assayable`; a document in which nothing was measured, whose first of the four counts is
"zero"; and a mutant that moves `not_covered` to the first of the four counts [S3].

**RD-47 Scope sentence (RDF-10).** The last claim of the section, always present:

```text
This list only says which tested alleles were detected. A result left out of this list is not a reassurance.
```

It cites the `state` of every finding. Check: present, last, and exact, with a full and with an empty list; the word scan
of the existing gate `V030S3.wording_scan_nine_entries` finds nothing in the section as it is printed (RD-85) [S3].

**RD-48 Caveats.** The caveat list of the section equals that of the Summary. `rare_ppv` is therefore present whenever a
rare detected finding is listed. The section prints no "Read more" list. Check: list equality, and a rare detected
fixture [S3].

**RD-49 No second home.** Every finding keeps its main claim in its own section, exactly once. A citation in
`s_detected_first`, or by a reserved claim anywhere, never satisfies a rule that asks for a finding's own section or asks
whether a finding is cited at all. Check: the main claim is removed while the list line, and then while `cx_about`, stays;
both are errors [S3].

## 7. Citation tags and the Markdown report

**RD-50 The report structure is unchanged.** `report.ir.json` keeps `ir_version` 1.0.0, and each claim keeps its
`citations` array. Only the rendering moves tags. Check: the schema file schema/report_ir.schema.json does not
change [S3].

**RD-51 Marker.** In the Markdown report of a release-format document, however the report was written, each claim ends
with one marker `[ref <n>]`. Numbers start at 1 in each section and follow the claim order. Check: one marker per
claim [S3].

**RD-52 Reference list.** Each section with claims ends with the heading `**References**` and one line per claim:

```text
- [ref <n>] [<finding_id> · <field_path>] [<finding_id> · <field_path>] ...
```

Every tag is printed in the form of today, in claim order and citation order, none shortened, merged or dropped. After the
tags `direction.source_ids` and `explanation.source_ids`, the ids follow as ` = <id>, <id>`. No tag or marker is followed
directly by `(`, `[` or `:`, so Markdown does not read it as a link or a link definition. Check: for every claim, the
marker number, the line with that number and the citations of the report structure belong together, as sequences; two
swapped lines fail [S3].

**RD-53 Everything else in the Markdown report.** Each other block stays under the condition and in the order of today:
the first notice; provenance with array, build, source releases and licenses; section titles and sentences;
contradictions; caveats; "Read more"; omissions with their reasons; "Evidence and sources" (template-made release reports
only); "Limitations" with `prompt_notice` last. The reference list stands after the "Read more" links. Check: ordered
comparison with the report structure for each route of RD-83 [S3].

**RD-54 Layout of `cx_` claims.** They are printed as sub-items of the claim they follow. Check: rendering test [S3].

**RD-55 Escaping in Markdown.** This contract changes no Markdown escaping. New text comes only from closed frames,
curated registries and panel fields. Check: RD-33 for texts [S1].

**RD-56 Legacy documents.** The Markdown report of a legacy document keeps inline tags and every byte. Check: the
existing hash pins, not edited [S3].

## 8. HTML file

**RD-57 What and where.** `run` writes a fifth file, `report.html`, in the output directory beside the Markdown report,
in every narration mode, for release-format and legacy documents. It is one self-contained file. `narrate` alone writes
none (C4). No option of `run` or `narrate` sets its path or asks for it. Check: file list per command and mode [S4].

**RD-58 Same content, in both directions.** The file is built only from the checked findings document and the checked
report structure. In the same order as the Markdown report it shows: the first notice, the provenance lines, every section
title, every sentence with its marker, contradictions, caveats, "Read more" entries, reference lines, omissions, "Evidence
and sources" and "Limitations". Nothing is left out and nothing is added, except the fixed labels of the page. The only
permitted differences are those of RD-62, RD-63 and RD-66. Check: re-parse and compare the visible sequence of both
files; one negative test for each kind of block removed, and one for an added sentence [S4].

**RD-59 Closed markup.** Only these elements and attributes occur. Anything else is an error, and so are a comment, a
processing instruction, a doubled attribute, a doubled `id`, an unclosed element and a class outside the closed list.

| element | attributes |
|---|---|
| `html` | `lang` |
| `head`, `title`, `body`, `main`, `h1`, `h2`, `h3`, `strong`, `code`, `blockquote` | none |
| `style` | none; exactly one, equal to the constant of the code |
| `meta` | `charset`; or `http-equiv` and `content` with `Content-Security-Policy` or `x-dns-prefetch-control`; or `name` and `content` with `referrer` or `viewport` |
| `section`, `li` | `id`, `class` |
| `p`, `ul`, `ol`, `span` | `class` |
| `a` | `href`, `rel` |

There is no script, event attribute, form, frame, `object` or `embed`, and `href` is the only attribute that holds an
address. Check: the self-check of RD-67 on one changed page per rule [S4].

**RD-60 Nothing loads.** The page has no element or style that fetches: no image, font, linked style sheet, prefetch,
`url(`, `@import` or `@font-face`. The one style sheet is inline. Check: as RD-59 [S4].

**RD-61 Page policy.** The head holds a content security policy that denies everything by default, permits only the
inline style by its hash, and sets `base-uri` and `form-action` to `'none'`. It also holds `referrer` `no-referrer`
and turns DNS prefetch off (C3). The policy stands before the style. It is a second barrier; RD-59 and RD-60 must hold
without it. Check: exact head [S4].

**RD-62 Links (C3).** An `href` is either `#<id>` of an element on the page, or a public link. A public link equals a
`references[].url` of the finding it stands under, and it also has one of the seven forms of tools/references.py:15-30,
filled only with public fields of that finding: its rsID or the rsIDs of its defining markers, its gene, its label (for a
gene result `<gene> pharmacogenomics`), its chromosome, a position and allele letters. Scheme `https`, the exact host, no
user part, no port and no fragment. A reference that does not fit is printed as its source name without a link. External
links carry `rel="noopener noreferrer"`. The page contacts a site only after the reader clicks, and
docs/getting-started.md says that a click tells that site which public variant was opened. Check: another host, scheme,
port, user part, path and query, a listed host with a private-looking path, and the link of another finding are each
refused as links [S4].

**RD-63 Escaping.** Every value is escaped for `&`, `<`, `>`, `"` and `'`, in text and in attributes, by one function.
There is no "already safe" path. Attributes are always quoted. Control characters other than line feed, and
bidirectional control characters, are replaced by a visible placeholder, and RD-58 compares after the same replacement.
Check: hostile panel text, hostile header text from a synthetic raw file, and a mutant for each escaped character [S4].

**RD-64 File mode and publication.** `report.html` has mode 0600 after every successful `run`, whatever the umask and
whatever mode an existing file had, also with `--force`. Its content goes to a file that this run created exclusively
with mode 0600 in the output directory.

1. Without `--force`, publication itself fails if the name exists at that moment. It never replaces a file.
2. With `--force`, the finished file replaces the old one in one step.
3. A symbolic link at the name is never followed.
4. Every temporary file is removed on every exit path.

Check: umask 000; `--force` over a file with mode 0644; a file and a link that appear after the first check; a write that
fails; no extra name in the directory after each case [S4].

**RD-65 No overwrite.** The existing rule covers the new name: without `--force`, an existing `report.html` stops the
run before anything is written. A symbolic link at that name is refused with and without `--force`. Check: both cases;
no other output has changed [S4].

**RD-66 What the page says about the machine and the raw file.** The HTML code adds no path, user name, host name or
raw-file name to the page. The array version and the converter version are free text of the raw file. The page shows each
of them only when it matches the vendor label form that code uses already (tools/prompt.py:80-88). Otherwise the page
prints the fixed words "not shown" in its place, in the provenance line and in the Summary sentence `cl_summary_input`. The
Markdown report does not change. Apart from the creation time, which equals that of the Markdown report, two runs give
equal bytes. Check: a header with a path, a user name and markup reaches neither place; a label such as `V2.0` is shown
in both; two runs with a fixed clock [S4].

**RD-67 Self-check and order of writing.** The finished page is parsed again and checked against RD-58 to RD-63 and
RD-66 before any report file (`report.md`, `report.ir.json`, `report.run.json`, `report.html`) is written. The page is then
published first, before the other three. If the check or the publication fails, the run ends with exit code 1 and a message
without private values, and none of the four files is written or changed. `findings.json` is written by the earlier step,
as today (snp_insights/cli.py:270-279), and stays. Check: injected failures of the check and of the publication, each
with and without older files; all four compared byte for byte [S4].

**RD-68 Readable without color and mouse.** The page is UTF-8 with a language attribute, a title without private values,
headings in order, and visible text for every distinction that color makes. Check: structure test [S4].

**RD-69 Standard library only.** The HTML code adds no dependency. Check: import test [S4].

## 9. Findings fields, schema version and validator

**RD-70 Fields.** Three optional fields of a finding. None accepts additional keys.

| field | keys | allowed on |
|---|---|---|
| `direction` | `value` (`higher` or `lower`), `source_ids` | `trait` |
| `frequency` | `dataset` (`gnomad_r2_1`), `variant_id`, `effect_allele`, `groups` (seven objects `group`, `count`, `total`), `groups_counted`, `low`, `high` | the findings RD-16 allows |
| `explanation` | `text_id`, `source_ids` | the findings RD-31 allows |

`low` and `high` are the printed strings of RD-29. `source_ids` is a non-empty list, without duplicates, of typed public
ids; the prefixes of the existing typed-id definition are joined by `gwas:`, `genereviews:` and `medgen:` in a
**separate** definition, so that the existing one does not become wider. The explanation text itself is not in the
findings; the registry holds it. Check: schema accept and reject cases per key [S1].

**RD-71 Origin.** The panel gets the fields at build time from one tracked input file,
`data/targets.release-content.json`. A single-marker entry holds its own. A gene explanation stands in the gene's entry of
`pgx_genes`. Stage 2 copies the fields and derives nothing from the reader's genotype, so they are equal for every
reader. Stage 2 refuses a panel whose content is not approved (RD-84), before it writes a file. Check: two fixtures with
different genotypes give equal fields; a changed panel is refused [S1].

**RD-72 Version 1.4.0.** A findings document has `schema_version` 1.4.0 exactly when at least one finding carries a
content field. Every other document keeps today's version: 1.3.0 with a new result type, otherwise 1.2.0 or 1.1.0. A 1.4.0
document may hold new result types or not, and it needs `input_build` and `build_basis`. Check: in schema and validator,
a 1.4.0 document without a content field, a content field in each older version, and a 1.4.0 document without a build
field are refused [S1].

**RD-73 Older documents.** Every document that validates today under 1.0.0, 1.1.0, 1.2.0 or 1.3.0 still validates under
its own rules; 1.0.0 still needs no build field. The rule "a new result type needs 1.3.0" becomes "needs 1.3.0 or 1.4.0",
and "1.3.0 needs a new result type" stays. A stored document is read, not written again, so its bytes do not matter here;
RD-81 covers new output. Check: the existing schema fixtures of all four versions, unedited, plus the refusals of
RD-72 [S1].

**RD-74 Rule R13, fields.** For every finding, cited or not, in every report, with or without the optional schema
package, and before any frame is built, the validator checks:

1. the shape of RD-70 and the scope of RD-10, RD-16 and RD-31;
2. that `groups` holds the seven codes once each and in order; that each `count` and `total` is a whole number and not a
   boolean, with 0 <= count <= total; and that at least two totals are 500 or more;
3. `groups_counted`, `low` and `high`, calculated again from `groups`;
4. that `frequency.effect_allele` equals `effect_allele`;
5. that every content field equals the approved record of this finding (RD-84).

R11 stays reserved for disease associations. Check: one wrong value per item, 501 of 500, a doubled group, `true` as a
count, and one counted group, each with and without the schema package [S1].

**RD-75 Rule R13, claims and sections.** In every report, a reserved claim is accepted only if its id, text and ordered
citations equal those of its frame, its finding passes RD-74, it stands in the right section directly after the claim
that RD-3 or RD-40 names, and the route permits it. `s_detected_first` is accepted only as a whole: title, place, the
exact list of claims in order, and the exact caveat list. In a code-owned report the set is also complete: each claim
that RD-13, RD-20, RD-21, RD-31 and RD-40 to RD-47 call for exists once, none exists that they do not call for, and each
finding has one main claim in its own section.

In a code-owned report, and in a report of unknown route that holds the complete set (RD-83), the ordered claim list of
each result section also equals the expected list: for each finding of the section, in the order of today, its main claim
`cl_<hex>` and then its `cx_` claims in the order of RD-3, each citing that finding and no other. The result sections are
the five result-type sections and, for untyped findings, the legacy state sections. The Summary and the contradiction
sections are not result sections and keep the rules of today. Any other section that holds a claim is an error, except an
accepted `s_detected_first`.

Check: for each frame, one missing, one doubled, one misplaced and one uncalled-for claim, all with exact text; an
ordinary claim and an extra caveat inside `s_detected_first`; in a result section, an ordinary claim with an unrelated id
after the last `cx_` claim and one between two findings, two findings in the wrong order, and an extra section with a
claim, each on the template and on the skeleton route [S3].

**RD-76 Independent evidence.** The template and rule R13 use the same frame code, so their agreement does not show
that a frame is right. The tests therefore hold literal expected sentences and their citation lists, and the mutant run
includes the frame code itself, with one mutant that swaps `higher` and `lower` in the shared code. Check: mutants of the
frame code are killed by literal strings, not by R13; claims changed after they were built are killed by R13 [S3].

**RD-77 Amended rules.** The rules below change only as stated. Every other rule stays as it is and also applies to the
new claims.

| rule | amendment |
|---|---|
| R9 (a section mixes result types) | not applied to an `s_detected_first` that R13 accepts as a whole |
| R10 (a claim for a not covered finding says "not measured") | not applied to an `s_detected_first` that R13 accepts as a whole, nor to an accepted `cx_about` claim |
| R12, closed frame | an accepted `cx_about` claim in a new-type section is not compared with the frame of the main claim |
| R12, place | the claims of an accepted `s_detected_first` may cite a new-type finding |
| R2, PGF-02u equality | an accepted `cx_about` claim is not compared with the PGF-02u text |
| own-section rule, and "neither cited nor omitted" | citations by reserved claims do not count (RD-49); this is stricter |

The R12 word scan, the medicine check and the caveat scan of new-type sections have no amendment. A claim or section that
R13 does not accept gets no exemption at all. Check, in two separate parts, each asserting the rule code and not only the
refusal [S3]:

1. *R13.* For each frame, the right id with one changed character, and exact text in a wrong place, are refused by R13.
2. *The rule of each row.* Each rule still fires, with its own code, on a violation to which it applies. R9: a template-made
   report in which an `s_detected_first` that R13 refuses mixes result types, and one in which a result section does. R10: a
   template-made report in which a claim for a not covered finding lacks "not measured", in a refused `s_detected_first`
   (a changed RDF-10) and in a result section. R12, closed frame: a changed main claim in a new-type section. R12, place: an
   ordinary claim outside the new-type sections that cites a new-type finding. R2: a changed PGF-02u main claim. Own-section
   rule and "neither cited nor omitted": a main claim removed while the list line and `cx_about` stay; this case shows the
   stricter reading, so the old rule alone is not expected to refuse it.

**RD-78 Existing lists stay.** No pattern, exemption or word list that exists today is changed or removed, and the
pinned blocks of DP-21 and of docs/disease-associations.md keep their hashes. The historical scans and digests read the
base projection, as RD-85 states. Check: the existing pins, unedited [S1, S3].

**RD-79 Model requests.** The three fields are removed from every payload for a model. `frequency_scope`, reserved ids and
new texts are in no first request, no repair request and no printed payload. Messages of R13 hold the rule code, the
section id, the claim or finding id and the name of the failed item, never a value, because a repair request can carry
them. For the same input, and for the same replies without reserved content, a request differs from today's in three
places only: the value of `schema_version`, rows for new source releases, and the SHA-256 of the findings file.

A model reply has reserved content when it holds a reserved id (`cx_` or `dl_` at the start of a word, `s_detected_first`
or `frequency_scope`) or a `field_path` that starts with `direction`, `frequency` or `explanation` as in RD-5. The search and
the discard cover the reply as received and every form of it that any route can parse, such as the text inside a leading
code fence, which `parse_object` in stage3/run.py accepts. They happen before code merges, restores or drops any part of the
reply. In each form that is valid JSON the search also reads every decoded key and value, those of duplicate keys included,
before pairs collapse. Such a reply is discarded whole, in both narration modes. No repair request and no further attempt
follows, the report is the built-in text (route "fell back" of RD-83), and the run record holds only the code R13 for that
attempt. This is the one exception to the attempts of today.

Check: captured requests of every route, first and repair, compared after the three places are set to fixed values; and for
each kind of reserved content a reply that holds it in the Summary, in a section that code drops, in text that is not
valid JSON, under a doubled key and in escaped form, each with attempts left: no later request is sent, and the report is
the built-in one; and a fenced reply that holds reserved content only in escaped form, next to usable ordinary prose: the
report is the built-in text, the run record holds one R13 code, and no further request is sent [S1, S2, S3].

## 10. What may change and what may not

**RD-80 May change,** in release-format documents only:

1. the place of the citation tags in the Markdown report (RD-51, RD-52);
2. the new section (RD-40) and the new claims, with their caveat and reference lines;
3. in a findings document whose panel holds content: `schema_version`, the three fields, and source-release rows;
4. the panel, its hashes, and the test pins and documentation excerpts that quote any of these;
5. the number of output files, from four to five, and the documents that state it (legacy documents too);
6. in S5 only: the version stamps that the owner moved to that stage (docs/loop-spec.md:1477), in all documents.

Check: as RD-81 [S2, S3, S5].

**RD-81 May not change:**

1. the text, citations and order of every existing claim, the Summary included;
2. titles, ids and order of the existing sections, which all follow the new one;
3. the text of every existing caveat, notice, tier definition and limitation;
4. any call, state, zygosity, tier, rarity class, `gnomad_af`, reference link or finding id;
5. which markers are read and how a call is made;
6. findings and Markdown bytes of a legacy document;
7. the findings bytes of any document whose panel holds no content;
8. model prompts, and requests except as in RD-79;
9. file mode and overwrite behavior of the four existing files.

Items 6 to 8 are compared with the clock fixed. In S5 they are compared with the old version stamp put back. Check: for the
shipped panel, the comparison of RD-85, which fails on every difference that RD-80 does not name [S2, S3, S5].

**RD-82 Additions to existing contracts.** Each addition is one marked sentence. No existing sentence is removed, and
no frame, pattern or exemption changes. S3 adds the rows marked "layout"; S1 adds the rows marked "version" and
"preservation". The rows marked "explanation" need the owner's separate approval, because they add to the list of what may
be said about these two types.

| kind | clause | added sentence |
|---|---|---|
| version | DP-6 | A document in which a finding carries a content field of docs/report-content.md declares 1.4.0 in place of 1.3.0 or 1.2.0. |
| preservation | DP-6, DP-7, DP-30, DP-23, C-42 | For v0.6.0 release-format output, the byte guarantees of this clause apply after the base projection RD-85 of docs/report-content.md, with only the differences of its RD-80 permitted. |
| layout | DP-7 | The section `s_detected_first` of docs/report-content.md stands before the Summary and holds one line for each detected finding of every type. |
| layout | DP-8 | A citation in `s_detected_first` or by a `cx_` claim does not count as the finding's section. |
| layout | DP-16, PGX-20 | A detected finding also has one line in `s_detected_first`, which is a closed frame of docs/report-content.md; it states the detected allele and nothing else, and it changes no frame of this clause. |
| layout | DP-22 | A line in `s_detected_first` carries the caveats of the Summary; `prompt_scope` stands in the finding's own section, which the line names. |
| explanation | DP-15 | The report may also say, in one or two general sentences of docs/report-content.md, what the measure or condition is. |
| explanation | DP-16, PGX-20 | One explanation claim of docs/report-content.md may follow the main claim; R12 scans it in full, and it names no medicine, allele or phenotype term. |

docs/disease-associations.md gets only the preservation sentence, at C-42. That one marked sentence is the only
source-document exception to the byte guarantee of DP-30, which names this document. The rest of the document, its pattern
block and its checks are unchanged. Check: each sentence is in its clause, and the pinned blocks and frames of
the three contracts are unchanged [S1, S3]; with that sentence taken out, docs/disease-associations.md equals its base
text [S1]; a synthetic panel that holds only trait entries, once with content and once
without, equals the base after the projection and differs before it only as RD-80 permits [S2, S3]; the bytes of legacy
documents are compared directly, without the projection [S1, S2, S3].

**RD-83 Routes.** The code that writes a report passes its route to the validator. The validator does not infer it from
the wording.

| route | `generated_by` | reserved ids |
|---|---|---|
| template only; skeleton that fell back; full that fell back; nothing to narrate | `template` | complete set |
| skeleton, accepted | `model` | complete set |
| full, accepted | absent | none |
| legacy document, every route | as today | none |
| validator or renderer started alone, route not known | any | the complete set or none, as stated below; a part of the set is an error |

A route that does not fit `generated_by` is an error. In the last row the complete set is required when the findings
document is 1.4.0 and `generated_by` is `template` or `model`. Otherwise "none" is accepted in that row, so that a
release-format report that an earlier version wrote, and an accepted full-mode report (`generated_by` absent), can still be
checked and rendered. `run` and `narrate` always pass the route. There the section is required only on the routes with the
complete set, and on such a route a missing section is an error. Check: every route with its set, with a part of the set,
and with the set of another route; a narrated skeleton without `s_detected_first`; a known full route and a legacy route
without the section, both accepted; a template report of a 1.4.0 findings document with the whole set removed, refused; a
report that a release before v0.6.0 wrote, accepted; a full-mode reply that holds reserved ids [S3].

**RD-84 Approved content.** `data/targets.release-content.json` is the only list of approved content. Its key is the
rsID, effect allele, result type and exact label of a single-marker entry, or the gene symbol of a gene result. Its value
holds the exact `direction`, the exact `explanation`, and the frequency record: variant id, historical dataset, and the
filters, overall numbers and group numbers of both datasets as captured. The build, stage 2 and R13 each compare a content
field with this list and calculate `frequency` again from the record. Equal means the whole field, source ids and
their order included. A field without an approved record is refused. The list never holds an invented entry; tests pass
their own list. A document whose content was approved under an older list and has changed since is refused, and the message
says to run the annotation again. Check: a flipped direction; the source ids of another entry; the group numbers of
another entry with correct bounds; an unapproved rsID; content under another label; each in the build, in stage 2 and in
R13 [S1]. S2 adds checks of the list itself against T4, T10, T11 and the capture, which do not use the list as their
source.

**RD-85 Base projection.** One test helper turns new output into the output of the base commit:

- *findings*: remove the three fields; set `schema_version` by today's rule; remove the approved new source rows;
- *report structure*: remove `s_detected_first`, every `cx_` claim and `frequency_scope`; set `findings_hash` to a fixed
  value;
- *Markdown*: render the projected structure with the inline layout that legacy documents keep.

The result equals the base for every fixture, and the base pins stay unedited. New pins for the new output stand beside
them.

*Projection points.* The findings are projected directly after the annotator, the report structure directly after the
template, and the Markdown is rendered from these two. Every historical scan and digest reads its input there, among them
the word scan of `V030S3.wording_scan_nine_entries` (through its claim reader `_s3_claims`) and the nine-entry digests of
`r255_nine_hashes`. Their word lists, allowed sentences, stored values and minimum counts are not edited. The points are in
place, and the old values pass through them, before any pin moves. The request comparison of RD-79 never reads the
projection, so that a field that leaks into a payload is seen.

*New claims.* They are checked separately, in the output as it is printed: `s_detected_first` also by the historical word
scan, and every `cx_` and `dl_` claim by its exact frame (RD-75) and by the wording rules of this contract for its kind
(RD-15, RD-18, RD-36, RD-37). The historical word scan is not applied to a `cx_` claim, because it refuses the percent sign
of RD-20 and the label "Deficiency of butyrylcholinesterase" at the start of an explanation.

Check: the helper runs on every fixture that has a pin; one mutant changes an existing claim, and one changes a finding
value that RD-80 does not name; both are caught [S2, S3, S5]. One required synthetic fixture has a detected
butyrylcholinesterase (BCHE) result with an invented frequency that prints a percentage and an invented explanation that
starts with that label; the projected scan, the scan of the printed list and the separate checks all pass on it, and a
forbidden word put in an existing claim, in a list line and in a `cx_` claim is caught by the check for that place [S3].

## 11. Failure priorities and the clauses that guard them

| priority of the run sheet | clauses |
|---|---|
| 1: a sentence that misstates a result | RD-12, RD-16, RD-20 to RD-29, RD-41 to RD-47, RD-76, RD-84 |
| 2: wording that reads as advice, diagnosis, dose, treatment change or personal risk | RD-13, RD-15, RD-18, RD-32, RD-33, RD-36 to RD-38, RD-43 |
| 3: a number or claim with no cited field, or a weaker validator | RD-7, RD-9, RD-49, RD-74 to RD-78, RD-83, RD-84 |
| 4: a privacy slip | RD-18, RD-60 to RD-62, RD-64 to RD-67, RD-79 |
| 5: an unintended change to a shipped finding or sentence | RD-1, RD-28, RD-56, RD-73, RD-80, RD-81, RD-85 |
| 6: raw-file text that reaches the page as markup | RD-59, RD-63, RD-66, RD-67 |
| 7: a gate that cannot fail | RD-76, and the negative case named in each clause |

## 12. v0.7.0: the ancestry sentence, the medicine index and the VKORC1 scope caveat

These clauses add to the clauses above. Where one of them changes RD-6, RD-49, RD-75, RD-77, RD-79, RD-80, RD-81, RD-83
or RD-85 it says so; every other clause stands as it is. They apply to release-format documents only.

**RD-86 Ancestry sentence.** The caveat id `ancestry_frequency` has this fixed text:

```text
For at least one trait in this section, how common the effect allele is differs between populations. This report does not infer your ancestry.
```

A listed trait finding is a trait finding in any state whose rsID, GRCh37 placement and forward effect allele match an
owner-approved population-evidence record for one of the following rsIDs. The closed list is: rs4988235, rs671,
rs12913832, rs1800407, rs1805007, rs1805008, rs1426654, rs16891982, rs1042602, rs1801133.

**Refusal (amended: v070-S3).** Refuse a listed release-format trait that has no approved record or differs in GRCh37
chromosome, position or forward effect allele. At annotation, the existing build check first refuses an unsupported panel
build or a conflicting stated input build. At panel build, validation and Stage 3 preflight, refuse a listed trait when
its panel or findings provenance is not explicitly GRCh37. A trait-record diagnostic names the finding and failed item
without echoing its value. Legacy entries without result_type are unaffected. The output directory remains unchanged on
refusal. The approved records are held in code, and validation refuses under rule R13 whether or not a claim cites the
trait.

- In a code-owned report the section `s_traits` carries the caveat once exactly when one of its own claims cites a listed
  trait finding. The Summary, `s_detected_first` and any other citation outside `s_traits` never call for it, and no other
  section carries it.
- In an accepted full-mode report the model names its own sections and claim ids. There every section except `s_summary`
  that holds a claim citing a listed trait finding carries the caveat once, whatever its id, and no other section carries
  it. A trait that no such section cites calls for none.

Code places the caveat of this clause and that of RD-97 (`vkorc1_scope`), and no model does. No code-owned claim
contains either caveat sentence. Code does not offer either id or insert either text into model instructions. The
repair conversation echoes the model's reply verbatim, including any model-supplied occurrence of either id or text.
Model-authored prose remains subject to existing wording checks. In the skeleton route a reply holds sentences only,
and code builds the candidate with the caveat already placed. In the full route, for a reply that reads as a report,
code removes both ids from every section the model wrote, puts back its own sections as today, places this caveat by
the rule above, and only then validates, for every document, with or without a new-type finding; the report that
passes, R6 included, is the one written. A reply that cannot be read so is refused as today. Attempts, the discard of
RD-79 and the repair request do not change. The renderer and R6 read the same rule; R6 refuses a section that lacks
the caveat, holds it twice or holds it against this rule, and either new caveat in a legacy document.

In an accepted full-mode or skeleton report, model-written trait prose can imply ancestry. Code adds the caveat, and
this run adds no semantic inference check; this is an accepted limit (owner decision D4 of 2026-12-29). Check: each
listed rsID, supported and unsupported build cases at each entry point, the matched trait, each individual record
mismatch and missing record, cited and uncited at validation, a state other than `detected`,
a listed trait cited only outside `s_traits`, a wrong and a doubled placement; an accepted skeleton reply; an accepted
full-mode reply with renamed and split sections and with an omitted trait; a full-mode reply for a document with no
new-type finding; a full-mode reply that holds either id or either text together with an unrelated error, with the
final R6 result and the exact first and repair requests; every route [v0.7.0 S3].

**RD-87 Section.** A code-owned report of a document in which RD-89 lists at least one medicine has one section with id
`s_medicine_index` and title "Medicines named by gene results", directly after `s_pgx`. A report in which no medicine is
listed has no such section, and nothing is printed in its place. A legacy document never has it. An accepted full-mode
report never has it, also where its gene section prints a medicine by name (owner decision E4 of 2026-12-29). The
section holds the lines of RD-90 and then the scope claim, and nothing else: no "Read more" list and no contradiction.
Its caveat list is exactly `array_limits` and each further id that R2 requires of a section for a finding a line cites
(`rare_ppv`, `strand_ambiguous`). It does not hold `prompt_scope`, which stays in `s_pgx`: the scope claim RDM-03 states
the scope of the index. In this it is an exception to the sentence of DP-22 of docs/discussion-prompts.md that a claim
of a new type stands in a section with `prompt_scope` (owner decision E3 of 2026-12-29). It holds no caveat about one
gene and none that explains the gene results: `pgx_limits`, `pgx_population`, `g6pd_scope`, `dpyd_coverage`,
`tpmt_coverage` and `vkorc1_scope` stay in `s_pgx`. Check: presence, place and absence tests; an independently written
expected caveat list for a document with a detected gene and a covered-reference gene with its own caveat; each excluded
caveat, `prompt_scope` among them, inserted and refused; a document with gene results of which none names a medicine; an
accepted full-mode report whose gene section names a medicine [v0.7.0 S3].

**RD-88 Source.** Code builds the index from fields a findings document already holds (`state`, `result_type`, `gene`,
`pgx`), from the medicine registry of DP-18 and the registries of PGX-3, by the code that gives the gene claim its
medicine names. It reads no gene table. It adds no findings field and no schema version, and no model writes, reads or
is sent any part of it. Check: the schema files do not change; captured requests are equal with and without the index
[v0.7.0 S3].

**RD-89 Which results list a medicine.** A gene result lists exactly the medicines that the sentence of its main claim
prints by name, after the cap of PGX-16: at most four. The closing phrase "and other medicines linked to this gene"
lists none. The index copies the names as the claim prints them; it checks them against no gene table and binds no table
(owner decision E2 of 2026-12-29).

| finding | listed medicines |
|---|---|
| `pgx_gene`, `detected`, with a confirmed allele (PGF-01, PGF-02) | the names the claim prints, from the medicines actionable for a confirmed allele (PGX-3) |
| `pgx_gene`, `detected`, PGF-02u | the names the claim prints, from `pgx.ambiguous_drugs` |
| `pgx_gene`, `detected`, any other (PGF-02m, or no actionable medicine) | none |
| `pgx_gene` in any other state | none |
| any other finding, a discussion prompt included | none |

A findings file edited by hand can make a gene claim of PGF-02u print a medicine of another gene, and the index then
prints it too; this is an accepted limit (severity HIGH, owner decision E2). Check: one case per row; a result with five
or more medicines, whose fifth is not in the index; a PGF-02u result with no medicine common to all readings; a confirmed
allele with no actionable medicine; a mutant at PGF-02m; the expected names written literally [v0.7.0 S3].

**RD-90 Frames.** `<medicine>` is the display name of the drug registry. `<gene>` is the gene symbol. `<genes>` is the
symbols joined by ", " with " and " before the last.

| id | frame | when |
|---|---|---|
| RDM-01 | `<medicine>: named in the result for <gene>. Details: Pharmacogenomics.` | one gene |
| RDM-02 | `<medicine>: named in the results for <genes>, which are read separately. Details: Pharmacogenomics.` | two or more genes |
| RDM-03 | `This index only lists medicine names printed in the gene results under Pharmacogenomics. It says nothing about whether to use any medicine, and nothing about a medicine that is not listed here.` | last claim, always |

There is no other wording. Check: literal expected strings in the tests, not produced by the frame code; the unchanged
word scan of DP-21 and the validator's wording rules find nothing in any frame filled with any registered medicine
[v0.7.0 S3].

**RD-91 Order.** One line per listed medicine, ordered by display name and then medicine id, and inside a line the genes
ordered by symbol. No order by CPIC level, evidence or importance, no grouping and no count. Check: order test and one
mutant per order [v0.7.0 S3].

**RD-92 Claim ids and citations.** A line has the id `mi_<drug id>`, the last claim `mi_scope`; no other claim id starts
with `mi_`. A line cites, for each of its genes in order: `state`, `result_type`, `gene`, `pgx.class`, `pgx.phasing` and
`pgx.alleles_detected`, and for PGF-02u also `pgx.ambiguous_drugs`. For a result with a confirmed allele the medicine is
joined to those fields by the registries of PGX-3 (the allele's actionable medicines, the gene's own level A or B pair
and, for a pair of the closed list, its route record); for PGF-02u it is a value of the cited `pgx.ambiguous_drugs`. No line cites
`prompt.source_ids`: it is a capped list of gene-level pairs and no source for one medicine. A gene claim can name a
medicine whose CPIC pair it does not cite; this is an accepted limit (owner decision D6 of 2026-12-29). `mi_scope` cites
the `state` of every finding that a line cites, once each, in the order of first citation. Check: literal ordered citation
lists; each citation removed, added and swapped [v0.7.0 S3].

**RD-93 Rule R13 and the wording scan.** The section is accepted only as a whole: title, place, the exact claim list with
its citations, and the exact caveat list. Apart from that, and whether R13 accepts the section or not, the wording scans
of R12 for `pgx_gene` run on every claim and caveat of `s_medicine_index`, with the identifiers of the cited findings.
An index claim has no exemption: no exact-text and no phenotype-sentence exemption applies to it, and none of a gene
claim passes to it. A registered caveat of the section keeps the exact-text exemption that the pinned block
`dp-exact-exempt` gives its id, as in `s_pgx`. No list and no exemption changes. The section is not added to the table of
finding sections, whose closed frame is that of one finding. R2 and R12 apply to `s_pgx` as before. The claims are
reserved claims in the sense of RD-6 and RD-49: they are never a finding's own section, and `mi_` and `s_medicine_index`
are reserved content of RD-79, so a model reply that holds either is discarded whole. RD-4 does not apply to them: a line
may cite several findings. Check: a valid index on a document with ordinary input passes R12 with `array_limits`; for
each frame a missing, doubled, misplaced, changed and uncalled-for claim; a forbidden word in a line, refused by R12 and
by R13, each asserted by its own code; the refusals of `s_pgx` still by their own codes; a changed word in the shared
frame code killed by a literal expected sentence; a main claim removed while the index line stays; a reply with each
reserved name [v0.7.0 S3].

**RD-94 Amended rules and routes.** RD-77 gains one row: under R12, place, the claims of an accepted `s_medicine_index`
may cite a new-type finding. Every other rule applies to them unchanged; a section that R13 does not accept gets no
exemption. RD-75's inventory of reserved frames and its exception for an extra section also cover the medicine index
section that is accepted as a whole under RD-87 and RD-90 to RD-94. Any other extra section that holds a claim, an
incomplete index, and an index on an accepted full or legacy report are refused. The route table of RD-83 is extended
for the index:

| route | index, when RD-89 lists a medicine |
|---|---|
| template only; skeleton that fell back; full that fell back; nothing to narrate | required |
| skeleton, accepted | required |
| full, accepted | refused |
| legacy document, every route | refused |
| route not known, `generated_by` `template` or `model` | accepted when absent or exact |
| route not known, `generated_by` absent | refused |

When RD-89 lists no medicine the section is refused on every route. The rules of RD-83 for `s_detected_first`, `cx_` and
`frequency_scope` are unchanged and independent, a part of that set included. A check that does not know the route cannot
tell that an index was removed by hand from a stored report; this is an accepted limit (owner decision D5 of 2026-12-29).
Check: each row with and without the section, and a stored v0.6.0 report with gene results, accepted unless it prints the
earlier closing phrase of PGX-16. An unedited stored v0.6.0 report that prints "and other medicines in the same
guideline" is refused; regenerate it from its original findings file with `narrate`, which needs no change to the
findings (amended: v070-S3) [v0.7.0 S3].

**RD-95 What the index never says.** No dose, no direction of a dose change or of an effect, no allele, no phenotype
term, no CPIC level or tier, no instruction to start, stop, switch or avoid, no statement that a medicine is safe,
unaffected or applies to the reader or that the reader takes or needs it, no statement about ancestry, no combined result
of two genes, no count and no ranking, and no medicine that no gene result of this report prints by name. Check: as RD-90
[v0.7.0 S3].

**RD-96 What changes.** Added to RD-80: the section of RD-87 with its claims, caveat and reference lines, and the caveat
lines of RD-86 and RD-97, in the report structure, the Markdown report and the HTML file. Added to RD-81: none of the
three changes a findings byte of a shipped entry, an existing claim, an existing section or its order, an existing caveat
text or a model request. Three comparisons show this, each by itself:

1. *Layout.* The same findings, clock and approved content give a report of which the section of RD-87 and the two new
   caveat ids are removed from the report structure before it is rendered. That structure, and the Markdown report and
   HTML file rendered from it, equal the v0.6.0 ones. The page rendered without the removal is checked by itself: it
   differs only by the index with its claim, caveat and reference rows, by the caveat lines, and by the reference ids and
   links of every section after the index, whose section number is one higher; each claim link still leads to the row of
   its own claim. The fixture has a cited section after the index (Traits), and a control with one altered link
   destination is refused.
2. *Panel.* On the expanded panel each shipped finding and each of its claims, taken by id, is equal to that of the
   v0.6.0 panel. Every other difference (Summary counts, list lines, a new section, a caveat line, the findings hash) is
   listed and traced to an approved new entry.
3. *Version stamps* that the owner moves in v0.7.0 S4 are checked by putting the old stamp back.

The pins of RD-85 stay unedited; new exact comparisons of v0.6.0 and v0.7.0 fixtures stand beside them. Check: these
three comparisons [v0.7.0 S3, S4].

**RD-97 VKORC1 scope caveat.** The caveat id `vkorc1_scope` has this fixed text:

```text
VKORC1 has one defining marker in this report. Other genes and other factors can also matter for the response to medicines, and this report does not combine them with the VKORC1 result.
```

It names no medicine and stays true in every state. A section `s_pgx` that cites a VKORC1 gene result carries it once, in
every state of that result; no other section carries it, the index, the Summary and `s_detected_first` included. It is a
caveat about one gene in the sense of PGX-21, offered to no model. It states no dose and combines no result. Check: each state; absence from the index and from a report with no VKORC1 result; absence from the
Summary and from `s_detected_first` where those cite VKORC1, a caveat put there refused by R6; a missing and a
doubled one in `s_pgx` refused by R6; the literal text [v0.7.0 S3].

| priority of the v0.7.0 run sheet | clauses |
|---|---|
| 1: a result that is wrong for the reader, or a medicine named without its route | RD-89, RD-92 |
| 2: wording that reads as advice or infers ancestry | RD-86, RD-90, RD-95, RD-97 |
| 3: a number or claim with no cited field, or a weaker validator | RD-92 to RD-94 |
| 5: an unintended change to a shipped finding or sentence | RD-96 |
