#!/bin/sh
# Körs av DSM:s schemaläggare som root, varje minut. Stänger av NAS:en om Pecron-vakten nyss begärt det.
# Containern kan alltså bara be om en avstängning. Vad som körs bestäms här.
DIR="${SIGNALMAPP:-$(cd "$(dirname "$0")" && pwd)/signal}"
[ -d "$DIR" ] || { echo "Mappen $DIR saknas"; exit 1; }
date +%s > "$DIR/hjartslag"          # visas i webbgränssnittet, så att man ser att schemat är igång

farsk() {                            # sant om filen finns, är giltig och högst 10 minuter gammal
  [ -f "$1" ] || return 1
  T=$(head -c 10 "$1" | tr -cd '0-9'); rm -f "$1"
  A=$(( $(date +%s) - ${T:-0} ))
  [ "$A" -ge -60 ] && [ "$A" -le 600 ]
}

if farsk "$DIR/prov"; then date +%s > "$DIR/provsvar"; echo "Prov: signalen kom fram"; fi
if farsk "$DIR/stang-av"; then
  echo "Pecron har låg nivå, stänger av"
  [ -n "$PROV" ] && { echo "PROV: ingen avstängning"; exit 0; }
  if [ -x /usr/syno/sbin/synopoweroff ]; then /usr/syno/sbin/synopoweroff; else /sbin/poweroff; fi
fi
