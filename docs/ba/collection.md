# Collect Postings

<span class="env kaggle">Cells 6 and 7 · Python · internet</span>

**Input:** BA Jobsuche API · **Output:** `postings/ba_postings_<sector>_raw.csv`, `postings/ba_branche_<sector>.csv`, `postings/ba_postings_<sector>_collection_log.json`

This step downloads every posting open on the BA Jobbörse in each sector's occupational fields. Nothing is sampled at this stage: the aim is the full stock of vacancies on the collection day.

## The Jobsuche API

The Jobbörse website runs on a public REST interface. The pipeline uses two of its endpoints:

| Endpoint | Used for |
|---|---|
| `GET https://rest.arbeitsagentur.de/jobboerse/jobsuche-service/pc/v6/jobs` | Search results, 500 postings per page, with facet counts |
| `GET .../pc/v4/jobdetails/<base64 reference number>` | The full posting text (only for the sample in [Full Text & Titles](text-and-titles.md)) |

Every request sends the header `X-API-Key: jobboerse-jobsuche`. This is the public client id the website itself uses, not a secret. Every search sets `angebotsart=1` (employment, so training places and self-employment offers are excluded). The pipeline sends a descriptive User-Agent, runs at most 4 requests in parallel and pauses 0.2 seconds between pages.

!!! warning "The API is unofficial"
    BA does not document or guarantee this interface. Field names have changed between versions before (v4 to v6). If a refresh fails on missing fields, check the [community documentation](https://github.com/bundesAPI/jobsuche-api) first.

## Matching occupational fields to search labels

The API filters by `berufsfeld`, using BA's text label for a KldB 3-digit group rather than the code. `berufsfeld_names()` reads the 144 labels from the facet list and matches each to its KldB code by fuzzy text comparison against BA's official German KldB names. The script stops with an error if any configured field finds no label.

## Getting past the 10,000 result cap

A single query returns at most 10,000 postings (`page × size` beyond that is refused with "Ergebnismenge überschritten"). Large fields such as nursing or warehousing hold far more, so `plan_leaves()` splits each field recursively until every leaf query is under the cap. The splits are chosen so that they are exhaustive: their counts add up exactly to the parent count.

The first two splits (employer type and posting source) run on **every** field, whatever its size, because they are what labels each posting as agency or direct (`ALWAYS_SPLIT = 2`). The deeper splits run only while a query is still above the cap.

| Level | Split | Query parameters |
|---|---|---|
| 1 | Employer type: temp agency, private placement agency, direct employer | `zeitarbeit`, `pav` |
| 2 | Posting source: external job board partner or BA native | `externestellenboersen` |
| 3 | Contract: fixed-term, permanent, not stated | `befristung` = 1, 2, 3 |
| 4 | Suitable for career changers: yes or no | `quereinstieg` |
| 5 | Last resort: overlapping sub-queries (working-time type, then state), de-duplicated by reference number | `arbeitszeit`, `wo` |

Level 5 is not exhaustive, so any leaf that reaches it is written to the collection log as a gap. `wo=Hessen` and `wo=Sachsen` also match small towns of those names, so those two states are left out of the overlap queries. Their postings are still reached through the other overlapping queries.

The employer-type and source splits label every posting with who placed it and where it came from, which later becomes `Employer_Type_Raw` and `Posting_Source`.

!!! warning "Fixed in December 2026"
    Until December 2026 the employer-type split only ran on fields above 10,000 postings. Postings in smaller fields (about 64,000, 18% of a collection) got no agency flag, which understated the agency share and left them out of the full-text sample. The November 2026 files, kept as `*-may-to-nov-2026.csv`, still have this gap.

## Fields kept per posting

`flatten()` keeps the fields needed later and drops the rest of the search result.

| Field | From API | Used for |
|---|---|---|
| `refnr` | `referenznummer` | Unique BA reference number, the posting's identity |
| `title_de` | `stellenangebotsTitel` | Job title as written by the employer |
| `hauptberuf`, `alle_berufe` | `hauptberuf`, `alleBerufe` | BA's occupation names, used to find the KldB code |
| `firma`, `employer_hash` | `firma`, `arbeitgeberKundennummerHash` | Employer name and BA's hashed employer id |
| `plz`, `ort`, `region`, `land`, `lat`, `lon` | first `stellenlokationen` entry | Location |
| `first_published` | `datumErsteVeroeffentlichung` | True posting age (BA republishes every 4 weeks) |
| `pay_from`, `pay_to`, `pay_unit` | `gehaltsspanneVon`, `gehaltsspanneBis`, `verguetungsangabe` | Posted salary range |
| `ft`, `pt_*`, `home_office` | `arbeitszeit*`, `homeofficemoeglich` | Employment type and work type |
| `employer_type`, `posting_source` | from the query split | Agency or direct, BA native or external board |

Duplicates across leaves are removed by reference number, and the collection date is stamped on every row.

## Industry pass

Search results carry no industry field, but the API can filter by `branche` (29 BA industry groups). `branche_pass()` queries every combination of occupational field and industry (splitting again when a slice exceeds 10,000) and records which industry each reference number appears under. About 18% of postings are filed under no industry. [Classify & Standardise](classification.md#employer-category) fills some of those from the same employer's other postings.

## Completeness check

The log records how many postings BA reported for each sector and how many unique postings were collected. The December 2026 collection:

| Sector | Reported | Collected | Share | Query leaves | Gaps logged |
|---|---|---|---|---|---|
| Healthcare | 90,043 | 90,041 | 100.0% | 54 | 2 |
| Hospitality | 29,479 | 29,479 | 100.0% | 24 | 0 |
| Construction | 161,465 | 161,362 | 99.9% | 97 | 7 |
| Logistics | 80,054 | 80,046 | 100.0% | 41 | 4 |

Small shortfalls come from postings removed while the collection ran and from overlap leaves. Gaps are logged where a split did not add up exactly, usually by a handful of postings. A share below 99% means a split stopped being exhaustive and is worth investigating before shipping.

## Postings abroad

The Jobbörse also lists vacancies abroad filed under German occupations, almost all in Austria (14,653 of 15,533 in December 2026), then Switzerland (633). They are collected, marked `State = Abroad` in the classify step and dropped at export, because the dashboards cover Germany only. 
