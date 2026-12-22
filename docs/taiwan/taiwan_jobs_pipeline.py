"""Taiwan: Taiwanjobs vacancy list to the dashboard schema.

Reads a JSON export of the Taiwanjobs (台灣就業通) vacancy list published by the
Workforce Development Agency, Ministry of Labor (MOL open data, dataset
A17000000J-030144, Open Government Data License version 1.0; API description at
https://apiservice.mol.gov.tw/OdService/openapi/OAS.html and
https://free.taiwanjobs.gov.tw/webservice_taipei/A17000000J-030144-Taiwanjobs-OpenData.pdf),
codes every posting to ISCO-08, assigns it to one of the four dashboard sectors,
and writes data-private/taiwan/<sector>.csv in the same column order as the
Germany files, plus a few Taiwan columns.

Usage:
  python3 scripts/taiwan_jobs_pipeline.py taiwan_jobs_2026-12-22.json \
      [--ref ref_cache_dir] [--out data-private/taiwan] [--date 2026-12-22]

Reference tables are downloaded on first use and cached in --ref:
  jobooks/        Jobooks (工作百科, Workforce Development Agency) standard
                  occupation pages. Each Taiwan Standard Occupational
                  Classification (6th revision) unit group page lists the
                  Taiwanjobs common occupation codes (通俗職業) that belong to it.
  soc6_isco08.pdf MOL table matching the Taiwan Standard Occupational
                  Classification (6th revision) to ISCO-08.
  isco08_en.xlsx  ILO ISCO-08 structure, English titles.

Occupation coding
  Each posting carries a 6-digit Taiwanjobs common occupation code (CJOB2_COUNT).
  1. The Jobooks pages give the Taiwan SOC 6th revision unit group for it.
     Every common code belongs to exactly one unit group.
  2. The MOL table gives the ISCO-08 unit group(s) for that Taiwan code.
     Where it gives one, that code is used.
  3. Where it gives several, the choice is made in this order:
       a. resolution table for the common occupation (COMMON_RESOLVE below),
          some with a title or employer condition, each with its reason;
       b. the ISCO-08 code equal to the Taiwan code, when it is one of the links;
       c. the first link not marked as partial in the MOL table.
  ISCO_Source records the route for every posting.

Employer sector
  The source has the employer name but no industry. The industry is read from
  the employer name with fixed keyword rules (EMPLOYER_RULES), in order. Names of
  the form "<surname>先生" or "<surname>小姐" are private individuals hiring for
  their household. Postings that match no rule are "Not specified".
"""
import argparse, csv, html, json, re, subprocess, sys, time
from collections import Counter, defaultdict
from pathlib import Path

REF_URLS = {
    "soc6_isco08.pdf": "https://statdb.mol.gov.tw/html/svy12/7.0%E7%AC%AC6%E6%AC%A1%E4%BF%AE%E8%A8%82%E7%89%88"
                       "%E8%88%87%E5%9C%8B%E9%9A%9B%E8%81%B7%E6%A5%AD%E6%A8%99%E6%BA%96%E5%88%86%E9%A1%9E"
                       "%E5%B0%8D%E7%85%A7%E8%A1%A8.pdf",
    "isco08_en.xlsx": "https://www.ilo.org/ilostat-files/ISCO/newdocs-08-2021/ISCO-08/"
                      "ISCO-08%20EN%20Structure%20and%20definitions.xlsx",
}
JOBOOKS = "https://jobooks.taiwanjobs.gov.tw/"

def curl(url, path):
    r = subprocess.run(["curl", "-s", "-L", "-m", "60", "-o", str(path), url])
    if r.returncode or not path.exists() or path.stat().st_size == 0:
        sys.exit(f"Could not download {url}. Save it by hand as {path}.")

def fetch(ref, name):
    p = ref / name
    if not p.exists():
        ref.mkdir(parents=True, exist_ok=True); curl(REF_URLS[name], p)
    return p

