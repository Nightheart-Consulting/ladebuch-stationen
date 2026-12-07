#!/usr/bin/env python3
"""Entscheidet, ob eine neu erzeugte Stationsdatei die bisherige ersetzt.

    python3 tools/stations/waehlen.py register|ocpdb <neu.deflate> <bisher.deflate>

Ausgang 0: ersetzen. Ausgang 10: bisherige behalten (Begründung auf der Standardausgabe).
- register: nur bei neuerem Stand (das Register erscheint etwa monatlich; sonst bliebe alles gleich)
- ocpdb: nur bei geändertem Inhalt (die Kopfzeile mit dem Abrufdatum zählt nicht), sonst würde jede Woche ein Update ausgelöst
Gibt es noch keine bisherige Datei, wird ersetzt.
"""
import os, sys, zlib

BEHALTEN = 10


def lesen(pfad):
    text = zlib.decompress(open(pfad, 'rb').read(), -15).decode('utf-8')
    kopf, _, rest = text.partition('\n')
    meta = dict(t.split('=', 1) for t in kopf[1:].split('\t') if '=' in t) if kopf.startswith('#') else {}
    return meta, rest


def entscheiden(modus, neu, alt):
    if not os.path.exists(alt):
        return True, 'noch keine bisherige Datei'
    (mn, rn), (ma, ra) = lesen(neu), lesen(alt)
    if modus == 'register':
        if mn.get('stand', '') > ma.get('stand', ''):
            return True, f"neuer Stand {mn.get('stand')} (bisher {ma.get('stand')})"
        return False, f"Stand {mn.get('stand')} nicht neuer als {ma.get('stand')}"
    if modus == 'ocpdb':
        if rn != ra:
            return True, 'Inhalt geändert'
        return False, 'Inhalt unverändert'
    sys.exit(__doc__)


def main(argv):
    if len(argv) != 4:
        sys.exit(__doc__)
    ersetzen, grund = entscheiden(argv[1], argv[2], argv[3])
    print(('Ersetzen: ' if ersetzen else 'Behalten: ') + grund)
    return 0 if ersetzen else BEHALTEN


if __name__ == '__main__':
    sys.exit(main(sys.argv))
