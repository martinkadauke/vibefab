"""Texts from file names, controls and Home Assistant appear as proper German: umlauts and capitalized nouns (for example "Laeuft, Druck", "A Stiftlöcher in die platte"). Read-only. pytest.sh test_worte.py"""
import os
import sys

sys.path[:0] = [os.environ['VIBE_WORK'], os.path.dirname(os.path.abspath(__file__))]
import werkstatt_fraese as F
import werkstatt_worte as W


def ist(name, a, b=True):
    if a != b:
        raise SystemExit('FEHLER %s:\n  %r\n  statt\n  %r' % (name, a, b))
    print('ok', name, flush=True)


for a, b in dict([('Laeuft, Tuer offen, Duese heiss, Stoerung, ueber, fuer, geoeffnet, Lueftung haelt, laedt, Kuehlung, Fuellen, zurueck', 'Läuft, Tür offen, Düse heiß, Störung, über, für, geöffnet, Lüftung hält, lädt, Kühlung, Füllen, zurück'),
                  ('neue blaue graue Steuerung, teuer, aktuell, manuell, zuerst, Dauer, Queue, Michael, soeben, Feuer, bauen, Statue, Aerosol, genau, Quelle, zuende', None), ('Strassenrinnen gross weiss schliessen Fuesse ausserhalb Stoss gemaess', 'Straßenrinnen groß weiß schließen Füße außerhalb Stoß gemäß'),
                  ('Schloss, Wasser, Messer, Fluss, Klasse, Masse, Reissig, Fussel, geschlossen, Interesse, passt', None), ('Muell Fuellstand Huelle Tuelle, Oel, Oeffnung, Aenderung, Uebergang', 'Müll Füllstand Hülle Tülle, Öl, Öffnung, Änderung, Übergang')]).items():
    ist(a[:40] + ' …', W.umlaute(a), b or a)
ist('Kachel Abluft', [W.aus_ha(x) for x in ('Laeuft, Druck (PETG, Nachlauf 30 min)', 'Nachlauf, noch 12 min', 'Aus', 'Tuer offen, wartet', None)], ['Läuft', 'Nachlauf, noch 12 min', 'Aus', 'Tür offen, wartet', ''])
JOBS = {'01_B_unterseite_taschen_kanal.nc': 'B Unterseite Taschen Kanal', '02_B_unterseite_rundung.nc': 'B Unterseite Rundung', '03_B_widmung.nc': 'B Widmung', '04_A_stiftloecher_in_die_platte.nc': 'A Stiftlöcher in die Platte', '05_A_oben_planen_schruppen.nc': 'A Oben planen schruppen',
        '08_A_schraubloecher.nc': 'A Schraublöcher', '09_A_kante_freischneiden.nc': 'A Kante freischneiden', '05_vorne_strassenrinnen.nc': 'Vorne Straßenrinnen', '06_vorne_tuerme_weg.nc': 'Vorne Türme weg', '01_rueckseite_stiftloecher.nc': 'Rückseite Stiftlöcher',
        '02_nordwand_boden.nc': 'Nordwand Boden', '01b_kreuz_a.nc': 'Kreuz a', '01_tuerme_und_kreuz.nc': 'Türme und Kreuz', '07_EXTERN_schrift_lasern.nc': 'Schrift lasern', '08_T3_feinschlichten_1.nc': 'T3 feinschlichten 1', '03_seite_schrauben.nc': 'Seite Schrauben',
        '04_kanten_fasen.nc': 'Kanten fasen', '05_platte_abdecken.nc': 'Platte abdecken', '06_vorne_restschruppen.nc': 'Vorne restschruppen', '07_turm3_nachbohren.nc': 'Turm3 nachbohren', '02_vorne_fuesse_schraeg.nc': 'Vorne Füße schräg', '01_isolieren.nc': 'Isolieren', '09_stifte_abtrennen_unten_rest.nc': 'Stifte abtrennen unten Rest'}
for d, n in JOBS.items():
    ist(d, F.jobname(d), n)
# ---------------------------------------------------------------- manual tasks are a request to the user, never a telegram ("Düse säubern") and never worded as if the app did them
import re
import werkstatt_lage as L
import werkstatt_trocknen as T
import werkstatt_x2d_codes as X
TUN = re.compile(r'(?:säubern|reinigen|putzen|ansehen|nachsehen|prüfen|einlegen|auflegen|einsetzen|aufsetzen|einstecken|abschneiden|herausziehen|ziehen|öffnen|schließen|wegräumen|räumen|leeren|tauschen|wechseln|'
                 r'einschalten|ausschalten|starten|entsperren|löschen|laden|slicen|drehen|legen|nehmen|abdecken|tippen|wählen|kleben|spannen|abkühlen lassen|beenden|bestätigen|hingehen|umbenennen)(?=$|[.,!?:]| und | oder )', re.I)