# ---------------------------------------------------------------- reference tables
def load_common_to_soc(ref):
    """Common occupation code -> Taiwan SOC 6th revision unit group, from Jobooks."""
    d = ref / "jobooks"; d.mkdir(parents=True, exist_ok=True)
    def page(url, fn):
        p = d / fn
        if not p.exists():
            curl(JOBOOKS + url, p); time.sleep(0.3)
        return p.read_text("utf-8", errors="replace")
    units = {}
    for n in range(42, 81):   # the 2-digit group list pages
        t = page(f"News3.aspx?n={n}&sms=0", f"list_{n}.html")
        for h, title in re.findall(r'href="(News3_Content\.aspx\?[^"]*)"[^>]*title="([^"]*)"', t):
            m = re.match(r"(\d{4})\s+(.*)", title.strip())
            if m:
                units[m.group(1)] = (html.unescape(h), m.group(2))
    out, names = {}, {}
    for code, (h, name) in sorted(units.items()):
        s = re.search(r"s=(\d+)", h).group(1)
        t = page(h, f"unit_{code}_{s}.html")
        i = t.find("對應通俗職業名稱")
        seg = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", t[i:i + 20000]))) if i >= 0 else ""
        names[code] = name
        for c in re.findall(r"\b(\d{6})\s*[^\s\d]", seg):
            out.setdefault(c, code)
    return out, names

def load_soc6_isco08(ref):
    """Taiwan SOC 6th revision unit group -> ISCO-08 links, from the MOL table."""
    txt = ref / "soc6_isco08.txt"
    if not txt.exists():
        subprocess.run(["pdftotext", "-layout", str(fetch(ref, "soc6_isco08.pdf")), str(txt)], check=True)
    m, cur = defaultdict(list), None
    for line in txt.read_text("utf-8").splitlines():
        if "修訂版" in line or "大類中類" in line:
            continue
        for mm in re.finditer(r"(\*?)\b(\d{4})\b", line):
            if mm.start(2) < 30:      # left half of the page: Taiwan code
                cur = mm.group(2); m.setdefault(cur, [])
            elif cur:                 # right half: ISCO-08 code, * = partial match
                m[cur].append({"isco": mm.group(2), "partial": bool(mm.group(1))})
    return m

def load_isco_names(ref):
    import openpyxl
    ws = openpyxl.load_workbook(fetch(ref, "isco08_en.xlsx"), read_only=True).worksheets[0]
    def sentence(s):   # ILO titles are in title case; the other countries use sentence case
        w = re.sub(r"\s+", " ", str(s)).strip().split(" ")
        return " ".join([w[0]] + [x if x.isupper() and len(x) > 1 else x.lower() for x in w[1:]])
    return {str(r[1]): sentence(r[2]) for r in ws.iter_rows(min_row=2, values_only=True)
            if r[1] and len(str(r[1])) in (2, 4)}

