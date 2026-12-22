"""Canada: Job Bank postings to the dashboard schema.

Reads the monthly English extracts of "Job Postings Advertised on Canada's
National Job Bank Website" (ESDC, Open Government Licence - Canada,
https://open.canada.ca/data/en/dataset/ea639e28-c0fc-48bf-b5dd-b8899bd43072),
codes every posting to ISCO-08, assigns it to one of the four dashboard sectors,
and writes data-private/canada/<sector>.csv in the same column order as the
Germany files, plus a few Canada columns (NOC codes, salary in CAD).

Usage:
  python3 scripts/canada_jobbank_pipeline.py RAW1.csv [RAW2.csv ...] \
      [--ref ref_cache_dir] [--out data-private/canada]

The raw files are UTF-16, tab-separated, as published. Reference tables are
downloaded from Statistics Canada on first use and cached in --ref.

Occupation coding
  Job Bank gives each posting a NOC 2016 code and a NOC 2021 code. No NOC 2021
  to ISCO-08 table is linked from Statistics Canada's concordance pages
  (checked December 2026). Statistics Canada publishes the NOC 2011
  to ISCO-08 concordance and states that it applies to NOC 2016, whose structure
  is the same. So the NOC 2016 code is converted with that concordance. Where a
  posting has no NOC 2016 code, its NOC 2021 code is taken back to NOC 2016 with
  the official NOC 2016 V1.3 to NOC 2021 V1.0 correspondence first.
  Where a NOC code links to one ISCO code, that code is used. Where it links to
  several, the choice is made in this order:
    1. title match: the posting's Job Bank title contains every word of a title
       listed in the concordance's explanatory note, or of the ISCO title, for one
       link; the longest such match wins. One-word pieces of a longer note are
       not used. Links whose note excludes the title
       ("Except ...") are removed first.
    2. resolution table: for a few NOC codes whose general links tie, a fixed
       choice with its reason (RESOLVE below).
    3. general link: the one link whose note is empty or starts with "Except".
    4. closest wording: the link whose note and title share the most words with
       the NOC title.
"""
import argparse, csv, html, io, json, re, sys, urllib.request
from collections import Counter, defaultdict
from pathlib import Path

REF_URLS = {
    "noc2011_isco08.html": "https://www.statcan.gc.ca/en/subjects/standard/noc/2011/noc2011-isco2008",
    "noc2016_noc2021.csv": "https://www.statcan.gc.ca/en/statistical-programs/document/noc2016v1_3-noc2021v1_0-eng.csv",
    "naics2022_isic4.csv": "https://www.statcan.gc.ca/en/statistical-programs/document/naics-2022-isic4/naics-2022-v1.0-isic4-en.csv",
}

# ---------------------------------------------------------------- sectors
# The dashboard's four sectors, by ISCO-08 group. Germany selects postings by BA
# occupational field and then keeps the sector's ISCO-08 sub-major groups. Canada
# has no such fields, so the same occupations are named here at 2, 3 or 4 digits.
SECTOR_SCOPE = {
    "healthcare":   ["22", "32", "532"],
    "hospitality":  ["141", "511", "512", "513", "94", "4224", "5151", "9112"],
    "construction": ["71", "72", "74", "9312", "9313"],
    "logistics":    ["831", "832", "833", "8342", "8343", "8344", "835",
                     "9321", "9331", "9332", "9333", "9334", "432"],
}
SECTOR_LABEL = {"healthcare": "Healthcare", "hospitality": "Hospitality",
                "construction": "Construction", "logistics": "Logistics & Transport"}
# Cleaning occupations count for hospitality only in a hospitality setting:
# the employer's industry is accommodation and food services, or the title is.
CLEANING_ISCO = {"5151", "9112"}
HOTEL_TITLE_RX = re.compile(r"\b(hotel|motel|room attendant|housekeep|chambermaid|resort|inn)\b", re.I)

def sector_of(isco4, naics, title):
    for s, scope in SECTOR_SCOPE.items():
        if any(isco4.startswith(c) for c in scope):
            if isco4 in CLEANING_ISCO and not (naics == "Accommodation and food services" or HOTEL_TITLE_RX.search(title)):
                return None
            return s
    return None

