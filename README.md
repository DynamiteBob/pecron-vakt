# Pecron-vakt

Övervakar en Pecron-kraftstation som används som UPS åt en Synology NAS. Batteriet läses av lokalt över wifi var 20:e sekund. Alla avläsningar sparas i ett dygn, därefter ett värde i minuten. Vakten larmar via Telegram, SMS och telefonsamtal vid strömavbrott och kan stänga av NAS:en ordnat innan batteriet är tomt.

Vakten kan inte styra Pecron. Den läser bara.

Webbgränssnittet visar batterinivå, spänning, temperatur och effekt, med grafer från tre timmar till ett år, tidigare strömavbrott och skickade larm. Alla inställningar görs där.

## Så bedöms ett strömavbrott

Pecron visar 0 W in när batteriet är fullt, även på nätström. Därför räknas det som strömavbrott först när nivån är 95 % eller lägre, sjunker och inte laddas. Med 350 W last tar det ungefär en kvart. Kortare avbrott än så märks inte.

| Händelse | Larmar från början via |
|---|---|
| Strömavbrott (95 %) | Telegram, SMS, samtal |
| Lågt batteri (50 %) | Telegram |
| Avstängning av NAS (20 % i två minuter) | Telegram, SMS |
| Strömmen är tillbaka | Telegram |
| Ingen avläsning på 15 minuter, och när kontakten är tillbaka | Telegram |

Nivåer och larmvägar ändras i gränssnittet.

## Installation

Ge Pecron en fast adress i routern. Kör sedan via SSH på NAS:en:

```
cd /volume1/docker && git clone https://github.com/DynamiteBob/pecron-vakt.git
cd pecron-vakt && sudo docker compose up -d --build
```

Öppna `http://<NAS:ens adress>:8095` och välj ett lösenord direkt. Tills det är gjort kan vem som helst på nätverket välja det. Gå sedan till Inställningar:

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
4. Inställningar → Avstängning av NAS: tryck på Prova utan att stänga av. Fungerar det kan du slå på avstängningen.

NAS:en startas för hand när strömmen är tillbaka.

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
- Vid samtal hämtar 46elks inspelningarna i `ljud/` via jsDelivr. Ingenting på NAS:en behöver nås från internet.
- En röstbrevlåda räknas som att någon svarat. Använd därför SMS tillsammans med samtal.
- Tidsberäkningen räknar med 15 % förlust. Kapaciteten är förvald för E2400LFP (2 048 Wh). Andra modeller är inte provade.

## Utveckling

```
pip install flask waitress pytest && python -m pytest tester
```

## Tack till

- [pecron-monitor](https://github.com/attractify-logan/pecron-monitor) (MIT) för avläsningen, låst till version 0.8.9 i `Dockerfile`
- [uPlot](https://github.com/leeoniya/uPlot) (MIT) för graferna
- Azure-rösten Sofie för inspelningarna