# ---------------------------------------------------------------- occupation
# Common occupations whose Taiwan unit group links to several ISCO-08 groups.
# code: (ISCO-08, reason) or (default ISCO, reason, [(regex on title or employer, ISCO), ...])
COMMON_RESOLVE = {
    "170113": ("5321", "Care service workers (照顧服務員) work in care homes, hospitals and homes. Health care "
                       "assistants (5321) by default, home-based personal care workers (5322) when the title "
                       "or employer names home care (居家, 家庭) or the employer is a private household",
               [(r"居家|家庭|^.{1,2}(先生|小姐)$", "5322")]),
    "170115": ("2221", "Registered and licensed nurses (護理師/護士) are nursing professionals. Midwives (2222) "
                       "have their own titles"),
    "170110": ("3221", "Clinic assistants are placed under nursing associate professionals in the Taiwan table"),
    "170101": ("2211", "The title gives no specialty, so generalist medical practitioners"),
    "170190": ("2269", "Other hospital staff: health professionals not elsewhere classified"),
    "170112": ("2269", "Hospital administration staff: health professionals not elsewhere classified"),
    "170121": ("2269", "Respiratory therapists are health professionals not elsewhere classified in ISCO-08"),
    "190301": ("5311", "Child care workers (托育, 保母)"),
    "160104": ("4226", "Counter service staff are general receptionists (4226), hotel receptionists (4224) when "
                       "the title or employer names a hotel, inn or guest house",
               [(r"飯店|酒店|旅館|旅店|旅社|民宿|會館|渡假|度假|客棧|行館|hotel|Hotel|HOTEL", "4224")]),
    "160205": ("4224", "Hotel staff (飯店工作人員) listed under receptionists are hotel receptionists"),
    "060102": ("4225", "Customer service staff answer enquiries (inquiry clerks)"),
    "010205": ("4226", "Reception staff are general receptionists"),
    "060203": ("5223", "Shop counter and store staff are shop sales assistants"),
    "060202": ("5223", "Store floor staff are shop sales assistants"),
    "060103": ("5223", "After-sales service staff in shops are shop sales assistants"),
    "020305": ("5223", "Car and motorcycle sales staff are shop sales assistants"),
    "170202": ("5141", "Hair technicians are hairdressers"),
    "170207": ("5141", "Hairdressing assistants are hairdressers"),
    "170201": ("5142", "Beauty technicians are beauticians"),
    "170208": ("5142", "Beauty and aroma therapists are beauticians and related workers"),
    "160206": ("9412", "Cook's assistants are kitchen helpers"),
    "160208": ("9412", "Kitchen cleaners are kitchen helpers"),
    "110309": ("9313", "General labourers (粗工) on building sites are building construction labourers"),
    "090216": ("9329", "Manual assembly labourers are manufacturing labourers not elsewhere classified"),
    "090217": ("9329", "Home piece workers are manufacturing labourers not elsewhere classified"),
    "150105": ("9333", "Goods handlers are freight handlers"),
    "190102": ("9611", "Cleaners and recycling staff collect garbage and recycling"),
    "110317": ("7119", "Scaffolding workers are building frame workers not elsewhere classified"),
    "110312": ("7119", "Aluminium door and window workers are building frame workers not elsewhere classified"),
    "110310": ("7119", "Fit-out workers are building frame workers not elsewhere classified"),
    "110311": ("7131", "Painters"),
    "110313": ("7132", "Spray painters"),
    "100311": ("7132", "Baking-finish painters are spray painters and varnishers"),
    "220101": ("9629", "Part-time staff with no stated trade are elementary workers not elsewhere classified"),
    "190103": ("9629", "Janitors (工友) are elementary workers not elsewhere classified"),
    "180105": ("9629", "Car park attendants are elementary workers not elsewhere classified"),
    "200301": ("6223", "Deep-sea fishery workers"),
    "200102": ("6113", "Horticultural growers"),
    "200101": ("6111", "Field crop growers"),
    "200103": ("6113", "Seedling growers are nursery growers"),
    "100314": ("7533", "Sewing workers"),
    "100312": ("7533", "Sewing machine operators listed here are sewing workers"),
}

def resolve(common, title, employer, tw, links):
    if not links:
        return None, "", ""
    if len(links) == 1:
        return links[0]["isco"], "single link", ""
    codes = [l["isco"] for l in links]
    if common in COMMON_RESOLVE:
        rule = COMMON_RESOLVE[common]
        pick = rule[0]
        for rx, alt in (rule[2] if len(rule) > 2 else []):
            if re.search(rx, title) or re.search(rx, employer):
                pick = alt; break
        if pick in codes:
            return pick, "resolution table", rule[1]
    if tw in codes:
        return tw, "same code as the Taiwan unit group", ""
    full = [l["isco"] for l in links if not l["partial"]]
    return (full or codes)[0], "first full link", ""

# ---------------------------------------------------------------- sectors
# The national file is cut into four sector files, so each posting sits in one
# sector only. Same lists as Canada. 2-digit entries match a sub-major group,
# 3-digit a minor group, 4-digit a unit group.
SECTOR_SCOPE = {
    "healthcare":   ["22", "32", "532"],
    "hospitality":  ["141", "511", "512", "513", "94", "4224", "5151", "9112"],
    "construction": ["71", "72", "74", "9312", "9313"],
    "logistics":    ["831", "832", "833", "8342", "8343", "8344", "835", "9321", "9331", "9332", "9333", "9334", "432"],
}
SECTOR_LABEL = {"healthcare": "Healthcare", "hospitality": "Hospitality", "construction": "Construction",
                "logistics": "Logistics & Transport"}
HOTEL = r"飯店|酒店|旅館|旅店|旅社|民宿|會館|渡假|度假|客棧|行館|客房|房務|hotel|Hotel|HOTEL"

def sector_of(isco, isic2, title, employer):
    for s, scope in SECTOR_SCOPE.items():
        if any(isco.startswith(p) for p in scope):
            if s == "hospitality" and isco in ("5151", "9112"):
                if not (isic2 in ("55", "56") or re.search(HOTEL, title) or re.search(HOTEL, employer)):
                    continue
            return s
    return None

