# Reference data

This page explains where the knowledge in a report comes from, what each public
source is, and how to get the files if you want to rebuild or extend the panel.
If you only want to run v0.6.0 on a raw file, you can skip all of it: see
[getting-started.md](getting-started.md).

Nothing here is medical advice.

## Why reference data exists

Your raw file holds only rsIDs (marker names) and the letters you carry. It says
nothing about what a marker means. That knowledge lives in public databases that
researchers and clinical labs maintain. In this project those databases are called
**reference data**.

The pipeline copies the small part it needs into a **panel**: a snapshot file that
holds, for each curated marker, its position, the effect allele, the evidence
and the population frequency. This copying step is called the ETL (extract,
transform, load) and is done by `build-panel`.

The rule that matters: **annotation never touches the network.** `annotate`,
`narrate`, `run` and `check-raw` read your raw file and a panel file, and nothing
else. Only `fetch` talks to the internet, and only when you run it yourself.

## The sources

Terms (verify the current terms of each source; not legal advice): ClinVar and
dbSNP are public domain (NCBI; identify yourself and be polite). gnomAD is free,
and some datasets carry extra terms. The GWAS Catalog is free (EMBL-EBI). SNPedia
is CC BY-NC-SA 3.0, which is non-commercial; it is a user-supplied file only and
is never auto-fetched or redistributed. OMIM is not downloaded (link-only).

