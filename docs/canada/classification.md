# Classify & Standardise

<span class="env kaggle">canada_jobbank_pipeline.py</span>

Each posting gets an ISCO-08 occupation, a sector, an employer industry where the source gives one, a monthly salary in CAD and the dashboard's standard columns. All lookups come from Statistics Canada.

## Reference tables

The script downloads three tables on first use and keeps them in the `--ref` folder.

| File | Table | Address |
|---|---|---|
| `noc2011_isco08.html` | NOC 2011 to ISCO-08 concordance | [statcan.gc.ca](https://www.statcan.gc.ca/en/subjects/standard/noc/2011/noc2011-isco2008) |
| `noc2016_noc2021.csv` | NOC 2016 V1.3 to NOC 2021 V1.0 correspondence | [statcan.gc.ca](https://www.statcan.gc.ca/en/statistical-programs/document/noc2016v1_3-noc2021v1_0-eng.csv) |
| `naics2022_isic4.csv` | NAICS Canada 2022 V1.0 to ISIC Rev.4 concordance | [statcan.gc.ca](https://www.statcan.gc.ca/en/statistical-programs/document/naics-2022-isic4/naics-2022-v1.0-isic4-en.csv) |

## Occupation

Job Bank codes every posting to the National Occupational Classification (NOC) in two versions. No NOC 2021 to ISCO-08 table is linked from Statistics Canada's concordance pages (checked December 2026). Statistics Canada does publish a NOC 2011 to ISCO-08 concordance and states that it applies to NOC 2016, because NOC 2016 kept the NOC 2011 structure. The pipeline therefore works from the NOC 2016 code.

1. If the posting has a NOC 2016 code, that code is used. This covers 115,568 postings.
2. If it has only a NOC 2021 code, that code is taken back to NOC 2016 with the correspondence table. 456 of the 516 NOC 2021 codes come from a single NOC 2016 code. For the other 60 the first NOC 2016 code listed is used. This covers 1,582 postings.
3. If it has neither, it gets no occupation and is left out (915 postings).

The concordance has 501 NOC codes. 291 link to a single ISCO-08 unit group and are used directly. 210 link to several, each link carrying an explanatory note that lists the NOC job titles it covers. For those the link is chosen in this order.

| Order | Rule | Postings, all files |
|---|---|---|
| 1 | **Title match.** Links whose note starts with "Except" and names the posting's title are removed. Then the posting's job title is compared with the titles in each link's note, the ISCO-08 title and a few extra phrases. A link is matched when every word of one of its titles appears in the job title, and the longest match wins. One-word pieces cut from a longer note are not used | 16,699 across all files |
| 2 | **Resolution table.** A fixed choice for NOC codes where the general links tie, with the reason written in the script | 16,529 across all files |
| 3 | **General link.** The one link whose note is empty or starts with "Except" | 10,298 across all files |
| 4 | **Closest wording.** The link whose note and ISCO title share the most words with the NOC title | 28,078 across all files |

`ISCO_Source` records the route for every posting, for example `NOC 2016, StatCan NOC 2011-ISCO 2008 concordance, title matched to concordance`. `NOC_2016` and `NOC_2021` keep the source codes.

### Resolution table

| NOC 2016 | ISCO-08 | Reason |
|---|---|---|
| 6731 Light duty cleaners | 9112 | Cleaning in hotels, offices, hospitals and other establishments. Cleaning in private households is 9111 |
| 4212 Social and community service workers | 3412 | Social work associate professionals. Community health workers (3253) are a minority of the group |
| 7452 Material handlers | 9333 | Freight handlers. Forklift titles go to 8344 by title |
| 1521 Shippers and receivers | 4321 | ISCO places shipping and receiving clerks under stock clerks |
| 6711 Food counter attendants, kitchen helpers and related support occupations | 9412 | Most titles are kitchen helpers and dishwashers. Counter attendant and fast food titles go by title |
| 6421 Retail salespersons | 5223 | Shop sales assistants |
| 8431 General farm workers | 9213 | Mixed crop and livestock farm labourers |
| 6313 Accommodation, travel, tourism and related services supervisors | 4224 | Hotel front desk supervisors, only when the title names a hotel, motel, resort, guest services or front desk |

Extra title phrases: forklift and lift truck (8344), dishwasher (9412), counter attendant (5246), fast food (9411), front desk (4224), housekeeper (5152).

### Codes worth knowing

Some links are the concordance's own choice even where another reading is possible. They are kept as published.

| NOC 2016 | ISCO-08 used | Postings | Note |
|---|---|---|---|
| 4412 Home support workers, housekeepers and related occupations | 5322 Home-based personal care workers | 1,990 | Closest wording. Housekeeper titles go to 5152 |
| 7305 Supervisors, motor transport and other ground transit operators | 8331 Bus and tram drivers | 129 | The concordance links truck driver supervisors to 8331 |
| 7205 Contractors and supervisors, other construction trades | 3123 Construction supervisors | | Outside the construction scope, so not counted |
| 7441 Residential and commercial installers | 7115 Carpenters and joiners | 524 | Closest wording. Titles for floor, stone, plumbing and electrical installers go by title |
| 7611 Construction trades helpers and labourers | 9313 Building construction labourers | 1,222 | Closest wording |

## Sector

The national file is cut into four sector files, so each posting sits in at most one sector. The scopes are narrower than Germany's 2-digit groups so that no posting falls in two sectors.

| Sector | ISCO-08 groups |
|---|---|
| Healthcare | 22, 32, 532 |
| Hospitality | 141, 511, 512, 513, 94, 4224, and cleaners 5151 and 9112 under a condition |
| Construction | 71, 72, 74, 9312, 9313 |
| Logistics & Transport | 831, 832, 833, 8342, 8343, 8344, 835, 9321, 9331, 9332, 9333, 9334, 432 |

Cleaners count as hospitality only when the employer's NAICS industry is accommodation and food services, or the job title names a hotel, motel, room attendant, housekeeping, chambermaid, resort or inn. 2-digit entries match an ISCO-08 sub-major group, 3-digit entries a minor group and 4-digit entries a unit group. The dashboard applies the same lists, set in `COUNTRIES` in `assets/js/sectors.js`.

## Employer sector

Job Bank publishes no employer name, so there is no employer-name rule as in Germany. The industry comes from the source's NAICS field.

1. A posting flagged by Job Bank as placed by a placement agency is put under employment and placement agencies (ISIC 78), confidence High.
2. Otherwise, a posting with a NAICS label gets the ISIC Rev.4 category of that label, confidence Medium. The label is matched to its NAICS 2022 codes, and those codes to ISIC Rev.4 with the concordance. If at least 90% of the codes fall in one ISIC division, that division is used. Otherwise the ISIC section that most codes fall in is used. If no section covers at least three quarters of the codes, the NAICS label is kept as it is and marked "(NAICS)". This applies to repair and maintenance, real estate and rental and leasing, utilities, and management of companies and enterprises.
3. A posting with no NAICS label is "Not specified", confidence Low. These are almost all partner job board postings.

In Germany a low-confidence or unclear employer sector removes the posting from every count. For Canada that would remove more than half of the postings, so the rule is switched off for Canada (`employerCategoryOptional` in `sectors.js`). Those postings are counted and shown as "Not specified", and each dashboard's data notes give their share. Charts that name a leading employer sector skip "Not specified" when a known sector is present.

The dashboard drops the word "activities" from category names, so four ISIC names get display names in `Employer_Category`: employment and placement agencies, private households as employers, membership organizations, and head offices and management consultancy. The official ISIC division name stays in `Employer_Category_ISIC2`.

## Other fields

| Column | Rule |
|---|---|
| `Job_Title` | Job Bank's job title, first letter capitalised |
| `Title_DE` | The employer's original title when it differs from the Job Bank title. The column keeps its Germany name so the schema stays the same |
| `State` | Province or territory, with "Québec" written "Quebec" to match the map |
| `Date_Posted` | First posting date |
| `Date_Scraped` | Last day of the monthly file |
| `Employment_type` | Full-time, Part-time (including part time leading to full time) or Not specified |
| `Work_Type` | On-site when telework is No, Hybrid when Yes, otherwise Not specified |
| `Skill_Level` | TEER category, the second digit of the NOC 2021 code |
| `Posting_Source` | "Job Bank direct" or "External job board" |
| `Salary_Min_Monthly_CAD`, `Salary_Max_Monthly_CAD` | Pay converted to a month: 173.3 hours, 21.7 days, 4.33 weeks or 2.167 two-week periods, or a year divided by 12. Amounts outside 500 to 40,000 CAD a month are left empty |
| `Vacancy_Count` | Vacancies stated on the posting |
| `Official_Language`, `Education`, `Experience` | As given, empty for partner board postings |
| `Job_ID` | `JB-` plus the source's posting ID |

Left empty because they exist only for Germany: `KldB_5`, `German_CEFR_Level`, `Visa_Sponsorship_Flag`, `Relocation_Support_Flag`, `BA_Hard_To_Fill_Flag`, `Days_Open`, `Salary_Min_Monthly_EUR`, `Salary_Max_Monthly_EUR`.

## Duplicates

Postings are deduplicated on the source's posting ID only. 7,131 postings repeat another posting on every field except the ID, mostly one job advertised in many cities. They are kept, because Job Bank lists them as separate postings with separate locations.