# ---------------------------------------------------------------- employer sector
# (regex on employer name, ISIC Rev.4 code, category shown on the dashboard). First match wins.
EMPLOYER_RULES = [
    (r"^[\u4e00-\u9fff]{1,2}(先生|小姐|女士)$", "97", "Private households as employers"),
    (r"人力派遣|人力資源|人力仲介|人力銀行|派遣|仲介", "78", "Employment and placement agencies"),
    (r"居家|日間照顧|日照|社區長照|社區式|社會福利|社福|托嬰|身心障礙|早療|兒童福利", "88", "Social work activities without accommodation"),
    (r"護理之家|養護|安養|長期照顧|長照|老人福利|老人長期|教養院|榮譽國民之家|住宿機構", "87", "Residential care activities"),
    (r"醫院|醫療社團|醫療財團|診所|牙醫|醫事|檢驗所|藥局|藥師|物理治療所|醫學中心|衛生所|療養院", "86", "Human health activities"),
    (HOTEL, "55", "Accommodation"),
    (r"餐廳|餐飲|餐館|小吃|食堂|麵館|麵店|火鍋|燒肉|牛排|咖啡|茶飲|飲料|早餐|便當|美食|料理|壽司|拉麵|烘焙|麵包|小館|食品館", "56", "Food and beverage service activities"),
    (r"營造|土木|建設|建築|裝潢|室內裝修|水電|空調工程|機電|鋼構|防水|工程行|工程有限|工程股份|冷氣|混凝土", "F", "Construction"),
    (r"物流|運輸|貨運|快遞|倉儲|客運|航運|海運|空運|報關|通運|搬家|交通|供應鏈", "H", "Transportation and storage"),
    (r"大學|學校|國民小學|國民中學|高級中學|中學|幼兒園|補習班|文理|教育|學苑|書院", "85", "Education"),
    (r"保全", "80", "Security and investigation activities"),
    (r"清潔|環境衛生|環保|資源回收", "81", "Services to buildings and landscape activities"),
    (r"美髮|髮廊|髮型|美容|美甲|SPA|spa|沙龍", "96", "Other personal service activities"),
    (r"銀行|保險|證券|金控|投信|期貨", "K", "Financial and insurance activities"),
    (r"公所|市政府|縣政府|政府|立法院|監獄|看守所|地方法院|國軍|警察", "O", "Public administration and defence; compulsory social security"),
    (r"汽車|機車行|車業", "G", "Wholesale and retail trade; repair of motor vehicles and motorcycles"),
    (r"百貨|超市|量販|便利商店|超商|藥妝|商行|商店|門市|零售", "47", "Retail trade"),
    (r"科技|電子|電機|工業|製造|塑膠|機械|金屬|鋼鐵|紡織|化學|化工|材料|精密|半導體|光電|印刷|食品股份|食品有限|食品工廠|工廠|鋼|紙業|紙器|精機|生技", "C", "Manufacturing"),
    (r"農場|農園|牧場|漁業|農產|農業|畜牧|養殖|果園", "A", "Agriculture, forestry and fishing"),
]
CORE_TYPE = {"86": "Hospital, clinic or practice", "87": "Care home", "88": "Social care provider",
             "55": "Hotel or guest house", "56": "Restaurant or caterer", "78": "Staffing / recruitment agency",
             "F": "Construction firm", "H": "Transport and logistics firm", "97": "Private household"}

def employer_sector(name):
    for rx, code, label in EMPLOYER_RULES:
        if re.search(rx, name):
            return label, code
    return "Not specified", ""

# ---------------------------------------------------------------- regions
REGION = {"台北市": "Taipei City", "新北市": "New Taipei City", "桃園市": "Taoyuan City", "台中市": "Taichung City",
          "台南市": "Tainan City", "高雄市": "Kaohsiung City", "基隆市": "Keelung City", "新竹市": "Hsinchu City",
          "嘉義市": "Chiayi City", "新竹縣": "Hsinchu County", "苗栗縣": "Miaoli County", "彰化縣": "Changhua County",
          "南投縣": "Nantou County", "雲林縣": "Yunlin County", "嘉義縣": "Chiayi County", "屏東縣": "Pingtung County",
          "宜蘭縣": "Yilan County", "花蓮縣": "Hualien County", "台東縣": "Taitung County", "澎湖縣": "Penghu County",
          "金門縣": "Kinmen County", "連江縣": "Lienchiang County"}

