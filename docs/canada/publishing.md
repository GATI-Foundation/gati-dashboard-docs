# Schema, Publishing & Refresh

<span class="env kaggle">Dashboard repo · data/canada</span>

## Schema

The private files in `data-private/canada/` use the Germany column order, so the dashboard code reads both countries the same way. Eight Canada columns follow at the end.

| Canada column | Content |
|---|---|
| `NOC_2021` | Source NOC 2021 code |
| `NOC_2016` | NOC 2016 code used for ISCO-08 (from the source, or from NOC 2021) |
| `Vacancy_Count` | Vacancies stated on the posting |
| `Salary_Min_Monthly_CAD` | Lower pay bound per month, CAD |
| `Salary_Max_Monthly_CAD` | Upper pay bound per month, CAD |
| `Official_Language` | English, French, English or French, Bilingual |
| `Education` | Education level asked |
| `Experience` | Experience asked |

`build-public-data.mjs` turns the private files into the public ones in `data/canada/`, the same way as for Germany. It drops `Company_Name` (always empty for Canada), `Description`, `Requirements`, `Benefits`, `Job_URL` and the free-text `Salary`, hashes the posting ID into `Posting_Key`, and keeps the Canada columns listed above.

## Dashboard settings

Canada is set in `COUNTRIES` in `assets/js/sectors.js`.

| Setting | Value | Effect |
|---|---|---|
| `source` | Job Bank (Employment and Social Development Canada) | Shown in every dashboard header, data note and footer |
| `scopes` | The four lists in [Classify & Standardise](classification.md#sector) | Replace Germany's sector scopes |
| `scopeLabels` | Short labels | Shown on the sector cards. The data notes list every group |
| `employerCategoryOptional` | true | Postings with no employer industry are counted, not removed |
| `staticTabs` | About & Methods (`content/canada-about.html`) | The only extra tab. BA Indicators, Visa & Language, Skills and Validation are Germany only |
| `collectedText`, `repeatNote` | Text about the monthly files | Replace the Germany collection wording in the data notes |

The Canada page shows the vacancy total and the posting period in the overview, in place of the agency share. Job Bank flags placement agencies only on its own postings, so an agency share over all postings would read too low. The data notes give the agency share only over the postings where the source says who placed them.

### Validation tab

The Germany Validation tab compares postings with BA statistics and EURES, which cover Europe only. It is not shown for Canada. A Canadian comparison will be added later as its own tab.

### Indicative mark

Every Canada sector has fewer than 50,000 counted postings, the threshold GATI set for valid sector figures, so each Canada dashboard carries the "Indicative" mark. The threshold was set for Germany's BA listings, which stay open for months. Two months of Job Bank postings are a different measure, and the threshold may be reviewed for Canada.

## Refreshing with a new month

ESDC adds a new file each month on the dataset page.

1. Download the English "All job postings" files for the months wanted from [open.canada.ca](https://open.canada.ca/data/en/dataset/ea639e28-c0fc-48bf-b5dd-b8899bd43072). Keep them as published (UTF-16, tab-separated).
2. Run the pipeline with every month to include. Postings are deduplicated on the posting ID across files.

    ```bash
    python3 scripts/canada_jobbank_pipeline.py \
        job-bank-open-data-all-job-postings-en-oct2026.csv \
        job-bank-open-data-all-job-postings-en-nov2026.csv \
        --ref ref_cache --out data-private/canada
    ```

    The run takes under a minute and writes the four sector files and `pipeline-summary.json`, which holds the counts by step, the ISCO route counts and the NAICS to ISIC mapping used.
3. Check `pipeline-summary.json`: the number of postings with no occupation code, and any NAICS label with a low share.
4. Build the public files and the overview.

    ```bash
    node scripts/build-public-data.mjs canada
    node scripts/build-overview.mjs canada
    ```

5. Update the figures in `content/canada-about.html` and the period in `canada.html`.
6. Open the Canada page and each sector dashboard locally (`python3 -m http.server`) and check that every tab loads.
7. Commit on a branch and open a pull request into `main`.

If ESDC changes a column name, the script stops with the missing column named. If Statistics Canada moves a reference table, download it by hand into the `--ref` folder under the file name given in [Classify & Standardise](classification.md#reference-tables).
