"""The sacrificial plate lies elsewhere than planned: what does the job page say, what does not start, and what is in the sheets after "adjust job"? (werkstatt_stifte; example: a tile where the plate lay 3.5 mm further forward.) Whether everything ends up in the board where it should is checked by test_stifte_lagen.py. Own small NAS; the completion and the upload are simulated. pytest.sh test_stifte.py"""
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path
sys.path.insert(0, os.environ['VIBE_WORK'])
import werkstatt_ablage as ABLAGE
import werkstatt_eingang as E
import werkstatt_fraese as F
import werkstatt_opferstueck as OP
import werkstatt_stelle as ST
import werkstatt_stifte as SF
gemessen_ = OP.lage_alt
OP.lage_alt = lambda x: False          # (in this test it is measured; what happens when it is not is at the very bottom)

schlecht = 0


def ist(name, ok, *mehr):
    global schlecht
    schlecht += not ok
    print('ok    ' if ok else 'FEHLER', name, *([] if ok else [str(m)[:900] for m in mehr]), flush=True)


t = Path(tempfile.mkdtemp())
F.V.NAS = ST.V.NAS = t
os.environ['VIBEMILL_NAS'] = os.environ['VIBE_NAS'] = str(t)
ABLAGE.werkstatt('stifte_angaben.json').unlink(missing_ok=True)
o, mk = t / 'Projects' / 'Relief' / 'fraesen' / 'kachel-v1', t / 'CNC' / '_bereit' / 'Relief' / 'makera'
o.mkdir(parents=True)
mk.mkdir(parents=True)
n = o.with_name('kachel-v2')
# this is how it is for the real tile: for the back the board is pushed against A1, A2 (right) and A3 (rear), for the front it is pinned onto P1 to P4
P = dict(P1=(15.0, 18.0), P2=(229.0, 37.0), P3=(10.0, 160.0), P4=(222.0, 172.0), A1=(276.0, 40.0), A2=(276.0, 135.0), A3=(100.0, 187.0))
E0, B = (-26.0, -15.0), 200.0
U, T, V1, V2, L = '01_rueckseite_loecher.nc', '02_rueckseite_taschen.nc', '04_vorne_schruppen.nc', '05_vorne_kante.nc', '06_stiftloch_p3_tiefer.nc'
kopf = ['(Probe Y-99)', 'G21', 'G90', 'G54', 'T1 M6', 'M3 S10000', 'G53 G0 X-300 Y-200', 'G0 Z5']
weg = lambda x0, y0, x1, y1, z: ['G0 X%.1f Y%.1f' % (x0, y0), 'G1 Z%.1f F200' % z, 'G1 X%.1f Y%.1f F900' % (x1, y1), 'G0 Z5']
m = dict(id='_bereit/Relief', titel='Relief – Kachel', erstellt='23.12.2026 02:00', bits=[dict(t=1, name='x', d=4.0)])


def bau(kante=-10.0, unten=(), vorne=(), p3=10.5, warten=False):
    """kante: how far forward the last job travels (-10.7 is the end of the mill)"""
    shutil.rmtree(n, ignore_errors=True)
    (o / 'VERALTET.md').unlink(missing_ok=True)
    z = list(kopf)
    for k, (x, y) in P.items():
        if k[0] == 'P':
            z += ['G0 X%.2f Y%.2f' % (x, 2 * E0[1] + B - y), 'G1 Z-%.1f F200' % (p3 if k == 'P3' else 10.5), 'G0 Z5']
    ende = ['M5', 'M30']
    (o / U).write_text('\n'.join(z + list(unten) + ende) + '\n')
    (o / T).write_text('\n'.join(kopf + weg(60, 30, 90, 30, -7) + ende) + '\n')
    (o / V1).write_text('\n'.join(kopf + weg(100, 60, 160, 60, -3) + list(vorne) + ende) + '\n')
    (o / V2).write_text('\n'.join(kopf + weg(100, kante, 160, kante, -3) + ende) + '\n')
    basis = dict(stock=[300, B, 25], stock_ecke=list(E0), origin='Anchor 1, Versatz X 0 / Y 0', antaststelle=[124, 85])
    hinten = dict(basis, aufspannung='A_rueckseite', halten='klebeband')
    vorn = dict(basis, aufspannung='-', halten='klebeband + Passstifte P1–P4 (P3 ragt nur 5 mm)')
    (o / 'einrichten.json').write_text(json.dumps(dict(dateien={U: dict(hinten, z_probe_versatz=[114.9, 87.9], z_bezug=dict(art='oberseite', punkte=[[0, 0], [30, 0]])), T: hinten, V1: vorn, V2: vorn})))
    (o / 'EINRICHTEN.md').write_text('# Relief – Kachel · Birke\n\nText\n')
    legt(o)
    if warten:
        m['jobs'].insert(2, dict(datei='03_vorne_planen.nc', nr=3, ausstehend=True))
        e = json.loads((o / 'einrichten.json').read_text())
        e['dateien']['03_vorne_planen.nc'] = dict(ausstehend=True)          # (this is how empty it looks for the real tile)
        e.update(stock=[300, B, 25], stock_ecke=list(E0))
        for w in (o, mk.parent):
            (w / 'einrichten.json').write_text(json.dumps(e))