# ---------------------------------------------------------------- salary
PAY = {"月薪": 1, "部分工時(月薪)": 1, "時薪": 173.3, "日薪": 21.7}

def monthly(v, per):
    f = PAY.get(per)
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    if not f or v <= 0:
        return None
    m = v * f
    return round(m) if 5000 <= m <= 1000000 else None

EDU = {"不拘": "Not specified", "國小": "Primary school", "國中": "Junior high school", "高中": "Senior high school",
       "高職": "Vocational high school", "專科": "Junior college", "大學": "University", "碩士": "Master's degree",
       "博士": "Doctorate"}

def experience(v):
    if v == "無":
        return "None"
    m = re.match(r"(\d+)年(以上|內)", v or "")
    return (f"{m.group(1)}+ years" if m.group(2) == "以上" else f"Up to {m.group(1)} year") if m else ""

def day(v):
    return f"{v[:4]}-{v[4:6]}-{v[6:8]}" if re.fullmatch(r"\d{8}", v or "") else ""

OUT_COLS = ["Job_Title", "Job_Category", "ISCO_4", "ISCO_3", "ISCO_2", "ISCO_4_name", "State", "City", "Company_Name",
    "Employer_Category", "Date_Posted", "Employment_type", "Salary", "Description", "Requirements", "Benefits",
    "Work_Type", "Sector", "Date_Scraped", "Job_URL", "Job_ID", "ISCO_Source", "ISCO_Reclassified",
    "Employer_Type_Raw", "Employer_ISIC_4", "Employer_ISIC_3", "Employer_ISIC_2", "Employer_Category_ISIC4",
    "Employer_Category_ISIC3", "Employer_Category_ISIC2", "Employer_Category_Confidence_Level",
    "KldB_5", "Skill_Level", "In_ISCO_Scope", "Title_DE", "PLZ", "Days_Open", "Salary_Min_Monthly_EUR",
    "Salary_Max_Monthly_EUR", "Posting_Source", "Core_Employer_Type", "German_CEFR_Level",
    "Visa_Sponsorship_Flag", "Relocation_Support_Flag", "BA_Hard_To_Fill_Flag",
    # Taiwan columns
    "TW_Common_Occupation", "TW_SOC_6", "Vacancy_Count", "Salary_Min_Monthly_TWD", "Salary_Max_Monthly_TWD",
    "Salary_Type", "Application_Deadline", "Education", "Experience"]

