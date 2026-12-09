#!/usr/bin/env python3
"""Ladestationen aus der OCPDB (MobiData BW) als Ergänzung zum Ladesäulenregister.

Die OCPDB bündelt bundesweit die AFIR-Pflichtmeldungen der Betreiber.
Datensatz: E-Ladesäulen (OCPDB), MobiData BW; NVBW, dl-de/by-2-0, https://mobidata-bw.de/dataset/e-ladesaulen
Abruf wie von MobiData BW empfohlen (Auskunft vom 08.12.2026): ein Vollabruf über die OCPI-3.0-Schnittstelle,
alle geprüften Quellen in einer Abfrage, gepuffert im Zweig "daten". Die App fragt die OCPDB nie selbst ab.
Übernommen werden nur die Quellen in QUELLEN, und nur solange die OCPDB dafür die erwartete Lizenz ausweist.
Neue Quellen oder geänderte Lizenzen werden übersprungen und gemeldet, bis sie geprüft und hier eingetragen sind
(dann auch die Namensnennung in der App anpassen: Stations.swift und Views.swift).

    python3 tools/ocpdb.py <ausgabe.tsv> [--stand JJJJ-MM-TT] [--mindestens N] [--evses <evses.json>]

--evses schreibt die Zuordnung Station → OCPDB-Ladepunkte für die Ad-hoc-Preise (adhoc.py).

Ausgabeformat wie build.py. Die Daten bleiben in einer eigenen Datei; Dubletten zum Register blendet die App aus.
"""
import gzip, json, math, re, sys, time, urllib.parse, urllib.request

SOURCES = 'https://api.mobidata-bw.de/ocpdb/api/public/v1/sources'
LOCATIONS = 'https://api.mobidata-bw.de/ocpdb/api/ocpi/3.0/locations'
# Reihenfolge = Vorrang bei Dubletten: erst Meldungen der Betreiber selbst, dann Sammeldienste
QUELLEN = {
    'datex2_tesla': 'cc-zero', 'datex2_enbw': 'cc-by/4.0', 'datex2_ewe': 'cc-zero', 'datex2_smatrics': 'cc-zero',
    'datex2_wirelane': 'cc-zero', 'datex2_inergia': 'cc-zero', 'datex2_taubert': 'cc-zero',
    'datex2_chargecloud': 'cc-zero', 'datex2_ecomovement': 'cc-by/4.0', 'datex2_e_clearing_net': 'cc-zero',
}
GENERIC = {'ag', 'co', 'kg', 'gmbh', 'mbh', 'se', 'ev', 'eg', 'und', 'the', 'stadtwerke', 'werke', 'energie', 'energy',
           'strom', 'mobility', 'charge', 'charging', 'power', 'service', 'services', 'deutschland', 'germany'}
GONE = ('REMOVED', 'PLANNED')
PAUSE = 3          # Sekunden zwischen zwei Seiten: Massenabfragen sind begrenzt (60/min je IP, 24 gleichzeitig insgesamt), sonst 429
PAGE = 1000        # größte zulässige Seite
SAME_PLACE = 75.0    # Meter, wie duplicateRadius in Stations.swift


def clean(s):
    return re.sub(r'\s+', ' ', str(s or '').replace('\\', '/')).strip()


def words(s):
    return {w for w in re.split(r'[^0-9a-zäöüß]+', s.lower()) if len(w) > 1}


def same_operator(a, b):
    x, y = words(a), words(b)
    return x == y or bool((x & y) - GENERIC)


def meters(a, b):
    p = math.pi / 180
    x = (b[1] - a[1]) * p * math.cos((a[0] + b[0]) * p / 2)
    return 6371000 * math.hypot(x, (b[0] - a[0]) * p)


def evse_key(evse):
    key = re.sub(r'[^A-Z0-9]', '', str(evse.get('evse_id') or '').upper())
    return key if re.match(r'[A-Z]{2}[A-Z0-9]{5,}$', key) else None


def kw(connector):
    watt = connector.get('max_electric_power') or 0
    return watt / 1000 if 1000 <= watt <= 1_000_000 else 0


def kind_of(evse):
    types = [str(c.get('power_type') or '') for c in evse.get('connectors') or []]
    return 'DC' if 'DC' in types else 'AC' if any(t.startswith('AC') for t in types) else ''


def groups_of(location, seen):
    """Eine Meldung → {art: (anzahl_ladepunkte, max_kw, [OCPDB-EVSE-uids])}; bereits gesehene Ladepunkte zählen nicht erneut."""
    result = {}
    for evse in location.get('evses') or []:
        if evse.get('status') in GONE or evse.get('presence') in GONE or evse_key(evse) in seen:
            continue
        kind = kind_of(evse)
        count, best, uids = result.get(kind, (0, 0, []))
        result[kind] = (count + 1, max([best] + [kw(c) for c in evse.get('connectors') or []]),
                        uids + ([str(evse['uid'])] if evse.get('uid') is not None else []))
    return result


