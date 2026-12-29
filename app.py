"""Pecron-vakt: övervakning i en tråd, webbgränssnitt i de andra."""
import csv
import io
import os
import re
import secrets
import threading
import time
from datetime import timedelta

from flask import Flask, Response, jsonify, request, send_from_directory, session
from werkzeug.security import check_password_hash, generate_password_hash

import larm as larmmod
from lagring import Lager
from larm import NUMMER, Fel, Larm
from vakt import INTERVALL, Vakt, las_pecron, tid_kvar

VERSION = "1.4.3"
DATA = os.getenv("DATA", "/data")
SIGNAL = os.getenv("SIGNALMAPP", "/signal")
lager = Lager(os.path.join(DATA, "vakt.db"))
larm = Larm(lager)


def logg(t):
    print(time.strftime("%Y-%m-%d %H:%M:%S"), t, flush=True)


# --------------------------------------------------------------------------- övervakning
class Overvakning:
    def __init__(self, las=las_pecron):
        self.las_pecron = las
        self.senaste = None
        self.senast_ts = None
        self.fel = None
        self.nu_direkt = threading.Event()
        self.lucka = threading.Lock()
        self.datorer = {}                     # namn -> {"sag": när den senast frågade, "prov": provet den svarat på}
        self.datorprov = 0
        self.nyss = set()                     # larmvägar som strömavbrott och lågt batteri använde vid den här avläsningen
        self.v = Vakt(self.larma, self.stang_av, time.time(), lager.las_varde("tillstand"))
        for f in ("stang-av", "prov"):        # gamla signaler får aldrig stänga av en nystartad NAS
            try:
                os.remove(os.path.join(SIGNAL, f))
            except FileNotFoundError:
                pass

    def larma(self, typ, text, val=None):
        logg(f"{typ}: {text}")
        lager.handelse(typ, text)
        if typ == "avbrott":
            t, p = self.v.sjunkit_sedan or (time.time(), self.senaste["pct"])
            lager.kor("INSERT INTO avbrott(start,pct_start,pct_min) VALUES(?,?,?)", int(t), p, self.senaste["pct"])
        if typ == "tillbaka":
            lager.kor("UPDATE avbrott SET slut=? WHERE slut IS NULL", int(time.time()))
        if typ in ("avbrott", "lag"):
            self.nyss |= {k for k, v in lager.installningar()["larm"][typ].items() if v}
        if typ == "steg":                     # samma tider står redan i larmet som gick ut vid samma avläsning
            val = {k: v and k not in self.nyss for k, v in val.items()}
        larm.larma(typ, text, val)

    def stang_av(self, nu):
        skriv(os.path.join(SIGNAL, "stang-av"), str(int(nu)))

    def aktiva_datorer(self, nu):
        return [n for n, d in list(self.datorer.items()) if nu - d["sag"] < 300]

    def ett_varv(self):
        with self.lucka:
            i = lager.installningar()
            if not (i["pecron"]["ip"] and i["pecron"]["auth_key"]):
                self.v.sista_avlasning = time.time()
                return
            m = None
            try:
                m = self.las_pecron(i["pecron"])
                self.fel = None if m else "Pecron svarade inte."
                if m and self.v.orimlig(time.time(), m["pct"]):
                    logg(f"Batterinivån {m['pct']} % är orimlig och används inte")
                    m, self.fel = None, "Pecron gav en orimlig batterinivå."
            except Exception as e:
                self.fel = f"Avläsningen misslyckades ({type(e).__name__})."
            nu = time.time()
            if m:
                fore = self.senast_ts
                self.senaste, self.senast_ts = m, nu
                lager.matning(nu, m)
                if self.v.avbrott and fore:
                    lager.kor("UPDATE avbrott SET pct_min=min(pct_min,?), wh=wh+? WHERE slut IS NULL",
                              m["pct"], (m["ut"] or 0) * min(nu - fore, 300) / 3600)
            self.nyss = set()
            fore_minne = self.v.minne()
            self.v.steg(nu, m, i["nivaer"], i["avstangning"],
                        i["datoravstangning"] and bool(self.aktiva_datorer(nu)), i["steg"])
            if self.v.minne() != fore_minne:
                lager.satt_varde("tillstand", self.v.minne())

    def kor(self):
        logg(f"Pecron-vakt {VERSION} startad")
        stadat = 0
        while True:
            start = time.time()
            try:
                self.ett_varv()
                if start - stadat >= 3600:
                    stadat = start
                    lager.rensa(lager.installningar())
                    s = self.senaste
                    logg(f"Batteri {s['pct']} %, in {s['inn']} W, ut {s['ut']} W" if s else self.fel or "Ingen Pecron är kopplad än")
            except Exception as e:
                logg(f"Fel i övervakningen: {type(e).__name__}: {e}")
            self.nu_direkt.wait(max(5, INTERVALL - (time.time() - start)))
            self.nu_direkt.clear()


