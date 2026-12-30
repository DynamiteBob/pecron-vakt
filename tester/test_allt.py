"""Kör: python -m pytest tester   (kräver flask, waitress och pytest)"""
import itertools
import json
import os
import sys
import tempfile
import threading
import time
import types
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer

os.environ["DATA"] = tempfile.mkdtemp()
os.environ["SIGNALMAPP"] = SIG = tempfile.mkdtemp()
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import pytest

import app as A
import larm as L
from vakt import Forbindelse, Vakt, pa_batteri

N = {"avbrott": 95, "lag": 50, "dator": 30, "stang": 20, "kapacitet": 2048, "avbrottstid": 60}
TOKEN = "12345678:abcdefghijklmnopqrstuvwxyz"


def m(p, inn=0, ut=356):
    return {"pct": p, "volt": 53.0, "temp": 25, "inn": inn, "ut": ut, "alla": {}}


def kor(serie, skarp=False, minne=None, takt=60):
    ut, av = [], []
    v = Vakt(lambda t, x: ut.append(t), av.append, 0, minne)
    for i, a in enumerate(serie):
        v.steg(i * takt, a, N, skarp)
    return ut, av, v


NORMAL = [m(100)] * 30
def ner(a, b): return [m(round(a - i / 3.4)) for i in range(int((a - b) * 3.4))]
def upp(a, b, w=900): return [m(min(100, a + i // 2), w) for i in range((b - a) * 2)]


def test_vakten():
    assert kor(NORMAL * 48)[0] == []
    assert kor([m(100 - i // 120) for i in range(480)] + upp(97, 100, 300))[0] == []
    ut, av, _ = kor(NORMAL + ner(100, 15) + upp(15, 60), True)
    assert ut == ["avbrott", "lag", "stang", "tillbaka"] and av
    ut, av, _ = kor(NORMAL + ner(100, 15))
    assert ut == ["avbrott", "lag", "stang"] and not av
    ut, av, _ = kor(upp(15, 100), True)
    assert ut == [] and not av                                     # NAS startad på nytt medan batteriet laddar
    assert kor(NORMAL + ner(100, 40) + upp(40, 100, 0))[0][-1] == "tillbaka"   # 0 W in fast nivån stiger
    assert kor(NORMAL + [None] * 30 + NORMAL)[0] == ["kontakt", "kontakt_ater"]
    minne = kor(NORMAL + ner(100, 80))[2].minne()                   # omstart mitt i ett avbrott larmar inte igen
    assert kor(ner(80, 70), minne=minne)[0] == []
    assert kor(upp(15, 30), minne={"avbrott": True, "stangsagt": True})[0] == ["tillbaka"]


def test_tatare_avlasning_andrar_inte_tiderna():
    def tatt(serie): return [x for x in serie for _ in range(3)]      # samma förlopp, avläst var 20:e sekund
    for serie in (NORMAL * 48, NORMAL + ner(100, 15) + upp(15, 60), NORMAL + [None] * 30 + NORMAL):
        assert kor(tatt(serie), True, takt=20)[0] == kor(serie, True)[0]
    for serie in (NORMAL * 48, NORMAL + ner(100, 15) + upp(15, 60), NORMAL + [None] * 30 + NORMAL):
        assert kor([x for x in serie for _ in range(6)], True, takt=10)[0] == kor(serie, True)[0]
    assert kor([m(22)] + [m(20)] * 40, True, takt=10)[1][0] == 130
    lag = [m(22)] + [m(20)] * 20
    assert kor(lag, True)[1][0] == 180 and kor(lag, True, takt=20)[1][0] == 140    # två minuter efter första 20 %
    assert kor([m(22)] + [m(20)] * 6, True, takt=20)[1] == []
    assert kor([m(22)] + [m(20)] * 3 + [None] + [m(20)] * 3, True, takt=20)[1][0] == 140      # en missad avläsning gör inget
    assert kor([m(22)] + [m(20)] * 3 + [None] * 5 + [m(20)] * 3, True, takt=20)[1] == []      # men ett längre glapp gör det


def test_anslutningen_ateranvands(monkeypatch):
    logg = []

    class T:
        connected, svar = False, []
        def __init__(self, *a, **k): logg.append("ny")
        def connect(self): logg.append("anslut"); self.connected = True; return True
        def disconnect(self): self.connected = False
        def read_status(self):
            s = T.svar.pop(0)
            if s is None: self.connected = False
            return s or {}

    monkeypatch.setitem(sys.modules, "local_transport", types.SimpleNamespace(LocalTransport=T))
    f, p = Forbindelse(), {"ip": "a", "auth_key": "b", "device_key": "c", "tsl": {}}
    T.svar = [{"x": 1}, {"x": 2}, None, {"x": 3}, None, None]
    assert [f.las(p)["x"] for _ in range(3)] == [1, 2, 3] and logg == ["ny", "anslut", "anslut"]     # tappad en gång, läst ändå
    assert f.las(p) == {} and not f.t.connected
    T.svar = [{"x": 4}]
    assert f.las({**p, "ip": "ny"}) == {"x": 4} and logg.count("ny") == 2


class Falsk(BaseHTTPRequestHandler):
    anrop, svar = [], {}

    def do_POST(self):
        d = dict(urllib.parse.parse_qsl(self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()))
        self.svara(d)

    def do_GET(self):
        self.svara({})

    def svara(self, d):
        Falsk.anrop.append((self.path, d))
        kod, kropp = next((v for k, v in Falsk.svar.items() if k in self.path), (200, {"result": [], "id": "c1", "state": "success"}))
        if isinstance(kropp, list):
            kropp = kropp.pop(0) if len(kropp) > 1 else kropp[0]
        self.send_response(kod); self.end_headers(); self.wfile.write(json.dumps(kropp).encode())

    def log_message(self, *a): pass


@pytest.fixture(autouse=True)
def falsk(monkeypatch):
    s = HTTPServer(("127.0.0.1", 0), Falsk)
    threading.Thread(target=s.serve_forever, args=(.02,), daemon=True).start()
    bas = f"http://127.0.0.1:{s.server_port}"
    monkeypatch.setattr(L, "ELKS", bas); monkeypatch.setattr(L, "TELEGRAM", bas)
    A.larm.sov = lambda s: None
    Falsk.anrop.clear(); Falsk.svar.clear()
    for t in ("utskick", "handelse", "avbrott", "matning", "timme", "varde"):
        if t != "varde": A.lager.kor(f"DELETE FROM {t}")
    yield
    s.shutdown()


H = {"X-Pecron-Vakt": "1"}
@pytest.fixture
def k():
    A.lager.kor("DELETE FROM varde WHERE namn!='sessionsnyckel'"); A.forsok.clear()
    c = A.app.test_client()
    assert c.post("/api/skapa", json={"losenord": "hemligt-ord-1"}, headers=H).status_code == 200
    return c


def fyll(c):
    r = c.put("/api/installningar", headers=H, json={
        "telegram": {"token": TOKEN, "chatt": "42"}, "elks": {"anvandare": "u1", "losenord": "hemlis", "avsandare": "Pecron", "nummer": "0766861234"},
        "mottagare": [{"namn": "A", "nummer": "070-123 45 67", "sms": True, "samtal": True}, {"namn": "B", "nummer": "+46701112233", "sms": False, "samtal": True}]})
    assert r.status_code == 200, r.json


def vanta(villkor):
    for _ in range(100):
        if villkor(): return True
        time.sleep(.03)
    return False


def test_inloggning(k):
    c = A.app.test_client()
    for vag in ("nu", "historik", "historik.csv", "handelser", "installningar", "alla-varden"):
        assert c.get("/api/" + vag).status_code == 401
    assert c.put("/api/installningar", json={"avstangning": True}, headers=H).status_code == 401
    assert c.post("/api/skapa", json={"losenord": "ett-annat-ord"}, headers=H).status_code == 400
    assert k.post("/api/testa/sms", json={}).status_code == 400               # saknar rubriken
    assert k.post("/api/byt-losenord", json={"nuvarande": "hemligt-ord-1", "nytt": "hemligt-ord-2"}, headers=H).status_code == 200
    assert k.get("/api/nu").status_code == 200
    for _ in range(8): assert c.post("/api/login", json={"losenord": "fel"}, headers=H).status_code == 400
    assert c.post("/api/login", json={"losenord": "hemligt-ord-2"}, headers=H).status_code == 429
    for vag in ("/../app.py", "/%2e%2e/app.py", "/..%2fdata/vakt.db"): assert c.get(vag).status_code == 404


def test_hemligheter_syns_aldrig(k):
    fyll(k)
    t = k.get("/api/installningar").text + k.get("/api/nu").text + k.get("/api/handelser").text
    assert TOKEN not in t and "hemlis" not in t
    k.put("/api/installningar", headers=H, json={"telegram": {"token": "", "chatt": "43"}})
    assert A.lager.installningar()["telegram"] == {"token": TOKEN, "chatt": "43"}


@pytest.mark.parametrize("j", [
    {"nivaer": {**N, "avbrott": 100}}, {"nivaer": {**N, "dator": 4}}, {"nivaer": {**N, "stang": "20"}}, {"ip": "8.8.8.8"}, {"ip": "127.0.0.1"}, {"ip": "nas"},
    {"mottagare": [{"namn": "A", "nummer": "abc", "sms": True, "samtal": True}]}, {"mottagare": [{}]}, {"elks": {"avsandare": "Åäö"}},
    {"samtal": {"forsok": 99, "vantan": 2}}, {"sparas": {"minuter_dagar": 1, "timmar_ar": 5}}, {"telegram": {"token": "x/../y"}}, {"nivaer": 5}])
def test_ogiltiga_installningar(k, j):
    fore = A.lager.installningar()
    r = k.put("/api/installningar", json=j, headers=H)
    assert r.status_code == 400 and r.json["fel"] and A.lager.installningar() == fore


def test_larm_ut(k):
    fyll(k)
    A.larm.larma("avbrott", "Pecron går på batteri.")
    A.larm.tom_ko()
    assert vanta(lambda: any("/a1/calls/" in p for p, _ in Falsk.anrop))
    assert vanta(lambda: A.lager.rader("SELECT * FROM utskick WHERE kanal='samtal'"))
    tg = [d for p, d in Falsk.anrop if "sendMessage" in p]; sms = [d for p, d in Falsk.anrop if p == "/a1/sms"]; ring = [d for p, d in Falsk.anrop if p == "/a1/calls"]
    assert len(tg) == 1 and tg[0]["chat_id"] == "42"
    assert len(sms) == 1 and sms[0]["to"] == "+46701234567" and sms[0]["from"] == "Pecron"
    assert len(ring) == 1 and ring[0]["from"] == "+46766861234" and json.loads(ring[0]["voice_start"])["play"].endswith("/ljud/avbrott.mp3")


def test_larm_per_handelse_kan_andras(k):
    fyll(k)
    larm = k.get("/api/installningar").json["larm"]
    larm["avbrott"] = {"telegram": False, "sms": True, "samtal": False}
    k.put("/api/installningar", json={"larm": larm}, headers=H)
    A.larm.larma("avbrott", "x"); A.larm.tom_ko(); time.sleep(.1)
    assert [p for p, _ in Falsk.anrop] == ["/a1/sms"]


def test_ringer_tills_nagon_svarar(k):
    fyll(k)
    Falsk.svar["/a1/calls/"] = (200, [{"state": "failed"}] * 5 + [{"state": "success"}])
    A.larm.ring("avbrott", A.lager.installningar()["mottagare"], A.larm.omgang)
    assert [u["status"] for u in A.lager.rader("SELECT status FROM utskick ORDER BY id")] == ["inget svar"] * 5 + ["svarade"]
    A.lager.kor("DELETE FROM utskick"); Falsk.svar["/a1/calls/"] = (200, {"state": "busy"})
    omgang = A.larm.omgang; A.larm.larma("tillbaka", "x")                          # strömmen kom tillbaka: sluta ringa
    A.larm.ring("avbrott", A.lager.installningar()["mottagare"], omgang)
    assert not A.lager.rader("SELECT * FROM utskick WHERE kanal='samtal'")


def test_provar_igen_vid_natfel_men_inte_vid_fel_nyckel(k):
    fyll(k)
    Falsk.svar["sendMessage"] = (502, {}); A.larm.larma("lag", "x"); A.larm.tom_ko()
    u = A.lager.rader("SELECT * FROM utskick")[0]; assert u["status"] == "kö" and u["nasta"] > time.time()
    Falsk.svar.clear(); A.lager.kor("UPDATE utskick SET nasta=0"); A.larm.tom_ko()
    assert A.lager.rader("SELECT status FROM utskick")[0]["status"] == "skickat"
    Falsk.svar["sendMessage"] = (401, {}); A.larm.larma("lag", "x"); A.larm.tom_ko()
    u = A.lager.rader("SELECT * FROM utskick ORDER BY id DESC")[0]; assert u["status"] == "misslyckades" and TOKEN not in u["detalj"]


def test_avbrott_och_signal(k, monkeypatch):
    fyll(k); i = A.lager.installningar(); i["pecron"].update(ip="192.168.1.5", auth_key="x"); i["avstangning"] = True; A.lager.spara_installningar(i)
    klocka = [1_800_000_000.0]; monkeypatch.setattr(A.time, "time", lambda: klocka[0])
    serie = NORMAL + ner(100, 15) + upp(15, 40); o = A.Overvakning(lambda p: serie.pop(0))
    serie = [x for x in serie for _ in range(3)]
    while serie: o.ett_varv(); klocka[0] += 20
    assert os.path.exists(os.path.join(SIG, "stang-av"))
    sparade = A.lager.rader("SELECT ts FROM matning ORDER BY ts"); assert {b["ts"] - a["ts"] for a, b in zip(sparade, sparade[1:])} == {20}
    a = A.lager.rader("SELECT * FROM avbrott"); assert len(a) == 1 and a[0]["pct_start"] == 100 and a[0]["pct_min"] == 15 and a[0]["slut"] and a[0]["wh"] > 1000
    A.Overvakning(lambda p: None); assert not os.path.exists(os.path.join(SIG, "stang-av"))   # rensas vid start
    n = klocka[0]; h = A.lager.historik(int(n - 86400), int(n)); assert h and min(x["pct"] for x in h) < 20
    tatt = A.lager.historik(int(n - 3 * 3600), int(n), 1100, 20); assert [b["ts"] - a["ts"] for a, b in zip(tatt, tatt[1:])] == [20] * (len(tatt) - 1)
    A.lager.rensa(A.lager.installningar(), n); assert len(A.lager.rader("SELECT ts FROM matning")) == len(sparade)      # det senaste dygnet rörs inte
    A.lager.rensa(A.lager.installningar(), n + 2 * 86400); glesa = A.lager.rader("SELECT ts FROM matning ORDER BY ts")
    assert len({x["ts"] // 60 for x in glesa}) == len(glesa) == len({x["ts"] // 60 for x in sparade})                    # sedan ett värde i minuten
    A.lager.rensa(A.lager.installningar(), n + 91 * 86400)
    assert not A.lager.rader("SELECT * FROM matning") and A.lager.historik(int(n - 86400 * 30), int(n + 91 * 86400))   # timvärden kvar


def test_datorn_har_egen_niva():
    lagt, larm = [], []
    v = Vakt(lambda t, x: larm.append(t), lambda nu: larm.append("signal"), 0)
    for i, a in enumerate(NORMAL + ner(100, 15) + upp(15, 40)):
        v.steg(i * 60, a, N, False, True)
        if v.dator_lagt: lagt.append(a)
    assert max(x["pct"] for x in lagt) == 30 and not any(x["inn"] for x in lagt)
    assert larm == ["avbrott", "lag", "dator", "stang", "tillbaka"]
    for s in range(1, 8): v.steg(10_000 + s * 60, m(30 - s), N, False, True)
    assert v.dator_lagt
    v.steg(10_600, None, N, False, True); assert not v.dator_lagt                  # utan avläsning ges ingen signal


def test_datorn_fragar(k, monkeypatch):
    fyll(k); i = A.lager.installningar(); i["pecron"].update(ip="192.168.1.5", auth_key="x"); A.lager.spara_installningar(i)
    klocka = [1_800_000_000.0]; monkeypatch.setattr(A.time, "time", lambda: klocka[0])
    serie = NORMAL + ner(100, 25); monkeypatch.setattr(A, "vakten", A.Overvakning(lambda p: serie.pop(0)))
    c = A.app.test_client(); fraga = lambda x="": c.get("/api/dator?namn=KONTOR-1" + x)
    assert k.post("/api/testa-dator", json={}, headers=H).status_code == 400       # ingen dator har frågat än
    assert c.get("/api/dator").status_code == 400 and c.get("/api/dator?namn=<b>").status_code == 400
    assert fraga().json == {"stang": False, "avbrott": 0, "pct": None, "prov": 0}
    while serie: A.vakten.ett_varv(); klocka[0] += 60
    assert not fraga().json["stang"]                                               # avslagen från början
    assert k.put("/api/installningar", json={"datoravstangning": True}, headers=H).status_code == 200
    s = fraga().json; assert s["stang"] and s["avbrott"] and s["pct"] == 25
    klocka[0] += 400; assert not fraga().json["stang"]                             # för gammal avläsning
    assert c.post("/api/testa-dator", json={}, headers=H).status_code == 401
    assert k.post("/api/testa-dator", json={}, headers=H).status_code == 200
    p = fraga().json["prov"]; assert p and k.get("/api/nu").json["datorer"][0]["prov"] == 0
    fraga(f"&prov={p}"); assert k.get("/api/nu").json["datorer"][0]["prov"] == p
    klocka[0] += 700; assert fraga().json["prov"] == 0
    for n in range(30): c.get(f"/api/dator?namn=x{n}")
    assert len(A.vakten.datorer) == 20


def test_nyinstallation_andrar_inte_forvalen(k):
    for _ in range(2): assert k.get("/api/installningar").status_code == 200 and k.get("/api/nu").status_code == 200


@pytest.mark.parametrize("a,l,d,s", list(itertools.permutations((80, 60, 40, 20))) + [(95, 50, 70, 60)])
def test_nivaerna_ar_oberoende(k, a, l, d, s):
    n = {"avbrott": a, "lag": l, "dator": d, "stang": s, "kapacitet": 2048, "avbrottstid": 60}
    assert k.put("/api/installningar", json={"nivaer": n}, headers=H).status_code == 200 and A.lager.installningar()["nivaer"] == n
    larm, omg = [], set()
    v = Vakt(lambda t, x: larm.append((t, p["pct"])), lambda nu: None, 0)
    for i, p in enumerate((NORMAL + ner(100, 10) + upp(10, 100)) * 2):
        v.steg(i * 60, p, n, True, True)
        if v.dator_lagt: omg.add(v.datoromgang)
    vantat = {"avbrott": a, "lag": l, "dator": d, "stang": s}
    for typ, niva in vantat.items():
        vid = [x for t, x in larm if t == typ]
        assert len(vid) == 2 and all(niva - 1 <= x <= niva for x in vid), (typ, vid)       # ett larm per avbrott, vid sin egen nivå
    assert len(omg) == 2 and 0 not in omg and sum(t == "tillbaka" for t, _ in larm) == 2


def test_tillfalligt_nollvarde_larmar_inte(k, monkeypatch):
    fyll(k)
    larmat, serie = [], []
    klocka = itertools.count(time.time(), A.INTERVALL)
    o = A.Overvakning(lambda p: serie.pop(0))
    monkeypatch.setattr(A.time, "time", lambda: nu[0])
    monkeypatch.setattr(o, "larma", lambda t, x, val=None: larmat.append(t)); o.v.larma = o.larma
    i = A.lager.installningar(); i["pecron"].update(ip="192.168.1.50", auth_key="x"); A.lager.spara_installningar(i)
    nu = [0]

    def varv(*pct):
        serie.extend(m(p) for p in pct)
        for _ in pct:
            nu[0] = next(klocka); o.ett_varv()

    varv(100, 100, *[0] * 6, 99, 0, *[99] * 80)
    assert larmat == [] and o.senaste["pct"] == 99
    assert A.lager.rader("SELECT min(pct) p FROM matning")[0]["p"] == 99
    varv(*[40] * 6)
    assert larmat == []
    varv(40)                                                        # ett verkligt fall godtas efter en minut
    assert larmat == ["avbrott", "lag", "steg"]


def test_tid_kvar_till_varje_niva(k):
    A.vakten.senaste = m(99, ut=346)
    i = A.lager.installningar(); i["nivaer"].update(dator=70, stang=35); A.lager.spara_installningar(i)
    t = k.get("/api/nu").json["timmar_kvar"]
    assert {n: round(h, 2) for n, h in t.items()} == {"dator": 1.46, "stang": 3.22, "tomt": 4.98}
    A.vakten.senaste = m(60)
    t = k.get("/api/nu").json["timmar_kvar"]
    assert t["dator"] == 0 and t["stang"] > 0
    A.vakten.senaste = None
    assert set(k.get("/api/nu").json["timmar_kvar"].values()) == {None}


def test_grafen_visar_varje_avlasning_i_sex_timmar(k):
    nu = int(time.time()) // 10 * 10
    for t in range(nu - 6 * 3600 + 10, nu, A.INTERVALL): A.lager.kor("INSERT OR REPLACE INTO matning VALUES(?,99,53,25,0,350)", t)
    ts = k.get("/api/historik?dagar=0.25").json["ts"]
    assert len(ts) > 2100 and {b - a for a, b in zip(ts, ts[1:])} == {10}
    rader = k.get("/api/historik.csv?dagar=0.25").text.splitlines()
    assert len(rader) == len(ts) + 1
    en = k.get("/api/historik?dagar=0.041667").json                 # 1 h
    assert en["till"] - en["fran"] in (3600, 3601) and len(en["ts"]) >= 355


ALLA = {str(n): {"telegram": True, "sms": n == 50} for n in range(10, 100, 10)}


def stega(serie, steglarm=ALLA, minne=None, nivaer=N, skarp=False, dator=False):
    ut = []
    v = Vakt(lambda t, x, val=None: t == "steg" and ut.append((x, val)), lambda nu: None, 0, minne)
    for i, a in enumerate(serie):
        v.steg(i * 60, a, nivaer, skarp, dator, steglarm)
    return ut, v


def procent(ut): return [int(x.split()[1]) for x, _ in ut]


def test_avisering_var_tionde_procent():
    ut, v = stega(NORMAL + ner(100, 5))
    assert procent(ut) == list(range(90, 0, -10)) and [val["sms"] for _, val in ut] == [n == 50 for n in range(90, 0, -10)]
    v = stega(NORMAL + ner(100, 48))[1]
    assert procent(stega(ner(48, 35), minne=v.minne())[0]) == [40]                          # omstart upprepar inget
    assert procent(stega(NORMAL + ner(100, 55) + upp(55, 75) + ner(75, 45))[0]) == [90, 80, 70, 60, 70, 60, 50]      # ny urladdning
    assert procent(stega(NORMAL + ner(100, 80) + [m(81), m(80)] * 10 + ner(80, 70))[0]) == [90, 80, 70]              # nivån hoppar
    assert procent(stega(ner(100, 85) + [None] * 30 + ner(55, 45))[0]) == [90, 54, 50]     # ett larm efter ett glapp, inte fyra
    assert procent(stega(NORMAL + ner(100, 5), {**ALLA, "70": {"telegram": False, "sms": False}})[0]) == [90, 80, 60, 50, 40, 30, 20, 10]
    assert stega(NORMAL * 10 + upp(5, 100))[0] == [] and stega(NORMAL + ner(100, 5), {})[0] == []


def test_avisering_visar_tid_till_dator_och_nas():
    n = {**N, "dator": 70, "stang": 35}
    ut = [x for x, _ in stega(NORMAL + ner(100, 5), nivaer=n, dator=True)[0]]
    assert ut[1] == "Batteri 80 %. Datorn stängs av om ca 29 min (70 %). NAS:en når 35 % om ca 2 h 12 min, stängs inte av."
    assert ut[2].startswith("Batteri 70 %. Datorn har nått sin nivå (70 %). NAS:en når 35 % om ca 1 h 42 min")
    for skarp, dator in itertools.product((True, False), repeat=2):
        assert all(len("12:34 " + x) <= 160 for x, _ in stega(NORMAL + ner(100, 5), nivaer=n, skarp=skarp, dator=dator)[0])     # ett SMS
    utan = stega([{**x, "ut": None} for x in NORMAL + ner(100, 85)], nivaer=n, skarp=True)[0]
    assert utan[0][0] == "Batteri 90 %. Datorn stängs inte av. NAS:en stängs av vid 35 %."


def test_avisering_skickas_pa_valda_vagar(k, monkeypatch):
    fyll(k); i = A.lager.installningar(); i["pecron"].update(ip="192.168.1.5", auth_key="x"); i["nivaer"]["avbrott"] = 95; A.lager.spara_installningar(i)
    steg = k.get("/api/installningar").json["steg"]
    assert len(steg) == 9 and all(v == {"telegram": True, "sms": False} for v in steg.values())
    steg["80"], steg["60"], steg["50"] = {"telegram": True, "sms": True}, {"telegram": False, "sms": False}, {"telegram": True, "sms": True}
    assert k.put("/api/installningar", json={"steg": steg}, headers=H).status_code == 200
    assert k.get("/api/installningar").json["steg"] == steg
    for fel in ({}, 5, {**steg, "80": True}): assert k.put("/api/installningar", json={"steg": fel}, headers=H).status_code == 400
    klocka = [1_800_000_000.0]; monkeypatch.setattr(A.time, "time", lambda: klocka[0])
    serie = NORMAL + ner(100, 45); o = A.Overvakning(lambda p: serie.pop(0))
    while serie: o.ett_varv(); klocka[0] += 60
    # Vid 50 % går lågt batteri redan ut i Telegram, så där blir det bara SMS.
    skickat = [(u["typ"], u["kanal"]) for u in A.lager.rader("SELECT typ,kanal FROM utskick WHERE typ IN ('steg','lag') ORDER BY id")]
    assert skickat == [("steg", "telegram")] * 2 + [("steg", "sms"), ("steg", "telegram"), ("lag", "telegram"), ("steg", "sms")]


def b(batteri, pct=100, inn=0): return {**m(pct, inn), "batteri": batteri}


def pecron(ups=True, ampere=0.0, ac=True):
    kv = {"ups_status_hm": ups, "ac_switch_hm": ac, "host_packet_data_jdb": {"host_packet_current": ampere}}
    return {x: y for x, y in kv.items() if y is not None}


@pytest.mark.parametrize("kv,volt,inn,ut,vantat", [
    (pecron(True, 0), 56.0, 0, 377, False),                       # avlästa värden från E2400LFP den 30 december 2026
    (pecron(True, -0.1), 53.2, 0, 330, False),
    (pecron(True, 15.4), 54.8, 954, 369, False),
    (pecron(True, 9), 53.4, 523, 374, False),
    (pecron(False, -8.7), 54.8, 0, 388, True),
    (pecron(False, -8.9), 53.0, 0, 389, True),
    (pecron(False, -0.6), 53.0, 0, 25, True),                     # avbrott med liten last
    (pecron(True, -8.9), 53.0, 0, 389, True),                     # batteriet står för lasten, vad ups än säger
    (pecron(False, -0.1), 53.2, 0, 330, None),                    # säger emot varandra
    (pecron(False, -0.1, ac=False), 53.2, 0, 0, None),            # utan AC-uttag betyder ups ingenting
    (pecron(None, -8.9), 53.0, 0, 389, True), (pecron(None, -0.1), 53.2, 0, 330, False),
    ({"ups_status_hm": False}, 53.0, 0, 389, True), ({"ups_status_hm": True}, 53.0, 0, 389, False),
    ({"ups_status_hm": False, "host_packet_data_jdb": {"host_packet_current": None}}, 53.0, None, None, True),
    ({}, 53.0, 0, 389, None), ({"ups_status_hm": "?", "host_packet_data_jdb": 5}, None, None, None, None)])
def test_pa_batteri(kv, volt, inn, ut, vantat):
    assert pa_batteri(kv, volt, inn, ut) is vantat


@pytest.mark.parametrize("tid,larmtid", [(60, 80), (0, 20), (20, 40)])
def test_larm_nar_pecron_gar_pa_batteri(tid, larmtid):
    larmat, n = [], {**N, "avbrottstid": tid}
    o = Vakt(lambda t, x: larmat.append((t, i * 10)), lambda t: larmat.append(("av", t)), 0)
    for i, a in enumerate([b(False)] * 2 + [b(True)] * 30 + [b(False)] * 30):
        o.steg(i * 10, a, n, True, True)
    assert larmat == [("avbrott", larmtid), ("tillbaka", 350)]              # åter efter 30 sekunder på nätström, utan laddning


def test_natstrom_ger_inte_falsklarm():
    sakta = [b(False, p) for p in range(100, 94, -1) for _ in range(200)] + [b(False, 96, 950)] * 20
    assert kor(sakta, takt=10)[0] == []                                                  # vilar från 100 till 95 % och laddar om
    assert kor(([b(False)] + [b(True)] * 5) * 20, takt=10)[0] == []                       # korta avbrott
    assert kor([b(True)] * 4 + [None] * 10 + [b(True)] * 4, takt=10)[0] == []             # glapp räknas om
    ut, _, o = kor([b(False)] + [b(True)] * 9, takt=10)
    assert ut == ["avbrott"] and o.sjunkit_sedan == (10, 100)
    assert kor([b(True)] * 9 + [b(False)] * 3, takt=10, minne=o.minne())[0] == []         # omstart under avbrottet
    assert kor([b(False)] * 4, takt=10, minne={"avbrott": True, "voltavbrott": True})[0] == ["tillbaka"]     # fastnat i 1.4
    assert kor([b(True, 98), b(True, 99)] * 9, takt=10, minne=o.minne())[0] == []         # en nivå som hoppar häver inget
    assert kor([b(True)] * 5 + [b(None)] * 3 + [b(True)] * 2, takt=10)[0] == ["avbrott"]  # ett okänt värde nollställer inte
    assert kor([b(True)] * 9, takt=10)[0] == ["avbrott"]                                  # startad mitt i ett avbrott


def test_reserven_galler_bara_utan_signal():
    def serie(x): return [b(x, p["pct"]) for p in NORMAL + ner(100, 80)]
    assert kor(serie(None))[0] == ["avbrott"] and kor(serie(False))[0] == []


def test_avbrottstid_sparas_och_gamla_installningar_flyttas(k):
    for j, kod in ((90, 200), (901, 400), ("60", 400)):
        assert k.put("/api/installningar", json={"nivaer": {**N, "avbrottstid": j}}, headers=H).status_code == kod
        assert A.lager.installningar()["nivaer"]["avbrottstid"] == 90
    gammal = {"avbrott": 95, "lag": 50, "dator": 85, "stang": 35, "kapacitet": 2048, "volt": 55, "volttid": 45}
    assert k.put("/api/installningar", json={"nivaer": gammal}, headers=H).status_code == 200      # sidan öppen sedan före uppdateringen
    for sparat, vantat in ((gammal, (90, 45)), ({**gammal, "avbrott": 80, "volttid": 0}, (80, 60)), ({"avbrott": 95, "lag": 50}, (90, 60))):
        A.lager.satt_varde("installningar", {"nivaer": sparat})
        n = A.lager.installningar()["nivaer"]
        assert (n["avbrott"], n["avbrottstid"]) == vantat and "volt" not in n and "volttid" not in n
        assert k.put("/api/installningar", json={"nivaer": {**n, "avbrott": 95}}, headers=H).status_code == 200
        assert A.lager.installningar()["nivaer"]["avbrott"] == 95                                   # ett eget val rörs inte


def test_ringer_nar_natet_ar_tillbaka(k, monkeypatch):
    fyll(k); mott = A.lager.installningar()["mottagare"]; riktig = L.ELKS; sovit = []
    s = HTTPServer(("127.0.0.1", 0), Falsk); dod = f"http://127.0.0.1:{s.server_port}"; s.server_close()     # ingen lyssnar här
    rader = lambda: [(u["status"], u["forsok"]) for u in A.lager.rader("SELECT * FROM utskick WHERE kanal='samtal' ORDER BY id")]

    def sov(t):
        sovit.append(t)
        if len(sovit) == 20:
            assert rader() == [("väntar på nätet", 1)]
            monkeypatch.setattr(L, "ELKS", riktig)
    monkeypatch.setattr(A.larm, "sov", sov); monkeypatch.setattr(L, "ELKS", dod)
    A.larm.ring("avbrott", mott, A.larm.omgang)
    assert rader() == [("svarade", 1)] and all(25 < t <= 30 for t in sovit[:20])
    assert len([p for p, _ in Falsk.anrop if p == "/a1/calls"]) == 1

    A.lager.kor("DELETE FROM utskick"); sovit.clear(); monkeypatch.setattr(L, "ELKS", dod)          # nätet kommer aldrig tillbaka
    monkeypatch.setattr(A.larm, "sov", sovit.append)
    A.larm.ring("avbrott", mott, A.larm.omgang)
    assert rader() == [("misslyckades", f) for f in (1, 1, 2, 2, 3, 3)] and len(sovit) == 60 + 2

    A.lager.kor("DELETE FROM utskick")                                                             # strömmen kommer tillbaka först
    monkeypatch.setattr(A.larm, "sov", lambda t: setattr(A.larm, "omgang", A.larm.omgang + 1))
    A.larm.ring("avbrott", mott, A.larm.omgang)
    assert rader() == [("avbrutet", 1)]


def test_timeout_efter_skickat_samtal_ringer_inte_direkt_igen(k, monkeypatch):
    fyll(k); sovit = []; monkeypatch.setattr(A.larm, "sov", sovit.append)
    def http(url, data=None, huvuden=None): raise TimeoutError
    monkeypatch.setattr(L, "_http", http)
    A.larm.ring("avbrott", A.lager.installningar()["mottagare"][:1], A.larm.omgang)
    assert sovit == [120, 120]                                     # vanliga försök, med den inställda väntan


def test_sms_och_telegram_provas_tatt_nar_natet_ligger_nere(k, monkeypatch):
    fyll(k); klocka = [1_800_000_000]; monkeypatch.setattr(L.time, "time", lambda: klocka[0])
    s = HTTPServer(("127.0.0.1", 0), Falsk); dod = f"http://127.0.0.1:{s.server_port}"; s.server_close()
    riktig = L.ELKS; monkeypatch.setattr(L, "ELKS", dod); monkeypatch.setattr(L, "TELEGRAM", dod)
    A.larm.larma("lag", "x", {"telegram": True, "sms": True})
    vantan = lambda: {u["nasta"] - klocka[0] for u in A.lager.rader("SELECT nasta FROM utskick WHERE status='kö'")}
    for _ in range(60):
        A.larm.tom_ko(); assert vantan() == {30}
        klocka[0] += 30
    A.larm.tom_ko(); assert vantan() == {300}                      # efter en halvtimme glesare
    klocka[0] += 300; monkeypatch.setattr(L, "ELKS", riktig); monkeypatch.setattr(L, "TELEGRAM", riktig)
    A.larm.tom_ko()
    assert {u["status"] for u in A.lager.rader("SELECT status FROM utskick")} == {"skickat"} and len(Falsk.anrop) == 2

    A.lager.kor("DELETE FROM utskick")
    def http(url, data=None, huvuden=None): raise TimeoutError       # skickat men inget svar: längre väntan för varje gång
    monkeypatch.setattr(L, "_http", http); A.larm.larma("lag", "x", {"telegram": True, "sms": True})
    for vantat in (30, 60, 120, 240, 300):
        A.larm.tom_ko(); assert vantan() == {vantat}
        klocka[0] += vantat
