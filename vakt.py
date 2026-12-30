"""Avläsning och bedömning. Skriver aldrig något till Pecron."""
from collections import deque

INTERVALL = 10       # sekunder mellan avläsningarna. Från 25 och uppåt ska anslutningen i stället stängas varje gång.

STEG = range(10, 100, 10)      # nivåerna för avisering var tionde procent


class Forbindelse:
    """Håller anslutningen till Pecron öppen mellan avläsningarna.

    Pecron klarar bara några få anslutningar åt gången och tappar avläsningar om man ansluter på nytt så här tätt.
    Den stänger själv anslutningar som är overksamma i ungefär 30 sekunder.
    """
    def __init__(self):
        self.t = self.till = None

    def las(self, p):
        from local_transport import LocalTransport
        till = (p["ip"], p["auth_key"], p["device_key"], p.get("tsl") or None)
        if till != self.till:
            self.stang()
            self.t, self.till = LocalTransport(till[0], till[1], device_key=till[2], controls=till[3]), till
        kv = {}
        try:
            if self.t.connected:
                kv = self.t.read_status()
            if not kv:                       # ny eller tappad anslutning: ett försök till, från början
                self.t.disconnect()
                kv = self.t.read_status() if self.t.connect() else {}
        finally:
            if not kv:
                self.t.disconnect()
        return kv

    def stang(self):
        if self.t:
            self.t.disconnect()


forbindelse = Forbindelse()


def pa_batteri(kv, volt, inn, ut):
    """Sant när Pecron går på batteri, falskt på nätström, None när det inte går att avgöra.

    ups_status_hm följer inkommande spänning, men bara medan AC-uttagen är på. Batteriströmmen är negativ vid urladdning:
    omkring -9 A vid 380 W ut under ett avbrott, men högst -0,1 A på nätström, även när batteriet vilar.
    """
    if (inn or 0) >= 5:
        return False
    if kv.get("ac_switch_hm") is False:
        return None
    ups = kv.get("ups_status_hm")
    ups = ups if isinstance(ups, bool) else None
    try:
        ampere = float(kv["host_packet_data_jdb"]["host_packet_current"])
    except (KeyError, TypeError, ValueError):
        ampere = None
    if ampere is None or not volt or not ut:
        return None if ups is None else not ups
    urladdas = ampere <= -0.3 and -ampere * volt >= 0.3 * ut        # batteriet står för en verklig del av lasten
    if ups is False and not urladdas:
        return None                          # värdena säger emot varandra
    return urladdas


def las_pecron(p):
    """Läser Pecron lokalt över wifi. Ger mätvärden, eller None om det inte gick."""
    from constants import SENSOR_FIELDS
    from helpers import _get_kv
    from monitor_data import extract_power, extract_soc, extract_voltage
    kv = forbindelse.las(p)
    soc = extract_soc(kv)
    if soc is None or not 0 <= soc <= 100:
        return None
    try:
        temp = float(_get_kv(kv, SENSOR_FIELDS["temperature"]))
    except (TypeError, ValueError):
        temp = None
    volt = extract_voltage(kv)
    inn = extract_power(kv, "total_input_power", "ac_input_power", "dc_input_power")
    ut = extract_power(kv, "total_output_power", "ac_output_power", "dc_output_power")
    return {"pct": soc, "volt": volt, "temp": temp, "inn": inn, "ut": ut, "batteri": pa_batteri(kv, volt, inn, ut), "alla": kv}


def tid_kvar(pct, till, kapacitet, ut):
    """Timmar tills batteriet är nere på nivån till. 15 procent räknas som förlust i omvandlaren."""
    if not ut or ut <= 0:
        return None
    return max(0, pct - till) / 100 * kapacitet * 0.85 / ut


def tidstext(m, nivaer, skarp, skarp_dator):
    """När datorn och NAS:en når sina nivåer, den som är närmast först. Ska få plats i ett SMS."""
    ut = ""
    for niva, namn, stangs in sorted([(nivaer["dator"], "Datorn", skarp_dator), (nivaer["stang"], "NAS:en", skarp)], reverse=True):
        h = tid_kvar(m["pct"], niva, nivaer["kapacitet"], m["ut"])
        if m["pct"] <= niva:
            ut += f" {namn} har nått sin nivå ({niva} %)" + ("." if stangs else ", stängs inte av.")
        elif h is None:
            ut += f" {namn} stängs av vid {niva} %." if stangs else f" {namn} stängs inte av."
        else:
            minuter = int(h * 60)
            om = f"om ca {minuter // 60} h {minuter % 60} min" if minuter >= 60 else f"om ca {minuter} min"
            ut += f" {namn} stängs av {om} ({niva} %)." if stangs else f" {namn} når {niva} % {om}, stängs inte av."
    return ut