def legt(ordner, lief=()):
    """the job on the mill as it stands after completion. lief: {file: when}"""
    shutil.rmtree(mk.parent)
    mk.mkdir(parents=True)
    for f in ordner.glob('*.nc'):
        shutil.copyfile(f, mk / f.name)
    shutil.copyfile(ordner / 'einrichten.json', mk.parent / 'einrichten.json')
    q = r'\\WERKSERVER\Documents\Projects\Relief\fraesen' + '\\' + ordner.name
    (mk.parent / 'auftrag.json').write_text(json.dumps(dict(quelle=q, erstellt=m['erstellt'], dateien=[])))
    m.update(quelle=q, fassung=dict(nr=int(ordner.name[-1]), quelle=q), jobs=[dict(datei=d, nr=int(d[:2]), gefraest=dict(zeit=dict(lief)[d], aktuell=True) if d in dict(lief) else None) for d in (U, T, V1, V2)])
    SF._merk.clear()


FRUEH, SPAET = '2026-12-15 09:00', '2026-12-23 09:00'          # (before and after the plate was re-screwed)
geschraubt = time.mktime(time.strptime('2026-12-22 14:34', '%Y-%m-%d %H:%M'))


def platte(dy, p3=11):
    e = [-14.85, -14.9 + dy]
    return dict(id='p', nr='OP1', name='MDF', material='MDF', ecke=e, lagen=[[0, -14.85, -14.9]] + ([[geschraubt, *e]] if dy else []),
                form=dict(form='platte', l=305, b=214, h=18, umriss=[], merkmale=[dict(art='loch', x=x + 14.85, y=y + 14.9, d=4, tiefe=p3 if k == 'P3' else 11, text=k, seite='oben', ecke='') for k, (x, y) in P.items()]))


liegt, geladen, mappen = [platte(0)], [], [m]
OP._mappen, OP.aktiv = lambda: mappen, lambda: liegt[0]
F._leise = lambda w, *r: dict(lauf={}) if w == '/api/status' else mappen if w == '/api/mappen' else (r[1] if len(r) > 1 else None)
SF.AB.bereit = lambda ziel: dict(fehlt=[], gebaut=[m['id']], hinweise=[])
SF.AB.laden = lambda mid, jetzt=False: geladen.append((mid, jetzt))


def passe():
    SF.tat('anpassen', dict(mappe=m['id']))
    for _ in range(100):
        if SF._lauf[m['id']]['z'] != 'laeuft':
            break
        time.sleep(.05)
    return SF._lauf[m['id']]


def nah(a, b):
    return all(abs(p - q) < .01 for p, q in zip(a, b)) and len(a) == len(b)


blatt = lambda ordner, d: json.loads((ordner / 'einrichten.json').read_text())['dateien'][d]
bau()
ist('liegt die Platte wie geplant: nichts', SF.befund(m) is None and SF.kurz(m) is None and not any(SF.nein(m, d) for d in (U, T, V1, V2)) and E._stifte(m) == '')

