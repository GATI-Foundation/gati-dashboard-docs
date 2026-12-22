# Taiwanjobs Data Pipeline

<span class="env kaggle">Python · any machine with internet</span>

The Taiwan pages of the Labour Demand Dashboard read job postings from **Taiwanjobs** (台灣就業通), the public job board of the Workforce Development Agency, Ministry of Labor. The agency publishes the board's live vacancy list as open data. This section documents how an export of that list is turned into the same four sector files as Germany and Canada and published to the dashboard at [beta-job-demand-version.vercel.app](https://beta-job-demand-version.vercel.app/taiwan.html).

The whole process is one Python script, [`taiwan_jobs_pipeline.py`](taiwan_jobs_pipeline.py), plus the dashboard repo's build scripts. It needs no API keys and no AI calls. Every step is a rule or an official Taiwan or ILO table, so a rerun on the same export gives the same result.

## Source

| Item | Detail |
|---|---|
| Dataset | Taiwanjobs vacancy list (台灣就業通網站職缺清單) |
| Publisher | Workforce Development Agency, Ministry of Labor |
| Dataset page | [data.gov.tw/dataset/44062](https://data.gov.tw/dataset/44062), identifier A17000000J-030144 |
| API description | [Ministry of Labor OpenAPI page](https://apiservice.mol.gov.tw/OdService/openapi/OAS.html) and the [Taiwanjobs interface document](https://free.taiwanjobs.gov.tw/webservice_taipei/A17000000J-030144-Taiwanjobs-OpenData.pdf) |
| Licence | Open Government Data License, version 1.0 |
| Export used | 22 December 2026, JSON, 30,105 postings |
| Fields | 19 per posting, all text |

The interface at `free.taiwanjobs.gov.tw/webservice_taipei/webservice.ashx` returns postings that are live on the board. It takes a city code (`CITY`), a 3-digit postcode (`zipno`), a common occupation code (`jobno`), a number of postings (`COUNT`) and an output format (`T=CSV`, XML by default). It returns at most 1,000 postings per query, so a full list has to be built from many queries split by city, postcode or occupation.

### Coverage check

On 22 December 2026 the live interface was queried for six counties, each small enough to come back whole in one query. Of the 2,342 postings it listed for them, 2,151 were in the export (92%). The missing postings are spread across update dates, not only the newest ones, so the export is close to the full list but not complete. A fresh export built from queries under the 1,000 limit would close the gap.

| County | Interface | In the export |
|---|---|---|
| Penghu County | 174 | 167 |
| Kinmen County | 211 | 191 |
| Taitung County | 436 | 404 |
| Keelung City | 350 | 281 |
| Hualien County | 585 | 523 |
| Chiayi City | 586 | 584 |

## What the source has and does not have

| Field | Content | Notes |
|---|---|---|
| `OCCU_DESC` | Job title as written by the employer | In Chinese. 199 are blank, and those take the common occupation name |
| `CJOB1_COUNT`, `CJOB_NAME1` | Common occupation group, 2 digits (22 groups) | |
| `CJOB2_COUNT`, `CJOB_NAME2` | Common occupation, 6 digits (453 codes used) | The basis for the ISCO-08 code |
| `JOB_PERSON` | Number of people to hire | Kept in `Vacancy_Count` |
| `CITYNAME` | City or county and district | Complete for every posting |
| `COMPNAME` | Employer name | Private individuals appear as surname plus 先生 or 小姐 |
| `JOB_DETAIL` | Job description | Full text, kept only in the private files |
| `WK_TYPE` | Full-time or part-time | |
| `SALARYCD`, `NT_L`, `NT_U` | Pay type and range in TWD | Monthly, hourly, daily, piece rate, or by qualification |
| `EDGRDESC`, `EXPERIENCE` | Minimum education and experience | |
| `WKTIME` | Working hours | |
| `STOP_DATE` | Application deadline | A date or "until filled" (額滿為止) |
| `TRANDATE` | Last update date | Not the first posting date |
| `URL_QUERY` | Posting address | Unique per posting |
| Industry | Not given | Read from the employer name (see [Classify & Standardise](classification.md#employer-sector)) |

## Postings made before hiring migrant workers

An employer who applies to hire a migrant worker in the categories open to them, for example caregivers, domestic helpers and factory, construction, farm and fishing workers, must first advertise the job on this national job board for at least seven days to recruit local workers (Regulations on the Permission and Administration of the Employment of Foreign Workers, Article 17). Some postings are this step. Household caregiver postings by private individuals are the clearest case. The source does not mark these postings, so they are counted like any other. For GATI's corridor work they point to jobs where employers may be preparing to hire from abroad.

## How it differs from Germany and Canada

| | Germany (BA) | Canada (Job Bank) | Taiwan (Taiwanjobs) |
|---|---|---|---|
| Collection | BA API, every posting open on one day | Monthly files of postings first published in the month | Export of the live list, 92% complete by spot check |
| Occupation code | KldB 2010, BA crosswalk | NOC 2016, Statistics Canada concordance | Common occupation code, Jobooks to Taiwan SOC 6th revision, Ministry of Labor table to ISCO-08 |
| Employer sector | BA flags, name rules, BA industry filter | NAICS where given | Name rules only |
| Unclear employer sector | Left out | Counted as "Not specified" | Counted as "Not specified" |
| Dates | First publication | First publication | Last update |
| Weekly window | Last 26 weeks | Whole period | Last 26 weeks |
| Titles | Translated from German | English or French as written | Chinese as written |
| Validation tab | BA statistics and EURES | Not shown yet | Not shown yet |

## End-to-end flow

```mermaid
flowchart TD
    A[Taiwanjobs vacancy list<br/><i>JSON export</i>] --> B
    R[Reference tables<br/>Jobooks occupation pages,<br/>Taiwan SOC 6 to ISCO-08,<br/>ILO ISCO-08 titles] --> C
    subgraph P["taiwan_jobs_pipeline.py"]
        B[Read postings,<br/>drop repeated addresses] --> C[Occupation: common code<br/>to Taiwan SOC to ISCO-08]
        C --> E[Employer sector<br/>from the name]
        E --> D[Sector: one of four,<br/>or outside]
        D --> F[Export: Germany schema<br/>plus Taiwan columns]
    end
    F --> X[data-private/taiwan/sector.csv<br/><i>full file, never committed</i>]
    subgraph Q["Dashboard repo build scripts"]
        Y[build-public-data: drop names<br/>and text, hash keys] --> Z[build-overview taiwan]
    end
    X --> Y
    Z --> S[(data/taiwan/sector.csv<br/><b>live dashboard</b>)]
    style A fill:#f4b40033,stroke:#C98A0B
    style X fill:#0F5B5A22,stroke:#0F5B5A
    style S fill:#C98A0B33,stroke:#C98A0B
```

## Result for the export of 22 December 2026

| | Postings | Vacancies stated |
|---|---|---|
| Healthcare | 3,100 | 12,204 |
| Hospitality | 2,671 | 10,033 |
| Construction | 1,754 | 6,805 |
| Logistics & Transport | 2,192 | 6,483 |
| **Four sectors** | **9,717** | **35,525** |
| Outside the four sectors | 20,375 | |
| Common occupation code with no match | 13 | |

The whole export holds 117,031 vacancies. Every posting in the four sectors has an ISCO-08 unit group and a city or county. The rest of this section covers [occupation, sector and employer coding](classification.md) and [the published schema, the dashboard and refreshing the data](publishing.md).