def skriv(fil, text):
    with open(fil + ".ny", "w") as f:
        f.write(text)
    os.replace(fil + ".ny", fil)


def las_tid(namn):
    try:
        return int(os.path.getmtime(os.path.join(SIGNAL, namn)))
    except OSError:
        return None


vakten = Overvakning()

# --------------------------------------------------------------------------- webb
app = Flask(__name__, static_folder=None)
nyckel = lager.las_varde("sessionsnyckel")
if not nyckel:
    nyckel = secrets.token_hex(32)
    lager.satt_varde("sessionsnyckel", nyckel)
app.secret_key = nyckel
app.config.update(SESSION_COOKIE_NAME="pecronvakt", SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Strict",
                  PERMANENT_SESSION_LIFETIME=timedelta(days=30), MAX_CONTENT_LENGTH=64 * 1024)
OPPNA = {"/api/lage", "/api/skapa", "/api/login", "/api/dator"}
forsok = {}          # adress -> [tider för misslyckade inloggningar]
pecronkonton = {}    # tillfälliga inloggningar mot Pecron, bara i minnet


class Ogiltigt(Exception):
    pass


@app.errorhandler(Ogiltigt)
@app.errorhandler(Fel)
def visa_fel(e):
    return jsonify(fel=str(e).strip("\u200b")), 400


@app.before_request
def vakta():
    if not request.path.startswith("/api/"):
        return None
    if request.method != "GET":
        # Andra webbplatser kan inte skicka den här rubriken, det skyddar mot förfalskade anrop.
        if request.headers.get("X-Pecron-Vakt") != "1" or not isinstance(request.get_json(silent=True), dict):
            return jsonify(fel="Ogiltigt anrop."), 400
    if request.path not in OPPNA and session.get("v") != lager.las_varde("losenordsversion", 0):
        return jsonify(fel="Logga in igen."), 401
    return None


@app.after_request
def rubriker(r):
    r.headers["Content-Security-Policy"] = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
                                            "connect-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers["Referrer-Policy"] = "no-referrer"
    r.headers["Cache-Control"] = "no-store" if request.path.startswith("/api/") else "no-cache"
    return r


@app.get("/")
def start():
    return send_from_directory("static", "index.html")


@app.get("/<path:fil>")
def statiskt(fil):
    return send_from_directory("static", fil)


def krav_losenord(l):
    if not isinstance(l, str) or len(l) < 10 or len(l) > 200:
        raise Ogiltigt("Lösenordet ska ha minst 10 tecken.")


def logga_in():
    session.clear()
    session.permanent = True
    session["v"] = lager.las_varde("losenordsversion", 0)


def satt_losenord(l):
    lager.satt_varde("losenord", generate_password_hash(l))
    lager.satt_varde("losenordsversion", secrets.token_hex(8))     # loggar ut alla andra


@app.get("/api/lage")
def lage():
    har = lager.las_varde("losenord")
    inne = bool(har) and session.get("v") == lager.las_varde("losenordsversion", 0)
    return jsonify(lage="skapa" if not har else "inne" if inne else "login", version=VERSION)


skapa_las = threading.Lock()


@app.post("/api/skapa")
def skapa():
    with skapa_las:
        if lager.las_varde("losenord"):
            raise Ogiltigt("Lösenordet är redan valt.")
        l = request.json.get("losenord")
        krav_losenord(l)
        satt_losenord(l)
    logga_in()
    return jsonify(ok=True)


@app.post("/api/login")
def login():
    adr, nu = request.remote_addr, time.time()
    fel = [t for t in forsok.get(adr, []) if nu - t < 900]
    if len(fel) >= 8:
        return jsonify(fel="För många försök. Vänta en kvart."), 429
    l = request.json.get("losenord")
    h = lager.las_varde("losenord")
    if not h or not isinstance(l, str) or len(l) > 200 or not check_password_hash(h, l):
        forsok[adr] = fel + [nu]
        return jsonify(fel="Fel lösenord."), 400
    forsok.pop(adr, None)
    logga_in()
    return jsonify(ok=True)


