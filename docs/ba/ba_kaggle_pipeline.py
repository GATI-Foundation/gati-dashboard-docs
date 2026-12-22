# %% [markdown]
# # GATI · BA (Bundesagentur fuer Arbeit) demand pipeline
#
# Builds the BA counterpart of the StepStone demand dashboard, in the same schema:
#
# | Output | What it is |
# |---|---|
# | `standardized/ba_official_vacancies_standardized.csv` | Official registered vacancies (May and June 2026, the StepStone window), by state, KldB 5-digit and ISCO-08, mapped to the four dashboard sectors, English labels |
# | `standardized/ba_hard_to_fill_isco4.csv` | Completed vacancy duration, share vacant over 3 months, shortage score (official) |
# | `standardized/ba_salary_benchmarks.csv` | Entgeltatlas median wages by KldB/ISCO plus posted salary ranges |
# | `postings/ba_postings_<sector>_raw.csv` | Every live BA Jobboerse posting in the sector's occupational fields |
# | `dashboard/data/germany/<sector>.csv` | Dashboard-ready CSV in the StepStone 23-column schema plus ISIC employer columns plus BA indicator columns |
# | `comparison/*.csv` | StepStone vs BA comparison tables |
#
# **Run order:** cells 1 to 14 top to bottom. Each step writes its output to disk and the next
# step reads it back, so a disconnected Kaggle session can resume at any cell.
#
# **Kaggle setup:** Settings, Internet ON. GPU is only needed for cell 10 (title translation).
# Add the StepStone dashboard repo CSVs as a Kaggle Dataset if you want the comparison cell (13).

# %% [CELL 1] CONFIG  (the only cell you normally edit)
import os, sys, io, re, json, time, math, base64, zipfile, difflib, random, datetime as dt
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed

import numpy as np
import pandas as pd
import requests

IN_KAGGLE = Path("/kaggle/working").exists()
# TWEAK: output folder. On Kaggle everything lands in /kaggle/working (downloadable from the Output tab).
OUT = Path(os.environ.get("BA_OUT", "/kaggle/working/ba_build" if IN_KAGGLE else "ba_build"))
# TWEAK: where the StepStone dashboard CSVs live (data/germany/<sector>.csv). On Kaggle, attach the
# repo as a Dataset and point this at /kaggle/input/<dataset-name>/data/germany
STEPSTONE_DIR = Path(os.environ.get("STEPSTONE_DIR", "/kaggle/input/job-demand-dashboard/data/germany"
                                    if IN_KAGGLE else "repos/job-demand-dashboard/data/germany"))

# TWEAK: official months to pull. StepStone postings are dated 6 May to 30 June 2026 and were
# scraped 15 to 30 June 2026, so June 2026 (count date 15 June) is the like-for-like month.
OFFICIAL_MONTHS = ["202605", "202606"]
REFERENCE_MONTH = "202606"
ENGPASS_YEAR = 2025            # annual shortage analysis (published May 2026)

# TWEAK: sector definitions. `berufsfelder` = KldB 2010 3-digit occupational groups queried on the
# BA Jobboerse (the equivalent of the StepStone category scrape). `isco2_scope` = the ISCO-08
# sub-major groups that count as "in scope", copied from assets/js/sectors.js of the dashboard.
SECTORS = {
    "healthcare": {"label": "Healthcare", "isco2_scope": ["22", "32", "53"],
                   "berufsfelder": ["811", "812", "813", "814", "817", "818", "821", "825"]},
    "hospitality": {"label": "Hospitality", "isco2_scope": ["14", "51", "91", "94"],
                    "berufsfelder": ["293", "632", "633", "634"]},
    "construction": {"label": "Construction", "isco2_scope": ["71", "72", "74", "93"],
                     "berufsfelder": ["321", "322", "331", "332", "333", "341", "342", "343",
                                      "262", "244", "251", "252"]},
    "logistics": {"label": "Logistics & Transport", "isco2_scope": ["83", "93", "43"],
                  "berufsfelder": ["513", "516", "521", "522", "525"]},
}
# TWEAK: keep only in-scope ISCO rows in the dashboard CSV (True) or every posting in the
# occupational fields (False, closer to how the StepStone files were built).
DASHBOARD_IN_SCOPE_ONLY = False

# TWEAK: postings whose full text is fetched (for CEFR, visa and salary-in-text indicators).
# 1 detail call per posting. 1500 per sector takes about 10 minutes per sector at 4 workers.
DETAIL_SAMPLE_PER_SECTOR = int(os.environ.get("BA_DETAIL_N", 1500))
MAX_WORKERS = 4                # TWEAK: parallel requests. Keep at 4 or below to stay polite.
PAGE_SIZE = 500                # Jobsuche maximum
RESULT_CAP = 10_000            # Jobsuche refuses page*size beyond this ("Ergebnismenge ueberschritten")
RANDOM_SEED = 42

# TWEAK: switch steps on or off. Steps read their inputs from disk, so you can rerun one alone.
RUN = {"reference": True, "official": True, "hard_to_fill": True, "collect": True,
       "branche": True, "classify": True, "details": True, "translate": False,
       "export": True, "salary": True, "compare": True, "content": True, "validate": True}
if os.environ.get("BA_RUN"):
    RUN.update(json.loads(os.environ["BA_RUN"]))

for sub in ["ref", "official", "postings", "standardized", "dashboard/data/germany", "comparison", "cache"]:
    (OUT / sub).mkdir(parents=True, exist_ok=True)
print("Output folder:", OUT.resolve(), "| Kaggle:", IN_KAGGLE)

# %% [CELL 2] HTTP helpers and German to English vocabularies
UA = {"User-Agent": "GATI-research/1.0 (labour market triangulation; contact GATI DRI Unit)"}
JOBSUCHE = "https://rest.arbeitsagentur.de/jobboerse/jobsuche-service"
JOBSUCHE_KEY = {"X-API-Key": "jobboerse-jobsuche"}     # public client id, not a secret
EGA = "https://rest.arbeitsagentur.de/infosysbub/entgeltatlas/pc/v1/entgelte"
EGA_KEY = {"X-API-Key": "infosysbub-ega"}               # public client id, not a secret
STAT = "https://statistik.arbeitsagentur.de"
DETAIL = f"{STAT}/Statistikdaten/Detail"
BIDS = "https://statistik-dr.arbeitsagentur.de/bifrontend/bids-api/ct/v1/tableFetch/csv"
KLDB_BASE = (f"{STAT}/DE/Statischer-Content/Grundlagen/Klassifikationen/Klassifikation-der-Berufe/"
             "KldB2010-Fassung2020")

_session = requests.Session()
_session.headers.update(UA)


def http_get(url, params=None, headers=None, timeout=90, retries=4, ok404=False):
    """GET with retry and backoff. Returns Response, or None on 404 when ok404."""
    for attempt in range(1, retries + 1):
        try:
            r = _session.get(url, params=params, headers=headers, timeout=timeout)
            if r.status_code == 200:
                return r
            if r.status_code == 404 and ok404:
                return None
            if r.status_code in (400, 403, 404):
                r.raise_for_status()
        except requests.HTTPError:
            raise
        except requests.RequestException as e:
            if attempt == retries:
                raise
            print(f"   retry {attempt}: {e.__class__.__name__}")
        time.sleep(1.5 * attempt)
    r.raise_for_status()
    return r


def get_blob(url):
    """BA publication files take ?__blob=publicationFile&v=N. N increases when a file is revised."""
    for v in (1, 2, 3, 4, 5):
        r = http_get(f"{url}?__blob=publicationFile&v={v}", ok404=True)
        if r is not None and r.content[:2] in (b"PK", b"\xd0\xcf"):
            return r.content
    raise FileNotFoundError(url)


def cached_blob(url, name):
    p = OUT / "cache" / name
    if not p.exists():
        p.write_bytes(get_blob(url))
    return p.read_bytes()


def num(x):
    """BA cells: '*' suppressed, '-' nothing, 'x' not meaningful."""
    if isinstance(x, str):
        x = x.strip()
        if x in {"*", "-", "x", ""}:
            return np.nan
    try:
        return float(x)
    except (TypeError, ValueError):
        return np.nan


# German state names as BA writes them -> the English names the dashboard map keys on
STATE_DE_EN = {
    "Baden-Württemberg": "Baden-Württemberg", "Bayern": "Bavaria", "Berlin": "Berlin",
    "Brandenburg": "Brandenburg", "Bremen": "Bremen", "Hamburg": "Hamburg", "Hessen": "Hesse",
    "Mecklenburg-Vorpommern": "Mecklenburg-Vorpommern", "Niedersachsen": "Lower Saxony",
    "Nordrhein-Westfalen": "North Rhine-Westphalia", "Rheinland-Pfalz": "Rhineland-Palatinate",
    "Saarland": "Saarland", "Sachsen": "Saxony", "Sachsen-Anhalt": "Saxony-Anhalt",
    "Schleswig-Holstein": "Schleswig-Holstein", "Thüringen": "Thuringia",
}
# Jobsuche `region` enum -> English state
REGION_ENUM_EN = {
    "BADEN_WUERTTEMBERG": "Baden-Württemberg", "BAYERN": "Bavaria", "BERLIN": "Berlin",
    "BRANDENBURG": "Brandenburg", "BREMEN": "Bremen", "HAMBURG": "Hamburg", "HESSEN": "Hesse",
    "MECKLENBURG_VORPOMMERN": "Mecklenburg-Vorpommern", "NIEDERSACHSEN": "Lower Saxony",
    "NORDRHEIN_WESTFALEN": "North Rhine-Westphalia", "RHEINLAND_PFALZ": "Rhineland-Palatinate",
    "SAARLAND": "Saarland", "SACHSEN": "Saxony", "SACHSEN_ANHALT": "Saxony-Anhalt",
    "SCHLESWIG_HOLSTEIN": "Schleswig-Holstein", "THUERINGEN": "Thuringia",
}
# Sheet order of the 16 state tabs in the monthly "Arbeitsmarkt nach Berufen" workbook
WORKBOOK_STATES = ["Schleswig-Holstein", "Hamburg", "Niedersachsen", "Bremen", "Nordrhein-Westfalen",
                   "Hessen", "Rheinland-Pfalz", "Baden-Württemberg", "Bayern", "Saarland", "Berlin",
                   "Brandenburg", "Mecklenburg-Vorpommern", "Sachsen", "Sachsen-Anhalt", "Thüringen"]
SKILL_LEVEL_EN = {"1": "Helper", "2": "Skilled worker", "3": "Specialist", "4": "Expert",
                  "Helfer": "Helper", "Fachkraft": "Skilled worker", "Spezialist": "Specialist",
                  "Experte": "Expert"}
CONTRACT_EN = {"UNBEFRISTET": "Permanent", "BEFRISTET": "Fixed-term", "KEINE_ANGABEN": "Not specified"}
PAY_UNIT_EN = {"JAHRESGEHALT": "per year", "MONATSGEHALT": "per month", "STUNDENLOHN": "per hour",
               "KEINE_ANGABEN": "not stated"}
# Jobsuche `branche` facet codes. BA does not publish the labels for the API; these were inferred
# by querying each code and reading its dominant occupational fields and employers (Nov 2026).
# 27 and 28 were verified against the pav and zeitarbeit flags (about 96% and 89% overlap).
BRANCHE_EN = {
    "1": ("Construction, architecture, surveying", "Specialized construction activities"),
    "2": ("Chemicals, pharmaceuticals, biotechnology", "Manufacture of chemicals and chemical products"),
    "3": ("Electrical, precision engineering, optics, medical technology",
          "Manufacture of computer, electronic and optical products"),
    "4": ("Education and training", "Education"),
    "5": ("Vehicle manufacturing and repair", "Wholesale and retail trade and repair of motor vehicles and motorcycles"),
    "6": ("Banking, finance, insurance, real estate", "Financial service activities, except insurance and pension funding"),
    "7": ("Health and social services", "Human health activities"),
    "8": ("Raw-material processing: glass, ceramics, plastics, wood", "Manufacture of rubber and plastics products"),
    "9": ("Retail, wholesale and foreign trade", "Retail trade, except of motor vehicles and motorcycles"),
    "10": ("Hotels, restaurants, tourism, culture, leisure", "Food and beverage service activities"),
    "11": ("IT, computing, telecommunications", "Computer programming, consultancy and related activities"),
    "12": ("Agriculture, forestry, horticulture", "Crop and animal production, hunting and related service activities"),
    "13": ("Management, consulting, legal, tax and other business services",
           "Head offices and management consultancy"),
    "14": ("Media and information services", "Publishing activities"),
    "15": ("Metal, mechanical and plant engineering", "Manufacture of machinery and equipment n.e.c."),
    "16": ("Textiles, clothing, leather", "Manufacture of textiles"),
    "17": ("Food and beverage production", "Manufacture of food products"),
    "18": ("Public administration and organisations", "Public administration and defence; compulsory social security"),
    "19": ("Paper, printing, packaging", "Printing and reproduction of recorded media"),
    "20": ("Mining and raw-material extraction", "Other mining and quarrying"),
    "21": ("Transport, traffic, logistics", "Land transport and transport via pipelines"),
    "22": ("Energy, water supply, waste management", "Electricity, gas, steam and air conditioning supply"),
    "23": ("Security, cleaning, repair and facility services", "Services to buildings and landscape activities"),
    "24": ("Advertising and public relations", "Advertising and market research"),
    "25": ("Science, research and development", "Scientific research and development"),
    "26": ("Aerospace", "Manufacture of other transport equipment"),
    "27": ("Private job placement agencies", "Employment activities"),
    "28": ("Temporary staffing and personnel services", "Employment activities"),
    "29": ("Other personal and business services", "Other personal service activities"),
}
print("Vocabularies loaded")

def clean_title_de(t):
    """Strip gender markers and suffixes so identical jobs share one title (and one translation)."""
    t = str(t or "")
    t = re.sub(r"\(\s*(?:[mwfdxi]|div|gn)\s*(?:[/|,*]\s*(?:[mwfdxi]|div|gn)\s*){1,3}\)", " ", t, flags=re.I)
    t = re.sub(r"\b[mwfd]\s*/\s*[mwfd]\s*/\s*[mwfdx]\b", " ", t, flags=re.I)
    t = re.sub(r"\(\s*(?:all genders?|alle geschlechter|gn\*?|w\*m\*d|d\*w\*m)\s*\)", " ", t, flags=re.I)
    t = re.sub(r"/-?(?:frau|mann|männin|fachfrau|kauffrau)\b", "", t, flags=re.I)
    t = re.sub(r"(\w)(?:/-?in|\*in|:in|_in|/-?innen|\*innen)\b", r"\1", t)
    return re.sub(r"\s+", " ", t).strip(" -,|/")



# %% [CELL 3] REFERENCE TABLES: KldB 2010 -> ISCO-08 crosswalk, English names, job-title directory
CROSSWALK_URL = f"{KLDB_BASE}/Arbeitsmittel/Generische-Publikationen/Umsteigeschluessel-KLDB2020-ISCO08.xlsx"
KLDB_EN_URL = f"{KLDB_BASE}/Arbeitsmittel/Generische-Publikationen/Kldb2010-ueF2020-Englisch.xlsx"
TITLES_URL = f"{KLDB_BASE}/Systematik-Verzeichnisse/Generische-Publikationen/Alphabetisches-Verzeichnis-Berufsbenennungen.xlsx"


