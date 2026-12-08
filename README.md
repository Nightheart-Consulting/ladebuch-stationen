# ladebuch-stationen

Stationsdaten für die Ladebuch-App (nur Deutschland). Die App holt sich hier höchstens einmal pro Woche (oder auf Knopfdruck) den neuesten Stand, damit die Daten nicht an App-Veröffentlichungen hängen.

Dieses Repository enthält nur öffentliche Daten und die Werkzeuge, die sie erzeugen. Es enthält keine Nutzerdaten. Die App sendet beim Abruf keinen Standort und keine Kennung, an GitHub gehen nur IP-Adresse und Zeitpunkt.

## Aufbau

| Ort | Inhalt |
|---|---|
| Zweig `main` | Werkzeuge (`tools/`), Tests (`tests/`), Workflow (`.github/workflows/stationen.yml`) |
| Zweig `daten` | Nur die Ergebnisse, immer genau ein Commit: `stations.tsv.deflate`, `stations-ocpdb.tsv.deflate`, `stationen.json`, `stationen.json.sig`; Ad-hoc-Preise: `adhoc-preise.tsv.deflate`, `preise.json`, `preise.json.sig` |

Der Zweig `daten` wird bei jeder Änderung neu angelegt und überschrieben, damit das Repository nicht mit jedem Lauf wächst.

## Ablauf

Der Workflow läuft täglich 03:17 UTC und auf Knopfdruck (Actions → „Stationsdaten aktualisieren“ → Run workflow). Fremde Beiträge lösen nichts aus.

1. Ladesäulenregister der Bundesnetzagentur laden und aufbereiten (`tools/build.py`). Ein Register mit gleichem oder älterem Stand ersetzt die vorhandene Datei nicht.
2. Ergänzung aus der OCPDB von MobiData BW abrufen (`tools/ocpdb.py`): ein Vollabruf über `ocpi/3.0/locations`, alle geprüften Quellen in einer Abfrage, Seiten zu 1000 Standorten mit kurzer Pause (Massenabfragen sind auf 60 pro Minute begrenzt). So empfiehlt es MobiData BW (Auskunft vom 08.12.2026); die Daten werden hier gepuffert, die App fragt die OCPDB nie selbst ab. Schlägt das fehl oder hat sich nichts geändert, bleibt die vorhandene Datei.
3. Ad-hoc-Preise je Station aus `ocpi/3.0/tariffs` und `tariff-associations` (`tools/adhoc.py`): Tarif der meisten Ladepunkte einer Station, brutto in Euro (Preis je kWh, Startgebühr, Minutenpreis ab Minute). Tarife mit Bedingungen nach Tageszeit, Leistung oder Menge werden als „vereinfacht“ markiert. Eigene signierte Versionsdatei `preise.json`, weil ältere App-Versionen in `stationen.json` genau zwei Dateien erwarten.
4. Versionsdatei `stationen.json` erzeugen (Stand, Größe, SHA-256, Stationszahl je Datei) und mit Ed25519 signieren (`stationen.json.sig`, Base64 über die Bytes der Versionsdatei).
5. Nur bei einer Änderung: Zweig `daten` aktualisieren.

## Prüfung in der App

Die App lädt zuerst die Versionsdatei und die Signatur. Bei einem neueren Stand folgen die beiden Dateien (zusammen rund 3,4 MB). Verwendet werden sie nur, wenn alles passt: Signatur (einer der zwei eingebauten öffentlichen Schlüssel), Größe und Prüfsumme, lesbares Format, Stand und Zahl wie in der Versionsdatei, Mindestzahl an Stationen, nicht erheblich weniger als bisher, kein älterer Stand. Sonst bleibt die bisherige Datei, zuletzt die im App-Paket.

Der geheime Schlüssel liegt als Secret `STATIONEN_SIGNING_KEY` in diesem Repository. Die öffentlichen Schlüssel stehen in der App (`StationUpdater.publicKeys`) und im Workflow (`APP_SCHLUESSEL`).

## Datenquellen und Namensnennung

Daten: Bundesnetzagentur.de, Eco-Movement, EnBW AG (CC BY 4.0), Datensatz „E-Ladesäulen“ (OCPDB) von MobiData BW; NVBW (dl-de/by-2-0), bearbeitet.

- Ladesäulenregister der Bundesnetzagentur: CC BY 4.0, „Bundesnetzagentur.de“. Bearbeitet: Ladepunkte am selben Ort, vom selben Betreiber und derselben Art (AC/DC) zu einer Station zusammengefasst, nur Einträge in Betrieb.
- Datensatz „E-Ladesäulen“ (OCPDB, Open Charge Point Database) von MobiData BW; NVBW, Datenlizenz Deutschland – Namensnennung – Version 2.0 (https://www.govdata.de/dl-de/by-2-0), kommerzielle Nutzung erlaubt (Auskunft MobiData BW vom 08.12.2026). Übernommen werden nur Quellen mit ausgewiesener Lizenz (CC0 oder CC BY 4.0 bei Eco-Movement und EnBW). Quellen ohne Lizenzangabe sind ausgeschlossen. Bearbeitet: nach Betreiber, Ort und Art zusammengefasst.

## Lokal prüfen

```bash
python3 -m unittest discover -s tests
```
