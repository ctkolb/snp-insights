# Build-loop spec: roadmap items 3, 4, 5

Status: APPROVED by the owner on 2026-10-24. COMPLETE: Stages 1 to 5 built, reviewed, and
closed on 2026-10-25 (see `docs/accepted-limits.md` for every accepted limit). Stage plan and decisions for the
adversarial build loop (builder, reviewer, owner). Companion to
[DESIGN.md](../DESIGN.md) and [AGENTS.md](../AGENTS.md). Invented names only;
no real data anywhere in this loop.

## Goal

1. **Item 5, trait matching precision:** match ClinVar and GWAS evidence to the
   *specific curated condition*, not just the rsID.
2. **Item 4, category-aware derivation:** targets carry `category`
   (`carrier` | `trait`) and the association tier is derived per category.
3. **Item 3, single entrypoint:** one `snp-insights` CLI (`fetch`,
   `build-panel`, `check-raw`, `annotate`, `narrate`, `run`) plus
   `pyproject.toml` and a version.

Out of scope for the whole loop: real-data validation (item 1), target
curation (item 2), full-dump ETL (item 6), model benchmarking (item 7), CI
changes (item 8), any change to Stage 3 prose rules or the privacy gate.

## Confirmed defect that motivates Stage 1

`build_panel.load_clinvar` keeps one record per rsID, last row wins, with no
phenotype awareness. A two-row input for one rsID (a thrombophilia record and a
drug-response record) returns the drug-response row if it is listed last. The
phenotype-aware selection exists only in `tools/fetch_reference.py`
(`_select_clinvar_summary`), and `_stars` / `review_stars`, `_sig_rank`,
`_norm_cond`, `_condition_matches` are duplicated or split across the two
files. `load_gwas` counts distinct studies per rsID and ignores the
`DISEASE/TRAIT` column.

## Global rules (every stage)

- Python 3.9+, **standard library only**. No new runtime dependencies.
  `jsonschema` stays optional.
- Offline. No new network call, write outside the declared outputs, or delete.
- Existing tests keep passing unchanged unless a spec decision below says
  otherwise. Never weaken or delete a test.
- `data/panel.sample.json` must still reproduce byte-for-byte from the README
  ETL command (`git diff --exit-code data/panel.sample.json` after rebuilding).
- Do not touch `data/targets.sample.json`, `data/panel.sample.json`,
  `schema/*`, `stage3/*`, or `tools/validate_report.py`,
  `tools/render_report.py` in any stage.
- Findings (`findings.json`) are unchanged: `category` is a **panel-only**
  field and must not appear in findings (the findings schema has
  `additionalProperties: false`).
- Test convention: `check(name, cond)` in `tests/test_pipeline.py`. Gate
  names start with the stage prefix (`S1.`, `S2.`, ...).
- American English. Generic fixtures. Commit trailer `Assisted-by:`.

---

## Stage 1: evidence module and condition-aware matching (STANDARD)

New file `tools/evidence.py` (stdlib only, no I/O except `load_aliases`).
Exact public names (gates import them):

| Name | Contract |
|---|---|
| `norm_cond(text)` | lowercase, non `[a-z0-9]` to space, collapse whitespace, strip; falsy input gives `""` |
| `load_aliases(path=None)` | JSON alias map; default `data/condition_aliases.json` relative to the repo; `{}` if the file is missing; keys starting with `_` ignored by consumers |
| `condition_matches(text, condition, aliases)` | True iff any variant of `condition` (the condition plus every member of its alias group, all passed through `norm_cond`) occurs in `norm_cond(text)` **at word boundaries**; False when `text` or `condition` is falsy. Alias group lookup normalizes both the key and the members |
| `review_stars(status)` | the current `build_panel.review_stars` semantics (4/3/2/1, 0 for empty or "no assertion criteria", `None` for unrecognized non-empty) |
| `sig_rank(sig)` | the current `fetch_reference._sig_rank`, unchanged |
| `select_clinvar(rows, condition, aliases)` | `rows` is a list of dicts with `sig`, `review`, `phenotype`. Rows with empty `sig` are never candidates. **Matched-first (decision D-M, amends D27):** if `condition` is truthy and at least one candidate row has `condition_matches(phenotype, condition, aliases)`, only the matched rows compete; otherwise all candidate rows compete. Within the competing rows, score = `sig_rank*100 + (review_stars(review) or 0)`; highest wins, **first row wins exact ties**. Returns the winning row dict or `None` |
| `clinvar_tier(significance, stars)` | the current `build_panel.assoc_from_clinvar` logic on those two values |
| `gwas_tier(n)` | the current `build_panel.assoc_from_gwas` |
| `count_matching_studies(pairs, condition, aliases)` | `pairs` is a list of `(study_id, trait_text)`; number of **distinct study ids** whose trait matches `condition`; when `condition` is falsy, the distinct study ids over all pairs |

Behavior changes:

- **B1.** `fetch_reference.py` and `build_panel.py` import these from
  `evidence`. The old private names (`_norm_cond`, `_condition_matches`,
  `_select_clinvar_summary`, `_stars`, `_sig_rank`,
  `build_panel.review_stars`, `assoc_from_clinvar`, `assoc_from_gwas`) may
  remain **only as aliases** (`name = evidence.x`) or thin wrappers so the
  existing tests still run. No second implementation may remain.
- **B2.** `build_panel.load_clinvar(path, release, conditions=None, aliases=None)`
  keeps **all** GRCh37 rows per rsID and picks one with
  `evidence.select_clinvar`, using `conditions[rsid]` (a `{rsid: condition}` map)
  when given. Return shape stays `{rsid: {significance, review_stars,
  review_status_text, source_version}}` and gains one key, `phenotype`
  (string, `""` when the column is absent). The panel's `clinvar` object keeps
  exactly its current four keys. Old files without a `PhenotypeList` column
  still load. `main()` passes the conditions from the targets file.
- **B3.** `fetch_reference.write_clinvar_tsv` writes an extra `PhenotypeList`
  column. `fetch_clinvar_summary` returns the chosen phenotype with the
  record; `fetch_clinvar_small` (API mode) has none and writes an empty cell.
  The cache TSV must round-trip through `build_panel.load_clinvar`.
- **B4.** `build_panel.load_gwas_studies(path, wanted)` returns
  `{rsid: [(study_id, trait_text), ...]}`, deduplicated on the pair, in file
  order, trait read from the `DISEASE/TRAIT` column (case-insensitive,
  `""` if absent), study id from the existing `GWAS_STUDY_COLS` fallback.
  `load_gwas` stays and returns the same `{rsid: distinct_study_count}` as today.
- **B5.** `build_panel.build(..., gwas=...)` accepts `{rsid: int}` (legacy, used
  as is) **or** `{rsid: [(study, trait)]}`, in which case the count is
  `count_matching_studies(pairs, target["condition"], aliases)`. `build()` gains
  `aliases=None`. `main()` uses the pairs form. Derivation **order is not
  changed in this stage**.
- **B7 (round 2).** Every text read in `build_panel` (`open_any`, plain and
  `.gz`) decodes with `utf-8-sig`, so a leading byte-order mark never corrupts
  the first header name. This covers ClinVar, GWAS, dbSNP TSV, gnomAD, merges,
  and SNPedia TSV.
- **B8 (round 2).** Free-text fields written to cache TSVs go through one helper
  in `fetch_reference` (`_tsv_field`) that replaces every tab, carriage return,
  and newline with a single space: the ClinVar writer (significance, review,
  phenotype) and the Open Targets GWAS writer (study id, trait). A hostile value
  can never change the number of rows or columns when read back.
- **B9 (round 2).** `evidence.load_aliases` raises `ValueError` naming the key
  when a non-underscore group's value is not a list of strings. `condition_matches`
  and its helper, given an in-memory map with a bare-string value, treat it as a
  one-element list; other non-list values are ignored. Neither ever iterates a
  string character by character.
- **B6.** `data/condition_aliases.json` gains an alias group for every
  `condition` in `data/targets.traits.json`. Aliases are limited to spelling
  variants that GWAS labels plausibly use (for example color/colour,
  hair/hair-color phrasing, hyphen and space variants). No new biology, no
  rsID changes.

Ship gates (each is a named `check`):

- `S1.identity_*`: `fetch_reference` and `build_panel` expose the same function
  objects as `evidence` (identity, not equality) for `norm_cond`,
  `condition_matches`, `sig_rank`, `review_stars`.
- `S1.cond_*`: word boundary (`"g6pdx"` does not match `"g6pd"`); alias hit
  (`"Hemochromatosis type 1"` matches `"Hereditary hemochromatosis"` with the
  repo aliases); case and punctuation insensitive; falsy text or condition is
  False.
- `S1.select_*`: pathogenic beats drug response in either row order; matched
  phenotype beats unmatched at equal significance rank; stars break the
  remaining ties; first row wins an exact tie; empty-significance rows are
  skipped; empty list gives `None`.
- `S1.clinvar_rs6025_both_orders`: a two-row fixture (thrombophilia
  pathogenic, warfarin drug response) yields the thrombophilia record with the
  rows in **either** order; the same function without a condition still picks
  the pathogenic row.
- `S1.clinvar_old_format`: files without `PhenotypeList` and the existing messy
  fixture produce the same significance and stars as before this stage;
  GRCh38 rows are still skipped.
- `S1.clinvar_cache_roundtrip`: `write_clinvar_tsv` then `load_clinvar`
  preserves significance, review, and phenotype; the 2-tuple (no phenotype)
  form works.
- `S1.gwas_*`: `load_gwas` unchanged on `fixtures/sources/gwas.sample.tsv`;
  `load_gwas_studies` pairs and dedupe; with 2 coronary studies, 1 diabetes
  study, `count_matching_studies` gives 2 / 1 / 0 for coronary / diabetes /
  an unrelated trait, and 3 for `condition=None`.
- `S1.build_trait_match`: a trait target whose only GWAS pairs have a different
  trait ends `unknown`, not `single_study`; the legacy `int` form still works.
- `S1.aliases_cover_traits`: every `condition` in `data/targets.traits.json`
  has an alias group, and every one containing "color" has a "colour" variant.
- `S1.select_matched_first` (round 2): a matched `risk factor` row with
  practice-guideline review beats an unmatched `Pathogenic` row; a matched
  `drug response` row beats an unmatched `Pathogenic` row; with no matched row the
  highest significance rank wins as before; with a falsy condition nothing is
  "matched" and the old ranking applies; a matched row with empty `sig` is not a
  candidate and does not suppress unmatched rows. Both row orders.
- `S1.norm_cond_direct` (round 2): `norm_cond("  A-b!! c ")` is `"a b c"`,
  `norm_cond(None)` is `""`, and underscores and slashes become spaces. At least one
  assertion must fail if the punctuation substitution is removed from `norm_cond`.
- `S1.bom_*` (round 2): a BOM-prefixed GWAS TSV, ClinVar TSV, and dbSNP TSV load
  the same results as the BOM-free file; the same for a `.gz` BOM file.
- `S1.tsv_sanitize_*` (round 2): hostile phenotype, significance, review, trait,
  and study values containing tab, CR, and LF written through the writers read back
  with the same row count and column alignment, text whitespace-replaced.
- `S1.alias_*` (round 2): the shipped `data/condition_aliases.json` loads and every
  non-underscore value is a list of strings; a string value in a file passed to
  `load_aliases` raises `ValueError` naming the key; with the map `{"a": "eye"}`:
  `condition_matches("y", "a", m)` is False (no per-character matching; the old
  code returned True), `condition_matches("y", "e", {"A": "eye"})` is False, and
  `condition_matches("an eye test", "a", m)` is True (a string is one alias).
  `condition_matches("e", "e", {"A": "eye"})` is True, because a condition always
  matches itself (an earlier draft of this gate asserted False; that was a spec
  error).
- `S1.panel_sample_reproduces`: the README ETL command regenerates
  `data/panel.sample.json` identically.
- `S1.no_network`: importing `evidence` and `build_panel` opens no socket (check
  that neither module imports `urllib`, `http`, `socket`, `requests`).

Fence: do **not** add `category`, change the derivation order, touch
`annotate.py`, schema, guard, stage3, or targets curation, or create
`pyproject.toml` or any new package directory.

---

## Stage 2: category-aware derivation (STANDARD)

Decisions:

- **D-A.** Targets may carry `category`: `"carrier"` or `"trait"`. Any other
  value, or a non-string, makes `build()` raise `ValueError` naming the rsID;
  `main()` prints it and exits 1 **without writing the output file**.
- **D-B.** Derivation lives in `evidence.derive_association(category, cv,
  gwas_n, cv_matched)` where `cv` is the chosen ClinVar record or `None`,
  `gwas_n` the matching GWAS study count, `cv_matched` whether the ClinVar
  phenotype matches the curated condition (False if the phenotype is empty).
  `cv_tier = clinvar_tier(cv.significance, cv.review_stars)` (None when `cv` is
  None).
  - `carrier`: `cv_tier` or `"unknown"`. GWAS is ignored.
  - `trait`: if `gwas_n >= 1` then `gwas_tier(gwas_n)`; else if `cv` and
    `cv_matched` then `cv_tier` or `"unknown"`; else `"unknown"`. ClinVar
    never overrides GWAS evidence for a trait.
  - `None` (no category): the legacy rule, `cv_tier` or `gwas_tier(gwas_n)` or
    `"unknown"`, and a warning on stderr naming the rsID.
  - An explicit `association` on the target always wins, in every category.
- **D-C.** `category` passes through to the panel variant (as every target key
  does) and is **not** copied into findings. Schema unchanged.
- **D-D.** `data/targets.carrier.json` gets `category: "carrier"` on all 9
  variants and `data/targets.traits.json` gets `category: "trait"` on all 14.
  Nothing else in those files changes. `targets.sample.json` is untouched.

Ship gates:

- `S2.carrier_*`: conflicting 1-star ClinVar with 5 GWAS studies gives
  `conflicting`; 0-star ClinVar with strong GWAS gives `unknown`; 3-star
  pathogenic gives `established`.
- `S2.trait_gwas_wins`: 2 matching GWAS studies plus an unmatched conflicting
  ClinVar gives `replicated`; the same with a **matched** conflicting ClinVar
  also gives `replicated`; 1 matching study gives `single_study`.
- `S2.trait_clinvar_fallback`: 0 matching studies and an unmatched pathogenic
  3-star ClinVar gives `unknown`; with a matched one gives `established`.
- `S2.explicit_wins`: explicit `association` beats derivation for carrier,
  trait, and no category.
- `S2.legacy_unchanged`: with no category, every association in the repo's
  sample-fixture panels is identical to the pre-stage result, and a warning is
  printed once per such variant.
- `S2.invalid_category`: `"Carrier"`, `"other"`, `5`, `[]` each raise
  `ValueError` mentioning the rsID; `main()` exits 1 and creates no file.
- `S2.findings_no_category`: annotating with a panel that has categories
  yields findings with no `category` key anywhere, and (if `jsonschema` is
  installed) they validate against the schema.