def build_reference():
    # 1) Official crosswalk, one row per (KldB5, ISCO4) pair
    raw = pd.read_excel(io.BytesIO(cached_blob(CROSSWALK_URL, "crosswalk.xlsx")), sheet_name=1,
                        header=None, skiprows=5, dtype=str)
    cw = raw.iloc[:, :8].copy()
    cw.columns = ["kldb5", "kldb5_name_de", "kldb5_name_en", "isco4", "isco4_name_de",
                  "isco4_name_en", "unambiguous", "priority"]
    cw = cw.dropna(subset=["kldb5", "isco4"])
    cw["kldb5"] = cw["kldb5"].str.strip().str.zfill(5)
    cw["isco4"] = cw["isco4"].str.strip().str.zfill(4)
    cw = cw[cw["kldb5"].str.fullmatch(r"\d{5}") & cw["isco4"].str.fullmatch(r"\d{4}")]
    cw["is_primary"] = cw["priority"].str.strip().eq("1")
    cw["n_alt"] = cw.groupby("kldb5")["isco4"].transform("count")
    cw["weight_equal"] = 1 / cw["n_alt"]
    cw.to_csv(OUT / "ref/kldb5_isco08_crosswalk.csv", index=False)

    # 2) Official English KldB titles at every level (1 to 5 digits)
    en = pd.read_excel(io.BytesIO(cached_blob(KLDB_EN_URL, "kldb_en.xlsx")), sheet_name="Classification",
                       header=None, skiprows=5, dtype=str).iloc[:, :3]
    en.columns = ["kldb", "name_de", "name_en"]
    en = en[en["kldb"].astype(str).str.fullmatch(r"\d{1,5}")]
    en.to_csv(OUT / "ref/kldb_names_de_en.csv", index=False)

    # 3) Job-title directory (about 19,000 official titles -> KldB5). Used to code each posting's
    #    BA occupation (`hauptberuf`) without any AI call.
    t = pd.read_excel(io.BytesIO(cached_blob(TITLES_URL, "titles.xlsx")), sheet_name="alphabet_Verz_Berufsb",
                      header=None, skiprows=5, dtype=str).iloc[:, :2]
    t.columns = ["title", "kldb5"]
    t = t.dropna()
    t["kldb5"] = t["kldb5"].str.strip().str.zfill(5)
    t = t[t["kldb5"].str.fullmatch(r"\d{5}")]
    t.to_csv(OUT / "ref/kldb_title_directory.csv", index=False)

    # 4) Primary ISCO per KldB5 (official 'Schwerpunkt' link) and ISCO names
    prim = cw[cw["is_primary"]].drop_duplicates("kldb5")[["kldb5", "isco4", "isco4_name_en"]]
    prim.to_csv(OUT / "ref/kldb5_primary_isco4.csv", index=False)
    print(f"crosswalk {len(cw):,} links | {cw.kldb5.nunique():,} KldB5 | English names {len(en):,} | "
          f"title directory {len(t):,}")
    return cw, en, t, prim


def load_reference():
    cw = pd.read_csv(OUT / "ref/kldb5_isco08_crosswalk.csv", dtype=str)
    cw["is_primary"] = cw["is_primary"].eq("True")
    cw["weight_equal"] = cw["weight_equal"].astype(float)
    en = pd.read_csv(OUT / "ref/kldb_names_de_en.csv", dtype=str)
    t = pd.read_csv(OUT / "ref/kldb_title_directory.csv", dtype=str)
    prim = pd.read_csv(OUT / "ref/kldb5_primary_isco4.csv", dtype=str)
    return cw, en, t, prim


# ISCO-08 English names for 2 and 3 digit groups (official ILO titles)
def isco_names(cw):
    n4 = dict(zip(cw["isco4"], cw["isco4_name_en"]))
    return n4


if RUN["reference"]:
    CW, KLDB_EN, TITLES, PRIM = build_reference()
else:
    CW, KLDB_EN, TITLES, PRIM = load_reference()
ISCO4_EN = isco_names(CW)
KLDB_EN_MAP = dict(zip(KLDB_EN["kldb"], KLDB_EN["name_en"]))
KLDB_DE_MAP = dict(zip(KLDB_EN["kldb"], KLDB_EN["name_de"]))


def sector_of_kldb5(k5, isco4):
    """Which dashboard sector(s) a KldB5 code belongs to: its 3-digit group must be one of the
    sector's occupational fields AND its ISCO-2 must be in the sector's scope."""
    out = []
    for s, cfg in SECTORS.items():
        if k5[:3] in cfg["berufsfelder"]:
            out.append((s, isco4[:2] in cfg["isco2_scope"]))
    return out


# %% [CELL 4] OFFICIAL STATISTICS standardised to the StepStone window (May and June 2026)
def berufe_heft_url(m):
    return f"{DETAIL}/{m}/iiia4/berufe-heft-kldb2010/berufe-heft-kldb2010-dwol-0-{m}-xlsx.xlsx"


OCC_COLS = ["unemployed", "unemployed_py", "unemployed_chg", "unemployed_chg_pct",
            "jobseekers", "jobseekers_py", "jobseekers_chg", "jobseekers_chg_pct",
            "vacancy_stock", "vacancy_stock_py", "vacancy_stock_chg", "vacancy_stock_chg_pct",
            "vacancy_inflow_12m", "vacancy_inflow_12m_py", "vacancy_inflow_12m_chg", "vacancy_inflow_12m_chg_pct"]


def parse_detail_sheet(xl, sheet, state_de):
    """Sheets 2.x: KldB 2/3/4/5-digit rows, skilled levels only (Helfer excluded by BA)."""
    raw = pd.read_excel(xl, sheet_name=sheet, header=None, dtype=object)
    start = raw.index[raw[0].astype(str).str.strip().eq("Berufsgattung")][0] + 1
    d = raw.iloc[start:, :18].copy()
    d.columns = ["kldb", "name"] + OCC_COLS
    d = d[d["name"].notna()]
    d["kldb"] = ["TOTAL" if str(n).strip() == "Gesamt" else str(k).strip() for k, n in zip(d["kldb"], d["name"])]
    d = d[d["kldb"].str.fullmatch(r"\d{5}")]
    for c in OCC_COLS:
        d[c] = d[c].map(num)
    d["state_de"] = state_de
    return d


def parse_overview_sheet(xl, sheet, state_de):
    """Sheets 1.x: KldB 2/3-digit rows split by skill level, INCLUDING helpers."""
    raw = pd.read_excel(xl, sheet_name=sheet, header=None, dtype=object)
    d = raw.iloc[15:, :19].copy()
    d.columns = ["kldb", "name", "level"] + OCC_COLS
    d["kldb"] = d["kldb"].map(lambda x: str(x).strip() if pd.notna(x) else np.nan).ffill()
    d["level"] = d["level"].astype(str).str.strip()
    d = d[d["kldb"].astype(str).str.fullmatch(r"\d{3}") & d["level"].isin(["Helfer"])]
    for c in OCC_COLS:
        d[c] = d[c].map(num)
    d["state_de"] = state_de
    return d


def build_official():
    rows = []
    for m in OFFICIAL_MONTHS:
        xl = io.BytesIO(cached_blob(berufe_heft_url(m), f"berufe_heft_{m}.xlsx"))
        xlf = pd.ExcelFile(xl)
        head = pd.read_excel(xlf, sheet_name="2.1", header=None, nrows=8)
        stichtag = re.search(r"\d{4}-\d{2}-\d{2}", " ".join(str(v) for v in head.values.ravel()))
        stichtag = stichtag.group(0) if stichtag else ""
        for i, st in enumerate(WORKBOOK_STATES):
            det = parse_detail_sheet(xlf, f"2.{i + 4}", st)
            det["kldb5"] = det["kldb"]
            det["method"] = "KldB5 skilled level"
            hel = parse_overview_sheet(xlf, f"1.{i + 4}", st)
            hel["kldb5"] = hel["kldb"] + "x1"    # placeholder, allocated below
            hel["method"] = "KldB3 helper level"
            for part in (det, hel):
                part["month"] = f"{m[:4]}-{m[4:]}"
                part["count_date"] = stichtag
                rows.append(part)
        print(f"   {m}: parsed 16 state sheets (count date {stichtag})")
    off = pd.concat(rows, ignore_index=True)

    # Allocate KldB5 to ISCO-4. Skilled rows: official links, split equally across alternatives,
    # primary link flagged. Helper rows (3-digit only): spread over the helper KldB5 codes in that
    # group (codes ending in 1), each then split across its ISCO links.
    cw = CW.copy()
    helper_cw = cw[cw["kldb5"].str.endswith("1")].copy()
    helper_cw["k3"] = helper_cw["kldb5"].str[:3]
    helper_cw["n_codes"] = helper_cw.groupby("k3")["kldb5"].transform("nunique")
    helper_cw["w"] = helper_cw["weight_equal"] / helper_cw["n_codes"]

    sk = off[off["method"] == "KldB5 skilled level"].merge(
        cw[["kldb5", "isco4", "isco4_name_en", "is_primary", "weight_equal"]].rename(columns={"weight_equal": "w"}),
        on="kldb5", how="left")
    hp = off[off["method"] == "KldB3 helper level"].copy()
    hp["k3"] = hp["kldb"]
    hp = hp.drop(columns=["kldb5"]).merge(
        helper_cw[["k3", "kldb5", "isco4", "isco4_name_en", "is_primary", "w"]], on="k3", how="left")
    al = pd.concat([sk, hp], ignore_index=True)
    al = al.dropna(subset=["isco4"])
    for c in ["vacancy_stock", "vacancy_inflow_12m", "unemployed", "jobseekers"]:
        al[c + "_alloc"] = al[c] * al["w"]

    # Sector tagging
    recs = []
    for r in al[["kldb5", "isco4"]].drop_duplicates().itertuples(index=False):
        for s, ins in sector_of_kldb5(r.kldb5, r.isco4):
            recs.append((r.kldb5, r.isco4, s, ins))
    tag = pd.DataFrame(recs, columns=["kldb5", "isco4", "Sector", "In_ISCO_Scope"])
    out = al.merge(tag, on=["kldb5", "isco4"], how="inner")
    out = out.assign(
        Reference_Month=out["month"], Count_Date=out["count_date"],
        State=out["state_de"].map(STATE_DE_EN),
        KldB_5=out["kldb5"], KldB_3=out["kldb5"].str[:3],
        KldB_5_name_EN=out["kldb5"].map(KLDB_EN_MAP), KldB_5_name_DE=out["kldb5"].map(KLDB_DE_MAP),
        KldB_3_name_EN=out["kldb5"].str[:3].map(KLDB_EN_MAP),
        Skill_Level=np.where(out["method"] == "KldB3 helper level", "Helper",
                             out["kldb5"].str[4].map(SKILL_LEVEL_EN)),
        ISCO_4=out["isco4"], ISCO_3=out["isco4"].str[:3], ISCO_2=out["isco4"].str[:2],
        ISCO_4_name=out["isco4_name_en"], ISCO_Primary_Link=out["is_primary"],
        Allocation_Weight=out["w"].round(4), Allocation_Method=out["method"],
        Vacancy_Stock=out["vacancy_stock_alloc"].round(2),
        Vacancy_Inflow_12m=out["vacancy_inflow_12m_alloc"].round(2),
        Unemployed=out["unemployed_alloc"].round(2), Jobseekers=out["jobseekers_alloc"].round(2),
        Source="BA Statistik, Arbeitsmarkt nach Berufen (KldB 2010), monthly workbook",
    )
    cols = ["Reference_Month", "Count_Date", "Sector", "In_ISCO_Scope", "State", "KldB_5", "KldB_5_name_EN",
            "KldB_5_name_DE", "KldB_3", "KldB_3_name_EN", "Skill_Level", "ISCO_4", "ISCO_3", "ISCO_2",
            "ISCO_4_name", "ISCO_Primary_Link", "Allocation_Weight", "Allocation_Method", "Vacancy_Stock",
            "Vacancy_Inflow_12m", "Unemployed", "Jobseekers", "Source"]
    out = out[cols].sort_values(["Reference_Month", "Sector", "State", "KldB_5", "ISCO_4"])
    out.to_csv(OUT / "standardized/ba_official_vacancies_standardized.csv", index=False, encoding="utf-8-sig")

    # Reconciliation: state totals from the official API time series for the same months
    recon = []
    for st in WORKBOOK_STATES:
        url = f"{BIDS}/EckwerteZeitreiheSTEABL?1|Bundesland_BEAB={st}&Bundesland={st}"
        txt = http_get(url).text.lstrip("﻿").splitlines()
        body = [l for l in txt if re.match(r"^[A-Za-zäöüÄÖÜ]+ \d{4};", l)]
        for l in body:
            mon, stock, *_ = l.split(";")
            recon.append((st, mon, stock))
        time.sleep(0.3)
    rc = pd.DataFrame(recon, columns=["state_de", "month_de", "vacancy_stock_all_occupations"])
    mde = {"Mai": "05", "Juni": "06"}
    rc = rc[rc["month_de"].str.split().str[0].isin(mde) & rc["month_de"].str.endswith("2026")]
    rc["Reference_Month"] = "2026-" + rc["month_de"].str.split().str[0].map(mde)
    rc["State"] = rc["state_de"].map(STATE_DE_EN)
    rc[["Reference_Month", "State", "vacancy_stock_all_occupations"]].to_csv(
        OUT / "standardized/ba_official_state_totals_api.csv", index=False)
    print(f"official standardized rows: {len(out):,} -> standardized/ba_official_vacancies_standardized.csv")
    return out


if RUN["official"]:
    OFFICIAL = build_official()