# ---- the tile case: at the front the milling area is not enough to shift along (the last job travels to -10)
liegt[0] = platte(-3.5)
SF._merk.clear()
k = SF.kurz(m)
ist('zuerst sagt die Karte nur, was los ist: der Weg wird noch gesucht', k['rechnet'] and k['titel'] == '02 Rückseite Taschen käme 3,5 mm daneben' and k['text'].startswith('OP1 liegt 3,5 mm weiter vorn als geplant.'), k)
b = SF.befund(m)
ist('die Löcher bleiben, wo die Maschine sie bohrt, 02 wandert mit, die Vorderseite bleibt', b['was'] == 'anpassen' and set(b['schieb']) == {U, T} and nah(b['schieb'][U][0], (0, -3.5)) and nah(b['schieb'][U][1], (0, 0)) and nah(b['schieb'][T][1], (0, -3.5)), b.get('schieb'))
k = SF.kurz(m, True)
ist('die Karte: was, warum, und dass vorn alles passt', k['titel'] == '02 Rückseite Taschen käme 3,5 mm daneben' and k['text'] == 'OP1 liegt 3,5 mm weiter vorn als geplant. Dein Brett liegt an ihren Stiften an und wandert mit. Was auf den Stiften steckt, passt.', k)
ist('01 und 02 warten darauf, die Vorderseite nicht', 'daneben' in SF.nein(m, T) and SF.nein(m, U) and not SF.nein(m, V1), SF.nein(m, T))
ist('und der Knopf dafür steht gleich beim Start', SF.hilfe(m, T) == [dict(was='anpassen', text='Auftrag anpassen')] and not SF.hilfe(m, V1), SF.hilfe(m, T))
SF._lauf[m['id']] = dict(z='laeuft', schritt='Prüft die Dateien', t=time.time())
ist('solange angepasst wird, wartet der Start und sagt, wie weit es ist', SF.beim_start(m['id']) == (dict(text='Passt den Auftrag an', klein='Prüft die Dateien'), ''), SF.beim_start(m['id']))
SF._lauf[m['id']] = dict(z='fehler', fehler='Das ging nicht.', t=time.time(), ende=time.time())
ist('ging es schief, sagt er das', SF.beim_start(m['id']) == (None, 'Das ging nicht.'), SF.beim_start(m['id']))
SF._lauf.pop(m['id'])
ist('sonst sagt er nichts dazu', SF.beim_start(m['id']) == (None, ''))
q = SF.sperre(m, T)
ist('beim Start: worum es geht, warum, und der Knopf', q and q['titel'] == '02 Rückseite Taschen käme 3,5 mm daneben' and q['text'].startswith('OP1 liegt 3,5 mm') and [h['was'] for h in q['hilfe']] == ['anpassen'] and SF.sperre(m, V1) is None, q)
ist('auch am Eingang steht der eine Satz', E._stifte(m) == '02 Rückseite Taschen käme 3,5 mm daneben.', E._stifte(m))
r = passe()
ist('es entsteht eine neue Fassung', r['z'] == 'fertig' and n.is_dir() and geladen == [(m['id'], False)], r)
u, w = blatt(n, U), blatt(n, T)
ist('01: derselbe Nullpunkt, aber das Brett liegt 3,5 mm weiter vorn', u['origin'] == 'Anchor 1, Versatz X 0 / Y 0' and u['stock_ecke'] == [-26.0, -18.5], u)
ist('angetastet wird an derselben Stelle des Bretts', u['antaststelle'] == [124.0, 81.5] and u['z_probe_versatz'] == [114.9, 84.4] and u['z_bezug']['punkte'] == [[0.0, -3.5], [30.0, -3.5]], u)
ist('02: der Nullpunkt wandert mit dem Brett', w['origin'] == 'Anchor 1, Versatz X 0 / Y -3.5' and w['stock_ecke'] == [-26, -15] and w['antaststelle'] == [124, 85], w)
ist('alles andere ist unverändert, die Programme Byte für Byte', blatt(n, V1) == blatt(o, V1) and blatt(n, V2) == blatt(o, V2) and all((n / d).read_bytes() == (o / d).read_bytes() for d in (U, T, V1, V2)))
ist('die alte sagt, welche gilt, die Anleitung sagt, was anders ist', 'kachel-v2' in (o / 'VERALTET.md').read_text(encoding='utf-8') and 'Mitgewandert: 01 Rückseite Löcher und 02 Rückseite Taschen' in (n / 'EINRICHTEN.md').read_text(encoding='utf-8'), (n / 'EINRICHTEN.md').read_text(encoding='utf-8'))
legt(n)
ist('danach ist Ruhe', SF.befund(m) is None, SF.befund(m))
ist('und das Blatt sagt, woran er das Brett anlegt', next(q for q in OP.anlage(liegt[0], m['id']) if U in q['dateien'])['wo'] == 'Rechts an A1 und A2, hinten an A3', OP.anlage(liegt[0], m['id'])[0])
legt(n, {U: SPAET, T: SPAET})
ist('auch wenn 01 und 02 dann gelaufen sind', SF.befund(m) is None, SF.befund(m))

