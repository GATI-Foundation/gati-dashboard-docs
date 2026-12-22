# Schema, Publishing & Refresh

<span class="env kaggle">Dashboard repo · data/taiwan</span>

## Schema

The private files in `data-private/taiwan/` use the Germany column order, so the dashboard code reads every country the same way. Nine Taiwan columns follow at the end.

| Taiwan column | Content |
|---|---|
| `TW_Common_Occupation` | Taiwanjobs common occupation code and name |
| `TW_SOC_6` | Taiwan Standard Occupational Classification (6th revision) unit group and name |
| `Vacancy_Count` | Number of people to hire |
| `Salary_Min_Monthly_TWD` | Lower pay bound per month, TWD |
| `Salary_Max_Monthly_TWD` | Upper pay bound per month, TWD |
| `Salary_Type` | Pay type as given (monthly, hourly, daily, piece rate, by qualification) |
| `Application_Deadline` | Deadline date, or "Until filled" |
| `Education` | Minimum education |
| `Experience` | Experience asked |

`build-public-data.mjs` turns the private files into the public ones in `data/taiwan/`, the same way as for the other countries. It drops `Company_Name`, `Description` (the full job text), `Requirements`, `Benefits`, `Job_URL` and the free-text `Salary`. It hashes the posting ID into `Posting_Key` and the employer name into `Employer_Key`, so distinct employers can be counted without publishing any name. The names of private individuals hiring for their household are dropped with the rest. The Taiwan columns listed above are kept.

## Dashboard settings

Taiwan is set in `COUNTRIES` in `assets/js/sectors.js`.

| Setting | Value | Effect |
|---|---|---|
| `source` | Taiwanjobs (Workforce Development Agency, Ministry of Labor) | Shown in every dashboard header, data note and footer |
| `scopes`, `scopeLabels` | The four lists in [Classify & Standardise](classification.md#sector) | Replace Germany's sector scopes |
| `employerCategoryOptional` | true | Postings with no employer industry are counted, not removed |
| `employerNote`, `agencyNote` | Text on the name rules | Explain the employer industry and agency shares in the data notes |
| `weekWindow` | 26 | The weekly chart covers the last 26 weeks. Older postings still count in every total |
| `updatedDates` | true | The data notes say "last updated" instead of "posted", because the source gives update dates |
| `staticTabs` | About & Methods (`content/taiwan-about.html`) | The only extra tab. BA Indicators, Visa & Language, Skills and Validation are Germany only |
| `collectedText`, `repeatNote` | Text about the export | Replace the Germany collection wording in the data notes |

The Taiwan page overview shows the vacancy total in place of the agency share, and the export date in place of a posting period.

### Validation tab

The Germany Validation tab compares postings with BA statistics and EURES, which cover Europe only. It is not shown for Taiwan. A Taiwanese comparison will be added later as its own tab.

### Indicative mark

Every Taiwan sector has fewer than 50,000 counted postings, the threshold GATI set for valid sector figures, so each Taiwan dashboard carries the "Indicative" mark. The threshold was set for Germany's BA listings.

## Refreshing with a new export

1. Build a new export of the live list from the interface, one query per city (`CITY=01` and so on, codes in the interface document) with `COUNT=1000` and `T=CSV` or the default XML. Where a city returns 1,000 postings, split it by 3-digit postcode (`zipno`) or by common occupation group (`jobno=01` to `22`) until every query returns fewer than 1,000. Remove repeated `URL_QUERY` values and save as JSON, one object per posting with the 19 field names, named with the export date (`taiwan_jobs_YYYY-MM-DD.json`).
2. Run the pipeline.

    ```bash
    python3 scripts/taiwan_jobs_pipeline.py taiwan_jobs_2026-12-22.json \
        --ref ref_cache --out data-private/taiwan
    ```

    The first run downloads the reference tables and the Jobooks pages. Later runs take a few seconds. It writes the four sector files and `pipeline-summary.json`, with the counts by step, the ISCO route counts and the employer categories.
3. Check `pipeline-summary.json`: the number of postings whose common occupation code has no match. A new code on Taiwanjobs appears here until Jobooks lists it. Delete the saved Jobooks pages to read them again.
4. Build the public files and the overview.

    ```bash
    node scripts/build-public-data.mjs taiwan
    node scripts/build-overview.mjs taiwan
    ```

5. Update the figures in `content/taiwan-about.html`, the export date in `taiwan.html` and `collectedText` in `sectors.js`.
6. Open the Taiwan page and each sector dashboard locally (`python3 -m http.server`) and check that every tab loads.
7. Commit on a branch and open a pull request into `main`.