sagt = [x[1] for x in (*X.WEG.values(), *X.FEHLER.values())] + [x[3] for x in X.HMS] + [x[1] for x in L.STOPP.values()] + [z for l in T.SCHRITTE.values() for z in l]
ist('jeder Handgriff an Drucker und Fräse ist eine Bitte (%d Sätze)' % len(sagt), [x for x in sagt if TUN.search(x) and not re.search(r'kann er nicht', x)], [])
for a, b in (('Brett liegen lassen, weiter mit der nächsten Datei.', 'Lass das Brett liegen, weiter mit der nächsten Datei.'), ('Brett abnehmen, alle alten Stifte herausziehen, Platte absaugen. Dann 04.', 'Nimm das Brett ab, zieh alle alten Stifte heraus, saug die Platte ab. Dann 04.'),
             ('Kachel NICHT abnehmen; Zange auf 1/8″', 'Nimm die Kachel NICHT ab; Zange auf 1/8″'), ('Brett abnehmen und wenden (Stifte P1–P4, alle 4 × 20); 03 kommt nach 01.', 'Nimm das Brett ab und wende es (Stifte P1–P4, alle 4 × 20); 03 kommt nach 01.'),
             ('Brett um die lange Kante wenden (Loch nach hinten rechts), neues Klebeband.', 'Wende das Brett um die lange Kante (Loch nach hinten rechts), neues Klebeband.'), ('Werkstück nicht bewegen. Kreuz A sichtbar?', 'Beweg das Werkstück nicht. Kreuz A sichtbar?'),
             ('Brett wenden, neues Klebeband, aufsetzen. Dann 05.', 'Wende das Brett, neues Klebeband, setz es auf. Dann 05.'),
             ('Teile mit dem Cutter heraustrennen (Krepp langsam vom Holz abziehen).', 'Trenn die Teile mit dem Cutter heraus (Zieh den Krepp langsam vom Holz ab).'), ('Reststück abnehmen und wieder auflegen', 'Nimm das Reststück ab und leg es wieder auf'), ('Bitte absaugen', 'Saug bitte ab'), ('Das Kupfer ist in Inseln getrennt. Prüfen: kein Kupferfaden zwischen den Bahnen.', 'Das Kupfer ist in Inseln getrennt. Prüf: kein Kupferfaden zwischen den Bahnen.'),
             ('Taster einsetzen lassen, dann 02 Referenz antasten.', None), ('Zwei Stifte in die neuen Löcher.', None), ('Das Brett liegt noch, lass es so liegen', None), ('Alle kleinen Löcher sind durch.', None), ('', None)):
    ist('Bitte: ' + (a[:44] or 'nichts'), W.bitte(a), a if b is None else b)
import importlib
fehlt = [n + '.' + k for n, ks in dict(bestand=['SYSTEM'], cam=['SYSTEM'], opferstueck=['SYSTEM'], werkstueck=['SYSTEM'], plan=['SYSTEM'], einkauf=['SYSTEM_FERTIG'], slicer=['SAGEN'], druckfertig=['SAGEN']).items()
         for k in ks if W.HAND not in getattr(importlib.import_module('werkstatt_' + n), k)]
ist('jeder Auftrag an Claude sagt ihm, dass er keine Hände hat', fehlt, [])
# the cutter for the next job: in the app a piece in the color of its box, written out on the lock screen
import werkstatt_fraeser as FR
import werkstatt_meldungen as M
import werkstatt_push as PU
s = 'Als Nächstes: 09 A Kante' + M._mit(dict(wz=dict(T=1, art='fraeser', name='Spiral-O 3,175 × 25', lang='Spiral-O 3,175 × 25 (Nichtmetall)', dose='gelb', farbe='#e9b90c', wort='gelbe Dose', id='spiral_o_3175x25')))
ist('in der App mit Farbe', FR.AUF in s, True)
ist('auf dem Sperrbildschirm in Worten', PU.nachricht(dict(text=s))['text'], 'Als Nächstes: 09 A Kante mit T1 Spiral-O 3,175 × 25, gelbe Dose')
print('ALLES GUT', flush=True)
os._exit(0)
