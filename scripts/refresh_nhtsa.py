#!/usr/bin/env python3
"""Pull Tesla recalls, owner complaints and defect investigations from NHTSA's public flat files.

Writes data/nhtsa.json. Runs monthly in GitHub Actions (.github/workflows/refresh-nhtsa.yml).
Complaint narratives are NOT stored: only counts, crash/fire flags and component names.

Files (listed on https://www.nhtsa.gov/nhtsa-datasets-and-apis):
  recalls         static.nhtsa.gov/odi/ffdd/rcl/FLAT_RCL_POST_2010.zip and FLAT_RCL_PRE_2010.zip
  complaints      static.nhtsa.gov/odi/ffdd/cmpl/COMPLAINTS_RECEIVED_<years>.zip (layout CMPL.txt)
  investigations  static.nhtsa.gov/odi/ffdd/inv/FLAT_INV.zip
All are tab separated with YYYYMMDD dates. If a file can't be read, the previous data for that part is kept.
(api.nhtsa.gov answered GitHub's runners with HTTP 503 in Dec 2026, so the flat files are used instead.)
"""
import datetime as dt
import io
import json
import os
import re
import shutil
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile

OUT = os.path.join(os.path.dirname(__file__), "..", "data", "nhtsa.json")
BASE = "https://static.nhtsa.gov/odi/ffdd"
RCL_FILES = [f"{BASE}/rcl/FLAT_RCL_POST_2010.zip", f"{BASE}/rcl/FLAT_RCL_PRE_2010.zip"]
CMPL_FILES = [f"{BASE}/cmpl/COMPLAINTS_RECEIVED_{y}.zip" for y in
              ("2025-2026", "2020-2024", "2015-2019", "2010-2014", "2005-2009")]
INV_FILE = f"{BASE}/inv/FLAT_INV.zip"
MAKE = "TESLA"
UA = {"User-Agent": "Mozilla/5.0 (compatible; ytesla-data/1.0; +https://github.com/travisvought-byte/ytesla)"}
MODEL_ORDER = ["MODEL Y", "MODEL 3", "CYBERTRUCK", "MODEL S", "MODEL X", "ROADSTER", "SEMI"]
CAMP_RE = re.compile(r"^(\d{2}[A-Z][0-9A-Z]{3})(\d{3})?$")


def camp_id(raw):
    """NHTSA writes campaign numbers as 23V838000 in its files and 23V-838 on its pages."""
    m = CAMP_RE.match(raw.strip().upper())
    if not m:
        return ""
    return m.group(1)[:3] + "-" + m.group(1)[3:]


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def download(url, tries=3):
    """Download to a temp file (complaint files are large) and return its path."""
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=UA)
            fd, path = tempfile.mkstemp(suffix=".zip")
            with urllib.request.urlopen(req, timeout=120) as r, os.fdopen(fd, "wb") as f:
                shutil.copyfileobj(r, f, 1 << 20)
            log(f"downloaded {url} ({os.path.getsize(path) // 1_000_000} MB)")
            return path
        except urllib.error.HTTPError as e:
            last = f"HTTP {e.code}"
            if e.code in (403, 404):
                break
        except Exception as e:
            last = repr(e)
        time.sleep(5 * (i + 1))
    raise RuntimeError(f"{url}: {last}")


def rows(path):
    """Yield tab-split rows from every .txt member of a zip, reading line by line."""
    with zipfile.ZipFile(path) as z:
        for name in z.namelist():
            if not name.lower().endswith(".txt"):
                continue
            with z.open(name) as raw:
                for line in io.TextIOWrapper(raw, encoding="latin-1", newline=""):
                    yield line.rstrip("\r\n").split("\t")


def ymd(s):
    s = (s or "").strip()
    if len(s) == 8 and s.isdigit():
        try:
            return dt.date(int(s[:4]), int(s[4:6]), int(s[6:])).isoformat()
        except ValueError:
            return ""
    return ""


def year_ok(y):
    y = (y or "").strip()
    return y.isdigit() and 1990 < int(y) < 2100


def is_ota(*texts):
    t = " ".join(texts).lower()
    return "over-the-air" in t or "over the air" in t or " ota " in f" {t} "


def model_key(m):
    return (MODEL_ORDER.index(m) if m in MODEL_ORDER else 99, m)


def load_previous():
    if os.path.exists(OUT):
        with open(OUT, encoding="utf-8") as f:
            return json.load(f)
    return {}