# %% [CELL 5] HARD-TO-FILL (official): vacancy duration and shortage analysis, mapped to ISCO
def build_hard_to_fill():
    m = REFERENCE_MONTH
    url = (f"{DETAIL}/{m}/analyse/analyse-d-gemeldete-arbeitsstellen-kldb2010/"
           f"analyse-d-gemeldete-arbeitsstellen-kldb2010-d-0-{m}-xlsx.xlsx")
    raw = pd.read_excel(io.BytesIO(cached_blob(url, f"analyse_{m}.xlsx")), sheet_name="4.2 Engpass_Tab2",
                        header=None, dtype=object)
    cols = ["inflow_12m", "inflow_12m_chg_pct", "stock_avg_12m", "stock_avg_12m_chg_pct", "stock_vacant_gt3m",
            "stock_vacant_gt3m_chg_pct", "share_vacant_gt3m_pct", "share_vacant_gt3m_chg_pp",
            "completed_vacancy_days", "completed_vacancy_days_chg", "unemployed", "unemployed_chg_pct",
            "unemployed_sgb3", "unemployed_sgb3_chg_pct", "unemployed_sgb2", "unemployed_sgb2_chg_pct",
            "unemployed_per_100_vacancies", "unemployed_per_100_vacancies_chg"]
    d = raw.iloc[:, 1:20].copy()
    d.columns = ["label"] + cols
    d = d[d["label"].astype(str).str.match(r"^\d{3} ")]
    d["KldB_3"] = d["label"].str[:3]
    for c in cols:
        d[c] = d[c].map(num)
    dur = d[["KldB_3", "stock_avg_12m", "share_vacant_gt3m_pct", "completed_vacancy_days",
             "unemployed_per_100_vacancies"]]

    # Annual shortage analysis (KldB4 x skill level)
    url = (f"{DETAIL}/{ENGPASS_YEAR}12/arbeitsmarktberichte/fachkraefte-engpassanalyse/"
           f"fachkraefte-engpassanalyse-dl-0-{ENGPASS_YEAR}12-zip.zip")
    z = zipfile.ZipFile(io.BytesIO(cached_blob(url, f"engpass_{ENGPASS_YEAR}.zip")))
    name = next(n for n in z.namelist() if "Deutschland_Engpass" in n)
    eng = []
    for sheet, lvl in [("Fachkräfte", "2"), ("Spezialisten", "3"), ("Experten", "4")]:
        r = pd.read_excel(z.open(name), sheet_name=sheet, header=None, dtype=object)
        if r.shape[1] < 20:
            r.insert(2, "pad", np.nan)
        r = r.iloc[:, :20]
        r.columns = range(20)
        r = r[r[0].astype(str).str.match(r"^\d{4} ")]
        eng.append(pd.DataFrame({"kldb5": r[0].str[:4] + lvl, "vacancy_days_median": r[3].map(num),
                                 "jobseeker_vacancy_ratio": r[4].map(num), "shortage_score": r[19].map(num)}))
    eng = pd.concat(eng)

    # Allocate to ISCO-4 with the crosswalk (KldB5 level), duration joined at KldB3
    m5 = CW[["kldb5", "isco4", "isco4_name_en", "weight_equal"]].merge(eng, on="kldb5", how="left")
    m5["KldB_3"] = m5["kldb5"].str[:3]
    m5 = m5.merge(dur, on="KldB_3", how="left")
    # weight each KldB5 by its June 2026 national skilled vacancy stock so big occupations dominate
    off = pd.read_csv(OUT / "standardized/ba_official_vacancies_standardized.csv", dtype={"KldB_5": str, "ISCO_4": str})
    off = off[off["Reference_Month"] == f"{REFERENCE_MONTH[:4]}-{REFERENCE_MONTH[4:]}"]
    w = off.groupby(["KldB_5", "ISCO_4"])["Vacancy_Stock"].sum().rename("stock").reset_index()
    m5 = m5.merge(w, left_on=["kldb5", "isco4"], right_on=["KldB_5", "ISCO_4"], how="left")
    m5["stock"] = m5["stock"].fillna(0)

    def wavg(g, c):
        v = g[c]; ww = g["stock"].where(v.notna(), 0)
        return np.nan if ww.sum() == 0 else float((v.fillna(0) * ww).sum() / ww.sum())

    res = []
    for isco, g in m5.groupby("isco4"):
        res.append({"ISCO_4": isco, "ISCO_4_name": g["isco4_name_en"].iloc[0],
                    "BA_vacancy_stock_jun2026": round(g["stock"].sum(), 1),
                    "completed_vacancy_days": wavg(g, "completed_vacancy_days"),
                    "share_vacant_gt3m_pct": wavg(g, "share_vacant_gt3m_pct"),
                    "unemployed_per_100_vacancies": wavg(g, "unemployed_per_100_vacancies"),
                    "vacancy_days_median_engpass": wavg(g, "vacancy_days_median"),
                    "shortage_score_engpass": wavg(g, "shortage_score"),
                    "n_kldb5": g["kldb5"].nunique()})
    res = pd.DataFrame(res)
    for c in ["completed_vacancy_days", "share_vacant_gt3m_pct", "unemployed_per_100_vacancies",
              "vacancy_days_median_engpass", "shortage_score_engpass"]:
        res[c] = res[c].round(1)
    # TWEAK: hard-to-fill thresholds. Applied to the published (rounded) values, so a score shown
    # as 2.0 is always flagged.
    res["hard_to_fill_flag"] = (res["share_vacant_gt3m_pct"] >= 60) | (res["shortage_score_engpass"] >= 2.0)
    res["source"] = (f"BA vacancy analysis {REFERENCE_MONTH} (rolling 12 months, skilled levels, excl. temp agencies); "
                     f"BA Engpassanalyse {ENGPASS_YEAR}; weighted by June 2026 vacancy stock")
    res.to_csv(OUT / "standardized/ba_hard_to_fill_isco4.csv", index=False)
    print(f"hard-to-fill table: {len(res)} ISCO-4 codes, {int(res.hard_to_fill_flag.sum())} flagged")
    return res


if RUN["hard_to_fill"]:
    HTF = build_hard_to_fill()

# %% [CELL 6] COLLECT every live BA Jobboerse posting in each sector's occupational fields
# The Jobsuche API caps any single query at 10,000 results, so each occupational field is split
# into partitions that are exhaustive (they add up to the parent count exactly):
#   1) employer type: temp agency / private placement / direct employer
#   2) posting source: BA-native vs. external job board partner
#   3) contract: fixed-term / permanent / not stated
#   4) suitable for career changers: yes / no
#   5) state (last resort; not exhaustive, postings abroad drop out, logged as a gap)
BERUFSFELD_NAME = None   # KldB3 -> Jobsuche berufsfeld label, built below


def js_search(params):
    p = {"angebotsart": 1, **params}
    return http_get(f"{JOBSUCHE}/pc/v6/jobs", params=p, headers=JOBSUCHE_KEY, timeout=90).json()


def berufsfeld_names():
    """Jobsuche labels its 144 occupational fields with KldB 3-digit group names."""
    d = js_search({"size": 1})
    facet = list(d["facetten"]["berufsfeld"]["counts"].keys())
    k3 = KLDB_EN[KLDB_EN["kldb"].str.len() == 3]

    def norm(s):
        s = re.sub(r"^(berufe|angehörige)\s+(in der|im|in|für|der|des)\s+", "", str(s).lower())
        return " ".join(re.sub(r"[^a-zäöüß ]", " ", s).split())
    cands = [(norm(n), c) for c, n in zip(k3["kldb"], k3["name_de"])]
    out = {}
    for f in facet:
        score, code = max((difflib.SequenceMatcher(None, norm(f), n).ratio(), c) for n, c in cands)
        out[code] = f
    return out


SPLITS = [
    ("employer", [("Staffing / temp agency", {"zeitarbeit": "true"}),
                  ("Private placement agency", {"zeitarbeit": "false", "pav": "true"}),
                  ("Direct employer", {"zeitarbeit": "false", "pav": "false"})]),
    ("source", [("External job board", {"externestellenboersen": "true"}),
                ("BA native", {"externestellenboersen": "false"})]),
    ("contract", [("fixed-term", {"befristung": "1"}), ("permanent", {"befristung": "2"}),
                  ("not stated", {"befristung": "3"})]),
    ("career_changer", [("yes", {"quereinstieg": "true"}), ("no", {"quereinstieg": "false"})]),
]
# Last resort for a leaf still above 10,000 after the exhaustive splits: overlapping sub-queries
# (working-time type, then state) fetched separately and de-duplicated by reference number.
# `wo=Hessen` and `wo=Sachsen` match small towns of that name, so those two states are left out;
# their postings are still reached through the other overlapping queries.
OVERLAP_STATES = [s for s in STATE_DE_EN if s not in ("Hessen", "Sachsen")]
ALWAYS_SPLIT = 2   # SPLITS levels applied to every field, whatever its size (employer type, source)


def overlap_leaves(base, tags):
    out = [(base, {**tags, "overlap": "first 10k"}, RESULT_CAP)]
    for az in ["vz", "tz", "snw", "mj"]:
        b = {**base, "arbeitszeit": az}
        n = js_search({**b, "size": 1})["maxErgebnisse"]
        out.append((b, {**tags, "overlap": az}, min(n, RESULT_CAP)))
        if n > RESULT_CAP:
            for st in OVERLAP_STATES:
                b2 = {**b, "wo": st, "umkreis": 0}
                n2 = js_search({**b2, "size": 1})["maxErgebnisse"]
                if n2:
                    out.append((b2, {**tags, "overlap": f"{az}+{st}"}, min(n2, RESULT_CAP)))
    return out


def plan_leaves(base, tags, level=0, log=None):
    """Recursively split a query until every leaf has <= 10,000 results."""
    n = js_search({**base, "size": 1})["maxErgebnisse"]
    # The employer-type and source splits (levels 0 and 1) always run, even under the cap: they are
    # what labels each posting as agency or direct and BA native or external board. Before December
    # 2026 they only ran on fields above 10,000 postings, so smaller fields carried no agency flag.
    if n == 0:
        return []
    if n <= RESULT_CAP and level >= ALWAYS_SPLIT:
        return [(base, tags, n)]
    if level >= len(SPLITS):
        log.append(f"overlap fallback for {n:,} postings: {base}")
        return overlap_leaves(base, tags)
    dim, parts = SPLITS[level]
    leaves, total = [], 0
    for label, extra in parts:
        sub = plan_leaves({**base, **extra}, {**tags, dim: label}, level + 1, log)
        leaves += sub
        total += sum(x[2] for x in sub)
    if total < n:
        log.append(f"split '{dim}' covers {total:,} of {n:,}: {base}")
    return leaves


def flatten(e, sector, k3, tags):
    loc = (e.get("stellenlokationen") or [{}])[0]
    adr = loc.get("adresse", {}) or {}
    ez = e.get("eintrittszeitraum") or {}
    return {
        "refnr": e.get("referenznummer"), "title_de": e.get("stellenangebotsTitel"),
        "hauptberuf": e.get("hauptberuf"), "alle_berufe": " | ".join(e.get("alleBerufe") or []),
        "firma": e.get("firma"), "employer_hash": e.get("arbeitgeberKundennummerHash"),
        "plz": adr.get("plz"), "ort": adr.get("ort"), "region": adr.get("region"), "land": adr.get("land"),
        "lat": loc.get("breite"), "lon": loc.get("laenge"), "n_locations": len(e.get("stellenlokationen") or []),
        "first_published": e.get("datumErsteVeroeffentlichung"),
        "current_publication_from": (e.get("veroeffentlichungszeitraum") or {}).get("von"),
        "modified": e.get("aenderungsdatum"), "start_date": ez.get("von"),
        "contract": e.get("vertragsdauer"), "pay_unit": e.get("verguetungsangabe"),
        "pay_type": e.get("artDerVerguetung"), "pay_from": e.get("gehaltsspanneVon"),
        "pay_to": e.get("gehaltsspanneBis"),
        "ft": e.get("arbeitszeitVollzeit"), "pt_morning": e.get("arbeitszeitTeilzeitVormittag"),
        "pt_afternoon": e.get("arbeitszeitTeilzeitNachmittag"), "pt_evening": e.get("arbeitszeitTeilzeitAbend"),
        "pt_flexible": e.get("arbeitszeitTeilzeitFlexibel"), "shift_night_weekend": e.get("arbeitszeitSchichtNachtWochenende"),
        "mini_job": e.get("istGeringfuegigeBeschaeftigung"), "home_office": e.get("homeofficemoeglich"),
        "career_changer_ok": e.get("quereinstiegGeeignet"), "external_url": e.get("externeURL"),
        "sector": sector, "berufsfeld_kldb3": k3, "employer_type": tags.get("employer"),
        "posting_source": tags.get("source"),
    }


def fetch_leaf(base, tags, n, sector, k3):
    rows, pages = [], math.ceil(min(n, RESULT_CAP) / PAGE_SIZE)
    for p in range(1, pages + 1):
        d = js_search({**base, "size": PAGE_SIZE, "page": p})
        for e in d.get("ergebnisliste") or []:
            rows.append(flatten(e, sector, k3, tags))
        time.sleep(0.2)
    return rows


def collect_sector(sector):
    path = OUT / f"postings/ba_postings_{sector}_raw.csv"
    if path.exists() and os.environ.get("BA_FORCE") != "1":
        print(f"   {sector}: already collected ({path.name}), delete it to refresh")
        return pd.read_csv(path, dtype=str)
    log, leaves, expected = [], [], 0
    for k3 in SECTORS[sector]["berufsfelder"]:
        base = {"berufsfeld": BERUFSFELD_NAME[k3]}
        expected += js_search({**base, "size": 1})["maxErgebnisse"]
        leaves += [(b, t, n, k3) for b, t, n in plan_leaves(base, {}, 0, log)]
    print(f"   {sector}: {len(leaves)} query leaves, {expected:,} postings expected")
    rows = []
    with ThreadPoolExecutor(MAX_WORKERS) as ex:
        futs = [ex.submit(fetch_leaf, b, t, n, sector, k3) for b, t, n, k3 in leaves]
        for i, f in enumerate(as_completed(futs), 1):
            rows += f.result()
            if i % 25 == 0:
                print(f"      {i}/{len(futs)} leaves, {len(rows):,} rows")
    df = pd.DataFrame(rows).drop_duplicates("refnr")
    df["collected_on"] = dt.date.today().isoformat()
    df.to_csv(path, index=False)
    (OUT / f"postings/ba_postings_{sector}_collection_log.json").write_text(json.dumps(
        {"expected": expected, "collected_unique": len(df), "leaves": len(leaves), "gaps": log}, indent=1))
    print(f"   {sector}: {len(df):,} unique postings saved; gaps logged: {len(log)}")
    return df


if RUN["collect"] or RUN["branche"]:
    BERUFSFELD_NAME = berufsfeld_names()
    missing = [k for s in SECTORS.values() for k in s["berufsfelder"] if k not in BERUFSFELD_NAME]
    assert not missing, f"KldB3 groups without a Jobsuche label: {missing}"
if RUN["collect"]:
    for s in SECTORS:
        collect_sector(s)

# %% [CELL 7] EMPLOYER INDUSTRY: label each posting with the Jobsuche `branche` it is filed under
# Postings carry no industry field, so each (occupational field x branche) slice is queried and
# its reference numbers recorded. About 18% of all postings have no branche, those stay blank and
# are later filled from the same employer's other postings where possible.
def branche_pass(sector):
    path = OUT / f"postings/ba_branche_{sector}.csv"
    if path.exists() and os.environ.get("BA_FORCE") != "1":
        return pd.read_csv(path, dtype=str)
    tasks, log = [], []
    for k3 in SECTORS[sector]["berufsfelder"]:
        f = js_search({"berufsfeld": BERUFSFELD_NAME[k3], "size": 1})["facetten"]["branche"]["counts"]
        for code, cnt in f.items():
            base = {"berufsfeld": BERUFSFELD_NAME[k3], "branche": code}
            for b, t, n in plan_leaves(base, {}, 0, log) if cnt > RESULT_CAP else [(base, {}, cnt)]:
                tasks.append((b, n, code))

    def run(b, n, code):
        out = []
        for p in range(1, math.ceil(min(n, RESULT_CAP) / PAGE_SIZE) + 1):
            d = js_search({**b, "size": PAGE_SIZE, "page": p})
            out += [(e["referenznummer"], code) for e in d.get("ergebnisliste") or []]
            time.sleep(0.2)
        return out
    pairs = []
    with ThreadPoolExecutor(MAX_WORKERS) as ex:
        for f in as_completed([ex.submit(run, *t) for t in tasks]):
            pairs += f.result()
    df = pd.DataFrame(pairs, columns=["refnr", "branche"]).drop_duplicates("refnr")
    df.to_csv(path, index=False)
    print(f"   {sector}: branche labels for {len(df):,} postings ({len(tasks)} slices)")
    return df


if RUN["branche"]:
    for s in SECTORS:
        branche_pass(s)

