#!/usr/bin/env python3
"""Ad-hoc-Preise je Ladestation aus der OCPDB (MobiData BW), als Hinweis in der App beim Wählen einer Station.

Quelle: ocpi/3.0/tariffs und ocpi/3.0/tariff-associations, wie von MobiData BW empfohlen einmal täglich (Auskunft vom
08.12.2026). Die Tarif-IDs ändern sich mit dem Inhalt; deshalb wird jedes Mal alles neu zugeordnet, nichts fortgeschrieben.
Übernommen werden nur Tarife der geprüften Quellen (ocpdb.QUELLEN) und nur für Ad-hoc-Zahlung (oder ohne Angabe).

    python3 tools/adhoc.py <ocpdb.tsv> <evses.json> <ausgabe.tsv> [--stand JJJJ-MM-TT] [--mindestens N]

<ocpdb.tsv> und <evses.json> erzeugt ocpdb.py (Option --evses). Ausgabe, eine Zeile je Station:
    id  betreiber  lat  lon  art  eur_kwh  eur_start  eur_minute  ab_minute  vereinfacht
Alle Preise brutto in Euro. „vereinfacht“ = 1, wenn der Tarif Bedingungen enthält, die hier nicht abgebildet sind
(Tageszeit, Leistung, Energiemenge); die App weist dann darauf hin.
"""
import json, sys, urllib.parse

import ocpdb

TARIFFS = 'https://api.mobidata-bw.de/ocpdb/api/ocpi/3.0/tariffs'
ASSOCIATIONS = 'https://api.mobidata-bw.de/ocpdb/api/ocpi/3.0/tariff-associations'
AD_HOC = (None, 'AD_HOC_PAYMENT')
SIMPLE = {'min_duration', 'max_duration'}          # Bedingungen, die sich als „ab Minute“ abbilden lassen
MAX_KWH = 2.0                                       # Plausibilitätsgrenzen, brutto
MAX_START = 50.0
MAX_MINUTE = 5.0


def paged(url, params, get):
    items, offset = [], 0
    while True:
        page = get(f"{url}?{urllib.parse.urlencode(dict(params, limit=ocpdb.PAGE, offset=offset))}")
        items += page.get('items') or []
        following = page.get('next_offset')
        if following is None or following <= offset:
            break
        offset = following
        if get is ocpdb.get_json:
            ocpdb.time.sleep(ocpdb.PAUSE)
    if len(items) < page.get('total_count', 0) * 0.98:
        raise SystemExit(f"{url}: nur {len(items)} von {page['total_count']} erhalten")
    return items


def number(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def gross(component):
    """Bruttopreis einer Preiskomponente oder None, wenn unklar ist, ob Steuern enthalten sind."""
    price = number(component.get('price'))
    if price is None or price < 0:
        return None
    included = component.get('tax_included')
    if included in (True, 'YES'):
        return price
    rates = [number(t.get('percentage')) for t in component.get('taxes') or []]
    rates = [r / 100 if r >= 1 else r for r in rates if r is not None and 0 <= r < 100]
    if included in (False, 'NO'):
        return price * (1 + sum(rates))
    # Ohne Angabe: nur mit ausgewiesener Steuer als Nettopreis deuten, sonst lieber keinen Preis zeigen
    return price * (1 + sum(rates)) if rates else None


def price_of(tariff):
    """OCPI-3.0-Tarif → (eur_kwh, eur_start, eur_minute, ab_minute, vereinfacht) oder None"""
    if str(tariff.get('currency') or 'EUR') != 'EUR':
        return None
    kwh = start = minute = None
    from_minute, simplified = 0, False
    for element in tariff.get('elements') or []:
        r = {k: v for k, v in (element.get('restrictions') or {}).items() if v is not None}
        if set(r) - SIMPLE:
            simplified = True
            continue
        for c in element.get('price_components') or []:
            value = gross(c)
            if value is None:
                continue
            kind = c.get('type')
            if kind == 'ENERGY' and kwh is None and not r:
                kwh = value
            elif kind == 'FLAT' and start is None and not r:
                start = value
            elif kind == 'TIME' and minute is None and 'max_duration' not in r:
                minute = value / 60                       # OCPI: Preis je Stunde
                from_minute = int(round((number(r.get('min_duration')) or 0) / 60))
            elif kind in ('ENERGY', 'FLAT', 'TIME'):
                simplified = True
    if kwh is None or not 0 < kwh <= MAX_KWH or (start or 0) > MAX_START or (minute or 0) > MAX_MINUTE:
        return None
    return round(kwh, 4), round(start or 0, 2), round(minute or 0, 4), from_minute, simplified


def build(stations, evses, tariffs, associations):
    """stations: Zeilen aus ocpdb.tsv; evses: Stations-ID → EVSE-uids → Zeilen der Ausgabe"""
    prices = {str(t.get('id')): p for t in tariffs if (p := price_of(t))}
    by_evse = {}
    for a in associations:
        if a.get('audience') not in AD_HOC or str(a.get('tariff_id')) not in prices:
            continue
        for e in a.get('evses') or []:
            by_evse.setdefault(str(e.get('evse_uid')), set()).add(str(a['tariff_id']))
    rows = []
    for s in stations:
        votes = {}
        for uid in evses.get(s[0], []):
            for t in by_evse.get(uid, ()):
                votes[t] = votes.get(t, 0) + 1
        if not votes:
            continue
        # Häufigster Tarif der Station; bei Gleichstand der teurere (lieber zu hoch als zu niedrig geschätzt)
        best = max(votes, key=lambda t: (votes[t], prices[t][0], t))
        kwh, start, minute, from_minute, simplified = prices[best]
        simplified = simplified or len({prices[t][:4] for t in votes}) > 1
        rows.append((s[0], s[1], s[2], s[3], s[8], f'{kwh:.4f}', f'{start:.2f}', f'{minute:.4f}', str(from_minute),
                     '1' if simplified else '0'))
    return sorted(rows, key=lambda r: (r[2], r[3], r[0]))


def read_stations(path):
    with open(path, encoding='utf-8') as f:
        return [line.rstrip('\n').split('\t') for line in f if line.strip() and not line.startswith('#')]


def main(argv, get=ocpdb.get_json):
    if len(argv) < 4:
        print(__doc__)
        return 2
    stations = read_stations(argv[1])
    with open(argv[2], encoding='utf-8') as f:
        evses = json.load(f)
    listed = get(ocpdb.SOURCES)
    sources = ocpdb.licensed(listed['items'] if isinstance(listed, dict) else listed)
    tariffs, associations = [], []
    for source in sources:
        t = paged(TARIFFS, {'source_uid': source}, get)
        if t:
            tariffs += t
            associations += paged(ASSOCIATIONS, {'source_uid': source}, get)
        print(f'{source}: {len(t)} Tarife')
    rows = build(stations, evses, tariffs, associations)
    if len(rows) < int(ocpdb.option(argv, '--mindestens', '0')):
        print(f'Zu wenige Stationen mit Preis: {len(rows)}')
        return 1
    with open(argv[3], 'w', encoding='utf-8', newline='\n') as f:
        f.write(f'#quelle=E-Ladesäulen (OCPDB), MobiData BW; NVBW\tlizenz=dl-de/by-2-0\tstand={ocpdb.option(argv, "--stand", "")}'
                f'\tanzahl={len(rows)}\tpreise=brutto EUR, ad hoc\n')
        for row in rows:
            f.write('\t'.join(row) + '\n')
    print(f'Stationen mit Ad-hoc-Preis: {len(rows)} (von {len(stations)})')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
