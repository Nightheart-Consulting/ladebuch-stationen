#!/usr/bin/env python3
"""Ladestationen aus dem Ladesäulenregister der Bundesnetzagentur aufbereiten.

Quelle: https://www.bundesnetzagentur.de/ladesaeulenkarte – Lizenz CC BY 4.0, Namensnennung "Bundesnetzagentur.de".

    python3 tools/stations/build.py <register.csv> <ausgabe.tsv> [--stand JJJJ-MM-TT]

Ausgabe (UTF-8, Tab-getrennt, eine Station je Zeile, erste Zeile Metadaten mit '#'):
    id  betreiber  breite  länge  max_kw  straße_hausnr  plz  ort  art  ladepunkte
- Eine Station = alle Ladeeinrichtungen am selben Ort (Koordinaten auf 5 Stellen) desselben Betreibers
  und derselben Art (AC oder DC). AC und DC am selben Standort sind also zwei Einträge.
- Art: DC, wenn ein Steckertyp „DC“ enthält; sonst AC. Ohne Steckerangaben: Schnellladeeinrichtung → DC.
- id = kleinste Ladeeinrichtungs-ID der Gruppe (Präfix "bna:").
- Nur Einträge "In Betrieb", wenn die Spalte Status vorhanden ist.
Ohne Fremdbibliotheken. Spalten werden über ihre Namen erkannt (robust gegen Umsortierung).
"""
import csv, io, re, sys, unicodedata


def norm(s):
    s = unicodedata.normalize('NFKD', s or '').encode('ascii', 'ignore').decode().lower()
    return re.sub(r'[^a-z0-9]', '', s)


# Erkennung der Spalten: erster passender Spaltenname gewinnt
COLUMNS = {
    'id': ['ladeeinrichtungsid', 'ladeeinrichtungid'],
    'operator': ['betreiber'],
    'display': ['anzeigenamekarte', 'anzeigename'],
    'status': ['status'],
    'lat': ['breitengrad'],
    'lon': ['langengrad', 'laengengrad'],
    'power': ['nennleistungladeeinrichtungkw', 'anschlussleistung', 'nennleistungladeeinrichtung'],
    'kind': ['artderladeeinrichtung'],
    'points': ['anzahlladepunkte'],
    'street': ['strasse', 'stra'],
    'number': ['hausnummer'],
    'postcode': ['postleitzahl'],
    'city': ['ort'],
}


def read_text(path):
    raw = open(path, 'rb').read()
    for enc in ('utf-8-sig', 'cp1252'):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode('latin-1')


def find_header(lines):
    for i, line in enumerate(lines[:60]):
        n = norm(line)
        if 'betreiber' in n and 'breitengrad' in n:
            return i
    raise SystemExit('Kopfzeile mit "Betreiber" und "Breitengrad" nicht gefunden')


def column_map(header):
    keys = [norm(h) for h in header]
    result = {}
    for name, candidates in COLUMNS.items():
        for cand in candidates:
            hit = next((i for i, k in enumerate(keys) if k == cand), None)
            if hit is None:
                hit = next((i for i, k in enumerate(keys) if k.startswith(cand)), None)
            if hit is not None:
                result[name] = hit
                break
    missing = [k for k in ('operator', 'lat', 'lon') if k not in result]
    if missing:
        raise SystemExit(f'Pflichtspalten fehlen: {missing}. Kopfzeile: {header}')
    return result


def number(s):
    s = (s or '').strip().replace(' ', '')
    if not s:
        return None
    if ',' in s:
        s = s.replace('.', '').replace(',', '.')
    try:
        return float(s)
    except ValueError:
        return None


def clean(s):
    return re.sub(r'\s+', ' ', (s or '').replace('\t', ' ').replace('\\', '/')).strip()


def art(row, cols, plugs):
    texts = ' '.join(row[i] for i in plugs if i < len(row)).upper()
    if re.search(r'\bDC\b', texts):
        return 'DC'
    if re.search(r'\bAC\b', texts):
        return 'AC'
    kind = norm(row[cols['kind']]) if 'kind' in cols and cols['kind'] < len(row) else ''
    return 'DC' if 'schnell' in kind else 'AC'