@app.post("/api/logga-ut")
def logga_ut():
    session.clear()
    return jsonify(ok=True)


@app.post("/api/byt-losenord")
def byt():
    if not check_password_hash(lager.las_varde("losenord"), str(request.json.get("nuvarande", ""))[:200]):
        raise Ogiltigt("Det nuvarande lösenordet stämmer inte.")
    krav_losenord(request.json.get("nytt"))
    satt_losenord(request.json["nytt"])
    logga_in()
    return jsonify(ok=True)


@app.get("/api/nu")
def nu():
    i, m, t = lager.installningar(), vakten.senaste, time.time()
    kopplad = bool(i["pecron"]["ip"] and i["pecron"]["auth_key"])
    farsk = bool(vakten.senast_ts and t - vakten.senast_ts < 300)
    status = ("ej-kopplad" if not kopplad else "ingen-kontakt" if vakten.v.blind or not farsk and vakten.fel
              else "vantar" if not m else "avbrott" if vakten.v.avbrott else "laddar" if vakten.v.laddar else "normal")
    dygn = lager.rader("SELECT min(pct) pct_min, max(temp) temp_max, avg(ut) ut_medel, min(volt) volt_min, max(volt) volt_max "
                       "FROM matning WHERE ts>?", int(t) - 86400)[0]
    return jsonify(status=status, namn=i["pecron"]["namn"], ts=vakten.senast_ts, fel=vakten.fel,
                   matning={k: m[k] for k in ("pct", "volt", "temp", "inn", "ut")} if m else None,
                   timmar_kvar={k: tid_kvar(m["pct"], niva, i["nivaer"]["kapacitet"], m["ut"]) if m else None
                                for k, niva in (("dator", i["nivaer"]["dator"]), ("stang", i["nivaer"]["stang"]), ("tomt", 0))},
                   nivaer=i["nivaer"], dygn=dygn, avstangning=i["avstangning"], skript=las_tid("hjartslag"),
                   provsvar=las_tid("provsvar"), larmvagar=larmvagar(i),
                   datoravstangning=i["datoravstangning"], datorprov=vakten.datorprov,
                   datorer=[{"namn": k, **d} for k, d in sorted(vakten.datorer.items())])


def larmvagar(i):
    return {"telegram": bool(i["telegram"]["token"] and i["telegram"]["chatt"]),
            "sms": bool(i["elks"]["losenord"] and any(m["sms"] for m in i["mottagare"])),
            "samtal": bool(i["elks"]["losenord"] and i["elks"]["nummer"] and any(m["samtal"] for m in i["mottagare"]))}


@app.get("/api/alla-varden")
def alla():
    return jsonify(vakten.senaste["alla"] if vakten.senaste else {})


def period():
    nu = int(time.time())
    try:
        dagar = min(max(float(request.args.get("dagar", 1)), 0.04), 7400)
    except ValueError:
        raise Ogiltigt("Ogiltig period.") from None
    return int(nu - dagar * 86400), nu


@app.get("/api/historik")
def historik():
    fran, till = period()
    r = lager.historik(fran, till, 2200, INTERVALL) if till - fran <= 6 * 3600 else lager.historik(fran, till)
    return jsonify(fran=fran, till=till, **{k: [x[k] for x in r] for k in ("ts", "pct", "pct_min", "volt", "temp", "inn", "ut")})


