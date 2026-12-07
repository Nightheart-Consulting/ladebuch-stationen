#!/usr/bin/env python3
"""TSV → roher DEFLATE-Strom (ohne zlib-Kopf), passend zu NSData.decompressed(using: .zlib) auf iOS.
    python3 tools/stations/pack.py <eingabe.tsv> <ausgabe.tsv.deflate>"""
import sys, zlib
data = open(sys.argv[1], 'rb').read()
c = zlib.compressobj(9, zlib.DEFLATED, -15)
out = c.compress(data) + c.flush()
open(sys.argv[2], 'wb').write(out)
print(f'{len(data)} → {len(out)} Bytes')
