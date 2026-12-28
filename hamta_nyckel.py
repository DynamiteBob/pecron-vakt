"""Hämtar Pecrons lokala nyckel en gång. Lösenordet sparas inte."""
import getpass, json, os, urllib.parse, urllib.request
from cloud_api import get_product_tsl, get_user_devices, login
from constants import REGIONS

def hamta(token, region, pk, dk):
    # Bara läsning. Vi skapar aldrig en ny nyckel, det kan störa appen.
    req = urllib.request.Request(
        region["base_url"] + "/v2/binding/enduserapi/getAuthKey",
        data=urllib.parse.urlencode({"pk": pk, "dk": dk}).encode(),
        headers={"Content-Type": "application/x-www-form-urlencoded", "Authorization": token})
    with urllib.request.urlopen(req, timeout=15) as r:
        svar = json.loads(r.read())
    if svar.get("code") != 200:
        raise SystemExit(f"Pecron lämnade inte ut nyckeln: {svar.get('msg')}")
    return svar["data"]["authKey"]

epost = input("E-post i Pecron-appen: ").strip()
losen = getpass.getpass("Lösenord (syns inte när du skriver): ")
kod = input("Region, eu eller na [eu]: ").strip().lower() or "eu"
if kod not in REGIONS:
    raise SystemExit("Okänd region")
region = REGIONS[kod]
token = login(epost, losen, region)["token"]
enheter = get_user_devices(token, region)
if not enheter:
    raise SystemExit("Inga enheter hittades. Prova den andra regionen.")
for i, e in enumerate(enheter, 1):
    print(f"{i}. {e['name']} ({e['device_key']})")
e = enheter[int(input("Vilken? [1]: ").strip() or 1) - 1]
e["auth_key"] = hamta(token, region, e["product_key"], e["device_key"])
e["tsl"] = get_product_tsl(token, region, e["product_key"])
fd = os.open("/data/nyckel.json", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(fd, "w") as f:
    json.dump(e, f)
print("Klart. Nyckeln är sparad i data/nyckel.json.")
