#!/usr/bin/env python3
"""Versionsdatei für die Stationsdaten (stationen.json), die die App vor dem Laden prüft.

    python3 tools/manifest.py <verzeichnis> <ausgabe.json> [--vorher <alte.json>] [--erzeugt JJJJ-MM-TTThh:mm:ssZ] [--preise]

Mit --preise: Versionsdatei preise.json für adhoc-preise.tsv.deflate (Ad-hoc-Preise, adhoc.py), sonst gleiche Regeln.
Sie ist bewusst eine eigene Datei: Ältere App-Versionen erwarten in stationen.json genau zwei Dateien.

Liest <verzeichnis>/stations.tsv.deflate und stations-ocpdb.tsv.deflate (roher DEFLATE-Strom, siehe pack.py) und schreibt
Stand (aus der Kopfzeile), Größe, SHA-256 und Stationszahl. Die Zahl zählt wie die App: nur Zeilen mit mindestens
8 Feldern und Zahlen als Koordinaten. Gleicht das Ergebnis der alten Versionsdatei (bis auf "erzeugt"), wird nichts
geschrieben und mit Code 10 beendet. Die Datei wird anschließend unverändert signiert (Ed25519, siehe stationen.yml).
"""
import hashlib, json, sys, zlib

FORMAT = 1
NAMEN = ('stations.tsv.deflate', 'stations-ocpdb.tsv.deflate')
PREISE = 'adhoc-preise.tsv.deflate'
UNVERAENDERT = 10


def entpacken(pfad):
    packed = open(pfad, 'rb').read()
    return packed, zlib.decompress(packed, -15).decode('utf-8')


def kopf(text):
    meta = {}
    for zeile in text.split('\n', 5)[:5]:
        if not zeile.startswith('#'):
            break
        for teil in zeile[1:].split('\t'):
            if '=' in teil:
                k, v = teil.split('=', 1)
                meta[k] = v
    return meta


def zaehlen(text):
    n = 0
    for zeile in text.split('\n'):
        if not zeile or zeile.startswith('#'):
            continue
        f = zeile.split('\t')
        if len(f) < 8:
            continue
        try:
            float(f[2]); float(f[3])
        except ValueError:
            continue
        n += 1
    return n


def bauen(verzeichnis, erzeugt):
    dateien, staende = [], []
    for name in NAMEN:
        packed, text = entpacken(f'{verzeichnis}/{name}')
        stand = kopf(text).get('stand', '')
        if not stand:
            sys.exit(f'{name}: Kopfzeile ohne stand=')
        staende.append(stand)
        dateien.append({'name': name, 'bytes': len(packed), 'sha256': hashlib.sha256(packed).hexdigest(), 'stationen': zaehlen(text)})
    return {'format': FORMAT, 'stand': staende[0], 'ocpdbStand': staende[1], 'erzeugt': erzeugt, 'dateien': dateien}


def bauen_preise(verzeichnis, erzeugt):
    packed, text = entpacken(f'{verzeichnis}/{PREISE}')
    stand = kopf(text).get('stand', '')
    if not stand:
        sys.exit(f'{PREISE}: Kopfzeile ohne stand=')
    return {'format': FORMAT, 'stand': stand, 'erzeugt': erzeugt,
            'dateien': [{'name': PREISE, 'bytes': len(packed), 'sha256': hashlib.sha256(packed).hexdigest(), 'stationen': zaehlen(text)}]}


def serialisieren(m):
    return (json.dumps(m, ensure_ascii=True, separators=(',', ':'), sort_keys=True) + '\n').encode()


def main(argv):
    if len(argv) < 3:
        sys.exit(__doc__)
    erzeugt = argv[argv.index('--erzeugt') + 1] if '--erzeugt' in argv else __import__('datetime').datetime.now(
        __import__('datetime').timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    neu = (bauen_preise if '--preise' in argv else bauen)(argv[1], erzeugt)
    if '--vorher' in argv:
        try:
            alt = json.load(open(argv[argv.index('--vorher') + 1]))
            if {k: v for k, v in alt.items() if k != 'erzeugt'} == {k: v for k, v in neu.items() if k != 'erzeugt'}:
                print('Versionsdatei unverändert')
                return UNVERAENDERT
        except (OSError, ValueError):
            pass
    open(argv[2], 'wb').write(serialisieren(neu))
    print(f"Stand {neu['stand']}, Ergänzung {neu.get('ocpdbStand', '-')}: " + ', '.join(f"{d['name']} {d['stationen']} Stationen" for d in neu['dateien']))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