@app.get("/api/historik.csv")
def historik_csv():
    fran, till = period()
    ut = io.StringIO()
    w = csv.writer(ut, delimiter=";")
    w.writerow(["tid", "batteri_procent", "lagsta_procent", "volt", "temperatur", "watt_in", "watt_ut"])
    for x in lager.historik(fran, till, 20000, INTERVALL):
        w.writerow([time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(x["ts"]))] +
                   ["" if x[k] is None else str(round(x[k], 2)).replace(".", ",") for k in ("pct", "pct_min", "volt", "temp", "inn", "ut")])
    return Response("\ufeff" + ut.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=pecron.csv"})


@app.get("/api/handelser")
def handelser():
    return jsonify(handelser=lager.rader("SELECT ts,typ,text FROM handelse ORDER BY id DESC LIMIT 200"),
                   avbrott=lager.rader("SELECT start,slut,pct_start,pct_min,wh FROM avbrott ORDER BY id DESC LIMIT 100"),
                   utskick=lager.rader("SELECT ts,typ,kanal,mottagare,status,replace(detalj,char(8203),'') detalj,forsok "
                                       "FROM utskick ORDER BY id DESC LIMIT 100"))


HEMLIGA = (("telegram", "token"), ("elks", "losenord"))


@app.get("/api/installningar")
def hamta_installningar():
    i = lager.installningar()
    for a, b in HEMLIGA:
        i[a][b + "_finns"] = bool(i[a].pop(b))
    p = i["pecron"]
    i["pecron"] = {"ip": p["ip"], "namn": p["namn"], "device_key": p["device_key"], "kopplad": bool(p["auth_key"])}
    return jsonify(i)


def heltal(v, lagst, hogst, namn):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != int(v) or not lagst <= v <= hogst:
        raise Ogiltigt(f"{namn} ska vara ett heltal mellan {lagst} och {hogst}.")
    return int(v)


def decimaltal(v, lagst, hogst, namn):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not lagst <= v <= hogst:
        raise Ogiltigt(f"{namn} ska vara mellan {lagst} och {hogst}.")
    return round(v, 1)


def text(v, namn, langst=200):
    if not isinstance(v, str) or len(v) > langst:
        raise Ogiltigt(f"{namn} är ogiltigt.")
    return v.strip()


def nummer(v, namn):
    v = "".join(c for c in text(v, namn, 30) if c not in " -()")
    if v.startswith("00"):
        v = "+" + v[2:]
    elif v.startswith("0"):
        v = "+46" + v[1:]
    if not NUMMER.match(v):
        raise Ogiltigt(f"{namn} ska vara ett telefonnummer, till exempel 070-123 45 67.")
    return v


installningslas = threading.Lock()


@app.put("/api/installningar")
def spara():
    """Bara de delar som skickas med ändras. Tomma hemligheter betyder oförändrat."""
    j = request.json
    with installningslas:
        i = lager.installningar()
        try:
            if "ip" in j:
                import ipaddress
                try:
                    ip = ipaddress.IPv4Address(text(j["ip"], "Adressen"))
                except ValueError:
                    raise Ogiltigt("Skriv Pecrons IP-adress, till exempel 192.168.1.50.") from None
                if not ip.is_private or ip.is_loopback or ip.is_link_local:
                    raise Ogiltigt("Pecron ska ha en adress i ditt eget nätverk.")
                i["pecron"]["ip"] = str(ip)
            if "telegram" in j:
                t = j["telegram"]
                if t.get("token"):
                    tok = text(t["token"], "Botens nyckel")
                    if not re.fullmatch(r"\d{5,20}:[A-Za-z0-9_-]{20,80}", tok):
                        raise Ogiltigt("Botens nyckel ser inte rätt ut. Den består av siffror, kolon och bokstäver.")
                    i["telegram"]["token"] = tok
                if "chatt" in t:
                    c = text(t["chatt"], "Chattens nummer", 40)
                    if c and not c.lstrip("-").isdigit():
                        raise Ogiltigt("Chattens nummer ska bara innehålla siffror.")
                    i["telegram"]["chatt"] = c
            if "elks" in j:
                e = j["elks"]
                if "anvandare" in e:
                    i["elks"]["anvandare"] = text(e["anvandare"], "Användarnamnet")
                if e.get("losenord"):
                    i["elks"]["losenord"] = text(e["losenord"], "Lösenordet")
                if "avsandare" in e:
                    a = text(e["avsandare"], "Avsändaren", 20)
                    if not (NUMMER.match(a) or (3 <= len(a) <= 11 and a.isascii() and a.isalnum() and a[0].isalpha())):
                        raise Ogiltigt("Avsändaren ska vara 3–11 bokstäver eller siffror (inte å, ä, ö), eller ett nummer.")
                    i["elks"]["avsandare"] = a
                if "nummer" in e:
                    i["elks"]["nummer"] = nummer(e["nummer"], "Numret att ringa från") if e["nummer"] else ""
                if "ljudbas" in e:
                    b = text(e["ljudbas"], "Adressen till ljudfilerna", 300)
                    if not b.startswith("https://"):
                        raise Ogiltigt("Adressen till ljudfilerna ska börja med https://.")
                    i["elks"]["ljudbas"] = b.rstrip("/") + "/"
            if "mottagare" in j:
                if not isinstance(j["mottagare"], list) or len(j["mottagare"]) > 10:
                    raise Ogiltigt("Högst tio mottagare.")
                i["mottagare"] = [{"namn": text(m["namn"], "Namnet", 60), "nummer": nummer(m["nummer"], "Mottagarens nummer"),
                                   "sms": m["sms"] is True, "samtal": m["samtal"] is True} for m in j["mottagare"]]
            if "samtal" in j:
                i["samtal"] = {"forsok": heltal(j["samtal"]["forsok"], 1, 10, "Antal försök"),
                               "vantan": heltal(j["samtal"]["vantan"], 1, 30, "Väntetiden")}
            if "nivaer" in j:
                n = j["nivaer"]
                ny = {"avbrott": heltal(n["avbrott"], 5, 99, "Nivån för strömavbrott"),
                      "lag": heltal(n["lag"], 5, 99, "Nivån för lågt batteri"),
                      "dator": heltal(n["dator"], 5, 99, "Nivån för datorn"),
                      "stang": heltal(n["stang"], 5, 99, "Nivån för avstängning av NAS"),
                      "kapacitet": heltal(n["kapacitet"], 100, 50000, "Kapaciteten"),
                      "volt": decimaltal(n.get("volt", i["nivaer"]["volt"]), 10, 60, "Spänningen för strömavbrott"),
                      "volttid": heltal(n.get("volttid", i["nivaer"]["volttid"]), 0, 900, "Tiden för larm på spänning")}
                i["nivaer"] = ny
            if "avstangning" in j:
                i["avstangning"] = j["avstangning"] is True
            if "datoravstangning" in j:
                i["datoravstangning"] = j["datoravstangning"] is True
            if "sparas" in j:
                i["sparas"] = {"minuter_dagar": heltal(j["sparas"]["minuter_dagar"], 7, 1095, "Minutvärden"),
                               "timmar_ar": heltal(j["sparas"]["timmar_ar"], 1, 20, "Timvärden")}
            if "larm" in j:
                for typ in i["larm"]:
                    if typ in j["larm"]:
                        i["larm"][typ] = {k: j["larm"][typ].get(k) is True for k in ("telegram", "sms", "samtal")}
                i["larm"]["dator"]["samtal"] = False      # det finns ingen inspelning för det larmet
            if "steg" in j:
                i["steg"] = {n: {k: j["steg"][n].get(k) is True for k in ("telegram", "sms")} for n in i["steg"]}
        except (KeyError, TypeError, AttributeError):
            raise Ogiltigt("Något fält saknas eller är ogiltigt.") from None
        lager.spara_installningar(i)
    vakten.nu_direkt.set()
    return jsonify(ok=True)


@app.post("/api/pecron/login")
def pecron_login():
    from cloud_api import get_user_devices
    from cloud_api import login as pecron
    from constants import REGIONS
    region = REGIONS.get(request.json.get("region"))
    if not region:
        raise Ogiltigt("Välj region.")
    try:
        token = pecron(text(request.json.get("epost"), "E-postadressen"), text(request.json.get("losenord"), "Lösenordet"), region)["token"]
        enheter = get_user_devices(token, region)
    except Ogiltigt:
        raise
    except Exception as e:
        logg(f"Inloggningen hos Pecron misslyckades ({type(e).__name__})")
        raise Ogiltigt("Pecron godkände inte inloggningen. Kontrollera uppgifterna och regionen.") from None
    if not enheter:
        raise Ogiltigt("Kontot har inga enheter i den regionen. Prova den andra.")
    pecronkonton.clear()
    id_ = secrets.token_urlsafe(16)
    pecronkonton[id_] = (time.time(), token, region, enheter)
    return jsonify(id=id_, enheter=[{"namn": e["name"], "nyckel": e["device_key"]} for e in enheter])


@app.post("/api/pecron/valj")
def pecron_valj():
    from cloud_api import get_auth_key, get_product_tsl
    konto = pecronkonton.get(request.json.get("id"))
    if not konto or time.time() - konto[0] > 900:
        raise Ogiltigt("Inloggningen har gått ut. Logga in hos Pecron igen.")
    _, token, region, enheter = konto
    e = next((x for x in enheter if x["device_key"] == request.json.get("nyckel")), None)
    if not e:
        raise Ogiltigt("Välj en enhet.")
    # Frågar getAuthKey först och regenerateAuthKey om det nekas. Det senare är samma anrop som tillverkarens app gör.
    try:
        auth = get_auth_key(token, region, e["product_key"], e["device_key"])
    except Exception as fel:
        logg(f"Pecron lämnade inte ut den lokala nyckeln: {fel}")
        raise Ogiltigt(f"Pecron lämnade inte ut den lokala nyckeln. Svar: {str(fel)[:150]}") from None
    tsl = get_product_tsl(token, region, e["product_key"])
    with installningslas:
        i = lager.installningar()
        i["pecron"].update(namn=e["name"], product_key=e["product_key"], device_key=e["device_key"], auth_key=auth, tsl=tsl)
        lager.spara_installningar(i)
    pecronkonton.clear()
    vakten.nu_direkt.set()
    return jsonify(ok=True)


@app.post("/api/pecron/testa")
def pecron_testa():
    vakten.ett_varv()
    if vakten.fel or not vakten.senaste:
        raise Ogiltigt(vakten.fel or "Fyll i adressen och koppla Pecron först.")
    return jsonify(ok=f"Kontakt med Pecron. Batteri {vakten.senaste['pct']} %.")


@app.post("/api/telegram/hitta")
def hitta():
    chattar = {}
    for u in larmmod.telegram(lager.installningar(), "getUpdates"):
        for k in ("message", "my_chat_member", "channel_post"):
            if k in u:
                c = u[k]["chat"]
                chattar[str(c["id"])] = c.get("title") or " ".join(x for x in (c.get("first_name"), c.get("last_name")) if x)
    if not chattar:
        raise Ogiltigt("Ingen chatt hittades. Skriv något till boten i Telegram och prova igen.")
    return jsonify(chattar=[{"id": k, "namn": v} for k, v in chattar.items()])


@app.post("/api/testa/<kanal>")
def testa(kanal):
    i = lager.installningar()
    if kanal not in ("telegram", "sms", "samtal"):
        raise Ogiltigt("Okänd larmväg.")
    if not larmvagar(i)[kanal]:
        raise Ogiltigt("Larmvägen är inte färdig. Fyll i uppgifterna och spara först.")
    larm.larma("prov", "Prov från Pecron-vakten. Inget har hänt.", {kanal: True})
    return jsonify(ok="Provet är på väg. Resultatet syns under Händelser.")


@app.post("/api/testa-avstangning")
def testa_avstangning():
    skriv(os.path.join(SIGNAL, "prov"), str(int(time.time())))
    return jsonify(ok=True)


@app.post("/api/testa-dator")
def testa_dator():
    if not vakten.aktiva_datorer(time.time()):
        raise Ogiltigt("Ingen dator har frågat de senaste fem minuterna. Installera skriptet på datorn först.")
    vakten.datorprov = int(time.time())
    return jsonify(ok=True)


@app.get("/api/dator")
def dator():
    """Skriptet på datorn frågar här, utan inloggning. Svaret säger bara om det är dags att stänga av."""
    namn, prov, t = request.args.get("namn", ""), request.args.get("prov", ""), time.time()
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,63}", namn):
        raise Ogiltigt("Datorns namn saknas eller är ogiltigt.")
    for k, d in list(vakten.datorer.items()):
        if t - d["sag"] > 30 * 86400:
            vakten.datorer.pop(k, None)
    if namn not in vakten.datorer and len(vakten.datorer) >= 20:
        raise Ogiltigt("För många datorer.")
    d = vakten.datorer.setdefault(namn, {"sag": 0, "prov": 0})
    d["sag"] = int(t)
    if prov and prov == str(vakten.datorprov):
        d["prov"] = vakten.datorprov
    farsk = bool(vakten.senast_ts and t - vakten.senast_ts < 300)
    return jsonify(stang=bool(lager.installningar()["datoravstangning"] and vakten.v.dator_lagt and farsk),
                   avbrott=vakten.v.datoromgang, pct=vakten.senaste["pct"] if vakten.senaste else None,
                   prov=vakten.datorprov if t - vakten.datorprov < 600 else 0)


if __name__ == "__main__":
    from waitress import serve
    larm.starta()
    threading.Thread(target=vakten.kor, daemon=True).start()
    serve(app, host="0.0.0.0", port=8080, threads=8, ident=None)
