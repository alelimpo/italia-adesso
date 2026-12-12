"""Scarica dati reali italiani da fonti gratuite e li salva in data/*.json.

Eseguito da GitHub Actions ogni 30 minuti. Ogni fonte è indipendente:
se una fallisce, le altre vengono comunque aggiornate e il vecchio file resta.
"""
import csv
import io
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
UA = "italia-adesso/1.0 (+https://github.com)"
NOW = datetime.now(timezone.utc)


def get(url, accept=None, timeout=60):
    req = urllib.request.Request(url, headers={"User-Agent": UA, **({"Accept": accept} if accept else {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.read()


def get_json(url, **kw):
    status, body = get(url, **kw)
    return json.loads(body) if body else None


def save(name, obj):
    obj = {"aggiornato": NOW.isoformat(timespec="seconds"), **obj}
    with open(os.path.join(DATA, name + ".json"), "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))


def load(name):
    try:
        with open(os.path.join(DATA, name + ".json"), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


# ---------------------------------------------------------------- INGV
def terremoti():
    start = (NOW - timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%S")
    q = urllib.parse.urlencode({
        "starttime": start, "minmag": 1.5, "minlat": 35, "maxlat": 48, "minlon": 6, "maxlon": 19.5,
        "orderby": "time", "format": "geojson", "limit": 1000,
    })
    status, body = get("https://webservices.ingv.it/fdsnws/event/1/query?" + q)
    feats = json.loads(body)["features"] if status == 200 and body else []
    ev = []
    for f in feats:
        p, c = f["properties"], f["geometry"]["coordinates"]
        ev.append({"t": p["time"], "m": p["mag"], "mt": p.get("magType"), "luogo": p.get("place"),
                   "lat": c[1], "lon": c[0], "km": c[2], "id": p.get("eventId")})
    save("terremoti", {"fonte": "INGV FDSN", "eventi": ev})
    print(f"terremoti: {len(ev)} eventi in 7 giorni")


# ---------------------------------------------------------------- Energia
def energia():
    end = NOW
    start = NOW - timedelta(hours=36)
    q = urllib.parse.urlencode({"country": "it", "start": start.strftime("%Y-%m-%dT%H:%MZ"), "end": end.strftime("%Y-%m-%dT%H:%MZ")})
    j = get_json("https://api.energy-charts.info/public_power?" + q)
    out = {"fonte": "Energy-Charts (Fraunhofer ISE) su dati ENTSO-E/Terna"}
    if isinstance(j, dict) and "production_types" in j:  # formato classico
        ts = j["unix_seconds"]
        out["t"] = ts
        out["serie"] = {p["name"]: p["data"] for p in j["production_types"]}
    elif isinstance(j, dict) and "data" in j:  # formato "envelope"
        rows = j["data"]
        out["t"] = [r["timestamp"] for r in rows]
        keys = sorted({k for r in rows for k in r["values"]})
        names = {s.get("id"): s.get("name", s.get("id")) for s in j.get("series", []) if isinstance(s, dict)}
        out["serie"] = {names.get(k, k): [r["values"].get(k) for r in rows] for k in keys}
        out["unit"] = j.get("unit")
    else:
        raise RuntimeError("formato energy-charts inatteso: " + str(j)[:300])
    # prezzo
    try:
        pj = get_json("https://api.energy-charts.info/price?" + urllib.parse.urlencode({"bzn": "IT-North", "start": start.strftime("%Y-%m-%dT%H:%MZ"), "end": end.strftime("%Y-%m-%dT%H:%MZ")}))
        if "unix_seconds" in pj:
            out["prezzo"] = {"t": pj["unix_seconds"], "v": pj["price"], "unit": pj.get("unit"), "zona": "Nord"}
        else:
            out["prezzo"] = {"t": [r["timestamp"] for r in pj["data"]], "v": [next(iter(r["values"].values()), None) for r in pj["data"]], "unit": pj.get("unit"), "zona": "Nord"}
    except Exception as e:
        print("prezzo: errore", e)
    save("energia", out)
    print("energia: serie", list(out["serie"])[:20], "punti", len(out["t"]))


# ---------------------------------------------------------------- Meteo
CITTA = [
    ("Aosta", 45.737, 7.320), ("Torino", 45.070, 7.687), ("Milano", 45.464, 9.190), ("Trento", 46.067, 11.121),
    ("Venezia", 45.441, 12.316), ("Trieste", 45.650, 13.777), ("Genova", 44.407, 8.934), ("Bologna", 44.494, 11.343),
    ("Firenze", 43.770, 11.256), ("Ancona", 43.616, 13.519), ("Perugia", 43.111, 12.389), ("Roma", 41.893, 12.483),
    ("L'Aquila", 42.350, 13.400), ("Campobasso", 41.561, 14.668), ("Napoli", 40.852, 14.268), ("Bari", 41.117, 16.872),
    ("Potenza", 40.640, 15.806), ("Catanzaro", 38.910, 16.588), ("Palermo", 38.116, 13.361), ("Cagliari", 39.224, 9.122),
]


def meteo():
    q = urllib.parse.urlencode({
        "latitude": ",".join(str(c[1]) for c in CITTA), "longitude": ",".join(str(c[2]) for c in CITTA),
        "current": "temperature_2m,apparent_temperature,relative_humidity_2m,precipitation,weather_code,wind_speed_10m,is_day",
        "timezone": "Europe/Rome",
    })
    j = get_json("https://api.open-meteo.com/v1/forecast?" + q)
    aq = None
    try:
        aq = get_json("https://air-quality-api.open-meteo.com/v1/air-quality?" + urllib.parse.urlencode({
            "latitude": ",".join(str(c[1]) for c in CITTA), "longitude": ",".join(str(c[2]) for c in CITTA),
            "current": "european_aqi,pm2_5,pm10", "timezone": "Europe/Rome"}))
    except Exception as e:
        print("aria: errore", e)
    citta = []
    for i, (nome, la, lo) in enumerate(CITTA):
        c = j[i]["current"]
        row = {"nome": nome, "lat": la, "lon": lo, "ora": c["time"], "temp": c["temperature_2m"],
               "perc": c["apparent_temperature"], "um": c["relative_humidity_2m"], "pioggia": c["precipitation"],
               "codice": c["weather_code"], "vento": c["wind_speed_10m"], "giorno": c["is_day"]}
        if aq:
            a = aq[i]["current"]
            row.update({"aqi": a.get("european_aqi"), "pm25": a.get("pm2_5"), "pm10": a.get("pm10")})
        citta.append(row)
    save("meteo", {"fonte": "Open-Meteo", "citta": citta})
    print("meteo:", len(citta), "città")


# ---------------------------------------------------------------- Protezione civile
def allerte():
    repo = "https://api.github.com/repos/pcm-dpc/DPC-Bollettini-Criticita-Idrogeologica-Idraulica"
    tree = get_json(repo + "/git/trees/master?recursive=1", accept="application/vnd.github+json")
    paths = [t["path"] for t in tree["tree"] if t["type"] == "blob" and t["path"].endswith((".json", ".geojson"))]
    import re as _re
    def key(p):
        m = _re.findall(r"(20\d{6})[_-]?(\d{4})?", p)
        return (m[-1][0], m[-1][1] or "0000", p) if m else ("", "", p)
    paths.sort(key=key)
    print("allerte: file totali", len(paths), "ultimi", paths[-8:])
    today = NOW.astimezone().strftime("%Y%m%d")
    cand = [p for p in paths if p.startswith("files/geojson/") and p.endswith("_today.json")] or paths
    f = cand[-1]
    status, body = get("https://raw.githubusercontent.com/pcm-dpc/DPC-Bollettini-Criticita-Idrogeologica-Idraulica/master/" + urllib.parse.quote(f))
    gj = json.loads(body)
    feats = gj.get("features", []) if isinstance(gj, dict) else []
    zone = []
    for ft in feats:
        pr = dict(ft.get("properties", {}))
        com = pr.pop("Comuni", []) or []
        pr["n_comuni"] = len(com)
        pr["comuni"] = com[:4]
        zone.append(pr)
    print("allerte: file", f, "zone", len(zone), "chiavi top", list(gj)[:10] if isinstance(gj, dict) else type(gj))
    print("allerte: esempio", json.dumps(zone[0], ensure_ascii=False)[:800] if zone else str(gj)[:800])
    save("allerte", {"fonte": "Dipartimento della Protezione Civile", "file": f, "zone": zone})


# ---------------------------------------------------------------- ISTAT
ISTAT = "https://esploradati.istat.it/SDMXWS/rest"


def istat():
    """Bilancio demografico mensile. ISTAT limita a 5 richieste/minuto per IP:
    si scarica al massimo una volta ogni 12 ore e si aspetta 15 s tra le chiamate."""
    old = load("istat")
    if old and old.get("aggiornato") and not os.environ.get("FORCE_ISTAT"):
        age = NOW - datetime.fromisoformat(old["aggiornato"])
        if age < timedelta(hours=12) and old.get("mesi"):
            print("istat: dati recenti, salto")
            return
    flow = os.environ.get("ISTAT_FLOW") or "22_315_DF_DCIS_POPORESBIL1_2"
    if not flow:
        # Modalità scoperta: elenca i dataflow e mostra quelli sul bilancio mensile
        status, body = get(ISTAT + "/dataflow/IT1", accept="application/vnd.sdmx.structure+json;version=1.0")
        j = json.loads(body)
        flows = j.get("data", {}).get("dataflows", [])
        save("istat_flows", {"flows": [{"id": fl.get("id"), "it": (fl.get("names") or {}).get("it"), "en": (fl.get("names") or {}).get("en") or fl.get("name")} for fl in flows]})
        for fl in flows:
            names = fl.get("names") or {}
            nm = names.get("it") or fl.get("name") or ""
            if any(w in nm.lower() for w in ("mensil", "bilancio", "nati", "morti", "decess", "nascit")):
                print("ISTAT FLOW", fl.get("id"), "|", nm, "|", (names.get("en") or ""))
        raise RuntimeError("ISTAT_FLOW non impostato: vedi elenco sopra")
    key = os.environ.get("ISTAT_KEY") or "M..LBIRTH+DEATH+REGOTHC+DEREGOTHC+POPEND.9"
    url = f"{ISTAT}/data/{flow}/{key}?startPeriod={NOW.year - 2}-01&format=csv"
    print("istat:", url)
    status, body = get(url, timeout=180)
    rows = list(csv.DictReader(io.StringIO(body.decode("utf-8-sig"))))
    print("istat: righe", len(rows))
    nomi = {"LBIRTH": "nati", "DEATH": "morti", "REGOTHC": "immigrati", "DEREGOTHC": "emigrati", "POPEND": "popolazione"}
    naz, reg = {}, {}
    for r in rows:
        k = nomi.get(r["DATA_TYPE"])
        if not k or r.get("SEX") != "9" or r["OBS_VALUE"] == "":
            continue
        v = int(float(r["OBS_VALUE"]))
        area, mese = r["REF_AREA"], r["TIME_PERIOD"]
        if area == "IT":
            naz.setdefault(mese, {"mese": mese})[k] = v
            if r.get("OBS_STATUS") == "p":
                naz[mese]["provvisorio"] = True
        elif len(area) == 4 and area[:3] in ("ITC", "ITD", "ITE", "ITF", "ITG", "ITH", "ITI") and k in ("nati", "morti"):
            reg.setdefault(mese, {}).setdefault(area, {})[k] = v
    mesi = [naz[m] for m in sorted(naz) if "nati" in naz[m]]
    if not mesi:
        raise RuntimeError("nessun dato nazionale")
    ultimo = mesi[-1]["mese"]
    print("istat: mesi", len(mesi), "ultimo", mesi[-1], "regioni", len(reg.get(ultimo, {})))
    save("istat", {"fonte": "ISTAT, bilancio demografico mensile (" + flow + ")", "mesi": mesi,
                   "regioni": {"mese": ultimo, "dati": reg.get(ultimo, {})}})


def main():
    os.makedirs(DATA, exist_ok=True)
    only = sys.argv[1:]
    jobs = {"terremoti": terremoti, "energia": energia, "meteo": meteo, "allerte": allerte, "istat": istat}
    stato = (load("stato") or {}).get("fonti", {})
    for name, fn in jobs.items():
        if only and name not in only:
            continue
        try:
            fn()
            stato[name] = {"ok": True, "quando": NOW.isoformat(timespec="seconds")}
        except Exception as e:
            print(f"{name}: ERRORE {type(e).__name__}: {e}")
            prev = stato.get(name, {})
            stato[name] = {"ok": False, "quando": prev.get("quando"), "errore": str(e)[:300]}
        time.sleep(1)
    save("stato", {"fonti": stato})


if __name__ == "__main__":
    main()