# %% [CELL 8] CLASSIFY postings: occupation (KldB5 -> ISCO-08), state, employer category, salary
EMPLOYER_NAME_RULES = [
    # (regex on employer name, ISIC-2 division name, confidence)  first hit wins
    (r"zeitarbeit|personaldienst|personalservice|personal-service|personalmanagement|personal ?leasing|"
     r"arbeitnehmerüberlassung|staffing|\bjob ?agentur|personalvermittlung|recruit|headhunt|personalberatung",
     "Employment activities", "High"),
    (r"klinik|krankenhaus|hospital|uniklinik|universitätsmedizin|medizinisches versorgungszentrum|\bmvz\b|"
     r"praxis|zahnarzt|ärzte|arztpraxis|radiologie|dialyse|reha|therapiezentrum|physiotherap|apotheke|labor",
     "Human health activities", "High"),
    (r"seniorenheim|pflegeheim|altenheim|seniorenresidenz|seniorenzentrum|pflegezentrum|wohnstift|"
     r"altenzentrum|seniorenstift|pflegewohn|hospiz|wohnpark|seniorenwohn|altenpflegeheim|residenz",
     "Residential care activities", "High"),
    (r"pflegedienst|sozialstation|ambulante pflege|häusliche pflege|intensivpflege|tagespflege|"
     r"diakonie|caritas|awo|arbeiterwohlfahrt|lebenshilfe|johanniter|malteser|drk|rotes kreuz|paritätische|volkssolidarität",
     "Social work activities without accommodation", "Medium"),
    (r"hotel|resort|gasthof|pension|hostel|herberge|motel", "Accommodation", "High"),
    (r"restaurant|gastro|catering|bäckerei|café|cafe|bistro|kantine|pizzeria|brauhaus|systemgastronomie|"
     r"mcdonald|burger king|vapiano|nordsee|steakhouse|küche", "Food and beverage service activities", "High"),
    (r"spedition|logistik|transport|fracht|cargo|kurier|express|paket|dhl|hermes|\bdpd\b|\bgls\b|\bups\b|"
     r"fedex|amazon logistics|schenker|dachser|kühne|rhenus|fiege", "Land transport and transport via pipelines", "Medium"),
    (r"lager|fulfil|warehouse|umschlag|hafen|terminal", "Warehousing and support activities for transportation", "Medium"),
    (r"\bbau\b|bauunternehmung|bauunternehmen|hochbau|tiefbau|straßenbau|bauges|baugesellschaft", "Construction of buildings", "Medium"),
    (r"elektro|sanitär|heizung|haustechnik|gebäudetechnik|shk|dachdeck|maler|zimmerei|tischlerei|"
     r"schreinerei|fliesen|trockenbau|gerüstbau|metallbau|schlosserei|installation", "Specialized construction activities", "Medium"),
    (r"stadt |gemeinde|landkreis|kreisverwaltung|landesamt|bundesamt|ministerium|behörde|bundeswehr|polizei",
     "Public administration and defence; compulsory social security", "Medium"),
]
_EMP_RX = [(re.compile(p, re.I), isic, conf) for p, isic, conf in EMPLOYER_NAME_RULES]
ISIC2_CODE = {"Employment activities": "78", "Human health activities": "86", "Residential care activities": "87",
              "Social work activities without accommodation": "88", "Accommodation": "55",
              "Food and beverage service activities": "56", "Land transport and transport via pipelines": "49",
              "Warehousing and support activities for transportation": "52", "Construction of buildings": "41",
              "Specialized construction activities": "43",
              "Public administration and defence; compulsory social security": "84"}
for _code, (_lbl, _isic) in BRANCHE_EN.items():
    ISIC2_CODE.setdefault(_isic, {"1": "43", "2": "20", "3": "26", "4": "85", "5": "45", "6": "64", "7": "86",
                                  "8": "22", "9": "47", "10": "56", "11": "62", "12": "01", "13": "70", "14": "58",
                                  "15": "28", "16": "13", "17": "10", "18": "84", "19": "18", "20": "08", "21": "49",
                                  "22": "35", "23": "81", "24": "73", "25": "72", "26": "30", "27": "78", "28": "78",
                                  "29": "96"}[_code])

# Core employer types asked for in the brief (hospitals and care homes vs staffing agencies)
CORE_EMPLOYER_TYPE = {
    "Employment activities": "Staffing / recruitment agency", "Human health activities": "Hospital, clinic or practice",
    "Residential care activities": "Care home / residential care", "Social work activities without accommodation":
    "Outpatient care / social services", "Accommodation": "Hotel / accommodation",
    "Food and beverage service activities": "Restaurant / catering", "Land transport and transport via pipelines":
    "Transport / haulage company", "Warehousing and support activities for transportation": "Warehouse / logistics operator",
    "Construction of buildings": "Construction contractor", "Specialized construction activities": "Specialist trade contractor",
    "Public administration and defence; compulsory social security": "Public sector",
}


def norm_title(s):
    s = str(s or "").lower()
    s = re.sub(r"\(.*?\)", " ", s)
    return " ".join(s.replace("-", " ").split())


def build_title_lookup():
    t = TITLES.copy()
    t["key"] = t["title"].map(norm_title)
    exact = dict(zip(t["title"], t["kldb5"]))
    loose = t.drop_duplicates("key").set_index("key")["kldb5"].to_dict()
    return exact, loose


def to_monthly_eur(v_from, v_to, unit):
    try:
        a = float(v_from) if pd.notna(v_from) else np.nan
        b = float(v_to) if pd.notna(v_to) else np.nan
    except ValueError:
        return np.nan, np.nan
    f = {"JAHRESGEHALT": 1 / 12, "MONATSGEHALT": 1, "STUNDENLOHN": 173.3}.get(str(unit), np.nan)
    # TWEAK: plausibility bounds. Values outside are typos (an hourly rate typed as annual, 0.01 placeholders).
    lo_ok, hi_ok = {"STUNDENLOHN": (8, 150), "JAHRESGEHALT": (6_000, 400_000), "MONATSGEHALT": (500, 35_000)}.get(
        str(unit), (0, np.inf))
    a = a if lo_ok <= a <= hi_ok else np.nan
    b = b if lo_ok <= b <= hi_ok else np.nan
    if pd.notna(a) and pd.notna(b) and b < a:
        a, b = b, a
    return a * f, b * f


def classify_sector(sector):
    raw = pd.read_csv(OUT / f"postings/ba_postings_{sector}_raw.csv", dtype=str)
    br_path = OUT / f"postings/ba_branche_{sector}.csv"
    br = pd.read_csv(br_path, dtype=str) if br_path.exists() else pd.DataFrame(columns=["refnr", "branche"])
    df = raw.merge(br, on="refnr", how="left")

    # 1) Occupation: hauptberuf -> KldB5 via the official title directory, then KldB5 -> primary ISCO-4
    exact, loose = build_title_lookup()
    def code_of(hb, alle):
        for cand in [hb] + str(alle or "").split(" | "):
            if not cand or cand == "nan":
                continue
            if cand in exact:
                return exact[cand], "BA_hauptberuf_exact"
            k = norm_title(cand)
            if k in loose:
                return loose[k], "BA_hauptberuf_normalised"
        return None, None
    res = [code_of(h, a) for h, a in zip(df["hauptberuf"], df["alle_berufe"])]
    df["kldb5"] = [r[0] for r in res]
    df["ISCO_Source"] = [r[1] for r in res]
    # fallback: most frequent ISCO of the queried occupational field (weaker, flagged)
    prim = PRIM.set_index("kldb5")
    df["ISCO_4"] = df["kldb5"].map(prim["isco4"])
    modal = (df.dropna(subset=["ISCO_4"]).groupby("berufsfeld_kldb3")["ISCO_4"]
             .agg(lambda s: s.value_counts().index[0]))
    miss = df["ISCO_4"].isna()
    df.loc[miss, "ISCO_4"] = df.loc[miss, "berufsfeld_kldb3"].map(modal)
    df.loc[miss, "ISCO_Source"] = "BA_berufsfeld_modal"
    df["ISCO_4_name"] = df["ISCO_4"].map(ISCO4_EN)
    df["ISCO_3"] = df["ISCO_4"].str[:3]
    df["ISCO_2"] = df["ISCO_4"].str[:2]
    df["In_ISCO_Scope"] = df["ISCO_2"].isin(SECTORS[sector]["isco2_scope"])
    df["KldB_5_name_EN"] = df["kldb5"].map(KLDB_EN_MAP)
    df["Skill_Level"] = df["kldb5"].str[4].map(SKILL_LEVEL_EN)

    # 2) Geography
    df["State"] = df["region"].map(REGION_ENUM_EN)
    df.loc[df["land"].notna() & (df["land"] != "DEUTSCHLAND"), "State"] = "Abroad"
    df["PLZ_2"] = df["plz"].str[:2]

    # 3) Employer category. Priority: agency flags (High) > employer-name rules > branche > employer's
    #    other postings. Mirrors the StepStone Stage 3 ISIC logic without an AI call.
    emp_br = (df.dropna(subset=["branche"]).groupby("employer_hash")["branche"]
              .agg(lambda s: s.value_counts().index[0]))
    df["branche_filled"] = df["branche"].fillna(df["employer_hash"].map(emp_br))
    cats, confs, basis = [], [], []
    for et, name, b in zip(df["employer_type"], df["firma"].fillna(""), df["branche_filled"]):
        if et in ("Staffing / temp agency", "Private placement agency"):
            cats.append("Employment activities"); confs.append("High"); basis.append("BA agency flag"); continue
        hit = next(((isic, c) for rx, isic, c in _EMP_RX if rx.search(name)), None)
        if hit:
            cats.append(hit[0]); confs.append(hit[1]); basis.append("Employer name rule"); continue
        if pd.notna(b) and str(b) in BRANCHE_EN:
            cats.append(BRANCHE_EN[str(b)][1]); confs.append("Medium"); basis.append("BA branche"); continue
        cats.append("Not specified"); confs.append("Low"); basis.append("none")
    df["Employer_Category_ISIC2"] = cats
    df["Employer_Category_Confidence_Level"] = confs
    df["Employer_Category_Basis"] = basis
    df["Employer_ISIC_2"] = df["Employer_Category_ISIC2"].map(ISIC2_CODE)
    df["Core_Employer_Type"] = df["Employer_Category_ISIC2"].map(CORE_EMPLOYER_TYPE).fillna("Other employer")
    df["BA_Branche_EN"] = df["branche_filled"].map(lambda b: BRANCHE_EN.get(str(b), (None,))[0])

    # 4) Employment type in the dashboard vocabulary
    ft = df["ft"].eq("True")
    pt = df[["pt_morning", "pt_afternoon", "pt_evening", "pt_flexible"]].eq("True").any(axis=1)
    df["Employment_type"] = np.select([ft & pt, ft, pt], ["Full-time or Part-time", "Full-time", "Part-time"],
                                      "Not specified")
    df["Work_Type"] = np.where(df["home_office"].eq("True"), "Hybrid", "On-site")

    # 5) Salary (posted range, converted to monthly EUR)
    mm = [to_monthly_eur(a, b, u) for a, b, u in zip(df["pay_from"], df["pay_to"], df["pay_unit"])]
    df["Salary_Min_Monthly_EUR"] = [round(x[0], 0) if pd.notna(x[0]) else np.nan for x in mm]
    df["Salary_Max_Monthly_EUR"] = [round(x[1], 0) if pd.notna(x[1]) else np.nan for x in mm]

    def salary_text(a, b, u):
        if pd.isna(a) and pd.isna(b):
            return ""
        unit = PAY_UNIT_EN.get(str(u), "")
        if pd.notna(a) and pd.notna(b) and a != b:
            return f"EUR {float(a):,.0f} to {float(b):,.0f} {unit}".strip()
        return f"EUR {float(a if pd.notna(a) else b):,.0f} {unit}".strip()
    df["Salary"] = [salary_text(pd.to_numeric(a, errors="coerce"), pd.to_numeric(b, errors="coerce"), u)
                    for a, b, u in zip(df["pay_from"], df["pay_to"], df["pay_unit"])]

    # 6) Posting age: BA republishes every 4 weeks, first publication date is the true age
    today = pd.Timestamp(df["collected_on"].iloc[0])
    fp = pd.to_datetime(df["first_published"], errors="coerce")
    df["Days_Open"] = (today - fp).dt.days
    df["Open_Over_90_Days"] = df["Days_Open"] > 90

    df.to_csv(OUT / f"postings/ba_postings_{sector}_classified.csv", index=False)
    cov = df["ISCO_Source"].value_counts(normalize=True).round(3).to_dict()
    print(f"   {sector}: {len(df):,} postings | ISCO source {cov} | in scope {df.In_ISCO_Scope.mean():.1%}")
    return df


if RUN["classify"]:
    for s in SECTORS:
        classify_sector(s)

# %% [CELL 9] DETAILS for a random sample: full text -> CEFR level, visa / relocation flags
# TWEAK: the regexes below are the place to add new phrasings. They run on the German original.
CEFR_RX = re.compile(
    r"(?:deutsch\w*|german)[^.\n]{0,60}?\b(A1|A2|B1|B2|C1|C2)\b|\b(A1|A2|B1|B2|C1|C2)\b[^.\n]{0,40}?(?:deutsch|german)",
    re.I)
CEFR_WORDS = [  # wording without an explicit level, mapped conservatively
    (re.compile(r"verhandlungssicher|muttersprach|perfekte?s? deutsch|fließend\w* deutsch|sehr gute deutsch", re.I), "C1 (implied)"),
    (re.compile(r"gute deutsch|gutes deutsch|sichere deutsch", re.I), "B2 (implied)"),
    (re.compile(r"grundkenntnisse\w*\s+(in\s+)?deutsch|deutsch\w*\s+grundkenntnisse|einfache deutsch|basic german", re.I), "A2 (implied)"),
]
ENGLISH_RX = re.compile(r"englisch|english", re.I)
GERMAN_REQ_RX = re.compile(r"deutschkenntnisse|deutsche sprache|deutsch in wort|sprachkenntnisse deutsch|deutschsprachig", re.I)
VISA_SUPPORT_RX = re.compile(  # employer signals willingness to hire from abroad / sponsor
    r"visum|visa\b|aufenthalts(?:titel|erlaubnis)|arbeitserlaubnis|arbeitsgenehmigung|blaue karte|blue card|"
    r"anerkennungsverfahren|anerkennung (?:ihres|deines|des|der) (?:ausländischen )?(?:abschlusses|berufsabschlusses|qualifikation)|"
    r"internationale (?:fachkräfte|pflegekräfte|bewerb\w*|mitarbeit\w*)|aus dem ausland|ausländische\w* (?:fachkräfte|pflegekräfte|bewerber|abschl\w+)|"
    r"einreise|work permit|sponsor\w*|fachkräfteeinwanderung|beschleunigtes fachkräfteverfahren", re.I)
RELOCATION_RX = re.compile(  # practical relocation help (housing, moving, language course)
    r"relocation|umzugs(?:hilfe|kosten|unterstützung|pauschale)|unterstützung bei der wohnungssuche|"
    r"wohnung wird (?:gestellt|vermittelt)|mitarbeiter(?:wohnung|unterkunft)|personal(?:unterkunft|zimmer|wohnung)|"
    r"unterkunft (?:wird )?(?:gestellt|möglich|vorhanden)|sprachkurs|deutschkurs|integrationskurs", re.I)
VISA_NEGATIVE_RX = re.compile(r"(?:gültige|vorhandene|bestehende)\s+(?:arbeits|aufenthalts)(?:erlaubnis|genehmigung|titel)|"
                              r"eu[- ]?bürger|staatsangehörigkeit eines eu|uneingeschränkte\w* arbeitserlaubnis", re.I)
SALARY_TEXT_RX = re.compile(r"(\d{1,3}(?:[.\s]\d{3})+|\d{2,5})(?:,\d{2})?\s?(?:€|eur)", re.I)


