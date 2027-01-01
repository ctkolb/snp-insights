# Owner checkpoint: a real-file run you keep to yourself

This is the procedure for the owner's private checkpoint of the v0.7.0 release candidate.
It is one local run of the pipeline against the owner's own raw AncestryDNA file, with
the output read locally and nothing shared. Every path below is a placeholder;
use your own private values and never paste real ones into a tracked file.
v0.7.0 adds three carrier entries (PAH, GATM, RPE65) and an index of the medicine
names that gene results print, adds a caution to a detected copy of one of the three,
and rewords the end of a shortened medicine list, with no new result kind and no
change to how a call is made for an earlier entry.

Nothing here is medical advice, and no result is a diagnosis.

## Prerequisites (one time)

- A private directory outside every agent-accessible tree. It must not be the
  repository, the mailbox, a review export, a scratch tree, a cloud-sync folder,
  or any path mounted into an agent session. In the commands below this
  directory is written `$PRIV`; create it with mode `700` (`chmod 700 "$PRIV"`).
- A clean clone or export of the approved release commit, outside those trees.
  You may use the same checkout but never point `--out-dir` into it.
- Python 3.12 or 3.14 (`python3 --version`). No network is needed for either
  command below.
- A copy of the raw file under `$PRIV`; never copy it into the checkout.

## Commands

Record the commit id (only the id, nothing else):

```
cd <clone-of-release-commit>
git rev-parse HEAD
```

Inspect the file first: offline, alleles redacted, no file hash. The release
panel is named explicitly, because `check-raw` defaults to the sample panel:

```
python3 -m snp_insights check-raw "$PRIV/raw.txt" --panel data/targets.release-panel.json --no-hash
```

Run the pipeline: no model, no network, template-only narration:

```
python3 -m snp_insights run "$PRIV/raw.txt" data/targets.release-panel.json --out-dir "$PRIV/out-<commit>" --template-only
```

Read the result locally (never move or copy it out of `$PRIV`):

```
less "$PRIV/out-<commit>/report.md"
```

You can also open `$PRIV/out-<commit>/report.html` in a browser on the same
machine; it loads nothing from the network.

## What the five output files are

`run` writes five files into `--out-dir` (created if needed):

- `findings.json` — structured findings and health-relevant data. It always
  contains the raw-file SHA-256 in `provenance.input_hash`; `--keep-input-hash`
  does not remove it from this file. In template-only/local runs, `report.md`
  also includes the input hash, and `report.run.json` records it. `report.html`
  shows the input hash whenever `report.md` does.
  `report.ir.json` contains the findings-file hash.
- `report.md` — the human-readable report.
- `report.html` — the same report as one web page. It loads nothing from the
  network when it is opened.
- `report.ir.json` — the report's intermediate representation.
- `report.run.json` — the run audit record.

A directory the run creates is mode `0700`, and a file the run creates is mode
`0600`, so new output stays private to your user. Before writing, `run` checks
for existing output and refuses it unless `--force` was given. For the
checkpoint, choose a new private output directory and do not use `--force`.
With `--force`, `run` replaces `report.html` at mode `0600`; existing
`findings.json`, `report.md`, `report.ir.json` and `report.run.json` retain
their permissions. All five files contain private health-relevant data.

## No-sharing rule

Send the orchestrator one line and nothing more: the commit id, the phrase
"report generated and inspected locally", and one outcome word: `ok`,
`coverage-poor`, or `defect-suspected`.

No report text, rsIDs, genotypes, hashes, states, or counts. Do not share the
raw file, `findings.json`, any `report.*` file, run logs, or a coverage list.
If you suspect a defect, reproduce it with a synthetic file of the same shape
for your own diagnosis. Do not share the reproduction; report only the
one-line outcome above. A reproduction built only from invented data is not
private data; you may offer it if you choose, but it is never required and
never derived from the real run.

## Aggregate adequacy rule

Whether the panel is adequate is the owner's aggregate judgment from counts only.
This release has two trait entries; no count cutoff is prescribed. Consider the
aggregate measured health-entry count and other locally observed aggregate
coverage totals, then choose the outcome yourself.
Do not share per-marker coverage.

## Current release facts

The release panel (panel version 0.7.0) is a small public panel of eleven health
entries (nine carrier status, two risk association) and two trait entries. The
candidate panel also holds two discussion-prompt entries and twelve pharmacogenomics
entries (seven genes), 27 entries in all; v0.5.1 shipped (tag v0.5.1), v0.6.0
shipped (tag v0.6.0), and v0.7.0 is a release candidate until the owner tags it.
A report built from it holds twenty-two findings: thirteen health and trait findings, two
discussion prompts, and seven pharmacogenomic gene results (one per gene; the twelve
markers of the seven genes are combined). Each new section can read "not measured"
for a prompt or a gene: that is no information, not absence. A discussion prompt is a
question to bring to a doctor, not advice. A pharmacogenomic line is about the
tested markers only; other alleles and copy-number changes were not assessed. One
TPMT marker (rs1800462) is never read, so every TPMT result carries a coverage
caveat and covers the tested markers only. No disease association met the
v0.4.0 contract, so the panel has no disease entry and the report has no
disease section. The array covers about 0.02% of the genome. A rare array call should be
confirmed by a clinical-grade test. No reserves exist in the v0.7.0 panel, so a coverage-poor outcome is reported
and decided by the owner; no reserve swap is possible in this release. Pharmacogenomic and
discussion-prompt entries are not counted as health entries in the adequacy judgment above.
Read the list of detected results, the carrier results, the medicine index and, where
present, the sentences on direction, frequency and explanation for wording you would
not want in a report; if any sentence reads as advice, a prediction about you or a
reassurance, report `defect-suspected`. If you report `coverage-poor`, that is the recorded outcome, not a failure of the run.
