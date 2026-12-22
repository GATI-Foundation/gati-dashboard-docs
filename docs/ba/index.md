# BA Data Pipeline

<span class="env kaggle">Python · Kaggle or any machine with internet</span>

The main Labour Demand Dashboard reads job postings from the **Bundesagentur für Arbeit (BA) Jobbörse**, Germany's public job board. This section documents how those postings are collected, classified, standardised to the same schema as the StepStone files, and published to the dashboard at [beta-job-demand-version.vercel.app](https://beta-job-demand-version.vercel.app/). Germany is the first country. Canada and Taiwan follow the same structure and are documented under [Canada (Job Bank)](../canada/index.md) and [Taiwan (Taiwanjobs)](../taiwan/index.md). The StepStone version, kept for comparison, is documented in the StepStone version tab.

The whole process is one Python script, [`ba_kaggle_pipeline.py`](ba_kaggle_pipeline.py) (download it here, it also runs as a Kaggle notebook), plus a few build scripts in the dashboard repo. It needs no API keys and no AI calls: every classification step is a rule or an official BA lookup table, so a rerun on the same day gives the same result.

## How it differs from the StepStone pipeline

| | StepStone pipeline | BA pipeline |
|---|---|---|
| Source | Scrape of StepStone.de category pages | BA Jobsuche API (the interface behind the Jobbörse website) |
| Coverage | Postings scraped in a window (15 to 30 June 2026) | Every posting open on the collection day in the sector's occupational fields |
| Occupation code | Lexicon plus AI fallback, from title and text | BA's own occupation code (KldB 2010) on each posting, converted with BA's official crosswalk |
| Employer sector | ISIC classifier in a JSX artifact (AI assisted) | BA agency flags, employer-name rules and BA's industry filter, no AI |
| Translation | opus-mt on a Kaggle GPU | Same model, run on CPU with a cache, titles only |
| Full text | Every posting | A stratified sample of 1,500 postings per sector |
| Official benchmarks | Not built in | BA vacancy statistics, shortage analysis and approvals alongside |

The output CSV keeps the StepStone 23-column schema at the front, so the same dashboard code reads both. BA-only columns (KldB code, skill level, postcode, posting age, salary range, text signals) follow after it.

## End-to-end flow

```mermaid
flowchart TD
    A[BA Jobsuche API<br/><i>live postings</i>] --> B
    R[BA reference tables<br/>KldB to ISCO crosswalk,<br/>title directory, English names] --> D
    O[BA official statistics<br/>vacancies, shortage analysis] --> H
    subgraph P["ba_kaggle_pipeline.py"]
        B[Collect: split queries under<br/>the 10,000 result cap] --> C[Industry pass:<br/>record BA branche per posting]
        C --> D[Classify: KldB 5-digit to ISCO-08,<br/>state, employer category, salary, age]
        D --> E[Full text for a sample:<br/>CEFR, visa, relocation]
        E --> F[Translate titles DE to EN<br/>opus-mt, cached]
        H[Hard-to-fill flag per ISCO-4] --> G
        F --> G[Export: StepStone schema<br/>plus BA columns, abroad dropped]
        G --> V[Validation checks]
    end
    V --> X[data-private/germany/sector.csv<br/><i>full file, never committed</i>]
    subgraph Q["Dashboard repo build scripts"]
        Y[build-public-data: drop text,<br/>hash keys, fill state from postcode] --> Z[build-overview, build-skills,<br/>build-official, build-ba-monthly]
    end
    X --> Y
    Z --> S[(data/germany/sector.csv<br/><b>live dashboard</b>)]
    style A fill:#f4b40033,stroke:#C98A0B
    style X fill:#0F5B5A22,stroke:#0F5B5A
    style S fill:#C98A0B33,stroke:#C98A0B
```

## Steps at a glance

