# Bahnen lesen, Abtrag rechnen, Lage im Brett

Kopie aus vibemill, Stand 4bdb033 (23.12.2026), ohne Oberfläche; Adressen sind durch 0.0.0.0 ersetzt. vibeFab rechnet damit seine eigenen Bilder: 3D-Ablauf, Blender-Form,
Rest vom Brett. So hängen die Bilder nicht daran, welche Fassung von vibemill gerade auf dem Server läuft (22.12.2026: neue Aufträge bekamen kein Blender-Bild, weil dort eine ältere
lief). Seit dem 25.12.2026 läuft damit auch der Fräsdienst selbst (`werkstatt_motor.py`); Fräser, Spannmittel, Platten und Regeln liest er aus einem Ordner daneben (`VIBEMILL_STAMM`), das `daten/` hier ist nur ein Beispiel.

Seit dem 23.12.2026 kommt von dort nichts Neues mehr: Der Fräsdienst gehört vibeFab. Eigene Änderungen (mit „vibeFab 23.12.“ im Text): `hoehenkarte.uebernehmen`, `ohne_loecher`, Löcher und Linien lassen die Höhenkarte gelten, `/api/opferplatte/gerechnet`, `pfade.STAMM`, `mappe.hinein` (ein Auftragsordner, der einem anderen Nutzer gehört). Nach jeder Änderung `test_cam_zeit.py`, `test_rest.py` und `test_bilder.py` laufen lassen.

`markdown/` ist das Python-Paket Markdown (BSD-Lizenz, liegt bei). Damit kann vibeFab einen Job-Ordner selbst abschließen (`vibemill/bereit.py`): `werkstatt_verlegen.py` legt so eine neue
Fassung an, wenn ein Auftrag an eine andere Stelle im Brett kommt.