def tiotal(pct):
    """Den lägsta av nivåerna 10, 20 ... 90 som batteriet är på eller under. 100 om det är över alla."""
    return next((n for n in STEG if pct <= n), 100)


class Vakt:
    """Strömavbrott bedöms på Pecrons egna värden, se pa_batteri. Går det inte att avgöra gäller batterinivån som reserv.

    På nätström visar Pecron 0 W in när batteriet är fullt, och nivån sjunker sakta till 95 % innan den laddar igen.
    Varken 0 W, spänningen eller en sjunkande nivå räcker därför som tecken.
    larma(typ, text) anropas för varje larm, för typen steg även med vilka larmvägar som gäller.
    stang_av(nu) när NAS:en ska stängas av.
    dator_lagt är sant medan datorerna ska stängas av. De frågar själva efter det.
    Nivåerna är oberoende av varandra och kan ligga i vilken ordning som helst.
    """
    BLIND = 900       # sekunder utan avläsning innan vi larmar om det
    LAGT = 120        # sekunder på avstängningsnivån innan något stängs av
    GLAPP = 90        # sekunder utan avläsning som gör att den tiden räknas om från början
    NATTID = 30       # sekunder på nätström, utan laddning, innan avbrottet räknas som över
    HOPP = 5          # procentenheter som nivån inte hinner sjunka mellan två avläsningar
    HOPPTID = 60      # sekunder som ett större fall ska hålla i sig innan det godtas
    MINNE = ("avbrott", "halvsagt", "stangsagt", "datorsagt", "blind")

    def __init__(self, larma, stang_av, nu=0, minne=None):
        self.larma, self.stang_av = larma, stang_av
        self.historik = deque()
        self.sista_avlasning = nu
        self.avbrott = self.halvsagt = self.stangsagt = self.datorsagt = self.blind = False
        for k in self.MINNE:
            setattr(self, k, bool((minne or {}).get(k)))
        self.stegsagt = (minne or {}).get("stegsagt")      # lägsta tiotal som har passerats, None före första avläsningen
        self.datoromgang = int((minne or {}).get("datoromgang") or 0)     # när datorerna fick signal, 0 om de inte har fått det
        self.lagt_sedan = None            # när nivån nådde avstängningsnivån
        self.datorlagt_sedan = None       # samma för datorernas nivå
        self.dator_lagt = False
        self.laddar = self.sjunker = False
        self.batteri_sedan = None         # (tid, procent) när Pecron började gå på batteri
        self.nat_sedan = None             # när nätströmmen syntes igen
        self.sista_pct = None             # senaste nivån som godtogs
        self.tvivel = None                # när ett orimligt fall först lästes av
        self.sjunkit_sedan = None         # (tid, procent) när nivån började sjunka

    def minne(self):
        return {k: getattr(self, k) for k in (*self.MINNE, "datoromgang", "stegsagt")}

    def orimlig(self, nu, pct):
        """Sant för ett plötsligt fall, till exempel ett tillfälligt nollvärde. Håller det i sig godtas det."""
        if self.sista_pct is not None and pct < self.sista_pct - self.HOPP:
            self.tvivel = self.tvivel or nu
            if nu - self.tvivel < self.HOPPTID:
                return True
        self.sista_pct, self.tvivel = pct, None
        return False

    def steg(self, nu, m, nivaer, skarp, skarp_dator=False, steglarm=None):
        if m is None:
            if nu - self.sista_avlasning > self.GLAPP:
                self.lagt_sedan = self.datorlagt_sedan = None
                self.dator_lagt = False
                self.batteri_sedan = self.nat_sedan = None
            if not self.blind and nu - self.sista_avlasning >= self.BLIND:
                self.blind = True
                self.larma("kontakt", "Får ingen kontakt med Pecron. Batteriet övervakas inte just nu.")
            return
        self.sista_avlasning = nu
        pct = m["pct"]
        if self.blind:
            self.blind = False
            self.larma("kontakt_ater", f"Kontakt med Pecron igen. Batteri {pct} %.")

        self.laddar = (m["inn"] or 0) >= 5
        self.historik.append((nu, pct))
        while nu - self.historik[0][0] > 660:
            self.historik.popleft()
        sjunker = pct < self.historik[0][1] and not self.laddar
        if sjunker and not self.sjunker:
            self.sjunkit_sedan = self.historik[-2]
        self.sjunker = sjunker
        stiger = pct > self.historik[0][1]
        tid = tidstext(m, nivaer, skarp, skarp_dator)

        batteri = m.get("batteri")               # None lämnar tiderna orörda
        if batteri:
            self.nat_sedan = None
            self.batteri_sedan = self.batteri_sedan or (nu, pct)
        elif batteri is False:
            self.batteri_sedan = None
            self.nat_sedan = nu if self.nat_sedan is None else self.nat_sedan
        if batteri and not self.avbrott and nu - self.batteri_sedan[0] >= nivaer["avbrottstid"]:
            self.avbrott = True
            self.sjunkit_sedan = self.batteri_sedan
            self.larma("avbrott", f"Pecron går på batteri, troligen strömavbrott. Batteri {pct} %.{tid}")

        if batteri is None and not self.avbrott and pct <= nivaer["avbrott"] and sjunker:
            self.avbrott = True
            self.larma("avbrott", f"Pecron går på batteri, troligen strömavbrott. Batteri {pct} %.{tid}")

        if not self.halvsagt and pct <= nivaer["lag"] and sjunker:
            self.halvsagt = True
            self.larma("lag", f"Batteriet är nere på {pct} %.{tid} Stäng av det som inte behövs.")

        if self.stegsagt is None or self.laddar or pct >= self.stegsagt + 3:      # tre procent, så att en nivå som hoppar inte larmar igen
            self.stegsagt = tiotal(pct)
        elif sjunker and tiotal(pct) < self.stegsagt:
            nya = [(steglarm or {}).get(str(n), {}) for n in STEG if tiotal(pct) <= n < self.stegsagt]
            self.stegsagt = tiotal(pct)
            val = {k: any(v.get(k) for v in nya) for k in ("telegram", "sms")}
            if any(val.values()):                       # flera nivåer på en gång, till exempel efter ett glapp, ger bara ett larm
                self.larma("steg", f"Batteri {pct} %.{tid}", val)

        if not (pct <= nivaer["dator"] and sjunker):
            self.datorlagt_sedan = None
        elif self.datorlagt_sedan is None:
            self.datorlagt_sedan = nu
        self.dator_lagt = self.datorlagt_sedan is not None and nu - self.datorlagt_sedan >= self.LAGT
        if self.dator_lagt and not self.datoromgang:
            self.datoromgang = int(nu)
        if self.dator_lagt and skarp_dator and not self.datorsagt:
            self.datorsagt = True
            self.larma("dator", f"Batteri {pct} %. Datorn får signal om att gå i viloläge nu.")

        if not (pct <= nivaer["stang"] and sjunker):
            self.lagt_sedan = None
        elif self.lagt_sedan is None:
            self.lagt_sedan = nu
        if self.lagt_sedan is not None and nu - self.lagt_sedan >= self.LAGT:
            if skarp:
                self.stang_av(nu)
            if not self.stangsagt:
                self.stangsagt = True
                self.larma("stang", f"Batteri {pct} %. " + (
                    "Synologyn stängs av nu." if skarp
                    else "Avstängningen är inte påslagen, så Synologyn fortsätter tills batteriet är tomt."))

        tillbaka = self.laddar or stiger and not batteri
        if self.avbrott and (tillbaka or self.nat_sedan is not None and nu - self.nat_sedan >= self.NATTID):
            self.avbrott = False
            self.larma("tillbaka", f"Strömmen är tillbaka{', Pecron laddar' if tillbaka else ''}. Batteri {pct} %.")
        def over(niva): return tillbaka or pct >= min(100, nivaer[niva] + 5)
        if over("lag"):
            self.halvsagt = False
        if over("stang"):
            self.stangsagt = False
        if over("dator"):
            self.datorsagt, self.datoromgang = False, 0