def build(by_source, evses=None):
    """by_source: {quelle: [OCPDB-Standorte]} → sortierte Zeilen wie in build.py.
    evses (dict, optional) wird gefüllt: Stations-ID → OCPDB-EVSE-uids. Dazu zählen auch die Ladepunkte, die eine spätere
    Quelle für dieselbe Station noch einmal meldet; so lassen sich deren Tarife der übernommenen Station zuordnen."""
    seen, grid, stations, by_key = set(), {}, [], {}
    for source in QUELLEN:
        own, ids, keys = {}, {}, set()
        for loc in sorted(by_source.get(source, []), key=lambda l: str(l.get('original_id') or l.get('id'))):
            pos = loc.get('coordinates') or {}
            try:
                lat, lon = float(pos['latitude']), float(pos['longitude'])
            except (KeyError, TypeError, ValueError):
                continue
            op = next((clean((loc.get(k) or {}).get('name')) for k in ('operator', 'suboperator', 'owner')
                       if clean((loc.get(k) or {}).get('name'))), '')
            if not op or loc.get('publish') is False or loc.get('country', 'DEU') != 'DEU' or not (47 < lat < 56) or not (5 < lon < 16):
                continue
            keys.update(k for k in map(evse_key, loc.get('evses') or []) if k)
            for evse in loc.get('evses') or []:
                key = evse_key(evse)
                if key in by_key and evse.get('uid') is not None:
                    by_key[key]['uids'].add(str(evse['uid']))     # derselbe Ladepunkt aus einer früheren Quelle
            for kind, (count, best, uids) in groups_of(loc, seen).items():
                key = (f'{lat:.5f}', f'{lon:.5f}', op.lower(), kind)
                if key in own:
                    own[key]['points'] += count
                    own[key]['kw'] = max(own[key]['kw'], best)
                    own[key]['uids'].update(uids)
                else:
                    own[key] = {'id': f"ocpdb:{source}:{clean(loc.get('original_id') or loc.get('id'))}:{kind}", 'op': op,
                                'pos': (lat, lon), 'kind': kind, 'points': count, 'kw': best, 'uids': set(uids),
                                'street': clean(loc.get('address')), 'plz': clean(loc.get('postal_code')), 'city': clean(loc.get('city'))}
                for evse in loc.get('evses') or []:
                    if evse_key(evse) and evse_key(evse) not in seen and kind_of(evse) == kind:
                        ids[evse_key(evse)] = own[key]
        # Derselbe Standort aus einer früheren Quelle (ohne passende EVSE-ID) wird nicht doppelt übernommen.
        # Innerhalb einer Quelle bleibt alles erhalten.
        fresh, merged = [], {}
        for s in own.values():
            cell = (int(s['pos'][0] * 500), int(s['pos'][1] * 500))
            near = (o for dy in (-1, 0, 1) for dx in (-1, 0, 1) for o in grid.get((cell[0] + dy, cell[1] + dx), []))
            same = next((o for o in near if o['kind'] == s['kind'] and meters(o['pos'], s['pos']) <= SAME_PLACE and same_operator(o['op'], s['op'])), None)
            if same is None:
                fresh.append((cell, s))
            else:
                same['uids'] |= s['uids']
                merged[id(s)] = same
        for cell, s in fresh:
            grid.setdefault(cell, []).append(s)
            stations.append(s)
        for key, s in ids.items():
            by_key[key] = merged.get(id(s), s)
        seen |= keys
    if evses is not None:
        evses.update({s['id']: sorted(s['uids']) for s in stations if s['uids']})
    rows = [(s['id'], s['op'], f"{s['pos'][0]:.5f}", f"{s['pos'][1]:.5f}", str(int(round(s['kw']))), s['street'], s['plz'],
             s['city'], s['kind'], str(s['points'])) for s in stations]
    return sorted(rows, key=lambda r: (r[2], r[3], r[0]))


TRIES = 8


def wait_after(error, attempt):
    """Wartezeit vor dem nächsten Versuch: bei 429 die Angabe Retry-After der Schnittstelle, sonst steigend, höchstens 3 Minuten"""
    retry = getattr(error, 'headers', None) and error.headers.get('Retry-After')
    try:
        return min(180, max(5, int(retry)))
    except (TypeError, ValueError):
        return min(180, 30 * (attempt + 1))


