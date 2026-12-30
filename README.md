# Pecron-vakt

Övervakar en Pecron-kraftstation som används som UPS åt en Synology NAS. Batteriet läses av lokalt över wifi var 10:e sekund. Alla avläsningar sparas i ett dygn, därefter ett värde i minuten. Vakten larmar via Telegram, SMS och telefonsamtal vid strömavbrott och kan stänga av NAS:en och datorer med Windows ordnat innan batteriet är tomt.

Vakten kan inte styra Pecron. Den läser bara.

Webbgränssnittet visar batterinivå, spänning, temperatur och effekt, med grafer från en timme till ett år, tidigare strömavbrott och skickade larm. Alla inställningar görs där.

## Så bedöms ett strömavbrott

Pecron visar 0 W in när batteriet är fullt, även på nätström. Spänningen räcker inte heller: Pecron kan sluta hålla batteriet fulladdat, och då sjunker spänningen till drygt 53 V och nivån sakta till 95 % innan den laddar igen.

Vakten använder därför två andra värden från Pecron:

- `ups_status_hm` är sant när det finns inkommande spänning och AC-uttagen är på.
- `host_packet_current` är strömmen till och från batteriet. På E2400LFP var den omkring -9 A vid 380 W ut under ett avbrott, och högst -0,1 A i vila på nätström.

Står batteriet för lasten i 60 sekunder räknas det som strömavbrott. Tiden går att ändra. Avbrottet är över när Pecron laddar, eller har gått på nätström i 30 sekunder.

Saknas värdena, säger de emot varandra eller är AC-uttagen avstängda går det inte att avgöra. Då används en reserv: nivån är 90 % eller lägre, sjunker och inte laddas.

Avstängning av datorer och NAS styrs bara av batterinivån.

| Händelse | Larmar från början via |
|---|---|
| Strömavbrott (på batteri i 60 sekunder) | Telegram, SMS, samtal |
| Lågt batteri (50 %) | Telegram |
| Var tionde procent, 90 till 10 % | Telegram |
| Avstängning av dator (30 % i två minuter) | Telegram |
| Avstängning av NAS (20 % i två minuter) | Telegram, SMS |
| Strömmen är tillbaka | Telegram |
| Ingen avläsning på 15 minuter, och när kontakten är tillbaka | Telegram |

Nivåer och larmvägar ändras i gränssnittet. Nivåerna är oberoende av varandra.

Aviseringen var tionde procent har egna kryss för Telegram och SMS på varje nivå. Den skickas en gång per urladdning och anger beräknad tid tills datorn och NAS:en når sina nivåer. Den börjar om när Pecron laddar igen. Den kan också komma utan strömavbrott, om batteriet sjunker så långt till vardags.

## Installation

Ge Pecron en fast adress i routern. Kör sedan via SSH på NAS:en:

```
cd /volume1/docker && git clone https://github.com/DynamiteBob/pecron-vakt.git
cd pecron-vakt && sudo docker compose up -d --build
```

Öppna `http://<NAS:ens adress>:8095` och välj ett lösenord direkt. Tills det är gjort kan vem som helst på nätverket välja det. Gå sedan till Inställningar. Punkt 1 till 3 finns under Anslutningar, mottagarna under Larm:

1. Pecron: fyll i adressen och logga in med kontot från Pecron-appen. Det behövs en gång, för att hämta den lokala nyckeln. Lösenordet sparas inte.
2. Telegram: skapa en bot hos @BotFather, öppna den och tryck på Starta. Klistra in nyckeln, spara och tryck på Hitta chatten.
3. 46elks: API-uppgifterna och ett nummer som får ringa ut.
4. Mottagare: vilka som ska få SMS och samtal.
5. Prova varje larmväg med knapparna. SMS och samtal kostar även vid prov.

Öppna inte port 8095 mot internet. Trafiken är okrypterad, så använd hemnätet eller VPN.

## Slå på avstängningen

