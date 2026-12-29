"""Telegram, SMS och samtal. Utskick köas i databasen och provas igen om nätet ligger nere."""
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from base64 import b64encode

IKON = {"avbrott": "🔌", "lag": "🔋", "steg": "🔋", "dator": "💻", "stang": "🛑", "tillbaka": "✅", "kontakt": "⚠️",
        "kontakt_ater": "✅", "prov": "🔔"}
ELKS = "https://api.46elks.com"
TELEGRAM = "https://api.telegram.org"
NUMMER = re.compile(r"^\+[1-9]\d{6,14}$")


class Fel(Exception):
    def __init__(self, text, slutligt=False, ansluten=True):
        super().__init__(text)
        self.slutligt = slutligt
        self.ansluten = ansluten      # falskt när anropet aldrig kom fram


def _http(url, data=None, huvuden=None):
    req = urllib.request.Request(url, urllib.parse.urlencode(data).encode() if data is not None else None, huvuden or {})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read() or b"{}")


def telegram(i, metod, **data):
    if not i["telegram"]["token"]:
        raise Fel("Telegram-botens nyckel saknas.", True)
    try:
        return _http(f"{TELEGRAM}/bot{i['telegram']['token']}/{metod}", data)["result"]
    except urllib.error.HTTPError as e:
        # Adressen innehåller nyckeln och får aldrig synas i loggar eller fel.
        text = {401: "Telegram godkände inte botens nyckel.", 404: "Telegram godkände inte botens nyckel.",
                403: "Boten får inte skriva i chatten. Öppna boten och tryck på Starta.",
                400: "Telegram hittar inte chatten."}.get(e.code, f"Telegram svarade med fel {e.code}.")
        raise Fel(text, e.code in (400, 401, 403, 404)) from None
    except urllib.error.URLError as e:
        raise Fel(f"Kunde inte nå Telegram ({type(e.reason).__name__}).", ansluten=False) from None
    except Exception as e:
        raise Fel(f"Kunde inte nå Telegram ({type(e).__name__}).") from None


def elks(i, vag, data=None):
    k = i["elks"]
    if not (k["anvandare"] and k["losenord"]):
        raise Fel("Uppgifterna till 46elks saknas.", True)
    auth = "Basic " + b64encode(f"{k['anvandare']}:{k['losenord']}".encode()).decode()
    try:
        return _http(f"{ELKS}{vag}", data, {"Authorization": auth})
    except urllib.error.HTTPError as e:
        svar = e.read(300).decode("utf-8", "replace").strip()
        if e.code == 401:
            raise Fel("46elks godkände inte användarnamnet eller lösenordet.", True) from None
        if e.code == 402 or re.search("credit|balance|funds", svar, re.I):
            raise Fel("Saldot hos 46elks räcker inte.", True) from None
        raise Fel(f"46elks svarade: {svar or e.code}", e.code < 500 and e.code != 429) from None
    except urllib.error.URLError as e:        # ingen anslutning: DNS, routern eller internet ligger nere
        raise Fel(f"Kunde inte nå 46elks ({type(e.reason).__name__}).", ansluten=False) from None
    except Exception as e:                    # avbrott efter att anropet skickats, samtalet kan ha gått iväg
        raise Fel(f"Kunde inte nå 46elks ({type(e).__name__}).") from None


