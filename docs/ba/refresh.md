# Refreshing the Data

<span class="env kaggle">Runbook · about 1 to 2 hours end to end</span>

A refresh replaces the dashboard feed with a new collection. The pipeline steps read their inputs from disk, so a run that stops can resume at the step that failed.

## Before you start

- Python 3.10+ with `pandas`, `numpy`, `requests`, `openpyxl`. For title translation also `ctranslate2`, `transformers`, `sentencepiece` and CPU `torch`.
- Internet access to `rest.arbeitsagentur.de`, `statistik.arbeitsagentur.de` and `huggingface.co`.
- A clone of [GATI-Foundation/beta-job-demand-version](https://github.com/GATI-Foundation/beta-job-demand-version), with the current private files in `data-private/germany/`.
- The previous run's `cache/` folder (title translations and the converted model), so that only new titles are translated.

The script is controlled by environment variables, so nothing in it needs editing for a routine refresh:

| Variable | Meaning |
|---|---|
| `BA_OUT` | Output folder (default `ba_build`) |
| `BA_RUN` | JSON switching steps on or off, for example `{"collect": true, "branche": true, "classify": false}` |
| `BA_FORCE=1` | Redo collect, industry pass and full text even if their files exist |
| `BA_DETAIL_N` | Full-text sample size per sector (default 1,500) |
| `BA_TRANSLATE_MAX` | Most new titles to translate (most frequent first) |

## Run order

```bash
export BA_OUT=$PWD/ba_build
off='"reference":false,"official":false,"hard_to_fill":false,"collect":false,"branche":false,"classify":false,"details":false,"translate":false,"export":false,"salary":false,"compare":false,"content":false,"validate":false'
run() { BA_RUN="{$off,$1}" python3 -u ba_kaggle_pipeline.py; }

run '"reference":true,"official":true,"hard_to_fill":true'   # 1. reference tables, official stats (minutes)
BA_FORCE=1 run '"collect":true,"branche":true'               # 2. collection and industry pass (about 20 min)
BA_FORCE=1 run '"classify":true,"details":true'              # 3. classify, full-text sample (about 15 min)
BA_TRANSLATE_MAX=40000 run '"translate":true'                # 4. new titles only (minutes to 20 min)
run '"export":true,"validate":true'                          # 5. dashboard CSVs and checks
```

The later keys in `BA_RUN` override the "off" defaults, so each line runs only the steps it names.

## Checks before shipping

The validation step (cell 15) must print `VALIDATION: all checks passed`. It checks that:

- the first 23 columns match the dashboard schema exactly
- every ISCO code is in BA's official list, and ISCO-3 matches ISCO-4
- every state name is one of the 16 states (or Abroad)
- no `Job_ID` repeats
- the official allocation weights add up to 1 for each skilled KldB code

It also prints, per sector, the share of reported postings collected, the share with an ISCO code and the share with a known state. Look for collection at 99% or above, ISCO coded at 100% and state known at about 99%.

Also compare the new files with the previous feed before publishing:

| Check | Why |
|---|---|
| Same 45-column header as the previous file | The dashboard reads columns by name |
| Every 5-digit KldB code carries BA's primary ISCO link | Confirms the crosswalk lookup |
| Skill level matches the 5th KldB digit, `In_ISCO_Scope` matches the scope lists | Catches config drift |
| Postings per sector, agency share, salary share, Low-confidence share against the last run | Large jumps need an explanation before they go live |
| One employer with hundreds of postings on one day | Bulk uploads distort sector figures (see [Known limitations](#known-limitations)) |

## Publish to the dashboard

1. **Keep the old feed.** Rename the current files rather than overwriting them, in both places:
    ```bash
    for s in healthcare hospitality construction logistics; do
      mv data-private/germany/$s.csv data-private/germany/$s-may-to-nov-2026.csv
      git mv data/germany/$s.csv data/germany/$s-may-to-nov-2026.csv
    done
    ```
    Use the period the old files cover in the name. The dashboard only loads `<sector>.csv`, so renamed files stay in the repo without being shown.
2. **Copy** `ba_build/dashboard/data/germany/<sector>.csv` into `data-private/germany/`.
3. **Build** the public and derived files:
    ```bash
    npm run build:data && npm run build:overview && npm run build:skills && npm run build:ba-monthly
    ```
4. **Update the text** that states the collection: the date on `germany.html` and the intro of each `content/<sector>-ba-about.html` (date, postings shown, postings abroad).
5. **Bump the version** query strings on the data files that changed (`overview.json`, `<sector>-skills.json`, `ba-labour-market.json`). Vercel revalidates every file, so this is a safeguard rather than a requirement.
6. **Open a pull request** against `main`. Vercel deploys only from `main`. Base new branches on `main`, not on another open branch, or the merge may land in that branch instead.

## Official statistics calendar

| Dataset | Published | Action |
|---|---|---|
| Monthly *Arbeitsmarkt nach Berufen* | Early each month, for the month before | `build-ba-monthly.py` with the new month |
| Vacancy analysis by occupation | Monthly | Change `REFERENCE_MONTH` only to re-base the hard-to-fill flag |
| Shortage analysis (Engpassanalyse) | Once a year, around May | Change `ENGPASS_YEAR` |
| Approvals (Zustimmungen) | Once a year | `build-official.py` with the new file |

## Known limitations

- **Snapshot.** Each collection holds what was open on one day. Weekly counts rise towards the collection date because older postings have already been filled.
- **Text figures are sample figures.** Language, visa, relocation and skills come from a sample of 1,500 postings per sector, of which 1,315 to 1,459 were in Germany in December 2026 (the sample is drawn before postings abroad are dropped).
- **Bulk uploads.** One agency can post thousands of near-identical vacancies in a day. On 29 September 2026 Sanovetis GmbH posted 9,037 doctor vacancies, which raised the doctor share and the salary median in the November healthcare data. Most had expired by December.
- **Agency flag in the November 2026 files.** Before December 2026 the employer-type split only ran on occupational fields with more than 10,000 postings. Postings in smaller fields (about 18% of the collection) had no agency flag, which understated the agency share and left those postings out of the full-text sample. The December 2026 collection and later runs apply the split to every field. The renamed `*-may-to-nov-2026.csv` files still have the gap.
- **Modal ISCO fallback.** About 0.15% of postings have no BA occupation code and take the most common ISCO code of their field, with no skill level.
- **Rare titles stay partly German.** Titles beyond the translation limit get the glossary only.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| HTTP 429 from statistik.arbeitsagentur.de | Rate limit. Wait a minute and retry. Downloads are cached, so a retry does not repeat finished files |
| HTTP 404 for the newest monthly workbook | Not published yet. The previous month is still the latest |
| `KldB3 groups without a Jobsuche label` | BA renamed an occupational field label. Check the facet list and the fuzzy matching in `berufsfeld_names()` |
| Collection share well below 99% | A split stopped being exhaustive. Read the `gaps` list in `ba_postings_<sector>_collection_log.json` |
| Translation fails loading `pytorch_model.bin` | Convert from the safetensors revision (see [Full Text & Titles](text-and-titles.md#title-translation)) |
| Skills tab shows the wrong occupations or nothing | The skills JSON is from an older collection. Run `npm run build:skills` |
| Dashboard unchanged after merging | Check that the PR targeted `main` and that the Vercel deployment finished |