def extract_indicators(text):
    t = text or ""
    lv = [a or b for a, b in CEFR_RX.findall(t)]
    lv = sorted({x.upper() for x in lv})
    cefr = lv[-1] if lv else next((lbl for rx, lbl in CEFR_WORDS if rx.search(t)), "")
    if not cefr and GERMAN_REQ_RX.search(t):
        cefr = "German required, level not stated"
    visa_hits = sorted({m.group(0).lower() for m in VISA_SUPPORT_RX.finditer(t)})
    reloc_hits = sorted({m.group(0).lower() for m in RELOCATION_RX.finditer(t)})
    neg = bool(VISA_NEGATIVE_RX.search(t))
    sal = SALARY_TEXT_RX.findall(t)
    return {"German_CEFR_Level": cefr, "German_CEFR_All": "|".join(lv),
            "English_Mentioned": bool(ENGLISH_RX.search(t)),
            "Visa_Sponsorship_Flag": bool(visa_hits) and not neg,
            "Relocation_Support_Flag": bool(reloc_hits),
            "Visa_Relocation_Terms": "|".join((visa_hits + reloc_hits)[:6]),
            "Requires_Existing_Work_Permit_or_EU": neg,
            "Salary_In_Text": bool(sal)}


def fetch_detail(refnr):
    enc = base64.b64encode(refnr.encode()).decode()
    try:
        return http_get(f"{JOBSUCHE}/pc/v4/jobdetails/{enc}", headers=JOBSUCHE_KEY, timeout=60).json()
    except requests.HTTPError:
        return None


def details_sector(sector):
    path = OUT / f"postings/ba_details_{sector}.csv"
    if path.exists() and os.environ.get("BA_FORCE") != "1":
        # already fetched: only re-run the regexes, so pattern tweaks need no new API calls
        dd = pd.read_csv(path, dtype=str)
        ind = pd.DataFrame([extract_indicators(t) for t in dd["description_de"].fillna("")])
        dd = pd.concat([dd.drop(columns=[c for c in ind.columns if c in dd.columns]), ind], axis=1)
        dd.to_csv(path, index=False)
        print(f"   {sector}: indicators re-extracted for {len(dd):,} cached postings")
        return dd
    df = pd.read_csv(OUT / f"postings/ba_postings_{sector}_classified.csv", dtype=str)
    # stratified by employer type so agencies and direct employers are both well represented
    n = min(DETAIL_SAMPLE_PER_SECTOR, len(df))
    samp = (df.groupby("employer_type", group_keys=False, dropna=False)
              .apply(lambda g: g.sample(max(1, round(n * len(g) / len(df))), random_state=RANDOM_SEED)))
    out = []
    with ThreadPoolExecutor(MAX_WORKERS) as ex:
        futs = {ex.submit(fetch_detail, r): r for r in samp["refnr"]}
        for f in as_completed(futs):
            d = f.result()
            if not d:
                continue
            text = d.get("stellenangebotsBeschreibung") or ""
            rec = {"refnr": futs[f], "description_de": text[:6000],
                   "is_temp_agency_detail": d.get("istArbeitnehmerUeberlassung"),
                   "is_private_placement_detail": d.get("istPrivateArbeitsvermittlung"),
                   "employer_url": d.get("allianzpartnerUrl")}
            rec.update(extract_indicators(text))
            out.append(rec)
    dd = pd.DataFrame(out)
    dd.to_csv(path, index=False)
    print(f"   {sector}: details for {len(dd):,} of {len(samp):,} sampled postings")
    return dd


if RUN["details"]:
    for s in SECTORS:
        details_sector(s)

# %% [CELL 10] OPTIONAL: translate German job titles to English (GPU recommended)
# Same engine as the StepStone Stage 2 notebook (Helsinki-NLP opus-mt-de-en via CTranslate2).
# On Kaggle turn on GPU T4 x2 and set RUN["translate"] = True. Without it, the dashboard still
# cleans titles at runtime (cleanTitleJS strips m/w/d and translates the common German job words).
# TWEAK: TRANSLATE_MAX limits how many unique titles are translated (most frequent first).
TRANSLATE_MAX = int(os.environ.get("BA_TRANSLATE_MAX", 200_000))
# Recurring opus-mt errors on German job titles, fixed after translation. TWEAK: spot-check the
# output and add pairs here, the same loop the StepStone Stage 2 notebook uses.
POST_SUB = [("(m/f/d)", ""), ("(f/m/d)", ""), ("(m/w/d)", ""), (" m/w/d", ""), ("Motorists", "Drivers"),
            ("Health and nursing", "Nurse"), ("Commissioners", "Order pickers"), ("Locksmiths", "Metal fitters"),
            (" searched", " wanted"), ("Registered Nurse", "Registered nurse"),
            ("Motorist", "Driver"), ("Postbots", "Postal carriers"), ("Postbot", "Postal carrier"),
            ("Logopedists", "Speech therapists"), ("Logopedist", "Speech therapist"), ("Eye optician", "Optician"),
            ("Intensive care provider", "Intensive care nurse"), ("Helper/in", "Helper"), ("  ", " ")]


# Occupation glossary applied BEFORE machine translation (and alone to titles that are not
# translated). opus-mt mistranslates many German job nouns ("Pflegefachkraft" -> "Care professional",
# "Kommissionierer" -> "Commissioners", "Schlosser" -> "Locksmiths"), so the core noun is set in
# English first and the model translates the rest. Longest terms first. TWEAK: extend after spot checks.
GLOSSARY_DE_EN = [
    (r"Gesundheits- und Kinderkrankenpfleger(?:in)?", "Paediatric nurse"),
    (r"Gesundheits- und Krankenpfleger(?:in)?", "Nurse"), (r"Krankenpfleger(?:in)?|Krankenschwester", "Nurse"),
    (r"Fachkrankenpfleger(?:in)?", "Specialist nurse"), (r"Intensivpfleger(?:in)?", "Intensive care nurse"),
    (r"Pflegefachkr(?:aft|äfte)|Pflegefach(?:frau|mann)", "Registered nurse"),
    (r"Altenpflegehelfer(?:in)?", "Geriatric care assistant"), (r"Altenpfleger(?:in)?", "Geriatric nurse"),
    (r"Pflegefachassistent(?:in)?|Pflegeassistent(?:in)?|Pflegehelfer(?:in)?|Pflegehilfskr(?:aft|äfte)", "Care assistant"),
    (r"Heilerziehungspfleger(?:in)?", "Special-needs care worker"),
    (r"Medizinische[rn]? Fachangestellte[rn]?|\bMFA\b", "Medical assistant"),
    (r"Zahnmedizinische[rn]? Fachangestellte[rn]?|\bZFA\b", "Dental assistant"),
    (r"Physiotherapeut(?:in)?", "Physiotherapist"), (r"Ergotherapeut(?:in)?", "Occupational therapist"),
    (r"Logopäd(?:e|in)", "Speech therapist"), (r"Hebamme|Entbindungspfleger", "Midwife"),
    (r"Notfallsanitäter(?:in)?", "Paramedic"), (r"Rettungssanitäter(?:in)?", "Emergency medical technician"),
    (r"Assistenzärzt(?:in)?|Assistenzarzt", "Junior doctor"), (r"Oberärzt(?:in)?|Oberarzt", "Senior physician"),
    (r"Chefärzt(?:in)?|Chefarzt", "Chief physician"), (r"Fachärzt(?:in)?|Facharzt", "Specialist physician"),
    (r"Zahnärzt(?:in)?|Zahnarzt", "Dentist"), (r"Nervenarzt", "Neurologist"), (r"\bÄrzt(?:in)?\b|\bArzt\b", "Doctor"),
    (r"Fachkraft für Lagerlogistik", "Warehouse logistics specialist"), (r"Fachlagerist(?:in)?|Lagerist(?:in)?", "Warehouse clerk"),
    (r"Lagerhelfer(?:in)?|Lagerarbeiter(?:in)?|Lagermitarbeiter(?:in)?", "Warehouse worker"),
    (r"Kommissionierer(?:in)?", "Order picker"), (r"(?:Gabel)?[Ss]taplerfahrer(?:in)?", "Forklift driver"),
    (r"Berufskraftfahrer(?:in)?", "Professional driver"), (r"LKW-Fahrer(?:in)?|Lkw-Fahrer(?:in)?|LKW Fahrer", "Truck driver"),
    (r"Kraftfahrer(?:in)?", "Driver"), (r"Busfahrer(?:in)?", "Bus driver"),
    (r"Paketzusteller(?:in)?|Zusteller(?:in)?|Postbote|Postbotin", "Delivery driver"),
    (r"Kfz-Mechatroniker(?:in)?|KFZ-Mechatroniker(?:in)?", "Automotive mechatronics technician"),
    (r"Kfz-Mechaniker(?:in)?|KFZ-Mechaniker(?:in)?", "Car mechanic"),
    (r"Industriemechaniker(?:in)?", "Industrial mechanic"), (r"Mechatroniker(?:in)?", "Mechatronics technician"),
    (r"Elektroniker(?:in)?", "Electronics technician"), (r"Elektroinstallateur(?:in)?", "Electrical installer"),
    (r"Elektriker(?:in)?", "Electrician"), (r"Anlagenmechaniker(?:in)? (?:für )?SHK|Anlagenmechaniker(?:in)? Sanitär-,? Heizungs-? und Klimatechnik",
                                            "Plumbing and heating technician"),
    (r"Anlagenmechaniker(?:in)?", "Plant mechanic"), (r"Schlosser(?:in)?", "Metal fitter"),
    (r"Metallbauer(?:in)?", "Metalworker"), (r"Schweißer(?:in)?", "Welder"), (r"Maurer(?:in)?", "Bricklayer"),
    (r"Zimmerer|Zimmerin|Zimmermann", "Carpenter"), (r"Dachdecker(?:in)?", "Roofer"),
    (r"Maler(?:in)? und Lackierer(?:in)?", "Painter and decorator"), (r"Trockenbauer(?:in)?|Trockenbaumonteur(?:in)?", "Drywall installer"),
    (r"Fliesenleger(?:in)?", "Tiler"), (r"Tischler(?:in)?|Schreiner(?:in)?", "Joiner"), (r"Bauhelfer(?:in)?", "Construction helper"),
    (r"Bauleiter(?:in)?", "Site manager"), (r"Polier(?:in)?", "Site foreman"), (r"Straßenbauer(?:in)?", "Road builder"),
    (r"Tiefbaufacharbeiter(?:in)?", "Civil engineering worker"), (r"Beikoch|Beiköchin", "Assistant cook"),
    (r"Koch/Köchin|Köchin|\bKoch\b", "Cook"), (r"Küchenhilfe|Küchenhelfer(?:in)?", "Kitchen assistant"),
    (r"Spülkraft|Spüler(?:in)?", "Dishwasher"), (r"Servicekr(?:aft|äfte)", "Service staff"), (r"Kellner(?:in)?", "Waiter"),
    (r"Restaurantfach(?:mann|frau)", "Restaurant specialist"), (r"Hotelfach(?:mann|frau)", "Hotel specialist"),
    (r"Rezeptionist(?:in)?", "Receptionist"), (r"Zimmermädchen|Roomboy|Zimmerreinigungskraft", "Room attendant"),
    (r"Reinigungskr(?:aft|äfte)", "Cleaner"), (r"Produktionshelfer(?:in)?", "Production helper"),
    (r"Produktionsmitarbeiter(?:in)?", "Production worker"), (r"Maschinenbediener(?:in)?", "Machine operator"),
    (r"Maschinen- und Anlagenführer(?:in)?", "Machine and plant operator"),
]
_GLOSS = [(re.compile(r"(?<![A-Za-zÄÖÜäöüß])(?:" + p + r")(?![a-zäöüß])"), en) for p, en in GLOSSARY_DE_EN]
_SMALL_WORDS = [(re.compile(r"(?<![A-Za-zÄÖÜäöüß])" + p + r"(?![A-Za-zäöüß])"), en) for p, en in [
    ("gesucht", "wanted"), ("Vollzeit", "full-time"), ("Teilzeit", "part-time"), ("Minijob", "mini-job"),
    ("für", "for"), ("und", "and"), ("mit", "with"), ("im", "in the"), ("ab sofort", "immediately"),
    ("Aushilfe", "temporary staff"), ("Quereinsteiger", "career changer"), ("Ausbildung", "apprenticeship")]]
_GLOSS_EN = sorted({en for _, en in GLOSSARY_DE_EN}, key=len, reverse=True)


def apply_glossary(t):
    for rx, en in _GLOSS:
        t = rx.sub(en, t)
    return t


def title_en(clean_de, trmap):
    """English title: the glossary alone when it covers the whole title (MT can only worsen it),
    else the machine translation, else the glossary over the German."""
    g = apply_glossary(clean_de)
    rest = g
    for en in _GLOSS_EN:
        rest = rest.replace(en, " ")
    if g != clean_de and not re.search(r"[A-Za-zÄÖÜäöüß]{2,}", rest):
        return g, "glossary"
    if clean_de in trmap:
        en = trmap[clean_de]
        for a, b in POST_SUB:
            en = en.replace(a, b)
        return en, "opus-mt-de-en + glossary"
    g2 = g
    for rx, en in _SMALL_WORDS:          # same idea as the dashboard's cleanTitleJS word list
        g2 = rx.sub(en, g2)
    return g2, ("glossary only" if g2 != clean_de else "German original")


