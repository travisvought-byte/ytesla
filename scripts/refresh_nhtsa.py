#!/usr/bin/env python3
"""Refresh the public NHTSA record for Tesla vehicles.

Pulls, for every Tesla model and model year NHTSA knows about:
  - recalls      (api.nhtsa.gov/recalls/recallsByVehicle)
  - complaints   (api.nhtsa.gov/complaints/complaintsByVehicle), counted only
  - investigations (NHTSA ODI flat file FLAT_INV.zip), Tesla rows only

Writes data/nhtsa.json. Standard library only, so it runs on a plain GitHub
runner. Complaint narratives are NOT stored: only counts by component, crash,
fire, injury and death totals, so no owner's words or VINs end up on the site.

If a source fails, the previous values in data/nhtsa.json are kept for that
source and the failure is recorded under "errors".
"""
import datetime as dt
import io
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "data", "nhtsa.json")
API = "https://api.nhtsa.gov"
INV_ZIP = "https://static.nhtsa.gov/odi/ffdd/inv/FLAT_INV.zip"
MAKE = "TESLA"
FIRST_YEAR = 2008
UA = {"User-Agent": "Mozilla/5.0 (compatible; ytesla-data/1.0; +https://github.com/travisvought-byte/ytesla)",
      "Accept": "application/json, */*"}

# Order models are shown on the site. Anything else NHTSA lists is added after.
MODEL_ORDER = ["MODEL Y", "MODEL 3", "CYBERTRUCK", "MODEL S", "MODEL X", "ROADSTER", "SEMI"]


def get(url, tries=4, raw=False):
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=90) as r:
                data = r.read()
            return data if raw else json.loads(data.decode("utf-8", "replace"))
        except urllib.error.HTTPError as e:
            last = f"HTTP {e.code}"
            if e.code in (400, 401, 403, 404):  # won't fix itself on a retry
                break
            time.sleep(2 * (i + 1))
        except Exception as e:  # network blips, timeouts, bad json
            last = repr(e)
            time.sleep(2 * (i + 1))
    raise RuntimeError(f"{url}: {last}")


