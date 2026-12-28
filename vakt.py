"""Pecron-vakt: läser batteriet lokalt, larmar i Telegram och begär avstängning av NAS.

Skriver aldrig något till Pecron. Stänger inte av något själv, utan lägger en
signalfil som DSM:s schemalagda uppgift läser.
"""
import json, os, sys, time, urllib.parse, urllib.request
from collections import deque

SIGNAL = os.getenv("SIGNALFIL", "/signal/stang-av")
NYCKEL = "/data/nyckel.json"


def logg(t):
    print(time.strftime("%Y-%m-%d %H:%M:%S"), t, flush=True)


def las_pecron():
    """Ger (procent, watt in, watt ut) eller None."""
    from local_transport import LocalTransport
    from monitor_data import extract_power, extract_soc
    with open(NYCKEL) as f:
        n = json.load(f)
    t = LocalTransport(os.environ["PECRON_IP"], n["auth_key"], device_key=n["device_key"],
                       controls=n.get("tsl") or None)
    try:
        kv = t.read_status() if t.connect() else {}
    finally:
        t.disconnect()
    soc = extract_soc(kv)
    if soc is None or not 0 <= soc <= 100:
        return None
    return (soc,
            extract_power(kv, "total_input_power", "ac_input_power", "dc_input_power"),
            extract_power(kv, "total_output_power", "ac_output_power", "dc_output_power"))


def telegram(metod, **data):
    url = f"https://api.telegram.org/bot{os.environ['TELEGRAM_TOKEN']}/{metod}"
    with urllib.request.urlopen(url, urllib.parse.urlencode(data).encode(), timeout=10) as r:
        return json.loads(r.read())


class Vakt:
    """På batteri = nivån sjunker och Pecron laddar inte.

    På nätström visar Pecron 0 W in när batteriet är fullt, så 0 W räcker inte som tecken.
    """
    BLIND = 900       # sekunder utan avläsning innan vi larmar om det

    def __init__(self, avbrott=95, larm=50, stang=20, skarp=False, skicka=None,
                 signalfil=SIGNAL, nu=0):
        self.niva, self.larm, self.stang, self.skarp = avbrott, larm, stang, skarp
        self.skicka, self.signalfil = skicka or (lambda t: None), signalfil
        self.historik = deque()          # (tid, procent)
        self.sista_avlasning = nu
        self.avbrott = self.halvsagt = self.stangsagt = self.blind = False
        self.laga = 0

    def steg(self, nu, avl):
        if avl is None:
            self.laga = 0
            if not self.blind and nu - self.sista_avlasning >= self.BLIND:
                self.blind = True
                self.skicka("⚠️ Får ingen kontakt med Pecron. Batteriet övervakas inte just nu.")
            return
        self.sista_avlasning = nu
        pct, inn, ut = avl
        if self.blind:
            self.blind = False
            self.skicka(f"✅ Kontakt med Pecron igen. Batteri {pct} %.")

        laddar = (inn or 0) >= 5
        self.historik.append((nu, pct))
        while nu - self.historik[0][0] > 660:
            self.historik.popleft()
        sjunker = pct < self.historik[0][1] and not laddar
        stiger = pct > self.historik[0][1]

        tid = ""
        if ut and ut > 0:
            kvar = max(0, pct - self.stang) / 100 * 2048 * 0.85 / ut
            tid = f" Cirka {int(kvar)} h {int(kvar % 1 * 60)} min kvar till {self.stang} %."

        if not self.avbrott and pct <= self.niva and sjunker:
            self.avbrott = True
            self.skicka(f"🔌 Pecron går på batteri, troligen strömavbrott. Batteri {pct} %.{tid}")

        if not self.halvsagt and self.stang < pct <= self.larm and sjunker:
            self.halvsagt = True
            self.skicka(f"🔋 Batteriet är nere på {pct} %.{tid} Stäng av datorerna för att spara.")

        self.laga = self.laga + 1 if pct <= self.stang and sjunker else 0
        if self.laga >= 3:
            if self.skarp:
                with open(self.signalfil, "w") as f:
                    f.write(str(int(nu)))
            if not self.stangsagt:
                self.stangsagt = True
                self.skicka(f"🛑 Batteri {pct} %. " + (
                    "Synologyn stängs av nu.."
                    if self.skarp else "Provläge: här skulle Synologyn ha stängts av."))

        if self.avbrott and (laddar or stiger):
            self.avbrott = False
            self.skicka(f"✅ Strömmen är tillbaka, Pecron laddar. Batteri {pct} %.")
        if pct >= self.larm + 5:
            self.halvsagt = self.stangsagt = False


def main():
    if "--hitta-chatt" in sys.argv:
        hittade = {u[k]["chat"]["id"]: u[k]["chat"] for u in telegram("getUpdates")["result"]
                   for k in ("message", "my_chat_member", "channel_post") if k in u}
        for i, c in hittade.items():
            print(f"TELEGRAM_CHAT={i}   ({c.get('title') or c.get('first_name')})")
        if not hittade:
            print("Inget hittat. Skriv något till boten först och prova igen.")
        return
    if "--testlarm" in sys.argv:
        telegram("sendMessage", chat_id=os.environ["TELEGRAM_CHAT"],
                 text="✅ Provlarm från Pecron-vakten. Inget har hänt.")
        print("Skickat.")
        return
    if "--visa" in sys.argv:
        a = las_pecron()
        print("Pecron: " + (f"batteri {a[0]} %, in {a[1]} W, ut {a[2]} W" if a else "ingen avläsning"))
        return

    ko = deque(maxlen=20)
    skarp = os.getenv("AVSTANGNING", "nej").strip().lower() == "ja"

    def skicka(text):
        logg(text)
        ko.append(time.strftime("%H:%M ") + text)

    v = Vakt(int(os.getenv("AVBROTT_PROCENT", "95")), int(os.getenv("LARM_PROCENT", "50")),
             int(os.getenv("STANG_PROCENT", "20")),
             skarp, skicka, nu=time.time())
    if os.path.exists(SIGNAL):
        os.remove(SIGNAL)      # gammal signal får aldrig stänga av en nystartad NAS
    logg("Vakten startad, " + ("avstängning på" if skarp else "provläge"))
    varv, forra = 0, None
    while True:
        start = time.time()
        try:
            avl = las_pecron()
        except Exception as e:
            logg(f"Avläsning misslyckades: {type(e).__name__}")
            avl = None
        try:
            v.steg(time.time(), avl)
        except Exception as e:
            logg(f"Fel i vakten: {type(e).__name__}: {e}")
        while ko:
            try:
                telegram("sendMessage", chat_id=os.environ["TELEGRAM_CHAT"], text=ko[0])
                ko.popleft()
            except Exception as e:      # visa aldrig adressen, den innehåller token
                logg(f"Telegram svarade inte: {type(e).__name__}")
                break
        # Varje ändring av nivån loggas, så att vi ser när Pecron normalt börjar ladda.
        if varv % 60 == 0 or (avl and avl[0] != forra):
            logg(f"Batteri {avl[0]} %, in {avl[1]} W, ut {avl[2]} W" if avl else "Ingen avläsning")
        if avl:
            forra = avl[0]
        varv += 1
        time.sleep(max(5, 60 - (time.time() - start)))


if __name__ == "__main__":
    main()