Låt vakten gå några dagar och titta på hur lågt batteriet sjunker innan Pecron laddar igen. Nivån för strömavbrott ska ligga under det, annars blir det falska larm.

Containern stänger inte av något själv. Den skriver en signalfil som DSM läser:

1. Kontrollpanelen → Schemaläggaren → Skapa → Schemalagd uppgift → Användardefinierat skript.
2. Användare `root`, dagligen, upprepa varje minut.
3. Skript: `sh /volume1/docker/pecron-vakt/stang-av-vid-signal.sh`
4. Inställningar → Avstängning → Avstängning av NAS: tryck på Prova utan att stänga av. Fungerar det kan du slå på avstängningen.

NAS:en startas för hand när strömmen är tillbaka.

## Stänga av datorn

En dator med Windows 10 eller 11 på samma kraftstation kan stängas av vid en egen nivå. Lägg den helst över NAS:ens, eftersom vakten tystnar när NAS:en stängs av och datorn då inte får någon signal.

1. Inställningar → Avstängning → Avstängning av dator: kopiera kommandot och kör det i PowerShell på datorn, som vanlig användare.
2. Tryck på Prova utan att stänga av. En ruta ska visas på datorn.
3. Kryssa i Stäng av datorn och spara. Nivån ändras under Inställningar → Larm.

Datorn frågar vakten två gånger i minuten, så ingen port öppnas på den. Vid signal visas en nedräkning på två minuter. Trycker du på Avbryt frågar den inte igen under samma strömavbrott. Annars går datorn i viloläge, så att det som är öppet finns kvar. Saknas viloläge stängs den av, och då försvinner det som inte är sparat. Slå på viloläge med `powercfg /hibernate on` som administratör.

Skriptet körs bara när någon är inloggad, även om skärmen är låst. Det går att installera på flera datorer, och alla följer samma nivå. Ta bort det med:

```
powershell -ExecutionPolicy Bypass -File "$env:LOCALAPPDATA\PecronVakt\pecron-dator.ps1" -Avinstallera
```

## Uppdatering

```
cd /volume1/docker/pecron-vakt && git pull && sudo docker compose up -d --build
```

Mappen `data/` ligger utanför git och påverkas inte.

## Glömt lösenord

```
sudo docker exec pecron-vakt python -c "from lagring import Lager; Lager('/data/vakt.db').kor(\"DELETE FROM varde WHERE namn='losenord'\")"
```

Öppna sidan och välj ett nytt direkt. Inställningar och statistik är kvar.

## Bra att veta

- Nycklarna till Telegram, 46elks och Pecron ligger i klartext i `data/vakt.db`, som bara root kan läsa. De visas aldrig i gränssnittet efter att de har sparats.
- Larm vid strömavbrott kräver att router och internet också har reservström.
- Når vakten inte 46elks, till exempel medan routern byter till en reservuppkoppling, försöker den ringa igen var 30:e sekund i ungefär 30 minuter. Det räknas inte som uppringningsförsök. SMS och Telegram provas igen lika tätt den första halvtimmen, sedan glesare i upp till två timmar.
- Vid samtal hämtar 46elks inspelningarna i `ljud/` via jsDelivr. Ingenting på NAS:en behöver nås från internet.
- En röstbrevlåda räknas som att någon svarat. Använd därför SMS tillsammans med samtal.
- Tidsberäkningen räknar med 15 % förlust. Kapaciteten är förvald för E2400LFP (2 048 Wh). Andra modeller är inte provade.

## Utveckling

```
pip install flask waitress pytest && python -m pytest tester
pwsh tester/test_dator.ps1
```

## Tack till

- [pecron-monitor](https://github.com/attractify-logan/pecron-monitor) (MIT) för avläsningen, låst till version 0.8.9 i `Dockerfile`
- [uPlot](https://github.com/leeoniya/uPlot) (MIT) för graferna
- Azure-rösten Sofie för inspelningarna
