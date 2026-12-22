# Job Bank Data Pipeline

<span class="env kaggle">Python · any machine with internet</span>

The Canada pages of the Labour Demand Dashboard read job postings from **Job Bank**, the Government of Canada's national job board, run by Employment and Social Development Canada (ESDC). ESDC publishes every month's postings as open data. This section documents how those files are turned into the same four sector files as Germany and published to the dashboard at [beta-job-demand-version.vercel.app](https://beta-job-demand-version.vercel.app/canada.html).

The whole process is one Python script, [`canada_jobbank_pipeline.py`](canada_jobbank_pipeline.py), plus the dashboard repo's build scripts. It needs no API keys and no AI calls. Every step is a rule or an official Statistics Canada table, so a rerun on the same files gives the same result.

## Source

| Item | Detail |
|---|---|
| Dataset | Job Bank open data, "All job postings", English monthly files |
| Publisher | Employment and Social Development Canada |
| Address | [open.canada.ca, dataset ea639e28-c0fc-48bf-b5dd-b8899bd43072](https://open.canada.ca/data/en/dataset/ea639e28-c0fc-48bf-b5dd-b8899bd43072) |
| Licence | Open Government Licence, Canada |
| Months used | October 2026 and November 2026 |
| File format | UTF-16 text, tab-separated, 65 columns, one row per posting |

Each monthly file lists the postings first published in that month. The October file holds 59,130 postings (first posted 1 to 31 October) and the November file 58,935 (1 to 30 November). The two files share no posting ID, so together they give 118,065 postings and 224,890 stated vacancies.

## What the source has and does not have

| Field | In the source | Notes |
|---|---|---|
| Occupation | NOC 2016 (4 digits) and NOC 2021 (5 digits) | 2,497 postings lack NOC 2016, and 915 of those lack both codes |
| Location | Province or territory, city, postal code | Complete for every posting in the four sectors |
| Employer name | No | Not published |
| Employer industry | NAICS sector or subsector | Only for postings entered on Job Bank itself |
| Posting text | No | Job title, original job title and coded job facts only |
| Vacancies | Number per posting | Kept in `Vacancy_Count` |
| Pay | Minimum, maximum and period, in CAD | Hour, day, week, two weeks, month or year |
| Job facts | Employment type, telework, education, experience, official language | Missing for partner board postings |
| Placement agency | Yes or No | Only for Job Bank's own postings (102 Yes in October) |

About 63% of all postings carry an external indicator of 1. These are postings Job Bank takes in from partner job boards. For them the industry, placement agency flag, education, experience, hours and benefit fields are all empty. This is the main limit of the source, and it decides how the employer sector is handled (see [Classify & Standardise](classification.md#employer-sector)).

## How it differs from the Germany pipeline

| | Germany (BA) | Canada (Job Bank) |
|---|---|---|
| Collection | BA Jobsuche API, every posting open on one day | Monthly open data files, every posting first published in the month |
| Occupation code | KldB 2010 on each posting, BA crosswalk to ISCO-08 | NOC 2016 on each posting, Statistics Canada concordance to ISCO-08 |
| Employer sector | BA agency flags, employer-name rules, BA industry filter | NAICS from the source where given, Statistics Canada concordance to ISIC Rev.4 |
| Unclear employer sector | Posting left out of every count | Posting counted as "Not specified" |
| Sector files | One BA query per sector, so a posting can sit in two sectors | Cut from one national file, so each posting sits in one sector |
| Translation | German titles to English | Not needed. French titles stay as written |
| Full text | Sample of 1,500 postings per sector | None in the source |
| Validation tab | BA statistics and EURES | Not shown yet |

## End-to-end flow

```mermaid
flowchart TD
    A[Job Bank monthly files<br/><i>open.canada.ca</i>] --> B
    R[Statistics Canada tables<br/>NOC 2011 to ISCO-08,<br/>NOC 2016 to NOC 2021,<br/>NAICS 2022 to ISIC Rev.4] --> C
    subgraph P["canada_jobbank_pipeline.py"]
        B[Read UTF-16 files,<br/>one row per posting] --> C[Occupation: NOC to ISCO-08]
        C --> D[Sector: one of four,<br/>or outside]
        D --> E[Employer industry,<br/>salary, dates, job facts]
        E --> F[Export: Germany schema<br/>plus Canada columns]
    end
    F --> X[data-private/canada/sector.csv<br/><i>full file, never committed</i>]
    subgraph Q["Dashboard repo build scripts"]
        Y[build-public-data: hash keys,<br/>drop text columns] --> Z[build-overview canada]
    end
    X --> Y
    Z --> S[(data/canada/sector.csv<br/><b>live dashboard</b>)]
    style A fill:#f4b40033,stroke:#C98A0B
    style X fill:#0F5B5A22,stroke:#0F5B5A
    style S fill:#C98A0B33,stroke:#C98A0B
```

## Result for October and November 2026

| | Postings | Vacancies stated |
|---|---|---|
| Healthcare | 11,156 | 15,912 |
| Hospitality | 13,404 | 21,524 |
| Construction | 12,919 | 23,044 |
| Logistics & Transport | 8,069 | 15,672 |
| **Four sectors** | **45,548** | **76,152** |
| Outside the four sectors | 71,602 | |
| No occupation code | 915 | |

Every posting in the four sectors has an ISCO-08 unit group and a province or territory. The rest of this section covers [occupation, sector and employer coding](classification.md) and [the published schema, the dashboard and the monthly refresh](publishing.md).
