#!/bin/sh
# Körs av DSM:s schemaläggare som root. Stänger av NAS:en om vakten nyss begärt det.
FIL="${1:-$(dirname "$0")/signal/stang-av}"
[ -f "$FIL" ] || exit 0
BEGARD=$(head -c 10 "$FIL" | tr -cd '0-9')
rm -f "$FIL"
ALDER=$(( $(date +%s) - ${BEGARD:-0} ))
# Gamla eller felaktiga signaler ignoreras.
if [ "$ALDER" -lt 0 ] || [ "$ALDER" -gt 600 ]; then
  echo "Ignorerar gammal signal"; exit 0
fi
echo "Pecron låg nivå, stänger av"
if [ -n "$PROV" ]; then echo "PROV: ingen avstängning"; exit 0; fi
if [ -x /usr/syno/sbin/synopoweroff ]; then /usr/syno/sbin/synopoweroff; else /sbin/poweroff; fi