# ---- if the milling area is enough, everything simply shifts along: in the board it stays exactly as planned and checked
bau(kante=-6.0)
b = SF.befund(m)
ist('alles, was noch kommt, wandert mit seinem Brett', b['was'] == 'anpassen' and set(b['schieb']) == {U, T, V1, V2} and all(nah(q, (0, -3.5)) and nah(p, (0, -3.5)) for q, p in b['schieb'].values()), b.get('schieb'))
bau(kante=-6.0, warten=True)
b = SF.befund(m)
ist('nur nicht, wenn ein Job der Vorderseite erst nach der Messung entsteht: der schreibt sein Blatt für den geplanten Platz', set(b['schieb']) == {U, T} and set(b['kommt']) == {U, T}, b.get('schieb'), b.get('kommt'))
legt(o, {V1: SPAET})
ist('was er ausgelassen hat, zählt nicht mehr mit', set((SF.befund(m) or {}).get('kommt') or {}) == set(), SF.befund(m))

# ---- 01 and 02 have already run
bau()
legt(o, {U: SPAET, T: SPAET})
ist('nach dem Umschrauben: alles gut', SF.befund(m) is None, SF.befund(m))
bau(kante=-6.0)
legt(o, {U: FRUEH, T: FRUEH, V1: FRUEH})
b, k = SF.befund(m), SF.kurz(m, True)
ist('davor (Kachel 3): der eine offene Job wandert mit', b and b['was'] == 'anpassen' and set(b['kommt']) == {V2} and nah(b['schieb'][V2][1], (0, -3.5)), b)
ist('und was schon lief, wandert mit: Er könnte es noch einmal starten', b and set(b['schieb']) >= {U, T, V1, V2} and all(nah(v, (0, -3.5)) for v, _ in b['schieb'].values()), b and b['schieb'])
ist('noch einmal gestartet wäre es daneben, und der Start sagt es', 'daneben' in SF.nein(m, V1) and SF.hilfe(m, V1), SF.nein(m, V1))
ist('und die Karte sagt, warum', k['titel'] == '05 Vorne Kante käme 3,5 mm daneben' and k['text'] == 'OP1 liegt 3,5 mm weiter vorn als geplant. Als die Löcher ins Brett kamen, lag sie noch woanders.', k)
bau()
legt(o, {U: FRUEH, T: FRUEH, V1: FRUEH})
k = SF.kurz(m, True)
ist('käme die Fräse dort nicht hin: er schiebt die Platte zurück', k['was'] == 'platte' and k['text'].endswith('Schraub OP1 los, schieb sie 3,5 mm nach hinten und miss ihre Lage neu.'), k)
ist('und der Start sagt dasselbe', SF.nein(m, V2).endswith('Schraub OP1 los, schieb sie 3,5 mm nach hinten und miss ihre Lage neu.'), SF.nein(m, V2))
try:
    SF.tat('anpassen', dict(mappe=m['id']))
    ist('dann passt vibeFab nichts an', False)
except ValueError as e:
    ist('dann passt vibeFab nichts an', 'Schraub OP1 los' in str(e), e)