ISCO2_EN = {"22": "Health Professionals", "32": "Health Associate Professionals", "53": "Personal Care Workers",
            "14": "Hospitality, Retail and Other Services Managers", "51": "Personal Service Workers",
            "91": "Cleaners and Helpers", "94": "Food Preparation Assistants",
            "71": "Building and related trades workers (excluding electricians)",
            "72": "Metal, machinery and related trades workers", "74": "Electrical & Electronic Trades Workers",
            "93": "Labourers in mining, construction, manufacturing and transport",
            "83": "Drivers and mobile plant operators", "43": "Numerical and material recording clerks",
            "42": "Customer Services Clerks"}

# ------------------------------------------------- multi-link resolution table
# Used only when no title match decides (step 2). Each choice follows the
# concordance's own coverage notes and ISCO-08 group definitions.
RESOLVE = {
    "6731": ("9112", "Light duty cleaners work in hotels, offices, hospitals and other establishments (ISCO 9112); "
                     "cleaning in private households is ISCO 9111"),
    "4212": ("3412", "Social and community service workers are social work associate professionals (ISCO 3412); "
                     "community health workers (3253) are a minority of the group"),
    "7452": ("9333", "Material handlers load, unload and move goods (ISCO 9333 freight handlers); "
                     "forklift titles are matched to 8344 by title"),
    "1521": ("4321", "Shippers and receivers are shipping and receiving clerks, which ISCO places in 4321 stock clerks"),
    "6711": ("9412", "Most titles in this group are kitchen helpers and dishwashers (ISCO 9412); "
                     "counter attendant and fast food titles are matched by title"),
    "6421": ("5223", "Retail salespersons work in shops (ISCO 5223 shop sales assistants)"),
    "8431": ("9213", "General farm workers cover crop and livestock work (ISCO 9213 mixed crop and livestock farm labourers)"),
    "6313": ("4224", "Hotel, motel and guest service supervisors are hotel front desk supervisors in the concordance note "
                     "(ISCO 4224); applied only to titles naming a hotel, motel, resort, guest services or front desk",
             r"\b(hotel|motel|resort|guest service|front desk)"),
}
# Extra title phrases for links whose ISCO title uses different words than Job Bank titles.
TITLE_ALIASES = {"8344": ["forklift", "lift truck"], "9412": ["dishwasher"], "5246": ["counter attendant"],
                 "9411": ["fast food"], "4224": ["front desk"], "5152": ["housekeeper"]}

STOP = {"and", "or", "the", "of", "in", "a", "an", "for", "to", "nec", "n.e.c", "other", "related", "etc"}

def norm_words(s):
    s = re.sub(r"\(.*?\)", " ", s.lower())
    out = []
    for w in re.findall(r"[a-zà-ÿ]+", s):
        if w in STOP:
            continue
        if len(w) > 3 and w.endswith("ies"):
            w = w[:-3] + "y"
        elif len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
            w = w[:-1]
        out.append(w)
    return out

def phrases(text):
    """Title phrases in a concordance note. Split on commas and semicolons; split
    on "and" only when every piece keeps at least two words, so "contractors and
    supervisors" stays one phrase and is not read as two single words."""
    out = []
    for part in re.split(r",|;", re.sub(r"\(.*?\)", " ", text)):
        pieces = [norm_words(x) for x in re.split(r"\band\b|/", part)]
        if len(pieces) > 1 and all(len(x) >= 2 for x in pieces):
            out += pieces
        else:
            w = norm_words(part)
            if w: out.append(w)
    return out

# ---------------------------------------------------------------- references
def fetch(ref, name):
    p = ref / name
    if not p.exists():
        req = urllib.request.Request(REF_URLS[name], headers={"User-Agent": "GATI-research/1.0"})
        p.write_bytes(urllib.request.urlopen(req, timeout=120).read())
    return p

