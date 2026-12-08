import hashlib, json, os, subprocess, sys, tempfile, unittest, zlib

AUS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'tools')
sys.path.insert(0, AUS)
import manifest, waehlen


def packen(text):
    c = zlib.compressobj(9, zlib.DEFLATED, -15)
    return c.compress(text.encode()) + c.flush()


def tsv(stand, n, prefix='bna', defekt=0):
    zeilen = [f'#quelle=x\tlizenz=y\tstand={stand}\tanzahl={n}']
    zeilen += [f'{prefix}:{i}\tBetreiber\t48.1\t9.1\t22\tWeg 1\t70173\tStuttgart\tAC\t2' for i in range(n)]
    zeilen += ['zu\tkurz'] * defekt + ['x:1\tB\tabc\t9.1\t22\t\t\t\tAC\t2'] * defekt
    return '\n'.join(zeilen) + '\n'


class ManifestTest(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory(); self.d = self.t.name
    def tearDown(self): self.t.cleanup()

    def schreiben(self, reg='2026-11-12', oc='2026-12-07', n=30, defekt=2):
        open(f'{self.d}/stations.tsv.deflate', 'wb').write(packen(tsv(reg, n, defekt=defekt)))
        open(f'{self.d}/stations-ocpdb.tsv.deflate', 'wb').write(packen(tsv(oc, n + 5, 'ocpdb')))

    def test_inhalt_und_zaehlung(self):
        self.schreiben()
        m = manifest.bauen(self.d, '2026-12-07T04:00:00Z')
        self.assertEqual((m['format'], m['stand'], m['ocpdbStand']), (1, '2026-11-12', '2026-12-07'))
        reg = m['dateien'][0]
        self.assertEqual(reg['stationen'], 30, 'defekte Zeilen zählen nicht, wie in der App')
        self.assertEqual(m['dateien'][1]['stationen'], 35)
        raw = open(f'{self.d}/stations.tsv.deflate', 'rb').read()
        self.assertEqual((reg['bytes'], reg['sha256']), (len(raw), hashlib.sha256(raw).hexdigest()))
        self.assertLess(len(manifest.serialisieren(m)), 1000, 'wenige hundert Byte')

    def test_unveraendert_code_10(self):
        self.schreiben()
        out = f'{self.d}/a.json'
        self.assertEqual(manifest.main(['m', self.d, out, '--erzeugt', '2026-12-07T04:00:00Z']), 0)
        self.assertEqual(manifest.main(['m', self.d, f'{self.d}/b.json', '--vorher', out, '--erzeugt', '2026-12-14T04:00:00Z']), manifest.UNVERAENDERT)
        self.assertFalse(os.path.exists(f'{self.d}/b.json'))
        self.schreiben(oc='2026-12-14')
        self.assertEqual(manifest.main(['m', self.d, f'{self.d}/c.json', '--vorher', out]), 0)
        self.assertEqual(json.load(open(f'{self.d}/c.json'))['ocpdbStand'], '2026-12-14')

    def test_preise_eigene_versionsdatei(self):
        zeilen = '#quelle=x\tstand=2026-12-08\n' + 'ocpdb:a:1:DC\tIONITY\t51.29\t12.13\tDC\t0.6900\t0.00\t0.0000\t0\t0\n' * 3
        open(f'{self.d}/adhoc-preise.tsv.deflate', 'wb').write(packen(zeilen))
        out = f'{self.d}/preise.json'
        self.assertEqual(manifest.main(['m', self.d, out, '--preise', '--erzeugt', '2026-12-08T03:30:00Z']), 0)
        m = json.load(open(out))
        self.assertEqual((m['stand'], [d['name'] for d in m['dateien']], m['dateien'][0]['stationen']),
                         ('2026-12-08', ['adhoc-preise.tsv.deflate'], 3))
        self.assertNotIn('ocpdbStand', m)
        self.assertEqual(manifest.main(['m', self.d, f'{self.d}/x.json', '--preise', '--vorher', out]), manifest.UNVERAENDERT)

    def test_waehlen(self):
        a, b = f'{self.d}/a', f'{self.d}/b'
        open(a, 'wb').write(packen(tsv('2026-11-12', 3)))
        open(b, 'wb').write(packen(tsv('2026-12-12', 3)))
        self.assertTrue(waehlen.entscheiden('register', b, a)[0])
        self.assertFalse(waehlen.entscheiden('register', a, b)[0])
        self.assertFalse(waehlen.entscheiden('register', a, a)[0])
        self.assertTrue(waehlen.entscheiden('register', a, f'{self.d}/fehlt')[0])
        # OCPDB: anderes Abrufdatum bei gleichem Inhalt ändert nichts
        open(a, 'wb').write(packen(tsv('2026-12-01', 5, 'ocpdb')))
        open(b, 'wb').write(packen(tsv('2026-12-08', 5, 'ocpdb')))
        self.assertFalse(waehlen.entscheiden('ocpdb', b, a)[0])
        open(b, 'wb').write(packen(tsv('2026-12-08', 6, 'ocpdb')))
        self.assertTrue(waehlen.entscheiden('ocpdb', b, a)[0])


if __name__ == '__main__':
    unittest.main()
