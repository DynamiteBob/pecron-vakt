# Pecron-vakt

Övervakar en Pecron-kraftstation som används som UPS åt en Synology NAS. Batteriet läses av lokalt över wifi varje minut. Vakten larmar i Telegram vid strömavbrott och kan stänga av NAS:en ordnat innan batteriet är tomt.

Vakten kan inte styra Pecron. Den läser bara.

| Händelse | Vad som händer |
|---|---|
| 95 %, sjunker och laddar inte | Larm om strömavbrott med beräknad tid kvar |
| 50 % | Larm om att spara ström |
| 20 % | NAS:en stängs av, om det är påslaget |
| Laddar igen | Besked om att strömmen är tillbaka |
| Ingen avläsning på 15 minuter | Larm om att övervakningen inte fungerar |

Nivåerna ändras i `.env`. Pecron visar 0 W in när batteriet är fullt, även på nätström. Därför räknas det som strömavbrott först när nivån sjunker utan att den laddar.

Tidsberäkningen utgår från E2400LFP (2 048 Wh). Upplägget är inte provat med andra modeller.

## Installation

1. Skapa en bot i Telegram: skriv `/newbot` till @BotFather. Öppna sedan boten och tryck på Starta.
2. Ge Pecron en fast adress i routern.
3. Klona på NAS:en via SSH:
   ```
   cd /volume1/docker && git clone https://github.com/DynamiteBob/pecron-vakt.git
   cd pecron-vakt && cp .env.example .env && chmod 600 .env && vi .env
   ```
   Fyll i `TELEGRAM_TOKEN` och `PECRON_IP`.
4. Bygg:
   ```
   sudo docker compose build
   ```
5. Hämta Pecrons lokala nyckel. Du loggar in med kontot från Pecron-appen. Lösenordet sparas inte.
   ```
   sudo docker compose run --rm pecron-vakt python hamta_nyckel.py
   ```
   Hittas ingen enhet provar du regionen `na`.
6. Hämta chattens nummer och skriv in det som `TELEGRAM_CHAT` i `.env`:
   ```
   sudo docker compose run --rm pecron-vakt python vakt.py --hitta-chatt
   ```
7. Kontrollera och starta:
   ```
   sudo docker compose run --rm pecron-vakt python vakt.py --visa
   sudo docker compose run --rm pecron-vakt python vakt.py --testlarm
   sudo docker compose up -d
   ```

## Slå på avstängningen

Vakten startar i provläge och säger då bara till när den skulle ha stängt av. Låt den gå några dagar och titta i loggen hur lågt batteriet sjunker innan Pecron laddar igen. `AVBROTT_PROCENT` ska ligga under den nivån, annars blir det falska larm.

Containern stänger inte av något själv. Den skriver en signalfil som DSM läser:

1. Kontrollpanelen → Schemaläggaren → Skapa → Schemalagd uppgift → Användardefinierat skript.
2. Användare `root`, dagligen, upprepa så ofta som går (högst var femte minut).
3. Skript: `sh /volume1/docker/pecron-vakt/stang-av-vid-signal.sh`
4. Sätt `AVSTANGNING=ja` i `.env` och kör `sudo docker compose up -d`.

NAS:en startas för hand när strömmen är tillbaka.

## Uppdatering

```
cd /volume1/docker/pecron-vakt && git pull && sudo docker compose up -d --build
```

`.env` och `data/` ligger utanför git och påverkas inte.

## Loggar

```
sudo docker logs --tail 50 pecron-vakt
```

## Tack till

Avläsningen använder [pecron-monitor](https://github.com/attractify-logan/pecron-monitor) (MIT), låst till version 0.8.9 i `Dockerfile`.