def load_concordance(ref):
    t = fetch(ref, "noc2011_isco08.html").read_text(encoding="utf-8", errors="ignore")
    tb = t[t.index("<table"):t.index("</table>")]
    links, cur = defaultdict(list), None
    for tr in re.findall(r"<tr.*?</tr>", tb, re.S):
        cells = [html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", c))).strip()
                 for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", tr, re.S)]
        if len(cells) == 6 and re.fullmatch(r"\d{4}", cells[0]):
            cur = (cells[0], cells[1]); part, isco, it, note = cells[2:]
        elif len(cells) == 4 and cur and re.fullmatch(r"\d{4}", cells[1]):
            part, isco, it, note = cells
        else:
            continue
        links[cur[0]].append({"noc_title": cur[1], "isco": isco, "isco_title": it, "note": note})
    return links

def load_noc21_to_16(ref):
    m = defaultdict(list)
    with open(fetch(ref, "noc2016_noc2021.csv"), encoding="utf-8-sig") as f:
        for r in csv.reader(f):
            if len(r) >= 4 and re.fullmatch(r"\d{4}", r[0].strip()) and re.fullmatch(r"\d{5}", r[3].strip()):
                if r[0].strip() not in m[r[3].strip()]:
                    m[r[3].strip()].append(r[0].strip())
    return m

# Job Bank's NAICS values are a mix of NAICS sectors and subsectors. Each is
# matched to the NAICS codes it covers; the ISIC Rev.4 division (or section) that
# most of those codes map to in Statistics Canada's NAICS 2022 to ISIC Rev.4
# concordance becomes the employer category.
NAICS_PREFIX = {
    "Accommodation and food services": ["72"], "Construction": ["23"], "Retail trade": ["44", "45"],
    "Manufacturing": ["31", "32", "33"], "Agriculture, forestry, fishing and hunting": ["11"],
    "Health care and social assistance": ["62"], "Private households": ["814"],
    "Transportation and warehousing": ["48", "49"], "Repair and maintenance": ["811"],
    "Professional, scientific and technical services": ["54"], "Educational services": ["61"],
    "Wholesale trade": ["41"], "Administrative and support services": ["561"],
    "Personal and laundry services": ["812"], "Arts, entertainment and recreation": ["71"],
    "Employment services": ["5613"], "Real estate and rental and leasing": ["53"],
    "Finance and insurance": ["52"], "Information and cultural industries": ["51"],
    "Public administration": ["91"], "Utilities": ["22"],
    "Waste management and remediation services": ["562"], "Mining and oil and gas extraction": ["21"],
    "Management of Companies and Enterprises": ["55"],
    "Religious, grant-making, civic, and professional and similar organizations": ["813"],
}
ISIC_SECTION = {"A": "Agriculture, forestry and fishing", "B": "Mining and quarrying", "C": "Manufacturing",
    "D": "Electricity, gas, steam and air conditioning supply", "E": "Water supply; sewerage, waste management and remediation activities",
    "F": "Construction", "G": "Wholesale and retail trade; repair of motor vehicles and motorcycles",
    "H": "Transportation and storage", "I": "Accommodation and food service activities", "J": "Information and communication",
    "K": "Financial and insurance activities", "L": "Real estate activities", "M": "Professional, scientific and technical activities",
    "N": "Administrative and support service activities", "O": "Public administration and defence; compulsory social security",
    "P": "Education", "Q": "Human health and social work activities", "R": "Arts, entertainment and recreation",
    "S": "Other service activities", "T": "Activities of households as employers", "U": "Activities of extraterritorial organizations"}
ISIC_DIVISION = {"78": "Employment activities", "97": "Activities of households as employers of domestic personnel",
                 "55": "Accommodation", "56": "Food and beverage service activities", "86": "Human health activities",
                 "87": "Residential care activities", "88": "Social work activities without accommodation",
                 "41": "Construction of buildings", "43": "Specialised construction activities", "47": "Retail trade",
                 "46": "Wholesale trade", "49": "Land transport and transport via pipelines", "52": "Warehousing and support activities for transportation",
                 "95": "Repair of computers and personal and household goods", "96": "Other personal service activities",
                 "94": "Activities of membership organizations", "70": "Activities of head offices; management consultancy activities",
                 "85": "Education", "84": "Public administration and defence; compulsory social security"}

def load_naics_isic(ref):
    rows = []
    with open(fetch(ref, "naics2022_isic4.csv"), encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            code = (r.get("ISIC Rev. 4 Code") or "").strip().rstrip("*")
            n = (r.get("NAICS Canada 2022 Version 1.0 Code") or "").strip()
            if re.fullmatch(r"[A-U]\d{4}", code) and re.fullmatch(r"\d{6}", n):
                rows.append((n, code[0], code[1:3]))
    out = {}
    for label, prefixes in NAICS_PREFIX.items():
        sel = [r for r in rows if any(r[0].startswith(p) for p in prefixes)]
        if not sel:
            continue
        sec, sn = Counter(r[1] for r in sel).most_common(1)[0]
        div, dn = Counter(r[2] for r in sel).most_common(1)[0]
        if dn / len(sel) >= 0.9 and div in ISIC_DIVISION:
            out[label] = {"category": ISIC_DIVISION[div], "isic2": div, "level": "division", "share": round(dn / len(sel), 3)}
        elif sn / len(sel) < 0.75:
            # no ISIC section covers three quarters of the codes: keep the NAICS label
            out[label] = {"category": label + " (NAICS)", "isic2": "", "level": "NAICS only", "share": round(sn / len(sel), 3)}
        else:
            out[label] = {"category": ISIC_SECTION[sec], "isic2": "", "level": "section " + sec, "share": round(sn / len(sel), 3)}
    return out

# Display names for Employer_Category. The dashboard drops the word "activities"
# from category names, which would leave "Employment" or "of households ...".
# The official ISIC division name stays in Employer_Category_ISIC2.
DISPLAY = {"Employment activities": "Employment and placement agencies",
           "Activities of households as employers of domestic personnel": "Private households as employers",
           "Activities of households as employers": "Private households as employers",
           "Activities of membership organizations": "Membership organizations",
           "Activities of head offices; management consultancy activities": "Head offices and management consultancy"}

CORE_TYPE = {"Human health and social work activities": "Health and social care employer",
             "Human health activities": "Hospital, clinic or practice", "Accommodation and food service activities": "Hotel, restaurant or caterer",
             "Employment activities": "Staffing / recruitment agency", "Construction": "Construction firm",
             "Transportation and storage": "Transport and logistics firm",
             "Activities of households as employers of domestic personnel": "Private household"}

# ---------------------------------------------------------------- coding
def resolve_isco(noc16, title, links):
    L = links.get(noc16)
    if not L:
        return None, None, "no concordance entry"
    if len(L) == 1:
        return L[0], "single link", ""
    tw = set(norm_words(title))
    keep = []
    for l in L:
        if l["note"].lower().startswith("except"):
            exc = phrases(l["note"][6:])
            if any(set(p) <= tw for p in exc):
                continue
        keep.append(l)
    best, blen = [], 0
    for l in keep:
        # one-word phrases cut from a longer note are too loose ("Supervisors, motor
        # transport ..."); a note that is a single word ("Machinists") is kept
        note_ph = [] if l["note"].lower().startswith("except") else phrases(l["note"])
        cands = [p for p in note_ph if len(p) >= 2 or len(note_ph) == 1]
        cands += phrases(l["isco_title"]) + [norm_words(a) for a in TITLE_ALIASES.get(l["isco"], [])]
        m = max((len(p) for p in cands if p and set(p) <= tw), default=0)
        if m > blen:
            best, blen = [l], m
        elif m == blen and m:
            best.append(l)
    if len(best) == 1:
        return best[0], "title matched to concordance", ""
    if noc16 in RESOLVE:
        rule = RESOLVE[noc16]
        hit = [l for l in keep if l["isco"] == rule[0]]
        if hit and (len(rule) < 3 or re.search(rule[2], title, re.I)):
            return hit[0], "resolution table", rule[1]
    gen = [l for l in keep if not l["note"] or l["note"].lower().startswith("except")]
    if len(gen) == 1:
        return gen[0], "general link", ""
    nw = set(norm_words(L[0]["noc_title"]))
    pool = gen or keep
    pool = sorted(pool, key=lambda l: (-len(nw & set(norm_words(l["note"] + " " + l["isco_title"]))), l["isco"]))
    return pool[0], "closest wording", ""

def monthly(v, per):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    f = {"Hour": 173.3, "Day": 21.7, "Week": 4.33, "Bi-weekly": 2.167, "Month": 1, "Year": 1 / 12}.get(per)
    if not f or v <= 0:
        return None
    m = v * f
    return round(m) if 500 <= m <= 40000 else None

OUT_COLS = ["Job_Title", "Job_Category", "ISCO_4", "ISCO_3", "ISCO_2", "ISCO_4_name", "State", "City", "Company_Name",
    "Employer_Category", "Date_Posted", "Employment_type", "Salary", "Description", "Requirements", "Benefits",
    "Work_Type", "Sector", "Date_Scraped", "Job_URL", "Job_ID", "ISCO_Source", "ISCO_Reclassified",
    "Employer_Type_Raw", "Employer_ISIC_4", "Employer_ISIC_3", "Employer_ISIC_2", "Employer_Category_ISIC4",
    "Employer_Category_ISIC3", "Employer_Category_ISIC2", "Employer_Category_Confidence_Level",
    "KldB_5", "Skill_Level", "In_ISCO_Scope", "Title_DE", "PLZ", "Days_Open", "Salary_Min_Monthly_EUR",
    "Salary_Max_Monthly_EUR", "Posting_Source", "Core_Employer_Type", "German_CEFR_Level",
    "Visa_Sponsorship_Flag", "Relocation_Support_Flag", "BA_Hard_To_Fill_Flag",
    # Canada columns
    "NOC_2021", "NOC_2016", "Vacancy_Count", "Salary_Min_Monthly_CAD", "Salary_Max_Monthly_CAD",
    "Official_Language", "Education", "Experience"]

def na(v):
    v = (v or "").strip()
    return "" if v in ("NA", "*No data") else v

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("raw", nargs="+")
    ap.add_argument("--ref", default="ref_canada")
    ap.add_argument("--out", default="data-private/canada")
    a = ap.parse_args()
    ref = Path(a.ref); ref.mkdir(parents=True, exist_ok=True)
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    links, n21to16, naics = load_concordance(ref), load_noc21_to_16(ref), load_naics_isic(ref)

    rows, seen, log = [], set(), Counter()
    for path in a.raw:
        text = Path(path).read_bytes().decode("utf-16")
        rdr = csv.DictReader(io.StringIO(text), delimiter="\t", quoting=csv.QUOTE_NONE)
        for r in rdr:
            log["rows read"] += 1
            pid = r["WIC Job Location Snapshot ID"].strip()
            if pid in seen:
                log["duplicate id"] += 1; continue
            seen.add(pid)
            rows.append(r)

    by_sector, isco_src, noc_src, naics_seen = defaultdict(list), Counter(), Counter(), Counter()
    for r in rows:
        title = na(r["Job Title"]); noc16 = na(r["NOC 2016 Code"]); noc21 = na(r["NOC21 Code"])
        src16 = "NOC 2016"
        if not noc16 and noc21 in n21to16:
            noc16 = n21to16[noc21][0]; src16 = "NOC 2021 via NOC 2016 correspondence"
        if not noc16:
            log["no occupation code"] += 1; continue
        link, how, why = resolve_isco(noc16, title, links)
        if not link:
            log["NOC code not in concordance"] += 1; continue
        isco = link["isco"]; nai = na(r["NAICS"])
        s = sector_of(isco, nai, title)
        isco_src[how] += 1; noc_src[src16] += 1
        if not s:
            log["outside the four sectors"] += 1; continue
        agency = na(r["Placement Agency"])
        if agency == "Yes":
            cat, isic2, conf = "Employment activities", "78", "High"
        elif nai in naics:
            cat, isic2, conf = naics[nai]["category"], naics[nai]["isic2"], "Medium"
        else:
            cat, isic2, conf = "Not specified", "", "Low"
        naics_seen[nai or "NA"] += 1
        smin = monthly(na(r["Salary Minimum"]), na(r["Salary Per"])); smax = monthly(na(r["Salary Maximum"]), na(r["Salary Per"]))
        if smin and smax and smax < smin:
            smin, smax = smax, smin
        et = {"Full time": "Full-time", "Part time": "Part-time", "Part time leading to full time": "Part-time"}.get(na(r["Employment Type"]), "Not specified")
        tele = na(r["Employment Term Telework"])
        orig = na(r["Original Job Title"])
        date = na(r["First Posting Date"]).replace("/", "-")
        month_end = {"10": "2026-10-31", "11": "2026-11-30"}.get(date[5:7], date)
        req = []
        for lab, col in (("Education", "Education LOS"), ("Experience", "Experience Level"), ("Language", "Official Language")):
            if na(r[col]): req.append(f"{lab}: {na(r[col])}")
        teer = noc21[1] if len(noc21) == 5 else ""
        rec = {
            "Job_Title": title[:1].upper() + title[1:], "Job_Category": f"{ISCO2_EN.get(isco[:2], 'Other occupations')} (ISCO {isco[:2]})",
            "ISCO_4": isco, "ISCO_3": isco[:3], "ISCO_2": isco[:2], "ISCO_4_name": link["isco_title"],
            "State": "Quebec" if r["Province/Territory"].strip() == "Québec" else na(r["Province/Territory"]),
            "City": na(r["City"]), "Company_Name": "", "Employer_Category": DISPLAY.get(cat, cat), "Date_Posted": date,
            "Employment_type": et, "Salary": na(r["Salary Condition Detail"]), "Description": "",
            "Requirements": " \u2022 ".join(req), "Benefits": "",
            "Work_Type": "On-site" if tele == "No" else ("Hybrid" if tele == "Yes" else "Not specified"),
            "Sector": SECTOR_LABEL[s], "Date_Scraped": month_end, "Job_URL": "",
            "Job_ID": "JB-" + r["WIC Job Location Snapshot ID"].strip(),
            "ISCO_Source": f"{src16}, StatCan NOC 2011-ISCO 2008 concordance, {how}", "ISCO_Reclassified": "No",
            "Employer_Type_Raw": {"Yes": "Recruitment Agency", "No": "Direct Employer"}.get(agency, ""),
            "Employer_ISIC_4": "", "Employer_ISIC_3": "", "Employer_ISIC_2": isic2,
            "Employer_Category_ISIC4": "", "Employer_Category_ISIC3": "", "Employer_Category_ISIC2": ISIC_DIVISION.get(isic2, ""),
            "Employer_Category_Confidence_Level": conf,
            "KldB_5": "", "Skill_Level": f"TEER {teer}" if teer else "", "In_ISCO_Scope": "True",
            "Title_DE": orig if orig and orig.lower() != title.lower() else "", "PLZ": na(r["Work Location Postal Code"]),
            "Days_Open": "", "Salary_Min_Monthly_EUR": "", "Salary_Max_Monthly_EUR": "",
            "Posting_Source": "External job board" if r["External Indicator"].strip() == "1" else "Job Bank direct",
            "Core_Employer_Type": CORE_TYPE.get(cat, "Other employer") if conf != "Low" else "",
            "German_CEFR_Level": "", "Visa_Sponsorship_Flag": "", "Relocation_Support_Flag": "", "BA_Hard_To_Fill_Flag": "",
            "NOC_2021": noc21, "NOC_2016": noc16, "Vacancy_Count": na(r["Vacancy Count"]),
            "Salary_Min_Monthly_CAD": smin or "", "Salary_Max_Monthly_CAD": smax or "",
            "Official_Language": na(r["Official Language"]), "Education": na(r["Education LOS"]),
            "Experience": na(r["Experience Level"]),
        }
        by_sector[s].append(rec)

    for s, recs in by_sector.items():
        recs.sort(key=lambda x: (x["Date_Posted"], x["Job_ID"]))
        with open(out / f"{s}.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=OUT_COLS); w.writeheader(); w.writerows(recs)
    summary = {"rows_read": log["rows read"], "postings": len(rows), "log": dict(log),
               "occupation_code_source": dict(noc_src), "isco_resolution": dict(isco_src),
               "sector_postings": {s: len(v) for s, v in by_sector.items()},
               "naics_to_isic": naics, "naics_in_sector_files": dict(naics_seen)}
    (out / "pipeline-summary.json").write_text(json.dumps(summary, indent=1, ensure_ascii=False))
    print(json.dumps({k: summary[k] for k in ("rows_read", "postings", "log", "occupation_code_source", "isco_resolution", "sector_postings")}, indent=1))

if __name__ == "__main__":
    main()
