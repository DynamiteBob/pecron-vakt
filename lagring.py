"""SQLite: mätvärden, händelser, avbrott, utskick och inställningar."""
import copy
import json
import os
import sqlite3
import threading
import time

TATT = 86400          # sekunder som varje avläsning sparas. Därefter glesas de ut till ett värde i minuten.

FORVALT = {
    "pecron": {"ip": "", "namn": "", "product_key": "", "device_key": "", "auth_key": "", "tsl": {}},
    "telegram": {"token": "", "chatt": ""},
    "elks": {"anvandare": "", "losenord": "", "avsandare": "Pecron", "nummer": "",
             "ljudbas": "https://cdn.jsdelivr.net/gh/DynamiteBob/pecron-vakt@main/ljud/"},
    "mottagare": [],                       # {namn, nummer, sms, samtal}
    "samtal": {"forsok": 3, "vantan": 2},  # minuter mellan försöken
    "nivaer": {"avbrott": 90, "lag": 50, "dator": 30, "stang": 20, "kapacitet": 2048,
               "avbrottstid": 60},              # E2400LFP laddar om vid 95 % på nätström, så reserven avbrott ska ligga lägre
    "avstangning": False,
    "datoravstangning": False,
    "steg": {str(n): {"telegram": True, "sms": False} for n in range(90, 0, -10)},     # avisering var tionde procent
    "sparas": {"minuter_dagar": 90, "timmar_ar": 5},
    "larm": {
        "avbrott":     {"telegram": True, "sms": True, "samtal": True},
        "lag":         {"telegram": True, "sms": False, "samtal": False},
        "dator":       {"telegram": True, "sms": False, "samtal": False},
        "stang":       {"telegram": True, "sms": True, "samtal": False},
        "tillbaka":    {"telegram": True, "sms": False, "samtal": False},
        "kontakt":     {"telegram": True, "sms": False, "samtal": False},
        "kontakt_ater": {"telegram": True, "sms": False, "samtal": False},
    },
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS matning(ts INTEGER PRIMARY KEY, pct REAL, volt REAL, temp REAL, inn REAL, ut REAL);
CREATE TABLE IF NOT EXISTS timme(ts INTEGER PRIMARY KEY, pct REAL, pct_min REAL, volt REAL, temp REAL,
                                 inn REAL, ut REAL, n INTEGER);
CREATE TABLE IF NOT EXISTS handelse(id INTEGER PRIMARY KEY, ts INTEGER, typ TEXT, text TEXT);
CREATE TABLE IF NOT EXISTS avbrott(id INTEGER PRIMARY KEY, start INTEGER, slut INTEGER, pct_start REAL,
                                   pct_min REAL, wh REAL DEFAULT 0);
CREATE TABLE IF NOT EXISTS utskick(id INTEGER PRIMARY KEY, ts INTEGER, typ TEXT, kanal TEXT, mottagare TEXT,
                                   text TEXT, status TEXT, detalj TEXT, forsok INTEGER DEFAULT 0, nasta INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS varde(namn TEXT PRIMARY KEY, json TEXT);
"""


def sla_ihop(bas, nytt):
    """Förvalen fyller i det som saknas, så att gamla databaser klarar nya inställningar."""
    ut = dict(bas)
    for k, v in (nytt or {}).items():
        ut[k] = sla_ihop(bas[k], v) if isinstance(bas.get(k), dict) and isinstance(v, dict) and bas[k] else v
    return ut


class Lager:
    def __init__(self, fil):
        ny = not os.path.exists(fil)
        self.las = threading.RLock()
        self.db = sqlite3.connect(fil, check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(SCHEMA)
        if ny:
            os.chmod(fil, 0o600)      # nycklar och lösenord till larmtjänsterna ligger här

    def kor(self, sql, *a):
        with self.las:
            return self.db.execute(sql, a).fetchall()

    def rader(self, sql, *a):
        return [dict(r) for r in self.kor(sql, *a)]

    def las_varde(self, namn, annars=None):
        r = self.kor("SELECT json FROM varde WHERE namn=?", namn)
        return json.loads(r[0]["json"]) if r else annars

    def satt_varde(self, namn, v):
        self.kor("INSERT OR REPLACE INTO varde VALUES(?,?)", namn, json.dumps(v))

    def installningar(self):
        sparat = self.las_varde("installningar", {})
        n = sparat.get("nivaer") or {}
        if n and "avbrottstid" not in n:           # från 1.4 eller tidigare, då reserven låg på 95 % och larmet gick på spänningen
            n.pop("volt", None)
            n["avbrottstid"] = n.pop("volttid", 0) or FORVALT["nivaer"]["avbrottstid"]
            if n.get("avbrott") == 95:
                n["avbrott"] = FORVALT["nivaer"]["avbrott"]
        return sla_ihop(copy.deepcopy(FORVALT), sparat)

    def spara_installningar(self, i):
        self.satt_varde("installningar", i)

    def matning(self, ts, m):
        ts = int(ts)
        self.kor("INSERT OR REPLACE INTO matning VALUES(?,?,?,?,?,?)",
                 ts, m["pct"], m["volt"], m["temp"], m["inn"], m["ut"])
        self.timme(ts // 3600 * 3600)

    def timme(self, t):
        self.kor("""INSERT OR REPLACE INTO timme SELECT ?,avg(pct),min(pct),avg(volt),avg(temp),avg(inn),avg(ut),count(*)
                    FROM matning WHERE ts>=? AND ts<? HAVING count(*)>0""", t, t, t + 3600)

    def handelse(self, typ, text, ts=None):
        self.kor("INSERT INTO handelse(ts,typ,text) VALUES(?,?,?)", int(ts or time.time()), typ, text)

    def historik(self, fran, till, punkter=700, tatast=60):
        """Minutvärden när de finns, annars timvärden. Glesas ut till högst så här många punkter.
        tatast är minsta antal sekunder mellan punkterna."""
        aldst = self.kor("SELECT min(ts) t FROM matning")[0]["t"]
        minut = aldst is not None and (fran >= aldst or till - fran <= 8 * 86400
                                       or not self.kor("SELECT 1 FROM timme WHERE ts<? LIMIT 1", aldst - 3600))
        tabell, minsta = ("matning", "min(pct)") if minut else ("timme", "min(pct_min)")
        steg = max(tatast if minut else 3600, (till - fran) // punkter)
        return self.rader(f"""SELECT ts/?*? ts, avg(pct) pct, {minsta} pct_min, avg(volt) volt, avg(temp) temp,
                              avg(inn) inn, avg(ut) ut FROM {tabell} WHERE ts>=? AND ts<=? GROUP BY ts/? ORDER BY 1""",
                          steg, steg, fran, till, steg)

    def rensa(self, i, nu=None):
        nu = int(nu or time.time())
        s = i["sparas"]
        self.kor("DELETE FROM matning WHERE ts<?", nu - s["minuter_dagar"] * 86400)
        fran, till = nu - TATT - 30 * 86400, (nu - TATT) // 60 * 60
        self.kor("DELETE FROM matning WHERE ts>=? AND ts<? AND ts NOT IN "
                 "(SELECT min(ts) FROM matning WHERE ts>=? AND ts<? GROUP BY ts/60)", fran, till, fran, till)
        self.kor("DELETE FROM timme WHERE ts<?", nu - int(s["timmar_ar"] * 365.25 * 86400))
        self.kor("DELETE FROM utskick WHERE ts<? AND status!='kö'", nu - 365 * 86400)
        self.kor("DELETE FROM handelse WHERE ts<?", nu - int(s["timmar_ar"] * 365.25 * 86400))