class Larm:
    GILTIGT = 2 * 3600       # äldre utskick än så är inte längre intressanta
    VANTAR = "väntar på nätet"
    NATVANTAN = 30           # sekunder mellan försöken när nätet ligger nere
    NATFORSOK = 60           # så många sådana försök, ungefär 30 minuter, sedan glesare. De räknas inte som ringförsök

    def __init__(self, lager, sov=time.sleep):
        self.lager, self.sov = lager, sov
        self.vacker = threading.Event()
        self.omgang = 0          # ökas när strömmen är tillbaka, då avbryts pågående uppringning

    def starta(self):
        threading.Thread(target=self._arbeta, daemon=True).start()

    def larma(self, typ, text, val=None):
        """val = vilka kanaler. Utelämnas det gäller inställningarna för larmtypen."""
        i = self.lager.installningar()
        val = val or i["larm"].get(typ, {})
        if typ == "tillbaka":
            self.omgang += 1
        ringa = []
        if val.get("telegram") and i["telegram"]["token"] and i["telegram"]["chatt"]:
            self._koa(typ, "telegram", i["telegram"]["chatt"],
                      f"{IKON.get(typ, '')} {time.strftime('%H:%M')} {text}")
        for m in i["mottagare"]:
            if val.get("sms") and m["sms"]:
                self._koa(typ, "sms", m["nummer"], f"{time.strftime('%H:%M')} {text}")
            if val.get("samtal") and m["samtal"]:
                ringa.append(m)
        self.vacker.set()
        if ringa:
            threading.Thread(target=self.ring, args=(typ, ringa, self.omgang), daemon=True).start()

    def _koa(self, typ, kanal, till, text):
        self.lager.kor("INSERT INTO utskick(ts,typ,kanal,mottagare,text,status) VALUES(?,?,?,?,?,'kö')",
                       int(time.time()), typ, kanal, till, text)

    def _arbeta(self):
        while True:
            self.vacker.wait(5)
            self.vacker.clear()
            try:
                self.tom_ko()
            except Exception as e:
                print(f"Fel i utskicken: {type(e).__name__}: {e}", flush=True)

    def tom_ko(self):
        nu = int(time.time())
        for u in self.lager.rader("SELECT * FROM utskick WHERE status='kö' AND nasta<=? ORDER BY id", nu):
            i = self.lager.installningar()
            try:
                if u["kanal"] == "telegram":
                    telegram(i, "sendMessage", chat_id=u["mottagare"], text=u["text"])
                else:
                    elks(i, "/a1/sms", {"from": i["elks"]["avsandare"], "to": u["mottagare"], "message": u["text"]})
                self._klar(u["id"], "skickat", "")
            except Fel as e:
                if e.slutligt or nu - u["ts"] > self.GILTIGT:
                    self._klar(u["id"], "misslyckades", str(e))
                else:
                    n = u["forsok"] + 1
                    # Har anropet skickats kan meddelandet ha gått fram. Då är väntan längre, så att det inte blir många dubbletter.
                    tatt = not e.ansluten and nu - u["ts"] < self.NATVANTAN * self.NATFORSOK
                    vanta = self.NATVANTAN if tatt else min(300, 15 * 2 ** min(n, 5))
                    self.lager.kor("UPDATE utskick SET forsok=?, nasta=?, detalj=? WHERE id=?",
                                   n, nu + vanta, str(e), u["id"])

    def _klar(self, id_, status, detalj):
        self.lager.kor("UPDATE utskick SET status=?, detalj=? WHERE id=?", status, detalj, id_)

    def ring(self, typ, lista, omgang):
        """Ringer mottagarna i tur och ordning tills någon svarar. Ingen hos oss behöver nås från internet."""
        i, natfel = self.lager.installningar(), 0
        for forsok in range(1, i["samtal"]["forsok"] + 1):
            if forsok > 1:
                self.sov(i["samtal"]["vantan"] * 60)
            for m in lista:
                if omgang != self.omgang:
                    return
                rad = None
                while True:
                    start = time.monotonic()
                    status, detalj = self._ett_samtal(self.lager.installningar(), typ, m["nummer"])
                    if status != self.VANTAR:
                        break
                    if natfel >= self.NATFORSOK:
                        status = "misslyckades"
                        break
                    natfel += 1
                    if rad is None:
                        rad = self._samtalsrad(typ, m["nummer"], status, detalj, forsok)
                    self.sov(max(5, self.NATVANTAN - (time.monotonic() - start)))
                    if omgang != self.omgang:
                        self._klar(rad, "avbrutet", "Strömmen kom tillbaka innan 46elks gick att nå")
                        return
                if rad is None:
                    self._samtalsrad(typ, m["nummer"], status, detalj, forsok)
                else:
                    self._klar(rad, status, detalj)
                if status == "svarade" or detalj.endswith("\u200b"):
                    return

    def _samtalsrad(self, typ, nummer, status, detalj, forsok):
        return self.lager.kor("INSERT INTO utskick(ts,typ,kanal,mottagare,text,status,detalj,forsok) VALUES(?,?,?,?,?,?,?,?) RETURNING id",
                              int(time.time()), typ, "samtal", nummer, "", status, detalj, forsok)[0]["id"]

    def _ett_samtal(self, i, typ, nummer):
        if not NUMMER.match(i["elks"]["nummer"]):
            return "misslyckades", "Numret att ringa från saknas.\u200b"
        try:
            s = elks(i, "/a1/calls", {"from": i["elks"]["nummer"], "to": nummer,
                                      "voice_start": json.dumps({"play": f"{i['elks']['ljudbas']}{typ}.mp3"})})
            for _ in range(30):
                self.sov(5)
                try:
                    lage = elks(i, f"/a1/calls/{urllib.parse.quote(str(s['id']))}").get("state")
                except Fel:
                    continue
                if lage == "success":
                    return "svarade", ""
                if lage in ("failed", "busy"):
                    return "inget svar", "Upptaget eller avvisat" if lage == "busy" else ""
            return "okänt", "46elks lämnade inget slutbesked"
        except Fel as e:
            if not e.ansluten:
                return self.VANTAR, str(e)
            # Nollbreddstecknet betyder att det inte är lönt att försöka igen.
            return "misslyckades", str(e) + ("\u200b" if e.slutligt else "")
