# Indian Global Mobility Dashboard

<span class="env jsx">Official statistics · static site</span>

**Live:** [population-velocity-dashboard.vercel.app](https://population-velocity-dashboard.vercel.app/) · **Repo:** `GATI-Foundation/Population-velocity-Dashboard-`

The dashboard tracks Indians living and working abroad in ten destination countries: Canada, France, Germany, Italy, Japan, Poland, South Korea, Spain, the United Kingdom and the United States. It covers three subjects, population (residence for any purpose), employment and the nursing workforce, and benchmarks each Indian figure against all foreign nationals in the same country. Germany, Japan and the United Kingdom also have their own country pages with more detail.

## Stocks and flows

Every figure is either a stock or a flow, and the two are never combined on one chart axis.

| Measure | Meaning | Example |
|---|---|---|
| Stock | A count at one point in time | Indians resident in Germany on 31 December |
| Flow | New arrivals or entries during one year | First residence permits issued to Indians in a calendar year |

**Indian share.** India's share of a country's foreign population or workforce is the Indian figure divided by that same country's total for all foreign nationals, from the same source and year. Shares are never computed with another country's total. The "average Indian share" figures are a simple average of each country's own share, not a share weighted by population.

## Sources

No single international database covers every country and indicator, so the dashboard combines national official sources with international ones. Every number comes from one of these publishers. Nothing is estimated, and no figure averages two sources.

| Country | National sources | International benchmark |
|---|---|---|
| Canada | Statistics Canada, Immigration, Refugees and Citizenship Canada (IRCC) | OECD |
| France | INSEE, Ministry of the Interior | Eurostat, OECD, UN DESA |
| Germany | Destatis, Federal Employment Agency (BA), Bundesärztekammer | Eurostat, OECD |
| Italy | ISTAT | Eurostat, OECD |
| Japan | Immigration Services Agency (ISA) | ISA data only |
| Poland | Statistics Poland (GUS), Social Insurance Institution (ZUS) | Eurostat, OECD |
| South Korea | Statistics Korea (KOSTAT), Ministry of Justice | OECD |
| Spain | INE, Social Security | Eurostat, OECD |
| United Kingdom | Office for National Statistics, Home Office | Eurostat (historical), OECD |
| United States | US Census Bureau (ACS), Bureau of Labor Statistics, State Department, Migration Policy Institute | Census and BLS data only |

## What a year means

The same year label means different things in different countries. Most flows are counted by calendar year. US visa issuance follows the US fiscal year, October to September. Stocks are taken on each country's own reference date.

| Reference date | Countries | What it shows |
|---|---|---|
| 31 December | Germany (Central Register of Foreigners), Japan (ISA), Eurostat permits | Year-end count |
| 1 January | France (INSEE), Italy (ISTAT), Spain (INE) | Start-of-year count |
| 30 June | Germany (BA employment), France (ministry permits) | Mid-year count |
| Census date | Canada (11 May 2021) | One-time count |
| Annual average | Spain (Social Security), United States (surveys) | Average over the year |

## Counting bases

Countries define "foreign" and "employed" differently, so figures are not always comparable across countries.

**Citizenship** (passport held) is the basis in Germany, Italy, Japan, South Korea, Poland and the United Kingdom, and in France for visas and permits. **Country of birth** is the basis in Canada, the United States and the French census, so it includes people who have since become citizens. For work, some countries count **permits** (authorisation to work: Canada, France, Italy, South Korea and Poland's GUS data) and others count **people actually employed** from payroll or surveys (Germany, Spain, the United States and Poland's ZUS data). These two measures should not be compared directly. For health workers, OECD data counts doctors and nurses by **country of training**, where they earned their degree, not by citizenship.

A country missing from a chart usually means no data was published for that year. Each chart names the countries it includes under the active filters.

## How the data is updated

The figures are kept in Google Sheets, one working copy per subject and country page. After an update they are exported as CSV or JSON into the repo's `DATASETS/` folder, which is the only thing the site reads. The browser loads those files directly, with no server or database.

| File | Feeds |
|---|---|
| `DATASETS/all_reason_combined.csv` | Population stocks and flows, all countries |
| `DATASETS/employment_combined.csv` | Employment stocks and flows, all countries |
| `DATASETS/healthcare_combined.csv` | Nurse stocks and flows, all countries |
| `DATASETS/GERMANY/germany_data.json` | Germany page (seven worksheets) |
| `DATASETS/JAPAN/japan_data.csv` | Japan page (ISA residence status data) |

File and folder names are referenced directly in the code, so a renamed file must be renamed in the code too. The dashboard's Data Notes tab carries the same definitions as this page, and a separate methodology note explains each country's sources, year spans and gaps in full.
