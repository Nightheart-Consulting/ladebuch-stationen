import json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'tools'))
import adhoc, ocpdb


def evse(uid, evse_id, kind='DC', power=400000):
    return {'uid': uid, 'evse_id': evse_id, 'status': 'AVAILABLE', 'presence': 'PRESENT',
            'connectors': [{'power_type': kind, 'max_electric_power': power}]}


def location(oid, op, evses, lat=51.290152, lon=12.137596):
    return {'id': oid, 'original_id': oid, 'publish': True, 'country': 'DEU', 'operator': {'name': op}, 'address': 'A',
            'postal_code': '06231', 'city': 'Nempitz', 'coordinates': {'latitude': lat, 'longitude': lon}, 'evses': evses}


def component(kind, price, included='NO', tax='0.19'):
    return {'type': kind, 'price': price, 'tax_included': included, 'taxes': [{'name': 'MwSt', 'percentage': tax}]}


class EvseMapTest(unittest.TestCase):
    def test_uids_follow_station_across_sources_and_duplicates(self):
        evses = {}
        rows = ocpdb.build({
            'datex2_tesla': [location('T1', 'Tesla', [evse('1', 'DE*TSL*E000001')])],
            # Sammeldienst: derselbe Ladepunkt mit EVSE-ID, dazu dieselbe Station ohne EVSE-ID
            'datex2_ecomovement': [location('E1', 'Tesla Germany', [evse('2', 'DE*TSL*E000001')]),
                                   location('E2', 'Tesla', [evse('3', None)], 51.29016, 12.13760)],
        }, evses)
        self.assertEqual([r[0] for r in rows], ['ocpdb:datex2_tesla:T1:DC'])
        self.assertEqual(evses, {'ocpdb:datex2_tesla:T1:DC': ['1', '2', '3']})


class PriceTest(unittest.TestCase):
    def test_gross_and_components(self):
        t = {'id': '7', 'currency': 'EUR', 'elements': [
            {'price_components': [component('ENERGY', 0.5), component('FLAT', 1.0)]},
            {'price_components': [component('TIME', 6.0)], 'restrictions': {'min_duration': 2700}}]}
        self.assertEqual(adhoc.price_of(t), (0.595, 1.19, 0.119, 45, False))

    def test_tax_rules(self):
        self.assertEqual(adhoc.gross(component('ENERGY', 0.59, 'YES')), 0.59)
        self.assertAlmostEqual(adhoc.gross(component('ENERGY', 0.5, 'NO', '19')), 0.595)
        self.assertAlmostEqual(adhoc.gross({'type': 'ENERGY', 'price': 0.5, 'taxes': [{'percentage': 19}]}), 0.595)
        self.assertIsNone(adhoc.gross({'type': 'ENERGY', 'price': 0.5}))   # unklar → kein Preis

    def test_restrictions_marked_and_implausible_dropped(self):
        t = {'currency': 'EUR', 'elements': [{'price_components': [component('ENERGY', 0.5)]},
                                             {'price_components': [component('ENERGY', 0.3)], 'restrictions': {'start_time': '22:00'}}]}
        self.assertTrue(adhoc.price_of(t)[4])
        self.assertIsNone(adhoc.price_of({'currency': 'EUR', 'elements': [{'price_components': [component('ENERGY', 59)]}]}))
        self.assertIsNone(adhoc.price_of({'currency': 'CHF', 'elements': [{'price_components': [component('ENERGY', 0.5)]}]}))


class BuildTest(unittest.TestCase):
    station = ['ocpdb:datex2_ecomovement:IONITY-293:DC', 'IONITY', '51.29015', '12.13760', '400', 'A', '06231', 'Nempitz', 'DC', '12']

    def test_majority_tariff_and_audience(self):
        tariffs = [{'id': '1', 'elements': [{'price_components': [component('ENERGY', 0.5)]}]},
                   {'id': '2', 'elements': [{'price_components': [component('ENERGY', 0.6)]}]},
                   {'id': '3', 'elements': [{'price_components': [component('ENERGY', 0.1)]}]}]
        assoc = [{'tariff_id': '1', 'audience': 'AD_HOC_PAYMENT', 'evses': [{'evse_uid': 'a'}, {'evse_uid': 'b'}]},
                 {'tariff_id': '2', 'evses': [{'evse_uid': 'c'}]},
                 {'tariff_id': '3', 'audience': 'EMSP_CONTRACT', 'evses': [{'evse_uid': 'a'}, {'evse_uid': 'b'}, {'evse_uid': 'c'}]}]
        rows = adhoc.build([self.station], {self.station[0]: ['a', 'b', 'c']}, tariffs, assoc)
        self.assertEqual(rows, [(self.station[0], 'IONITY', '51.29015', '12.13760', 'DC', '0.5950', '0.00', '0.0000', '0', '1')])
        self.assertEqual(adhoc.build([self.station], {}, tariffs, assoc), [])

    def test_main(self):
        def get(url):
            if url == ocpdb.SOURCES:
                return {'items': [{'uid': 'datex2_ecomovement', 'attribution_license': 'cc-by/4.0'},
                                  {'uid': 'datex2_midorion', 'attribution_license': None}]}
            self.assertIn('source_uid=datex2_ecomovement', url)
            if url.startswith(adhoc.TARIFFS):
                return {'items': [{'id': '1', 'elements': [{'price_components': [component('ENERGY', 0.5)]}]}], 'total_count': 1}
            return {'items': [{'tariff_id': '1', 'evses': [{'evse_uid': 'a'}]}], 'total_count': 1}
        with tempfile.TemporaryDirectory() as d:
            st, ev, out = (os.path.join(d, n) for n in ('o.tsv', 'e.json', 'p.tsv'))
            with open(st, 'w', encoding='utf-8') as f:
                f.write('#quelle=x\tstand=2026-12-08\n' + '\t'.join(self.station) + '\n')
            with open(ev, 'w', encoding='utf-8') as f:
                json.dump({self.station[0]: ['a']}, f)
            self.assertEqual(adhoc.main(['x', st, ev, out, '--stand', '2026-12-08', '--mindestens', '2'], get), 1)
            self.assertEqual(adhoc.main(['x', st, ev, out, '--stand', '2026-12-08'], get), 0)
            lines = open(out, encoding='utf-8').read().splitlines()
            self.assertIn('stand=2026-12-08', lines[0])
            self.assertEqual(lines[1].split('\t')[5], '0.5950')


if __name__ == '__main__':
    unittest.main()
