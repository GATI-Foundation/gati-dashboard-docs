# Official Statistics

<span class="env kaggle">Cells 4 and 5 · dashboard repo build scripts</span>

The postings show what employers advertise. BA's official statistics show what is registered with the employment agencies, how long vacancies take to fill and where shortages are. The dashboard uses them in three places: the hard-to-fill flag on each posting, the BA Indicators tab, and the Validation tab.

All files are downloaded from [statistik.arbeitsagentur.de](https://statistik.arbeitsagentur.de) and cached. They are public and free to reuse with the attribution "Statistik der Bundesagentur für Arbeit".

## Registered vacancies by occupation

**Script:** cell 4 of the pipeline · **Output:** `standardized/ba_official_vacancies_standardized.csv`

Source: the monthly workbook *Arbeitsmarkt nach Berufen (KldB 2010)*, one sheet per state. The pipeline reads May and June 2026 (count date 15 June), the months that match the StepStone scrape.

| Sheets | Content | Level of detail |
|---|---|---|
| 2.5 to 2.20 | Skilled levels (BA excludes helpers here) | KldB 5-digit |
| 1.5 to 1.20 | All skill levels, used for the helper rows | KldB 3-digit |

Columns read per occupation: unemployed, jobseekers, registered vacancy stock and vacancies registered over the last 12 months, each with the value a year earlier.

**Mapping to ISCO-08.** Counts are allocated to ISCO codes with the crosswalk:

- **Skilled rows** (KldB 5-digit): split equally across the ISCO codes the KldB code links to. The primary link is flagged so it can be used alone instead.
- **Helper rows** (KldB 3-digit only): spread equally over the helper KldB codes of that group (5th digit 1), each then split across its ISCO links.

The validation step checks that the weights for each skilled KldB code add up to 1.

## Hard-to-fill flag

**Script:** cell 5 · **Output:** `standardized/ba_hard_to_fill_isco4.csv`

Two official sources, both mapped to ISCO-08 4-digit:

| Source | Measure | Level |
|---|---|---|
| BA vacancy analysis, June 2026 (sheet 4.2) | Share of vacancies open over 3 months, completed vacancy duration in days, unemployed per 100 vacancies | KldB 3-digit, rolling 12 months, skilled levels, excluding temp agencies |
| BA shortage analysis (Engpassanalyse) 2025 | Shortage score (0 to 3), median vacancy duration, jobseekers per vacancy | KldB 4-digit by skill level |

Each ISCO code takes the average over its KldB codes, weighted by their June 2026 vacancy stock, so large occupations dominate. Values are rounded to one decimal like BA's own tables.

An ISCO code is flagged **hard to fill** when either condition holds on the rounded values:

- 60% or more of its vacancies have been open over 3 months, or
- its shortage score is 2.0 or higher (BA's own shortage threshold).

Because the thresholds apply to the published values, an occupation BA shows with a score of 2.0 is always flagged. The flag describes the occupation nationally. Every posting with that ISCO code carries it.

## BA Indicators and Validation tabs

**Scripts (dashboard repo):** `scripts/build-official.py`, `scripts/build-ba-monthly.py` · **Outputs:** `data/official/ba-official-2025.json`, `data/official/ba-labour-market.json`

| Dataset | Source file | Used for |
|---|---|---|
| Shortage by state | Fachkräfteengpassanalyse 2025, state results | Validation: occupations in shortage (score 2.0 or more) and under watch (1.5 to 1.9) per state |
| Approvals for non-EU workers | BA Zustimmungen 2025: sheet 1 by state, sheet 7 by industry (WZ 2008), sheet 8 by KldB 3-digit | Validation: where BA approved foreign hires, against where postings are |
| Monthly labour market | *Arbeitsmarkt nach Berufen*, Germany and the 16 states, last 12 months | The interactive BA labour-market embed: unemployed, jobseekers, vacancy stock and 12-month inflow by occupation, region and skill level |

Notes on reading these files:

- In the state shortage tables BA combines nursing (813) and elderly care (821) as "Pfl". The build script maps both codes to that row.
- The approvals total for Germany includes about 1,450 approvals with no state, so state shares are computed on the sum of the states.
- The monthly file appears early in the following month. When the newest month returns HTTP 404, the previous month is still the latest.

!!! note "Match score"
    The Validation tab compares the occupation mix of the postings with the official vacancy mix: 100 × (1 − dissimilarity index), plus the Spearman rank correlation where there are at least 5 categories. A score near 100 means the postings and the official register name the same occupations in the same proportions.

## Not used: RegioHub badata

The [RegioHub badata](https://regiohub.github.io/badata/) R package offers district-level BA series from 2012 to 2025. It comes from a custom data order rather than BA's public statistics, so the dashboard does not use it.
