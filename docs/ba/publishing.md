# Schema & Publishing

<span class="env kaggle">Cell 11 · dashboard repo build scripts</span>

**Input:** classified postings, full-text sample, translations, hard-to-fill table · **Output:** `data-private/germany/<sector>.csv` (full), then `data/germany/<sector>.csv` and the derived JSON files (public)

## Export

`export_sector()` joins everything for one sector, drops postings abroad and writes two files:

| File | Columns | Where it goes |
|---|---|---|
| `postings/ba_postings_<sector>_full.csv` | All 61 columns | Kept with the pipeline run, for analysis |
| `dashboard/data/germany/<sector>.csv` | 45 columns: the StepStone 23, the 8 employer columns, 14 BA columns | Copied to `data-private/germany/` in the dashboard repo |

The dashboard file is kept lean because GitHub refuses files over 100 MB. `Job_ID` is a running number (`BA-1`, `BA-2`, ...) that restarts in each sector file. The BA reference number is in `Job_URL`.

### Dashboard CSV (45 columns)

=== "StepStone schema (23)"

    | Column | BA source |
    |---|---|
    | `Job_Title` | English title (see [Full Text & Titles](text-and-titles.md#title-translation)). If a posting has no title, the ISCO name |
    | `Job_Category` | ISCO-2 name with its code, for example "Health Associate Professionals (ISCO 32)" |
    | `ISCO_4`, `ISCO_3`, `ISCO_2`, `ISCO_4_name` | From the KldB code via BA's primary crosswalk link |
    | `State`, `City` | Posting location |
    | `Company_Name` | Employer as shown on the Jobbörse |
    | `Employer_Category` | ISIC Rev.4 division name |
    | `Date_Posted` | First publication date |
    | `Employment_type`, `Work_Type` | See [Classify & Standardise](classification.md#employment-type-and-work-type) |
    | `Salary` | Posted range as text |
    | `Description` | German full text, only for the sample |
    | `Requirements` | Summary of the text signals, for example "German B2 • Relocation help" |
    | `Benefits` | Empty for BA |
    | `Sector` | Sector label |
    | `Date_Scraped` | Collection date |
    | `Job_URL` | `https://www.arbeitsagentur.de/jobsuche/jobdetail/<reference number>` |
    | `Job_ID` | `BA-<n>` |
    | `ISCO_Source` | `BA_hauptberuf_exact`, `BA_hauptberuf_normalised` or `BA_berufsfeld_modal` |
    | `ISCO_Reclassified` | Always `No` |

=== "Employer columns (8)"

    | Column | BA source |
    |---|---|
    | `Employer_Type_Raw` | "Recruitment Agency" (temp agency or private placement) or "Direct Employer", from the query split |
    | `Employer_ISIC_2` | ISIC division code |
    | `Employer_Category_Confidence_Level` | High, Medium or Low |
    | `Employer_ISIC_4`, `Employer_ISIC_3`, `Employer_Category_ISIC4`, `Employer_Category_ISIC3`, `Employer_Category_ISIC2` | Empty. BA classification stops at the division |

=== "BA columns (14)"

    | Column | Meaning |
    |---|---|
    | `KldB_5` | BA occupation code |
    | `Skill_Level` | Helper, Skilled worker, Specialist, Expert |
    | `In_ISCO_Scope` | ISCO-2 group is in the sector's scope |
    | `Title_DE` | German title, kept only where the English title differs |
    | `PLZ` | Postcode |
    | `Days_Open` | Days from first publication to collection |
    | `Salary_Min_Monthly_EUR`, `Salary_Max_Monthly_EUR` | Posted range in monthly euros |
    | `Posting_Source` | BA native or external job board |
    | `Core_Employer_Type` | Plain employer label |
    | `German_CEFR_Level` | From the text sample |
    | `Visa_Sponsorship_Flag`, `Relocation_Support_Flag` | From the text sample |
    | `BA_Hard_To_Fill_Flag` | Official flag for the ISCO code |

## From private to public

The full CSVs contain employer names, posting text and URLs. They live in `data-private/` in the dashboard repo, which git ignores, and are never committed. `npm run build:data` (`scripts/build-public-data.mjs`) builds the public files the dashboard loads:

| Action | Detail |
|---|---|
| **Drop** | `Company_Name`, `Description`, `Requirements`, `Benefits`, `Job_URL`, `Salary` (free text) |
| **Hash** | `Job_ID` to `Posting_Key` and `Company_Name` to `Employer_Key`: "p" or "e" plus the first 12 hex characters of the SHA-256 of the lower-cased value. One-way, so the dashboard can de-duplicate and count employers without publishing either |
| **Scrub** | Email addresses and phone numbers removed from `Job_Title` and `Title_DE` |
| **Fill state** | A posting with a postcode but no state takes the state that other postings with the same postcode carry (at least 90% agreement), else the state of its 3-digit postcode area. Postings with no location stay blank |
| **Add** | `Visa_Tags` and `Job_Tags`, computed with the dashboard's own rule engine (`assets/js/requirements-extractor.js`) |

`Posting_Key` is unique only within one sector file, because `Job_ID` restarts in each file. Each BA reference number appears in one sector only (checked against the reference numbers in December 2026), so sector totals can be added together.

## Publication rules

Every dashboard count applies the same rules (`GATI_RULES` in `assets/js/sectors.js`). A posting is left out when it is:

| Reason | Rule |
|---|---|
| `duplicate` | Same `Posting_Key` seen before in the file |
| `unclassified` | No ISCO code |
| `outOfScope` | ISCO code outside the sector's scope |
| `unclearCat` | Employer category not specified, or confidence Low |

The Data notes panel on each dashboard reports how many postings each rule removed.

## Derived files

These are built from the public or private sector files and must be rebuilt whenever the feed changes.

| Command | Script | Output | What it holds |
|---|---|---|---|
| `npm run build:overview` | `build-overview.mjs` | `data/germany/overview.json` | All-sector totals on the Germany page, after the publication rules |
| `npm run build:skills` | `build-skills.mjs` with `skills-taxonomy.mjs` | `data/germany/<sector>-skills.json` | For each sampled posting, its `Posting_Key` and the numbers of the skill rules it matched. No text is published. The Skills tab joins these keys to the counted postings |
| `npm run build:ba-monthly` | `build-ba-monthly.py` | `data/official/ba-labour-market.json` | Official monthly figures, plus dashboard posting counts per occupation group |
| `npm run build:official` | `build-official.py` | `data/official/ba-official-2025.json` | Shortage by state and approvals (official files only) |

!!! danger "Rebuild the Skills file with every new feed"
    `Posting_Key` comes from the running `Job_ID`, so key `BA-1` in a new collection is a different posting from `BA-1` in the old one. A Skills file left over from an earlier collection would attach skills to the wrong postings.

The skills taxonomy has about 70 to 80 rules per sector in 10 categories (qualifications, occupational skills, digital, languages, personal skills, experience, working time, contract, pay, benefits). Each rule is a German regular expression. A negation guard drops matches preceded by *kein*, *keine*, *ohne* or *nicht* in the same clause. `npm run build:skills -- --check` prints the matched text snippets for review.