def get_json(url):
    for attempt in range(TRIES):
        try:
            request = urllib.request.Request(url, headers={'User-Agent': 'Ladebuch-Stationsimport', 'Accept': 'application/json',
                                                           'Accept-Encoding': 'gzip'})
            with urllib.request.urlopen(request, timeout=180) as response:
                body = response.read()
                if response.headers.get('Content-Encoding') == 'gzip':
                    body = gzip.decompress(body)
                return json.loads(body)
        except (OSError, ValueError) as error:
            if attempt == TRIES - 1:
                raise
            pause = wait_after(error, attempt)
            print(f'Wiederhole in {pause} s nach Fehler: {error}')
            time.sleep(pause)


def licensed(sources):
    """Quellen aus QUELLEN, deren Lizenz laut OCPDB noch der geprüften entspricht."""
    listed = {s.get('uid'): s.get('attribution_license') for s in sources}
    for uid, license_name in sorted(listed.items(), key=lambda x: str(x[0])):
        if uid in QUELLEN and license_name != QUELLEN[uid]:
            print(f'ÜBERSPRUNGEN (Lizenz geändert): {uid} jetzt {license_name}')
        elif uid not in QUELLEN and uid != 'bnetza_api':
            print(f'Nicht übernommen (ungeprüft): {uid}, Lizenz {license_name}')
    return [uid for uid in QUELLEN if listed.get(uid) == QUELLEN[uid]]


def slim(location):
    """Nur die benötigten Felder behalten: der Abruf läuft in einem Container mit 1 GB Speicher."""
    keep = {k: location.get(k) for k in ('id', 'original_id', 'operator', 'suboperator', 'owner', 'publish', 'country',
                                         'coordinates', 'address', 'postal_code', 'city') if location.get(k) is not None}
    keep['source'] = location.get('source')
    # OCPI 3.0: Standort → charging_pool (Ladestationen) → evses → connectors
    evses = [e for station in location.get('charging_pool') or [] for e in station.get('evses') or []]
    keep['evses'] = [{'uid': e.get('uid'), 'evse_id': e.get('evse_id'), 'status': e.get('status'), 'presence': e.get('presence'),
                      'connectors': [{'power_type': c.get('power_type'), 'max_electric_power': c.get('max_electric_power')}
                                     for c in e.get('connectors') or []]} for e in evses]
    return keep


def fetch(sources, get=get_json):
    """Alle Standorte der geprüften Quellen in Deutschland in einem Durchgang → {quelle: [Standorte]}"""
    by_source, ids, offset, total = {}, set(), 0, 0
    while True:
        # country grenzt auf Deutschland ein: mehrere Quellen melden europaweit
        query = urllib.parse.urlencode({'source_uids': ','.join(sources), 'country': 'DEU', 'sorted_by': 'created',
                                        'limit': PAGE, 'offset': offset})
        started = time.monotonic()
        page = get(f'{LOCATIONS}?{query}')
        total = page.get('total_count', total)
        for loc in page['items']:
            key = (loc.get('source'), str(loc.get('id')))
            if loc.get('source') in sources and key not in ids:   # Seitenwechsel während des Abrufs: keine Doppelten
                ids.add(key)
                by_source.setdefault(loc['source'], []).append(slim(loc))
        print(f"{len(ids)}/{total} ({time.monotonic() - started:.1f} s)")
        following = page.get('next_offset')
        if following is None or following <= offset:
            break
        offset = following
        if get is get_json:
            time.sleep(PAUSE)
    if len(ids) < total * 0.98:
        raise SystemExit(f'nur {len(ids)} von {total} Standorten erhalten')
    return by_source


def option(argv, name, default):
    return argv[argv.index(name) + 1] if name in argv else default


def main(argv, get=get_json):
    if len(argv) < 2:
        print(__doc__)
        return 2
    listed = get(SOURCES)
    sources = licensed(listed['items'] if isinstance(listed, dict) else listed)
    if not sources:
        print('Keine Quelle mit geprüfter Lizenz')
        return 1
    by_source = fetch(sources, get)
    for source in sources:
        print(f'{source}: {len(by_source.get(source, []))} Standorte')
    evses = {}
    rows = build(by_source, evses)
    # Unvollständige Antworten dürfen die vorhandene Datei nicht ersetzen
    if len(rows) < int(option(argv, '--mindestens', '0')):
        print(f'Zu wenige Stationen: {len(rows)}')
        return 1
    with open(argv[1], 'w', encoding='utf-8', newline='\n') as f:
        f.write(f'#quelle=E-Ladesäulen (OCPDB), MobiData BW; NVBW\tlizenz=dl-de/by-2-0\tstand={option(argv, "--stand", "")}\tanzahl={len(rows)}\n')
        for row in rows:
            f.write('\t'.join(row) + '\n')
    if '--evses' in argv:
        with open(option(argv, '--evses', ''), 'w', encoding='utf-8') as f:
            json.dump(evses, f, separators=(',', ':'), sort_keys=True)
    print(f'OCPDB-Stationen: {len(rows)}')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