def plug_power(row, plug_kw):
    vals = [number(row[i]) for i in plug_kw if i < len(row)]
    vals = [v for v in vals if v]
    return max(vals) if vals else None


def build(rows, cols, plugs=(), plug_kw=()):
    groups = {}
    skipped = 0
    for r in rows:
        get = lambda k: r[cols[k]] if k in cols and cols[k] < len(r) else ''
        if 'status' in cols and get('status').strip() and norm(get('status')) != 'inbetrieb':
            skipped += 1
            continue
        lat, lon = number(get('lat')), number(get('lon'))
        if lat is None or lon is None or not (46 < lat < 56) or not (5 < lon < 16):
            skipped += 1
            continue
        op = clean(get('display')) or clean(get('operator'))
        if not op:
            skipped += 1
            continue
        a = art(r, cols, plugs)
        key = (round(lat, 5), round(lon, 5), op.lower(), a)
        points = int(number(get('points')) or 1)
        rid = clean(get('id'))
        # Leistung je Ladepunkt (größter Stecker); die Nennleistung der Einrichtung ist oft die Summe aller Punkte
        power = plug_power(r, plug_kw) or number(get('power')) or 0
        g = groups.get(key)
        street = clean(' '.join(x for x in (get('street'), get('number')) if x))
        if g is None:
            groups[key] = {'id': rid, 'op': op, 'lat': key[0], 'lon': key[1], 'kw': power, 'street': street,
                           'plz': clean(get('postcode')), 'city': clean(get('city')), 'art': a, 'points': points}
        else:
            g['kw'] = max(g['kw'], power)
            g['points'] += points
            if rid and (not g['id'] or (rid.isdigit() and g['id'].isdigit() and int(rid) < int(g['id'])) or (not rid.isdigit() and rid < g['id'])):
                g['id'] = rid
    stations = sorted(groups.values(), key=lambda g: (g['lat'], g['lon'], g['op'], g['art']))
    seen = set()
    for i, g in enumerate(stations):     # IDs eindeutig machen
        base = g['id'] or f'x{i}'
        sid, n = base, 1
        while sid in seen:
            n += 1
            sid = f'{base}-{n}'
        seen.add(sid)
        g['id'] = sid
    return stations, skipped


def main(argv):
    if len(argv) < 3:
        print(__doc__)
        return 2
    src, dst = argv[1], argv[2]
    stand = argv[argv.index('--stand') + 1] if '--stand' in argv else ''
    lines = read_text(src).splitlines()
    h = find_header(lines)
    reader = csv.reader(io.StringIO('\n'.join(lines[h:])), delimiter=';', quotechar='"')
    header = next(reader)
    cols = column_map(header)
    plugs = [i for i, h in enumerate(header) if norm(h).startswith('steckertyp')]
    plug_kw = [i for i, h in enumerate(header) if norm(h).startswith('nennleistungstecker')]
    rows = list(reader)
    stations, skipped = build(rows, cols, plugs, plug_kw)
    print(f'Steckerspalten: {len(plugs)}, DC-Stationen: {sum(1 for g in stations if g["art"] == "DC")}')
    with open(dst, 'w', encoding='utf-8', newline='\n') as f:
        f.write(f'#quelle=Bundesnetzagentur.de\tlizenz=CC BY 4.0\tstand={stand}\tanzahl={len(stations)}\n')
        for g in stations:
            kw = int(round(g['kw'])) if g['kw'] else 0
            f.write('\t'.join([f"bna:{g['id']}", g['op'], f"{g['lat']:.5f}", f"{g['lon']:.5f}", str(kw), g['street'], g['plz'], g['city'], g['art'], str(g['points'])]) + '\n')
    print(f'Spalten: { {k: header[v] for k, v in cols.items()} }')
    print(f'Zeilen: {len(rows)}, Stationen: {len(stations)}, übersprungen: {skipped}')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