liegt[0]['lagen'] = [[geschraubt, -14.85, -18.4]]
SF._merk.clear()
k = SF.kurz(m, True)
ist('weiß niemand, wo sie damals lag, wird er gefragt', k['was'] == 'frage' and k['titel'] == 'Lag OP1 schon so, als 01 Rückseite Löcher gefräst wurde?' and k['sperrt'] == [V2] and k['frage']['datei'] == U, k)
SF.tat('lag', dict(mappe=m['id'], datei=U, wort='jetzt'))
ist('„Ja“: dann ist alles gut', SF.befund(m) is None, SF.befund(m))
ABLAGE.werkstatt('stifte_angaben.json').unlink()

# ---- when the holes must not shift (the board lies free, only the pins have moved)
A = {k: P.pop(k) for k in ('A1', 'A2', 'A3')}
liegt[0] = platte(-3.5)
bau()
b = SF.befund(m)
ist('ohne Anschlag wandern nur die Löcher, von unten gesehen nach hinten', b['was'] == 'anpassen' and set(b['schieb']) == {U} and nah(b['schieb'][U][0], (0, 0)) and nah(b['schieb'][U][1], (0, 3.5)), b.get('schieb'))
bau(unten=weg(100, 60, 140, 60, -2))
ist('der Bohrjob macht noch mehr: dann nicht', SF.befund(m)['was'] == 'platte' and 'macht noch mehr' in SF.befund(m)['nein'], SF.befund(m))
bau(vorne=weg(5, 13, 30, 13, -14))
ist('von oben wird genau dort tief gefräst: dann nicht', SF.befund(m)['was'] == 'platte' and 'zu viel Holz' in SF.befund(m)['nein'], SF.befund(m))
bau(vorne=weg(5, 13, 30, 13, -10))
ist('bleibt genug Holz stehen, geht es', SF.befund(m)['was'] == 'anpassen', SF.befund(m))
P.update(A)

# ---- a job for the sacrificial plate itself: pin hole P3 deeper, planned when it still lay at the rear
liegt[0] = platte(-3.5)
opfer = dict(id='_bereit/Opferplatte_1_planen', titel='Opferplatte 1 planen', projekt='Carvera_Opferplatte', erstellt='19.12.2026 12:21', bits=m['bits'], jobs=[dict(datei=L, nr=6)])
om = t / 'CNC' / '_bereit' / 'Opferplatte_1_planen' / 'makera'
om.mkdir(parents=True)
(om / L).write_text('\n'.join(kopf + ['G0 X10 Y160', 'G1 Z-15 F200', 'G0 Z5', 'M5', 'M30']) + '\n')
seite = dict(stock=[305, 214, 18], stock_ecke=[-14.85, -14.9], origin='Anchor 1, Versatz X 0 / Y 0', antaststelle=[126, 88])
(om.parent / 'einrichten.json').write_text(json.dumps(dict(dateien={L: seite})))
b = SF.befund(opfer)
ist('das Loch käme 3,5 mm daneben', b and b['was'] == 'anpassen' and nah(b['schieb'][L][1], (0, -3.5)) and SF.kurz(opfer, True)['titel'] == '06 Stiftloch P3 tiefer käme 3,5 mm daneben', b, SF.kurz(opfer, True))
v = SF.verschiebe(dict(dateien={L: seite}), b)
ist('angepasst bohrt es genau in P3', v['dateien'][L]['origin'] == 'Anchor 1, Versatz X 0 / Y -3.5' and v['dateien'][L]['stock_ecke'] == [-14.85, -14.9], v)
(om.parent / 'einrichten.json').write_text(json.dumps(v))
ist('dann ist auch da Ruhe', SF.befund(opfer) is None, SF.befund(opfer))