def translate_titles():
    os.system("pip install -q ctranslate2 transformers sentencepiece sacremoses")
    import ctranslate2, subprocess
    from transformers import AutoTokenizer
    try:
        import torch
        device = "cuda" if torch.cuda.is_available() else "cpu"
    except ImportError:
        device = "cpu"
    model_hf = "Helsinki-NLP/opus-mt-de-en"
    ct2_dir = OUT / "cache/opus-mt-de-en-ct2"
    if not (ct2_dir / "model.bin").exists():
        # refs/pr/6 is Hugging Face's safetensors conversion of the same weights. The main branch only has a
        # pickle checkpoint, which recent PyTorch refuses to load by default.
        subprocess.check_call(["ct2-transformers-converter", "--model", model_hf, "--revision", "refs/pr/6", "--output_dir", str(ct2_dir),
                               "--quantization", "int8_float16" if device == "cuda" else "int8", "--force"])
    tr = ctranslate2.Translator(str(ct2_dir), device=device,
                                compute_type="int8_float16" if device == "cuda" else "int8")
    tok = AutoTokenizer.from_pretrained(model_hf)
    cache_p = OUT / "cache/title_translations.csv"
    cache = dict(pd.read_csv(cache_p).values) if cache_p.exists() else {}
    titles = pd.concat([pd.read_csv(OUT / f"postings/ba_postings_{s}_classified.csv", usecols=["title_de"])
                        for s in SECTORS])["title_de"].dropna()
    clean = titles.map(clean_title_de)
    todo = [t for t in clean.value_counts().index if t not in cache][:TRANSLATE_MAX]
    print(f"   translating {len(todo):,} unique titles on {device}")
    B = 64 if device == "cpu" else 512
    for i in range(0, len(todo), B):
        batch = todo[i:i + B]
        toks = [tok.convert_ids_to_tokens(tok.encode(apply_glossary(t))) for t in batch]
        res = tr.translate_batch(toks, beam_size=2 if device == "cpu" else 4, max_batch_size=B)
        for src, r in zip(batch, res):
            en = tok.decode(tok.convert_tokens_to_ids(r.hypotheses[0]), skip_special_tokens=True)
            for a, b in POST_SUB:
                en = en.replace(a, b)
            cache[src] = en.strip()
        if (i // B) % 20 == 0:
            pd.DataFrame(list(cache.items()), columns=["de", "en"]).to_csv(cache_p, index=False)
            print(f"      {min(i + B, len(todo)):,}/{len(todo):,}")
    pd.DataFrame(list(cache.items()), columns=["de", "en"]).to_csv(cache_p, index=False)


if RUN["translate"]:
    translate_titles()

# %% [CELL 11] EXPORT dashboard CSVs in the StepStone schema (+ BA indicator columns)
SCHEMA_23 = ["Job_Title", "Job_Category", "ISCO_4", "ISCO_3", "ISCO_2", "ISCO_4_name", "State", "City",
             "Company_Name", "Employer_Category", "Date_Posted", "Employment_type", "Salary", "Description",
             "Requirements", "Benefits", "Work_Type", "Sector", "Date_Scraped", "Job_URL", "Job_ID",
             "ISCO_Source", "ISCO_Reclassified"]
STAGE3 = ["Employer_Type_Raw", "Employer_ISIC_4", "Employer_ISIC_3", "Employer_ISIC_2", "Employer_Category_ISIC4",
          "Employer_Category_ISIC3", "Employer_Category_ISIC2", "Employer_Category_Confidence_Level"]
BA_EXTRA = ["Title_Translation", "KldB_5", "KldB_5_name_EN", "Skill_Level", "In_ISCO_Scope", "Title_DE", "PLZ", "PLZ_2",
            "Latitude", "Longitude", "First_Published", "Days_Open", "Open_Over_90_Days",
            "Salary_Min_Monthly_EUR", "Salary_Max_Monthly_EUR", "Posting_Source", "BA_Branche_EN",
            "Core_Employer_Type", "Employer_Category_Basis", "German_CEFR_Level", "English_Mentioned",
            "Visa_Sponsorship_Flag", "Relocation_Support_Flag", "Visa_Relocation_Terms", "Requires_Existing_Work_Permit_or_EU",
            "Salary_In_Text", "Has_Full_Text", "BA_Hard_To_Fill_Flag", "BA_Completed_Vacancy_Days", "BA_Share_Vacant_Over_3M_Pct"]
# Columns kept in the dashboard CSV (the loader ignores extras, but GitHub refuses files over 100 MB,
# so the dashboard copy stays lean). The full set is written to postings/ba_postings_<sector>_full.csv.
DASHBOARD_EXTRA = ["KldB_5", "Skill_Level", "In_ISCO_Scope", "Title_DE", "PLZ", "Days_Open", "Salary_Min_Monthly_EUR",
                   "Salary_Max_Monthly_EUR", "Posting_Source", "Core_Employer_Type", "German_CEFR_Level",
                   "Visa_Sponsorship_Flag", "Relocation_Support_Flag", "BA_Hard_To_Fill_Flag"]
ISCO3_EN = {"221": "Medical doctors", "222": "Nursing and midwifery professionals", "224": "Paramedical practitioners",
            "226": "Other health professionals", "321": "Medical and pharmaceutical technicians",
            "322": "Nursing and midwifery associate professionals", "323": "Traditional and complementary medicine associates",
            "324": "Veterinary technicians and assistants", "325": "Other health associate professionals",
            "531": "Child care workers and teachers' aides", "532": "Personal care workers in health services",
            "141": "Hotel and restaurant managers", "142": "Retail and wholesale trade managers", "143": "Other services managers",
            "511": "Travel attendants, conductors and guides", "512": "Cooks", "513": "Waiters and bartenders",
            "514": "Hairdressers, beauticians and related workers", "515": "Building and housekeeping supervisors",
            "516": "Other personal services workers", "911": "Domestic, hotel and office cleaners and helpers",
            "912": "Vehicle, window, laundry and other hand cleaning workers", "941": "Food preparation assistants",
            "711": "Building frame and related trades workers", "712": "Building finishers and related trades workers",
            "713": "Painters, building structure cleaners and related trades workers",
            "721": "Sheet and structural metal workers, moulders and welders", "722": "Blacksmiths, toolmakers and related trades workers",
            "723": "Machinery mechanics and repairers", "741": "Electrical equipment installers and repairers",
            "742": "Electronics and telecommunications installers and repairers", "931": "Mining and construction labourers",
            "932": "Manufacturing labourers", "933": "Transport and storage labourers", "831": "Locomotive engine drivers and related workers",
            "832": "Car, van and motorcycle drivers", "833": "Heavy truck and bus drivers", "834": "Mobile plant operators",
            "431": "Numerical clerks", "432": "Material-recording and transport clerks"}
ISCO2_EN = {"22": "Health Professionals", "32": "Health Associate Professionals", "53": "Personal Care Workers",
            "14": "Hospitality, Retail and Other Services Managers", "51": "Personal Service Workers",
            "91": "Cleaners and Helpers", "94": "Food Preparation Assistants",
            "71": "Building and related trades workers (excluding electricians)",
            "72": "Metal, machinery and related trades workers", "74": "Electrical & Electronic Trades Workers",
            "93": "Labourers in mining, construction, manufacturing and transport",
            "83": "Drivers and mobile plant operators", "43": "Numerical and material recording clerks"}


def requirements_summary(r):
    bits = []
    if r.get("German_CEFR_Level"):
        bits.append(f"German {r['German_CEFR_Level']}")
    if r.get("English_Mentioned") == "True":
        bits.append("English mentioned")
    if r.get("Requires_Existing_Work_Permit_or_EU") == "True":
        bits.append("Existing work permit or EU status required")
    if r.get("Visa_Sponsorship_Flag") == "True":
        bits.append("Open to international hires: visa, work permit or recognition support mentioned")
    if r.get("Relocation_Support_Flag") == "True":
        bits.append("Relocation help: housing, moving costs or language course")
    return " • ".join(bits)


def export_sector(sector):
    df = pd.read_csv(OUT / f"postings/ba_postings_{sector}_classified.csv", dtype=str)
    det_p = OUT / f"postings/ba_details_{sector}.csv"
    det = pd.read_csv(det_p, dtype=str) if det_p.exists() else pd.DataFrame(columns=["refnr"])
    df = df.merge(det, on="refnr", how="left")
    tr_p = OUT / "cache/title_translations.csv"
    trmap = dict(pd.read_csv(tr_p).dropna().values) if tr_p.exists() else {}
    htf = pd.read_csv(OUT / "standardized/ba_hard_to_fill_isco4.csv", dtype={"ISCO_4": str}).set_index("ISCO_4")
    n_abroad = int((df["State"] == "Abroad").sum())
    df = df[df["State"] != "Abroad"].reset_index(drop=True)   # StepStone covers Germany only
    if DASHBOARD_IN_SCOPE_ONLY:
        df = df[df["In_ISCO_Scope"] == "True"].reset_index(drop=True)
    clean_de = df["title_de"].fillna("").map(clean_title_de)
    out = pd.DataFrame({
        "Job_Title": [title_en(c, trmap)[0] for c in clean_de],
        "Title_Translation": [title_en(c, trmap)[1] for c in clean_de],
        "Job_Category": df["ISCO_2"].map(lambda c: f"{ISCO2_EN.get(c, 'Other occupations')} (ISCO {c})"),
        "ISCO_4": df["ISCO_4"].astype(float), "ISCO_3": df["ISCO_3"].astype(float), "ISCO_2": df["ISCO_2"].astype(float),
        "ISCO_4_name": df["ISCO_4_name"], "State": df["State"], "City": df["ort"],
        "Company_Name": df["firma"], "Employer_Category": df["Employer_Category_ISIC2"],
        "Date_Posted": pd.to_datetime(df["first_published"], errors="coerce").dt.strftime("%Y-%m-%d"),
        "Employment_type": df["Employment_type"], "Salary": df["Salary"].fillna(""),
        "Description": df.get("description_de", pd.Series([""] * len(df))).fillna(""),
        "Requirements": [requirements_summary(r) for r in df.to_dict("records")],
        "Benefits": "", "Work_Type": df["Work_Type"], "Sector": SECTORS[sector]["label"],
        "Date_Scraped": df["collected_on"],
        "Job_URL": "https://www.arbeitsagentur.de/jobsuche/jobdetail/" + df["refnr"],
        "Job_ID": [f"BA-{i + 1}" for i in range(len(df))],
        "ISCO_Source": df["ISCO_Source"], "ISCO_Reclassified": "No",
        "Employer_Type_Raw": df["employer_type"].map({"Staffing / temp agency": "Recruitment Agency",
                                                      "Private placement agency": "Recruitment Agency",
                                                      "Direct employer": "Direct Employer"}),
        "Employer_ISIC_4": "", "Employer_ISIC_3": "", "Employer_ISIC_2": df["Employer_ISIC_2"],
        "Employer_Category_ISIC4": "", "Employer_Category_ISIC3": "",
        "Employer_Category_ISIC2": df["Employer_Category_ISIC2"],
        "Employer_Category_Confidence_Level": df["Employer_Category_Confidence_Level"],
        "KldB_5": df["kldb5"], "KldB_5_name_EN": df["KldB_5_name_EN"], "Skill_Level": df["Skill_Level"],
        "In_ISCO_Scope": df["In_ISCO_Scope"], "Title_DE": df["title_de"], "PLZ": df["plz"], "PLZ_2": df["PLZ_2"],
        "Latitude": df["lat"], "Longitude": df["lon"], "First_Published": df["first_published"],
        "Days_Open": df["Days_Open"], "Open_Over_90_Days": df["Open_Over_90_Days"],
        "Salary_Min_Monthly_EUR": df["Salary_Min_Monthly_EUR"], "Salary_Max_Monthly_EUR": df["Salary_Max_Monthly_EUR"],
        "Posting_Source": df["posting_source"], "BA_Branche_EN": df["BA_Branche_EN"],
        "Core_Employer_Type": df["Core_Employer_Type"], "Employer_Category_Basis": df["Employer_Category_Basis"],
        "German_CEFR_Level": df.get("German_CEFR_Level"), "English_Mentioned": df.get("English_Mentioned"),
        "Visa_Sponsorship_Flag": df.get("Visa_Sponsorship_Flag"),
        "Relocation_Support_Flag": df.get("Relocation_Support_Flag"),
        "Visa_Relocation_Terms": df.get("Visa_Relocation_Terms"),
        "Requires_Existing_Work_Permit_or_EU": df.get("Requires_Existing_Work_Permit_or_EU"),
        "Salary_In_Text": df.get("Salary_In_Text"),
        "Has_Full_Text": df.get("description_de").notna() if "description_de" in df else False,
        "BA_Hard_To_Fill_Flag": df["ISCO_4"].map(htf["hard_to_fill_flag"]),
        "BA_Completed_Vacancy_Days": df["ISCO_4"].map(htf["completed_vacancy_days"]),
        "BA_Share_Vacant_Over_3M_Pct": df["ISCO_4"].map(htf["share_vacant_gt3m_pct"]),
    })
    out = out[SCHEMA_23 + STAGE3 + BA_EXTRA]
    no_title = out["Job_Title"].fillna("").str.strip().eq("")
    out.loc[no_title, "Job_Title"] = out.loc[no_title, "ISCO_4_name"]       # a few postings carry no title
    out.loc[no_title, "Title_Translation"] = "no title: ISCO name used"
    out.to_csv(OUT / f"postings/ba_postings_{sector}_full.csv", index=False)
    lean = out[SCHEMA_23 + STAGE3 + DASHBOARD_EXTRA].copy()
    lean.loc[lean["Title_DE"].map(clean_title_de) == lean["Job_Title"], "Title_DE"] = ""   # only kept when translated
    for c in ["Employer_ISIC_4", "Employer_ISIC_3", "Employer_Category_ISIC4", "Employer_Category_ISIC3", "Employer_Category_ISIC2"]:
        lean[c] = ""
    path = OUT / f"dashboard/data/germany/{sector}.csv"
    lean.to_csv(path, index=False)
    dates = out["Date_Posted"].dropna()
    meta = {"sector": sector, "total": int(len(out)), "droppedAbroad": n_abroad,
            "dateRange": f"live on {out['Date_Scraped'].iloc[0]}", "firstPublished": f"{dates.min()} to {dates.max()}",
            "scraped": int(len(out)), "source": "Bundesagentur fuer Arbeit, Jobboerse (Jobsuche API)",
            "collectedOn": str(out["Date_Scraped"].iloc[0]), "lastUpdated": dt.datetime.now().isoformat()}
    (OUT / f"dashboard/data/germany/{sector}.meta.json").write_text(json.dumps(meta, indent=1))
    print(f"   {sector}: dashboard CSV {len(out):,} rows ({n_abroad:,} postings abroad dropped), "
          f"{path.stat().st_size / 1e6:.1f} MB")
    return out


if RUN["export"]:
    for s in SECTORS:
        export_sector(s)

# %% [CELL 12] SALARY BENCHMARKS: Entgeltatlas medians (official) next to posted salary ranges
def build_salary():
    rows = []
    for s in SECTORS:
        df = pd.read_csv(OUT / f"postings/ba_postings_{s}_classified.csv", dtype=str)
        top = df.dropna(subset=["kldb5"])["kldb5"].value_counts().head(25)
        for k5, n in top.items():
            try:
                d = http_get(f"{EGA}/{k5}", params={"r": 1, "g": 1, "a": 1, "b": 1}, headers=EGA_KEY, timeout=60).json()
            except requests.HTTPError:
                d = []
            med = d[0] if d else {}
            # Entgeltatlas codes suppressed or unreliable cells as negative numbers (-1, -10, -100)
            med = {k: (v if not isinstance(v, (int, float)) or v >= 0 else None) for k, v in med.items()}
            posted = df[df["kldb5"] == k5]
            lo = pd.to_numeric(posted["Salary_Min_Monthly_EUR"], errors="coerce")
            hi = pd.to_numeric(posted["Salary_Max_Monthly_EUR"], errors="coerce")
            mid = ((lo + hi.fillna(lo)) / 2).dropna()
            rows.append({"Sector": s, "KldB_5": k5, "KldB_5_name_EN": KLDB_EN_MAP.get(k5),
                         "ISCO_4": PRIM.set_index("kldb5")["isco4"].get(k5),
                         "Postings": int(n), "Entgeltatlas_Median_Gross_Monthly_EUR": med.get("entgelt"),
                         "Entgeltatlas_Q25": med.get("entgeltQ25"), "Entgeltatlas_Q75": med.get("entgeltQ75"),
                         "Entgeltatlas_Employees": med.get("besetzung"),
                         "Postings_With_Salary": int(len(mid)), "Share_With_Salary_Pct": round(100 * len(mid) / n, 1),
                         "Posted_Salary_Median_Monthly_EUR": round(float(mid.median()), 0) if len(mid) else None})
            time.sleep(0.2)
    sal = pd.DataFrame(rows)
    sal["Entgeltatlas_Reference"] = "Full-time employees subject to social insurance, Germany, 31.12.2025"
    sal.to_csv(OUT / "standardized/ba_salary_benchmarks.csv", index=False)
    print(f"   salary benchmarks for {len(sal)} occupations")
    return sal


if RUN["salary"]:
    build_salary()

# %% [CELL 13] COMPARISON TABLES: StepStone (June 2026) vs BA (official June 2026 + live postings)
# StepStone text is English (translated in its Stage 2), BA text is German, so each indicator has
# an English and a German pattern set. TWEAK: add phrasings here if spot checks show misses.
EN_CEFR_RX = re.compile(r"german[^.\n•]{0,50}?\b(A1|A2|B1|B2|C1|C2)\b|\b(A1|A2|B1|B2|C1|C2)\b[^.\n•]{0,30}?german", re.I)
EN_CEFR_WORDS = [(re.compile(r"(fluent|business[- ]fluent|native|excellent|very good)[^.\n•]{0,20}german|german[^.\n•]{0,15}(fluent|native|mother tongue)", re.I), "C1 (implied)"),
                 (re.compile(r"good[^.\n•]{0,15}german|german[^.\n•]{0,20}(good|solid)", re.I), "B2 (implied)"),
                 (re.compile(r"basic[^.\n•]{0,15}german|german[^.\n•]{0,20}basic", re.I), "A2 (implied)")]
EN_VISA_RX = re.compile(r"visa (?:support|sponsor\w*|assistance|process)|work permit (?:support|assistance|process)|"
                        r"recognition (?:procedure|process) |recognition of (?:your|foreign)|international (?:applicants|candidates|nurses|specialists|professionals)|"
                        r"from abroad|foreign (?:qualification|applicants|professionals|nurses)|skilled immigration|blue card", re.I)
EN_RELOC_RX = re.compile(r"relocation|moving (?:costs|allowance|support)|help (?:with|finding) (?:an )?(?:apartment|accommodation|housing)|"
                         r"staff (?:accommodation|apartment|housing)|accommodation (?:is )?(?:provided|available)|language course|german course", re.I)
EN_PERMIT_REQ_RX = re.compile(r"valid (?:work|residence) permit|existing (?:work|residence) permit|eu citizen|unrestricted (?:work|labou?r)", re.I)
EN_SALARY_RX = re.compile(r"(?:€|eur)\s?\d|\d[\d.,]*\s?(?:€|eur)|salary of|per hour|hourly wage", re.I)
CORE_BY_ISIC2 = {"78": "Staffing / recruitment agency", "86": "Hospital, clinic or practice", "87": "Care home / residential care",
                 "88": "Outpatient care / social services", "55": "Hotel / accommodation", "56": "Restaurant / catering",
                 "49": "Transport / haulage company", "52": "Warehouse / logistics operator", "53": "Postal / courier",
                 "41": "Construction contractor", "42": "Construction contractor", "43": "Specialist trade contractor",
                 "84": "Public sector", "47": "Retail / wholesale", "46": "Retail / wholesale", "63": "Job portal / intermediary"}


EN_GERMAN_REQ_RX = re.compile(r"german (?:language|skills|knowledge)|knowledge of (?:the )?german|german-speaking|speak german", re.I)


def cefr_en(t):
    t = t or ""
    lv = sorted({(a or b).upper() for a, b in EN_CEFR_RX.findall(t)})
    out = lv[-1] if lv else next((lbl for rx, lbl in EN_CEFR_WORDS if rx.search(t)), "")
    return out or ("German required, level not stated" if EN_GERMAN_REQ_RX.search(t) else "")


def load_stepstone(sector):
    p = STEPSTONE_DIR / f"{sector}.csv"
    if not p.exists():
        return None
    d = pd.read_csv(p, dtype=str, low_memory=False)
    d["ISCO_4"] = d["ISCO_4"].str.replace(".0", "", regex=False)
    d["ISCO_2"] = d["ISCO_4"].str[:2]
    # TWEAK: StepStone writes a few state names differently from the BA tables. Add aliases here.
    d["State"] = d["State"].replace({"Mecklenburg-Western Pomerania": "Mecklenburg-Vorpommern"})
    d["in_scope"] = d["ISCO_2"].isin(SECTORS[sector]["isco2_scope"])
    d["isic2"] = d["Employer_ISIC_2"].astype(str).str.replace(".0", "", regex=False).str.zfill(2)
    d["core"] = d["isic2"].map(CORE_BY_ISIC2).fillna("Other employer")
    d.loc[d["Employer_Type_Raw"].eq("Recruitment Agency"), "core"] = "Staffing / recruitment agency"
    d.loc[d["Employer_Type_Raw"].eq("Job Aggregator / Intermediary"), "core"] = "Job portal / intermediary"
    text = (d["Requirements"].fillna("") + "\n" + d["Description"].fillna(""))
    d["cefr"] = text.map(cefr_en)
    d["visa"] = text.str.contains(EN_VISA_RX) & ~text.str.contains(EN_PERMIT_REQ_RX)
    d["reloc"] = text.str.contains(EN_RELOC_RX)
    d["permit_req"] = text.str.contains(EN_PERMIT_REQ_RX)
    d["salary_text"] = text.str.contains(EN_SALARY_RX)
    return d


def share(n, d):
    return round(100 * n / d, 1) if d else None


def build_compare():
    ref = f"{REFERENCE_MONTH[:4]}-{REFERENCE_MONTH[4:]}"
    off = pd.read_csv(OUT / "standardized/ba_official_vacancies_standardized.csv", dtype={"ISCO_4": str, "ISCO_2": str})
    off = off[off["Reference_Month"] == ref]
    htf = pd.read_csv(OUT / "standardized/ba_hard_to_fill_isco4.csv", dtype={"ISCO_4": str}).set_index("ISCO_4")
    sal = pd.read_csv(OUT / "standardized/ba_salary_benchmarks.csv", dtype={"ISCO_4": str, "KldB_5": str})
    T = {k: [] for k in ["volumes", "isco4", "isco3", "states", "employers", "language", "visa", "salary", "plz"]}
    for s, cfg in SECTORS.items():
        L = cfg["label"]
        ss = load_stepstone(s)
        ba = pd.read_csv(OUT / f"postings/ba_postings_{s}_full.csv", dtype=str, low_memory=False)
        ba["in_scope"] = ba["In_ISCO_Scope"].eq("True")
        coll = pd.Timestamp(ba["Date_Scraped"].iloc[0])
        ba["fresh45"] = pd.to_datetime(ba["Date_Posted"], errors="coerce") >= coll - pd.Timedelta(days=45)
        ba["isic2"] = ba["Employer_ISIC_2"].fillna("")
        ba["core"] = ba["isic2"].map(CORE_BY_ISIC2).fillna("Other employer")
        o = off[off["Sector"] == s]
        oin = o[o["In_ISCO_Scope"]]
        ssi = ss[ss["in_scope"]] if ss is not None else None
        bai = ba[ba["in_scope"]]
        det = ba[ba["Has_Full_Text"].eq("True")]

        # 1) volumes
        T["volumes"] += [
            {"Sector": L, "Metric": "Rows / vacancies, all", "StepStone (Jun 2026 scrape)": len(ss),
             "BA official stock (15 Jun 2026)": round(o["Vacancy_Stock"].sum()), "BA Jobboerse live (Nov 2026)": len(ba)},
            {"Sector": L, "Metric": "ISCO classified", "StepStone (Jun 2026 scrape)": int(ss["ISCO_4"].notna().sum()),
             "BA official stock (15 Jun 2026)": round(o["Vacancy_Stock"].sum()), "BA Jobboerse live (Nov 2026)": int(ba["ISCO_4"].notna().sum())},
            {"Sector": L, "Metric": "In sector ISCO scope (" + " · ".join(cfg["isco2_scope"]) + ")",
             "StepStone (Jun 2026 scrape)": len(ssi), "BA official stock (15 Jun 2026)": round(oin["Vacancy_Stock"].sum()),
             "BA Jobboerse live (Nov 2026)": len(bai)},
            {"Sector": L, "Metric": "In scope, posted in the last 45 days (StepStone window length)",
             "StepStone (Jun 2026 scrape)": len(ssi), "BA official stock (15 Jun 2026)": None,
             "BA Jobboerse live (Nov 2026)": int((ba["in_scope"] & ba["fresh45"]).sum())},
            {"Sector": L, "Metric": "Distinct employers", "StepStone (Jun 2026 scrape)": ss["Company_Name"].nunique(),
             "BA official stock (15 Jun 2026)": None, "BA Jobboerse live (Nov 2026)": ba["Company_Name"].nunique()},
            {"Sector": L, "Metric": "Distinct ISCO-4 occupations, in scope", "StepStone (Jun 2026 scrape)": ssi["ISCO_4"].nunique(),
             "BA official stock (15 Jun 2026)": oin.loc[oin["Vacancy_Stock"] > 0, "ISCO_4"].nunique(),
             "BA Jobboerse live (Nov 2026)": bai["ISCO_4"].nunique()},
            {"Sector": L, "Metric": "Postings with full text analysed", "StepStone (Jun 2026 scrape)": int(ss["Description"].notna().sum()),
             "BA official stock (15 Jun 2026)": None, "BA Jobboerse live (Nov 2026)": len(det)},
        ]

        # 2) ISCO-4 shares within scope + hard-to-fill
        a = ssi.groupby("ISCO_4").size()
        b = oin.groupby("ISCO_4")["Vacancy_Stock"].sum()
        c = bai.groupby(bai["ISCO_4"].str.replace(".0", "", regex=False)).size()
        top = set(a.nlargest(15).index) | set(b.nlargest(15).index) | set(c.nlargest(15).index)
        for code in sorted(top, key=lambda k: (-b.get(k, 0), k)):  # ties broken by code, so reruns match
            sub = bai[bai["ISCO_4"].str.replace(".0", "", regex=False) == code]
            days = pd.to_numeric(sub["Days_Open"], errors="coerce")
            T["isco4"].append({
                "Sector": L, "ISCO_4": code,
                "ISCO_4_name": ISCO4_EN.get(code) or (ssi.loc[ssi["ISCO_4"] == code, "ISCO_4_name"].dropna().head(1).tolist() or [None])[0],
                "StepStone_n": int(a.get(code, 0)), "StepStone_share_pct": share(a.get(code, 0), a.sum()),
                "BA_official_stock_Jun2026": round(b.get(code, 0)), "BA_official_share_pct": share(b.get(code, 0), b.sum()),
                "BA_live_n": int(c.get(code, 0)), "BA_live_share_pct": share(c.get(code, 0), c.sum()),
                "StepStone_to_BA_official_ratio": round(a.get(code, 0) / b.get(code, 0), 3) if b.get(code, 0) else None,
                "BA_completed_vacancy_days": htf["completed_vacancy_days"].get(code),
                "BA_share_vacant_over_3m_pct": htf["share_vacant_gt3m_pct"].get(code),
                "BA_shortage_score_2025": htf["shortage_score_engpass"].get(code),
                "BA_hard_to_fill_flag": htf["hard_to_fill_flag"].get(code),
                "BA_live_median_days_open": float(days.median()) if len(days) else None,
                "BA_live_share_open_over_90d_pct": share((days > 90).sum(), len(days)),
                "BA_live_share_open_over_180d_pct": share((days > 180).sum(), len(days))})

        # 2b) ISCO-3 with nursing and midwifery harmonised. The BA crosswalk codes German vocational
        #     nurses (Pflegefachkraft) as 3221, the StepStone pipeline mostly as 2221, so 222 and 322
        #     are only comparable together.
        H = {"222": "222+322 Nursing and midwifery (professional and associate)",
             "322": "222+322 Nursing and midwifery (professional and associate)"}
        def h3(x):
            x = str(x).replace(".0", "")[:3]
            return H.get(x, x)
        a = ssi.groupby(ssi["ISCO_4"].map(h3)).size()
        b = oin.groupby(oin["ISCO_4"].map(h3))["Vacancy_Stock"].sum()
        c = bai.groupby(bai["ISCO_4"].map(h3)).size()
        for code in sorted(set(a.index) | set(b.index) | set(c.index), key=lambda k: (-b.get(k, 0), k)):
            T["isco3"].append({"Sector": L, "ISCO_3_harmonised": code,
                               "Name": code if "+" in code else ISCO3_EN.get(code, ""),
                               "StepStone_n": int(a.get(code, 0)), "StepStone_share_pct": share(a.get(code, 0), a.sum()),
                               "BA_official_stock_Jun2026": round(b.get(code, 0)), "BA_official_share_pct": share(b.get(code, 0), b.sum()),
                               "BA_live_n": int(c.get(code, 0)), "BA_live_share_pct": share(c.get(code, 0), c.sum()),
                               "Share_gap_StepStone_minus_BA_official_pp": round((share(a.get(code, 0), a.sum()) or 0) - (share(b.get(code, 0), b.sum()) or 0), 1)})

        # 3) states
        a = ssi.groupby("State").size(); b = oin.groupby("State")["Vacancy_Stock"].sum(); c = bai.groupby("State").size()
        for st in sorted(STATE_DE_EN.values()):
            sa, sb, sc = share(a.get(st, 0), a.sum()), share(b.get(st, 0), b.sum()), share(c.get(st, 0), c.sum())
            T["states"].append({"Sector": L, "State": st, "StepStone_n": int(a.get(st, 0)), "StepStone_share_pct": sa,
                                "BA_official_stock_Jun2026": round(b.get(st, 0)), "BA_official_share_pct": sb,
                                "BA_live_n": int(c.get(st, 0)), "BA_live_share_pct": sc,
                                "StepStone_representation_index": round(sa / sb, 2) if sb else None})
        T["states"].append({"Sector": L, "State": "Unknown / not stated", "StepStone_n": int(ssi["State"].isna().sum()),
                            "StepStone_share_pct": share(ssi["State"].isna().sum(), len(ssi)),
                            "BA_live_n": int(bai["State"].isna().sum()), "BA_live_share_pct": share(bai["State"].isna().sum(), len(bai))})

        # 4) employer categories (whole sector file, both sources)
        a = ss["core"].value_counts(); c = ba["core"].value_counts()
        for k in sorted(set(a.index) | set(c.index)):
            T["employers"].append({"Sector": L, "Core_Employer_Type": k, "StepStone_n": int(a.get(k, 0)),
                                   "StepStone_share_pct": share(a.get(k, 0), len(ss)), "BA_live_n": int(c.get(k, 0)),
                                   "BA_live_share_pct": share(c.get(k, 0), len(ba)),
                                   "StepStone_minus_BA_pp": round((share(a.get(k, 0), len(ss)) or 0) - (share(c.get(k, 0), len(ba)) or 0), 1)})

        # 5) German CEFR levels (postings with text)
        a = ss["cefr"].replace("", "Not stated").value_counts(); c = det["German_CEFR_Level"].fillna("Not stated").replace("", "Not stated").value_counts()
        for lv in ["A1", "A2", "A2 (implied)", "B1", "B2", "B2 (implied)", "C1", "C1 (implied)", "C2",
                   "German required, level not stated", "Not stated"]:
            T["language"].append({"Sector": L, "German_CEFR_Level": lv, "StepStone_n": int(a.get(lv, 0)),
                                  "StepStone_share_pct": share(a.get(lv, 0), len(ss)), "BA_sample_n": int(c.get(lv, 0)),
                                  "BA_sample_share_pct": share(c.get(lv, 0), len(det))})

        # 6) visa / relocation / existing permit
        for lbl, sv, bv in [("Open to international hires (visa, permit or recognition support)", ss["visa"], det["Visa_Sponsorship_Flag"].eq("True")),
                            ("Relocation help (housing, moving costs, language course)", ss["reloc"], det["Relocation_Support_Flag"].eq("True")),
                            ("Requires an existing work permit or EU status", ss["permit_req"], det["Requires_Existing_Work_Permit_or_EU"].eq("True")),
                            ("English mentioned", (ss["Requirements"].fillna("") + ss["Description"].fillna("")).str.contains("english", case=False),
                             det["English_Mentioned"].eq("True"))]:
            T["visa"].append({"Sector": L, "Indicator": lbl, "StepStone_n": int(sv.sum()), "StepStone_share_pct": share(sv.sum(), len(ss)),
                              "BA_sample_n": int(bv.sum()), "BA_sample_share_pct": share(bv.sum(), len(det)), "BA_sample_size": len(det)})

        # 7) salary
        lo = pd.to_numeric(ba["Salary_Min_Monthly_EUR"], errors="coerce"); hi = pd.to_numeric(ba["Salary_Max_Monthly_EUR"], errors="coerce")
        mid = ((lo + hi.fillna(lo)) / 2)
        T["salary"].append({"Sector": L, "Metric": "Share of postings with a structured salary field (%)",
                            "StepStone": share(ss["Salary"].notna().sum(), len(ss)), "BA": share(mid.notna().sum(), len(ba))})
        T["salary"].append({"Sector": L, "Metric": "Share of postings mentioning pay in the text (%, BA: full-text sample)",
                            "StepStone": share(ss["salary_text"].sum(), len(ss)),
                            "BA": share(det["Salary_In_Text"].eq("True").sum() if "Salary_In_Text" in det else 0, len(det))})
        for et, lbl in [(None, "all postings with a range"), ("Direct Employer", "direct employers"),
                        ("Recruitment Agency", "agencies (temp staffing and private placement)")]:
            mm = mid if et is None else mid[ba["Employer_Type_Raw"].eq(et)]
            T["salary"].append({"Sector": L, "Metric": f"Median posted salary, EUR per month, {lbl}",
                                "StepStone": None, "BA": round(float(mm.median()), 0) if mm.notna().any() else None,
                                "Note": f"{int(mm.notna().sum()):,} postings"})
        for r in sal[sal["Sector"] == s].head(10).itertuples():
            T["salary"].append({"Sector": L, "Metric": f"Entgeltatlas median, {r.KldB_5_name_EN} (KldB {r.KldB_5})",
                                "StepStone": None, "BA": r.Entgeltatlas_Median_Gross_Monthly_EUR,
                                "Note": f"Q25 {r.Entgeltatlas_Q25}, Q75 {r.Entgeltatlas_Q75}; posted median "
                                        f"{r.Posted_Salary_Median_Monthly_EUR} from {r.Postings_With_Salary} postings"})

        # 8) PLZ density, priority states
        for st in ["North Rhine-Westphalia", "Bavaria", "Baden-Württemberg"]:
            sub = bai[bai["State"] == st]
            for k, n in sub.groupby("PLZ_2").size().sort_values(ascending=False).head(10).items():
                top_city = sub[sub["PLZ_2"] == k]["City"].value_counts().index[0]
                T["plz"].append({"Sector": L, "State": st, "Level": "PLZ region (2-digit)", "Area": f"{k}xxx ({top_city})",
                                 "BA_live_n": int(n), "BA_share_of_state_pct": share(n, len(sub)), "StepStone_n": None})
            # BA writes towns with a qualifier ("Essen, Ruhr"), StepStone without ("Essen"), so both
            # sides are matched on the part before the first comma.
            base = lambda x: x.fillna("").str.split(",").str[0].str.strip()
            sc = base(ssi[ssi["State"] == st]["City"]).value_counts()
            for city, n in sub["City"].value_counts().head(10).items():
                T["plz"].append({"Sector": L, "State": st, "Level": "Municipality", "Area": city, "BA_live_n": int(n),
                                 "BA_share_of_state_pct": share(n, len(sub)),
                                 "StepStone_n": int(sc.get(city.split(",")[0].strip(), 0))})

    for k, rows in T.items():
        pd.DataFrame(rows).to_csv(OUT / f"comparison/{k}.csv", index=False)
    print("   comparison tables:", ", ".join(f"{k} ({len(v)})" for k, v in T.items()))
    return T


if RUN["compare"]:
    build_compare()

# %% [CELL 14] DASHBOARD CONTENT TABS: "About & Methods" and "BA Indicators" per sector
# Writes static HTML into dashboard/content/, the same mechanism the StepStone dashboard uses for
# its narrative tabs (sectors.js -> staticTabs). Plain tables, no external libraries.
def _tbl(df, cols, heads, fmt=None):
    fmt = fmt or {}
    h = "".join(f"<th>{x}</th>" for x in heads)
    rows = []
    for r in df[cols].itertuples(index=False):
        cells = []
        for c, v in zip(cols, r):
            if pd.isna(v) or v == "":
                v = "n/a"
            elif c in fmt:
                v = fmt[c](v)
            cells.append(f"<td>{v}</td>")
        rows.append("<tr>" + "".join(cells) + "</tr>")
    return f'<table class="data-tbl"><thead><tr>{h}</tr></thead><tbody>{"".join(rows)}</tbody></table>'


def _n(v):
    try:
        return f"{float(v):,.0f}"
    except (TypeError, ValueError):
        return v


def _p(v):
    try:
        return f"{float(v):.1f}%"
    except (TypeError, ValueError):
        return v


def build_content():
    cdir = OUT / "dashboard/content"
    cdir.mkdir(parents=True, exist_ok=True)
    C = {k: pd.read_csv(OUT / f"comparison/{k}.csv", dtype={"ISCO_4": str})
         for k in ["volumes", "isco4", "states", "employers", "language", "visa", "salary", "plz"]}
    for s, cfg in SECTORS.items():
        L = cfg["label"]
        meta = json.loads((OUT / f"dashboard/data/germany/{s}.meta.json").read_text())
        log = json.loads((OUT / f"postings/ba_postings_{s}_collection_log.json").read_text())
        v = C["volumes"][C["volumes"]["Sector"] == L]
        about = f"""<div class="insight-box" style="margin-bottom:16px">
  <b>What this dashboard covers.</b> Every {L.lower()} job posting live on the Bundesagentur f&uuml;r Arbeit (BA) Jobb&ouml;rse on
  {meta['collectedOn']}, taken from the BA occupational fields {", ".join(cfg['berufsfelder'])} (KldB 2010). {meta['total']:,} postings
  in Germany are shown ({meta.get('droppedAbroad', 0):,} postings located abroad were left out, because the StepStone dashboards cover Germany only).
  The layout, columns and charts are the same as the StepStone dashboard so the two can be read side by side.
</div>
<div class="grid-2">
  <div class="card card-t">
    <div class="card-head">Volumes: StepStone vs BA</div>
    {_tbl(v, ["Metric", "StepStone (Jun 2026 scrape)", "BA official stock (15 Jun 2026)", "BA Jobboerse live (Nov 2026)"],
          ["Metric", "StepStone, Jun 2026", "BA official, 15 Jun 2026", "BA Jobb&ouml;rse, live"],
          {"StepStone (Jun 2026 scrape)": _n, "BA official stock (15 Jun 2026)": _n, "BA Jobboerse live (Nov 2026)": _n})}
  </div>
  <div class="card card-g">
    <div class="card-head">Employer Sectors (from Employer_Category)</div>
    <div class="card-sub">Computed live from the loaded dataset.</div>
    <div id="about-sector-gloss"><div class="gloss-desc" style="padding:10px 14px">Loading sector list from the data&hellip;</div></div>
  </div>
</div>
<div class="card card-b" style="margin-top:14px">
  <div class="card-head">Methods &amp; Caveats</div>
  <div style="font-size:12px;line-height:1.9;padding:0 14px 14px;color:#334">
    <b>Source.</b> BA Jobsuche interface (rest.arbeitsagentur.de, v6), collected in {log['leaves']} query slices that add up to the full count for each occupational field. {log['collected_unique']:,} of {log['expected']:,} listed postings were retrieved ({100 * log['collected_unique'] / max(1, log['expected']):.1f}%). The remainder sit behind the interface's 10,000-result limit.<br>
    <b>Occupation.</b> Each posting carries the BA occupation (<i>hauptberuf</i>). It is matched to the official KldB 2010 title directory and converted to ISCO-08 with the BA crosswalk (primary link). No AI step is involved. <i>ISCO_Source</i> records the route: exact title match, normalised match, or the occupational field's most common code.<br>
    <b>Employer sector.</b> Agency flags from the BA (temporary staffing, private placement) come first, then employer-name rules, then the BA industry filter (<i>branche</i>), then the employer's other postings. <i>Employer_Category_Confidence_Level</i> drives the "Hide unclear categories" filter as in the StepStone dashboard.<br>
    <b>Dates.</b> <i>Date_Posted</i> is the first publication date. BA postings stay listed until filled, so dates reach back years. The weekly chart covers the last 26 weeks, and older postings still count in every total.<br>
    <b>Job titles.</b> German originals, cleaned in the browser like the StepStone titles. Full German text is kept in <i>Title_DE</i> and <i>Description</i> (sampled postings only).<br>
    <b>Counts.</b> Postings, not vacancies. The official BA vacancy stock (registered vacancies with a placement mandate) is shown alongside for the StepStone month, June 2026.
  </div>
</div>"""
        (cdir / f"{s}-ba-about.html").write_text(about, encoding="utf-8")

        i = C["isco4"][(C["isco4"]["Sector"] == L) & (C["isco4"]["BA_official_stock_Jun2026"] > 0)]
        i = i.sort_values("BA_official_stock_Jun2026", ascending=False).head(15)
        e = C["employers"][C["employers"]["Sector"] == L].sort_values("BA_live_n", ascending=False)
        lg = C["language"][C["language"]["Sector"] == L]
        vs = C["visa"][C["visa"]["Sector"] == L]
        sl = C["salary"][C["salary"]["Sector"] == L]
        pz = C["plz"][(C["plz"]["Sector"] == L) & (C["plz"]["Level"] == "PLZ region (2-digit)")]
        ind = f"""<div class="insight-box" style="margin-bottom:16px">
  <b>BA indicators for {L.lower()}.</b> Official hard-to-fill measures (June 2026 vacancy analysis and the 2025 shortage analysis),
  language, visa and relocation signals read from the full text of a random sample of postings, posted salaries and Entgeltatlas
  benchmarks, the spread of demand by postcode in the three priority states, and the mix of employer types.
</div>
<div class="card card-t"><div class="card-head">Persistently hard-to-fill occupations (in scope)</div>
<div class="card-sub">Note: the BA crosswalk codes German nurses (Pflegefachkraft) as 3221, while the StepStone pipeline codes most of them as 2221, so compare nursing in the comparison sheet's ISCO-3 tab. Completed vacancy duration and share vacant over 3 months come from the BA vacancy analysis (rolling 12 months, skilled levels, temp agencies excluded). The shortage score is the 2025 Engpassanalyse (2.0 or more marks a shortage occupation). Days open is measured on live Jobb&ouml;rse postings.</div>
{_tbl(i, ["ISCO_4", "ISCO_4_name", "BA_official_stock_Jun2026", "BA_completed_vacancy_days", "BA_share_vacant_over_3m_pct", "BA_shortage_score_2025", "BA_live_median_days_open", "BA_live_share_open_over_180d_pct", "StepStone_n"],
      ["ISCO", "Occupation", "BA stock Jun 2026", "Days to fill", "Vacant &gt;3 months", "Shortage score", "Median days open (live)", "Open &gt;180 days", "StepStone postings"],
      {"BA_official_stock_Jun2026": _n, "BA_share_vacant_over_3m_pct": _p, "BA_live_share_open_over_180d_pct": _p, "StepStone_n": _n})}</div>
<div class="grid-2" style="margin-top:14px">
<div class="card card-g"><div class="card-head">German language level asked for (CEFR)</div>
<div class="card-sub">Explicit levels (A1 to C2) and wording that implies a level, for example "verhandlungssicher" read as C1. StepStone read from its English text, BA from the German full text of the sample.</div>
{_tbl(lg, ["German_CEFR_Level", "StepStone_share_pct", "BA_sample_share_pct"], ["Level", "StepStone", "BA sample"],
      {"StepStone_share_pct": _p, "BA_sample_share_pct": _p})}</div>
<div class="card card-b"><div class="card-head">Visa, permit and relocation signals</div>
{_tbl(vs, ["Indicator", "StepStone_share_pct", "BA_sample_share_pct"], ["Signal", "StepStone", "BA sample"],
      {"StepStone_share_pct": _p, "BA_sample_share_pct": _p})}
<div class="card-sub">BA sample: {int(vs['BA_sample_size'].iloc[0]) if len(vs) else 0:,} postings with full text.</div></div>
</div>
<div class="grid-2" style="margin-top:14px">
<div class="card card-t"><div class="card-head">Salary benchmarks</div>
{_tbl(sl, ["Metric", "StepStone", "BA"], ["Measure", "StepStone", "BA"], {"BA": _n})}
<div class="card-sub">Entgeltatlas: median gross monthly pay of full-time employees, Germany, 31.12.2025.</div></div>
<div class="card card-g"><div class="card-head">Employer types</div>
{_tbl(e, ["Core_Employer_Type", "StepStone_share_pct", "BA_live_share_pct", "StepStone_minus_BA_pp"], ["Employer type", "StepStone", "BA live", "Gap (pp)"],
      {"StepStone_share_pct": _p, "BA_live_share_pct": _p})}
<div class="card-sub">A negative gap means StepStone under-represents that employer type relative to the BA Jobb&ouml;rse.</div></div>
</div>
<div class="card card-b" style="margin-top:14px"><div class="card-head">Demand by postcode region: North Rhine-Westphalia, Bavaria, Baden-W&uuml;rttemberg</div>
{_tbl(pz, ["State", "Area", "BA_live_n", "BA_share_of_state_pct"], ["State", "PLZ region (largest town)", "BA postings", "Share of state"],
      {"BA_live_n": _n, "BA_share_of_state_pct": _p})}</div>"""
        (cdir / f"{s}-ba-indicators.html").write_text(ind, encoding="utf-8")
    print("   content tabs written to", cdir)


if RUN.get("content", True):
    build_content()

# %% [CELL 15] VALIDATION: the checks that must pass before the CSVs are shipped
def validate():
    problems = []
    for s in SECTORS:
        d = pd.read_csv(OUT / f"dashboard/data/germany/{s}.csv", dtype=str, low_memory=False)
        if list(d.columns[:23]) != SCHEMA_23:
            problems.append(f"{s}: first 23 columns do not match the dashboard schema")
        c4 = d["ISCO_4"].dropna().str.replace(".0", "", regex=False)
        bad = c4[~c4.isin(set(CW["isco4"]))]
        if len(bad):
            problems.append(f"{s}: {len(bad)} ISCO codes not in the official list")
        h = d.dropna(subset=["ISCO_4"])
        if not (h["ISCO_4"].str[:3] == h["ISCO_3"].str[:3]).all():
            problems.append(f"{s}: ISCO_3 does not match ISCO_4")
        ok_states = set(STATE_DE_EN.values()) | {"Abroad"}
        st = set(d["State"].dropna()) - ok_states
        if st:
            problems.append(f"{s}: unexpected state names {st}")
        if d["Job_ID"].duplicated().any():
            problems.append(f"{s}: duplicate Job_ID")
        log = json.loads((OUT / f"postings/ba_postings_{s}_collection_log.json").read_text())
        cov = log["collected_unique"] / max(1, log["expected"])
        print(f"   {s}: {len(d):,} rows | collected {cov:.1%} of expected | ISCO coded "
              f"{d['ISCO_4'].notna().mean():.1%} | state known {d['State'].notna().mean():.1%}")
    off = pd.read_csv(OUT / "standardized/ba_official_vacancies_standardized.csv")
    w = off.groupby(["Reference_Month", "State", "KldB_5", "Allocation_Method"])["Allocation_Weight"].sum()
    if not np.allclose(w[w.index.get_level_values(3) == "KldB5 skilled level"], 1.0, atol=0.01):
        problems.append("official: allocation weights per skilled KldB5 do not sum to 1")
    print("VALIDATION:", "all checks passed" if not problems else "\n  - " + "\n  - ".join(problems))
    return problems


if RUN["validate"]:
    validate()
