# Classify & Standardise

<span class="env kaggle">taiwan_jobs_pipeline.py</span>

Each posting gets an ISCO-08 occupation, a sector, an employer industry where its name allows, a monthly salary in TWD and the dashboard's standard columns.

## Reference tables

The script downloads them on first use and keeps them in the `--ref` folder.

| File | Table | Address |
|---|---|---|
| `jobooks/` | Jobooks standard occupation pages (工作百科, 標準職業查詢), Workforce Development Agency. One page per Taiwan SOC unit group, listing the common occupations that belong to it | [jobooks.taiwanjobs.gov.tw](https://jobooks.taiwanjobs.gov.tw/cl.aspx?n=27) |
| `soc6_isco08.pdf` | Taiwan Standard Occupational Classification (6th revision) to ISCO-08, Ministry of Labor | [statdb.mol.gov.tw](https://statdb.mol.gov.tw/html/svy12/7.0%E7%AC%AC6%E6%AC%A1%E4%BF%AE%E8%A8%82%E7%89%88%E8%88%87%E5%9C%8B%E9%9A%9B%E8%81%B7%E6%A5%AD%E6%A8%99%E6%BA%96%E5%88%86%E9%A1%9E%E5%B0%8D%E7%85%A7%E8%A1%A8.pdf) |
| `isco08_en.xlsx` | ISCO-08 structure with English titles, ILO | [ilo.org](https://www.ilo.org/ilostat-files/ISCO/newdocs-08-2021/ISCO-08/ISCO-08%20EN%20Structure%20and%20definitions.xlsx) |

The Jobooks crawl reads 39 group pages and 368 unit group pages, with a pause between requests, and takes about 15 minutes the first time. Later runs read the saved pages.

## Occupation

Taiwanjobs codes each posting to a common occupation (通俗職業), a 6-digit code of the Workforce Development Agency. Common occupations are job-board categories, not a statistical classification, so they go through two official steps.

1. **Common occupation to Taiwan SOC.** Each Jobooks unit group page lists its common occupations under 對應通俗職業名稱. The 532 common occupations listed there each belong to exactly one unit group of the Taiwan Standard Occupational Classification, 6th revision. Three codes used on Taiwanjobs (170132, 170133, 170134, 13 postings) are not on any page yet and are left out.
2. **Taiwan SOC to ISCO-08.** The Ministry of Labor table gives the ISCO-08 unit group or groups for each of the 380 Taiwan unit groups. The codes differ between the two (Taiwan 4224 telephone and online customer service is ISCO 4222, for example), so the table is always used. 335 Taiwan codes link to one ISCO-08 group. 45 link to several, some marked as partial.

Where the table gives several ISCO-08 groups, the choice is made in this order.

| Order | Rule | Postings, whole export |
|---|---|---|
| 1 | **Resolution table.** A fixed choice for the common occupation, written in the script with its reason. Some choices depend on the title or the employer | 6,968 |
| 2 | **Same code.** The ISCO-08 code equal to the Taiwan code, when it is one of the links | 770 |
| 3 | **First full link.** The first link in the table not marked as partial | 211 |
| | Single link, no choice needed | 22,143 |

In the four sector files every posting is either a single link (6,057) or from the resolution table (3,660). `ISCO_Source` records the route for every posting. `TW_Common_Occupation` keeps the source code and name, and `TW_SOC_6` the Taiwan unit group.

### Resolution table, sector occupations

| Common occupation | Taiwan SOC | ISCO-08 | Reason |
|---|---|---|---|
| 170113 照顧服務員, care service worker | 5320 | 5321, or 5322 | Health care assistants by default. Home-based personal care workers when the title or employer names home care (居家, 家庭) or the employer is a private household |
| 170115 護理師/護士, nurse | 2220 | 2221 | Registered and licensed nurses are nursing professionals. Midwives have their own titles |
| 170110 診所助理, clinic assistant | 3220 | 3221 | Placed under nursing associate professionals in the Taiwan table |
| 170101 醫師, physician | 2210 | 2211 | No specialty given |
| 170190, 170112, 170121 other hospital staff, hospital administration, respiratory therapist | 2299 | 2269 | Health professionals not elsewhere classified |
| 190301 托育(保母)人員, child care worker | 5310 | 5311 | Child care workers |
| 160104 櫃檯服務人員, counter service | 4222 | 4226, or 4224 | General receptionists. Hotel receptionists when the title or employer names a hotel, inn or guest house |
| 160205 飯店工作人員, hotel staff | 4222 | 4224 | Hotel receptionists |
| 160206 廚師助理, cook's assistant, and 160208 廚務清潔員, kitchen cleaner | 9901 | 9412 | Kitchen helpers |
| 110309 粗工, general labourer | 9312 | 9313 | Building construction labourers |
| 110317, 110312, 110310 scaffolding, aluminium window, fit-out workers | 7119 | 7119 | Building frame workers not elsewhere classified |
| 110311 油漆工, painter | 7131 | 7131 | Painters |
| 110313 噴漆工 and 100311 烤漆人員, spray and baking-finish painters | 7131 | 7132 | Spray painters and varnishers |
| 150105 貨物搬運人員, goods handler | 9330 | 9333 | Freight handlers |

The script holds the full table, including shop, hairdressing, cleaning, farm and sewing occupations outside the four sectors.

### Codes worth knowing

| Common occupation | ISCO-08 | Postings | Note |
|---|---|---|---|
| Occupational safety and health staff (職業安全衛生人員), food hygiene managers (食品衛生管理師) | 2263, 3257 | 262 | ISCO places environmental and occupational health staff in health groups 22 and 32, so they count under healthcare, as in Germany |
| Electronics and machine trades in factories | 7421, 7223, 7212 | 859 | ISCO group 72 is in the construction scope, as in Germany and Canada, so factory trades count under construction |
| Warehouse staff (倉管人員, 倉儲物流人員) and production control clerks (生管助理, 物管／資材) | 4321, 4322 | 1,007 | ISCO minor group 432 is in the logistics scope |

## Sector

The national list is cut into four sector files, so each posting sits in at most one sector. The lists are the same as Canada's.

| Sector | ISCO-08 groups |
|---|---|
| Healthcare | 22, 32, 532 |
| Hospitality | 141, 511, 512, 513, 94, 4224, and cleaners 5151 and 9112 under a condition |
| Construction | 71, 72, 74, 9312, 9313 |
| Logistics & Transport | 831, 832, 833, 8342, 8343, 8344, 835, 9321, 9331, 9332, 9333, 9334, 432 |

Cleaners count as hospitality only when the employer is a hotel or restaurant by the name rules below, or the title or employer name names hotel work (飯店, 旅館, 民宿, 客房, 房務 and similar).

## Employer sector

Taiwanjobs gives the employer name and no industry, so the industry is read from the name with keyword rules. The first rule that matches wins.

| Order | Name contains | Employer_Category | ISIC Rev.4 |
|---|---|---|---|
| 1 | Surname plus 先生, 小姐 or 女士 only | Private households as employers | 97 |
| 2 | 人力派遣, 人力資源, 人力仲介, 派遣, 仲介 | Employment and placement agencies | 78 |
| 3 | 居家, 日間照顧, 日照, 社區式, 社會福利, 托嬰, 身心障礙 and similar | Social work activities without accommodation | 88 |
| 4 | 護理之家, 養護, 安養, 長期照顧, 長照 and similar | Residential care activities | 87 |
| 5 | 醫院, 診所, 牙醫, 藥局, 療養院 and similar | Human health activities | 86 |
| 6 | 飯店, 酒店, 旅館, 民宿, 渡假 and similar | Accommodation | 55 |
| 7 | 餐廳, 餐飲, 小吃, 咖啡, 烘焙 and similar | Food and beverage service activities | 56 |
| 8 | 營造, 土木, 建設, 裝潢, 水電, 工程行, 冷氣 and similar | Construction | F |
| 9 | 物流, 運輸, 貨運, 快遞, 倉儲, 客運, 供應鏈 and similar | Transportation and storage | H |
| 10 | 學校, 大學, 幼兒園, 補習班, 教育 and similar | Education | 85 |
| 11 | 保全 | Security and investigation activities | 80 |
| 12 | 清潔, 環保, 資源回收 | Services to buildings and landscape activities | 81 |
| 13 | 美髮, 美容, 美甲, SPA | Other personal service activities | 96 |
| 14 | 銀行, 保險, 證券 | Financial and insurance activities | K |
| 15 | 公所, 政府, 警察 and similar | Public administration and defence | O |
| 16 | 汽車, 機車行 | Wholesale and retail trade, repair of motor vehicles | G |
| 17 | 百貨, 超市, 商行, 商店, 門市 | Retail trade | 47 |
| 18 | 科技, 電子, 工業, 製造, 機械, 金屬, 精密 and similar | Manufacturing | C |
| 19 | 農場, 漁業, 畜牧, 養殖 and similar | Agriculture, forestry and fishing | A |

Home care providers (居家長照機構) are checked before residential care, because many are long-term care providers that serve people at home. Matched postings get confidence Medium. Unmatched postings are "Not specified" with confidence Low and are still counted (`employerCategoryOptional` in `sectors.js`), which is 36% of the postings in the four sectors. Charts that name a leading employer sector skip "Not specified" when a known sector is present.

## Other fields

| Column | Rule |
|---|---|
| `Job_Title` | `OCCU_DESC` as written, in Chinese. Blank titles take the common occupation name. A machine translation (opus-mt Chinese to English) was tested and left out because it got too many short job titles wrong |
| `State` | City or county, the first three characters of `CITYNAME` with 臺 written 台, in the English names of the map |
| `City` | The district |
| `Date_Posted` | `TRANDATE`, the last update date |
| `Date_Scraped` | The export date, taken from the file name or `--date` |
| `Employment_type` | Full-time or Part-time |
| `Work_Type` | Not specified (not in the source) |
| `Posting_Source` | Taiwanjobs |
| `Salary_Min_Monthly_TWD`, `Salary_Max_Monthly_TWD` | Monthly pay as given. Daily pay times 21.7, hourly pay times 173.3. Postings paid by qualification give a regular monthly wage of at least NT$40,000, which is kept as the minimum (547 sector postings). Piece-rate pay (61) is left empty |
| `Salary_Type` | `SALARYCD` as given |
| `Vacancy_Count` | `JOB_PERSON` |
| `Application_Deadline` | `STOP_DATE` as a date, or "Until filled" (1,058 sector postings) |
| `Education`, `Experience` | Translated from the source's fixed values, for example 高職 as vocational high school and 2年以上 as 2+ years |
| `Job_ID` | `TW-` plus the posting's HIRE_ID from its address |

Left empty because they exist only for Germany: `KldB_5`, `German_CEFR_Level`, `Visa_Sponsorship_Flag`, `Relocation_Support_Flag`, `BA_Hard_To_Fill_Flag`, `Days_Open`, `Salary_Min_Monthly_EUR`, `Salary_Max_Monthly_EUR`.

## Duplicates

Postings are deduplicated on their address (`URL_QUERY`). The export has no repeated address.
