# Classify & Standardise

<span class="env kaggle">Cells 3 and 8 · Python · CPU</span>

**Input:** `ba_postings_<sector>_raw.csv`, `ba_branche_<sector>.csv`, BA reference tables · **Output:** `postings/ba_postings_<sector>_classified.csv`

Every posting is classified on the same two axes as the StepStone data, occupation (ISCO-08) and employer sector (ISIC Rev.4), and its location, contract, salary and age are put into the dashboard's vocabulary. All rules are deterministic.

## Reference tables

Cell 3 downloads three official BA files once and caches them in `ref/`.

| File | Content | Saved as |
|---|---|---|
| `Umsteigeschluessel-KLDB2020-ISCO08.xlsx` | Official crosswalk, one row per KldB 5-digit and ISCO-08 4-digit pair, with BA's priority flag | `kldb5_isco08_crosswalk.csv`, `kldb5_primary_isco4.csv` |
| `Kldb2010-ueF2020-Englisch.xlsx` | Official English and German names at every KldB level | `kldb_names_de_en.csv` |
| `Alphabetisches-Verzeichnis-Berufsbenennungen.xlsx` | About 19,000 official job titles, each with its KldB 5-digit code | `kldb_title_directory.csv` |

The crosswalk maps 87% of KldB codes to a single ISCO code. Where a KldB code links to several ISCO codes, BA marks one link as primary (priority 1, the "Schwerpunkt").

## Occupation: KldB 2010 to ISCO-08

```mermaid
flowchart LR
    A[hauptberuf<br/>BA occupation name] --> B{In title<br/>directory?}
    B -- exact --> D[KldB 5-digit]
    B -- normalised --> D
    B -- no --> C[next name in<br/>alleBerufe] --> B
    D --> E[BA primary link<br/>in crosswalk]
    E --> F[ISCO-08 4-digit]
    C -- none left --> G[Most common ISCO<br/>of the occupational field]
    G --> F
```

1. **KldB code.** Each posting carries BA's occupation name (`hauptberuf`) and a list of further names (`alleBerufe`). Each name is looked up in the title directory, first exactly, then normalised (lower case, brackets removed, hyphens as spaces). The first hit gives the KldB 5-digit code. `ISCO_Source` records `BA_hauptberuf_exact` or `BA_hauptberuf_normalised`.
2. **ISCO code.** The KldB code is converted with BA's primary crosswalk link. ISCO-3 and ISCO-2 are its prefixes, and the English ISCO name comes from the crosswalk.
3. **Fallback.** A posting whose names are not in the directory gets the most common ISCO code of its occupational field, with `ISCO_Source = BA_berufsfeld_modal`. These postings have no KldB code and no skill level. In December 2026 that was about 0.15% of postings (523 of 345,395).

Because the code comes from BA's own occupation coding rather than from reading the title, there is no AI fallback and no reclassification step. `ISCO_Reclassified` is always `No`.

!!! tip "Why the primary link and not an equal split"
    A posting is one job, so it needs one code. The official vacancy statistics in [Official Statistics](official-statistics.md) are different: there, counts for a KldB code with several ISCO links are split equally across them, and the primary link is flagged.

**Skill level** comes from the 5th KldB digit: 1 Helper, 2 Skilled worker, 3 Specialist, 4 Expert.

**In scope.** `In_ISCO_Scope` is true when the ISCO-2 group is in the sector's scope (see [BA Data Pipeline](index.md#sectors-and-occupational-fields)). The dashboard applies the same scope, plus ISCO 4224 hotel receptionists for hospitality.

## State and postcode

`State` comes from the posting's `region` value, translated to the English state name. Postings whose `land` is not Germany are marked `Abroad` and dropped at export. `PLZ` (postcode), city, latitude and longitude are kept as given.

A few postings carry a postcode and town but no region. The public build fills these from the postcode (see [Schema & Publishing](publishing.md#from-private-to-public)).

## Employer category

Each posting gets one ISIC Rev.4 division name, a confidence level and the basis used. The first rule that applies wins.

| Priority | Rule | Confidence | `Employer_Category_Basis` |
|---|---|---|---|
| 1 | BA flags the posting as a temp agency or private placement agency | High | BA agency flag |
| 2 | Employer name matches a keyword rule (for example *klinik*, *pflegeheim*, *hotel*, *spedition*, *zeitarbeit*) | High or Medium per rule | Employer name rule |
| 3 | BA industry from the [industry pass](collection.md#industry-pass), or failing that the industry of the same employer's other postings | Medium | BA branche |
| 4 | Nothing applies | Low, category "Not specified" | none |

The name rules cover 11 ISIC divisions (employment activities 78, human health 86, residential care 87, social work 88, accommodation 55, food and beverage 56, land transport 49, warehousing 52, construction of buildings 41, specialised construction 43, public administration 84). Each of BA's 29 industry groups maps to one ISIC division.

`Core_Employer_Type` gives a plain label for the dashboard's employer charts, for example "Hospital, clinic or practice", "Care home / residential care" or "Staffing / recruitment agency".

The dashboard's publication rules leave out postings whose category is "Not specified" or whose confidence is Low (see [Schema & Publishing](publishing.md#publication-rules)).

## Employment type and work type

| Column | Rule |
|---|---|
| `Employment_type` | Full-time flag and any part-time flag: "Full-time or Part-time". Only one: "Full-time" or "Part-time". Neither: "Not specified" |
| `Work_Type` | "Hybrid" when BA marks home office as possible, otherwise "On-site" |

## Salary

Employers can state a pay range per hour, month or year. `to_monthly_eur()` converts it to monthly euros (hourly × 173.3, yearly ÷ 12). Values outside plausible bounds are dropped as typos: hourly 8 to 150, monthly 500 to 35,000, yearly 6,000 to 400,000. A reversed range is swapped. The readable text (for example "EUR 3,200 to 3,800 per month") goes to `Salary`, and the numbers to `Salary_Min_Monthly_EUR` and `Salary_Max_Monthly_EUR`.

## Posting age

BA republishes open postings every 4 weeks, so the current publication date says little about age. `Date_Posted` therefore uses the first publication date. `Days_Open` is the number of days from first publication to the collection date, and `Open_Over_90_Days` flags postings open longer than 90 days.

## Hard-to-fill flag

`BA_Hard_To_Fill_Flag` is joined per ISCO 4-digit code from the official table built in [Official Statistics](official-statistics.md#hard-to-fill-flag). It describes the occupation nationally, not the individual posting.