| Source | What it is | What this project uses it for | Fetched automatically? |
| --- | --- | --- | --- |
| **dbSNP** (NCBI) | The catalog of known variants and their rsIDs. | Coordinates and alleles on GRCh37 (the genome build the panel uses). Its RsMergeArch file maps retired rsIDs to current ones so an older ID in a file still matches. | Yes: the variation API (small fetch) or the full VCF (`fetch --full`). |
| **ClinVar** (NCBI) | A public archive of reports on how variants relate to health conditions, with a review level shown as stars. | The clinical significance and review stars for the health entries (carrier and risk). | Yes: `variant_summary` is downloaded by default (about 0.5 GB, once); `--clinvar-mode api` uses the lighter E-utilities instead. |
| **gnomAD** (Broad Institute) | Allele frequencies from a large set of sequenced people. | How common the effect allele is in the population. | Yes: the GraphQL API (small fetch) or the full VCF (`fetch --full`). |
| **GWAS Catalog** (EMBL-EBI), via **Open Targets** or the full file | A catalog of published genome-wide association studies. | Counting matching studies for trait entries. The release panel has two trait entries (rs11591147, rs10741657); its study rows come from the GWAS Catalog. | Yes: Open Targets per rsID by default (`--gwas-mode ot`, no big download), or the full associations zip with `--gwas-mode full` (about 70 MB). |
| **SNPedia** | A community wiki that scores variants by "magnitude" (noteworthiness). | An optional extra score. | No. Its site blocks programmatic access. See [SNPedia (manual)](#snpedia-manual). |
| **OMIM** | A catalog of genes and genetic conditions. | Link-only: each finding links to an OMIM search. | No. |
| **MedlinePlus Genetics** and **GeneReviews** | Plain-language and clinician-written gene summaries. | Link-only: the report's "Read more" lines link to them; the code writes the links, never the model. | No. |

## Do you need to fetch anything?

| What you want to do | Fetch needed? |
| --- | --- |
| Run v0.6.0 on your own file | **No.** The built release panel, `data/targets.release-panel.json`, is already in the repository. |
| Try the tool on synthetic data | No. |
| Rebuild `data/panel.sample.json` from the tiny samples | No. See [The synthetic samples](#the-synthetic-samples). |
| Rebuild or extend the release panel, or add variants | Yes, by one of the three ways below. The release panel also needs gnomAD rows that `fetch` does not write: see [Release-format targets and the release panel](#release-format-targets-and-the-release-panel). |

The three ways to get real reference data:

| Way | What it does | Size | Privacy trade-off |
| --- | --- | --- | --- |
| **Small fetch** (`fetch --targets ...`, the default) | Looks up only the rsIDs listed in your targets files. | ClinVar `variant_summary` is about 0.5 GB, downloaded once, by default. `--clinvar-mode api` avoids it. The GWAS zip with `--gwas-mode full` is about 70 MB. | Each source that is queried per record learns which variants you asked about (an interest signal), never your genotype. A plain file download, such as the ClinVar one, reveals nothing selective. |
| **`fetch --full`** | Downloads the complete official files (ClinVar, dbSNP, RsMergeArch, gnomAD, GWAS Catalog) into the cache. | dbSNP plus gnomAD alone are about 90 GB. It refuses to pull more than 5 GB without `--yes`. `--sizes` shows the real sizes first. | Nothing selective is revealed: every source sees a plain file download. |
| **Manual download** | You download the same files in a browser. See [Manual full-file downloads](#manual-full-file-downloads). | Same files as `--full`. | Same as `--full`. |

Never derive the fetch list from your own raw file: that would tell the sources
what you carry. The targets files are curated lists, not your coverage.

These commands use the network (except `--dry-run`, which prints the plan and
exits). Run them yourself; this project's tests never do:

```bash
# see exactly what would be fetched
python -m snp_insights fetch --targets data/targets.carrier.json --dry-run

# fetch only the records the targets need (the default)
python -m snp_insights fetch --targets data/targets.carrier.json --email you@example.com

# or download the complete official files
python -m snp_insights fetch --full --email you@example.com
```

`fetch` takes no raw-file argument. `--email` is optional; if you give one, it is
sent to the sources in the User-Agent header so NCBI can contact you.

## What fetch writes (the cache)

`fetch` writes into a cache directory, `~/.cache/snp-insights` by default (change
it with `--cache`). The cache is outside the repository on purpose.

A **small fetch** writes:

- `dbsnp.tsv`: coordinates and alleles for your rsIDs.
- `clinvar.tsv`: the chosen ClinVar record per rsID.
- `gnomad.small.vcf`: allele frequencies.
- `gwas.tsv`: GWAS study counts (not written with `--no-gwas`).
- `manifest.json`: the run mode, the time, the rsID count, and a record count per file.

With the default `--clinvar-mode summary` it also leaves the downloaded
`variant_summary.txt.gz` in the cache, and with `--gwas-mode full` the GWAS zip.

A **`fetch --full`** writes the complete files under the names they have at the
source:

- `variant_summary.txt.gz` (ClinVar)
- `GCF_000001405.25.gz` (dbSNP, GRCh37 VCF)
- `RsMergeArch.bcp.gz` (dbSNP merge history)
- `gnomad.exomes.r2.1.1.sites.vcf.bgz` (gnomAD)
- `gwas-catalog-associations_ontology-annotated-full.zip` (GWAS Catalog), plus the
  `.tsv` file it extracts from the zip
- `manifest.json`: for each file, the URL, path, size in bytes and sha256.

A file that is already in the cache and not empty is reused, not downloaded again.

**How `build-panel --cache` uses the cache.** When you pass `--cache DIR`,
`build-panel` fills every source path you left unset by looking in `DIR` for these
names, in this order, and uses the first one that exists:

| Left unset | Looked for in the cache |
| --- | --- |
| `--clinvar` | `clinvar.tsv`, then `variant_summary.txt.gz` |
| `--dbsnp` | `dbsnp.tsv`, then `GCF_000001405.25.gz` |
| `--gnomad` | `gnomad.small.vcf`, then `gnomad.exomes.r2.1.1.sites.vcf.bgz` |
| `--gwas` | `gwas.tsv`, then `gwas-catalog-download-associations-alt-full.tsv` |
| `--snpedia` | `snpedia.tsv` (`fetch` never writes it; put it there yourself) |
| `--dbsnp-merge` | `RsMergeArch.bcp.gz` |

A path you pass explicitly always wins. If the `.tsv` that came out of the GWAS zip
has a different name from the one above, pass it with `--gwas`.

## Flags for fetch

These are all the flags in `fetch --help`.

| Flag | What it does |
| --- | --- |
| `--targets` | A targets JSON file (small mode). Repeat it to use several. The rsIDs in these files are the small set. |
| `--full` | Download the complete files instead of per-record lookups. |
| `--cache` | The cache directory (default `~/.cache/snp-insights`). |
| `--email` | A contact address for NCBI politeness, or set the environment variable `SNP_INSIGHTS_EMAIL`. Optional. |
| `--accept-license` | Acknowledge the SNPedia license. SNPedia is still not downloaded; the command prints the manual steps. |
| `--dry-run` | Print the plan and exit. |
| `--no-gwas` | Small mode: skip the GWAS step. |
| `--gwas-mode` | Small mode: `ot` (Open Targets per rsID, no big download) or `full` (download the GWAS Catalog zip and filter it). |
| `--clinvar-mode` | Small mode: `summary` (download `variant_summary`; it matches the record to the curated condition) or `api` (E-utilities; lighter, no condition match). |
| `--sizes` | Ask each full-file URL for its size, print it, and exit. |
| `--yes` | Allow a `--full` download of more than 5 GB. |

## Flags for build-panel

`build-panel` joins a targets file with the reference files and writes a panel.
Without `--out` it prints the panel JSON to stdout. These are all the flags in
`build-panel --help`. Files can be plain or `.gz`.

| Flag | What goes there |
| --- | --- |
| `--targets` | The curated targets file (required). |
| `--clinvar` | ClinVar: `variant_summary.txt.gz` or a normalized TSV. |
| `--gnomad` | A gnomAD VCF (GRCh37). |
| `--dbsnp` | A dbSNP VCF (GRCh37) or a normalized TSV; fills coordinates and alleles. |
| `--gwas` | A GWAS Catalog associations TSV; drives the trait association tier. |
| `--snpedia` | A file of `rsid<TAB>magnitude`, or JSON. Optional. |
| `--dbsnp-merge` | The dbSNP RsMergeArch file (old rsID to new rsID). |
| `--curated-evidence` | The curated ClinVar evidence file for release-format targets. |
| `--cache` | A directory from `fetch`; fills the source paths you did not set. |
| `--merge-direction` | Which RsMergeArch column holds the retired rsID: `high-to-low` (default) or `low-to-high`. |
| `--dbsnp-release` | A label recorded in the panel for the dbSNP release. |
| `--clinvar-release` | A label recorded for the ClinVar release. |
| `--gnomad-release` | A label recorded for the gnomAD release. |
| `--gwas-release` | A label recorded for the GWAS Catalog release. |
| `--snpedia-release` | A label recorded for the SNPedia release. |
| `--retrieved-at` | The retrieval time recorded in the panel. |
| `--out` | Where to write the panel (short form `-o`; the default is stdout). |

The five release labels and `--retrieved-at` are only written into the panel's
provenance. They have built-in default values, and `build-panel` does not read the
real release from your files. When you build from real files, set them yourself so
the panel records the truth.

## The synthetic samples

`fixtures/sources/` holds tiny, synthetic (invented) files that imitate each
source. They are only for learning and for the tests; they are not real data and
no report should be built from them.

| File | What it imitates |
| --- | --- |
| `clinvar.sample.tsv` | A ClinVar `variant_summary`-style table. |
| `clinvar.messy.tsv` | A ClinVar table with awkward rows, used to test robustness. |
| `dbsnp.sample.tsv` | A normalized dbSNP table (rsid, chromosome, position, alleles). |
| `dbsnp.sample.vcf` | A dbSNP VCF. |
| `gnomad.sample.vcf` | A gnomAD VCF with allele frequencies. |
| `gnomad.messy.vcf` | A gnomAD VCF with awkward rows, used to test robustness. |
| `gwas.sample.tsv` | A GWAS Catalog associations table. |
| `rsmerge.sample.tsv` | An RsMergeArch-style merge table. |
| `snpedia.sample.tsv` | A SNPedia `rsid<TAB>magnitude` file. |

This build, from the samples, reproduces `data/panel.sample.json` byte for byte:

```bash
OUT=$(mktemp -d)
python -m snp_insights build-panel --targets data/targets.sample.json \
    --clinvar fixtures/sources/clinvar.sample.tsv \
    --gnomad  fixtures/sources/gnomad.sample.vcf \
    -o "$OUT/panel.sample.json"
```

Compare `"$OUT/panel.sample.json"` with `data/panel.sample.json` (for example with
`cmp`). They are identical.

## Manual full-file downloads

If you prefer to download in a browser, these are the landing pages. Each file
goes to the flag shown. You do not have to decompress anything: plain and `.gz`
files are both accepted.

- **ClinVar** `variant_summary.txt.gz`:
  <https://ftp.ncbi.nlm.nih.gov/pub/clinvar/tab_delimited/variant_summary.txt.gz>
  (`--clinvar`)
- **dbSNP** GRCh37 VCF `GCF_000001405.25.gz` (large):
  <https://ftp.ncbi.nlm.nih.gov/snp/latest_release/VCF/> (`--dbsnp`)
- **dbSNP** `RsMergeArch`: <https://ftp.ncbi.nlm.nih.gov/snp/>
  (`--dbsnp-merge`)
- **gnomAD** VCF, GRCh37: <https://gnomad.broadinstitute.org/downloads>
  (`--gnomad`)
- **GWAS Catalog** associations TSV:
  <https://www.ebi.ac.uk/gwas/docs/file-downloads> (`--gwas`)

Verify the current terms of each source before you use or share anything.

## Release-format targets and the release panel

A targets file that declares `result_type` is in the release format. For a release
format with carrier entries, `build-panel` also needs the curated evidence file:

```bash
python -m snp_insights build-panel --targets data/targets.release.json \
    --curated-evidence data/targets.release-evidence.json --cache <your-cache> \
    -o "$PRIV/panel.json"
```

`--curated-evidence data/targets.release-evidence.json` gives each carrier entry
its curated per-condition ClinVar record instead of the aggregate row. The
command above shows the shape only; it is not the recorded rebuild command and
needs real reference files.

A cache that `fetch` writes is not enough to build `data/targets.release.json`.
The build checks eight entries against the approved content list
(`data/targets.release-content.json`). The gnomAD row of each of them must name its
dataset in the INFO column (`DATASET=exome` or `DATASET=genome`) and hold the
frequency that the list records from that dataset. A small `fetch` writes only
`AF=` in that column and skips the CFTR deletion (`rs113993960`). `fetch --full`
downloads the gnomAD exomes file as it is, while seven of the eight entries need
the genome frequency. Where such a row is missing or differs, the build stops with
a message that names the entry, such as `rs1800562: dataset`. The rows are
described under "Release panel build" in
[docs/panel-curation.md](panel-curation.md).

You do not need to rebuild the release panel to run v0.6.0:
`data/targets.release-panel.json` is already built and tracked. A rebuild is
optional, needs the network or the full files, and is mainly for contributors. The
recorded curation method, the exact rebuild command and the evidence behind each
entry are in [docs/panel-curation.md](panel-curation.md); this page does not restate
or change them.

## SNPedia (manual)

SNPedia adds a *noteworthiness* score (magnitude) for variants, including many
traits that ClinVar and the GWAS Catalog do not cover. Its site blocks automated
downloads, so it is not auto-fetched. To include it:

```bash
# WORK is any scratch directory outside the repository
# 1. download SNPedia's data in a browser (its site's Download page)
# 2. convert it to our format (MediaWiki XML export or JSON dump):
python tools/snpedia_to_tsv.py snpedia_dump.xml -o "$WORK/snpedia.tsv"
# 3. build with it:
python -m snp_insights build-panel --targets data/targets.traits.json \
    --snpedia "$WORK/snpedia.tsv" -o "$WORK/panel.traits.json"
```

The converter accepts a MediaWiki XML export, a JSON map of title to wikitext, or
an already-correct `rsid<TAB>magnitude` TSV and passes it through. SNPedia is
CC BY-NC-SA 3.0 (non-commercial); do not redistribute it.

`data/targets.carrier.json` and `data/targets.traits.json` are draft starter sets:
verify the rsID and condition pairings and trim them before building from them.
Then `python -m snp_insights check-raw --panel <panel> <raw>` shows which targets
your array actually covers.

## Candidate finder (suggest-targets)

`suggest-targets` helps a person who curates the panel decide where to look next.
It reads the ClinVar `variant_summary` file that `fetch` already left in the cache
and writes a **draft** list of high-confidence pathogenic variants. The list is
**candidates for review, not findings**: it is not curated, it is not clinical, and
it says nothing about any person. It is not a panel and not a targets file you can
build from.

```bash
python -m snp_insights suggest-targets --cache <your-cache> \
    --array-manifest <public-array-rsids.txt> -o <draft-candidates.json>
```

It uses no network and takes no raw DNA file. It **never fetches**; if the cache
has no `variant_summary.txt.gz` (or the plain `.txt`), it stops and tells you to run
`fetch` first. It **never reads a raw file**: there is no option that takes a raw
file, because the list must not depend on what your own file covers or holds. The
uncovered-candidate count that issue #9 asked for (how many candidates a raw file
does not cover) is dropped for the same reason. Array relevance comes only from public
content, as described below.

### Flags

| Flag | What it does |
| --- | --- |
| `--cache` | The cache directory from `fetch` (default `~/.cache/snp-insights`). Only `variant_summary.txt.gz` or `variant_summary.txt` is read; `clinvar.tsv` is the small subset and is not used. |
| `--min-stars` | The lowest ClinVar review stars to keep, 0 to 4 (default 3). |
| `--condition-contains` | Keep only candidates whose one condition contains this text, ignoring case. The text is never written to the output (see below). |
| `--array-manifest` | A public array rsID list (see below). Optional. |
| `-o` | The output file. Without it the draft goes to the screen. |
| `--force` | Overwrite an existing output file, or write inside the repository checkout. |

The output is written like the output of `run`: it refuses to overwrite an existing
file or to write through a symlink, it refuses a path inside the repository checkout
unless you pass `--force`, and a new file is private to you.

### The filters

Each variant_summary row is checked in this order and counted once, at the first
filter that rejects it. The stderr summary prints these counts and never an rsID.
The same counts are saved in the output under `counts`.

| Reason code | A row is kept when |
| --- | --- |
| `pathogenicity` | Its ClinicalSignificance is exactly Pathogenic, Likely pathogenic, or Pathogenic/Likely pathogenic. Conflicting classifications (or conflicting interpretations), uncertain, risk-factor and mixed terms such as "Pathogenic, risk factor" are left out. |
| `review_status` | Its review stars are at least `--min-stars`. A review status the mapping below does not know counts as unknown and is always left out. |
| `placement` | It is a single-nucleotide variant with a valid rsID, a GRCh37 placement, a position, and one A, C, G or T for each of the reference and alternate alleles. GRCh38 rows are left out here. |
| `autosomal` | Its chromosome is 1 to 22 (not X, Y or MT). |
| `palindromic` | Its alleles are not A/T or C/G. Those sites read the same on both strands, so the strand cannot be told, and they are excluded rather than resolved. |
| `condition` | It names exactly one condition. "not provided", "not specified" and "see cases" do not count as a name; a row with two or more distinct names is left out. |
| `condition_text` | Only with `--condition-contains`: that text is in the condition. |
| `manifest` | Only with `--array-manifest`: its rsID is in the manifest. |

Two more counts are not filters. `merged_duplicate_rows` counts rows that repeat an
rsID with the same alternate allele and condition (kept once). `ambiguous_rsids`
counts rsIDs whose kept rows differ in the alternate allele or the condition; those
are left out, because a person has to decide which record is meant.

### ClinVar review status to stars

The finder uses the same mapping as the rest of the project (`tools/evidence.py`):

| ClinVar review status | Stars |
| --- | --- |
| `practice guideline` | 4 |
| `reviewed by expert panel` | 3 |
| `criteria provided, multiple submitters, no conflicts` | 2 |
| `criteria provided, single submitter` | 1 |
| `criteria provided, conflicting classifications` | 1 |
| `no assertion criteria provided` | 0 |

### The array manifest and the array_content label

Without `--array-manifest`, the output says `array_content: unverified` and makes
no assayability claim: it does not say that any array measures a candidate.

With `--array-manifest FILE`, only rsIDs the file names are kept, and the output says
`array_content: manifest` with `array_manifest_sha256`, the sha256 of the file. A path
or file name is never written. The file must be public array content, never your own
data. A raw DNA file's coverage must never shape the candidates, so the finder
refuses anything that looks like one.

**The manifest contract.** A manifest is either

- an rsID-only list: one rsID per line, with blank lines and lines that start with `#`
  ignored, and optionally one header line that names the column (`rsid`, `snp` and
  so on); or
- a CSV or TSV table with a header row, in which the only column used is an rsID
  column, named `rsid`, `rs_id`, `rs#`, `snp`, `snp_id`, `marker`, `name` or `id`.
  Values in that column that are not rsIDs (for example probe names) are ignored.

If you have a richer vendor file, extract its rsID column into one of these shapes
first.

**What is refused, and why.** The finder cannot prove from its contents that a file is
public, so it refuses on three independent signals, any one of which is enough:

1. a `#` comment line that names a consumer genetics vendor or a raw data file
   (for example a raw data download banner);
2. a header column whose name is a genotype or allele-call name (`genotype`,
   `allele1`, `a1`, `call`, `result`, `zygosity` and similar spellings);
3. a genotype-looking value in any cell that is not an rsID, on any row: an allele
   pair or call such as `AG`, `A/G`, `[A/G]`, `--`, `00`, `DI`, or a single allele
   letter. This catches a raw file whose columns have innocent names.

A table whose first row already holds an rsID has no header row and is refused as
well, as is a file with no rsID column or no rsID. The reasoning is that a raw file
always has one of these shapes, while a public rsID list never has genotype values.
The cost is that a public vendor table with a genotype-looking column (for example
probe alleles in `[A/G]` form) is refused too; extract its rsID column.

The checks run row by row and stop at the first hit, so a raw file is refused from its
header or first rows, before it reads the rest of the file, and the file is hashed
only after it has passed. Error messages never carry an rsID.

A manifest names probes, not call quality. See AL-053 in
[accepted-limits.md](accepted-limits.md).

### The draft file

The output is in the older targets format, so a person can edit it by hand into a
curated file:

- a top-level `_note` (not curated, not clinical, not findings) and `"draft": true`;
- `genome_build`, `array_content`, the source file name (not a path), `filters`, and
  `counts`. `filters` holds `min_stars` and `condition_filter` (true or false, whether a
  condition filter was used); the filter text itself is never written, so nothing you
  type on the command line can land in the output, and the rows it removed are counted
  under `condition_text`;
- per variant: `rsid`, `gene`, `condition`, `assayability`, `cls`, `category` and an
  empty `effect_allele`, plus a `reason` and a `provenance` block with the ClinVar
  review status, stars, chromosome, position and alleles as ClinVar prints them.

The `effect_allele` is **blank on purpose**: the finder does not choose it and does
not resolve strand (AL-054). `build-panel` refuses a targets file that carries the
`draft` key, whatever its value, until a person removes it. Remove it only after
you have curated every record. The output is sorted by chromosome, position and
rsID, so the same input gives the same bytes.
