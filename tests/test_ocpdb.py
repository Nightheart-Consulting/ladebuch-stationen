import os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'tools'))
import ocpdb


def evse(evse_id, power=400000, kind='DC', status='AVAILABLE'):
    return {'evse_id': evse_id, 'status': status, 'presence': 'PRESENT',
            'connectors': [{'power_type': kind, 'max_electric_power': power}]}


def location(oid, op, evses, lat=51.290152, lon=12.137596, **extra):
    return dict({'id': '1', 'original_id': oid, 'publish': True, 'country': 'DEU', 'operator': {'name': op},
                 'address': 'Autohof Nempitz 1', 'postal_code': '06231', 'city': 'Nempitz',
                 'coordinates': {'latitude': lat, 'longitude': lon}, 'evses': evses}, **extra)


def ocpi30(oid, op, evses, source, lat=51.290152, lon=12.137596, oid_num='1', **extra):
    """Standort wie aus /ocpi/3.0/locations: Ladepunkte unter charging_pool"""
    loc = location(oid, op, [], lat, lon, id=oid_num, source=source, **extra)
    del loc['evses']
    loc['charging_pool'] = [{'id': f'{oid_num}-1', 'evses': evses[:1]}, {'id': f'{oid_num}-2', 'evses': evses[1:]}]
    return loc


class OCPDBTest(unittest.TestCase):
    def test_nempitz_and_duplicates_across_sources(self):
        ionity = [evse(f'DE*IOY*E{n:06d}') for n in range(12)]
        rows = ocpdb.build({
            'datex2_ecomovement': [location('IONITY-293', 'IONITY', ionity)],
            'datex2_tesla': [location('T1', 'Tesla, Inc.', [evse('DE*TSL*E000001', 250000)], 51.290555, 12.137623)],
            # Sammeldienst meldet dieselben Ladepunkte noch einmal, einen Standort zusätzlich ohne EVSE-ID
            'datex2_e_clearing_net': [location('X', 'IONITY GmbH', ionity), location('Y', 'Tesla', [evse(None)], 51.29056, 12.13763)],
        })
        self.assertEqual([r[0] for r in rows], ['ocpdb:datex2_ecomovement:IONITY-293:DC', 'ocpdb:datex2_tesla:T1:DC'])
        self.assertEqual(rows[0][4], '400')
        self.assertEqual(rows[0][8:], ('DC', '12'))

    def test_filter_and_kinds(self):
        mixed = location('M', 'Werk', [evse('DE*AAA*E000001', 22000, 'AC_3_PHASE'), evse('DE*AAA*E000002', 150000),
                                       evse('DE*AAA*E000003', status='REMOVED')])
        rows = ocpdb.build({'datex2_chargecloud': [
            mixed,
            location('N', 'Privat', [evse('DE*BBB*E000001')], 48.1, 11.5, publish=False),
            location('O', 'Ausland', [evse('AT*CCC*E000001')], 48.2, 13.0, country='AUT'),
            location('P', '', [evse('DE*DDD*E000001')], 48.3, 11.6),
        ], 'unbekannt': [location('Q', 'Neu', [evse('DE*EEE*E000001')])]})
        self.assertEqual(sorted((r[8], r[4], r[9]) for r in rows), [('AC', '22', '1'), ('DC', '150', '1')])

    def test_slim_flattens_charging_pool(self):
        loc = ocpi30('IONITY-293', 'IONITY', [evse(f'DE*IOY*E{n:06d}') for n in range(12)], 'datex2_ecomovement')
        small = ocpdb.slim(loc)
        self.assertEqual(len(small['evses']), 12)
        self.assertEqual(small['source'], 'datex2_ecomovement')
        rows = ocpdb.build({'datex2_ecomovement': [small]})
        self.assertEqual(rows[0][8:], ('DC', '12'))

    def test_only_checked_licences_one_query_and_paging(self):
        sources = [{'uid': 'datex2_ecomovement', 'attribution_license': 'cc-by/4.0'},
                   {'uid': 'datex2_tesla', 'attribution_license': 'cc-zero'},
                   {'uid': 'datex2_enbw', 'attribution_license': 'cc-zero'},   # Lizenz weicht ab → übersprungen
                   {'uid': 'datex2_midorion', 'attribution_license': None},
                   {'uid': 'bnetza_api', 'attribution_license': 'cc-by/4.0'}]
        self.assertEqual(ocpdb.licensed(sources), ['datex2_tesla', 'datex2_ecomovement'])
        calls = []

        def get(url):
            if url == ocpdb.SOURCES:
                return {'items': sources}
            calls.append(url)
            self.assertTrue(url.startswith(ocpdb.LOCATIONS + '?'))
            self.assertIn('source_uids=datex2_tesla%2Cdatex2_ecomovement', url)
            self.assertIn('country=DEU', url)
            self.assertIn('limit=1000', url)
            a = ocpi30('A', 'IONITY', [evse('DE*IOY*E000001')], 'datex2_ecomovement', oid_num='1')
            b = ocpi30('B', 'Tesla', [evse('DE*TSL*E000002')], 'datex2_tesla', 50.0, 9.0, oid_num='2')
            if 'offset=0' in url:
                return {'items': [a], 'total_count': 2, 'next_offset': 1}
            # A noch einmal (Verschiebung zwischen den Seiten) und eine fremde Quelle: beides zählt nicht
            return {'items': [a, b, ocpi30('C', 'X', [evse('DE*XXX*E000003')], 'datex2_midorion', oid_num='3')], 'total_count': 2}

        with tempfile.TemporaryDirectory() as folder:
            out = os.path.join(folder, 'o.tsv')
            self.assertEqual(ocpdb.main(['x', out, '--stand', '2026-12-08', '--mindestens', '3'], get), 1)
            self.assertFalse(os.path.exists(out))
            self.assertEqual(len(calls), 2)   # eine Abfrage über alle Quellen, zwei Seiten
            self.assertEqual(ocpdb.main(['x', out, '--stand', '2026-12-08', '--mindestens', '2'], get), 0)
            with open(out, encoding='utf-8') as f:
                lines = f.read().splitlines()
            self.assertIn('lizenz=dl-de/by-2-0', lines[0])
            self.assertIn('E-Ladesäulen (OCPDB)', lines[0])
            self.assertEqual(len(lines), 3)

    def test_incomplete_snapshot_fails(self):
        def get(url):
            if url == ocpdb.SOURCES:
                return {'items': [{'uid': 'datex2_tesla', 'attribution_license': 'cc-zero'}]}
            return {'items': [ocpi30('A', 'Tesla', [evse('DE*TSL*E000001')], 'datex2_tesla')], 'total_count': 100}
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(SystemExit):
                ocpdb.main(['x', os.path.join(folder, 'o.tsv')], get)

    def test_wait_after_retry_after(self):
        import email.message, urllib.error
        h = email.message.Message(); h['Retry-After'] = '42'
        self.assertEqual(ocpdb.wait_after(urllib.error.HTTPError('u', 429, 'Too Many Requests', h, None), 0), 42)
        self.assertEqual(ocpdb.wait_after(OSError('weg'), 1), 60)
        self.assertEqual(ocpdb.wait_after(OSError('weg'), 9), 180)


if __name__ == '__main__':
    unittest.main()