| Step | Script cell | What it does | Page |
|---|---|---|---|
| Reference tables | Cell 3 | Downloads BA's KldB 2010 to ISCO-08 crosswalk, English KldB names and the job-title directory | [Classify & Standardise](classification.md) |
| Official statistics | Cells 4 and 5 | Registered vacancies by occupation, vacancy duration and the shortage analysis, mapped to ISCO-08 | [Official Statistics](official-statistics.md) |
| Collect | Cell 6 | Every live posting in each sector's occupational fields | [Collect Postings](collection.md) |
| Industry pass | Cell 7 | Tags each posting with the industry (`branche`) BA files it under | [Collect Postings](collection.md#industry-pass) |
| Classify | Cell 8 | Occupation, state, employer category, employment type, salary, posting age | [Classify & Standardise](classification.md) |
| Full text | Cell 9 | Fetches the full posting for a sample and reads language, visa and relocation signals | [Full Text & Titles](text-and-titles.md) |
| Translate | Cell 10 | German job titles to English | [Full Text & Titles](text-and-titles.md#title-translation) |
| Export | Cell 11 | Writes the dashboard CSV in the StepStone schema | [Schema & Publishing](publishing.md) |
| Validate | Cell 15 | Checks that must pass before the CSVs ship | [Refreshing the Data](refresh.md#checks-before-shipping) |
| Publish | Repo scripts | Builds the slim public files and the derived JSON | [Schema & Publishing](publishing.md#from-private-to-public) |

Cells 12 to 14 (salary benchmarks, the StepStone comparison tables and the About tab content) produced the one-off validation report of November 2026 and are not needed for a routine refresh.

## Sectors and occupational fields

Each sector is defined by the BA occupational fields queried (KldB 2010 3-digit groups) and by the ISCO-08 groups that count as in scope. The fields play the role the StepStone category pages play in the scrape.

| Sector | BA occupational fields (KldB 3-digit) | ISCO-08 scope on the dashboard |
|---|---|---|
| Healthcare | 811, 812, 813, 814, 817, 818, 821, 825 | 22, 32, 53 |
| Hospitality | 293, 632, 633, 634 | 14, 51, 91, 94, plus 4224 hotel receptionists |
| Construction | 321, 322, 331, 332, 333, 341, 342, 343, 262, 244, 251, 252 | 71, 72, 74, 93 |
| Logistics & Transport | 513, 516, 521, 522, 525 | 83, 93, 43 |

## Current collection

| | Healthcare | Hospitality | Construction | Logistics | Total |
|---|---|---|---|---|---|
| Collected on | 22 Dec 2026 | 22 Dec 2026 | 22 Dec 2026 | 22 Dec 2026 | |
| Postings BA reported | 90,043 | 29,479 | 161,465 | 80,054 | 361,041 |
| Postings collected | 90,041 | 29,479 | 161,362 | 80,046 | 360,928 |
| Shown (in Germany) | 86,956 | 25,796 | 155,235 | 77,408 | 345,395 |
| Counted after publication rules | 78,442 | 22,641 | 111,356 | 68,418 | 280,857 |

The previous collection (20 November 2026, postings first published 22 May to 20 November) is kept in the repo as `data/germany/<sector>-may-to-nov-2026.csv`.

!!! note "A snapshot, not a time series"
    BA postings stay listed until they are filled or withdrawn, so one collection holds every vacancy open that day, some first published years ago. Recent weeks look busier than older ones because older postings have already been filled. Each refresh is a new snapshot. The dashboard's weekly chart covers the last 26 weeks, and older postings still count in every total.

## Sources

- [BA Jobsuche API](https://github.com/bundesAPI/jobsuche-api) (community documentation of the public interface)
- [KldB 2010 to ISCO-08 crosswalk and KldB reference files](https://statistik.arbeitsagentur.de/DE/Navigation/Grundlagen/Klassifikationen/Klassifikation-der-Berufe/Klassifikation-der-Berufe-Nav.html)
- [BA occupation workbook (Arbeitsmarkt nach Berufen)](https://statistik.arbeitsagentur.de/SiteGlobals/Forms/Suche/Einzelheftsuche/Einzelheftsuche_Formular.html?topic_f=berufe-heft-kldb2010)
- [BA vacancy analysis by occupation](https://statistik.arbeitsagentur.de/SiteGlobals/Forms/Suche/Einzelheftsuche/Einzelheftsuche_Formular.html?topic_f=analyse-d-gemeldete-arbeitsstellen-kldb2010)
- [BA shortage analysis (Engpassanalyse)](https://statistik.arbeitsagentur.de/DE/Navigation/Statistiken/Interaktive-Statistiken/Fachkraeftebedarf/Engpassanalyse-Nav.html)
- [Helsinki-NLP opus-mt-de-en](https://huggingface.co/Helsinki-NLP/opus-mt-de-en)

BA statistics may be used freely with attribution ("Statistik der Bundesagentur für Arbeit"). GATI's own calculations are marked as such on the dashboard.