- `S2.targets_categories`: all variants in both targets files have a valid
  category; counts are 9 and 14; each variant's keys are the previous key set
  (carrier: `rsid, gene, condition, assayability, cls` plus `effect_allele` where
  present, which is 6 of 9 variants; trait: `rsid, gene, condition, assayability`)
  plus `category`, checked against inline
  literal expectations. **The test must not call git or read history**: the CI
  test job uses a shallow checkout (an earlier draft said "versus the base
  commit"; that was a spec error).
- `S2.build_cv_matched_wiring` (round 2): through `build()` itself (not
  `derive_association` directly), for a `trait` target with 0 matching GWAS
  studies: a ClinVar record whose phenotype does NOT match the condition gives
  `unknown`; one whose phenotype matches (by the condition itself and by an alias)
  gives the ClinVar tier (for example `established` for 3-star pathogenic); a
  record with an empty phenotype gives `unknown`.
- `S2.panel_sample_reproduces`: unchanged.

Fence: no CLI, no `pyproject.toml`, no guard change, no curation changes, no
changes to ClinVar or GWAS parsing beyond what is needed to feed the new
function.

---

## Stage 3: allow the packaging paths in the guard (HIGH, security boundary)

Smallest possible change so Stage 4 can be committed. **Additive only.**

- Add `pyproject.toml` to `ALLOW_EXACT` and `snp_insights/` to `ALLOW_PREFIX`
  in `scripts/guard.py`.
- Add `!/pyproject.toml` and `!/snp_insights/` to `.gitignore`.
- Update the guard's gitignore self-test expectations so those two paths are
  treated as application paths that must not be ignored.
- Do **not** remove or loosen any rule, pattern, size limit, suffix list, or
  exemption. `snp_insights/` is **not** added to `DATA_ALLOWED_PREFIX`.
- Do **not** create `pyproject.toml` or `snp_insights/` yet.

Ship gates (in `tests/test_guard.py`):

- `S3.allows_pyproject` / `S3.allows_package_py`: allowed.
- `S3.refuses_data_in_package`: `snp_insights/x.csv`, `.json`, `.zip`, `.vcf`
  still refused (data-suffix guard).
- `S3.still_refuses_other_root`: `notes.txt`, `data.csv`, `report.md` at the
  root still refused; `snp_insights/.env` still refused (env guard).
- `S3.secret_scan_covers_package`: a decoy secret in `snp_insights/cli.py`
  is flagged.
- `S3.gitignore_selftest`: passes, and fails if either new path is removed
  from `.gitignore` (mutation, performed on a temp copy).
- `S3.additive_only`: reviewer and owner confirm by diff that no existing rule
  line was removed or relaxed.

Round 2 (after review; decisions made by the owner on 2026-10-24: fix only what
Stage 3 introduced; the pre-existing gaps are AL-008 and AL-009):

- **R3-fix.** In `check_gitignore_selftest`, the new `SELFTEST_MUST_NOT_BE_IGNORED`
  loop treats `git check-ignore` exit status 0 as "ignored" (a finding, as today),
  1 as "not ignored" (fine), and **any other status as a finding** whose detail
  says the check itself failed with that status. Verified cause: when
  `snp_insights` is a symlink, `git check-ignore` exits 128 ("beyond a symbolic
  link") and the loop silently passed. The existing loops are not changed.
- `S3.selftest_checkignore_error`: with `guard.repo_root` monkeypatched to a temp
  git repo whose `snp_insights` is a symlink (and whose `.gitignore` is the real
  one), `check_gitignore_selftest()` reports a finding naming
  `snp_insights/cli.py`; with a normal directory it reports none for these paths.
- `S3.gitignore_package_ignores`: in a temp repo with the real `.gitignore`
  (create the files and directories so directory-only patterns apply), these are
  ignored: `snp_insights/.env`, `snp_insights/.env.local`,
  `snp_insights/.sensitive-terms`, `snp_insights/x.pyc` (directly in the package
  root, not inside `__pycache__`), `snp_insights/__pycache__` (the directory),
  `snp_insights/y.private`, `snp_insights/z.local`, and
  `snp_insights/a.generated.json`. Must fail if `!/snp_insights/.sensitive-terms`,
  `!/snp_insights/*.pyc`, or `!/snp_insights/__pycache__/` is appended to the end
  of the copied `.gitignore` (later rules win).

---

## Stage 4: single entrypoint (STANDARD, privacy pass-through scrutiny)

Layout: `snp_insights/__init__.py` (`__version__ = "0.1.0"`),
`snp_insights/__main__.py`, `snp_insights/cli.py`, root `pyproject.toml`. Works
from any working directory via `python -m snp_insights` with the repo on
`PYTHONPATH` or the current directory at the repo root, and via
`pip install -e .` (console script `snp-insights`). Wheel installation outside
the repo is **not supported** (the tools live outside the package); document it.

Decisions:

- **D-E.** Subcommands: `fetch` (`tools/fetch_reference.py`), `build-panel`
  (`tools/build_panel.py`), `check-raw` (`scripts/check_raw.py`), `annotate`
  (`stage2/annotate.py`), `narrate` (`stage3/run.py`), `run`. `--version`
  prints `snp-insights 0.1.0`. Each existing `main()` gains an optional
  `argv=None` parameter passed to `parse_args(argv)`; direct script use is
  unchanged. Sub-tool arguments are forwarded **verbatim**.
- **D-F.** `run RAW PANEL [--out-dir DIR] [--force] [narrate args...]` =
  annotate, then narrate. Output files go in `DIR` (default
  `./snp-insights-out`, created if needed): `findings.json`, `report.md`,
  `report.ir.json`, `report.run.json`. Existing output files are **never
  overwritten** without `--force`: it refuses, exits non-zero, and writes
  nothing. Unknown trailing arguments go to `narrate` verbatim.
- **D-G.** Privacy invariants: `fetch` accepts no raw-file argument (an
  unknown flag exits 2); `run` never adds, removes, or rewrites `--endpoint`,
  `--model`, or `--accept-privacy-risk`; with the default (local) endpoint the
  only network target is localhost; `--endpoint openrouter` without
  `--accept-privacy-risk` exits non-zero with zero HTTP calls.
- **D-H.** `pyproject.toml`: `name = "snp-insights"`, `version` equals
  `snp_insights.__version__`, `requires-python = ">=3.9"`, `dependencies = []`,
  optional extra `schema = ["jsonschema"]`, license `GPL-3.0-or-later`, console
  script `snp-insights = "snp_insights.cli:main"`, build backend `setuptools`.
- **D-I.** The CLI exit code is the sub-tool's exit code. An unknown
  subcommand exits 2. `--help` exits 0 and lists every subcommand.

Ship gates:

- `S4.help_lists_all`, `S4.version`, `S4.unknown_subcommand_exit2`.
- `S4.forward_verbatim`: with each sub-tool's `main` monkeypatched to record
  `argv`, every subcommand receives exactly the user's arguments.
- `S4.fetch_rejects_raw`: `fetch --raw x` and `fetch x.txt` exit 2;
  `fetch --targets <t> --dry-run` makes zero network calls (patch
  `urllib.request.urlopen` to raise).
- `S4.run_end_to_end`: on `fixtures/raw.sample.txt` and
  `data/panel.sample.json` with the model client patched to fail, the four
  output files exist (template fallback), and `urlopen` is never called by
  annotate.
- `S4.run_no_clobber`: second run in the same dir exits non-zero and leaves
  every file byte-identical; `--force` overwrites.
- `S4.gate_passthrough`: `run ... --endpoint openrouter` without the flag exits
  non-zero, zero HTTP calls; with the flag, the forwarded argv contains it
  exactly once and the endpoint and model verbatim; the CLI never injects it.
- `S4.cwd_independent`: runs from a temp working directory.
- `S4.exit_code_propagation`: a sub-tool returning 3 gives CLI exit 3.
- `S4.pyproject_consistent`: version matches `__version__`, console script
  target resolves to a callable, `dependencies` is empty.
- `S4.no_data_in_package`: no tracked file under `snp_insights/` has a
  data-bearing suffix.
- `S4.build_panel_stdout_mode` (accepted limit AL-007): `build_panel.main` with
  no `-o` prints the panel JSON to stdout and exits 0 (also through the
  `build-panel` subcommand); the printed JSON equals the file written with `-o`.
  Once it exists, add its mutation (remove `print(text)`) to
  `scripts/loop_mutations.py`.

Clarifications decided after reading the five tool `main()` functions
(orchestrator decisions, 2026-10-24):

- **D-J.** Dispatch is by hand on the first word of `argv`, not through argparse
  subparsers (REMAINDER handling is unreliable there). Everything after the
  subcommand is forwarded verbatim as a list. `snp-insights`, `snp-insights -h`,
  and `--help` print usage listing every subcommand (exit 0); `--version` prints
  the version (exit 0); `snp-insights <sub> --help` is forwarded to that tool and
  prints the tool's own help. `cli.main(argv=None)` returns an int exit code,
  lets argparse's `SystemExit` propagate for usage errors, and `__main__` does
  `sys.exit(main())`. Sub-tool modules are imported at call time and invoked as
  `module.main(list_of_args)` so tests can patch `module.main`.
- **D-K.** Each existing tool's `main()` gains `argv=None` and calls
  `parse_args(argv)`; that signature change is the only edit allowed in
  `tools/fetch_reference.py`, `tools/build_panel.py`, `scripts/check_raw.py`,
  `stage2/annotate.py`, and `stage3/run.py`. Direct script use stays identical.
- **D-L.** `run RAW PANEL [--out-dir DIR | --out-dir=DIR] [--force] [narrate
  args...]`: the two positionals before any flag are RAW and PANEL; `--out-dir` and
  `--force` are consumed by `run`; everything else is forwarded verbatim to
  `narrate`, **except** that `-o`, `--out`, and `--out=...` are refused (exit 2,
  message says the output location is set by `--out-dir`). `run` calls annotate as
  `RAW PANEL -o DIR/findings.json`, then narrate as `DIR/findings.json <forwarded
  args> -o DIR/report.md`. If annotate fails, narrate is not run and the annotate
  exit code is returned. The no-clobber check happens BEFORE annotate runs and
  covers all four output names (`findings.json`, `report.md`, `report.ir.json`,
  `report.run.json`). `run` prints one reminder line that `findings.json` is
  private health data and stays local, and never prints genotypes.
- **D-M2.** The privacy gate in `stage3/run.py` returns exit code 2 when the online
  endpoint is used without `--accept-privacy-risk`; the CLI propagates it
  unchanged.
- **D-N.** `pyproject.toml` uses the `setuptools` backend with
  `[tool.setuptools] packages = ["snp_insights"]`. Tests must not run `pip` or
  need `tomllib` (absent before Python 3.11): check `pyproject.toml` with plain
  text or regex parsing, and use `tomllib` only if importable.

Round 2 decisions (found by the orchestrator's own smoke test of `run`, 2026-10-24):

- **D-O.** `run` treats any output path that **exists as a symlink** (including a
  dangling one) as existing: the no-clobber check uses `os.path.lexists`, and a
  symlinked output path is refused **even with `--force`** (exit 1, nothing
  written, message names the path). Verified defect: a dangling symlink at
  `report.md` made `run` write through the link to a location outside the output
  directory, with no `--force`.
- **D-P.** If `--out-dir` exists as a file, or the directory cannot be created,
  `run` prints a one-line error to stderr and returns 1, with no traceback and no
  output written.
- **D-Q.** `snp-insights run -h` and `run --help` print `run`'s own usage
  (positionals RAW and PANEL, `--out-dir`, `--force`, the note that other options
  go to `narrate`, and that `-o/--out` is refused) and exit 0. Previously this
  exited 2 with "run needs RAW and PANEL".
- Gates: `S4.run_no_clobber_symlink` (dangling symlink and valid symlink at each
  of the four names: refused, target never created, exit 1, also with `--force`),
  `S4.run_out_dir_is_file`, `S4.run_out_dir_equals_form` (`--out-dir=DIR`),
  `S4.run_default_out_dir` (no `--out-dir`: files land in `./snp-insights-out`
  relative to the working directory), `S4.run_help`.

Round 3 decisions (after the Stage 4 review; ratings are the orchestrator's,
verified by reproduction, 2026-10-24):

- **D-R (private outputs).** `run` sets `os.umask(0o077)` for its whole duration
  and restores the previous umask in a `finally`. Files it creates are mode 0600
  and an output directory it creates is 0700. An output directory that already
  exists keeps its mode. Verified: with umask 022 the four outputs, including
  `findings.json`, were created 0644 (health data readable by other local users).
  Other subcommands are unchanged.
- **D-S (tool-module integrity).** The CLI loads its sub-tools only from this
  repository. (1) `_ensure_tool_paths` puts the four repo directories at the
  FRONT of `sys.path` even if they are already present further back. (2) Before
  importing, if any module whose top-level name equals the name of a `.py` file in
  those four directories is already in `sys.modules` with a `__file__` outside the
  repository root, the CLI refuses (exit 1, message names the module and its
  file) and runs nothing. (3) After importing a tool module, its `__file__` must
  be inside the repository root, else the same refusal. Verified: a decoy `run.py`
  earlier on `PYTHONPATH`, or a decoy `run` already in `sys.modules`, was executed
  instead of `stage3/run.py` (after `findings.json` had been written). The
  attacker model needs control of the process environment, so the orchestrator
  rates this MEDIUM (the reviewer rated it CRITICAL); the fix is small.
- **D-T (`--` separator).** In `run`, everything from the first `--` token on is
  forwarded verbatim and never interpreted by `run` (so `-- --out-dir foo` does
  not change the output directory). The CLI's own `-o <report>` goes immediately
  BEFORE the `--`, so narrate receives `[findings, <args before --> , -o, <report>,
  --, <args after -->]`.
- Gates: `S4.run_private_modes` (umask 022 in the test, restored afterward; the
  four files are 0600 and a created out-dir is 0700; a pre-existing out-dir keeps
  its mode; `run` leaves the process umask unchanged even when it fails),
  `S4.tool_integrity_sys_modules` (a decoy module named `run` in `sys.modules`
  makes `run` and `narrate` refuse with exit 1 and call nothing),
  `S4.tool_integrity_path_order` (a decoy directory placed before the repo
  directories on `sys.path` is not used: the real tool runs),
  `S4.run_double_dash`.

Fence: no change to Stage 3 rules, the gate itself, `validate_report`, schema,
or the guard. No packaging of `tools/` or `stage*/` into a wheel.

---

## Stage 5: documentation close-out (LOW, no reviewer)

README quickstart uses the CLI; `DESIGN.md` gains decisions D29 to D33 (evidence
module, condition-aware matching, category derivation, CLI, packaging limit) and
removes the now-fixed limitations (GWAS per-rsID only, ClinVar last-row);
`AGENTS.md` roadmap and status updated; `docs/accepted-limits.md` finalized.
Free checks only: tests, guard, doc link check by the owner.

---

## Known limits carried into the loop (not fixed here)

- `fetch_reference.load_target_entries` dedupes by rsID, first file wins, so an
  rsID listed in two targets files with different conditions keeps one.
- ClinVar `api` mode has no phenotype, so trait fallback from ClinVar is
  unavailable in that mode (carrier derivation is unaffected).
- Alias files remain hand-maintained; unlisted synonyms do not match.

---

## v0.2.0 run: panel expansion (decisions log)

This run is separate from the roadmap items 3 to 5 loop above. It appends to
the same decisions file; no existing entry is changed. Invented or public
identifiers only (rsIDs, gene names); no machine paths.

### Rev 1 (2026-11-13): confirmed brief

- **Objective.** v0.2.0 panel expansion. Evaluate rs1801133 (MTHFR C677T),
  rs1801131 (MTHFR A1298C), rs10455872 (Lp(a)) and rs1799945 (HFE H63D) against
  `docs/panel-curation.md` criteria 1 to 12. Include the markers that pass;
  record the rest as excluded rows with reason codes. Verify the existing HFE
  C282Y entry (rs1800562) and do not duplicate it.
- **Settled decisions.** An excluded-with-reason outcome is acceptable for any
  marker; no positive finding is required. Palindromic sites follow criterion
  4's default exclusion, with no owner exception. MTHFR is a health marker
  (category `carrier`) and Lp(a) is a trait; each is judged against its own
  criteria. No new categories, no ancestry exceptions, no safety-layer or guard
  changes.
- **Definition of done.**
  1. Each of rs1801133, rs1801131, rs10455872 and rs1799945 has a T1 row,
     included or excluded with a reason code; rs1800562 is verified against the
     criteria and any discrepancy recorded.
  2. Each included marker has the supporting rows the curation doc requires
     (ClinVar pair, inheritance and inventory rows for health entries; evidence
     rows for traits).
  3. `python tests/test_pipeline.py`, `python scripts/guard.py --full` and
     `python -B tests/test_release_panel.py` pass at the final commit.
  4. New report wording for included entries implies no diagnosis, no absolute
     risk and no recommendation (criterion 7).
  5. Panel version bumped; tracked content stays generic (public identifiers
     only). See Rev 2 D3 for the meaning of "bumped".
- **Exclusions.** Safety layer and guards; `ROADMAP.md`; the generated
  `data/panel.*.json` files; real data of any kind.
- **Autonomy.** The run may fix reproduced CRITICAL and HIGH defects. Inclusion
  decisions, severity disputes and scope changes go to the owner.
- **Risk tiers.** HIGH for inclusion, exclusion and wording decisions (health
  interpretation); STANDARD for mechanical data, test and doc edits.
- **Stages.** S1 evidence capture and survey; S2 curation records and targets
  entries; S3 report wording and tests. Each stage is reviewed on its own and
  HIGH work is never bundled. Fix rounds: 3 per stage, then the owner decides.
- **Rules.** Synthetic fixtures only in coding and review sessions; no network
  for tests or reproductions; no installs; never push; never commit on `main`.

### Rev 2 (2026-11-13): owner decisions after the S1 survey

- **D1 (capture method).** Raw capture (dbSNP refsnp JSON, ClinVar
  `variant_summary` plus VCV XML, GWAS REST, PubMed/MedGen) is used instead of
  the fetch tool alone. The owner runs the captures; agent sessions stay
  offline.
- **D2 (reserves).** rs1800730 (S65C) is recorded as excluded: palindromic, not
  a reserve. rs3798220 is a named candidate only: no capture now, no reserve
  row, and the reserve text in `docs/panel-curation.md` stays unchanged.
- **D3 (panel version).** "Panel version bumped" means `panel_version` in
  `data/targets.release.json`, `data/targets.release-evidence.json` and
  `data/targets.release-panel.json` is set to `0.2.0` if, and only if, a marker
  is included. The package and pipeline version stays `0.1.0`.
- **D4 (rebuild).** If a marker is included, a later stage may request a
  network rebuild of `data/targets.release-panel.json` and re-pin the sha
  literals, gated by the owner's approval of a request list.
- **D5 (alias pin).** A later stage may update the `condition_aliases.json`
  hash pin if a captured label needs an alias, with the reason recorded.
- **D6 (validator).** A validator tooling ticket (current report contract mode)
  follows as its own reviewed ticket.
- **D7 (review exports).** Review exports use an export that carries `tests/`
  plus a clone with a named branch and a `main` ref for `guard --full`.

### Survey facts that bind later stages

- **rs1799945 is verify-only.** It already has T1, T2, T3 and T5 rows from
  earlier curation packs (excluded `palindromic`; the T1 `retrieved` cell is
  `-`). DoD 1 is met for it already, and a second row fails the consistency
  checks. S2 verifies the row and may fill `retrieved`; it adds no new row.
- **rs1800562 attribution (survey S-7).** The attribution rests on an
  alias-matched 2-star RCV ("Hemochromatosis type 1", multiple submitters, no
  conflicts, Pathogenic). The exact-label RCV ("Hereditary hemochromatosis") is
  single-submitter, 1 star, "Pathogenic, low penetrance". The T1 row records
  the choice. The T2 grammar is VCV-scoped, so the checker cannot see RCV-level
  stars. This is a verification note for the S2 "verified against the criteria"
  statement, not a new defect; S2 re-affirms it in the records.

### Rev 3 (2026-11-13): scope widened with added survey candidates

- **Supersession.** Rev 3 widens the scope of Rev 1 (objective, Definition of
  done) by adding the candidates below. It supersedes no Rev 1 or Rev 2 text,
  which stays as written. Rev 1 and Rev 2 settled decisions, D1 to D7 and the
  survey facts still bind.
- **Added candidates.** Found by a bounded survey from captured public records
  only; no rsID is asserted from memory.
  - MEFV (familial Mediterranean fever): health, category `carrier`.
  - Oxalates: metabolic and hyperoxaluria-related variants; candidates come from
    the survey.
  - PCSK9 (cholesterol regulation): the survey proposes the category (trait or
    health/risk) and the owner decides. The criterion 7 wording constraint
    applies.
  - BCHE (butyrylcholinesterase): candidates come from the survey. A response or
    drug-sensitivity marker that fits no existing category is excluded; no new
    categories are added.
  - SERPINA1: re-evaluate the existing excluded row rs28929474 (reason
    `inheritance-unresolved`; ClinVar pair eligible; T3 UNRESOLVED) against
    captured GeneReviews and MedGen text. The survey may also name other
    SERPINA1 candidates.
- **Verify-only (no new rows).** F5 (rs6025) and F2 (rs1799963) are already
  included; the survey verifies them against the criteria and adds no row.
- **Survey rules.** Candidates only; no table rows are added. Each candidate
  records its identity (SNP or indel), allele and strand status, category, array
  assayability if a public source says so, and a proposed disposition. A
  candidate lacking clean identity, effect allele or strand is recorded as
  excluded with a reason code. An all-excluded outcome is acceptable.
- **Unchanged.** S65C (rs1800730) stays excluded as palindromic; rs3798220
  stays a candidate only; the D3 version rule applies as written; no safety-layer
  or guard changes.
- **Cost note.** The fixed overhead (rebuild, pin updates, wording change,
  reviews) is shared across all included markers.

### Rev 4 (recorded 2026-11-14): owner decisions during S1 to S3

- **D8 (pair reading, owner decision 2026-11-13).** At a multi-allelic site,
  criteria 1 and 4 apply to the reference/effect allele pair (pair reading, as
  the rs28929474 precedent). Every included multi-allelic entry carries a T1
  limitation note that says so.
- **D9 (stage 2 capture, owner decision 2026-11-13).** The stage 2 raw capture
  was approved and run by the owner as STAGE=2.
- **D3 superseded (owner decision 2026-11-14).** Rev 2 D3 said the package and
  pipeline version stays `0.1.0`. The owner decided that the package and
  pipeline versions bump to 0.2.0 in a separate ticket (ticket B). The
  `panel_version` rule in D3 is unchanged.
- **Decision sets (one line each).**
  - r96 (2026-11-14): six MEFV rsIDs excluded as inheritance-unresolved; BCHE,
    AGXT, HOGA1 and GRHPR included as `carrier_status`; VCV 2555 left out of T2
    and T5; MedGen text accepted as the source of the one-copy carrier meaning.
  - r97 (2026-11-14): rs11591147 included as trait "LDL cholesterol levels" with
    an alias group; literal allele rule; cohort ids from PubMed abstract text;
    not ancestry-informative; ClinVar not shown for trait entries.
  - r100 (2026-11-14): cached rows reused for the three v0.1.0 entries; PCSK9
    GWAS rows from the evidence pack's GWAS Catalog associations, because Open
    Targets returned no LDL study; gnomAD effect-allele workaround, with a tools
    fix deferred; frozen pack manifest; ticket split A/B/S3/T.
  - r105 (2026-11-14): the trait sentence repeats the finding's label ("not a
    measurement of" the label "and not a diagnosis") and is ratified.

## v0.3.0 run: S0 temporary-directory cleanup (decisions log)

- **Scope.** GitHub issue #14. One owned run root per process at
  `<parent>/snp-insights-run-<8 chars>`, with a marker file. `tempfile.tempdir`
  and `TMPDIR` are redirected into it. The root is cleaned up on exit, SIGTERM
  and SIGHUP. The sweep is list-only (live, stale, invalid). A read-only audit
  tool is added. Hygiene tests start at TMP1. `scripts/guard.py` is unchanged.
- **D-1 to D-11 (owner, accepted as recommended).** Two HIGH BUILDs and one
  cumulative paired review; no deletion code in S0; the helper lives at
  `scripts/runtmp.py`; no CI change; documentation lines authorized; branch
  `codex/v0.3.0-biomarker-panel` from 07dc614.
- **Owner decisions during review.**
  - T-12 reads as tracked-file copies, 41 to 1 (bound 14), with the fixture
    directory count unchanged (accept all).
  - R128-F3 and R128-F4 are accepted limits (AL-041, AL-042).
  - R128-F6 is rejected: the copyright header matches existing files.
  - `tmp_audit.py` rejects an output path inside the measured parent rather
    than counting it.
  - The same-user rename race is accepted (AL-043).
  - R132-F1 deep nesting is accepted (AL-044).
  - AL-045 to AL-047 are recorded from review candidates.
- **Fix rounds.** BUILD r125 took two FIX rounds (r129, r131); the stage limit
  is three.

## v0.3.0 run: S1 evidence and curation records (decisions log)

- **Evidence pack.** Frozen 2026-11-22 (owner's local date, -05:00; the
  captures carry UTC 2026-11-23) outside the repository as `evidence/v0.3.0`,
  MANIFEST.sha256 sha256
  a67ffeea8f69210b9e79816a5e4b357f052a62a7b82e563e88825725dd704882 (121
  entries). The supplement `evidence/v0.3.0-supp1` (MANIFEST.sha256 sha256
  945768a5ffa75ea9906c895eff18d7125d0bf46bbcb409d8fccd913270719567, 2 entries)
  holds the gnomAD answers for 11-14914878-A-G and -A-C (the latter "Variant not
  found"). GWAS Catalog release not recorded; no public array manifest found.
- **Pack defect.** The derived file `placements.tsv` places rs10741657 on the
  alternate scaffold NW_003871082.1 (the helper kept the last GRCh37
  placement), and `gnomad-variant-ids.tsv` follows it. The raw dbSNP record is
  correct (NC_000011.9, 11:14914878, A>C,G) and is the only source used; no
  value is copied from either derived file, and the pack is not edited.
- **D-1 to D-11 (owner, accepted as recommended, 2026-11-22).**
  - D-1 Capture 9 candidates plus rs11887534 identity-only; rs4245791 not
    captured.
  - D-2 "levels" label forms; D-2b no full GWAS file.
  - D-3 Record the gnomAD v2.1.1 continental effect-allele frequency spread;
    flag at 0.20 or more (threshold set by the owner after seeing the
    numbers); a flagged row is excluded unless the owner includes it with a
    decision id.
  - D-4 Per-candidate inclusion decided at triage after the S1 survey.
  - D-5 Accept same-label pairs; pin the behavior with a test; register an
    accepted limit.
  - D-6 No direction wording added to the report template.
  - D-7 Array manifest: unknown-provisional unless the owner finds a public
    manifest.
  - D-8 Budget re-baseline accepted: 21 clean / 25 max total tickets (with
    D-9: 20 / 24).
  - D-9 The S2 review is folded into the S3 paired review (the S3 export
    contains the S2 diff; the attack list adds rebuild reproducibility).
  - D-10 The S3 ticket may edit the AGENTS.md "Current state" block and its
    pinned test.
  - D-11 The builder may use the existing py312 schema venv for the schema
    pass (run only, install nothing).
- **T-1 to T-6 (owner triage, "accept all", 2026-11-23).**
  - T-1 rs10741657 CYP2R1 "25-hydroxyvitamin D levels": include; the possible
    Finnish Health 2011 / SUNLIGHT overlap is recorded as a limit in
    `limitations` with the owner decision id (D-4a accepted).
  - T-2 rs1801133 MTHFR: exclude `ancestry-informative` (D-3 default; the
    label question is moot).
  - T-3 Other candidates excluded with the survey codes: rs10455872
    `single-study`; rs3798220 `no-independent-confirmation`; rs6544713
    `evidence-not-in-pack`; rs2282679 `single-study`; rs601338
    `no-independent-confirmation`; rs6795970 `no-independent-confirmation`;
    rs174537 `no-independent-confirmation`; rs11887534 `palindromic`. The
    rationale records the screen flag (replication code first, flag in the
    rationale).
  - T-4 Underflowed p-values: the existing `p-malformed` rule stands; accepted
    limit AL-048.
  - T-5 SCN10A: no "Electrocardiographic traits" alias.
  - T-6 Minor items (FADS gene cell, effect allele `?`, retrieved date)
    resolved by the builder from the survey: the rs174537 gene cell is MYRF
    (the captured annotation; no captured record names FADS1 or FADS2), `?`
    is kept in T4 allele cells (it never matches a T1 allele, so the row drops
    as `allele-mismatch` or `trait-mismatch`), and `retrieved` is the UTC
    capture date 2026-11-23.
- **Staged inclusion (orchestrator Option A on r137, delegated by the
  owner).** The release bijection gate needs a targets entry for every
  `included` row, and targets are S2. S1 therefore records rs10741657 as
  `reserve`, with every reserve-applicable gate run. S2 promotes that one
  decision cell to `included` in the commit that adds its targets entry and
  rebuilds the panel, and restores the strict no-reserve assertion in
  tests/test_docs_release.py.
- **r138 decisions (owner, "accept recommendations", 2026-11-23).** R-a: the
  curation release-paragraph gate pins the reserve set to exactly rs10741657
  with a staged-inclusion sentence and splits the pool growth by version
  (v0.2.0 keeps 34 rows, five included, six excluded; v0.3.0 adds ten: none
  included, one reserve, nine excluded). Q2: excluded rows with T4 rows carry
  the evidence effect allele in T1. Q3: alias groups for Lipoprotein(a)
  levels, Plasma total homocysteine and 25-hydroxyvitamin D levels, one
  re-pin, and a test that pins each new row's computed status. Q4: T4 cohort
  source `pmid:<id>` for unknown cohorts and orientation source `dbsnp:rs<id>`
  for unverified rows. Q5: accepted limits AL-048 and AL-049, pinned.
- **Survey correction (S1 BUILD).** Four T4 rows (a30522325, a27438753,
  a27438761, a30522333) have no direction in the captured GWAS records (beta
  "-", no odds ratio); the survey draft said up. They are recorded with
  direction `-`. Neither the rs10741657 status (replicated, two groups) nor the
  rs2282679 status (single-study) changes.
- **Paired review r140/r141 decisions (owner, "accept", 2026-11-23).**
  R141-F2 is an S2 requirement, recorded as accepted: "S2 derives the CYP2R1
  build input from eligible main-effect rows only and adds a test for the
  one-publication case (no intake-interaction or other-trait accession in the
  build input)." S1 makes no code or alias change for it. FIX r142 corrects
  R141-F1 (T4 row a14036 records the Women's Genome Health Study named in
  PMID 20031578, so rs1801133 has three counted groups; the exclusion stays
  `ancestry-informative`, and the cohorts of the 44,147-participant
  meta-analysis stay unresolved and uncounted), R141-F3 (the release
  paragraph gate requires exactly one v0.2.0 growth sentence and the complete
  no-reserves sentence), R141-F4 (the SUNLIGHT ancestry cell is qualified by
  phase), R141-F5 (AL-049 names the T1 and T4 cells that record direction)
  and R141-F6 (the LPA cohort and phenotype summaries).

## v0.3.0 run: S2 panel rebuild (decisions log)

- **Scope.** rs10741657 (CYP2R1, 25-hydroxyvitamin D levels) is promoted from
  `reserve` to `included` with its targets entry, appended as the ninth entry
  after the eight shipped entries, and the release panel is rebuilt offline from
  the frozen v0.3.0 packs. `panel_version` is 0.3.0 in the three release data
  files only (policy 7.2); the package version, `pyproject.toml` and
  `EXPECTED_VERSION` do not change (the tag decision is the owner's).
- **Owner decisions on the blocked r144 attempt (owner, "accept",
  2026-11-23).** U-1: `_s3a_release_trait` picks the PCSK9 trait finding by
  rsID rs11591147, because the panel now has two trait entries; the assertions
  are unchanged. U-2 and U-3: S2 edits the AGENTS.md "Current state" block and
  roadmap item 2 counts ("nine-entry panel (seven health entries, two trait
  entries)"), the two-trait-entries phrase in docs/reference-data.md, and the
  pinned literals `AGENTS_CURRENT_STATE` and `AGENTS_ROADMAP_ITEMS`, counts
  only; D-10 moves from S3 to S2 for these counts only. C-1: the evidence file
  gets only the `panel_version` change, no entry (the build tool refuses curated
  evidence for a non-carrier target). C-2: `gnomad_af` of rs10741657 holds the
  captured G-allele value; the annotator derives the frequency of the effect
  allele A as one minus it (0.3625); the C allele is absent from gnomAD and no
  value is invented for it. C-3: one no-call row for rs10741657 is added to the
  states fixture; end-to-end fixtures stay with S3. C-4: `--retrieved-at` is
  2026-11-23T19:22:03Z, the file time of the supplement's A-G answer.
- **R141-F2 applied.** The CYP2R1 build input holds the two eligible
  main-effect accessions (GCST005367, GCST012014); the intake-interaction
  accession GCST005366 (same publication as GCST005367), GCST005782 and
  GCST000697 are not in it. A test builds the one-publication case and requires
  `single_study`.
- **R141-F3 applied.** The S3B growth gate compares the whole v0.3.0 growth
  sentence, rejects every `reserve` row, and its self-check rejects an extra
  false v0.3.0 growth sentence and a contradictory suffix.

## v0.3.0 run: S3 closure records (decisions log)

- **Test edit accepted (owner, "accept", 2026-11-24).** The edit to
  `tests/test_cli.py` in round r152 sat outside that round's allowed file list.
  It changes one pinned literal that the owner-checkpoint wording change forced.
  The owner accepts the edit.
- **R153-F1 accepted as AL-052 (owner, "accept", 2026-11-24).** The narration
  guard G3 rejects every claim that contains the word "reference" and cites a
  covered-reference finding whose reference genotype is not provable, including
  an accurate sentence that says the call does not establish it. The stage then
  uses the deterministic template prose for that finding. The behavior is
  fail-safe, so G3 is not changed, and the row is recorded in
  `docs/accepted-limits.md`.
- **Adjacent items known and not fixed in v0.3.0 (owner, "accept", 2026-11-24;
  deferred to a later release).**
  - The contradiction text "has no ClinVar classification" for trait entries.
  - The sixth GWAS association for rs10741657.
  - The wording of AL-036.
  - The mixed paths in the v0.2.0 MANIFEST.
  - `scripts/loop_mutations.py` has no argument parser.
  - The owner-checkpoint wording "No reserves exist for v0.1.0".

## v0.4.0 run: Part P prep (decisions log)

- **D-P1 (owner, 2026-11-24).** The package version is 0.3.0 now; v0.4.0 gets its own bump at release verification.
- **D-P2 (owner, 2026-11-24).** The prep branch is `codex/post-v0.3.0-prep`, cut from local main at c3e2786 (the v0.3.0 merge 97b1869 plus one CI dependency commit).
- **D-P3 (owner, 2026-11-24).** Part P gets no independent code review; the owner reviews the pull request.
- **D-P4 (owner, 2026-11-24).** The roadmap gains a shipped-status line under the v0.3.0 heading, and nothing else in the roadmap changes.
- **D-P5 (owner, 2026-11-24).** `stage2/annotate.py` `PIPELINE_VERSION` is bumped to 0.3.0 as version metadata (it stamps `provenance.pipeline_version` and `tests/test_docs_release.py` pins it); no other findings content changes.
- **D-P6 (owner, 2026-11-24).** `scripts/loop_mutations.py` changes only the two anchor strings that named 0.2.0 (the `S4 pyproject version mismatch` and `S4 __version__ changed` mutants); the owner accepts this tooling edit without independent review.

## v0.4.0 run: S1 disease-association contract (decisions log)

- **Branch (owner, 2026-11-24).** The v0.4.0 work is on
  `feat/v0.4.0-disease-associations`, cut from debf910.
- **Stage order and labels (owner decision O-3, 2026-11-24).** S1 contract and
  checkers; S2 curation; owner triage; S3 production support, only if at least
  one marker is included; S4 rebuild and verification. The all-excluded branch
  skips S3.
- **Owner decisions O-1 to O-15 (owner, "Accept all", 2026-11-24).** The
  recommended answers are accepted as stated:
  - **O-1** a new pair (`disease`, `disease_association`); `risk_association` is not reused.
  - **O-2** schema version 1.3.0 for a document with a disease finding; others stay 1.2.0.
  - **O-3** the stage order above.
  - **O-4** odds ratios are recorded in curation only, never printed.
  - **O-5** the D-3 frequency screen: record the spread, flag at 0.20, a flagged row is excluded unless the owner includes it with a decision id; the ancestry caveat is mandatory.
  - **O-6** two independent groups, each with an association row at p at or below 5e-8.
  - **O-7** a survey precedes the S2 build.
  - **O-8** the release version policy applies to an all-excluded outcome; the owner decides whether to release.
  - **O-9** the `gnomad:` typed id is added.
  - **O-10** disease claims are code-owned; no model narration in this release.
  - **O-11** the rare caveat applies at `rare` and `ultra_rare` only.
  - **O-12** reason codes `proxy-only` and `ancestry-unrecorded` are added; `label-mismatch` is reused.
  - **O-13** "protect" is banned in report text; the report says "lower odds".
  - **O-14** GWAS rows for rs11887534 and the context rsIDs are captured after the owner confirms each; no ClinVar capture unless asked.
  - **O-15** the study-record cap of 60 for coronary artery disease is a stop line, decided at capture.
- **R158 findings F1 to F8 (owner, "Fold into S1 BUILD", 2026-11-24).** All
  eight specification-review findings (F1, F2, F3, F4, F5, F6, F7 and F8) are accepted with the reviewer's
  required corrections and folded into S1; there is no separate contract
  revision or second specification round. The S1 build records the corrected
  contract in `docs/disease-associations.md`, each corrected clause marked
  "(amended: R158-F<n>)". Enforcement of F1 (full-mode and online routing keep
  disease findings away from any model) and F6 (an unknown result type raises)
  is production work deferred to S3; S1 states the clauses and their required
  tests.
- **S1 code-review dispositions (owner, "Approve as proposed", 2026-11-24).**
  The findings of the two S1 code reviews (r160 as L, r161 as S) go to FIX
  round 1 (r162):
  - **S-01** the C-43 scope covers disease-association claims and the caveats, notices and limitations used for disease reporting; existing result-type claims keep their validation and wording; a mixed-report test is added and the S3 production test is named.
  - **S-02** every counted disease row is bound to its own pack records: its own rsID's dbSNP record and its GCST in T1 and T5.
  - **S-03** a frequency spread at or above 0.20 blocks inclusion unless an approved owner decision id is cited in limitations (O-5 enforced).
  - **S-04** exemptions apply only to whole sentences at sentence boundaries; glued text is scanned.
  - **S-05** exactly one reason code per evidence state (same finding as L-F2).
  - **S-06** only counted rows decide conflicting-evidence.
  - **S-07** C-52 amended (see the C-52 amendment below).
  - **S-08** the published per-copy odds ratio and interval are captured for every counted row; the group token summarizes the strongest counted row; O-4 unchanged.
  - **S-09** disease caveats, notices and limitations must equal exact registry strings (with L-F1).
  - **S-10** each detected frame is bound to its zygosity; a one-copy/two-copy swap fails.
  - **L-F1** disease text is NFKC-normalized, non-ASCII letters are rejected, and reassurance and absent-follow-up patterns are added.
  - **L-F2** proxy-only only with linked-rsID evidence; label-mismatch only when own rows all mismatch; no-independent-confirmation when neither.
  - **C-52 amendment** in the all-excluded outcome no production code, schema or template change ships; only the contract document and the S1 checkers ship, with the documented exclusions, the unchanged nine-entry panel and the O-8 version policy; S3 is not run.

## v0.4.0 run: S2 evidence and curation (decisions log)

Evidence pack: the v0.4.0 pack (outside the repository), frozen manifest `MANIFEST.sha256` sha256 `8895f896ccba13e1f9dfbd7bd1d23b38357cda1aa3386608003dffb0b8870802`; all 81 listed files verified before curation. The S2 survey preceded this record (owner decision O-7). On 2026-11-24 the owner accepted every item below as recommended ("accept all, accept all") and, for the candidate question, accepted the all-excluded outcome for the four roadmap candidates; no substitute candidate is added in this run (a substitute would be a future scope change).

- **S2-T1** (owner, 2026-11-24): rs10757278 (Coronary artery disease) is excluded, `no-independent-confirmation`.
- **S2-T2** (owner, 2026-11-24): rs2200733 (Atrial fibrillation) is excluded, `no-independent-confirmation`.
- **S2-T3** (owner, 2026-11-24): rs11209026 (Crohn's disease) is excluded, `single-study`.
- **S2-T4** (owner, 2026-11-24): rs4245791 (Gallstone disease) is excluded, `single-study`.
- **S2-T5** (owner, 2026-11-24): the rs11887534 identity record is unchanged and stays excluded `palindromic`.
- **S2-Q1** (owner, 2026-11-24): for rs11209026, rows a23836 (`gwas:GCST000879`), a11989582 (`gwas:GCST001438`) and a24661 (`gwas:GCST001652`) are one evidence group (the conservative reading); the overlap is recorded as this owner decision in the T4 `overlap with` cells and the T1 rationale, not as pack text.
- **S2-Q2** (owner, 2026-11-24): an effect allele that is the majority allele (G, about 0.93, for rs11209026) is excluded; no entry of this kind in v0.4.0.
- **S2-Q3** (owner, 2026-11-24): an odds ratio without an interval (a24661) is not a usable per-copy ratio; the row is dropped `direction-missing`.
- **S2-Q4** (owner, 2026-11-24): Ashkenazi Jewish samples map to `other`, with the text recorded.
- **S2-Q5** (owner, 2026-11-24): when the pack does not show the stage of a row, the T4 stage is `discovery`, recorded as a curator judgment.
- **S2-Q6** (owner, 2026-11-24): the gene cell for rs2200733 and rs10757278 uses the request-list symbols (PITX2, CDKN2B-AS1) and the rationale states the source.
- **S2-Q7** (owner, 2026-11-24): rs11887534 keeps its v0.3.0 row unchanged; no disease-labeled second row.
- **S2-Q8** (owner, 2026-11-24): Catalog association rows without a study record or abstract count as in-pack citations for dropped rows.
- **S2-Q9** (owner, 2026-11-24): no alias is approved; `data/condition_aliases.json` is unchanged.
- **S2-V6** (owner, 2026-11-24): the outcome is all-excluded (V6, amended C-52); S3 is not run; whether to release is the owner's later decision under O-8.
- **S2-A1** (owner, 2026-11-24, S2 survey adjacent finding): the shipped alias "coronary heart disease" in the coronary artery disease group (C-9) is deferred to any future coronary artery disease scope change; log only.
- **S2-A2** (owner, 2026-11-24, S2 survey adjacent finding): the C-13 wording for beta rows with a label-equal trait (contract says trait-mismatch, the evaluator derives direction-missing or allele-mismatch) is deferred to the next release that curates disease rows; log only.
- **S2-A3** (owner, 2026-11-24, S2 survey adjacent finding): the capture helper fetched no study records for sub-threshold rows and the GWAS Catalog release is not recorded; a known limit of the v0.4.0 pack, and the next capture fetches study records for every label-equal row and records the release; log only.
- **S2-A4** (owner, 2026-11-24, S2 survey adjacent finding): GWAS Catalog v2 locations are GRCh38 while the panel is GRCh37; logged, and the AGENTS.md GRCh38 known-gotcha line names the GWAS Catalog v2.
- **S2-A5** (owner, 2026-11-24, S2 survey adjacent finding): the GCST001438 ancestry and sample-size ambiguity is handled by S2-Q4; no further action.
- **S2-R167-F1** (owner, 2026-11-24, r167 review, MEDIUM): the decision gates for S2-Q1, S2-Q6 and S2-V6 accepted contradictory records; fixed in the S2 FIX round by checking the decided content.
- **S2-R167-F2** (owner, 2026-11-24, r167 review, LOW): one sentence states the frequency-spread basis and the 500-allele floor; no per-group frequency table.
- **S2-R167-F3** (owner, 2026-11-24, r167 review, LOW): row and accession ids replace author surnames in the S2-Q1 line; place-named cohort ids are kept.
- **S2-R168-F1** (owner, 2026-11-25, r168 review, LOW): disputed; the rs11209026 af-spread of 0.068 combines genome and exome counts and is unchanged; the S2-R167-F2 sentence states the basis.
- **S2-R168-F2** (owner, 2026-11-25, r168 review, LOW): the af-spread values on the two excluded rows with effect allele `-` are kept, each with a note naming the screened allele and its uncounted source row, stating it is not an effect-allele frequency under C-26.
- **S2-R168-F3** (owner, 2026-11-25, r168 review, LOW): duplicate of S2-R167-F3; same decision.
- **S2-R168-F4** (owner, 2026-11-25, r168 review, LOW): a SHA-256 content digest of the S2 disease T1, T4 and T5 index rows is pinned in the tests; correctness against the pack stays a review duty.
- **S2-R172-F1** (owner, 2026-11-25, r172 review, LOW): the paragraph before the af-spread basis sentence must consist of table lines only; fixed in the S4 release-close BUILD.

## v0.4.0 run: S4 release-close (decisions log)

- **S4-O8** (owner, O-8): the version policy is applied: panel_version and package version are 0.4.0, and the nine panel entries are byte-identical to v0.3.0 apart from the panel_version field.
- **S4-C52** (owner, S-07): the C-52 all-excluded outcome is recorded: no disease association met the contract, no production code, schema or template change ships, and S3 is not run.
- **S4-R162-A2** (owner, r162 adjacent finding A2): the S3 production tests named in C-5, C-6, C-34 and DA.mixed_result_type_report_validates are not built in this outcome; they are deferred to the release that includes a disease row.

## v0.5.0 run: Part P prep (decisions log)

- **D-P1 (owner, 2026-11-25).** No version change in the post-v0.4.0 prep: the package version, `PIPELINE_VERSION` and `panel_version` stay 0.4.0.
- **D-P2 (owner, 2026-11-25).** The prep branch is `codex/post-v0.4.0-prep`, cut from local main at 44963f5 (the v0.4.0 merge).
- **D-P3 (owner, 2026-11-25).** Part P gets no independent code review; the owner reviews the pull request.
- **D-P4 (owner, 2026-11-25).** The roadmap and status texts are the owner-approved paragraphs: the roadmap v0.4.0 status, the README Status first paragraph and the AGENTS.md current-state first paragraph state that v0.4.0 is released (pull request #21, tag v0.4.0) and that v0.5.0 is planned, and the roadmap gains the v0.5.0 and Later sections.
- **D-P5 (owner, 2026-11-25).** The v0.4.0 pre-release checks become shipped-state checks: `V040S4.roadmap_status_exact` and the README and AGENTS.md status pins move to the new exact texts, and `V040S4.no_release_claim` is retired and replaced by exact whole-paragraph pins of the three shipped-status texts, each with a no-continuation rule.
- **D-P6 (owner, 2026-11-25).** AGENTS.md roadmap-to-beta item 6 (full-dump ETL paths) is marked moved to Later.
- **D-P7 (owner, 2026-11-28).** The roadmap section "Candidate — Pharmacogenomics" added by commit e2d88cd is superseded by the approved v0.5.0 section and is removed from docs/roadmap.md in a new commit; e2d88cd stays in history.

## v0.5.0 run: S0 (decisions log)

- **D-S0-1 (owner, 2026-11-28).** The candidate finder has no raw-file option and never reads a raw file: issue #9's `--raw` option and its count of candidates the raw file does not cover are dropped, and docs/reference-data.md records the omission and why.
- **D-S0-2 (owner, 2026-11-28).** Array relevance comes only from public content: an optional `--array-manifest` file keeps only the rsIDs it names and labels the output `array_content: manifest` with the manifest sha256 (never a path); without it the label is `array_content: unverified` and no assayability claim is made; the command never fetches anything.
- **D-S0-3 (owner, 2026-11-28).** The command is the subcommand `suggest-targets`; the default `--min-stars` is 3 and configurable; the ClinVar review-status to stars mapping is stated in the docs and tested; the column names are the real `variant_summary` names.
- **D-S0-4 (owner, 2026-11-28).** The output is a draft targets file in the older targets format with a top-level `_note`, `draft: true`, a blank `effect_allele` and a per-record reason and provenance; `build-panel` refuses a file that carries the `draft` key until a person removes it; the output is deterministic and is written with the output guard of `run` (no clobber, no symlink, refused inside the repository without `--force`, private mode).

## v0.5.0 run: S0 review dispositions

- **F1 (owner, 2026-11-28; review r179, MEDIUM).** FIX: `--array-manifest` refuses raw-genotype-style input (genotype or allele-call header names, genotype-looking values in any column, headerless tables, raw-file comment headers) at the header or first offending row, before the rest of the file is read or hashed; the manifest contract is an rsID-only list or a table whose only used column is an rsID column.
- **F2 (owner, 2026-11-28; review r179, LOW).** FIX: the `--condition-contains` text is never written to the output; the output records only `condition_filter` (true or false) and the count of rows it excluded.
- **F3 (owner, 2026-11-28; review r179, LOW).** FIX: `tests/test_pipeline.py` runs `tests/test_suggest_targets.py` so the CI run covers the candidate finder; a pipeline check fails if the wiring is removed; `.github/` is untouched.
- **F4 (owner, 2026-11-28; review r179, LOW).** REJECT: the copyright line in the new files matches the existing repository convention (the same line is in every existing source file); the guard passes; no change.
- **Approval (owner, 2026-11-28).** The orchestrator dispositions F1 FIX, F2 FIX, F3 FIX and F4 REJECT are approved as proposed.
- **F1 residual (owner, 2026-11-28; review r181, LOW).** ACCEPTED as AL-055: a manifest whose first line is extremely long is read in full before the raw-like refusal runs; nothing is hashed on a refused file; the manifest reader is not changed.

## v0.5.0 run: S1 contracts (decisions log)

- **Q-1 (owner, 2026-11-29).** Two new (category, result_type) pairs and one finding per marker; SERPINA1 is a `discussion_prompt`, not a carrier entry.
- **Q-2 (owner, 2026-11-29).** Schema version 1.3.0 only for a findings document that carries a finding of a new type.
- **Q-3 (owner, 2026-11-29).** Sections `s_discussion_prompts` "Discussion prompts" and `s_pgx` "Pharmacogenomics", after the associations section.
- **Q-4 (owner, 2026-11-29).** No model narration of the new types.
- **Q-5 (owner, 2026-11-29).** A source phenotype term only for the four haplotype genes, with a complete and unambiguous result and at least one allele detected; never for a single-marker gene or an all-reference result.
- **Q-6 (owner, 2026-11-29).** The gene state table (PGX-6) and the all-reference wording (PGX-12) as written; no separate `partial` state.
- **Q-7 (owner, 2026-11-29).** UGT1A1 is excluded; CYP2B6 is deferred; G6PD is a conditional single-marker include.
- **Q-8 (owner, 2026-11-29).** Palindromic resolution requires a public data-side forward-strand statement; without one at capture there is no palindromic entry in v0.5.0 (the owner confirms at the S3 capture).
- **Q-9 (owner, 2026-11-29).** The CPIC bar is the exact level strings `A` and `B` at the capture date.
- **Q-10 (owner, 2026-11-29).** D3 ("each rule its own review") is one BUILD per rule group and a per-rule verdict inside the paired reviews (three pairs in S2); the tag budget is soft.
- **Q-11 (owner, 2026-11-29).** The non-GWAS route admits traits with the stricter bar: two independent groups, including one study.
- **Q-12 (owner, 2026-11-29).** A prompt is shown for a detected allele only, always with the sentence that the report cannot say whether it applies to the reader.
- **Q-13 (owner, 2026-11-29).** A claim may name up to four registry drugs per gene; this supersedes the candidate text "no drug list".
- **Q-14 (owner, 2026-11-29).** New accepted-limits rows only when a rule lands (S2); the RC rules do not alter disease clauses C-33 and C-16; BCHE is unchanged in v0.5.0.
- **Q-15 (owner, 2026-11-29).** D2 is a topic phrase for a level test; "your level", "supplement" and "take" never appear.
- **Q-16 (owner, 2026-11-29).** The files are docs/discussion-prompts.md, docs/pharmacogenomics.md and docs/rule-changes.md; `tests/test_contracts.py` is wired into the pipeline; the registries live in `tools/prompts.py`.
- **Q-17 (owner, 2026-11-29).** The owner answered these points before the specification review.
- **Q-18 (owner, 2026-11-29).** The RC-1 thresholds and the RC-5 bound are proposals for the specification review to challenge.
- **D1 to D6 (owner, 2026-11-25).** The approved v0.5.0 project decisions (D1 prompt kinds and evidence bar, D2 supplements, D3 the six rule changes, D4 pharmacogenomics depth, D5 HLA and APOE out, D6 build-loop routing) are cited by id in docs/discussion-prompts.md and docs/pharmacogenomics.md; they are not restated here.
- **S1-SPEC-1 (owner, 2026-11-29; review r185, HIGH).** ACCEPTED: the RC-4 limits and no-change text is replaced by the reviewer's text and the five expected T4 row changes are pinned; it lands in the rule-changes build of S1, not in this one.
- **S1-SPEC-2 (owner, 2026-11-29; review r185, HIGH).** ACCEPTED: R12 exempts a fixed frame skeleton, a registered phenotype term or a complete fixed caveat or notice string only by whole-sentence exact equality, with no substring or partial exemption; the G6PD scope line is the registered caveat `g6pd_scope`; lands in this build (DP-21, DP-22, DP-23, PGX-14, PGX-20, PGX-21).
- **S1-SPEC-3 (owner, 2026-11-29; review r185, MEDIUM).** ACCEPTED: PGF-05 is split into PGF-05a (`not_covered`, completeness none) and PGF-05b (`not_covered`, partial); lands in this build (PGX-20).
- **S1-SPEC-4 (owner, 2026-11-29; review r185, LOW).** ACCEPTED: DPF-N-09 and DPF-N-10 are broadened and DPF-N-19 (negative start) is added, so "Your absolute risk is elevated.", "Call your doctor immediately." and "Do not start warfarin." are rejected; lands in this build (DP-21).
- **Review notes (owner, 2026-11-29; review r185).** The DP-8 test enumerates result types from the schema enum and the valid-pair table, not from the section tuple (DP-8); the RC-5 edge-truncated reference window is treated as missing, not as a mismatch (rule-changes build).
- **B-1 (owner, 2026-11-29; build r186).** README.md gains one sentence in its Testing section, after the candidate-finder sentence: "`tests/test_contracts.py` checks the discussion-prompt and pharmacogenomics contracts."; no other README change.
- **B-2 (owner, 2026-11-29; build r186).** The hygiene bound `PEAK_LIVE_BYTES` in tests/test_tmp_hygiene.py rises from 25 * 1000 * 1000 to 30 * 1000 * 1000 bytes (a hygiene bound, not a privacy guard); measured peak 23,880,929 bytes at the base and 26,082,838 bytes with the new docs and tests; nothing else in that file changes.
- **B-3 (owner, 2026-11-29; build r186).** PGF-05a reads "<gene>: none of the defining markers was measured by this array; the tested alleles were not measured. That gives no information about whether the tested alleles are present."; rule R10 is unchanged; marked "(amended: r185-S3, r186-B3)".
- **B-4 (owner, 2026-11-29; build r186).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact.
- **B-5 (owner, 2026-11-29; build r186).** The fifteen S1-tagged checks not built in S1 (DP-2, DP-3, DP-4, DP-12, DP-13, DP-14, DP-28, DP-32, PGX-2, PGX-4, PGX-7, PGX-15, PGX-16, PGX-17, PGX-22) move to S2, marked "(amended: r186-scope)".
- **R12 (rule name and scope).** The new validator rule R12 scans every claim, caveat and notice of a `discussion_prompt` or `pgx_gene` section with DPF-N-01 to DPF-N-19 after normalization, the exact-equality exemptions and identifier removal; it never runs on any other result type; S4 builds it.
- **Q-4 narration filter (requirement for S4).** DP-33: `tools/prompt.py` `build_messages` deep-copies the whole findings document today; S4 replaces that copy on every route by one with every new-type finding removed, before any model client is called, tested on the exact payload.
- **Units of later work.** S2 starts with the foundation, the DP-8 unknown-result-type refusal and the every-known-type-has-a-section test, before any new type; then the rule groups and the haplotype caller; S3 is the owner-run capture and curation; S4 is the report sections, R12, the narration filter and the release verification.

## v0.5.0 run: S1 rule changes (decisions log)

- **S1-SPEC-1 landed (owner, 2026-11-29; build r188).** The RC-4 limits and no-change text of docs/rule-changes.md is the reviewer's replacement text, marked "(amended: r185-S1)" at RC-4.3 and RC-4.6; the five expected T4 row changes (a64204762, a87278698, a93377763, a93518615, a101329191) are pinned in tests/test_contracts.py by running the production replication function over the shipped T4 with the exact parser; none of the nine shipped entries changes.
- **RC-5 flank (owner, 2026-11-29; review r185 note, build r188).** The 50-base bound is an event-length maximum, not a flank guarantee: RC-5.9 (marked "(amended: r185-note)") requires a reference window that covers both records and contains the stop base of the left alignment, and a window truncated at the reference edge is treated as missing (`no-reference-window`), never as a canonical mismatch.
- **Q-8 applied (owner, 2026-11-29; build r188).** RC-1 resolves a palindromic marker only with a typed public data-side source (`manifest:` or `doc:`) that documents forward-strand reporting; without one at capture there is no palindromic entry in v0.5.0 and the rule ships as tooling, which the tests treat as a valid all-excluded outcome.
- **Q-10 applied (owner, 2026-11-29; build r188).** Each S2 rule group is its own build with its own tests-only red commit and mutants, and the paired reviews give a verdict per rule (RC-0.7).
- **Q-14 applied (owner, 2026-11-29; build r188).** S1 adds no accepted-limits row; the rows that supersede AL-014 (RC-1), AUTO-1 (RC-2), and AL-021 with AL-048 (RC-4) are appended with each rule in S2.
- **Q-18 applied: RC thresholds (owner, 2026-11-29; build r188).** The RC-1 thresholds 0.15 (band), 0.10 (agreement) and 0.30 (complement) and the RC-5 event bound of 50 bases are recorded as owner-accepted proposals; they are machine-read from docs/rule-changes.md and pinned by the S1 gates, and changing one needs a new owner decision.
- **S2 build order (plan; build r188).** The DP-8 foundation first (the unknown-result-type refusal and the every-known-type-has-a-section test), then RC-4 with RC-3, then RC-1 with RC-2, then RC-5 with RC-6, then the haplotype caller; each group is one build with a tests-only red commit, mutants and a paired review.
- **Exact-tail pin (build r188).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, as for B-4.

## v0.5.0 run: S1 code review dispositions

- **S1-R190-F01 (owner, 2026-11-29; review r190, HIGH).** FIXED: PGX-8 defines `alleles_detected` as the confirmed set (each named allele with its minimum copy count over all consistent diplotypes) and records `detected_markers` separately; PGX-10 (c) needs a confirmed named allele; PGX-20 adds the marker-only frame PGF-02m and selects it first; the PGX-11 worked example has an empty confirmed set and names no medicine.
- **S1-R190-F02 (owner, 2026-11-29; review r190, MEDIUM).** FIXED: PGF-05a separates markers with no usable call from markers not measured, and the last sentence of PGF-05b speaks only of the unmeasured markers; every missing and mixed no-call/missing row is tested against the production R10 and R1 to R4.
- **S1-R190-F03 (owner, 2026-11-29; review r190, MEDIUM).** FIXED: PGX-20 binds the exact allele statements AS-1 (one or two copies), AS-2 (hemizygous) and AS-3 (any other call) to PGF-02 for each call; the PGX-14 conditional exclusion stays.
- **S1-R190-F04 (owner, 2026-11-29; review r190, MEDIUM).** FIXED: the S1 drug evidence checker requires the exact `cpic:<gene>-<drug>` id of the finding gene and the named drug, with a wrong-gene negative; the A/B level check stays.
- **S1-R190-F05 (owner, 2026-11-29; review r190, MEDIUM).** FIXED: RC-5.2 lets only an equal pair that the base placement rule accepts as a left-anchored indel skip the reference window; any equal pair that needs normalization must pass RC-5.9.
- **S1-R190-F06 (owner, 2026-11-29; review r190, MEDIUM).** FIXED: DP-21 step 3 removes only complete occurrences of identifiers inserted from the cited fields of the text; any other digit-bearing word stays in the scan.
- **S1-R190-F07 (owner, 2026-11-29; review r190, LOW).** FIXED: the R3 list `STRONG_WORDS` is pinned by digest beside `PRESCRIPTIVE`.
- **S1-R190-F08 (owner, 2026-11-29; review r190, LOW).** FIXED: the Q-13 four-drug line is pinned, and each of the fifteen B-5 clauses must name its S2 check.
- **S1-R190-F09 (owner, 2026-11-29; review r190, LOW).** REJECTED: the copyright header of the new test module follows the existing repository convention used by every source file, and the guard passes; no header changes.
- **S1-CODE-1 (owner, 2026-11-29; review r189, MEDIUM).** FIXED: DP-21 step 3a fails closed on any non-ASCII letter or combining mark left after NFKC and identifier removal, so lookalike letters cannot pass the scan; the registered exact-equality texts are ASCII and unaffected.
- **Survivor notes (owner, 2026-11-29; review r189, LOW).** FIXED: the RC-4.2 sentence on ASCII mantissa and exponent digits and the DP-21 NFKC step are pinned, so a change to either fails a test.
- **B-3 amended (owner, 2026-11-29; review r190).** PGF-05a reads "<gene>: none of the defining markers yielded a usable call; at least one defining marker was not measured by this array. That gives no information about whether the tested alleles are present."; rule R10 is unchanged; marked "(amended: r190-F02, r186-B3)".
- **Approval (owner, 2026-11-29).** "Approve as proposed": fix F01 to F08, S1-CODE-1 and the two survivor notes; the new PGF-05a text; F09 rejected.
- **Exact-tail pin (build r191).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, as for B-4.

## v0.5.0 run: S1 confirm review disposition

- **S1-R192-N01 (owner, 2026-11-29; review r192, MEDIUM).** FIXED in FIX round 2 (build r193): DP-21 step 3 removes a cited value before the R12 scan only when the value as stored matches the grammar of its kind (rsID `rs[0-9]+`, gene symbol `[A-Z][A-Z0-9-]{0,19}`, star allele `\*[0-9]{1,3}[A-Z]?`); a malformed cited value stays in the scanned text and is scanned by every pattern and by step 3a.
- **S2 schema requirement (owner, 2026-11-29; review r192).** S2 constrains the rsID, gene and star-allele fields of the new-type findings in the findings schema to the DP-21 grammars; the schema is not changed in S1.
- **Exact-tail pin (build r193).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, as for B-4.
- **S1-R194-N01 (owner, 2026-11-29; review r194, LOW).** ACCEPTED as AL-056: a gene value that matches the gene-symbol grammar but is also a forbidden word written in capitals is removed from the scanned text when the finding cites it as its gene; S2 requires the cited gene to be a member of the curated gene registry of the panel being built (a closed list), in addition to the grammar. This one S1 row supersedes the S2-only rule of decision Q-14 for this limit (owner acceptance, 2026-11-29); RC-0.5 names it as the one exception.

## v0.5.0 run: S2 foundation

- **S2 foundation (build r198, 2026-11-30).** Landed: the DP-8 refusal (an unknown `result_type` raises in the template and is an R7 error in the validator, and a release finding cited only by the Summary is an R7 error); findings schema 1.3.0 for `discussion_prompt` and `pgx_gene`, with the two-way DP-6 gate and the DP-21 step 3 grammars on the gene, rsID and star-allele fields; the two DP-3 pairs in `tools/build_panel.py` and the checker tables; `tools/prompts.py` with the closed prompt-kind vocabulary, the closed gene registry and empty phrase registries; the sections `s_discussion_prompts` and `s_pgx`, rendered only when a finding of the type exists. The nine-entry document and report are byte-identical and still declare 1.2.0.
- **B-1 (owner, 2026-11-30; build r197).** Option A: the S3F schema test strips the enumerated S2 additions and compares the rest to its unchanged digest; the additions have their own pin in tests/test_contracts.py.
- **B-2 (owner, 2026-11-30; build r197).** The rsID pattern is `^rs[0-9]+$` with no maximum length; the gene symbol has maximum length 20 and the star-allele name maximum length 5.
- **Requirement 4 (build r198).** `tools/build_panel.py` refuses a new-type entry whose gene is not a member of the gene registry of its result type in `tools/prompts.py`, in addition to the grammar; the AL-056 row stays in the register.
- **r186-scope clauses (build r198).** Closed: DP-2, DP-3 and PGX-2. Remaining for S2 BUILD #4 to #7: DP-4, DP-12, DP-13, DP-14, DP-28, DP-32, PGX-4, PGX-7, PGX-15, PGX-16, PGX-17 and PGX-22.
- **Deferred (build r198).** The annotator emits `schema_version` 1.3.0 with the `pgx_gene` assembly (BUILD #7) or in S4; no finding of a new type is produced before then.
- **Exact-tail pin (build r198).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, as for B-4.

## v0.5.0 run: S2 BUILD #4 (RC-4, RC-3)

- **S2 BUILD #4 (build r200, 2026-12-01).** Landed: RC-4 (the exact decimal p-value parse in `_parse_p`: X-MAX 7 and P-THRESHOLD 5e-8 from the `rc4-grammar` block, underflowing values parse, the 17-digit boundary is exact; the five T4 `counted` cells move to `yes`; the computed statuses of rs10455872 and rs3798220 change; T1 and the nine findings are unchanged) and RC-3 (source precedence in `check_inheritance_table`: genereviews, clingen, pmid, medgen; `states:` and `precedence:` tokens in the T3 sources cell; the shipped T3 rows and outcomes are unchanged). Each rule has its own tests-only red commit, its own green commit and its own mutants. No p-value parse exists in tools/ or stage2/, so no production file changed.
- **Q-1 to Q-4 (owner, 2026-11-30; build r199 blockers, approved as recommended).** Q-1: a closed `RC4_S3_PENDING` map in `R1B.v030_s1_replication_recomputed` holds rs10455872 and rs3798220 at their recorded T1 claims and pins their new computed outcome; S3 deletes it. Q-2: `R1B.syn_p_value_bounds` compares Decimal values and `1e-400` parses. Q-3: the characterization harness serializes a Decimal as its string and only the `_parse_p` pin moves. Q-4: the optional `states:<typed-id>=<MODEL>` tokens and at most one `precedence:` token in the T3 sources cell; `MIXED` never decides; the T3 header, the shipped rows and the vocabulary are unchanged.
- **Pin moves (build r200; RC-0.2, RC-0.4, RC-0.5, RC-4.6).** The method-sections hash moves once per rule section (Replication for RC-4, Inheritance gate for RC-3). The `_parse_p` characterization pin moves, and the S1 gates that described the float base (`RC.rc4_five_row_changes_on_the_shipped_t4`, `RC.rc4_exact_decimal_grammar_and_boundary`, `RC.interaction_matrix_rows`, `RC.characterization_pins_of_six_checker_functions`) measure against the frozen float parser `legacy_parse_p`; the other five characterization pins are unchanged. The register pins end at AL-057 (`R4B.accepted_limits_rows_append_only`, `R4B.accepted_limits_rows_028_to_030_present`, `R6.accepted_limits_al031_al032_verbatim`, `RC.contract_text_is_final_and_generic`).
- **Register (build r200; Q-14).** AL-057 is appended after AL-056: RC-4 supersedes AL-021 and AL-048, which stay in the register unedited.
- **r186-scope clauses (build r200).** Closed: none (RC-4 and RC-3 are rule-change clauses, not r186-scope clauses). Remaining for S2 BUILD #5 to #7: DP-4, DP-12, DP-13, DP-14, DP-28, DP-32, PGX-4, PGX-7, PGX-15, PGX-16, PGX-17 and PGX-22.
- **S2 gates closed (build r200).** RC.s2_parse_p_exact_decimal, RC.s2_parse_p_fixtures, RC.s2_t4_row_changes_pinned and RC.s2_rc4_s3_pending_map_pinned (RC-4, Q-1); RC.s2_t3_precedence_checker, RC.s2_t3_precedence_limits and RC.s2_t3_precedence_fixtures (RC-3); RC.s2_table_pins_per_rule (RC-0.2 for these two rules; each later rule adds its own pins) and RC.s2_t3_outcomes_pinned; RC.s2_method_sections_hash_moves and RC.s2_last_row_pin_moves (RC-0.4, RC-0.5). Remaining: the S2 gates of RC-1, RC-2, RC-5 and RC-6.
- **Exact-tail pin (build r200).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, as for B-4.

## v0.5.0 run: S2 code review 1 fixes (BUILD #3 areas)

- **S2 code review 1 fixes, BUILD #3 areas (fix r203, 2026-12-01).** Findings S2-R202-F2, F3, F5, F7 (= S2-R201-F2), F9 and F10 of the code reviews r201 and r202, under the owner decision of 2026-12-01 (fix all). Each finding has its own tests-only red commit and its own green commit; the RC-3 and RC-4 findings (F1, F4, F6, F8) belong to fix r204.
- **F2 (DP-5 item 4).** The new-type conditional of schema/findings.schema.json requires `evidence.association` to equal `none` for `discussion_prompt` and `pgx_gene`; the association enum and the 1.2.0 documents are unchanged.
- **F7 (DP-21 step 3, B-2).** The gene, rsID and star-allele patterns append the end-of-input lookahead `(?![\s\S])` after `$`, so a final line feed is rejected under JSON Schema search semantics; the B-2 bounds (gene 20, star allele 5, no rsID bound) are unchanged.
- **F3 (DP-3, AL-056).** `tools/build_panel.py` refuses an entry of category `prompt` or `pgx` that has no `result_type`, so the pair and gene-registry checks always run for it; the legacy missing-key path of the other categories is unchanged.
- **F5 (DP-7, DP-8).** Rule R7 requires a new-type finding to be cited by its own named section (`s_discussion_prompts`, `s_pgx`) in template, model and unlabeled reports; a renamed or other section does not count, an omission recorded in `omitted_findings` is exempt as before, and the Summary-only refusal and the three existing types are unchanged.
- **F9 (DP-18).** `tools/prompts.py` scans a registry phrase in the DP-21 step 0 normal form (NFKC, whitespace collapsed), so a superscript digit or a full-width forbidden word is caught.
- **F10 (PGX-8).** The provisional claim of a detected `pgx_gene` finding with no confirmed named allele states that tested marker alleles were detected and gives no copy count; a finding with a confirmed named allele, the three existing types and the `discussion_prompt` placeholder are unchanged.
- **Pin moves (fix r203).** `S2_SCHEMA_ADDITIONS_SHA256` (F2, F7) and the identifier-pattern literal of `DP.schema_1_3_0_structure_and_grammars` (F7); the positive new-type fixture of tests/test_contracts.py carries association `none` (F2). No accepted-limits row is added and no contract clause is amended.
- **Exact-tail pin (fix r203).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, as for B-4.

## v0.5.0 run: S2 code review 1 fixes (BUILD #4 areas)

- **S2 code review 1 fixes, BUILD #4 areas (fix r204, 2026-12-01).** Findings S2-R202-F1 (= S2-R201-F1), F4, F6 and F8 of the code reviews r201 and r202, under the owner decision of 2026-12-01 (fix all). Each finding has its own tests-only red commit and its own green commit, on top of fix r203. The code is the checker in tests/test_release_panel.py; no production file changed.
- **F8 (RC-3.2, Q-4).** A `states:` token on a source type outside genereviews, clingen, pmid and medgen is the diagnosed error `statement-source-unranked` and is left out of the deciding set, so `SOURCE_RANK.index` is never called on another type.
- **F1 (RC-3.3, Q-4).** For a resolved row, a MIXED statement of a ranked source in the pack of the row that outranks the highest explicit stating source, or that stands alone, is `precedence-mixed-higher`: MIXED never decides and a lower source cannot resolve the row past it. An UNRESOLVED row may say MIXED.
- **F6 (RC-3.2, Q-4).** The tokens of an AD row get the full precedence check against the model AD, and those of an UNRESOLVED row get the statement checks and cannot carry a `precedence:` token (`precedence-on-unresolved`); malformed tokens are errors on every row. The shipped T3 rows carry no token and are unchanged.
- **F4 (RC-0.6, disease C-16).** The reserved disease evaluator keeps the float parser and the float threshold of v0.4.0: `evaluate_replication` takes optional `parse_p` and `threshold` arguments whose defaults are the exact RC-4 parser and the Decimal threshold, and `evaluate_disease` passes `_parse_disease_p` and `DISEASE_P_THRESHOLD`. `DA.c16_legacy_p_value_semantics` pins the behavior and passes on the pre-RC-4 base.
- **Pin moves and limits (fix r204).** `RC.s2_t3_precedence_limits`: the assertion that genereviews MIXED with medgen AR gave no error now expects `precedence-mixed-higher` and still no `precedence-missing` (F1). No accepted-limits row is added and no contract clause is amended. AL-057 states that RC-4 supersedes AL-021 and AL-048 without naming the disease exception; docs/accepted-limits.md is outside this fix, so the qualification the review r202 proposes is left to the orchestrator.
- **Exact-tail pin (fix r204).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, as for B-4.

## v0.5.0 run: S2 BUILD #5 (RC-1, RC-2)

- **S2 BUILD #5 (build r206, 2026-12-02).** Landed: RC-1 (palindromic resolution: `check_strand` and `check_build` accept `GRCh37/forward;strand-resolved` and an entry strand `resolved` only when the Strand resolution table shows the evidence side (A), dbSNP and ClinVar agreement or the frequency rule with the `rc1-thresholds` values compared as exact decimals, and the data side (B), one `manifest:` or `doc:` id; never on a chromosome other than 1 to 22, for a `disease_association` or at an indel; the caveat `strand_resolved`; the build refuses a release entry strand outside `forward` and `resolved`) and RC-2 (`check_chromosomes` accepts X only for `discussion_prompt` and `pgx_gene`; the template words a new-type X result by `call.zygosity` and never names the sex). Each rule has its own tests-only red commit, its own green commit and its own mutants, after one characterization commit. No palindromic or X entry is curated, and the nine findings and the raw.sex.txt outputs are byte-identical.
- **Structural choices (build r206).** The resolution evidence is a new Strand resolution table under Tables in docs/panel-curation.md (no T-number: T6 and T7 are named by DP-13 and PGX-22), empty in this release (Q-8); `doc:<id>` is a typed id; `check_strand` and `check_build` take the table as an optional argument and behave as before without it; the X single-copy frame also needs equal letters, and a missing or unknown inferred sex gives the neutral frame; stage2/annotate.py is unchanged, because it already passes `resolved` through and marks the hemizygous call.
- **Pin moves (build r206; RC-0.2, RC-0.4, RC-0.5).** The method-sections hash moves once per rule (Criteria and Typed ids for RC-1, Exclusion rule AUTO-1 for RC-2); the six checker characterization pins are unchanged. The register pins end at AL-059 (`R4B.accepted_limits_rows_append_only`, `R4B.accepted_limits_rows_028_to_030_present`, `R6.accepted_limits_al031_al032_verbatim` with its nothing-follows check, `RC.contract_text_is_final_and_generic`, `RC.s2_last_row_pin_moves`). The document gates `R1B.genome_build_grch37`, `R1B.strand_ambiguous_flagged_or_absent` and `R1B.evidence_index_ids_resolvable` read the Strand resolution table.
- **Register (build r206; Q-14).** AL-058 (RC-1 supersedes AL-014) and AL-059 (RC-2 supersedes AUTO-1) are appended after AL-057; AL-014 stays in the register unedited.
- **r186-scope clauses (build r206).** Closed: none (RC-1 and RC-2 are rule-change clauses; DP-28 and PGX-7 cite RC-1 but need the evidence tables of the later builds). Remaining for S2 BUILD #6 and #7: DP-4, DP-12, DP-13, DP-14, DP-28, DP-32, PGX-4, PGX-7, PGX-15, PGX-16, PGX-17 and PGX-22.
- **S2 gates closed (build r206).** RC.s2_checkers_accept_strand_resolved, RC.s2_strand_resolved_caveat_registered, RC.s2_resolved_genotype_read_as_stated and RC.s2_t1_palindromic_rows_pinned (RC-1); RC.s2_check_chromosomes_x_exception, RC.s2_hemizygous_frame, RC.s2_y_par_mt_stay_excluded, RC.s2_x_sex_fixtures and RC.s2_raw_sex_outputs_byte_identical (RC-2). Remaining: the S2 gates of RC-5 and RC-6.
- **Exact-tail pin (build r206).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, as for B-4.

## v0.5.0 run: S2 BUILD #6 (RC-5, RC-6)

- **S2 BUILD #6 (build r208, 2026-12-02).** Landed: RC-5 (indel normalization: `tools/evidence.py` holds the pure functions `trim_indel`, `canonical_indel`, `map_indel` and `parse_window` and the bound `E_MAX`, which agree with the S1 reference implementation and its brute-force corpus; `map_placement` takes the pack's typed `refseq:<accession>:<start>-<end>` window, trims and left-aligns two indel placements before comparing them, checks the window's accession, span and stop base against the placements, and reports `no-reference-window` or `normalization-mismatch`; nothing is fetched) and RC-6 (the non-GWAS route: the T6 table with its header, cell grammar, bar per category, independence by the cluster rule and limits; `check_trait_table` accepts T6 rows as a second way to meet the trait bar and never as a mix; `derive_association` takes `route` and `groups`; `tools/build_panel.py` reads `route` and `non_gwas_groups` of a trait target; the findings schema gains the optional `evidence.route` enum; `stage3/run.py` words a non-GWAS trait clause as `Evidence tier: <tier>, from published clinical and functional studies.`), and the owner-approved bound change T-1 (TMP11 peak bound 30 MB to 36 MB). Each rule has its own tests-only red commit, its own green commit and its own mutants, after one characterization commit. No entry is curated, nothing uses the route, and the nine findings and the report bytes are unchanged.
- **Structural choices (build r208).** `map_placement(rec, dbsnp)` with two arguments is the base rule and keeps every pinned outcome; `map_placement(rec, dbsnp, window=...)` applies RC-5, with `None` meaning the pack holds no window, so a missing window is `no-reference-window` and never a default or a fetch. A window record is `{"id": "refseq:<accession>:<start>-<end>", "sequence": ...}`; a placement may carry the RefSeq `accession`; the `refseq:` id is parsed by `parse_window` only and the T1 typed-id grammar is not widened. The T6 header and cell grammar are fixed in tests/test_release_panel.py with their own source-id grammar by kind. The trait route is the GWAS replication or the non-GWAS bar, never a sum of the two. The route reaches the findings schema as an optional `evidence.route` with no `schema_version` rule; the S3F strip list gains one deletion.
- **Pin moves (build r208; RC-0.2, RC-0.4, T-1).** The method-sections hash moves once per rule (Allele mapping for RC-5, Replication for RC-6; the cited sentence `No normalization is performed` stays); `S2_SCHEMA_ADDITIONS_SHA256` and `schema_additions()` gain `evidence_route`; the S3F schema strip deletes `evidence.route`; `PEAK_LIVE_BYTES` of tests/test_tmp_hygiene.py moves from 30 MB to 36 MB (owner ruling T-1: measured peaks of 23.9 to 30.7 MB on one tree) with a pinned assertion. The characterization pins of RC-5.6 and RC-6.6, the six checker pins and the nine-entry digests are unchanged.
- **Register (build r208).** No accepted-limits row is added: RC-0.5 names RC-1, RC-2 and RC-4 only, and no pinned clause of RC-5 or RC-6 demands one.
- **r186-scope clauses (build r208).** Closed: DP-13 (the T6 header and cell grammar are fixed and checked by `check_t6_cells`, `evaluate_t6` and `check_t6_table`). Remaining for S2 BUILD #7: DP-4, DP-12, DP-14, DP-28, DP-32, PGX-4, PGX-7, PGX-15, PGX-16, PGX-17 and PGX-22.
- **S2 gates closed (build r208).** RC.s2_map_placement_normalizes, RC.s2_normalize_function_in_evidence, RC.s2_map_placement_fixtures, RC.s2_indel_free_outcomes_pinned and RC.s2_checker_verifies_window_accession (RC-5); RC.s2_t6_grammar_and_checker, RC.s2_derive_association_route, RC.s2_t6_limits, RC.s2_t6_fixtures and RC.s2_derive_association_outputs_pinned (RC-6). Remaining: the S2 gates of the haplotype caller.
- **Open item (build r208).** A panel variant `route` reaches a finding only after `stage2/annotate.py` passes it into `evidence`; that one-line change is outside this build (stage2 belongs to S2 BUILD #7), and nothing curated uses the route, so no shipped output is affected.
- **Exact-tail pin (build r208).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, as for B-4.

## v0.5.0 run: S2 code review 2 fixes A (BUILD #5 areas)

- **S2 code review 2 fixes A (build r211, 2026-12-02).** Fixed the three BUILD #5 findings of the code-review pair r209 and r210 (owner decision 2026-12-02, ruling R-1): S2-R210-F1 (RC-2.3, RC-2.4: a Y call together with a heterozygous X call anywhere in the file infers `unknown`, so no X call is hemizygous and the neutral frame is used; the one change in `stage2/annotate.py` is the male return of `infer_sex`), S2-R210-F2 = S2-R209-F1 (RC-1.2: on the `frequency` route both frequencies name one continental group of `AFR`, `AMR`, `EAS`, `EUR` or `SAS` and the evidence sources hold exactly one `gnomad:` record on the row's chromosome with the two letters of the pair; the data side has one grammar, the typed-id grammar of `manifest:` and `doc:`) and S2-R210-F3 (RC-1.2, RC-1.3: `tools/build_panel.py` refuses a release entry whose read dbSNP pair is A/T or C/G unless its strand is `resolved`). Each finding has its own tests-only red commit and its own green commit.
- **Pin moves (build r211; RC-0.4).** The method-sections hash moves for Criteria item 4; the strand resolution header (`STRAND_RES_HEADER`, `RC1_RES_HEADER`) gains `gwas continental group` and `gnomAD continental group`; the S1 data-side grammar accepts `manifest:Upper` and rejects `manifest:a b` in its place; the RC-2.4 conflicting fixture moves from male, hemizygous to unknown, het and the fixture count from twelve to fifteen. The thresholds and their exact decimal edges, the raw.sex.txt outputs and the nine-entry digests are unchanged.
- **Limits (build r211).** The curation document holds no GRCh37 position, so the checker binds the gnomAD record to the marker by chromosome, pair, uniqueness and the T5 pack index of the rsID; review checks the position. A male-like file with a stray heterozygous X call now reads `unknown`, the conservative direction of RC-2.3.
- **Register (build r211).** No accepted-limits row is added.
- **Exact-tail pin (build r211).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, as for B-4.

## v0.5.0 run: S2 code review 2 fixes B (BUILD #6 areas)

- **S2 code review 2 fixes B (build r212, 2026-12-03).** Fixed the six BUILD #6 findings of the code-review pair r209 and r210 (owner decision 2026-12-02, ruling R-1): S2-R210-F4 (RC-6.2, RC-6.4, DP-13: the release entry point registers `R1B.real_t6_evidence_valid`, which runs `check_t6_table` on the real T6 rows with every typed id bound to the T5 pack index of its own marker; the trait gate hands the T6 rows to `check_trait_table`, so a trait qualifies through an independently valid T4 or T6; a live prompt or pgx entry without its own T6 evidence fails), S2-R210-F5 = S2-R209-F2 (RC-6.2, RC-6.3, DP-9, PGX-3, Q-9: a test or deeper prompt counts a guideline row only, a pgx drug counts a CPIC level A or B row of the entry's own gene only, a proxy or other non-counting design never counts, a blank population and any p-value form on the NFKC text fail the cells), S2-R210-F6 = S2-R209-F3 (RC-6.2, V3: `stage2/annotate.py` copies the panel `route` into `evidence.route` only when present, so an entry without a route is byte-identical, and a non_gwas trait is attributed to published clinical and functional studies and cites `evidence.route`), S2-R210-F7 (RC-6.2, Q-11: `tools/build_panel.py` derives the tier of a non_gwas entry from its group count and refuses a contradicting association), S2-R210-F8 (RC-5.9 iii: an edge-truncated window with no stop base is `no-reference-window` before `normalization-mismatch`, in `tools/evidence.py` and in the S1 reference helper) and S2-R210-F9 (RC-5.7, RC-5.9: the window GTTTC with GT to G and AT to A is `normalization-mismatch`, and the gate fails when the reference comparison is removed). Each finding has its own tests-only red commit (F6 first has a characterization commit, F9 a test that fails on the mutant) and its own green commit.
- **Pin moves (build r212).** The `V050S2C3A` last-section assertion becomes the second-to-last section, because this record follows it, and the exact-tail assertion is extended by this record; the 1B-B evidence-row message keeps the old words (`has no T4 row`) and adds `and no T6 row`; the S1 reference `rc5_canon` reads the stop base before it reports a reference mismatch. The contract text (docs/rule-changes.md), `data/`, the nine findings and their report bytes, the panel and package versions and the thresholds are unchanged.
- **Limits (build r212).** The CPIC pair of a pgx entry is bound to the entry's gene; the binding to each drug the claim names waits for the drug registry and the T7 rows of BUILD #7, since an entry names no drug yet. The contract table of RC-6.2 still words the prompt and pgx rows as `a guideline, or CPIC level A or B`; the checkers enforce the stricter reading of DP-9 and PGX-3 (a guideline for a prompt, CPIC level A or B for a pgx drug), and the contract text stays as it is.
- **Register (build r212).** No accepted-limits row is added.
- **Exact-tail pin (build r212).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, as for B-4.

## v0.5.0 run: S2 BUILD #7 (haplotype caller, pgx assembly)

- **S2 BUILD #7 (build r214, 2026-12-04).** Landed: the haplotype caller `stage2/haplotype.py` (pure and offline: from a gene's T7 allele-definition rows, its T8 diplotype-to-phenotype rows and the per-marker calls it derives the PGX-6 gene state and the PGX-5 `pgx` object; an unmeasured, no-call, uninterpretable or unresolved palindromic marker is never read as the reference; the reference haplotype is never named and a T7 row may not name `*1`; the confirmed set is the minimum copy count over the consistent diplotypes; a phenotype term only under PGX-10; a single-marker gene is reported marker by marker and an X marker is counted only) and the `pgx_gene` assembly in `stage2/annotate.py` (one finding per gene in the place of its first marker, the drug prompt with its pairs ordered and capped, `rare_ppv` for a detected rare allele without a ClinVar record, the PGX-21 caveats on every gene result, the refusal of inconsistent tables with exit 2 and no output, and `schema_version` 1.3.0 only for a document with a new type). Each rule has its own tests-only red commit and its own green commit, after one characterization commit. The caller's red commit failed only with a missing-module error, because stage2/haplotype.py did not exist yet; the caller mutants then showed the behavior assertions failing (a marker absent from the calls read as the reference, unphased het/het resolved, a term on a partial result), and the assembly tests failed on the behavior of the annotator before the assembly. No entry is curated, and the nine findings, their report bytes and the annotator output of every existing fixture are unchanged.
- **Structural choices (build r214).** The defining markers are panel entries of result type `pgx_gene`; an optional panel map `pgx_genes` holds each gene's T7 and T8 rows, its topic id, its CPIC pairs and a `copy_number` flag; the class comes from the gene registry of `tools/prompts.py`, which gains the closed PGX-10 vocabulary `PHENOTYPE_TERMS`. A T8 row names only the non-reference alleles of a diplotype. The allele-definition source id is `cpic-alleles:<gene>`, a typed id that DP-12 does not name yet. The T7 reconciliation cell holds `orientation:same` or `orientation:reverse`, the row's `dbsnp:` record and the row's source id; the license column is `yes` or `no`, and a `no` row refuses the gene. A marker is shown under the allele with the fewest defining markers that contains it. `tools/caveats.py` registers `prompt_scope`, `pgx_limits`, `pgx_population` and `g6pd_scope` with the contract texts. `stage3/run.py` cites `pgx.alleles_detected` instead of the absent call zygosity in the provisional sentence of an assembled gene result; the wording stays until S4.
- **Pin moves (build r214).** The section-order assertions of `V050S2C3A` and `V050S2C3B` move one place, because this record follows them: the fixes A record becomes the third-to-last section and the fixes B record the second-to-last; the exact-tail assertion is extended by this record. No other existing assertion moves: the characterization pins of the nine-entry document and report and of the annotator output of every fixture are unchanged.
- **Register (build r214).** No accepted-limits row is added: no pinned clause of the caller or the assembly demands one.
- **r186-scope clauses (build r214).** Closed: DP-4, PGX-4, PGX-7, PGX-15, PGX-16, PGX-17 and PGX-22, as checks in code on invented rows; the real T7 and T8 tables are the S3 capture. Remaining: DP-12, DP-14, DP-28 and DP-32, because the pack binding of prompt rows and the label scan are checks on T1 rows of the discussion prompts, the new reason codes belong to the reason-code list of docs/panel-curation.md, and the allele of a deeper prompt needs the discussion-prompt assembly.
- **S2 gates closed (build r214).** S2R7.caller_state_truth_table, S2R7.caller_never_defaults_to_reference, S2R7.caller_pgx11_worked_example, S2R7.caller_phenotype_term_only_under_pgx10, S2R7.caller_single_marker_genes, S2R7.caller_unresolved_palindromic_marker, S2R7.caller_deterministic_order, S2R7.t7_t8_grammar and S2R7.pgx16_drug_order_and_cap (the caller); S2R7.assembly_gene_states_and_identity, S2R7.assembly_matches_the_caller, S2R7.assembly_schema_version, S2R7.assembly_schema_accepts_every_state, S2R7.assembly_rare_ppv_and_pgx_caveats, S2R7.assembly_refuses_bad_tables and S2R7.assembly_renders_and_validates (the assembly); S2R7.char_annotator_outputs_unchanged (characterization).
- **Exact-tail pin (build r214).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, as for B-4.

## v0.5.0 run: S2 code review 3 fixes (BUILD #7 areas)

- **S2 code review 3 fixes (fix r218, 2026-12-04).** Fixed the BUILD #7 findings of the code-review pair r215 and r216 under the owner rulings R-4 (fix F1 to F9) and B-1 and B-2 (2026-12-04), resuming the fix r217, which stopped at its first step: S2-R216-F1, S2-R216-F6 = S2-R215-F1, S2-R216-F2, S2-R216-F3, S2-R216-F4, S2-R216-F7, S2-R216-F8 with S2-R215-F2, S2-R216-F5 and S2-R216-F9. Each finding has its own tests-only red commit and its own fix commit, and B-1 and B-2 share one pair. S2-R216-F10 = S2-R215-F3 is rejected as a limit (ruling R-3): no file header changes.
- **F1 and F6 (PGX-12, PGX-23, DP-25, Q-4).** A gene result never states a reference genotype: a covered_reference gene gets the PGF-03 frame and the validator rejects the word reference in a claim that cites a gene result. No pgx_gene or discussion_prompt finding enters a model request: the skeleton request leaves out the sections `s_pgx` and `s_discussion_prompts`, whose text stays code-owned, full mode refuses a document with a new-type finding before any request or payload print, and `tools/prompt.py` `build_messages` refuses one as well, which covers `tools/harness.py` (B-1).
- **F2 to F5, F7 and F8 (PGX-4, PGX-5, PGX-10, PGX-15 to PGX-18, PGX-21, PGX-22, DP-5, DP-12, DP-18, Q-9).** A T7 or T8 row of another gene or of none, and a second T7 row for one marker and allele, are errors; the topic, drugs and CPIC pairs of a gene prompt are registry members with the exact registry level A or B, and a repeated pair row is an error; a copy-number-flagged gene is refused before assembly; a new-type section carries every registered caveat its findings carry and the validator rejects one that omits it; the schema holds `phenotype_term` to the closed vocabulary or null, `function_source_id` to a typed id of the guideline kind (`guideline:<id>`, replacing the token `cpic-alleles:<gene>`) and a detected rare gene result to the rare_ppv caveat and note; the annotator copies a discussion prompt's prompt object; T7 identifiers are compared in one exact form, never stripped.
- **B-2 (owner, 2026-12-04).** The full-mode payload lists the caveat ids of the registry without `NEW_TYPE_CAVEAT_IDS` of tools/caveats.py, so the payload of an existing 1.2.0 document is byte-identical to base 5a50d12 again; the pin compares it with digests computed from a clone of that commit.
- **Choices (owner, 2026-12-04).** F1 takes the strict reading (no gene result can prove a homozygous reference call at every marker); the allele-definition id is not checked against the guideline registry until S3; a discussion_prompt entry without a prompt object is not refused, because the RC-2 fixtures build such entries, and its document stays schema-invalid with the CLI warning; a pair row of another gene or outside levels A and B is an error.
- **Pin moves (fix r218).** `S2_SCHEMA_ADDITIONS_SHA256` (the F8 schema additions); the invented positive fixture of `new_type_doc`, whose `function_source_id` was a pair id; the S2R7 test helpers (the typed source id, the registry patch of the invented topic, drugs and pairs, and the retired assembly scenario `copy_number`); `LOOP_SPEC_S2R7_LINES[0]` gains the F9 sentence; the section-order assertions of `V050S2C3A`, `V050S2C3B` and `V050S2R7` move one place, because this record follows them; the exact-tail assertion is extended by this record. The S3F strip list needs no change, because every schema edit is inside the parts it already removes.
- **Register (fix r218).** No accepted-limits row is added.
- **Exact-tail pin (fix r218).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, as for B-4.

## v0.5.0 run: S3 BUILD #8 amendments (decisions log)

- **Evidence packs (build r224, 2026-12-07).** The three frozen packs this build reads, for the vendor record and the license citation only (hash and URL; no guideline or vendor text enters the repository): the capture pack (762 entries, manifest sha256 7831cd381d84bff9bf4b543eb10bf75d2338895f8cb57f7bec99183a4fb30133), supplement 1 (5 entries, manifest sha256 ee53afbf0c8f3a328400d1ab7a62c54e6ba319e24d3ae44a5cd994738db028a3) and supplement 2 (144 entries, manifest sha256 3e35093618e42ce8a037a9b824fb3e53dd3cb4918609eed6d29bfbd343432fa1). Each was verified before use. This build adds no curated data.
- **Owner answers of the delta survey r223 (2026-12-07, "accept all", binding).** (1) The vendor forward-strand sentence is accepted as the RC-1 (B) source, with its record and review step first. (2) DPYD becomes class `single`, marker by marker, with no phenotype term; (3) the coverage fact (two of twenty-one no-function alleles, HapB3 untested) is a fixed sentence; (2b) SLCO1B1 and ABCG2 take a closed marker label with the source-allele list; (2c) TPMT gets the frame PGF-02u for the unphased-ambiguous genotype. (4) The partner gene of a two-gene recommendation is unknown (CPIC `No Result`), recorded in PGX-3. (5) SERPINA1 PiZ may be a `deeper` prompt and the reviewers may reject it for population; PiS stays excluded. (6) LPA rs10455872 may be a prompt with its topic pinned to the blood test only; rs3798220 is excluded. (7) The six MEFV rows stay `inheritance-unresolved`. (8) TPMT `*2` (rs1800462) is reopened as a defining marker now that (1) holds. (10) Array presence stays `unknown-provisional`. The standing rule for CYP2C19, CYP2C9, ABCG2, NUDT15 and CFTR F508del: include if every contract gate passes; the curation build reports any gate it cannot pass and the marker is then excluded with the reason code.
- **Owner answers of the survey r221 as they bind this build (2026-12-07).** E-1 accepted. E-4: the CPIC license is accepted as CC0 1.0 for all curated content published by CPIC, on the sentence the owner quoted (decision OD-S3-LIC-1; record sha256 0927a9e9f686fa0e6d59c703c2584b09f49f52ebfe32e948602f2ee27bdf20af), so `license_confirmed` may be `yes` for CPIC rows citing it. E-5: DPYD is included as detection only. E-6: SLCO1B1 is included with a marker-level name. E-8: TPMT is included with rs1800460 and rs1142345. E-9: generic drug names. E-14: G6PD stays excluded. The array search found one vendor statement (forward strand, build GRCh37), recorded as the `doc:` record with the saved page sha256 d84047776a81615a4d23a0007f72a0191a91bd5592096920738bdc951a4203a7. The test-hygiene peak bound moves by owner decision TMP11 option A. E-2, E-3, E-7, E-10 to E-13 and E-15 concern capture and curation and bind the curation build.
- **Amendments (build r224; no clause is removed).** Item 1: nine reason codes and the decision value `deferred` (r224-D-B). Item 2: the typed ids `guideline:`, `cpic:`, `pharmgkb:` and `refseq:` with the grammars of the code, the T7 and T8 tables, and the RC-1.2 correction that `doc:` is an existing typed id (r224-S-6, r224-C-5). Item 3: the Document records table (T9) and the review step of a `doc:` source (r224-D-A). Item 4: DPYD class `single`, the star name inside a source name, the registered caveat `dpyd_coverage` (EQ-13) and Q-5 "the three" (r224-D-D1). Item 5: the closed marker label and the T7 columns `source_allele_name` and `source_alleles` (r224-D-D2). Item 6: the frame PGF-02u (r224-D-D3). Item 7: the partner key of PGX-3 (r224-C-7). Item 8: the test-hygiene peak bound. No curated data, panel file, version literal or safety layer changes.
- **Order change (decision 2026-12-07).** Build #8 is these amendments with their tooling and records; build #9 is the pharmacogenomics curation (tables T6 to T8 and the panel entries of the included genes); build #10 is the fast-track and carrier rows and the panel rebuild reproducibility. The amendments land before any pharmacogenomics curation.
- **Pin moves (build r224).** `METHOD_HASH_1BA` (items 1 to 3: Reason codes and Typed ids are method sections); `S2_SCHEMA_ADDITIONS_SHA256` and the allele-field assertion of `DP.schema_1_3_0_structure_and_grammars` (items 5 and 6, edits inside the `pgx` definition only, so the S3F strip list needs no change); `EQ_LINES` and `NEW_TEXTS` (item 4); the PGF frame-id pattern and frame list (item 6); the TMP11 peak bound and its pin name (item 8); the section-order assertions of `V050S2C3A`, `V050S2C3B`, `V050S2R7` and `V050S2C4`, which move one place because this record follows them, and the exact-tail assertion, which is extended by this record. The characterization pins of the nine-entry panel, report and annotator output are unchanged.
- **Register (build r224).** No accepted-limits row is added: no rule here knowingly leaves a gap.
- **Exact-tail pin (build r224).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, as for B-4.

## v0.5.0 run: S3 code review 1 fixes (BUILD #8 areas)

- **S3 code review 1 fixes (fix r228, 2026-12-08).** The fifteen findings of the paired code review of build r224 were fixed in one round: A (r228-A, the report validator compares a PGF-02u claim to the exact frame text and its medicines), B (r228-B, the partner key reads a recommendation row only for the declared partner gene at `No Result`), C (r228-C, a registered shared marker accepts only its label, and No function needs the verified function of every carrier), D (r228-D, a single-class gene result never carries a phenotype term), E (r228-E, the `doc:` record gate reads the sources of every T1 row), F (r228-F, the embedded phrase `possible intermediate metabolizer` is matched whole), G (r228-G, one PGF-02u selection rule across PGX-3, PGX-11, PGX-16 and PGX-20), H (r228-H, the T9 prose says what the vendor record supports), I (r228-I, the typed-id text names the prefixes each table accepts), J (r228-J, one exact form of a short star token and a recorded source name), K (r228-K, DP-3 and the title of PGX section C), L (r228-L, the T9 scope is a summary without quotation), M (r228-M, no literal model or role names in the denylist, and American spelling), N (r228-N, the PGF-02u confirmed-set guard is pinned) and O (r228-O, PGX-10 (e) names T8). Each group has its own tests-only red commit and its fix commit; N is tests-only, because the guard was already correct.
- **Moved assertions (fix r228).** Six existing assertions moved, each with its reason: the five partner-key calls of the derivation gate pass the declared partner (B); the dash source list under the function-term rule now expects `t7-label-function-unknown` (C); the default function term of the label fixture is Uncertain function (C); the exact pin lines of the BUILD #8 record follow the American spelling (M); the genericness helper delegates to a text-level check with no change of behavior (M); and the self-fulfilling excluded-row assertion of the `doc:` record checker is replaced (E). The method-sections hash `METHOD_HASH_1BA` is re-pinned once, because the Typed ids section is a method section (I).
- **Reviews (2026-12-07 to 2026-12-08).** The paired code review of build r224 (reports r225 and r227 on identical blinded exports; the first attempt of the second reviewer, r226, was replaced after a ticket error) found the fifteen findings. The owner set B and C to HIGH and accepted all fifteen for one fix round. The confirmation review r229 found all fifteen fixed and no new behavior defect, and one test gap: a padded PGF-02u claim was refused by the validator but no gate failed when the comparison stripped the claim. Build r230 closes it with the gate `S3B9.pgf_02u_padded_claim_is_refused`.
- **T9 owner exception (decision 2026-12-08).** The T9 record keeps the vendor help page title and its URL in docs/panel-curation.md by owner exception to the rule that tracked files stay generic: it is a public vendor documentation page and not an owner-specific value. The reviews treat it as a known accepted deviation.
- **Pin moves (build r230).** The section-order assertions of `V050S2C3A`, `V050S2C3B`, `V050S2R7` and `V050S2C4` move one place, and the S3 BUILD #8 record becomes the second-to-last section, because this record follows it; the exact-tail assertion is extended by this record.
- **Register (fix r228).** No accepted-limits row is added.
- **Exact-tail pin (build r230).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, as for B-4.

## v0.5.0 run: S3 BUILD #9 PGx curation (decisions log)

- **Evidence packs (builds r230 to r232, 2026-12-08).** Every curated cell traces to the three frozen packs, each verified before use: the capture pack (762 entries, manifest sha256 7831cd381d84bff9bf4b543eb10bf75d2338895f8cb57f7bec99183a4fb30133), supplement 1 (5 entries, manifest sha256 ee53afbf0c8f3a328400d1ab7a62c54e6ba319e24d3ae44a5cd994738db028a3) and supplement 2 (144 entries, manifest sha256 3e35093618e42ce8a037a9b824fb3e53dd3cb4918609eed6d29bfbd343432fa1). No guideline or vendor text enters the repository; the staged file records the three digests, the capture times and the build command.
- **Owner rulings on build r230 (2026-12-08, binding).** D1: the PGx entries are staged in `data/targets.release-pgx.json`, which the shipped build does not read (DP-33); the shipped targets, panel and evidence file and panel_version 0.4.0 are unchanged. D2: the pairs keyed with CYP2D6 or HLA-B are out of T6 and the registries; sertraline stays. D3: with the partner gene at `No Result`, a medicine is named when every recommendation text of the allele's key differs from the normal text (PGX-3, amendment r231-D3). D4: the SLCO1B1 label row carries `No function or Uncertain function`, with the functions of `*5`, `*15`, `*47` and `*40`. D5: the accepted-limits rows AL-060 to AL-064. D6: `owner-declined` for the CYP2D6 and HLA-B rows.
- **Owner ruling R1 on build r231 (2026-12-08, binding).** A gene-level PGx T1 row (the rsID cell is the gene symbol, category `pgx`, decision `excluded` or `deferred`) may carry `-` in the chromosome cell when the pack holds no gene record, and in the build and effect-allele cells (amendment r232-R1); every marker row keeps all three. The named changes are in `check_chromosomes`, `check_build` and `check_effect_alleles`, with the gates `S3B9R1.*`.
- **Staged-file design.** `data/targets.release-pgx.json` holds the pgx_gene entries in targets format, the `pgx` tables block (topic id, copy_number flag, pairs, T7, T8, allele_functions), the build inputs of each marker (GRCh37 placement, gnomAD frequency) and the provenance. The tables stay the `pgx` block of the curated evidence file that the release build reads, so the build has no new flag. `merge_staged_pgx` in tools/build_panel.py is the one S4 merge: it appends the entries, sets the block, runs `check_pgx_tables` and changes none of its inputs. The gates `S3B9C.*` check the staged file on every run against the build and the records, `S3B9D1.combined_build_keeps_the_nine_findings` builds the nine shipped entries and the staged ones offline, pins the canonical digest and keeps the nine findings byte-identical, and `S3B9E.staged_end_to_end_through_the_validator` runs an invented raw file through the combined panel, the template report and the validator.
- **Gene dispositions.** Included and staged (13 defining markers, 15 T7 rows, 28 T8 rows, 33 CPIC pairs at level A or B with a guideline id, 28 drugs, 7 topics): CYP2C19 (`*2`, `*3`, `*17`), CYP2C9 (`*2`, `*3`), TPMT (`*2` at rs1800462, resolved on the alleles route with `doc:vendor-raw-data-strand`; `*3A`, `*3B`, `*3C`), DPYD (`*2A`, `*13`; single, detection only), SLCO1B1 and ABCG2 (marker labels) and NUDT15 (`*3`). Excluded or deferred, with no entry: VKORC1 `drug-not-named`, CYP3A5 `owner-declined` (r221 E-7), G6PD `definition-needs-multiple-markers` (r221 E-14), UGT1A1 `proxy-marker`, CYP2B6 `deferred` (chromosome 19 from its gene record), CYP2D6 and HLA-B `owner-declined` (chromosome `-`, R1).
- **D3 on the real packs.** Clopidogrel is named for CYP2C19 `*2` and `*3`, because every text of the Intermediate Metabolizer key differs from the normal text, and not for `*17`; voriconazole is named for `*17` and not for `*2` or `*3`.
- **Pin moves (builds r231 and r232).** `S3B8.partner_key_derivation_reads_the_partner_as_unknown` and `S3B8.partner_key_requires_the_exact_two_genes` (D3); `R1B.targets_bijection_with_included_rows`, `R1B.pool_rows_complete` and `S3B8.t7_t8_sections_have_the_pgx22_columns`; `S2R7F.f3_prompt_ids_are_registry_members`, `RC.rc4_five_row_changes_on_the_shipped_t4`, `RC.rc1_no_change_on_shipped_rows`, `RC.s2_table_pins_per_rule`, `RC.s2_t1_palindromic_rows_pinned`, `RC.s2_t1_x_rows_pinned`, `RC.s2_checkers_accept_strand_resolved` and `RC.s2_rc6_replication_section`; `S3B.curation_release_paragraph_matches_tables`; the register pins `R4B.accepted_limits_rows_append_only`, `R4B.accepted_limits_rows_028_to_030_present`, `R6.accepted_limits_al031_al032_verbatim`, `RC.contract_text_is_final_and_generic` and `RC.s2_last_row_pin_moves`; the section-order assertions of `V050S2C3A`, `V050S2C3B`, `V050S2R7`, `V050S2C4` and `V050S3B8` move one place, and the S3 code review 1 fixes record becomes the second-to-last section, because this record follows it. The characterization pins of the nine-entry panel, report and annotator output are unchanged.
- **S4 merge item.** After the PGX-20 frames and the DP-33 filter land, S4 merges the staged entries into the shipped targets with `merge_staged_pgx`, rebuilds the panel, names the characterization pin moves (the nine non-PGx findings stay byte-identical) and updates the five count documents.
- **Register (build r232).** AL-060 to AL-064 are appended (owner ruling D5): DPYD coverage, superset alleles, TPMT unphased, other letters at a multi-allelic marker, and the unknown partner gene.
- **Exact-tail pin (build r232).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, as for B-4.

## v0.5.0 run: S3 BUILD #10 fast-track and carrier curation (decisions log)

- **Evidence packs (build r233, 2026-12-08).** Every curated cell traces to the three frozen packs, each verified with `shasum -a 256 -c MANIFEST.sha256` before use, the digest and the file count compared with the manifest: the capture pack (762 entries, manifest sha256 7831cd381d84bff9bf4b543eb10bf75d2338895f8cb57f7bec99183a4fb30133), supplement 1 (5 entries, ee53afbf0c8f3a328400d1ab7a62c54e6ba319e24d3ae44a5cd994738db028a3) and supplement 2 (144 entries, 3e35093618e42ce8a037a9b824fb3e53dd3cb4918609eed6d29bfbd343432fa1). No guideline or vendor text enters the repository: a guideline record is kept by identifier and hashes only (the class excerpt and the record file), and an inheritance statement is cited by the pack file of the owner-saved page and its sha256.
- **Owner decisions that bind this build.** r223 answers: 1 (the vendor sentence is accepted as the RC-1 (B) source; the reviewers still judge "every probe"), 5 (SERPINA1 PiZ as a `deeper` prompt on recommendation 1g, the reviewers may reject it for population; PiS stays excluded), 6 (LPA rs10455872 as a prompt whose topic is the blood test only; rs3798220 excluded), 7 (MEFV stays `inheritance-unresolved`), 10 (array presence stays `unknown-provisional`) and the standing rule that CFTR F508del is included only if every contract gate passes; r221 E-3 (HFE H63D stays excluded unless the evidence changes); r230 D1 (a new-type entry is staged, not shipped, until the S4 frames and the DP-33 filter land).
- **Staged-file design.** `data/targets.release-fast-track.json` holds the two staged discussion_prompt entries (each with its `prompt` object: kind, topic id, basis `guideline`, guideline source ids), an empty `evidence` list (no carrier_status entry passed every gate), the build inputs of each marker (GRCh37 placement and gnomAD frequency) and the provenance. `merge_staged_fast_track` in tools/build_panel.py is the one S4 merge, run after `merge_staged_pgx`: it appends the staged entries and any curated carrier evidence, refuses a shipped or repeated rsID, an unknown key, a wrong type or category, a prompt that fails `check_prompt_entry` (registered gene, topic of the same kind, basis, registered guideline ids) and a carrier without its evidence, and changes none of its inputs. The registries of tools/prompts.py gain the two guideline records (body, title, year, identifier, class excerpt hash and record hash, no text), two topics (`lpa-blood-test` of kind test, `serpina1-independent-test` of kind deeper) and the two discussion_prompt genes. The gates `S3B10A.*` check the file on every run: through the merge, the DP gates and the build; the combined build of the nine shipped, the staged PGx and the staged fast-track entries has the pinned canonical digest 1ce130286211a808b794b38562810573da157d74bfdbb8a8590f39f25819a4e1 and keeps the nine findings byte-identical; the shipped targets, evidence file and panel are byte-identical. `S3B10E` runs invented raw files through the combined panel, the template and the validator, and `S3B10W` scans every prompt sentence of the closed frames (eighteen) with the DP-21 patterns and a forbidden-word list.
- **Dispositions.** Included and staged: rs10455872 (LPA, kind test, guideline record lpa-acc-aha-2026, the one-time blood test, never a genetic test) and rs28929474 (SERPINA1 PiZ, kind deeper, recommendation 1g of serpina1-alpha1-foundation-2016; the population is symptomatic individuals and the reader's symptoms are unknown, so the report cannot say whether it applies, and the reviewers may reject the row for population). Excluded: rs3798220 `single-study`; rs17580 (PiS) `guideline-not-population`; rs1799945 (HFE H63D) `no-guideline`; rs334 (HBB) and rs113993960 (CFTR) `evidence-not-in-pack`, because the frozen packs hold the VCV-level ClinVar rows only and the per-condition record the pair rule needs is missing (the RC-5 window maps the CFTR record to the deletion D, and NBK1377 and NBK1250 state autosomal recessive); rs33930165 `inheritance-unresolved`; the six MEFV rows `inheritance-unresolved`; rs671 and rs4988235 `ancestry-informative` (spreads 0.2554 and 0.6005); rs762551 `no-independent-confirmation`; and the 25 rows of the S0 carrier batch `evidence-not-in-pack` (no inheritance source for their genes in the packs; rs4987049 is palindromic and its RC-1 (A) passes). No palindromic marker is kept, so the strand resolution table keeps its one row.
- **Changed rows (named pin moves).** Eight existing T1 rows change: rs10455872 (trait, `single-study`, to the included prompt), rs3798220 (`no-independent-confirmation` to `single-study`), rs28929474 (carrier, `inheritance-unresolved`, to the included prompt), rs1799945 (`palindromic` to the prompt row `no-guideline`), rs334 (`palindromic` to `evidence-not-in-pack`), rs113993960 (`allele-not-mappable` to `evidence-not-in-pack`), rs671 (`single-study` to `ancestry-informative`) and rs4988235 (`no-independent-confirmation` to `ancestry-informative`); 26 T1 rows are added (94 rows).
- **Pin moves (build r233).** `check_staged_pgx` compares the registry topics of kind drug; `R1B.targets_bijection_with_included_rows` matches the included prompt rows to the staged fast-track entries; `R1B.pool_rows_complete`; `R1B.v030_s1_rows_recorded` and `R1B.v030_s1_replication_recomputed` (RC4_S3_PENDING is deleted, as RC-4.3 says S3 does, and `V030_S1_ROWS` holds the decided claims); `RC.s2_rc4_s3_pending_map_pinned`, `RC.rc4_five_row_changes_on_the_shipped_t4`, `RC.rc1_no_change_on_shipped_rows`, `RC.interaction_matrix_rows`, `RC.s2_table_pins_per_rule`, `RC.s2_t3_outcomes_pinned` (16 T3 rows), `RC.s2_t1_palindromic_rows_pinned` and `RC.s2_rc6_replication_section`; `S3B.curation_release_paragraph_matches_tables` and its contradiction gate (two of ten v0.3.0 rows included, a fast-track growth sentence); the section-order assertions of the earlier records move one place and the S3 BUILD #9 record becomes the second-to-last section. The strand-ambiguous flag leaves rs334 and rs1799945 because the flag marks a palindromic exclusion only. The characterization pins of the nine-entry panel, report and annotator output are unchanged.
- **S4 merge item.** After the PGX-20 frames and the DP-33 filter land, S4 merges this file too: `merge_staged_fast_track` after `merge_staged_pgx`, then the rebuild; it renders the prompt sentences of the closed frames DPF-01 to DPF-10 (this build produces and scans them but the template still shows the foundation claim), names the characterization pin moves (the nine findings stay byte-identical) and updates the five count documents for the two prompt entries.
- **Register (build r233).** No accepted-limits row is added without the owner: the gaps this build believes need one are listed with proposed text in the report of the build (the population of recommendation 1g, the unpinned Lp(a) genetic-testing sentence, the VCV-level ClinVar rows, the one vendor sentence for every probe).
- **Exact-tail pin (build r233).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, as for B-4.

## v0.5.0 run: S3 FIX round 1 for BUILD #9 (decisions log)

- **Scope (fix r239).** Round 1 of at most 3 for the PGx curation of BUILD #9 (builds r230 to r232), part 1 of 2, from the paired code reviews r235 and r237: F12, F1, F2, F6, F7 and F8 of review r235 and the decision issue D1 of review r237. The fast-track findings of both reviews are part 2.
- **F12 (HIGH, owner approach).** The caller names an allele or a phenotype term only when every source diplotype compatible with the measured calls agrees on it; otherwise the result takes the unphased-ambiguous path with no term, and medicines only by the PGF-02u rule. Each staged table records `superset_alleles`: CYP2C19 `*4`, `*44` and `*45` carry the `*17` letter, and CYP2C9 `*35`, `*61` and `*92` carry the `*2` letter and `*18` and `*68` the `*3` letter; TPMT and the single-marker genes have none (NUDT15 `*2` has no location in the pack). A superset reading has no recorded term and no actionable medicine, so a detection of one of these letters names neither the shared allele nor a term. PGX-8 and PGX-10 carry the r239-1 amendment and AL-061 states the guarantee.
- **F1, F2 and F6 (MEDIUM).** F1: `PGX_ACTIONABLE` in tools/prompts.py records the derivation for each T7 allele's result key, and `merge_staged_pgx` refuses a cell that differs from it (r239-2). F2: every text of both exact keys must be a non-blank string, otherwise `actionable_derived` derives nothing (r239-3). F6: a labelled No function row needs every verified carrier in its list (r239-4).
- **F7 (LOW).** `check_chromosomes` takes the R1 dash only for a gene whose record the pack does not hold; `R1_GENE_RECORDS` pins the twelve CPIC gene records of the main pack.
- **F8 (MEDIUM).** The texts and pins of AL-061, AL-062 and AL-064 are corrected; no row is added.
- **D1 (owner ruling on review r237).** The vendor record of T9 does not establish that every probe is on the forward strand of the stated build, so TPMT rs1800462 stays unresolved until a public source states it. Following PGX-7, the marker keeps its T7 rows, is listed in the TPMT table's `unresolved_markers`, has no staged entry or build input and is never read: TPMT `*2` is not callable and every TPMT result is partial with no term, while `*3A`, `*3B` and `*3C` still come from the two other markers. The T1 row is a strand-ambiguous exclusion with the reason `palindromic`, the code `check_strand` requires (PGX-7 names the case `unresolved-strand`; that conflict goes to the owner), and the strand resolution row is removed (r239-7). No accepted-limits row is added for T9 without the owner.
- **Pin moves (fix r239).** `STAGED_COMBINED_DIGEST` and `S3B10_FT_DIGEST` (the superset map, then D1); `STAGED_PGX_COUNTS` (twelve entries); `STAGED_PGX_NOT_INCLUDED` (rs1800462) with the excluded-marker branch of `check_staged_pgx`; `STAGED_E2E_EXPECT` (TPMT partial); the S3B10 strand-rows pin and its doc case; the S3B9C resolved-marker doc case; `V050_GROWTH`; `AL_061_ROW`, `AL_062_ROW` and `AL_064_ROW`; `RC.s2_t1_palindromic_rows_pinned` and `RC.s2_checkers_accept_strand_resolved`; the section-order assertions of `V050S2C3A`, `V050S2C3B`, `V050S2R7`, `V050S2C4`, `V050S3B8`, `V050S3C1`, `V050S3B9` and `V050S3B10` move one place, because this record follows them. The characterization pins of the nine-entry panel, report and annotator output are unchanged.
- **Exact-tail pin (fix r239).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, as for B-4.

## v0.5.0 run: S3 FIX round 1 for BUILD #10 (decisions log)

- **Scope (fix r240).** Round 1 of at most 3, part 2 of 2, from the paired code reviews r235 and r237 of the fast-track curation of BUILD #10: F3, F4, F5, F9 and F11 of review r235, F1 of review r237 (the same defect as F5), the owner answer C-1 on the reason code of the unresolved TPMT row, and the two carrier candidates reopened by supplement 3 (HBB rs334 and CFTR rs113993960). Every finding was reproduced on the reviewed tip first; each has a red tests-only commit.
- **F4, F5 and F1 of r237 (MEDIUM).** `merge_staged_fast_track` and `merge_staged_pgx` check every field before they index, hash or publish: the rsID has the exact grammar of the repository (`rs` and ASCII digits, a string), the assayability is `snp` or `indel`, the effect allele is a base for a `snp` and `I` or `D` for an `indel`, the strand is `forward` or `resolved`, and the nested values (prompt object, kind, topic, source ids, evidence fields, tables, rows) have their types. Each refusal is a `ValueError` that names the field and does not print the rejected value. A registered guideline resolves to its own topic (`GUIDELINE_TOPICS`), a PGx table cites the drug topic of its own gene (`DRUG_TOPIC_GENES`), a T7 row lists its medicines once, a PGx entry has exactly its eight keys, and a staged evidence entry has a ClinVar record id and non-blank classification fields (r240-2, r240-3).
- **F3 (MEDIUM, owner ruling, DP-12).** The T1 sources cell of the two staged prompt rows cites their guideline ids; the r228-I text of the Typed ids section carries an `(amended: r240-1)` sentence and no clause is removed; the typed-id grammar of the R1B checker knows `guideline:` (so a malformed id is refused); `check_staged_fast_track` compares the T1 guideline ids, result type and strand with the staged entry and refuses a missing, extra, unregistered or misplaced guideline id.
- **F9 and F11 (LOW).** The ALDH2 rationale names the main capture pack for the gnomAD file (the spread 0.2554 is unchanged) and a gate refuses a gnomAD capture file attributed to a supplement; the six MEFV rationales record that NBK1227 is captured in supplement 2 and addresses both inheritance patterns, and the owner decision that leaves the precedence open; the exclusion `inheritance-unresolved` stays (r240-5). The tests are offline, so the existence of each cited pack file was checked against the frozen packs when the records were written.
- **Owner answers C-1 and C-2 (fix r240).** C-1: `check_strand` accepts the reason `unresolved-strand` only for a pgx row of an included gene whose staged table lists the marker in `unresolved_markers`; every other strand-ambiguous exclusion still needs `palindromic`; the rest of the gate is unchanged. The TPMT rs1800462 row moved to `unresolved-strand`; PGX-7 and the row rationale carry `(amended: r240-6)`; AL-062 names no reason code, so it did not change. C-2: the release sentence of the panel-curation document is inside the PGx-row scope (confirmed).
- **HBB rs334 (item 7).** Supplement 3 holds VCV 15333 with RCV000016574 (the owner-stated label Hb SS disease, ruling S-1): the missing-record gap is closed and the T2 row (eligible, two stars) stands. RC-1 (A) passes but RC-1 (B) is not met (owner ruling D1: the vendor record does not establish every probe), so the strand stays unresolved and the row is excluded under the closed code `palindromic`, flagged strand-ambiguous, with no strand resolution row (r240-7). The strand gate and the code agree.
- **CFTR rs113993960 (item 7) is held for an owner decision.** Every curation gate passes for the deletion with supplement 3 (RC-5 identity, RCV000007523 Pathogenic with four stars, autosomal recessive, no strand issue), and the staged entry, its evidence block, the T1, T2 and T5 rows and the end-to-end cases were prepared and tested in a scratch branch. It is not part of this fix because it would be the first staged row of a shipped category: the goal bound of seven included rows per category (`R1B.included_count_within_goal`), the shipped-row counts of the S2 gates (`RC.rc4_five_row_changes_on_the_shipped_t4`, `RC.s2_table_pins_per_rule`, `RC.s2_t3_outcomes_pinned`, `RC.interaction_matrix_rows`) and the shipped bijection of included rows with the targets would each need an exemption for staged rows, and no closed reason code fits an exclusion for the bound. The row, the staged file and the T2 row therefore keep their earlier values.
- **Pin moves (fix r240).** `METHOD_HASH_1BA` (the Typed ids section is inside the hashed method sections); the anchor of the S3B10B case for a T5 row without the guideline id; `STAGED_PGX_NOT_INCLUDED` (rs1800462 reason) and the rs1800462 assertion of `R239.d1_rs1800462_unresolved_records`; the anchor of the S3B9C resolved-marker case; the S3B10 row of rs334 and the changed-code case of S3B10B (rs334 leaves `S3B10_CHANGED_ROWS`); `RC1_SHIPPED_PALINDROMIC` and `S2C5_PALINDROMIC_ROWS_SHA256` (rs334); the S3B9 invented registry also registers its invented drug topic's gene; the section-order assertions of the earlier v0.5.0 records move one place, because this record follows them. The characterization pins of the nine-entry panel, report and annotator output are unchanged, and the shipped files are byte-identical.
- **Register (fix r240).** No accepted-limits row is added; the proposed rows are for the owner.
- **Exact-tail pin (fix r240).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, as for B-4.

## v0.5.0 run: S3 FIX round 1, CFTR staging (decisions log)

- **Scope (fix r241).** Round 1 of at most 3, part 3 of 3: applies the CFTR rs113993960 work that fix r240 held for the owner decision C1. Items: the narrow exemption of the gates that count or compare shipped rows (1), the staged CFTR entry with its curation rows and end-to-end coverage (2), this record (4). No accepted-limits row is added (3). Each item has a red tests-only commit.
- **Owner answer C1 (option 1).** Stage CFTR rs113993960 as a carrier entry in `data/targets.release-fast-track.json`. The gates that count or compare shipped rows ignore the T1 rows of the entries staged in that file, keyed by that file rsIDs, as the pgx and prompt categories are already exempt; the carrier included-row bound and the shipped-row pins apply again to the merged panel at S4, where the owner decides whether to raise the bound or drop an entry.
- **Exemption design (item 1).** `staged_exempt_rsids` reads the rsIDs of the staged fast-track file at every run (no second list) and removes any rsID the shipped targets also carry, so a staged entry that is also shipped is refused (`staged-rsid-in-shipped`) and its row counts as a shipped row. `shipped_t1_rows` drops the pgx and prompt categories and the exempt rows; `check_1bb_included_count_within_goal` takes the staged rsIDs; `check_row_bijections` matches the shipped rows to the shipped targets, the pgx rows to the staged PGx file, and the prompt rows and the rows of the staged rsIDs to the staged fast-track file. `RC.rc4_five_row_changes_on_the_shipped_t4`, `RC.s2_table_pins_per_rule` and `RC.s2_t3_outcomes_pinned` read the shipped rows through it. Nothing else of any gate changes: the bound stays seven per category, an included carrier row that is not staged still counts and an eighth shipped carrier is still refused, and a row with a staged-looking category that is not in the staged file is still refused.
- **CFTR rs113993960 (item 2).** Supplement 3 holds RCV000007523 (Pathogenic, practice guideline, four stars), the RC-5 window normalizes the deletion, NBK1250 states autosomal recessive and a deletion has no strand issue, so every gate passes (owner decision r223). The staged entry (carrier_status, category carrier, effect allele D, assayability indel), its derived evidence block of six keys, its build input (the GRCh37 placement and the genome frequency of the effect allele, as the build rule takes it) and the provenance of supplement 3 are in the staged file; the T1 row moves from excluded `evidence-not-in-pack` to included, T2 is eligible (7105=D/match/P/4), T3 keeps the autosomal recessive row, T5 lists the record. The shipped files, the panel and the nine findings are byte-identical, and the combined build of the shipped nine, the staged PGx entries and the staged fast-track entries keeps the nine findings byte-identical (new canonical digest 8e95727b4c6868664c2c56543c3758af2115ebc2ea9ad6c1fcbefad065a9ef78). HBB rs334 stays excluded under `palindromic` (fix r240).
- **End-to-end (item 2).** Invented raw file `fixtures/raw.fast-track.cftr.synthetic.txt` through the annotator, the template report and the validator in a temporary combined panel: a detected carrier, two copies, not detected, missing and no-call.
- **Rare-allele caveat (open owner decision).** The annotator gives an indel effect allele the rarity `unknown` (D-67-2), so a detected F508del call carries no `rare_ppv` caveat although its frequency is rare; the end-to-end pins that behavior and the T1 row says it. Attaching the caveat needs a change in `stage2/annotate.py` and in the rarity pins of `tests/test_interpretation.py`, which this fix may not touch.
- **S4 merge items (fix r241).** The carrier bound and the shipped-row pins apply again to the merged panel; the owner decides whether to raise the bound or drop an entry. The merged panel has eight included carrier rows against a bound of seven. The owner also decides the rare-allele caveat for an indel effect allele before the staged carrier is merged.
- **Pin moves (fix r241).** `GOAL_BOUND` is unchanged. The count and bijection gates and the three S2 gates above read the shipped rows through the exemption; the CFTR assertion of `RC.interaction_matrix_rows` (the row is included and staged); `S3B10_FT_COUNTS` (three entries, one evidence entry), `S3B10_FT_DIGEST`, the provenance packs and owner decisions of `S3B10A.staged_file_records_the_packs`, the prompt-only and carrier gates of `S3B10A.staged_entries_pass_the_merge_and_the_dp_gates` and `S3B10A.combined_build_keeps_the_nine_findings`, the prompt set of `S3B10E.staged_end_to_end_through_the_validator` and `S3B10W.every_prompt_sentence_passes_the_wording_lists`, the CFTR row of `S3B10_T1` and the staged-row logic of `check_staged_fast_track` (a staged carrier has an eligible T2 row and an autosomal recessive T3 row, a staged prompt has neither); the release paragraph of the panel-curation document states the S4 merge item once; the section-order assertions of the earlier v0.5.0 records move one place, because this record follows them. The characterization pins of the nine-entry panel, report and annotator output are unchanged.
- **Register (fix r241).** No accepted-limits row is added. The proposed rows that fix r240 listed are unchanged and stay for the owner: the vendor-record strand limit (HBB and TPMT), the PiZ population limit, the LPA guideline sentence not pinned, and the stale LPA T4 rows; the earlier proposed row for VCV-level rows only is moot because supplement 3 closes that gap.
- **Exact-tail pin (fix r241).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, as for B-4.

## v0.5.0 run: S3 close (decisions log)

- **Scope (close r243).** The S3 close: appends the four owner-approved accepted-limits rows AL-065 to AL-068 and this decisions record. Docs and pins only; no data, schema, stage, tool or script file and no shipped finding changes, and the version literals stay at 0.4.0. The red tests-only commit comes first.
- **Confirm review r242 (tip ed62113).** Verdict READY_WITH_CHANGES: every finding of the two S3 code reviews is confirmed fixed, and one LOW finding, N1, is new and deferred.
- **Owner answers (2026-12-08), "accept all".** N1 is deferred to S4 as a template-wording item; AL-065 (PiZ population), AL-066 (Lp(a) guideline sentence not pinned by the pack), AL-067 (stale LPA T4 rows of a closed route) and AL-068 (vendor strand record: TPMT rs1800462 unresolved, HBB rs334 excluded `palindromic`) are approved with the texts of the fix r240 report, item 8. No row is added for the rare-allele caveat (fixed at S4) and none for N1.
- **S4 merge item (a).** The carrier bound of 7 against 8 included carrier rows once CFTR rs113993960 merges: the owner decides whether to raise the bound or drop an entry.
- **S4 merge item (b).** The rarity rule must map a deletion effect allele to the record alternate in `release_rarity_class` (`stage2/annotate.py`), moving the two rarity pins in `tests/test_interpretation.py`, before CFTR merges.
- **S4 merge item (c).** Merge the three staged files into the shipped targets and rebuild the panel after the PGX-20 frames and the DP-33 filter land; the shipped-row pins and counts (README, AGENTS, getting-started, reference-data, owner-checkpoint) move then.
- **S4 merge item (d).** The template wording for single-marker and coverage states (`new_type_claim`) and the shipped carrier sentence "this report does not diagnose <condition>" (N1).
- **S4 merge item (e).** The TPMT partial-result caveat wording: the `not_covered` state says the marker was not measured although rs1800462 is unresolved.
- **S4 merge item (f).** The annotator default `superset_alleles=None`.
- **S4 merge item (g).** Production R12; version policy 0.5.0 at release verification; the owner checkpoint; the model narrator never receives `pgx_gene` findings (PGX-23).
- **Register (close r243).** AL-065 to AL-068 are appended after AL-064 with the approved texts, in the seven-column form of the register. The earlier proposal for VCV-level rows only is moot (supplement 3 closes it) and is not appended.
- **Pin moves (close r243).** The append-only and verbatim register assertions in tests/test_docs_release.py (the four exact-row constants `AL_065_ROW` to `AL_068_ROW`, the appended-rows dictionary, the order and nothing-follows-the-last-row pins now ending at AL-068) and the two register-order pins in tests/test_contracts.py (the last fourteen rows; the S3 rows are nine); the exact-tail assertion of the loop-spec pin and the section-order assertions of the earlier v0.5.0 records move one place, because this record follows them. The characterization pins of the nine-entry panel, report and annotator output are unchanged.
- **Exact-tail pin (close r243).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, as for B-4.

## v0.5.0 run: S4 BUILD #11 (decisions log)

- **Scope (build r245).** Ticket 1 of the S4 plan: the rarity of a deletion (owner answer R2, first), the closed discussion-prompt frames DPF-01 to DPF-10 in `new_type_claim`, `prompt_scope` in every new-type section and the report notice `prompt_notice`, the singular PGF-03 form and the label without a repeated gene (owner D-5), the N1 reading (D-2), D-8 and this record. Each item has a red tests-only commit first. No data, schema, panel or version change; the staged files are unchanged; the nine findings and the nine-entry report are byte-identical.
- **Owner answers D-1 to D-8 (2026-12-08), "accept all".** D-1: the carrier bound becomes 8 for the carrier group only (its own constant; the trait bound stays 7), applied at the merge. D-2: the shipped carrier sentence stays; its reading is recorded as accepted-limits row AL-069 at the S4 close. D-3: the DP-33 filter is implemented in a later ticket. D-4: a registered TPMT coverage caveat `tpmt_coverage` in a later ticket. D-5: the singular PGF-03 form and no repeated gene segment in a label (this ticket). D-6: the staged files stay byte-identical after the merge as its provenance record. D-7: two paired code reviews; the release verification is reviewed once. D-8: accepted (below).
- **R2 (item 1).** `release_rarity_class` maps the effect allele `D` to the record alternate when the record has exactly one alternate allele and it is shorter than the reference allele (a sequence-allele record such as reference TCTT and alternate T), and returns `rarity_class(gnomad_af)`. An insertion `I`, a longer alternate, several alternates and the single-letter I/D record shape (equal lengths) stay `unknown`. A detected deletion of a ClinVar pathogenic-group record with a rare frequency now carries `rare_ppv`. None of the nine shipped entries is an indel; the staged CFTR curation text and its pins move with the merge.
- **Frames (item 2).** A discussion prompt of kind `test` or `deeper` prints the DP-16 frame of its state and zygosity from the topic and guideline registries only: when detected, the core sentence (RC-2 on chromosome X), the question naming the topic, the guideline source sentence and the scope sentence; in every other state, the shipped A7 sentence followed by NS-1. A drug kind, a topic of another kind, an unregistered topic or a guideline that does not support the topic is refused. Production R12 and the PGX-20 frames are later tickets.
- **Caveat and notice (item 3).** Every new-type section carries `prompt_scope` with `array_limits`, and the validator reports a new-type section without it (R6). `prompt_notice` is registered in `tools/caveats.py` as a report notice, not a caveat id, and is the last Limitations line only when a new-type finding is present; neither reaches a model.
- **PGF-03 and labels (item 4).** PGX-20 gains the singular PGF-03 form for a gene with one defining marker (amended: r245-D5), which opens "the one defining marker was measured and showed no tested allele" and keeps the plural tail; a new-type label that falls back to the gene prints the gene once.
- **N1 (D-2).** No code change: the shipped carrier sentence stays byte-identical. The proposed accepted-limits row AL-069 is in the build report and is appended at the S4 close after the owner sees its text.
- **D-8.** After the merge every ordinary raw file (one without the staged markers) shows nine "not measured" new-type lines by design: two in the Discussion prompts section (`s_discussion_prompts`) and seven in the Pharmacogenomics section (`s_pgx`). The contract has no rule that hides a section whose findings are all missing.
- **Pin moves (build r245).** `R2E.rarity_effect_allele` and `R67.release_rarity_branch_matrix` gain the sequence-allele rows and keep the I/D-letter rows; `R241.cftr_end_to_end_states` expects the rarity `rare` and `rare_ppv` on a detected call. In tests/test_contracts.py the invented prompts of `new_type_doc`, `DP.every_known_result_type_has_a_section`, `RC.s2_hemizygous_frame` and `RC.s2_x_sex_fixtures` cite a registered topic and guideline, and the expected claims of `DP.dp7_new_sections_render_only_with_a_finding`, `DP.r203_f10_characterization_existing_claims` (with `R203_DETECTED_TEXT`: DPF-04 names the effect allele, and the drug rows lose the repeated gene segment) and the two RC-2 tests are the closed frames. The exact-tail assertion of the loop-spec pin and the section-order assertions of the earlier v0.5.0 records move one place, because this record follows them. The characterization pins of the nine-entry panel, report and annotator output are unchanged.
- **Exact-tail pin (build r245).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, as for B-4.

## v0.5.0 run: S4 BUILD #12 (decisions log)

- **Scope (build r246).** Ticket 2 of the S4 plan: the PGX gene frames PGF-01 to PGF-06 with the allele statements AS-1 to AS-3 and the drug sentence in `new_type_claim`, the pinned gene caveats (PGX-21, PGX-23), the registered caveat `tpmt_coverage` (owner D-4) and this record. Each item has a red tests-only commit first; the caveat pins of item 2 confirm existing behavior and passed at once. No data, schema, panel or version change; the staged files are unchanged; the nine findings and the nine-entry report are byte-identical.
- **D-4 (item 3).** Owner answer D-4 (2026-12-08, "accept all"), option 2: `tpmt_coverage` is registered in `tools/caveats.py` (the one place the text is written; the PGX-21 table pins the same text), listed in `NEW_TYPE_CAVEAT_IDS`, attached in `stage2/annotate.py` to every TPMT gene result in every state and to no other gene, carried by the `s_pgx` section and exempt from R12 by whole-text equality as EQ-14. The text is `This result does not read the TPMT rs1800462 marker, because its orientation on this array cannot be established from public records. The TPMT *2 allele is therefore not assessed.` Without the exemption only DPF-N-18 fires (the rsID and the star name hold digits); R1 to R4 read claims, not caveats.
- **Detected frames (item 1).** A detected gene result is selected in this order: PGF-02u, PGF-02m, PGF-01 (a term printed under PGX-10), PGF-02. `<alleles>` is built from `pgx.alleles_detected` with the closed marker label for a labelled marker, never a source star name. PGF-02 states the closed reason in the order of PGX-10 (a single-marker gene, an incomplete result, an unphased result). AS-1 needs a counted call for every detected marker (on chromosome X, an inferred female), AS-2 the hemizygous call of an inferred male on chromosome X, AS-3 every other call. `<drugs>` are the registry medicines whose `PGX_ACTIONABLE` row marks them actionable for a confirmed allele and whose CPIC pair of the gene is registered, ordered by level then name, four at most and then the registry clause; the drug sentence is omitted when there are none, and no frame other than PGF-02u names a medicine without a confirmed allele. A complete, unambiguous haplotype result with a confirmed allele and no printable term has no closed reason in PGX-20 and is refused; no staged gene can reach it.
- **Other frames (item 1).** PGF-04 (covered_nocall, covered_uninterpretable), PGF-05a and PGF-05b (not_covered by completeness) and PGF-06 (not_assayable) replace the per-marker A7 sentences printed for a gene. PGF-03, PGF-02m and PGF-02u are unchanged.
- **Validator (item 4).** The drug sentence is shared by PGF-01, PGF-02 and PGF-02u, so the PGF-02u check in `tools/validate_report.py` reads it as PGF-02u only for a result with no confirmed allele. No other rule changed; production R12 is a later ticket.
- **Pin moves (build r246).** In tests/test_contracts.py: the drug fixture of `new_type_doc` is a single-marker gene, `R203_DETECTED_TEXT` loses its drug rows to `R203_DRUG_TEXT` and `_r203_detected_claim` drives a drug result by its marker call, the drug rows of `DP.dp7_new_sections_render_only_with_a_finding` are the frames, `S3B8.pgf_02u_requires_empty_confirmed_set` tells PGF-02u by its own sentence, `R245.label_equal_to_the_gene_is_not_repeated` checks a label that differs on the A7 sentence, and `EQ_LINES` and `NEW_TEXTS` gain EQ-14. The exact-tail assertion of the loop-spec pin and the section-order assertions of the earlier v0.5.0 records move one place, because this record follows them; the r245 record becomes the second-to-last section. The characterization pins of the nine-entry panel, report and annotator output are unchanged.
- **Exact-tail pin (build r246).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, as for B-4.

## v0.5.0 run: S4 FIX r247 (decisions log)

- **Scope (fix r247).** A fix of S4 BUILD #12 before its paired code review, for the four owner answers Q1 to Q4 of the r246 intake: the PGF-02m row (F-1), the closed reason for a confirmed allele with no phenotype term (F-2), the one-marker grammar (F-3) and the TMP11 bound (F-4). Each finding has a tests-only red commit and then the change; it is not a review-finding round.
- **Owner answers Q1 to Q4 (2026-12-08), "accept all".** Q1: render the reviewed PGX-20 table row of PGF-02m (counts and scope sentence) and move the pins of the shipped text. Q2: add the closed reason "the source table gives no phenotype term for this tested combination" to PGX-20 as an amendment, render it instead of refusing, and add no accepted-limits row. Q3: add singular forms to the frames that print "<measured> of <total> defining markers" when the total is one, as an amendment like r245-D5. Q4: the TMP11 bound may be raised from 42,000,000 to 48,000,000 bytes only if a ticket measures a peak above 42,000,000.
- **F-1 (Q1).** `new_type_claim` renders PGF-02m exactly as its table row: "<gene>: <measured> of <total> defining markers yielded usable calls. Tested marker alleles were detected, but no named allele can be established from these calls. This statement covers the tested markers only; other alleles and copy-number changes were not assessed." The counts are words of `pgx.measured_count` and `pgx.defining_total`, and both are cited. PGF-02m names no allele, copy count or medicine, and PGF-02u is byte-identical.
- **F-2 (Q2).** PGX-20 lists the closed reason `the source table gives no phenotype term for this tested combination` (amended: r247-F2). PGF-02 prints it for a complete, unambiguous haplotype result with a confirmed allele and no printable term, which replaces the refusal of r246 (a `ValueError`); a haplotype gene on chromosome X reaches the same reason, because PGX-10 prints no term for it. No staged gene can reach the state (a gate enumerates every combination of per-marker states of CYP2C19, CYP2C9 and TPMT), and an invented haplotype gene whose T8 table has no row does. No accepted-limits row is added.
- **F-3 (Q3).** PGX-20 gains singular forms for a gene with one defining marker (amended: r247-F3). PGF-01 and PGF-02 open "the one defining marker was measured."; PGF-02m opens "the one defining marker yielded a usable call." and its second sentence ends "from this call."; PGF-04 and PGF-05b open "the one defining marker was measured and showed no tested allele." when it was measured; when `<measured>` is zero PGF-04 opens "the one defining marker was not measured or returned no usable call, so no tested allele was shown." and PGF-05b opens "the one defining marker was not measured, so no tested allele was shown."; PGF-05b drops the clause about at least one other defining marker. Two or more markers keep the plural. PGF-03, PGF-05a, PGF-06 and PGF-02u are unchanged (PGF-02u keeps "one of one" in a gene that cannot reach it).
- **F-4 (Q4).** The measured TMP11 peak at the tip exceeded 42,000,000 bytes in the build environment (peaks from 41,611,226 to 42,266,365 bytes in repeated runs), so under the pre-approval of Q4 `PEAK_LIVE_BYTES` in tests/test_tmp_hygiene.py is raised to 48,000,000 and its pin `TMP11.peak_bound_moved_to_48_mb_by_ruling_q4_s4_r246_intake` names the ruling; nothing else in that file changes.
- **Pin moves (fix r247).** In tests/test_contracts.py: the pins of the shipped PGF-02m text (`R203_MARKER_ONLY` and `R246_MARKER_ONLY`) become `r247_marker_only`, the table row filled with the counts of the finding, in `DP.r203_f10_marker_only_pgx_claim_states_detection_only`, `S2R7.assembly_renders_and_validates`, `S3B8.pgf_02u_claim_validator_and_narrator_exclusion` and `R246.selection_order_and_the_term_rules`; the copy-count check of the first ignores "copy-number" in the scope sentence; the pgx stub of `RC.s2_hemizygous_frame` carries both counts; the refusal pins of a confirmed allele with no term (and of a haplotype gene on chromosome X) in `R246.selection_order_and_the_term_rules` become pins of the rendered claim; `R203_DRUG_TEXT` and the oracle `r246_text` (behind `DP.dp7_new_sections_render_only_with_a_finding`, `DP.r203_f10_characterization_existing_claims`, `R246.allele_statements_as2_as3` and `R246.staged_genes_detected_frames_and_labels`) use the singular forms for a total of one.
- **Exact-tail and section-order pins (fix r247).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, and the section-order assertions of the earlier v0.5.0 records move one place: the r246 record becomes the second-to-last section and the r245 record the third-to-last section.

## v0.5.0 run: S4 FIX r251 (decisions log)

- **Scope (fix r251).** Fix round 1 of the paired code review of S4 BUILD #11 and BUILD #12 (reviews r248 and r250), part 1 of 2: the findings F2, F3 and F5 and the test-only pins G1 and G4a. Part 2 (fix r252) owns F1, F4 and the level and phenotype pins. Each item has a tests-only red commit; F2 and F3 then have the change, while F5, G4a and G1 are tests only (production was already correct, and the red evidence is a mutant that survived the suites at the base and is killed by the new gate).
- **Owner answers (2026-12-09), "accept all".** Every recommended disposition binds: F1 to F5 are fixed, F2 by option A (render the Limitations block, notice last, for any report that holds a new-type finding, template-made or not). The coverage gap of one review is accepted as not checked, and the confirming review runs its own mutants. No accepted-limits row is added.
- **F2 (DP-23, option A).** `tools/render_report.py` renders the Limitations block, with `prompt_notice` last and once, for every report that holds a `discussion_prompt` or `pgx_gene` finding, however it was written; before, a model-made report (an accepted skeleton narration) had neither the block nor the notice. The Evidence and sources block stays template-only. A report without a new-type finding is byte-identical: the template-made and model-made renders of every committed synthetic document are unchanged, and a model-made report with a new type differs only by the appended block. DP-23 states the rule (amended: r251-F2); no clause is removed. The model never receives the notice or a new-type caveat id.
- **F3 (R2 shapes).** `release_rarity_class` reads the singular `alternate_allele` only when the plural `alternate_alleles` field is absent; a plural field of another type (a string, a tuple, a null) gives `unknown`, with no fallback. The list must hold exactly one alternate, a non-empty string shorter than a string reference; an empty string alternate is `unknown`. The valid r245 shapes keep their results: a deletion `D` with one shorter alternate takes the gnomAD class, and an insertion, equal lengths, a longer alternate, several alternates, a missing reference and a missing frequency stay `unknown`.
- **Test-only pins (F5, G4a, G1).** `R251.padded_registered_guideline_id_refused` and `R251.padded_registered_topic_id_refused` refuse a registered guideline or topic id with leading or trailing whitespace, a newline or a lookalike character, never trimming it (the topic gate is checked on its own, with a temporarily registered guideline mapping that is restored). `R251.label_equal_to_the_gene_not_repeated_where_the_segment_is_built` restores a reachable check of owner D-5: on the A7 coverage sentence and the detected prompt core, a new-type label equal to its gene prints the gene once, and a differing label, a trait finding and a carrier finding keep the gene segment.
- **Pin moves (fix r251).** `R2E.rarity_effect_allele` and `R67.release_rarity_branch_matrix` in tests/test_interpretation.py gain the malformed-shape rows as additive rows; no existing row changes. The F2 gates are new (`R251.model_made_report_with_a_new_type_ends_with_the_notice` and `R251.accepted_skeleton_run_renders_the_final_notice`); `R245.prompt_notice_only_with_a_new_type` and the nine-entry digests are unchanged.
- **Exact-tail and section-order pins (fix r251).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, and the section-order assertions of the earlier v0.5.0 records move one place: the r247 record becomes the second-to-last section, the r246 record the third-to-last section and the r245 record the fourth-to-last section.

## v0.5.0 run: S4 FIX r252 (decisions log)

- **Scope (fix r252).** Fix round 1 of the paired code review of S4 BUILD #11 and BUILD #12 (reviews r248 and r250), part 2 of 2: the findings F1 and F4 and the test-only pins G2 and G3. F1 and F4 each have a tests-only red commit and then the change; G2 and G3 are tests only (production was already correct, and the red evidence is a mutant that survived every suite at the base and is killed by the new gate).
- **Owner answers (2026-12-09), "accept all".** F1 is fixed: the medicine sentence of a gene claim is compared with `confirmed_drugs`, and none is allowed when none is actionable. F4 is fixed with the exact new closed reason `this report does not interpret phenotype terms for chromosome X`, an amendment of PGX-20. No accepted-limits row is added.
- **F1 (validator rule; DP-17, PGX-3, PGX-16, PGX-20).** In the `s_pgx` section a claim carries the sentence "Mention this result to your doctor or pharmacist before starting <drugs>." only when it cites exactly one gene result that is detected with a confirmed allele and `confirmed_drugs` of that gene and those alleles is not empty, and then `<drugs>` is exactly `drugs_phrase` of that list. A different, extra, missing or reordered medicine, a padded, repeated, case-changed, Unicode or newline form of the sentence, the sentence for a result with no actionable medicine, and the sentence in a claim that cites two gene results or none are refused with R2, and so is any registered medicine name outside the sentence. The sentence is found in any case, spacing or Unicode form, so an altered sentence is never read as no sentence. A claim of a result with no confirmed allele still refuses every medicine sentence except the exact PGF-02u claim, which is judged by equality as before; every earlier refusal is kept. Each cited finding is checked once. The sentence constant moves to `tools/prompts.py` and the narrator imports it; the medicine derivation is unchanged, no clause of a contract changes, and no production R12 or DP-33 filter is added (BUILD #13).
- **F4 (PGX-20, amended: r252-F4).** The closed `<reason>` list gains `this report does not interpret phenotype terms for chromosome X`. `_pgx_reason` returns it for a complete, unambiguous haplotype result on chromosome X, after the reasons for the gene class, completeness and phasing and before the no-term reason, which was false there because PGX-10 prints no term on chromosome X whatever the source table holds. The claim stays R12-clean. No staged gene can reach the state (none is a chromosome X haplotype gene); invented genes pin both reasons, one on chromosome X with a T8 term and one on an autosome with no T8 row.
- **Test-only pins (G2, G3).** `R252.g2_only_a_level_a_or_b_pair_names_a_medicine` registers an invented gene whose pair for one medicine is level C (and others with no pair, another level or another gene) and requires that `confirmed_drugs`, the claim and the validator never name it. `R252.g3_an_uncounted_detected_marker_prints_no_term` gives a complete haplotype result with a term one detected marker whose call is not counted, in each position and for each other zygosity, and requires PGF-02 with AS-3 and no term.
- **Pin moves (fix r252).** `R246.selection_order_and_the_term_rules` in tests/test_contracts.py expected the no-term reason for a chromosome X result, which is the false statement F4 removes; it now expects the chromosome X reason, and no other assertion of an earlier gate changes. The F1 and F4 gates are new; the nine-entry digests are unchanged.
- **Exact-tail and section-order pins (fix r252).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, and the section-order assertions of the earlier v0.5.0 records move one place: the r251 record becomes the second-to-last section, the r247 record the third-to-last section, the r246 record the fourth-to-last section and the r245 record the fifth-to-last section.

## v0.5.0 run: S4 BUILD #13 (decisions log)

- **Scope (build r254).** S4 BUILD #13: production R12 (DP-21) in tools/validate_report.py for the two new result types only, closed-frame equality (DP-16 step 1), the DP-22 and DP-23 section rules on every report, and the DP-33 narration payload filter on every route (owner decision S4 D-3). Each item has a tests-only red commit and then the change; the nine findings, the nine-entry report bytes, the shipped data and the staged files are unchanged.
- **Production R12 (DP-21).** `DP_FORBIDDEN_PATTERNS` and `R12_EXACT_EXEMPT` are data constants equal to the pinned blocks, and a test rebuilds the pattern block from the constant and checks its pinned hash. `r12_hits` runs step 0 (NFKC and whitespace collapse), step 2 (the exemption on the normalized text: a caveat or notice only as a whole text registered for its result type and kind, inside a claim only a whole registered phenotype-term sentence), step 3 (the grammar-valid identifiers of the cited findings removed, longest first), step 3a (`R12-NON-ASCII`) and step 4 (the scan). `check` scans every claim and caveat of `s_discussion_prompts` and `s_pgx` in every report and never a section of an existing result type (WR-1). Production gives the hits of the independent oracle of tests/test_contracts.py on an invented corpus of more than fifty sentences and on the r185 corpus, for both result types and each kind.
- **Closed-frame equality (DP-16 step 1).** The frame builders move unchanged from stage3/run.py to tools/prompts.py, which stage3/run.py imports name by name, so every rendered byte is the same and the validator calls the same `new_type_claim` without an import cycle and without a new module. A claim of a new-type section cites exactly one finding of that section's type and equals its frame; a claim elsewhere that cites a new-type finding is refused, the Summary's counting claims excepted. A free sentence, a reordered frame, an added clause, an unregistered or wrong medicine, a wrong topic, a swapped copy count and a case or spacing change are refused, which closes the recorded risk R-1. The medicine-sentence rule of fix r252 and the exact PGF-02u check stay; for a claim of `s_pgx` both are now redundant with the frame rule and are kept.
- **Section rules (DP-22, DP-23) and model-made reports.** `prompt_scope` stays required in every new-type section. `notice_violations` checks the rendered report: with a new-type finding the Limitations block ends with `prompt_notice`, once; without one the notice is absent. stage3/run.py runs it after rendering and writes nothing when it fails. R12, the frame rule and the section rules apply to model-made and unlabeled reports exactly as to template reports.
- **Payload filter (DP-25, DP-33, PGX-23).** `narration_view` in tools/prompt.py is a deep copy without the `discussion_prompt` and `pgx_gene` findings and without a contradiction that cites one; nothing else is removed, and the online route still withholds alleles and the file hash. Full narration, local and online, and the printed payload use it, and the interim refusals (the exit 2 of full mode and the refusal of `build_messages`) are gone. After full narration the template's code-owned sections are restored verbatim, a model claim or section that cites a new-type finding gives way to the template text, a repair turn names no new-type finding, and with nothing left to narrate no model client is called and the full template report is written. The skeleton route was already filtered by construction.
- **Pin moves (build r254).** In tests/test_contracts.py: `S3B8.phenotype_validator_matches_whole_registered_phrases` expects the closed-frame error for a bare phenotype sentence (its R2 point is unchanged); `R246.pgf01_term_printed_complete_haplotype` validates under the registry the claim was rendered with; `S2R7F.f6_pgx_never_reaches_a_model`, `S2R7F.b1_build_messages_refuses_new_types`, `S3B8.pgf_02u_claim_validator_and_narrator_exclusion` and `R246.no_gene_caveat_reaches_a_model_payload` assert the filtered payload instead of the refusal. The five tests named by DP-25 are in tests/test_interpretation.py, with two more: no model call when nothing is left, and a contradiction that cites a new-type finding. No contract clause is amended, and no accepted-limits row is added.
- **Exact-tail and section-order pins (build r254).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, and the section-order assertions of the earlier v0.5.0 records move one place: the r252 record becomes the second-to-last section, the r251 record the third-to-last section, the r247 record the fourth-to-last section, the r246 record the fifth-to-last section and the r245 record the sixth-to-last section.

## v0.5.0 run: S4 BUILD #14 (decisions log)

- **Scope (build r255).** S4 BUILD #14: the merge of the two staged data files into the shipped targets and evidence files and the rebuild of the shipped panel, the carrier bound, the retired staged exemption, the pins and counts that move with the merge, the `superset_alleles` build gate, the clean exit of `stage3/run.py main` for a finding the template refuses (ADJ-A), two clarifying sentences (ADJ-C and DP-16) and the count documents. Characterization first: `R255.nine_findings_and_report_claims_are_pinned` holds the golden hashes of the nine curated findings and of their nine template claims for five synthetic raw files, computed from the shipped nine entries before the merge; it passes unmodified after it.
- **Owner answers D-1 and D-6 (2026-12-08, "accept all").** D-1: the carrier group has its own bound of 8 (`CARRIER_BOUND` in tests/test_release_panel.py) and the trait bound stays 7 (`GOAL_BOUND`); a deliberate, on-the-record gate change, a bound and not a limit, so no accepted-limits row is added. D-6: `data/targets.release-pgx.json` and `data/targets.release-fast-track.json` stay byte-identical as the provenance record of the merge (`R255.the_staged_files_stay_byte_identical` pins their digests), and the tests build the nine-entry base by dropping the rsIDs of the two staged files from the shipped data. D-8 stands: after the merge every ordinary file shows nine "not measured" new-type lines by design.
- **Merge order and rebuild command.** `merge_staged_pgx`, then `merge_staged_fast_track` (tools/build_panel.py), applied to the nine-entry base, then the build command of docs/panel-curation.md with the same flags, the same `--retrieved-at` time and source labels, the cache of the nine entries and the build inputs of each staged file. A reviewer reproduces the three data files with `python3.12 -B tests/test_release_panel.py`: `R255.the_three_files_reproduce_from_the_merge_and_the_rebuild` redoes both merges and the offline rebuild from the nine-entry base and compares the three files byte for byte, and the panel has the pinned canonical digest `S3B10_FT_DIGEST`. The rebuilt shipped panel is the combined build of the staged tests: no field differs, so no provenance field differs by design; it differs from the earlier nine-entry panel by the fifteen entries, the `pgx_genes` map and the CPIC source row. No data file was edited by hand.
- **What the three data files now hold.** 24 entries in merge order: the nine curated entries, the twelve pharmacogenomics markers of seven genes, the two discussion prompts (rs10455872, rs28929474) and the carrier CFTR rs113993960. The evidence file holds the eight carrier evidence entries and the `pgx` tables block; the panel holds the `pgx_genes` map and the CPIC source. `panel_version` and every version literal stay 0.4.0 until the release-verification ticket.
- **Retired exemption.** `staged_exempt_rsids` and `_staged_fast_track_variants` are removed, and `check_1bb_included_count_within_goal`, `check_row_bijections` and `shipped_t1_rows` take no staged or exempt parameter, so the count gate, the bijection gate and the three S2 gates (`RC.rc4_five_row_changes_on_the_shipped_t4`, `RC.s2_table_pins_per_rule`, `RC.s2_t3_outcomes_pinned`) count and compare CFTR. `shipped_t1_rows` keeps the health and trait categories; the pgx and prompt rows have their own gates and are compared by the bijection against the shipped entries. `R255.a_merged_entry_is_counted_and_compared` and `R255.s2_gates_read_the_merged_rows_through_shipped_t1_rows` show that a merged entry is counted and compared. The six `R241` exemption gates are retired; `R241.cftr_is_exempt_from_the_shipped_row_gates_and_nothing_else_is` becomes `R241.cftr_is_counted_by_the_shipped_row_gates`.
- **Pin moves (build r255).** In tests/test_release_panel.py: `TARGETS_ALLOWED_KEYS` (the `prompt` object), the top-level keys of `check_evidence_file` (`pgx`), `REVIEWED_PANEL_SHA256` and `S3B10_SHIPPED_SHA256` (the merged files), `R67_PANEL_SOURCES` (the CPIC source), `V030S2.first_eight_entries_unchanged` (the seven curated evidence entries and the ninth entry), `S3B9D1.shipped_release_reads_no_pgx` (now `S3B9D1.shipped_release_holds_the_merged_pgx`), `S3B10A.shipped_files_unchanged_and_the_build_reads_no_fast_track` (two prompt entries), the CFTR T1 text pin (a detected copy carries `rare_ppv`, owner answer R2), the invented TPMT table of `_s3b9_world` (an explicit empty superset map), and the gates that read nine entries (`R2D`, `R211`, `R2E.e2e_no_real_data_markers`, `R67.panel_fields_match_n1_oracle`, `V030S3.*`, `V030S3F`, `V030S3G`, the two combined-build gates) read the nine-entry base. In tests/test_contracts.py: `S2_T1_INCLUDED` (ten), `S2_T3_HEALTH_ROWS` (eight), the included count of `RC.rc4_five_row_changes_on_the_shipped_t4` (ten), the CFTR row of `RC.interaction_matrix_rows` (included and shipped), the nine-entry characterization gates (`CHAR9`, `S2R7`, `RC.s2_raw_sex_outputs_byte_identical`) read the nine-entry base, and the wiring check of the exemption becomes `R255.s2_gates_read_the_merged_rows_through_shipped_t1_rows`. In tests/test_report_readability.py: `_release_doc` reads the nine-entry base. In tests/test_docs_release.py: `AGENTS_STATE_HEADING`, `AGENTS_STATE_PARAGRAPH`, `README_STATUS`, the AGENTS roadmap item 2, the README limitation key, the release-section phrase, `COUNT_WORD` (a compound count word), `_panel_counts` and `_expected_count_phrases` (the prompt and pharmacogenomics counts), and the README and getting-started report excerpts, which are lines of a real report. In docs/panel-curation.md: the T1 rows of the fourteen merged entries, the CFTR rarity text, the multi-allelic note on the twelve merged rows that need it, and the panel digest.
- **Superset gate (sheet 3(e)).** `check_pgx_tables` requires `superset_alleles` for a haplotype gene (an explicit `{}` is allowed); `call_gene` keeps its default for direct callers. The seven staged tables already carry the key, so no finding changes.
- **ADJ-A (clean exit).** `stage3/run.py` raises `ReportRefused` (a ValueError subclass) when the template or a frame builder refuses a finding; `main` prints one error line that names the finding id, writes nothing and returns 1, in every mode that renders a template (the template-only run, the skeleton run and its payload print, and the full run with only code-owned findings).
- **Clarifying notes (no behavior change).** ADJ-C: PGX-20 states the RC-2 sex rule that production applies to AS-1 to AS-3 on chromosome X (amended: r255-ADJC). DP-16 names where `coverage_sentence` now lives (amended: r255-DP16).
- **ADJ-B and the harness gap (accepted).** The medicines of a gene claim derive from the registries (`PGX_ACTIONABLE`, `CPIC_PAIRS`), not from the pairs of the panel; they are equal for every staged gene. The benchmark harness can request narration for a mixed document it cannot validate. Both are recorded here and are not behavior changes; no accepted-limits row is added by this record.
- **Exact-tail and section-order pins (build r255).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, and the section-order assertions move one place, because this record follows them: the r254 record becomes the second-to-last section, the r252 record the third-to-last, the r251 record the fourth-to-last, the r247 record the fifth-to-last, the r246 record the sixth-to-last and the r245 record the seventh-to-last.

## v0.5.0 run: S4 BUILD #15 (decisions log)

- **Scope (build r256).** S4 BUILD #15: the privacy fix of the `hash` violation message, the synthetic end-to-end layers of the v0.5.0 plan for every new result kind (the frame layer, the coverage rule, the mixed report, the all-excluded cases, the narration routing table and the release layer), the proof that no new-type text gives dose, switch, stop, diagnosis or supplement advice, and the TMP11 pre-approval. The nine curated findings, the merged panel and the three data files do not change.
- **Owner answers (2026-12-09, "accept all").** Privacy fix: no violation message that can reach a model repair turn carries a filesystem path. The `hash` message of tools/validate_report.py names the two hashes and not the findings path; every other validator message and the stage-3 messages that reach a repair turn carry rule codes, ids and words only. `R256.repair_turn_carries_no_filesystem_path` runs the full route, local and online, with a model reply that mis-copies the hash and scans every message of every request for the findings path, its directories and the home directory; it failed before the fix. Q1: `assemble_pgx_gene` raises a TypeError for a hand-built panel whose pgx entries lack coordinates, which the shipped panel never reaches; accepted, recorded here, no accepted-limits row. Q2: the dbSNP and gnomAD source labels of the merged panel are fixed at release verification, not in this build. Q3: TMP11 may raise its bound only when this build measures a peak above the current bound; the measured peaks stayed under it, so tests/test_tmp_hygiene.py is unchanged.
- **Layers.** Frame layer (`R256.frame_layer_claims_are_the_document_frames`, tests/test_contracts.py): an invented panel and three invented raw files (`fixtures/raw.v050.frames*.synthetic.txt`: an unknown sex, an inferred male, an inferred female) render every frame DPF-01 to DPF-10 for both prompt kinds and every PGF frame with AS-1 to AS-3, the singular forms, a labeled marker, a rare allele and the closed reasons; each claim equals an oracle built from the document frames. PGF-06 is reached at the caller seam, because the annotator refuses a copy-number table before assembly; the reason "phasing" is rendered from an edited finding, because no raw construction of the panel reaches a complete, unphased ambiguous result with a confirmed allele; PGF-05b uses an invented gene. Release layer (`R256.release_layer_*`, tests/test_release_panel.py): every committed raw fixture on the shipped merged panel and three new invented fixtures (`raw.v050.release-hom`, `raw.v050.release-named`, `raw.v050.release-missing`): schema 1.3.0, the validator and the notice rule, every new-type claim exactly its closed frame, the r255 golden nine claims, hash pins of the findings and the report, the D-8 nine not-measured lines and the Summary count lines. The mixed report, the table-driven all-excluded cases (groups dropped from the shipped panel) and the narration routing table (`R256.every_route_keeps_new_type_findings_out_of_every_request`, tests/test_interpretation.py) complete the layers.
- **Coverage table.** `R256_COVERAGE` names, for every fixture and new-type finding, its type, state, frame id and variant; the run must equal it row for row, and its frame ids must equal the frame ids parsed from docs/discussion-prompts.md and docs/pharmacogenomics.md, so a frame id that no fixture exercises, or one that the documents do not list, fails. The uncallable markers are TPMT rs1800462 (never read: `not_covered` whatever the file holds, with `tpmt_coverage`) and `not_assayable`.
- **Leak-scan design.** Structural: every new-type claim is exactly its closed frame (production R12 and closed-frame equality). Registry scan: every drug display name, topic phrase and guideline source phrase carries no digit and, wrapped in each frame, passes production R12 and the oracle. Rendered scan: every claim, caveat and notice of the new-type sections of every release-layer report passes the oracle and production R12, and a blunt word list outside the pattern machinery hits only whole exact-equality texts (`array_limits` and `prompt_scope`), so the exemption hides no leak. The existing carrier, association and trait sentences, the N1 negation included, are outside R12 by WR-1 and outside this proof.
- **Accepted, recorded here.** The benchmark harness can request narration for a mixed document it cannot validate. ADJ-B: the medicines of a gene claim derive from the registries, equal to the pairs of the panel for every staged gene. No accepted-limits row is added by this record.
- **The plan and the repository.** A detected CYP2C9 result renders PGF-02m: the superset alleles of both CYP2C9 markers leave no named allele confirmed, so the named CYP2C9 allele of the plan is not reachable; the named CYP2C19 allele with its term is. PGF-05b is reached by TPMT, whose rs1800462 is counted and never read.
- **Pin moves (build r256).** No existing assertion moves apart from the loop-spec pins below. `R256_RELEASE_PINS`, `R256_RELEASE_CLAIMS`, `R256_D8_LINES` and `R256_SUMMARY_NEW_TYPE_LINES` are new characterization pins computed at the base of this build.
- **Exact-tail and section-order pins (build r256).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, and the section-order assertions move one place, because this record follows them: the r255 record becomes the second-to-last section, the r254 record the third-to-last, the r252 record the fourth-to-last, the r251 record the fifth-to-last, the r247 record the sixth-to-last, the r246 record the seventh-to-last and the r245 record the eighth-to-last.

## v0.5.0 run: S4 FIX r259 (decisions log)

- **Scope (fix r259).** S4 FIX r259, the first part of fix round 1 for S4 part 2 (the areas of BUILD #13): the code review findings F-04 to F-09 and the test gap L-1. The nine curated findings, the merged panel, the three data files, the schema files and the versions do not change, and no contract clause is amended. F-01 to F-03 and F-10 belong to the second part of the round.
- **Owner answers (2026-12-09).** "I am willing to accept them" (the recommendation for each of F-04 to F-09) and "Accept recommendations" (L-1): each is fixed as recommended. Each finding has its own tests-only red commit before its fix; L-1 is tests only.
- **L-1 (DP-26, tests only).** `R259.l1_online_route_withholds_real_allele_values` gives a kept existing-type finding invented non-null alleles on both mixed documents: on the full online route, run and printed, neither value is in the first request or the repair turn, and with `--send-alleles` the same document carries both, so the assertion can fail. The mutant that disables the allele redaction branch survived the suite before this test and is killed by it.
- **F-04 allow-list (DP-25, DP-26).** `model_view` (tools/prompt.py) drops every raw-file header value through `header_free`. The provenance block keeps only `MODEL_PROVENANCE_FIELDS`, in document order: `input_hash` (a hash, still withheld online by `omit_input_hash`), `array_version` (the array the calls come from), `genome_build`, `input_build` and `build_basis` (the coordinates the findings refer to), `strand` (the orientation of every allele), `inferred_sex` (the copy wording on chromosome X), `manifest_row_count` (a count), `generated_at` (a timestamp), `pipeline_version` (a code constant) and `annotation_snapshots` (the curated panel sources the evidence rests on). `converter_version`, a free-text header comment, and any unlisted field are dropped. The array version is a header comment as well: it is sent only when it is a vendor version label (`V` and dotted numbers), else "unknown", and `coverage.source` keeps only the two forms the annotator writes, else `raw file manifest`. The local findings document is unchanged. `R259.f04_raw_header_values_reach_no_request_on_any_route` puts a path-like and a user-name-like value on either header line and runs every route of the routing table; 24 routes leaked before the fix.
- **F-05 (ADJ-A).** stage3/run.py builds the template report before any printed payload, so a refused finding ends the printed full payload, local and online, with exit 1, one message naming the finding once, nothing printed and nothing written, as on the skeleton print. A document without a refused finding prints as before.
- **F-06 (PGX-21).** `GENE_CAVEATS` in tools/caveats.py is the one map from each gene-specific caveat to its gene (`g6pd_scope` G6PD, `dpyd_coverage` DPYD, `tpmt_coverage` TPMT). The validator accepts such a caveat in a section only when the section cites a gene result of that gene; otherwise an R6 error names the caveat and the gene. The annotator keeps its own attachment, because stage2 is outside this fix; `R259.f06_gene_caveat_only_beside_a_cited_result_of_its_gene` reads the map from the PGX-21 text and checks that the seam and the annotator agree with it.
- **F-07 rule (DP-16, DP-24, PGX-20).** `closed_frame_problem` takes the claim citations and requires every field path that the frame builder (`new_type_claim`, through the shared `closed_frame`) cites for the finding; a claim with fewer is an R12 error naming the missing paths, in template, model-made and unlabeled reports. Extra citations keep the earlier rule: another resolving field of the same finding is accepted, and a citation of another finding stays refused.
- **F-08 rule (DP-23).** `notice_violations` reads every non-blank line after the `## Limitations` heading up to the next heading of level one or two; a deeper heading is a line of the block. The last of those lines must be the rendered notice line, and the notice occurs once in the report.
- **F-09 rule (DP-21 step 3).** A cited identifier is removed only as a whole token: neither side touches a letter, a digit or a hyphen, and the left side no asterisk, for every kind. DP-21 says "complete occurrences" without naming the boundary characters, so the independent oracle of tests/test_contracts.py is unchanged; `R254.b_production_r12_equals_the_oracle_on_the_wording_corpus` still finds production equal to it on the whole corpus. Amending DP-21 to name the boundary is left to the owner.
- **Pin moves (fix r259).** `S2R7F.b2_full_payload_of_existing_documents_as_at_base` reproduces its base hashes with the header step as the identity and pins the payload as sent in `S2R7F_R259_PAYLOADS`; `DP.full_payload_has_no_new_type_finding` compares the payload with the document without the new-type findings and without the header values. No other existing assertion moves apart from the loop-spec pins below. No accepted-limits row is added by this record.
- **Exact-tail and section-order pins (fix r259).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, and the section-order assertions move one place, because this record follows them: the r256 record becomes the second-to-last section, the r255 record the third-to-last, the r254 record the fourth-to-last, the r252 record the fifth-to-last, the r251 record the sixth-to-last, the r247 record the seventh-to-last, the r246 record the eighth-to-last and the r245 record the ninth-to-last.

## v0.5.0 run: S4 FIX r260 (decisions log)

- **Scope (fix r260).** S4 FIX r260, the second part of fix round 1 for S4 part 2 (the areas of BUILD #12 and BUILD #14): the code review findings F-03, F-02, F-01 and F-10, in that order. The nine curated findings, the nine-entry report, the merged panel, the three data files, the staged files, the schema files, the version literals and the panel version (0.4.0) are unchanged, and no safety layer changes. Each finding has its own tests-only red commit before its fix; the red gates fail for the reason stated, not for an import error.
- **Owner answers (2026-12-09).** "I am willing to accept them" (the recommendation for each of F-01, F-02, F-03 and F-10): each is fixed as recommended. For F-10 the owner asked the builder to propose the exact Summary text; it is stated below and is shown to the owner at the stage close.
- **F-03 (PGX-8).** `check_pgx_tables` (tools/build_panel.py) requires a stated `superset_alleles` to be an object whose keys and values are allele-name strings and whose values name an allele of the same table (`{}` is allowed; null, a list, a string, a number, a non-string key or value and an unknown parent are refused). The check runs for every table that states the key, a single-marker gene included, and a haplotype table without the key stays refused as before. Each message names the gene and prints no value; the star-name grammar and the single-marker rule stay with `haplotype.superset_table`. `assemble_pgx_gene` (stage2/annotate.py) refuses a haplotype table whose map is missing or not an object, so a table that never went through the build gate cannot change a finding (a null map gave one confirmed copy and a source phenotype term where the curated map gives none); the refusal reaches the user as the annotator's panel refusal. `call_gene` keeps its default for direct callers. The seven staged tables and the shipped data pass without a data change.
- **F-02 (PGX-5).** A `pgx_gene` finding must carry its `pgx` object with every field the frames read. `require_pgx` (tools/prompts.py) lists `PGX_FIELDS`: `class`, `defining_markers`, `defining_total`, `measured_count`, `alleles_detected`, `completeness`, `phasing` and `phenotype_term`; the frames read them as follows: PGF-01 and PGF-02 all eight, PGF-02m the two counts and the confirmed alleles, PGF-02u the class, the phasing, the counts, the confirmed alleles and `ambiguous_drugs`, the other frames the counts and the completeness (PGF-06 only the state). A missing, empty or non-object `pgx`, or one that lacks any of the eight, is refused in every state with a ValueError that names the finding once; the fallbacks to the legacy coverage sentence and to the legacy detected sentence are removed, so the validator, which builds its oracle by the same `new_type_claim`, reports an R12 frame error that names the finding, and a hand-edited report cannot validate it. stage3/run.py builds the template report before every route (template, skeleton, full, local, online and printed payloads), so a refused finding ends in exit 1, one message, nothing written, nothing printed and no model call. Characterization: every finding the annotator makes for the shipped panel and for the invented panels, in all six states, carries the eight fields and renders as before.
- **F-01 (DP-16, DP-17, PGX-16, PGX-20).** `drugs_phrase` joins up to four registry names by ", " with " or " before the last and no serial comma: one name is the name, two are "A or B", three are "A, B or C" and four are "A, B, C or D". With more than four the first four are joined by ", " and the fixed registry clause follows after a space: "A, B, C, D and other medicines in the same guideline". The clause is the registry phrase of PGX-16 and keeps its own "and"; the four names are not alternatives to each other there but the start of an open list, so DP-17 ("or" before the last of the names) is not applied across the clause and the sentence reads as before. DP-16 and PGX-16 are not amended. PGF-01, PGF-02, PGF-02u and the validator's frame equality share the one function and move together; the oracle of `R260.f01_*` reads the join rule and the clause from the text of the two contract documents.
- **F-10 (DP-7, PGX-4).** In a document that holds a finding of a new result type the Summary names what it counts: the total counts findings, the discussion-prompt line counts discussion prompts and the gene line counts pharmacogenomic gene results. Old and new lines of the committed example (the shipped panel on the first synthetic raw file): "nineteen curated markers were examined: eight were measured, eleven were not measured, and zero returned no call or an uninterpretable result." becomes "nineteen findings were examined: eight were measured, eleven were not measured, and zero returned no call or an uninterpretable result."; "two discussion prompt markers were examined: zero were measured, two were not measured, and zero returned no call or an uninterpretable result." becomes "two discussion prompts were examined: zero were measured, two were not measured, and zero returned no call or an uninterpretable result."; "seven pharmacogenomic result markers were examined: zero were measured, seven were not measured, and zero returned no call or an uninterpretable result." becomes "seven pharmacogenomic gene results were examined: zero were measured, seven were not measured, and zero returned no call or an uninterpretable result."; the singular forms read "one finding was examined", "one discussion prompt was examined" and "one pharmacogenomic gene result was examined". The lines of the other types ("six carrier status markers were examined") are unchanged, and a report with no new-type finding keeps every Summary line byte for byte (the nine-entry report). The numbers are words and no new wording enters a pattern list. The README excerpt carries the new total line.
- **Pin moves (fix r260).** In tests/test_contracts.py: `s2r7_gene_table` states the explicit empty superset map; `DP.every_known_result_type_has_a_section` and the marker-only stub of `RC.s2_hemizygous_frame` carry every pgx field; `RC.s2_hemizygous_frame` pins the RC-2 sentences for the discussion prompt only (a detected gene result renders its PGF frame, whose X rules R246 and R252 pin) and pins the partial stub as refused; the `zeta medicine and other medicine` literals, `R256_DRUGS_PHRASE`, the capecitabine literal and the TPMT PGF-02u literal say "or"; `DP.dp7_new_sections_render_only_with_a_finding` asserts the new Summary nouns. In tests/test_release_panel.py: the three medicine literals of `S3B9E.staged_end_to_end_through_the_validator` and `R256_RELEASE_CLAIMS`, `R256_SUMMARY_NEW_TYPE_LINES`, and `R256_RELEASE_PINS` (two report digests move with F-01, all fifteen with F-10; no document digest moves, and with the old Summary nouns put back every report hashes to the earlier pin). In README.md the report excerpt line.
- **Exact-tail and section-order pins (fix r260).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, and the section-order assertions move one place, because this record follows them: the r259 record becomes second to last, r256 third, r255 fourth, r254 fifth, r252 sixth, r251 seventh, r247 eighth, r246 ninth, r245 tenth. No accepted-limits row is added.

## v0.5.0 run: S4 FIX r262 (decisions log)

- **Scope (fix r262).** S4 FIX r262, fix round 2 of at most 3 for S4 part 2 (the area of F-02 of the r260 fix): the confirm review finding F-11, a wrong-typed field of the `pgx` object that is neither refused before rendering nor refused by the validator. The nine curated findings, the nine-entry report, the merged panel, the three data files, the staged files, the schema files, the version literals and the panel version (0.4.0) are unchanged, and no safety layer changes. The tests-only red commit comes before the fix; its refusal gates fail for the reason stated (the template renders the malformed value and the validator names no field), not for an import error.
- **Owner answer (2026-12-09).** "Fix" (the recommendation for F-11): the type and value of every PGX-5 field the frames read are checked before any frame is rendered, in the shared frame path and therefore in the validator's oracle, and a finding that fails the check is refused with its id (exit 1), in the template and on every route. The annotator never produces such a document (a hand-corrupted findings file is needed), so this is hardening in the family of F-02.
- **F-11 (PGX-5, PGX-6, PGX-8, PGX-10, PGX-20).** `pgx_field_problems` (tools/prompts.py) returns the names of the fields that fail, and `require_pgx` raises a ValueError that names the finding once and the fields, never a value. The checked fields and their sets: `class` is `haplotype` or `single`; `completeness` is `complete`, `partial` or `none`; `phasing` is `not_needed`, `resolved` or `unphased_ambiguous`; `defining_total` is an integer of at least one and `measured_count` an integer from zero to `defining_total`, and a bool is neither; `alleles_detected` is a list of non-empty strings (a string, a tuple, a null, an object or an empty element is refused); `defining_markers` is a non-empty list of objects, each with a `state` of the six states (`detected`, `covered_reference`, `covered_nocall`, `covered_uninterpretable`, `not_covered`, `not_assayable`), a `zygosity` of the six calls (`hom_ref`, `het`, `hom_alt`, `hemizygous`, `homoplasmic`, `unknown`) and a non-empty `rsid` string; `phenotype_term` is null or a term of `PHENOTYPE_TERMS`; `detected_markers` and `ambiguous_drugs`, when present, are lists of non-empty strings. The sets are the ones of PGX-5, PGX-10 and the findings schema, so no contract text is amended and no set is wider than the schema. Not checked, because no frame reads them: `gene`, `function_source_id`, the other marker fields (`effect_allele`, `allele_name`), the number of markers against `defining_total`, and the agreement of the counts, the completeness and the marker states with each other.
- **Routes and the validator (F-11).** The check is part of `require_pgx`, which `new_type_claim` calls for every `pgx_gene` finding, so the template, the closed-frame builder of the validator and every route (template, skeleton, full, local, online and the printed payloads) refuse a malformed finding before any frame is built: exit 1, one message that names the finding once, nothing written, nothing printed and no model call, the first refusal of F-05 and F-02 being unchanged. The validator also calls `require_pgx` for every `pgx_gene` finding of the findings document, cited by a claim or not, reports an R12 frame error that names the finding and the fields, and returns before the rules that read the same fields (a null `alleles_detected` made one of them raise). A hand-edited findings document or report therefore cannot validate. Characterization: every `pgx_gene` finding the annotator makes for the shipped panel, the invented frame-layer panel and the staged gene states holds values inside these sets (the gate reads the sets from the schema, not from production) and renders as before, the 511 staged gene states and the release-layer pins included, with no digest moving.
- **Pin moves (fix r262).** In tests/test_contracts.py, three existing stubs that are not annotator output and that PGX-5 forbids: `r260_full_pgx` carries its one defining marker (a covered reference call, so no claim text moves); the singular loop of `R245.pgf03_singular_for_a_one_marker_gene` sets `measured_count` equal to the edited total; the out-of-vocabulary term case of `R246.selection_order_and_the_term_rules` is a refusal by field name only, where it was rendered with the closed no-term reason. No data file, schema file or fixture changes, and no digest of tests/test_release_panel.py moves.
- **Exact-tail and section-order pins (fix r262).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, and the section-order assertions move one place, because this record follows them: the r260 record becomes second to last, r259 third, r256 fourth, r255 fifth, r254 sixth, r252 seventh, r251 eighth, r247 ninth, r246 tenth, r245 eleventh. No accepted-limits row is added.

## v0.5.0 run: S4 FIX r264 (decisions log)

- **Scope (fix r264).** S4 FIX r264, fix round 3 of at most 3 for S4 part 2 (the area of F-02 and F-11, the PGX-5 object): the confirm review finding F-12, seven schema 1.3.0 invalid shapes that the template and the validator accepted (an `alleles_detected` item outside the star-allele or marker-label grammar, which is rendered into the claim text; a `detected_markers` item that is not an rsID; an `ambiguous_drugs` item outside the token grammar; a marker `rsid` that is not an rsID; a marker without `effect_allele` or without `allele_name`; a marker with an extra property). The nine curated findings, the nine-entry report, the merged panel, the three data files, the staged files, the schema files, the version literals and the panel version (0.4.0) are unchanged, and no safety layer changes. The tests-only red commit comes before the fix; its gates fail because the template renders the shape or names no failing path, not for an import error.
- **Owner answer (2026-12-09).** "A" (option A of the second new finding of the r263 confirm review): the checks are derived from the `pgx` definition of schema/findings.schema.json, with a small in-repo checker that needs no jsonschema package, and a test that the checker agrees with jsonschema, where it is installed, on every probe of the reviewers; the next shape is then a schema fact and not a new decision. One last confirm review follows; any further finding goes to the owner (the fix-round limit). The annotator never produces such a document (a hand-corrupted findings file is needed), so this is hardening in the family of F-02 and F-11.
- **Derivation rule (F-12, PGX-5).** `pgx_schema_problems` (tools/prompts.py) applies the `pgx` definition, and the definitions it references, to the object, to the items of `defining_markers` and to every list item, and returns the paths of the failing places (`defining_markers[0].rsid`, `alleles_detected[1]`, `gene`), in schema order, each once. The schema is READ from schema/findings.schema.json at run time, on first use, not embedded as constants: a constant could drift from the file, and a test shows that the verdict follows a changed schema file. No rule is written per field; a field, a pattern, a bound or a closed set that the schema gains or loses is the checker's verdict at once.
- **Keywords supported (F-12).** `type` (object, array, string, integer, number, boolean, null; a bool is no number, and 2.0 is an integer to the schema), `enum`, `const`, `pattern` (a search, as jsonschema evaluates it, so the end-of-input construction of the identifier patterns holds), `maxLength`, `minimum`, `maximum`, `minItems`, `uniqueItems`, `items` (one schema), `required`, `properties`, `additionalProperties` (a boolean), `anyOf`, `allOf` and a local definitions reference; `description` is an annotation and constrains nothing. Any other keyword, an unknown type, a reference that is not local or names no definition, or a keyword of a shape the checker does not read, wherever it sits in the definition or in a definition it reaches, makes the checker refuse to start: `SchemaSubsetError`, a RuntimeError and deliberately no ValueError, so that no route turns it into the refusal of a finding and a schema change cannot be ignored silently. `const`, `maximum` and the unimplemented set are exercised on small schemas of the tests, because the definition uses none of them today.
- **What a refusal says (F-12).** `require_pgx` raises a ValueError that names the finding once and the failing paths (at most twelve, then a count of the rest), never a value. A missing key is named by the path of the key; an extra property is named by the path of its object (`pgx` for the object itself), never by its key, because the key is a value of the file; an object that is not an object is named `pgx`. The r260 wording for an absent frame field stays and is followed by the paths. The template (`ReportRefused`), every route (exit 1, one message, nothing written, nothing printed, no model call) and the validator (an R12 frame error that names the finding and the paths, for a gene finding that no claim cites as well) all reach it through `require_pgx`; the validator needed no change.
- **Two rules the repository keeps on top of the schema (F-12).** A count is an integer, never a float (the schema calls 2.0 an integer; the frames spell a count as a word), and `measured_count` does not exceed `defining_total` (a cross-field rule the schema cannot state). Both stay from r262 and are named in the agreement test as the only objects refused although the schema accepts them. The three keys that the schema requires and that r262 did not check, `gene`, `detected_markers` and `function_source_id`, and the five keys of a marker, are now checked; the annotator writes all of them (a characterization gate reads this from the schema), so every valid state, the 511 staged gene states and the release-layer pins included, renders and validates as before with no digest moving.
- **Agreement test (F-12).** `R264.f12_the_template_gate_and_jsonschema_agree_on_every_probe_and_every_valid_state` runs in the schema pass only (skipped with a message where jsonschema is not installed): `require_pgx` and jsonschema, with the `pgx` object validated through the definition of the schema itself, agree on every probe of r261 and r263 and of the builder (at least ninety invalid and fifty valid objects), the only differences being the three named stricter probes. The probes of the builder violate each keyword of the definition at least once (pattern, maxLength, enum, type, minimum, minItems, uniqueItems, required, additionalProperties, allOf and the item type). No production module imports jsonschema; a test reads the imports and blocks the package.
- **Pin moves (fix r264).** In tests/test_contracts.py, two existing stubs that are not annotator output and that schema 1.3.0 forbids: `r260_full_pgx` carries `gene`, `detected_markers` and `function_source_id` (no claim text moves, because no frame reads them), and the fifth medicine name of the cap case of the PGF-02u gate is renamed because the token grammar has no digit. No data file, schema file or fixture changes, and no digest of tests/test_release_panel.py moves.
- **Exact-tail and section-order pins (fix r264).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, and the section-order assertions move one place, because this record follows them: the r262 record becomes second to last, r260 third, r259 fourth, r256 fifth, r255 sixth, r254 seventh, r252 eighth, r251 ninth, r247 tenth, r246 eleventh, r245 twelfth. No accepted-limits row is added; the row text proposed in the report is not appended.

## v0.5.0 run: S4 release verification (decisions log)

- **Scope (release verification r266).** S4 release verification, the last build of S4 before the owner's checkpoint: the version policy 0.5.0, the rebuild of the shipped panel with accurate source labels, the plural verb, the TMP11 bound, the three accepted-limits rows, the v0.5.0 owner-checkpoint text and the release-candidate documents. One characterization commit (the `R266C` gates) came first; each of the other items has a tests-only red commit and then the change. The staged files, the nine curated findings and claims, the schema files and every guard are unchanged. No tag, push or publication is made here; the owner does the checkpoint, the merge, the tag and the publication.
- **Owner answers (2026-12-09).** "Approve all." for items 1 to 5 of the items before the release verification: the three Summary lines, AL-069 to AL-071 with the approved texts, the TMP11 bound of 54,000,000 bytes (the earlier pre-approval Q3 of the S4 BUILD #14 adjacent findings also applies), the status wording "release candidate until the owner tags it" with the version literals and panel_version at 0.5.0 in this ticket only, and the docs-only leftovers, the source labels and the plural verb.
- **Version policy (item 2).** The package version, `__version__`, `PIPELINE_VERSION` and the `panel_version` of data/targets.release.json, data/targets.release-evidence.json and data/targets.release-panel.json are 0.5.0, and `python -m snp_insights --version` prints `snp-insights 0.5.0`. data/targets.carrier.json, data/targets.traits.json, data/targets.sample.json and data/panel.sample.json are not part of the release panel: they keep `panel_version` 0.1.0 and the characterization gate pins their bytes. The version strings of the mutation list of scripts/loop_mutations.py follow (the script is verification tooling and was not run), DESIGN.md states the version, and every history record keeps 0.4.0. The panel is rebuilt offline with the recipe of the r255 merge (`_staged_combined_build`: the nine-entry base, both staged files, the build inputs of the frozen packs and the same `--retrieved-at` time); `R255.the_three_files_reproduce_from_the_merge_and_the_rebuild` redoes the merge and the rebuild and compares the three files byte for byte. The byte diff from the base, re-run against the base commit, shows only the three `panel_version` lines and the two labels below.
- **Source labels (item 4).** The build tool takes the label of a source verbatim from `--dbsnp-release` and `--gnomad-release`, so the rebuild helper derives both flags with `r266_merged_label`: the label of the nine curated captures, then one more capture dated by the retrieval date of the staged provenance (2026-12-07) with the count of the staged build inputs (fifteen: the twelve pharmacogenomics entries, the two prompts and the carrier CFTR). Every one of the fifteen has its dbSNP record and its gnomAD record in the capture log of the frozen pack of that date. dbSNP now reads "variation-api-2026-11-11 (3 entries), 2026-11-14 (5 entries), 2026-11-23 (1 entry) and 2026-12-07 (15 entries)" and gnomAD "graphql-2026-11-11 (3 entries), 2026-11-14 (5 entries), 2026-11-23 (1 entry) and 2026-12-07 (15 entries)"; the counts add up to the 24 entries of the panel for each source. `R266.source_labels_count_the_entries_each_source_served` pins both labels and the counts against the panel. The nine-entry base and the all-excluded drop keep the labels of the nine captures, so the nine-entry documents keep their bytes.
- **Plural verb (item 3).** PGX-20 (amended: r266-PV): a count of one of two or more defining markers reads "one of <total> defining markers was measured" in PGF-01, PGF-02, PGF-04 and PGF-05b and "one of <total> defining markers yielded a usable call" in PGF-02m; zero and every count of two or more keep the plural; the one-marker singular forms of r247, PGF-03, PGF-05a, PGF-06 and PGF-02u are unchanged, and every other word of each frame is kept (the second sentence of PGF-02m keeps "these calls"). The renderer (`pgx_gene_claim`, `pgx_missing_claim` and `new_type_claim` in tools/prompts.py) and the oracle of tests/test_contracts.py (`r266_pv`, applied to the frame table read from the document) move together; production R12 and the closed-frame equality read the same renderer. No nine-entry claim holds a gene result, so the nine curated findings and claims are byte-identical. A hand-built finding with one measured marker in PGF-02u keeps the plural, which the annotator never produces (an unphased ambiguous result needs two detected markers).
- **TMP11 (item 5).** `PEAK_LIVE_BYTES` moves from 48,000,000 to 54,000,000 bytes under the pre-approval Q3 and the owner answer "Approve all.". Three runs of tests/test_tmp_hygiene.py at the tip before this record measured peaks of 48,187,344, 43,994,579 and 48,187,343 bytes; two of them exceed the old bound. The pin `TMP11.peak_bound_moved_to_54_mb_by_owner_answer_q3_s4_release_verification` replaces the pin of the 48 MB move; nothing else in that file changed.
- **Accepted-limits rows (item 6).** AL-069 (the negative disclaimer of the two-copy carrier sentence), AL-070 (a Summary claim of an IR built outside the pipeline) and AL-071 (the PGX-5 schema-subset checker) are appended after AL-068, in order, with exactly the approved texts in the seven-column form of the register, severity LOW, dated 2026-12-09. The pins that count or order the rows move with them: `APPENDED_ROWS` and the exact-tail, order and verbatim assertions in tests/test_docs_release.py, the ten loop-spec record assertions that said AL-069 was not yet appended, and the two register-order assertions of tests/test_contracts.py (`RC.contract_text_is_final_and_generic`, `RC.s2_last_row_pin_moves`), where every index from the end moves by three.
- **Documents (item 7).** README, AGENTS.md, getting-started, reference-data, owner-checkpoint, roadmap and panel-curation state counts and status only: a release candidate until the owner tags it, panel version 0.5.0 and package version 0.5.0, the merged panel of 24 entries and nineteen findings per ordinary file. The line that said the Summary counts "markers" now says it counts findings (a pharmacogenomic gene result counts once). The owner checkpoint states that each new section can read "not measured", that a prompt is a question to bring to a doctor and not advice, that a pharmacogenomic line is about the tested markers only and the TPMT limit, keeps the one-word private report (`ok`, `coverage-poor` or `defect-suspected`, with the commit id and the phrase "report generated and inspected locally", no counts, no rsIDs, no states) and adds the line about wording that reads as advice. The panel-curation digest line and a release-verification bullet record the rebuilt panel.
- **Pin moves (release verification).** In tests/test_release_panel.py: the version checks of the targets and evidence shapes and the three version-literal gates now read 0.5.0; `REVIEWED_PANEL_SHA256`, `S3B10_SHIPPED_SHA256` (all three files), `S3B10_FT_DIGEST`, `STAGED_COMBINED_DIGEST` and `R67_PANEL_SOURCES` follow the labels and the stamps; the thirty digests of `R256_RELEASE_PINS` moved with the labels and then with the pipeline version, and the R266C gates pass unchanged across both; `R256_RELEASE_CLAIMS` and one report digest moved with the plural verb; the nine-entry base and `r256_drop` restore the labels of the nine captures. In tests/test_contracts.py: the 21 digests of `CHAR9_DIGESTS`, `S2R7_CHAR_DIGESTS`, `S2C5_RAW_SEX_DIGESTS`, `S2R7F_BASE_PAYLOADS` and `S2R7F_R259_PAYLOADS` moved with `provenance.pipeline_version`; with `PIPELINE_VERSION` set back to 0.4.0 every old digest is reproduced, so nothing else moved. In tests/test_docs_release.py: `EXPECTED_VERSION`, `V040_VERSION`, `README_STATUS`, `AGENTS_STATE_HEADING`, `AGENTS_STATE_PARAGRAPH`, the AGENTS roadmap item 2, the README limitation key, the release-wording pins, the roadmap v0.5.0 section (a status block of six blocks) and the register pins above. In tests/test_cli.py: the `--version` text.
- **Exact-tail and section-order pins (release verification).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, and the section-order assertions move one place, because this record follows them: the r264 record becomes second to last and every earlier record one place further from the end.

## v0.5.0 run: S4 FIX r268 (decisions log)

- **Scope (fix r268).** S4 FIX r268, the fix of the release verification review r267: finding R267-F1 (the README status wording) and the recorded acceptance of R267-F2. Documents and tests only: no code, no data file, no schema, no version literal and no accepted-limits row changes.
- **Owner answer (2026-12-10).** "Accept recommendations" for the review r267: R267-F1 is fixed, R267-F2 is accepted.
- **Sentences changed (R267-F1).** The last bullet of the README limitations list said the panel was "merged for v0.5.0, which is in progress, panel merged, not released." and now says "merged for v0.5.0, which is a release candidate until the owner tags it.", the wording of the README Status section, AGENTS.md and docs/roadmap.md. Two more current-status sentences state the same status with the same phrase, so that every current-status document says "release candidate": docs/getting-started.md ("merged for v0.5.0 (a release candidate until the owner tags it)", was "which the owner has not yet tagged") and the release facts of docs/owner-checkpoint.md ("and v0.5.0 is a release candidate until the owner tags it.", was "and the owner has not yet tagged v0.5.0."). Neither of those two used the older wording; they said "not yet tagged", which is true but not the phrase of the other documents.
- **Hits classified.** A search of every tracked file for "in progress, panel merged, not released" and "panel merged, not released" found one hit, README.md, the sentence above (current status, fixed). The pattern "has not yet tagged", "not yet tagged", "not released" and "unreleased" found these other places: docs/getting-started.md and docs/owner-checkpoint.md (current status, reworded as above); README.md line 104 and the AGENTS.md roadmap item 2 (current status, true and consistent with release candidate, unchanged because each sits in a document whose status paragraph already says release candidate); a test comment of the r255 pin move in tests/test_docs_release.py (history, unchanged); the history records of this file and docs/panel-curation.md carry none of these phrases. No other document carried the older wording.
- **New gate.** `R268.current_status_is_a_release_candidate` (tests/test_docs_release.py): in README.md, AGENTS.md, docs/getting-started.md, docs/owner-checkpoint.md and docs/roadmap.md no text contains either older wording, one paragraph that names 0.5.0 also says "release candidate", and no text claims a release, a shipment, a publication or a tag for v0.5.0; the README limitations bullet, the getting-started sentence and the owner-checkpoint sentence are pinned whole. It failed on the base for the README wording and passes on the tip.
- **R267-F2 (accepted).** The accepted-limits register capitalizes the first letter of each row text, and the approved text of AL-069 to AL-071 was a lowercase list fragment; the rest is identical. The owner accepted this: docs/accepted-limits.md is unchanged.
- **Pin moves (fix r268).** In tests/test_docs_release.py: `_strip_shipped` also strips the three approved release-candidate sentences (the denylist of release claims in `V030S3.release_wording` and `V030S3G.no_release_claim_in_release_docs` matched "release candidate" in them; every other sentence is still scanned, and the new gate pins the three sentences whole). No other assertion moved; no test pinned the old README sentence itself, only its key phrases.
- **Exact-tail and section-order pins (fix r268).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, and the section-order assertions move one place, because this record follows them: the r266 record becomes second to last and every earlier record one place further from the end.

## v0.5.1 run: S1 sex inference (decisions log)

- **Brief revision 1 (2026-12-10).** The owner confirmed the brief of the v0.5.1 run. Items 1 to 9 follow as plain statements, then the owner answers Q1 to Q5 and the record of D1 (issue 23).
- **Brief 1 (objective and deliverable).** Release v0.5.1, a patch release after v0.5.0: fix the sex-inference regression (issue 23) and clear the small follow-ups filed at the v0.5.0 close (issues 24 to 28). No new result kind, no new panel entry and no change to any shipped finding. The deliverable is code, tests and documents on a branch for the owner to merge; the owner does the private checkpoint, the merge, the tag and the release.
- **Brief 2, D1 (issue 23, regression).** `infer_sex` returns `male` for a file with Y calls and a few heterozygous X calls, and still returns `unknown` for a materially conflicting file. With at least one Y call the result is `unknown` only when there are at least 20 X calls and more than 5% of them are heterozygous; with fewer than 20 X calls any heterozygous X call gives `unknown`. Evidence: named tests on invented files, the r211 fixtures keep their results, RC-2.3 and RC-2.4 and the pins that name the old rule move with the new text, no shipped finding changes (the golden hashes pass), and a reviewer reproduction with invented files, including the case the r211 rule was written for: a file that is not clearly male never makes an X call hemizygous.
- **Brief 2, D2 (issue 24).** The README statement about which tests run separately matches the real entry points and the CI workflow, and the pins that quote it move with it.
- **Brief 2, D3 (issue 25).** Intentional Unicode test inputs in the test sources are written as `\u` escapes so the test sources are ASCII. Evidence: the string values the tests use are identical before and after (a comparison script), all suites pass unchanged, and a gate fails if a literal non-ASCII character is added to a test source.
- **Brief 2, D4 (issue 26).** The unreachable provisional detected branch for `pgx_gene` in `new_type_claim` is removed with its pins; no rendered byte of any report changes.
- **Brief 2, D5 (issue 27).** The refusal message of `haplotype.superset_table` names the field and never prints the key, and a test pins it.
- **Brief 2, D6 (issue 28).** The TMP11 peak measurement of tests/test_tmp_hygiene.py is isolated so that the peak of the same tree no longer varies with what else is in the temp directory; if that cannot be done in one bounded ticket, the variance and the reason for the bound are documented in the test and the decision log (at most one fix round on this item).
- **Brief 2, D7 (version).** The package version, `__version__`, `PIPELINE_VERSION` and every `panel_version` of the release panel move to 0.5.1 in the release verification ticket only, by the v0.5.0 recipe; the only data differences are the version stamps, proved by a byte diff; the documents say release candidate until the owner tags it and never claim a release.
- **Brief 2, D8 (gates).** The whole verification entry point and the schema pass pass at the final local commit in a fresh clone, with no new system-temp entries; the builder mutants are rerun by the orchestrator and survivors are classified; every reviewer report passes the validator; this loop-spec records the run.
- **Brief 3 (scope and exclusions).** Only the files these items need. Excluded: any new panel entry, any curation, any change to the discussion-prompt and pharmacogenomics contracts, to the schema files, to `scripts/guard.py`, to `hooks/`, to `.github/`, to `docs/security.md` and to the two staged release data files, any accepted-limits row without the owner's approval of its text, the later issue 8 and the harness issue 29 (deferred, no user effect).
- **Brief 4 (constraints).** The rules of AGENTS.md apply: never push, never work on the default branch, no destructive operation, tracked files stay generic, commits carry an `Assisted-by:` trailer. Real DNA, findings and reports never enter any agent-accessible tree, and the owner reports checkpoint outcomes as one word. American English.
- **Brief 5 (work list).** Known and closed: issues 23 to 28. Not open-ended, and no discovery stage.
- **Brief 6 (quantitative goals).** None. The TMP11 item is a measurement-stability item with a documented fallback.
- **Brief 7 (autonomy).** The run may fix reproduced defects of its own work without asking. It asks the owner about scope or severity disputes, any accepted limit, any change to a rule's text beyond D1, and the fix-round limit.
- **Brief 8 (tier and priorities).** Issue 23 is STANDARD (it changes how X calls are read, but no shipped entry is on X and the change is reversible; the review attacks the case the old rule protected); issues 24 to 28 are LOW, built and gated one by one and reviewed once together; release verification is STANDARD. Failure priorities, in order: (1) a wrong sex inference making an X call hemizygous for a file that is not clearly male, (2) any change to a shipped finding or report byte, (3) a gate that cannot fail, (4) a privacy slip. Fix rounds: at most three for STANDARD and two for LOW, then the owner decides.
- **Brief 9 (limits).** A soft limit on the number of tickets, tracked and reported, never blocking. Stages: S1 issue 23; S2 the chores of issues 24 to 28 with a bundled review; S3 release verification.
- **Owner answer Q1 (scope).** Issues 24 to 28 are included with issue 23; issue 29 stays open (deferred); issue 8 stays later.
- **Owner answer Q2 (version policy).** The package version, `__version__`, `PIPELINE_VERSION` and the `panel_version` of the three release data files move to 0.5.1 together in the release verification ticket, by the v0.5.0 recipe; the panel is otherwise unchanged.
- **Owner answer Q3 (self-dispatch).** The v0.5.0 instruction carries over with the same limits: the orchestrator launches builders and reviewers itself with the planned models, stops at the end of every stage, at every question for the owner and whenever something unusual happens, and passes no owner gate.
- **Owner answer Q4 (tier of issue 23).** STANDARD: a code review and a confirmation of every fix. The owner later added a second, independent code review of this stage; the tier did not change.
- **Owner answer Q5 (branch).** `fix/v0.5.1-sex-inference-and-followups`, created from the v0.5.0 tag.
- **D1 rule (build r270, issue 23).** In `infer_sex` (stage2/annotate.py), with at least one Y call the result is `unknown` in either case: the file has at least 20 X calls and more than 5% of them are heterozygous, or it has fewer than 20 X calls and at least one is heterozygous. A file with a Y call that meets neither conflict condition infers `male`. A file with no Y call is unchanged. The 5% threshold is the same one the inference already uses in the no-Y branch. Every reader of the sex value and the wording of every finding and report are unchanged.
- **Amendment (build r270).** RC-2.3 and RC-2.4 in docs/rule-changes.md are marked `(amended: r270-SX)`. The old clause: a Y call together with a heterozygous X call anywhere in the file infers `unknown`. The new clause is the rule above. The reason: real male files carry a few heterozygous X calls, and the old clause turned a clearly male file into `unknown`, so its X markers lost their hemizygous reading. No clause is removed; the safeguard stays, so a file that is not clearly male never makes an X call hemizygous. RC-2.4 gains the invented fixtures of the new rule and keeps the r211 fixtures.
- **Tests (build r270).** In tests/test_interpretation.py, the characterization pins `R270.char_*` (the cases the rule leaves unchanged: no Y call, no heterozygous X call, the materially conflicting large file, the small r211 conflicting fixtures and a female-like file with spurious Y calls) passed on the base; the named tests `R270.*` failed on the old rule for 100 Y calls with 2000 X calls and 1, 5 and 60 heterozygous X calls, for 20 X calls with 1 heterozygous call, for 21 X calls with 1, and for the end-to-end hemizygous reading of a male-like file with a few heterozygous X calls. The named edge tests exercise raw parsing and sex inference directly. Separate tests exercise the real annotation path for the end-to-end male-like and never-hemizygous examples. In tests/test_contracts.py, `R270.rc2_sex_inference_amendment_text` pins the amendment text.
- **Pin moves (build r270; RC-2.3, RC-2.4).** In tests/test_contracts.py: the `infer_sex` row of `RC.s2_x_sex_fixtures` with 41 X calls and one heterozygous call (2.4%) moves from `unknown` to `male`, because it named the old any-heterozygous rule; `RC.r185_markers_at_their_clauses` enumerates the review markers of docs/rule-changes.md and gains `r270-SX` at RC-2.3 and RC-2.4. In tests/test_docs_release.py: the exact-tail and section-order pins of this record. No shipped finding, nine-entry claim or golden hash changes: no shipped entry is on X, and the golden-hash tests pass unchanged.
- **Register (build r270).** No accepted-limits row is added.
- **Exact-tail and section-order pins (build r270).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, and the section-order assertions move one place, because this record follows them: the r268 record becomes second to last and every earlier record one place further from the end.

## v0.5.1 run: S1 FIX r274 (decisions log)

- **Scope (fix r274).** S1 FIX r274, fix round 1 of at most 3 for issue 23, after the two code reviews of the build r270 (findings R271-F1, S1-R273-F1 and S1-R273-F2). No rule, no production code, no data file and no shipped finding changes; the owner accepted all four dispositions.
- **Brief revision 2 (2026-12-11).** The owner confirmed this clarification of the brief: "The shipped panel entries, findings, report claim text and pinned golden outputs remain byte-identical. The Provenance line may display a different inferred-sex value for inputs whose inference changes under D1." It restates the byte-stability priority of the brief and changes no code (S1-R273-F1).
- **Accepted boundary observation (2026-12-11).** Both reviewers observed that with one Y call and a heterozygous X call at a probe other than the assayed marker, the X marker's Stage 3 claim text is neutral at 19 X calls and reads as a single-copy statement at 20 and 21 X calls, because the file then infers `male` under D1. With the heterozygous call at the marker itself, the finding records `hemizygous` and the unchanged allele-agreement guard keeps the discussion-prompt text neutral. The owner accepted this as the intended behavior of the approved D1 rule, and no accepted-limits row is added: docs/accepted-limits.md is unchanged.
- **R271-F1 (fixed).** The RC-2.4 phrase assertions of `R270.rc2_sex_inference_amendment_text` now pin the exact boundary sentence "20 X calls with 1 heterozygous is male, with 2 is unknown". RC-2.4 already carried that sentence, so the stronger assertion cannot fail on the tip and has no red commit; the mutants of this fix are its evidence.
- **S1-R273-F2 (fixed).** The sentence of the earlier section that said the 19/20-call edges go through the real annotation path is replaced by "The named edge tests exercise raw parsing and sex inference directly. Separate tests exercise the real annotation path for the end-to-end male-like and never-hemizygous examples.", and its exact-text pin moves with it; that sentence and the D1 summary of the same section are the only edits to the earlier section. RC-2.3 and the D1 summary state the positive-Y rule with both conflict conditions first, then the male fallback, then the unchanged no-Y sentence, then the shared 5% threshold sentence. The meaning is unchanged.
- **Pin moves (fix r274).** In tests/test_contracts.py, `R270.rc2_sex_inference_amendment_text` replaces the phrase "any one of them is heterozygous" by "at least one is heterozygous" (the reordered passage says it that way) and pins the reordered RC-2.3 passage whole. In tests/test_docs_release.py, the pins of the earlier section move with their text and `R270.loop_spec_sex_inference_record` also pins the corrected sentence and the D1 summary order.
- **Exact-tail and section-order pins (fix r274).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, and the section-order assertions move one place, because this record follows them: the r270 record becomes second to last and every earlier record one place further from the end. `R274.loop_spec_fix_record` gates this record.

## v0.5.1 run: S2 follow-ups (decisions log)

### D5 (issue 27, build r276)

- **Scope (build r276).** S2 BUILD r276, definition of done D5 of the brief (issue 27), the first of the chores of issues 24 to 28. One function, `superset_table` in stage2/haplotype.py, and two of its messages. No data file, schema file, rendered byte, other message or accepted-limits row changes.
- **Old behavior.** The refusal for a superset key that is not a source star name outside T7 printed the key with its representation (any value, including a non-string key), and the refusal for a bad T7 base printed the key and the base. A malformed table therefore echoed its own content into the error text.
- **New messages.** Both name the gene and the field and print no part of the key or the base. The key refusal says that a superset allele key is not a source star name outside T7; the base refusal says that a value of the superset alleles map is not a star-named T7 allele. The same inputs are refused with the same exception type (`ValueError`); the not-a-map message, the single-marker message and the returned map (a copy of a valid map, an empty map for none) are unchanged.
- **Test (build r276).** `R276.superset_table_refusals_name_the_field_not_the_key` in tests/test_contracts.py calls `superset_table` on an invented table with bad keys (a marker string, the marker alone, an empty string, a non-string key, a T7 allele, `*1`) and bad bases (a marker string, a star name outside T7, an empty string, a non-string value, a list, `*1`, a T7 allele named by a marker label), and asserts that the error names the gene and the field and holds neither the marker, the key, the base nor their representations. It also pins the valid map, the missing and empty maps, and the two unchanged refusals. It failed on the old messages, which printed the key, and passes on the new ones.
- **Search (build r276).** No test, document or tool quotes either old message. The tests that feed `call_gene` a bad superset map catch `ValueError` without reading its text, so no pin outside the files named here moves.
- **Pin moves (build r276).** In tests/test_docs_release.py only: the exact-tail assertion of the loop-spec pin gains this section; each section-order assertion of an earlier record moves one place from the end and its heading list ends with this section; the last-section assertion of the r274 record becomes second to last, because this record follows it. `R276.loop_spec_followups_record` gates this record. The later S2 records are appended to this section.
- **Register (build r276).** No accepted-limits row is added.

### D4 (issue 26, build r277)

- **Scope (build r277).** S2 BUILD r277, definition of done D4 of the brief (issue 26), the second of the chores of issues 24 to 28. One function, `new_type_claim` in tools/prompts.py, and one branch of it. No data file, schema file, rendered byte, other function or accepted-limits row changes.
- **Old behavior.** The detected block of `new_type_claim` held a sub-branch for a `pgx_gene` finding with no `zygosity` in its call: it dropped the `call.zygosity` citation and cited `pgx.alleles_detected` instead (the provisional citation of the S2 BUILD #7 record). The branch could not be entered.
- **Proof (build r277).** By the earlier returns: `require_pgx` runs first for every `pgx_gene` finding, so a finding without its full `pgx` object is refused; a detected `pgx_gene` finding then returns at the PGF-02u text, at the PGF-02m claim (no confirmed allele) or at `pgx_gene_claim` (a confirmed allele), all before the generic detected block. By measurement: in a scratch copy the branch recorded its entry and raised, and the suites that render claims (pipeline, contracts, release panel, release documents, command line, guard, suggest-targets and the others that import the renderer) and the schema pass of the pipeline and contract suites gave the same results as before; the branch was never entered.
- **Removal.** The sub-branch and its comment are removed. The detected block returns its core text and `_detected_citations(f)` as before. Nothing else in the function or the file changes.
- **Byte identity.** A scratch script renders `new_type_claim` for 2133 findings and sexes (the 511 staged gene states and every other `pgx_gene` and `discussion_prompt` finding of the staged, fast-track, invented-gene and frame fixtures, each with no, male and female inferred sex) and compares the claim dicts (text and citations), or the refusal, as canonical JSON. The digest is identical before and after the removal. A deliberate change of one reachable claim text changes the digest and fails existing pins of the contract and pipeline suites, so the comparison can fail.
- **Pins (build r277).** No test pinned the branch: no assertion reads its text or reaches it, so no pin is removed or reduced. The 511-state pins, the release-layer pins and the golden hashes pass unchanged.
- **Pin moves (build r277).** In tests/test_docs_release.py only: the exact-tail assertion of the loop-spec pin gains this subsection, because it is part of the section record of r276 and the lines of that record grow; no section-order assertion moves, because the subsection has level three under the existing section. The message of the `R270.loop_spec_sex_inference_record` assertion now says third-to-last instead of last (text only, the assertion is unchanged). `R277.loop_spec_d4_record` gates this record.
- **Register (build r277).** No accepted-limits row is added.

### D2 (issue 24, build r278)

- **Scope (build r278).** S2 BUILD r278, definition of done D2 of the brief (issue 24), the third of the chores of issues 24 to 28. The Testing section of README.md and the pins that gate it. No code, test logic, workflow, data file, schema file or accepted-limits row changes.
- **Old statement.** The README said that `tests/test_result_block.py` "runs separately, as does `tests/test_suggest_targets.py`". The second half was wrong: the pipeline suite imports and calls the candidate-finder suite.
- **Evidence (build r278).** Read from the repository at the base commit, one classification per file: (a) called by `tests/test_pipeline.py` (imported and run with `run(check)`), (b) run by its own CI step, (c) run only by hand or by the verification entry point of the build loop. `tests/test_pipeline.py` itself is (b): the CI job `test` runs it on two Python versions. `tests/test_guard.py`, `tests/test_evidence.py`, `tests/test_category.py`, `tests/test_cli.py`, `tests/test_suggest_targets.py`, `tests/test_contracts.py`, `tests/test_interpretation.py`, `tests/test_release_panel.py`, `tests/test_report_readability.py`, `tests/test_docs_release.py` and `tests/test_tmp_hygiene.py` are all (a); `tests/test_suggest_targets.py` and `tests/test_contracts.py` carry a pipeline check that fails if the wiring is removed, and every one of the eleven also runs standalone. `tests/test_result_block.py` is (c): the pipeline does not import it, no workflow step or hook names it, and the only other mention is the layout list of AGENTS.md. `scripts/guard.py --full` is (b), the CI job `privacy-guard`, and also run by hand; the pipeline tests the guard but does not run it over the repository. The workflow runs the pipeline suite, the guard, a secret scan and a workflow lint, and no other test file.
- **New statement.** The README names `tests/test_suggest_targets.py` and `tests/test_contracts.py` as also called by the pipeline suite (the contract-suite sentence itself is unchanged), says the temporary-directory suite is also called by it, and says `tests/test_result_block.py` is the one test file the pipeline does not call, run by hand with `python -B tests/test_result_block.py`, and that CI runs the pipeline suite and the privacy guard, so CI does not run it. No other document makes the wrong statement (searched by file name and by the words "runs separately" across the repository).
- **Pins (build r278).** `R4B.readme_testing_section_complete` (every test file named, the schema extra, the standalone examples) does not quote the old sentence and passes unchanged, and so does `V050S1.r186_rulings_recorded`, whose pin of the README contract-suite sentence stays true because that sentence is kept word for word. `R278.readme_testing_entry_points` pins the new text exactly and checks it against the repository: the pipeline suite imports and calls each file the README says it calls, does not import `tests/test_result_block.py`, and the workflow carries the pipeline and guard commands and no mention of the result-block suite.
- **Pin moves (build r278).** In tests/test_docs_release.py only: the exact-tail assertion of the loop-spec pin gains this subsection, because it is part of the section record of r276 and the lines of that record grow; no section-order assertion moves, because the subsection has level three under the existing section. `R278.loop_spec_d2_record` gates this record. No existing pin moves, loosens or is deleted: the README sentence the older pins quote is kept.
- **Register (build r278).** No accepted-limits row is added.

### D6 (issue 28, build r279)

- **Scope (build r279).** S2 BUILD r279, definition of done D6 of the brief (issue 28), the fourth of the chores of issues 24 to 28, one fix round at most. The TMP11 check of tests/test_tmp_hygiene.py (`test_guard_standalone`) and nothing else in a script, schema, data file or document of the project. The bound `PEAK_LIVE_BYTES` (54,000,000 bytes) and its pin `TMP11.peak_bound_moved_to_54_mb_by_owner_answer_q3_s4_release_verification` are unchanged: the bound is an owner decision (TMP11).
- **Diagnosis: what is counted (build r279).** `scripts/tmp_audit.py run --sample-peak` starts a thread that, every half second, sums the size of every file under the measured parent (`_total_bytes`: lstat sizes, no symbolic link followed) and keeps the largest sum; the first sample is taken at once and no sample is taken after the child ends. It counts everything under the parent, not only what the child made. The TMP11 parent is a fresh empty directory made for that check, and the child's temp directory is that parent, so an unrelated entry in the surrounding system temp directory is outside the measure.
- **Diagnosis: numbers (build r279).** Method: a saved script runs the TMP11 child under the audit in a scratch copy of the base tree, with an absolute scratch temp directory, in the foreground, with every `GIT_*` variable of the host unset. Five runs with nothing else beside the parent: 48,927,383, 49,505,956, 49,505,957, 39,456,823 and 50,672,225 bytes (spread 11,215,402). Five runs with a deliberate neighbor beside the parent (one 40 MB file and 3000 small files, not owned by the child): 46,321,083, 49,505,957, 45,206,507, 50,292,222 and 49,768,102 bytes (spread 5,085,715). The two ranges overlap: a neighbor beside the parent changes nothing. Three runs with the same neighbor inside the parent before the run: 89,508,957, 89,836,617 and 89,509,042 bytes, about 40 MB more, as the audit counts everything under its parent.
- **Cause (build r279).** The numbers support the sampler and not the neighbors. The largest live set of the guard suite is short (fixtures are built and released in turn), the sample falls every half second, and a sample that lands before the largest set reads less: the stable readings of 49.5 MB and 50.7 MB are samples near the true peak, and 39.5 to 46 MB are samples that missed it. The spread of 35 to 49 MB seen earlier on one tree is that timing, plus the growth of the tracked tree that the suite copies.
- **Outcome A, isolate (build r279).** One change, in tests/test_tmp_hygiene.py only; scripts/tmp_audit.py, scripts/runtmp.py and every other script are untouched. `LIVE_TRACKER_SRC` is prepended to the child program `GUARD_CHILD_SRC`. It reads the live bytes of the measured parent (the same lstat rule as the audit) before every outermost call of `os.remove`, `os.unlink` and `shutil.rmtree`, and once at the end of the child, and keeps the largest reading. Bytes only leave the parent through a removal, so the largest reading is the peak of the live set and does not depend on a timer; `shutil.rmtree` and the owned run root remove files through `os.unlink`. The child reports it as `live_peak_bytes` in its `STATS` line. The audit's sampled peak and its existing checks stay as they were.
- **After the change (build r279).** At the commit of the change, three runs with nothing beside the parent read 50,736,692 bytes every time (spread 0) while the sampled peaks of the same runs were 49,568,793, 49,568,708 and 49,568,893 bytes. Three runs with the neighbor beside the parent (one 40 MB file and 3000 small files) read 50,736,692 bytes every time (spread 0) as well, so the figure is the same with and without a neighbor; the sampled peaks of those runs were 50,736,692, 49,568,893 and 50,736,692 bytes. The exact peak is about 3.3 million bytes under the bound of 54,000,000 bytes. Lowering the bound is the owner's decision: the exact peak is stable, so a bound closer to it would no longer fail on noise, and this is a recommendation only.
- **Tests (build r279).** Red first, as its own tests-only commit: `TMP11.live_peak_reported_by_the_child` and `TMP11.live_peak_bytes_bounded` in `test_guard_standalone` failed on the base child, which reports no live peak (186 existing checks passed, 2 failed). Then the change, and a focused check group `test_live_peak_tracker` that runs a small child under the audit: `TMP11.live_peak_exact[remove]`, `[unlink]`, `[rmtree]` and `[exit]` (three files of 10 MB are live, so the peak is exactly 30,000,000 bytes whichever call removes them and when none does), `TMP11.live_peak_never_below_the_sampled_peak[...]` for each, `TMP11.live_peak_ignores_a_neighbor_beside_the_parent` (a 20 MB neighbor beside the parent leaves the figure unchanged) and `TMP11.live_peak_counts_what_is_inside_the_parent` (an entry of 7 MB inside the parent adds exactly 7,000,000 bytes).
- **Mutants (build r279).** The isolation reverted (the child reports 0), the measure counting a neighbor again (the directory above the parent), the `os.remove` hook dropped, the `os.unlink` hook dropped, the final reading dropped and the new test made vacuous (10-byte files) are killed. Two are equivalent by argument: the `shutil.rmtree` hook (rmtree unlinks through the hooked `os.unlink`) and the depth guard (it saves reading the tree for every inner unlink; the maximum is the same).
- **Limits (build r279).** The figure is the largest live set read at a removal or at the end. A file made smaller in place, or a tree moved out of the parent by rename, is not read; the guard suite does neither. A child process that writes into the parent (the guard suite starts git) is counted at the next reading because its bytes stay until removed.
- **Pin moves (build r279).** In tests/test_docs_release.py only: the exact-tail assertion of the loop-spec pin gains this subsection, because it is part of the section record of r276 and the lines of that record grow; no section-order assertion moves, because the subsection has level three under the existing section. `R279.loop_spec_d6_record` gates this record. No existing pin moves, loosens or is deleted. The TMP11 bound pin is unchanged.
- **Register (build r279).** The bound is unchanged (owner decision TMP11). No accepted-limits row is added.
- **Fix r291 (S2-X-1).** Confirmation review r290 found that the words "exact" and "does not vary" in this subsection and in the earlier text of docs/test-temp-cleanup.md overstate what the tracker measures. Decision: they mean "the largest total read before the hooked removals and at the end", a sampled lower bound of the live peak. It can miss bytes that leave the parent between two readings: a rename or replacement out of the parent, truncation or a rewrite to a smaller size, and a file-system change made by a subprocess. The probes of the review under-reported by 90 to 200 bytes in synthetic children; no undercount was shown in the real guard child, whose Git subprocesses and one in-parent rename do not hide bytes that it removes through the hooked calls. The audit's timed sample is a lower bound as well, and both figures are bounded by the same limit. Only wording changed: the paragraph of docs/test-temp-cleanup.md and the comments of tests/test_tmp_hygiene.py (no code line, string constant or check name; the names that say "exact", such as `TMP11.live_peak_exact[...]`, stay and mean the synthetic children of that check, whose size is known). The earlier text of this record is not rewritten. The bound is unchanged (owner decision TMP11). Check: `R291.tmp11_peak_is_a_sampled_lower_bound`, red first as its own tests-only commit. Pin moves: the exact-tail assertion of the loop-spec pin (`LOOP_SPEC_R276_LINES` in tests/test_docs_release.py) gains this bullet, because it is part of the section record of r276; no section-order assertion moves, because the bullet sits in the existing D6 subsection, and no other existing assertion moves. No accepted-limits row is added.

### D3 (issue 25, build r281)

- **Scope (build r281).** S2 BUILD r281, definition of done D3 of the brief (issue 25), the last of the chores of issues 24 to 28. The spelling of literal non-ASCII characters in five test files, and a gate against new ones. No production code, data file, schema file, workflow, script or other document is touched, and no test value, count or assertion changes.
- **Old state (build r281).** At the base, 45 lines of the test sources held a literal non-ASCII character (80 characters in all): tests/test_contracts.py 25 lines (1224 to 1286, 3179, 3330, 5336, 5337, 7421, 10227 to 10259, 10368 to 10382), tests/test_docs_release.py 14 lines (118 to 126, 563, 2681 to 2831, 4018, 4019, 4165, 4166), tests/test_guard.py 3 lines (498, 939, 1663), tests/test_result_block.py 2 lines (741, 746) and tests/test_release_panel.py 1 line (10327). The other eight test files were ASCII. Most are deliberate inputs (confusable letters of other scripts, full-width forms, a line separator, a zero-width space, a combining accent, a non-ASCII digit); some are dashes inside quoted document text. A confusable letter in a source file looks like its ASCII twin, which is the reason to spell it.
- **Conversion rules (build r281).** Every one of the 50 tokens was a plain string literal: none was in a comment, a docstring, a raw string, a bytes literal, an f-string or a name. Each non-ASCII character became a four-digit lower-case `\u` escape in place, so the string value is the same; the Latin-1 range characters that were written literally (an accented letter, a superscript two) are converted as well. No comment is reworded and no docstring changes. A scratch script works on tokens and refuses any token that is not a plain string literal.
- **Identity proof (build r281).** For every `tests/*.py` (13 files) the dump of `ast.parse(source)` at the base is compared with the dump at the tip; the default dump holds no line number, so it covers every string and bytes value, every name and every statement, and a comment or the spelling of a literal is invisible to it. Result: all 13 equal. Eight files are untouched; four converted files are equal to the base as they stand; for tests/test_docs_release.py, which also gains the gate and this record, the comparison strips exactly the added names and tuple elements from the tip, and the dump is equal (and the dump of the conversion commit is equal to the dump of the gate commit before it). The script and its per-file hashes are in the report of the build.
- **Gate (build r281).** `R281.tests_are_ascii` in tests/test_docs_release.py reads the bytes of every `*.py` under tests/ found by a directory walk (not `git ls-files`: a new file is covered before it is staged, and the walk needs no git), requires the walk to find the thirteen known files by name, and fails with the file, the line and the code point in the form U+XXXX for every non-ASCII character; the character itself is never printed, and a byte that is not UTF-8 is reported as `invalid-utf8 0xNN`. `R281.tests_ascii_scan_semantics` tests the scan on synthetic bytes: the first byte, the last byte, a long ASCII prefix, a character above the BMP, the first non-ASCII code point, a Latin-1 code point, a byte order mark, a line separator (only LF breaks a line), invalid UTF-8, exact exceptions only, a refusal for a bad file in each position of a tree, and the whole real check (walk, floor, read from disk, scan) on temporary trees on disk: a bad character after a long ASCII prefix in each known file name in turn, a bad file below a subdirectory and a missing known file. Red first, as its own tests-only commit: `R281.tests_are_ascii` failed on the base with the 45 lines listed (80 characters).
- **Allowed exception (build r281).** None. `TESTS_ASCII_EXCEPTIONS` is an empty mapping of exact (file, line, code point) triples to a stated reason; a check pins it empty, and a triple never exempts another line, another code point or another file. Conversion was possible everywhere.
- **Mutants (build r281).** For the gate only: the walk finding no file, the check skipping a file, the comparison allowing a non-ASCII byte (inverted, and the limit raised to 0xFF), the scan reading part of each file, the exception matcher widened to a whole file, the exception mapping widened and the refusal not raised are each killed by the checks above (see the report for the rows and the rerun commands).
- **Pin moves (build r281).** In tests/test_docs_release.py only: the exact-tail assertion of the loop-spec pin gains this subsection, because it is part of the section record of r276 and the lines of that record grow; no section-order assertion moves, because the subsection has level three under the existing section. `R281.loop_spec_d3_record` gates this record. The seventeen string literals of that file that held a non-ASCII character are respelled with equal values; no existing pin or assertion moves, loosens or is deleted.
- **Register (build r281).** No accepted-limits row is added.
- **Fix r286 (S2-D3-1).** Code review r285 found that the D3 gate missed a source behind a symlinked directory: `_tests_py_files` walks tests/ without following links and did not refuse them, so a non-ASCII `.py` file below a directory link was never read and the tree was accepted. Decision: every symlinked directory under tests/, at any depth (also one named `__pycache__`, and one that loops back), is refused with an ASCII message that names its path; the walk does not follow links, because tests/ has no reason to hold one and a refusal needs no loop or escape rules. A symlinked `*.py` file is still read and scanned. Same-class probes: a symlinked file (scanned, not a hole), a broken link named `*.py` (the read fails loudly, so it is not accepted) and a broken directory link (no source is reachable); a directory that cannot be listed is skipped by the walk and is left as an adjacent finding, not fixed here. Check: red first as its own tests-only commit, then the fix; `R281.tests_ascii_scan_semantics` drives the real check on temporary trees for each case (a non-ASCII source behind a link, a link that holds only ASCII, a link below a subdirectory, a loop, a link named `__pycache__`, a link with a non-ASCII name, a symlinked file that is still read, and a clean tree with a directory outside tests/). Pin moves: the exact-tail assertion of the loop-spec pin (`LOOP_SPEC_R276_LINES` in tests/test_docs_release.py) gains this bullet, because it is part of the section record of r276; no section-order assertion moves, because the bullet sits in the existing D3 subsection. No accepted-limits row is added.

## v0.5.1 run: S3 release verification (decisions log)

- **Scope (release verification r292).** S3 release verification of v0.5.1 (run type directed, definitions of done D7 and D8 of the brief): the version policy 0.5.1, the release-candidate documents and the whole-entry-point gates. It changes no schema file, no guard, no hook, no workflow, no contract document, no staged data file and no accepted-limits row.
- **Version policy (D7, owner answer Q2).** The package version, `__version__`, `PIPELINE_VERSION` and the `panel_version` of data/targets.release.json, data/targets.release-evidence.json and data/targets.release-panel.json move to 0.5.1 together, in this release verification and nowhere earlier; `python -m snp_insights --version` prints `snp-insights 0.5.1`. The two version strings of the S4 mutation list in scripts/loop_mutations.py follow (verification tooling, edited for those two strings only and never run).
- **Rebuild (same recipe as v0.5.0).** The targets file and the evidence file are merge outputs and keep the stamp of their nine-entry base, so the stamp line is the only edit and is the same bytes as repeating the merge. The panel is the offline rebuild of the test helper `_staged_combined_build` (the helper that `R255.the_three_files_reproduce_from_the_merge_and_the_rebuild` runs: the frozen inputs, the same flags and the same source labels; the build tool reads the stamp from the targets file); its bytes equal the panel file with the stamp edit. No change to tools/build_panel.py was needed.
- **Byte diff.** `git diff -U0` of data/ between the base and the tip shows exactly three changed lines: the `panel_version` line of each of the three release files (0.5.0 to 0.5.1). Every other data file, data/targets.release-pgx.json and data/targets.release-fast-track.json included, is byte-identical, and the panel's source labels, sources and entries are unchanged. `R292C.the_three_release_data_files_differ_from_their_bytes_only_in_panel_version` pins the three files with only the stamp removed, and `R292C.release_layer_documents_reports_and_claims_differ_only_in_the_pipeline_version` pins the document, the rendered report and the claims of all fifteen synthetic release fixtures with only the pipeline version replaced; both passed on the base and pass unmodified after the change.
- **Classification of "0.5.0".** Every count of this bullet is the result of one exact command, `git grep -n '0\.5\.0'`, run at a named commit that cannot move (lines are its output lines, files are the distinct paths it names). No count of the final tip is stated, because every edit of this record and of its pin changes the count of the tip itself. At the base 2d7eb80 the command finds 420 lines in 37 tracked files; at the version commit 70ca990 it finds 357 lines in 28 files. The 357 of the first wording of this bullet was the count at 70ca990, taken before this record was added; that wording called it the count of the tip and said that all of those lines were history, and both statements were wrong. The lines are of two kinds. Kept as history or as the shipped release: the earlier records of this file, the capture-pack labels and pack names inside the data files and docs/panel-curation.md, the accepted-limits rows, the three contract documents ("approved contract for v0.5.0"), the fixtures named raw.v050.*, the v0.5.0 statements that now say shipped, and the comments of tests and tools that name a v0.5.0 build. Kept as the previous version: the pins and tests that name 0.5.0 as the version before this one (in tests/test_docs_release.py, tests/test_contracts.py and tests/test_release_panel.py) and the documents that name v0.5.0 as the release before this patch release. Current version (changed): pyproject.toml, `__version__`, `PIPELINE_VERSION`, the three `panel_version` lines, DESIGN.md, the two strings of scripts/loop_mutations.py, the status statements of README.md, AGENTS.md, docs/getting-started.md, docs/reference-data.md, docs/owner-checkpoint.md and docs/roadmap.md, the panel record and panel hash line of docs/panel-curation.md, and the version pins of tests/test_cli.py, tests/test_docs_release.py, tests/test_release_panel.py and tests/test_contracts.py. Every statement of the current version says 0.5.1: `R292.version_statements_name_the_current_version` pins that for README.md, AGENTS.md, DESIGN.md, docs/getting-started.md, docs/reference-data.md, docs/owner-checkpoint.md and docs/roadmap.md (no 0.5.0 outside a history statement) and for the two version strings of scripts/loop_mutations.py. `R294.classification_counts_are_recomputed` recomputes the two counts from Git; where Git or either commit is not available it is skipped and prints the reason.
- **Gates and counts (final commit, foreground, host Git variables unset, scratch temp directory).** test_pipeline 1822/0, guard in full mode clean, test_release_panel 561/0, test_docs_release 151/0, test_guard 208/0, test_tmp_hygiene 198/0 (the TMP11 peak of the run at the version commit was 51,552,176 bytes against the unchanged 54,000,000 bound, 0 new entries), test_cli 53/0, test_suggest_targets 52/0, test_contracts 280/0; the schema pass is test_pipeline 1834/0 and test_contracts 286/0. The base had pipeline 1817, release_panel 559, docs_release 148 and the same counts elsewhere; the new gates are the two R292C gates, `R292.roadmap_v051_section`, `R292.version_statements_name_the_current_version` and this record's gate.
- **Pin moves (release verification).** Version and status pins only. In tests/test_release_panel.py: the two panel shape checkers and their invented inputs, the version-literal gates, `REVIEWED_PANEL_SHA256`, `S3B10_SHIPPED_SHA256` (the three files), `S3B10_FT_DIGEST`, `STAGED_COMBINED_DIGEST` and the thirty digests of `R256_RELEASE_PINS`. In tests/test_contracts.py: 24 digests of `CHAR9_DIGESTS`, `S2R7_CHAR_DIGESTS`, `S2C5_RAW_SEX_DIGESTS`, `S2R7F_BASE_PAYLOADS` and `S2R7F_R259_PAYLOADS` (the four IR digests did not move). With `PIPELINE_VERSION` and the nine-entry stamp set back to 0.5.0 every old digest is reproduced, so only the version stamp moved. In tests/test_docs_release.py: `EXPECTED_VERSION`, `V040_VERSION`, `README_STATUS`, `AGENTS_STATE_HEADING`, `AGENTS_STATE_PARAGRAPH`, the AGENTS roadmap item 2, the README limitation key, the release-wording pins, `ROADMAP_V050_STATUS` (v0.5.0 now reads shipped), the roadmap heading list (the v0.5.1 section is new), the status gate `R268.current_status_is_a_release_candidate` (it now reads 0.5.1, and its approved sentences name v0.5.1) and the controls that edit the AGENTS state. In tests/test_cli.py: the `--version` text. The method hash of docs/panel-curation.md did not move (the new bullet follows the Tables heading); the panel hash line of that document moved with the panel file.
- **Owner decisions of 2026-12-12 (recorded from the handoff).** (1) The note about the Python versions in docs/orchestrator-prompt.md is deferred and is not touched; it is mentioned at the release. (2) The TMP11 bound stays 54,000,000; this release verification changes only version stamps. (3) The host Git variables that make `ENV.history_scan_refuses_generically` fail when inherited are not changed here; filing the issue is an owner step after the release, because agents do not change remote state; it is mentioned at the release. (4) The cleanup list of the S2 stage is approved at the end of the run together with the lists of S1 and S3; nothing is deleted now.
- **Register (release verification r292).** No accepted-limits row is added.
- **Exact-tail and section-order pins (release verification r292).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact, and the section-order assertions of the earlier records move one place, because this record follows them: the S2 follow-ups record becomes second to last.

## v0.6.0 run: S0 run sheet (decisions log)

- **Scope.** The v0.6.0 run, "Readable report", is the v0.6.0 section of docs/roadmap.md: the template report says more about each finding and is easier to read, with no new panel entry and no new result kind. Six items: a detected-first section; trait direction; frequency context; explanation texts; citations moved to a reference list at the end of each section; and one self-contained HTML file written by `run`. Panel composition comes after this run and is not part of it.
- **Stages and risk tiers.** S0 report-content contract (HIGH); S1 data fields (HIGH); S2 curated texts (HIGH); S3 template and layout (STANDARD, HIGH if it changes a health sentence beyond the contract's list); S4 HTML report (STANDARD, built twice and compared); S5 release verification (STANDARD). A tier is never lowered.
- **Definition of done.** The six items are built to the approved contract, tested and independently reviewed stage by stage; every explanation text and both direction values have the owner's approval; the verification entry point and the schema pass are green at the final commit in a fresh clone with 0 new system-temp entries; mutants are rerun and survivors classified; every reviewer report passes the validator; accepted limits are approved and recorded; AL-049 is closed or reworded; this file records the run; the owner reports the private checkpoint.
- **Exclusions.** No change to which markers are read or how a call is made, to the wording ceiling of an existing contract, or to model narration. No change to scripts/guard.py, hooks/, .github/ or docs/security.md unless an approved ticket names the exact change. No APOE and no re-evaluation of excluded variants. Issues 8 and 29 stay open.
- **Owner decisions (2026-12-22).** O1: the direction of v0.6.0 is the readable report. O2: the six items above are the scope. O3: trait direction is stated in the report; this supersedes decision D-6 of the v0.3.0 plan and is meant to close AL-049. O4: explanations are one or two code-owned sentences per condition, measure or gene, each tied to a cited public source. O5: a local HTML report is added beside the Markdown report. O6: frequency wording is a range across the gnomAD population groups, not one overall figure; the report never infers the reader's ancestry and says nothing about which group applies. O7: the private checkpoint of v0.5.1 is done, outcome "ok" (commit 12c4079ee570511c9359a4d642d2aeaa2be87e2b).
- **Answers to the planning questions (2026-12-22).** Frequency sentences cover single-marker findings only; a pharmacogenomic gene result gets none in v0.6.0. One new frozen capture of gnomAD population-group frequencies is allowed for the curated public rsIDs of the shipped single-marker entries, and it is the only network use of the run. The package version, `__version__`, `PIPELINE_VERSION` and every `panel_version` move to 0.6.0 in S5 only; the findings schema version changes in S1. Ticket numbers continue the project's sequence.
- **Failure priorities, in order.** 1: a sentence that misstates a result (a wrong direction or frequency, a detected-first line for a finding that was not detected, absence that reads as reassurance). 2: wording that reads as advice, a diagnosis, a dose, a treatment change or a personal risk figure. 3: a number or claim with no cited field, or a weaker validator. 4: a privacy slip. 5: an unintended change to a shipped finding or sentence. 6: raw-file text reaching the HTML page as markup. 7: a gate that cannot fail.
- **Severity.** CRITICAL: the report states or implies something false about a result, or reads as advice or a personal risk figure; or private data leaves the machine, including an HTML file that loads from the network. HIGH: a claim or number with no cited field; a validator that accepts what it must reject; a weaker file mode or guard; raw-file text reaching the page as markup; an unintended change to a shipped finding or sentence. MEDIUM: a defect in behavior or verification that does not yet put a wrong statement in a report, including a gate that cannot fail (HIGH when it is the only check of a CRITICAL or HIGH risk); a tracked record that misstates behavior. LOW: clarity or maintenance, with no effect on results or checks.
- **Catch-up record.** Two pull requests of 2026-12-22 were made outside the build loop. Pull request 32 (commit 773183e) marked v0.5.1 as shipped and replaced the gate `R268.current_status_is_a_release_candidate` with `POST051.current_status_is_shipped`. Pull request 33 (commit add2900) added the v0.6.0 section to docs/roadmap.md and the gate `V060P.roadmap_planned_section`.
- **S1 plan decisions (2026-12-23).** D1: every finding of the first plan review is applied to the plan sheet, with each variant's identity checked again on the panel actually used. D2: S1 is built in two tickets, with the validator rule in place before any content is accepted. D3: S3 adds the two explanation rows of RD-82; S1 does not. D4: S1 creates the projection helper and its points before any pin moves. D5: the content list stores the hash of the capture manifest, which binds every capture file and the disjointness statement; S2 verifies the actual bytes; the value is null only for the empty list. D6: each added sentence of RD-82 is its own paragraph between two comment lines. D7: the source ids of the gwas, genereviews and medgen forms and the text id have fixed patterns. D8: a record that contradicts its entry stops the build, too little comparable data gives no field, missing historical evidence stops the build, and rs6025 and rs10741657 get no frequency record. D9: no command and no option supplies its own approved list. D10: this record is a bullet under the current heading, without a new section. D11, which settles NQ-1: the build's gnomAD input row names its dataset (INFO key DATASET, exome or genome), and an entry with a frequency record whose row names none stops the build. D12: the eight findings of the second plan review are binding additions to the plan sheet. D14: the bound of the live temp-size measurement (TMP11) is 60,000,000 bytes, pinned by the check `TMP11.peak_bound_moved_to_60_mb_by_owner_decision_d14`. D13: README.md names the new test module in its Testing section. D15: rule R13 checks that a marker's explanation text is registered to that marker. D17: the sentence check reads a period inside a dotted abbreviation as no sentence end. D16: the two older LOW problems that the S1b builder reported beside its work are recorded as known limits in S5 and are not fixed in this release. D18: the S1 record bullet is approved; a capital letter right after a dotted abbreviation still counts as a new sentence; the merge-map refusal covers content of a marker, not a gene-level explanation; a second model reviews S1b without seeing the first report. D19: the seven findings of the two S1b code reviews are fixed in one round. D20: three LOW findings beside that fix (an rsID written as a list ends the build in a TypeError; two test gaps) are recorded as known limits in S5. D21: the open MEDIUM finding G1 of the last S1 review (a gnomAD input row with a bare DATASET token beside a valued one is accepted) is fixed in the S2 build.
- **S2 decisions (2026-12-23 and 2026-12-24).** E1: a genome `sas` group of exactly ac 0, an 0 is left out of the frequency record, and any other genome `sas` value stops S2. E2: RD-26 item 5 is met by the gnomAD v2.1 news page of the capture; the record quotes its relatedness sentences, and that no person is in both sets is this project's inference. E3: GeneReviews and guideline pages count as tier P2 confirming sources for explanation texts. E4: eleven explanation texts are approved, each bound to its sha256 in table T10 of docs/panel-curation.md. E5: the directions `lower` for rs11591147 (allele T) and `higher` for rs10741657 (allele A) are approved. E6: rs1799807 gets no explanation text in v0.6.0, which is recorded as an accepted limit; S2 is built in two tickets, the data first and the texts second, and the data pins move in each; the text for 25-hydroxyvitamin D levels stands as written; DPYD, NUDT15 and ABCG2 share the text `gene-medicine-effect`, and no new source-id form is registered; the group counts get one source row, `gnomAD population groups`; this record moves the tail pin of this file; the entries without a frequency sentence get one accepted-limit row in S5. E7: a build of legacy-format targets does not read the content list or open the file; a release-format build reads it and still refuses a record that matches no entry. E8: the accepted-limit row for rs1799807 is written in S5.
- **S2 closing decisions (2026-12-24).** E14: the wording of the S2 record above is approved. E15: for the second S2 build ticket only, the stop for the live temp-size peak was 59,500,000 bytes in place of 58,000,000; the bound of the measurement was unchanged then. E16: the bound of the live temp-size measurement (TMP11) moves from 60,000,000 to 66,000,000 bytes, pinned by the check `TMP11.peak_bound_moved_to_66_mb_by_owner_decision_e16`. For the S2b fix ticket the orchestrator set the stop at 64,000,000 bytes. The S1 record above still names the check of D14, which no longer exists under that name.
- **S3 decisions (2026-12-24).** P1: the plan sheet is accepted with the five corrections of its second review. P2: the template refuses a detected single-marker finding without a chromosome. P3: the user guide states which reports have the list of detected results. P4: S3 is built in two tickets. P7: the S3 build tickets stop above 64,000,000 bytes of live temp-size peak, under the 66,000,000 byte bound. P8: two fixture lines of tests/test_report_readability.py take their report copy without the new content, with no change to an assertion. P9: a code review that stopped before its last extra check is accepted, and its findings are fixed. P10: a reserved field name followed by a line break in a reply that is not valid JSON is not discarded; this is a known limit.
- **S4 decisions (2026-12-25 and 2026-12-26).** F1: the document wording of the plan sheet is approved. F2: DESIGN.md stays unchanged until S5. F3: a failure after the page is in place, while another report file is written, is a known limit. F4: a file with no converter line shows n/a on the page. F5: `run` prints one added line that names report.html. F6: the S4 build tickets stop above 64,000,000 bytes of live temp-size peak, under the 66,000,000 byte bound. F7: the test edits E1 (narrowed), E2 and E3 of the plan sheet are authorized. F8: the existing defect that a model reply with a lone surrogate leaves an empty report.md is fixed in S5. F11: the plan sheet is accepted with the eight corrections of its second review. F16: the fix round covers every reproduced finding and each build's own test gaps; not fixed are the gnomAD link, which binds the chromosome only, and the self-check, which ignores white-space differences, both known limits, and the sentence about mode 0600 under `--force`, which is corrected in S5. F18: S4 was built twice from one plan sheet; the owner chose the second build (commit 2720fc3), and the other is kept and not merged. The chosen build links an address only when it is also among the finding's references. That is stricter than the plan sheet asks; no page of the fixtures differs, and the rule is kept.
- **S5 carry-over (2026-12-25 and 2026-12-26).** P11: the corrected wording of docs/getting-started.md is approved. P12: the S3 decision record is approved, its P10 sentence included. P13: two test edits are authorized for the second S3 build: the BCHE check of tests/test_report_content.py reads the marker lines, and the README check of tests/test_contracts.py looks for the reference tag. P14: the second S3 build moves the tail pin of V050P.loop_spec_part_p by the two S3 record bullets. P15: four print forms of model-written narration and the missing word-for-word check of the user guide are known limits. The accepted-limits rows AL-072 to AL-088 record: the findings without a frequency sentence (C2, C6, E6); the missing explanation of rs1799807 (E6, E8); identifiers that are not text (D16); the sentence count after a dotted abbreviation and the merge-map refusal (D18); the observations beside the S1 fix round (D20); the reply form that is not discarded (P10); the print forms and the user guide (P15); the page left after a failed write (F3); the gnomAD link, the self-check and the kept file modes under `--force` (F16); the write behavior of `narrate` and the checks of `run`, older than this release; the direction of trait associations (O3, E5); the report encoding (F8); and the warning setting under which `narrate` now stops. AL-086 supersedes AL-049. The answers to the release plan's questions: no code change for file modes or for the writer of `narrate`; the report writer is kept and the limit recorded; only the three release data files take the new version stamp, and the four example and input files stay 0.1.0; AL-086 is added; the rows are added; the S4 record, the DESIGN.md texts, the status sentences and the checkpoint paragraph are approved as corrected; the stop for the live temp-size peak is 64,000,000 bytes; S5 is built in three tickets; only the two version strings change in scripts/loop_mutations.py; the coverage check uses one invented raw file outside the repository. F8: a report text that cannot be stored stops `narrate` and `run` before any report file is opened (checks `unstorable_narrate_refuses` and `unstorable_run_refuses` in tests/test_report_html.py).

## v0.6.0 run: S5 release verification (decisions log)

- **Scope (release verification of v0.6.0).** S5 release verification: the version policy 0.6.0, the current documents and the whole-entry-point gates. It changes no schema file, no guard, no hook, no workflow, no contract document and no staged data file. The accepted-limits rows AL-086 and AL-087 are corrected (owner decisions G14 and G15); no row is added by the version step.
- **Version policy (owner answer Q8).** The package version, `__version__`, `PIPELINE_VERSION` and the `panel_version` of data/targets.release.json, data/targets.release-evidence.json and data/targets.release-panel.json move to 0.6.0 together, in this release verification and nowhere earlier; `python -m snp_insights --version` prints `snp-insights 0.6.0`. The other four data files that carry a stamp stay at 0.1.0. The two version strings of the S4 mutation list in scripts/loop_mutations.py follow (verification tooling, edited for those two strings only and never run).
- **Rebuild (same recipe as the v0.6.0 content data).** The targets file and the evidence file take the stamp line as their only edit. The panel is the offline rebuild of the test helper that `R255.the_three_files_reproduce_from_the_merge_and_the_rebuild` runs (the frozen inputs, the approved content list, the same flags and the same source labels); it differs from the panel of the content build in the `panel_version` line only. No change to tools/build_panel.py was needed.
- **Byte diff.** `git diff -U0` of data/ between the base 987e5f3 and the version commit 4486e69 shows exactly three changed lines: the `panel_version` line of each of the three release files (0.5.1 to 0.6.0). `V060RV.release_data_files_differ_only_in_the_panel_version_line` pins the whole bytes of the three files with only that line normalized, and `V060RV.run_outputs_of_every_fixture_differ_only_in_the_stamps` pins the five output files of the fifteen fixtures with only the named stamp and findings-hash slots replaced. Both gates were committed first and were green on the base.
- **Old version stamp put back (RD-81).** The historical digests that read their input through the projection of RD-85 are not edited: the projection helper of tests/test_report_content.py puts the stamp 0.5.1 back, and only that stamp. `V060RV.projection_puts_back_only_the_stamp_of_this_release` binds it.
- **Classification of "0.5.1".** Every count of this bullet is the result of one exact command, `git grep -n '0\.5\.1'`, run at a named commit that cannot move (lines are its output lines, files are the distinct paths it names). No count of the final commit is stated. The command finds 201 lines in 21 tracked files at the base commit 987e5f3, and 144 lines in 12 files at the version commit 4486e69. At the version commit no line is in a code, data or packaging file: the lines are history statements of AGENTS.md, README.md and the documents under docs/ (this file included), and old values and history checks in the tests.
- **Sentence coverage (V5-6).** A script outside the repository built the reports of the fifteen fixtures and of one invented raw file by the real command and compared every direction, frequency, explanation and detected-first sentence, the frequency caveat and the expected omissions in report.ir.json, report.md and report.html with the content list, the curation tables and the raw calls. It found no difference, and each of its rows has an example. No gate was added for it.
- **Pin moves (release verification of v0.6.0).** Version and status pins only, each moved byte pin with its old value kept and a check that the old value is reproduced with the stamp 0.5.1: the release file and build digests and the version literals of tests/test_release_panel.py, the raw-sex and payload digests of tests/test_contracts.py that hold the pipeline version, the version line of tests/test_cli.py, and the status, version and wording pins of tests/test_docs_release.py. `POST051.current_status_is_shipped` is replaced by `V060RV.current_status_is_a_release_candidate` on the same five documents, `V060P.roadmap_planned_section` by `V060RV.roadmap_release_candidate_section`, and `V060RV.release_sentences_read_as_approved` binds the other approved sentences. One fixture line of tests/test_report_content.py now states a fixed test stamp in its legacy document.
- **Register (release verification of v0.6.0).** No accepted-limits row is added by the version step. The fix that followed the review added AL-089.
- **Exact-tail and section-order pins (release verification of v0.6.0).** The exact-tail assertion of the loop-spec pin in tests/test_docs_release.py is extended by this section and stays exact.
- **After this record.** The owner runs the private checkpoint of docs/owner-checkpoint.md at the final commit and reports one line: the commit id, "report generated and inspected locally" and one outcome word. Push, pull request, merge and tag are owner steps.

## v0.7.0 run: S0 run sheet (decisions log)

- **Scope.** The v0.7.0 run, "Panel composition", is the v0.7.0 section of docs/roadmap.md: more of the common, well-supported findings that a reader expects, on the result kinds the report already has. Six items: the array manifest search; the ancestry-informative traits; VKORC1; the carrier rows blocked by a missing source; the other trait exclusions; and the medicine index.
- **Stages and risk tiers.** S0 contract (HIGH); S1 captures (STANDARD, HIGH if it changes a capture tool, a pack format or a license statement); S2 curation (HIGH); S3 panel and report (HIGH); S4 release verification (STANDARD). A change to a wording ceiling, to an existing validator rule, to the guard, or to file modes and paths raises a tier. A tier is never lowered.
- **Definition of done.** The six items are built to the approved contracts, tested and independently reviewed stage by stage; every included entry, every content text and the ancestry sentence have the owner's approval; every candidate row has a recorded disposition and reason; the verification entry point and the schema pass are green at the final commit in a fresh clone with 0 new system-temp entries; mutants are rerun and survivors classified; every reviewer report passes the validator; accepted limits are approved and recorded; this file records the run; the owner reports the private checkpoint.
- **Exclusions.** No new result kind; no APOE and no result read from several markers; no G6PD, CYP2B6, CYP2D6 or CYP3A5; no HFE rs1799945; no new disease association; no other raw-file kind; no report of changes between runs; no sequencing input; no polygenic score; no model-narration work; no change to how a call is made for a shipped entry. No change to scripts/guard.py, hooks/, .github/ or docs/security.md unless an approved ticket names the exact change. Issues 8 and 29 stay open.
- **Owner decisions (2026-12-29).** The rulings and their reasons are in docs/proposal-v0.7.0.md. O1: the default exclusion of ancestry-informative traits is lifted; the ten rows are candidates and still have to pass every other criterion. O2: `unknown-provisional` assayability stays acceptable for new entries. O3: one fixed sentence about ancestry for the section that holds the formerly excluded traits, not a caveat on each entry. O4: all ten rows are candidates, the pigmentation rows included. O5: the hereditary-cancer rows are ruled out and are not considered. O6: a VKORC1 claim may name warfarin under the existing drug sentence, with no dose and no combination with CYP2C9, by the `guideline-excerpt` route of PGX-3; warfarin is not named under CYP2C9. O7: CYP3A5 rs776746 is excluded outright. O8: HFE rs1799945 alone is ruled out; with one copy of the rs1800562 allele it is a conditional candidate for results read from several markers, after this run. O9: a planned roadmap section needs no pin move. O10: the direction of v0.7.0 is panel composition; multi-marker results, other raw-file kinds and a report of changes are not in this run.
- **Answers to the planning questions (2026-12-29).** Network use is limited to the S1 captures, from curated public sources, for curated public identifiers only, each with the owner's approval in its ticket. The package version, `__version__`, `PIPELINE_VERSION` and every `panel_version` move to 0.7.0 in S4 only; a findings schema version changes only if S0 finds that the medicine index needs a new field. The last paragraph of the v0.6.0 roadmap section is corrected as a recorded pin move. If the manifest search finds nothing, the run goes on with `unknown-provisional` assayability, records the finding, and keeps the palindromic exclusions. Ticket numbers continue the project's sequence. In S2 the builder curates by ticket and the owner approves every inclusion.
- **Failure priorities, in order.** 1: a result that is wrong for the reader (a wrong effect allele, strand or direction, an entry included below its evidence bar, or a medicine named without its route). 2: wording that reads as advice, a diagnosis, a dose, a treatment change or a personal risk figure, or that infers the reader's ancestry. 3: a number or claim with no cited field, or a weaker validator. 4: a privacy slip. 5: an unintended change to a shipped finding or sentence. 6: a license breach in a tracked file. 7: a gate that cannot fail.
- **Severity.** CRITICAL: the report states or implies something false about a result, or reads as advice, a dose, a diagnosis, a personal risk figure or an ancestry inference; or private data leaves the machine. HIGH: a claim or number with no cited field; a validator that accepts what it must reject; a weaker file mode or guard; an unintended change to a shipped finding or sentence; a license breach in a tracked file. MEDIUM: a defect in behavior or verification that does not yet put a wrong statement in a report, including a gate that cannot fail (HIGH when it is the only check of a CRITICAL or HIGH risk); a tracked record that misstates behavior. LOW: clarity or maintenance, with no effect on results or checks.
- **Catch-up record.** One pull request of 2026-12-29 was made outside the build loop. Pull request 37 (commit 8dd2e5baa3daacadaebeb4436dec426260991ae3) added the planned v0.7.0 section of docs/roadmap.md, the gate `PLAN.roadmap_planned_sections_need_no_pin_move` (which loosened the roadmap heading and Later checks), the paragraph "Guideline without recommendation rows" of PGX-3 with its gate `V070S0.pgx3_records_the_guideline_excerpt_route`, a move of the hash pin of docs/pharmacogenomics.md in tests/test_report_content.py, and the two proposal documents.
- **Pin moves (S0 run record of v0.7.0).** The last paragraph of the v0.6.0 section of docs/roadmap.md now states the direction as panel composition; `POST060.roadmap_shipped_section` pins that paragraph whole, where it pinned its closing sentence. The exact-tail, file-end and section-order pins of docs/loop-spec.md in tests/test_docs_release.py move past this record and stay exact.
- **S0 contract (v0.7.0).** The contract amendments are criterion 8 of docs/panel-curation.md; PGX-1, PGX-2, PGX-3, PGX-5, PGX-13 and PGX-21 of docs/pharmacogenomics.md; and section 12 (RD-86 to RD-97) of docs/report-content.md. No code, data file or schema changes. Owner decisions of 2026-12-29 on the S0 reviews: D2, the medicine index lists only the medicines that a gene result prints by name; D3, a VKORC1 scope caveat that names no medicine, in the gene section only; D4, code adds the ancestry caveat, and that model-written trait prose in an accepted full-mode or skeleton report can imply ancestry is an accepted limit; D5, that a standalone check cannot detect an index removed by hand is an accepted limit; D6, that a gene claim can name a medicine whose CPIC pair it does not cite is an accepted limit, not fixed in this run; E1, the S1 capture records a reviewed excerpt assertion (publication id and excerpt hash, medicine, marker, source reference sequence and position, allele or a cited unambiguous alias), and S2 and S3 reconcile it and the CPIC definition independently to the same dbSNP GRCh37 placement and forward letter, with no publication text in a tracked file; E2, the index copies medicine names as the gene claim prints them, and that a hand-edited findings file can make a gene claim, and so the index, print another gene's medicine is an accepted limit (HIGH), not fixed in this run; E3, the index does not carry the `prompt_scope` caveat, which stays in the gene section; E4, an accepted full-mode report has no medicine index, and the Medicine index row of docs/roadmap.md says so. Model narration is unchanged apart from where code places its own caveats. The included-row bounds (carrier 8, trait 7) do not change in S0; if the S2 roster would cross either, the owner's decision on the bound or the roster is recorded before the merge. F01: if the S1 search finds a public array manifest, no report wording changes until a separate reviewed amendment of the report-content contract is approved. Pin moves: the method hash of docs/panel-curation.md, the hash of docs/pharmacogenomics.md, the clause range and the snapshot label of the report-content gates, the register pins, and the S0 lines of this file.
- **Unrecorded pull request.** Pull request 36 (commit be0dc7ffeefb5836defef8eb9b8aab59e9b35864, "mark v0.6.0 as shipped") was made outside the build loop and had no record.
- **Deferred to S3 planning.** S0 code review finding S0-R432-F01: a listed trait whose approved population-evidence record names another allele is printed without the ancestry sentence of RD-86, and no clause refuses it. The S3 plan decides the refusal and where the records are held, and is reviewed. Pin moves: the opening of section 12 of docs/report-content.md and each of its clauses are held with their Markdown whitespace, with RD-75 among the clauses that the section changes and its extension in RD-94; `V070S0.report_content_preamble_unchanged` holds the text before section 1; the record pins of this file in tests/test_docs_release.py move past this bullet and stay exact.
- **S1 captures (v0.7.0).** Public sources only; no code, data file, schema or report sentence changes. Packs are kept off the repository; times are UTC. v0.7.0-manifest (16 files, manifest sha256 d37a43c6f5ad69c26550f1a45c0119e9215a237814d2f3573cacff88af5f3b93; 2026-12-31). v0.7.0-cpic (164 files, manifest sha256 0b03c637ccfce96a10dbacd95cee309d4664149f72790f7a2bdb9b8a5a2851ac; captured 2026-12-30 as 166 files, manifest sha256 f19808d1310a809b4933c3204565b94e0c8c8b054eefbeb2702361fe813f73e0). v0.7.0-cpic-supp (3 files, manifest sha256 5d646f70506c041a4c740f148bc26d8a46d915c1c262cce6127a563a7c68676c; metadata only; 2026-12-30). v0.7.0-carrier (433 files, manifest sha256 85fcd0e7ed75e0603e6871198287936dc56eacccee5b1470dbf5e6e005a05176; 2026-12-30; captured as 431 files, manifest sha256 79b7e681b34f0086bafa70459eabe9399fdf0463bfac3e706882ae6388e03cb7; one or more dispositions corrected after review). v0.7.0-trait (653 files, manifest sha256 b34dfde933a31394eb8e0d3955126e2fe0465e3e465c50bdc5f75130a974d162; 2026-12-30). v0.7.0-nongwas (903 files, manifest sha256 fa963197dbf16959b05a973ee7656ee78e0425eff79f90f71c900661a9e8e5e8; 2026-12-31). v0.7.0-frequency (135 files, manifest.json sha256 6f9bea7a8de509a2a447728a770e12131f2e2285d52dce812d8a19b324a5adc1; new requests 2026-12-30), the successor of the unchanged v0.6.0 frequency capture (manifest.json sha256 931cddbb0f5ebaeefb4c63cb7b59444ec8013b4a3bb5276c486f513ccaf214c8); the tracked list entry does not change in S1. Manifest search: for marker inventory and for forward reporting of every probe, the vendor pages, the array maker and the public repositories are inconclusive; the owner's web queries found no chip name or marker list and say nothing on strand. Vendor and array-maker pages were not opened because their terms on AI tools were not confirmed. None found in the searched sources (repository searches on 2026-12-31 UTC; owner web queries reported on 2026-12-30); no wording or exclusion changes. VKORC1: inconclusive. No reference sequence accession was found in either guideline publication (the owner checked the supplements), so the guideline-excerpt route derives nothing. One publisher's terms restrict processing by AI tools, so its copies, the excerpt and two copies of the same articles from another host were removed by owner decision; hashes stay in the pack's removal record. Not held: full text or supplements of any trait publication (the source's server failed on every request); PubMed records for the GWAS-route publications (server errors); ClinPGx annotations (terms page not readable); 11 MedlinePlus gene pages (not found). Licenses read at capture: CPIC and ClinGen CC0 1.0; gnomAD CC0 1.0 for primary data; MedlinePlus Genetics gene summaries public domain; NCBI data under NCBI policies; GWAS Catalog under EMBL-EBI terms; GeneReviews noncommercial unmodified copies, private only; other publications metadata only or private only, no text tracked. Owner decision of 2026-12-30 on finding AF-2: the clause "and other medicines in the same guideline" can state a shared guideline that does not hold for the result it is printed on; severity HIGH; it is fixed in S3 with a reviewed contract amendment of PGX-16 of docs/pharmacogenomics.md and RD-89 of docs/report-content.md that shortens the clause to "and other medicines". S1 changes no sentence.