def parse_date(s):
    """NHTSA API dates come as dd/mm/yyyy or ISO. Return yyyy-mm-dd or ''."""
    if not s:
        return ""
    s = str(s).strip()
    for cut in (s, s[:19], s[:10], s[:8]):
        for fmt in ("%d/%m/%Y", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d", "%Y%m%d"):
            try:
                return dt.datetime.strptime(cut, fmt).date().isoformat()
            except ValueError:
                continue
    return ""


MODEL_LIST_ERRORS = []
MODEL_CALLS = []


def models_for_year(year, issue):
    q = urllib.parse.urlencode({"modelYear": year, "make": MAKE, "issueType": issue})
    try:
        d = get(f"{API}/products/vehicle/models?{q}", tries=2)
    except RuntimeError as e:
        MODEL_LIST_ERRORS.append(str(e))
        print(f"model list failed: {e}", file=sys.stderr, flush=True)
        if len(MODEL_LIST_ERRORS) >= 4 and len(MODEL_LIST_ERRORS) == len(MODEL_CALLS):
            raise SystemExit("NHTSA's API is not answering this runner; stopping early.")
        return []
    return [r.get("model", "").upper() for r in d.get("results", []) if r.get("model")]


def recalls_for(model, year):
    q = urllib.parse.urlencode({"make": MAKE, "model": model, "modelYear": year})
    d = get(f"{API}/recalls/recallsByVehicle?{q}")
    return d.get("results", [])


def complaints_for(model, year):
    q = urllib.parse.urlencode({"make": MAKE, "model": model, "modelYear": year})
    d = get(f"{API}/complaints/complaintsByVehicle?{q}")
    return d.get("results", [])


def is_ota(rec):
    if rec.get("overTheAirUpdate") in (True, "true", "Y", "Yes"):
        return True
    text = " ".join(str(rec.get(k, "")) for k in ("Remedy", "Notes")).lower()
    return "over-the-air" in text or "over the air" in text or "ota" in text.split()


def campaign_date(rec):
    d = parse_date(rec.get("ReportReceivedDate"))
    if d:
        return d
    camp = rec.get("NHTSACampaignNumber", "")
    if len(camp) >= 2 and camp[:2].isdigit():
        return f"20{camp[:2]}"
    return ""


def load_previous():
    if os.path.exists(OUT):
        with open(OUT, encoding="utf-8") as f:
            return json.load(f)
    return {}


def refresh_investigations(errors):
    try:
        blob = get(INV_ZIP, raw=True)
        z = zipfile.ZipFile(io.BytesIO(blob))
        name = [n for n in z.namelist() if n.upper().endswith(".TXT")][0]
        text = z.read(name).decode("latin-1")
    except Exception as e:  # keep the old list if NHTSA's file can't be read
        errors.append(f"investigations: {e}")
        return None
    # FLAT_INV.TXT is tab separated: ACTION_NUMBER, MAKE, MODEL, YEAR, COMPNAME,
    # MFR_NAME, ODATE, CDATE, CAMPNO, SUBJECT, SUMMARY
    inv = {}
    for line in text.splitlines():
        f = line.split("\t")
        if len(f) < 10 or f[1].strip().upper() != MAKE:
            continue
        num = f[0].strip()
        row = inv.setdefault(num, {
            "id": num,
            "type": "".join(c for c in num[:2] if c.isalpha()),
            "models": {},
            "component": f[4].strip().title(),
            "opened": parse_date(f[6].strip()),
            "closed": parse_date(f[7].strip()),
            "campaign": f[8].strip(),
            "subject": f[9].strip(),
            "summary": (f[10].strip() if len(f) > 10 else "")[:900],
        })
        model = f[2].strip().upper()
        year = f[3].strip()
        if model:
            row["models"].setdefault(model, set())
            if year.isdigit():
                row["models"][model].add(int(year))
    out = []
    for row in inv.values():
        row["models"] = {m: sorted(y) for m, y in row["models"].items()}
        out.append(row)
    out.sort(key=lambda r: r["opened"] or "", reverse=True)
    return out


def main():
    prev = load_previous()
    errors = []
    this_year = dt.date.today().year
    pairs = {}
    for year in range(this_year + 1, FIRST_YEAR - 1, -1):
        for issue in ("r", "c"):
            MODEL_CALLS.append((year, issue))
            for m in models_for_year(year, issue):
                pairs.setdefault(m, set()).add(year)
        time.sleep(0.2)

    if not pairs:
        print("NHTSA model list came back empty; keeping previous data.", file=sys.stderr)
        sys.exit(0 if prev else 1)

    recalls = {}
    models = {}
    for model in sorted(pairs, key=lambda m: (MODEL_ORDER.index(m) if m in MODEL_ORDER else 99, m)):
        ylist = sorted(pairs[model])
        mrow = {"name": model.title().replace("Model ", "Model "), "years": {}}
        for year in ylist:
            yrow = {"recalls": [], "complaints": 0, "crash": 0, "fire": 0, "injuries": 0,
                    "deaths": 0, "components": {}}
            try:
                for r in recalls_for(model, year):
                    camp = r.get("NHTSACampaignNumber", "").strip()
                    if not camp:
                        continue
                    yrow["recalls"].append(camp)
                    rec = recalls.setdefault(camp, {
                        "id": camp,
                        "date": campaign_date(r),
                        "component": (r.get("Component") or "").strip(),
                        "summary": (r.get("Summary") or "").strip(),
                        "consequence": (r.get("Consequence") or "").strip(),
                        "remedy": (r.get("Remedy") or "").strip(),
                        "ota": is_ota(r),
                        "park_it": bool(r.get("parkIt")),
                        "park_outside": bool(r.get("parkOutSide")),
                        "vehicles": {},
                    })
                    rec["vehicles"].setdefault(model, set()).add(year)
            except RuntimeError as e:
                errors.append(f"recalls {model} {year}: {e}")
            try:
                for c in complaints_for(model, year):
                    yrow["complaints"] += 1
                    yrow["crash"] += 1 if c.get("crash") else 0
                    yrow["fire"] += 1 if c.get("fire") else 0
                    yrow["injuries"] += int(c.get("numberOfInjuries") or 0)
                    yrow["deaths"] += int(c.get("numberOfDeaths") or 0)
                    for comp in str(c.get("components") or "UNKNOWN").split(","):
                        comp = comp.strip().title() or "Unknown"
                        yrow["components"][comp] = yrow["components"].get(comp, 0) + 1
            except RuntimeError as e:
                errors.append(f"complaints {model} {year}: {e}")
            yrow["recalls"] = sorted(set(yrow["recalls"]))
            top = sorted(yrow["components"].items(), key=lambda kv: (-kv[1], kv[0]))[:8]
            yrow["components"] = dict(top)
            mrow["years"][str(year)] = yrow
            time.sleep(0.3)
        models[model] = mrow

    for rec in recalls.values():
        rec["vehicles"] = {m: sorted(y) for m, y in rec["vehicles"].items()}

    investigations = refresh_investigations(errors)
    if investigations is None:
        investigations = prev.get("investigations", [])

    if len(errors) > 20 and prev:
        print(f"Too many errors ({len(errors)}); keeping previous data.", file=sys.stderr)
        for e in errors[:20]:
            print(" ", e, file=sys.stderr)
        sys.exit(0)

    out = {
        "source": "NHTSA (api.nhtsa.gov recalls and complaints; static.nhtsa.gov ODI investigations file)",
        "retrieved": dt.date.today().isoformat(),
        "models": models,
        "recalls": sorted(recalls.values(), key=lambda r: (r["date"], r["id"]), reverse=True),
        "investigations": investigations,
        "errors": errors,
    }
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1, ensure_ascii=False, sort_keys=False)
        f.write("\n")
    print(f"models={len(models)} recalls={len(recalls)} investigations={len(investigations)} errors={len(errors)}")


if __name__ == "__main__":
    main()