# Recall flat file layout (RCL.txt): 1 RECORD_ID, 2 CAMPNO, 3 MAKETXT, 4 MODELTXT, 5 YEARTXT, 6 MFGCAMPNO,
# 7 COMPNAME, 8 MFGNAME, 9 BGMAN, 10 ENDMAN, 11 RCLTYPECD, 12 POTAFF, 13 ODATE, 14 INFLUENCED_BY, 15 MFGTXT,
# 16 RCDATE, 17 DATEA, 18 RPNO, 19 FMVSS, 20 DESC_DEFECT, 21 CONSEQUENCE_DEFECT, 22 CORRECTIVE_ACTION,
# 23 NOTES, 24 RCL_CMPT_ID, 25 MFR_COMP_NAME, 26 MFR_COMP_DESC, 27 MFR_COMP_PTNO, 28 DO_NOT_DRIVE, 29 PARK_OUTSIDE
def read_recalls(errors):
    recalls = {}
    shown = False
    bad = 0
    for url in RCL_FILES:
        try:
            path = download(url)
        except RuntimeError as e:
            errors.append(f"recalls: {e}")
            if url == RCL_FILES[0]:
                return None
            continue
        try:
            for f in rows(path):
                if len(f) < 22 or f[2].strip().upper() != MAKE:
                    continue
                camp = camp_id(f[1])
                if not camp:
                    bad += 1
                    if bad <= 3:
                        log(f"skipped a recall row with campaign {f[1]!r}")
                    continue
                if not shown:
                    log("first Tesla recall row: " + " | ".join(x[:40] for x in f[:29]))
                    shown = True
                rec = recalls.setdefault(camp, {
                    "id": camp,
                    "date": ymd(f[15]) or ymd(f[12]),
                    "component": "",
                    "summary": f[19].strip(),
                    "consequence": f[20].strip(),
                    "remedy": f[21].strip(),
                    "affected": int(f[11]) if f[11].strip().isdigit() else 0,
                    "ota": is_ota(f[21], f[22] if len(f) > 22 else ""),
                    "park_it": len(f) > 27 and f[27].strip().upper().startswith("Y"),
                    "park_outside": len(f) > 28 and f[28].strip().upper().startswith("Y"),
                    "vehicles": {},
                    "_comps": set(),
                })
                model = f[3].strip().upper()
                if model and year_ok(f[4]):
                    rec["vehicles"].setdefault(model, set()).add(int(f[4]))
                comp = f[6].strip().split(":")[0].strip()
                if comp:
                    rec["_comps"].add(comp)
        finally:
            os.remove(path)
    if bad:
        log(f"skipped {bad} recall rows with an unreadable campaign number")
    for r in recalls.values():
        r["vehicles"] = {m: sorted(y) for m, y in sorted(r["vehicles"].items(), key=lambda kv: model_key(kv[0]))}
        r["component"] = "; ".join(sorted(r.pop("_comps")))
    return recalls


# Complaint layout (CMPL.txt): 1 CMPLID, 2 ODINO, 3 MFR_NAME, 4 MAKETXT, 5 MODELTXT, 6 YEARTXT, 7 CRASH,
# 8 FAILDATE, 9 FIRE, 10 INJURED, 11 DEATHS, 12 COMPDESC, ... 17 LDATE ...
def read_complaints(errors):
    seen = {}
    for url in CMPL_FILES:
        try:
            path = download(url)
        except RuntimeError as e:
            errors.append(f"complaints: {e}")
            continue
        try:
            for f in rows(path):
                if len(f) < 12 or f[3].strip().upper() != MAKE or not year_ok(f[5]):
                    continue
                key = (f[4].strip().upper(), f[5].strip(), f[1].strip())
                c = seen.setdefault(key, {"crash": False, "fire": False, "inj": 0, "dead": 0, "comps": set()})
                c["crash"] |= f[6].strip().upper() == "Y"
                c["fire"] |= f[8].strip().upper() == "Y"
                c["inj"] = max(c["inj"], int(f[9]) if f[9].strip().isdigit() else 0)
                c["dead"] = max(c["dead"], int(f[10]) if f[10].strip().isdigit() else 0)
                comp = f[11].strip().split(":")[0].strip().title()
                if comp:
                    c["comps"].add(comp)
        finally:
            os.remove(path)
    if not seen:
        return None
    models = {}
    for (model, year, _), c in seen.items():
        y = models.setdefault(model, {}).setdefault(year, {"complaints": 0, "crash": 0, "fire": 0, "injuries": 0,
                                                           "deaths": 0, "components": {}})
        y["complaints"] += 1
        y["crash"] += c["crash"]
        y["fire"] += c["fire"]
        y["injuries"] += c["inj"]
        y["deaths"] += c["dead"]
        for comp in c["comps"]:
            y["components"][comp] = y["components"].get(comp, 0) + 1
    return models