def main():
    a = argparse.ArgumentParser()
    a.add_argument("raw"); a.add_argument("--ref", default="ref_cache"); a.add_argument("--out", default="data-private/taiwan")
    a.add_argument("--date", help="collection date YYYY-MM-DD (default: from the file name)")
    a = a.parse_args()
    ref, out = Path(a.ref), Path(a.out); out.mkdir(parents=True, exist_ok=True)
    collected = a.date or (re.search(r"(\d{4}-\d{2}-\d{2})", a.raw) or [None, ""])[1]
    common2soc, soc_names = load_common_to_soc(ref)
    soc2isco, isco_names = load_soc6_isco08(ref), load_isco_names(ref)

    data = json.loads(Path(a.raw).read_text("utf-8-sig"))
    log, route, emp_seen = Counter(), Counter(), Counter()
    rows, seen, files = [], set(), defaultdict(list)
    for r in data:
        log["postings read"] += 1
        url = (r.get("URL_QUERY") or "").strip()
        if url in seen:
            log["duplicate URL"] += 1; continue
        seen.add(url)
        common = (r.get("CJOB2_COUNT") or "").strip()
        title = (r.get("OCCU_DESC") or "").strip() or (r.get("CJOB_NAME2") or "").strip()
        employer = (r.get("COMPNAME") or "").strip()
        tw = common2soc.get(common)
        if not tw:
            log["common occupation code not in Jobooks"] += 1; continue
        isco, how, why = resolve(common, title, employer, tw, soc2isco.get(tw, []))
        if not isco:
            log["Taiwan code not in the ISCO-08 table"] += 1; continue
        route[how] += 1
        cat, isic = employer_sector(employer)
        s = sector_of(isco, isic, title, employer)
        if not s:
            log["outside the four sectors"] += 1; continue
        emp_seen[cat] += 1
        city = (r.get("CITYNAME") or "").strip().replace("臺", "台")
        per = (r.get("SALARYCD") or "").strip()
        smin, smax = monthly(r.get("NT_L"), per), monthly(r.get("NT_U"), per)
        if smin and smax and smax < smin:
            smin, smax = smax, smin
        if per.startswith("依學經歷") and not smin:
            smin = 40000   # the source states a regular monthly wage of at least NT$40,000
        hid = re.search(r"HIRE_ID=(\d+)", url)
        files[s].append({
            "Job_Title": title, "Job_Category": f"{isco_names.get(isco[:2], 'Other occupations')} (ISCO {isco[:2]})",
            "ISCO_4": isco, "ISCO_3": isco[:3], "ISCO_2": isco[:2], "ISCO_4_name": isco_names.get(isco, ""),
            "State": REGION.get(city[:3], ""), "City": city[3:] or city, "Company_Name": employer,
            "Employer_Category": cat, "Date_Posted": day(r.get("TRANDATE")),
            "Employment_type": {"全職": "Full-time", "兼職": "Part-time"}.get((r.get("WK_TYPE") or "").strip(), "Not specified"),
            "Salary": f"{per} {r.get('NT_L', '')}-{r.get('NT_U', '')}".strip(), "Description": r.get("JOB_DETAIL") or "",
            "Requirements": "", "Benefits": "", "Work_Type": "Not specified", "Sector": SECTOR_LABEL[s],
            "Date_Scraped": collected, "Job_URL": url, "Job_ID": "TW-" + (hid.group(1) if hid else str(len(seen))),
            "ISCO_Source": f"Taiwanjobs common occupation {common}, Jobooks to Taiwan SOC 6 {tw}, MOL table to ISCO-08, {how}",
            "ISCO_Reclassified": "No",
            "Employer_Type_Raw": {"78": "Recruitment Agency", "97": "Direct Employer"}.get(isic, "Direct Employer" if isic else ""),
            "Employer_ISIC_4": "", "Employer_ISIC_3": "", "Employer_ISIC_2": isic if isic.isdigit() else "",
            "Employer_Category_ISIC4": "", "Employer_Category_ISIC3": "", "Employer_Category_ISIC2": cat if isic.isdigit() else "",
            "Employer_Category_Confidence_Level": "Medium" if isic else "Low",
            "KldB_5": "", "Skill_Level": "", "In_ISCO_Scope": "True", "Title_DE": "", "PLZ": "", "Days_Open": "",
            "Salary_Min_Monthly_EUR": "", "Salary_Max_Monthly_EUR": "", "Posting_Source": "Taiwanjobs",
            "Core_Employer_Type": CORE_TYPE.get(isic, "Other employer") if isic else "",
            "German_CEFR_Level": "", "Visa_Sponsorship_Flag": "", "Relocation_Support_Flag": "", "BA_Hard_To_Fill_Flag": "",
            "TW_Common_Occupation": f"{common} {(r.get('CJOB_NAME2') or '').strip()}", "TW_SOC_6": f"{tw} {soc_names.get(tw, '')}",
            "Vacancy_Count": (r.get("JOB_PERSON") or "").strip(), "Salary_Min_Monthly_TWD": smin or "",
            "Salary_Max_Monthly_TWD": smax or "", "Salary_Type": per,
            "Application_Deadline": day(r.get("STOP_DATE")) or ("Until filled" if r.get("STOP_DATE") == "額滿為止" else ""),
            "Education": EDU.get((r.get("EDGRDESC") or "").strip(), ""), "Experience": experience((r.get("EXPERIENCE") or "").strip()),
        })
    for s, recs in files.items():
        with open(out / f"{s}.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=OUT_COLS); w.writeheader(); w.writerows(recs)
    summary = {"collected": collected, "log": log, "isco_resolution": route,
               "sector_postings": {s: len(v) for s, v in files.items()}, "employer_categories": emp_seen}
    json.dump(summary, open(out / "pipeline-summary.json", "w"), ensure_ascii=False, indent=1)
    print(json.dumps(summary, ensure_ascii=False, indent=1))

if __name__ == "__main__":
    main()