# ---- a pin sticks out further than the hole in the board is deep (P3 of the tile: there the relief is so deep that only 5.5 mm remain)
bau(p3=5.5)
mappen.append(opfer)
a = SF.lang(m)
ist('es fällt auf, bevor er wendet', a and a['titel'] == 'P3 ragt zu weit heraus' and '9 mm aus OP1 heraus' in a['text'] and 'nur für 5,5 mm Platz' in a['text'], a)
ist('mit dem Job, der das Loch tiefer macht', a['job'] and a['job']['mappe'] == opfer['id'] and a['job']['datei'] == L and a['job']['name'] == '06 Stiftloch P3 tiefer', a)
q = SF.sperre(m, V1)
ist('beim Start führt ein Knopf zu ihm', q and q['titel'] == 'P3 ragt zu weit heraus' and [(h['was'], h['text'], h['mappe'], h['datei']) for h in q['hilfe']] == [('job', '06 Stiftloch P3 tiefer', opfer['id'], L)], q)
ist('gesperrt sind nur die Jobs, die auf dem Stift liegen', a['sperrt'] == [V1, V2] and 'ragt zu weit' in SF.nein(m, V1) and 'ragt zu weit' not in SF.nein(m, U), a['sperrt'], SF.nein(m, U))
liegt[0] = platte(-3.5, 15)
ist('ist es tiefer, ist es gut', SF.lang(m) is None, SF.lang(m))
# ---- number gaps from earlier (a tile jumps from 05 to 09): the new version adopts them as intended, otherwise vibemill does not accept it
import werkstatt_abschluss as AB
l = t / 'luecke'
l.mkdir()
for q in ('01_a.nc', '02_b.nc', '05_c.nc', '09_d.nc', '10_EXTERN_kleben.md', '12_e.nc'):
    (l / q).write_text('x')
d = AB.luecken(l, dict(dateien={'03_kommt.nc': dict(ausstehend=True)}, luecken={'11': 'Handschritt'}))
ist('alte Lücken werden erklärt, was da ist oder schon erklärt war, bleibt', set(d['luecken']) == {'04', '06-08', '11'} and d['luecken']['11'] == 'Handschritt' and AB.luecken(l, d) == d, d)
sys.path.insert(0, os.environ.get('VIBEMILL_CODE') or '/vibemill')
from vibemill import extern as VX
VP = lambda d: set(VX.luecken(d)[0]) if not VX.luecken(d)[1] else VX.luecken(d)[1]
ist('und vibemill versteht sie so', VP(d) == set([4, 6, 7, 8, 11]), VP(d))
lang = 'Jobs 06–08 fehlen in der Nummernfolge (keine .nc, kein EXTERN, kein Platzhalter). Fehlt da wirklich etwas: nachholen. Ist die Lücke Absicht, in einrichten.json erklären, sonst warnt vibemill an der Fräse: "luecken": {"06-08": "Grund"}'
ist('eine Ablehnung wird nie mitten im Wort abgeschnitten', AB.knapp(lang).endswith(('.', '…')) and len(AB.knapp(lang)) <= 202 and AB.knapp('Kurz.') == 'Kurz.', AB.knapp(lang))
# ---- unscrewed and not measured (a shift of 3.5 mm guessed from a photo ended up in a job's sheet, in the inventory and on the "adjust job" button of two jobs)
OP.lage_alt = lambda x: True
for m_ in mappen:
    k_ = SF.kurz(m_, True)
    if k_ and k_['was'] == 'messen':
        break
ist('ungemessen: kein „käme 3,5 mm daneben“, sondern erst messen', k_ and k_['was'] == 'messen' and k_['titel'] == 'Miss erst, wo OP1 liegt' and k_['sperrt'], k_)
d_ = k_['sperrt'][0]
ist('ein Knopf, der dorthin führt', [h['was'] for h in SF.hilfe(m_, d_)] == ['lage'] and SF.sperre(m_, d_)['hilfe'][0]['text'] == 'Lage messen', SF.sperre(m_, d_))
try:
    SF.tat('anpassen', dict(mappe=m_['id']))
    ist('anpassen lässt es sich so nicht', False)
except (ValueError, LookupError, RuntimeError) as e_:
    ist('anpassen lässt es sich so nicht: ' + str(e_)[:80], True)
import werkstatt_tiefe as TI
TI.ab = lambda: 1000.0
ist('was ein Blatt behauptet, ist keine Messung', gemessen_(dict(gelernt={'a|b.nc': '2026-12-23 00:22'}, lage_t=0)) and not gemessen_(dict(lage_t=2000)) and gemessen_(dict(lage_t=500)))
print('ALLES GUT' if not schlecht else '%d FEHLER' % schlecht)
os._exit(1 if schlecht else 0)