# Investigation layout (INV.txt): 1 NHTSA ACTION NUMBER, 2 MAKE, 3 MODEL, 4 YEAR, 5 COMPNAME, 6 MFR_NAME,
# 7 ODATE, 8 CDATE, 9 CAMPNO, 10 SUBJECT, 11 SUMMARY
def read_investigations(errors):
    try:
        path = download(INV_FILE)
    except RuntimeError as e:
        errors.append(f"investigations: {e}")
        return None
    inv = {}
    try:
        for f in rows(path):
            if len(f) < 10 or f[1].strip().upper() != MAKE:
                continue
            num = f[0].strip()
            row = inv.setdefault(num, {
                "id": num,
                "type": "".join(c for c in num[:2] if c.isalpha()),
                "models": {},
                "component": f[4].strip().title(),
                "opened": ymd(f[6]),
                "closed": ymd(f[7]),
                "campaign": camp_id(f[8]),
                "subject": f[9].strip(),
                "summary": (f[10].strip() if len(f) > 10 else "")[:900],
            })
            model = f[2].strip().upper()
            if model:
                row["models"].setdefault(model, set())
                if year_ok(f[3]):
                    row["models"][model].add(int(f[3]))
    finally:
        os.remove(path)
    out = []
    for row in inv.values():
        row["models"] = {m: sorted(y) for m, y in sorted(row["models"].items(), key=lambda kv: model_key(kv[0]))}
        out.append(row)
    out.sort(key=lambda r: r["opened"] or "", reverse=True)
    return out


def blank():
    return {"recalls": [], "complaints": 0, "crash": 0, "fire": 0, "injuries": 0, "deaths": 0, "components": {}}


def main():
    prev = load_previous()
    errors = []

    recalls = read_recalls(errors)
    complaints = read_complaints(errors)
    investigations = read_investigations(errors)

    if recalls is None and complaints is None and investigations is None:
        log("No NHTSA file could be read; keeping previous data. " + "; ".join(errors))
        sys.exit(0 if prev else 1)

    if recalls is None:
        recalls = {r["id"]: r for r in prev.get("recalls", [])}
    if investigations is None:
        investigations = prev.get("investigations", [])

    models = {}
    for r in recalls.values():
        for m, ys in r["vehicles"].items():
            for y in ys:
                models.setdefault(m, {}).setdefault(str(y), blank())["recalls"].append(r["id"])
    if complaints is None:
        for m, row in prev.get("models", {}).items():
            for y, yr in row.get("years", {}).items():
                t = models.setdefault(m, {}).setdefault(y, blank())
                for k in ("complaints", "crash", "fire", "injuries", "deaths", "components"):
                    t[k] = yr.get(k, t[k])
    else:
        for m, years in complaints.items():
            for y, c in years.items():
                models.setdefault(m, {}).setdefault(y, blank()).update(c)

    out_models = {}
    for m in sorted(models, key=model_key):
        years = {}
        for y in sorted(models[m], key=int):
            yr = models[m][y]
            yr["recalls"] = sorted(set(yr["recalls"]))
            yr["components"] = dict(sorted(yr["components"].items(), key=lambda kv: (-kv[1], kv[0]))[:8])
            years[y] = yr
        out_models[m] = {"name": m.title(), "years": years}

    data = {
        "source": "NHTSA Office of Defects Investigation flat files (recalls, complaints, investigations)",
        "retrieved": dt.date.today().isoformat(),
        "models": out_models,
        "recalls": sorted(recalls.values(), key=lambda r: (r.get("date") or "", r["id"]), reverse=True),
        "investigations": investigations,
        "errors": errors,
    }
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
        f.write("\n")
    log(f"Wrote {OUT}: {len(out_models)} models, {len(data['recalls'])} recalls, "
        f"{len(investigations)} investigations, {len(errors)} errors")
    for e in errors:
        log("  " + e)


if __name__ == "__main__":
    main()
