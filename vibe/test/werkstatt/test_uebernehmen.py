"""A foreign project becomes one's own, without an agent; its print files open like a print in the archive. CAD=1 pytest.sh test_uebernehmen.py"""
import json
import os
import struct
import sys
import tempfile
import time
import zlib
from pathlib import Path

sys.path.insert(0, os.environ['VIBE_WORK'])
sys.argv = sys.argv[:1]
import cad_history as cad
import projects as P
import werkstatt_ablage as ABLAGE
import werkstatt_archiv as A
import werkstatt_ganzbild as G
import werkstatt_projekte as PJ
import werkstatt_selbst as S
import werkstatt_uebernehmen as U
import werkstatt_vibemill as V


def ist(name, a, b=True):
    if a != b:
        raise SystemExit('FEHLER %s: %r statt %r' % (name, a, b))
    print('ok', name, flush=True)


def quader(f, x, y, z):
    e = [(i & 1 and x, i >> 1 & 1 and y, i >> 2 & 1 and z) for i in range(8)]
    d = [(0, 2, 3), (0, 3, 1), (4, 5, 7), (4, 7, 6), (0, 1, 5), (0, 5, 4), (2, 6, 7), (2, 7, 3), (0, 4, 6), (0, 6, 2), (1, 3, 7), (1, 7, 5)]
    f.write_bytes(b'\0' * 80 + struct.pack('<I', len(d)) + b''.join(struct.pack('<12fH', 0, 0, 0, *e[a], *e[b], *e[c], 0) for a, b, c in d))


NAS = Path(tempfile.mkdtemp())
V.NAS = ABLAGE.NAS = NAS
o = NAS / 'Projects' / 'Kleine_Kiste'
(o / 'modell').mkdir(parents=True)
(o / 'cad').mkdir()
(o / 'cad' / 'kiste.py').write_text('LANG = 40\n', encoding='utf-8')
quader(o / 'modell' / 'kasten.stl', 40, 20, 10)
quader(o / 'modell' / 'fuss.stl', 5, 5, 5)
(o / 'modell' / 'modell.json').write_text(json.dumps(dict(name='Kiste', teile=[dict(datei='kasten.stl', name='Kasten', stoff='Eiche'), dict(datei='fuss.stl', name='Fuß links', stoff='TPU', farbe='#112233', ort=[1, 2, -5]),
                                                                              dict(datei='fuss.stl', name='Fuß rechts', stoff='TPU', farbe='#112233', dreh=[0, 0, 90], ort=[30, 0, -5])])), encoding='utf-8')
ist('das Original zählt', G.modell('Kleine_Kiste').name, 'modell.json')
p = U.uebernehmen('Kleine_Kiste')
with P.database() as db:
    rid, doc = cad.rev(db, p)
    t = doc['parts']
    netz = json.loads(zlib.decompress(db.execute('SELECT payload FROM cad_asset WHERE hash=?', (t['teil-3']['mesh'],)).fetchone()[0]))
    n = db.execute("SELECT count(*) FROM project_message WHERE project=?", (p,)).fetchone()[0]
    dateien = [r[0] for r in db.execute("SELECT content FROM entry WHERE project=? AND kind='file'", (p,))]
ist('jedes Teil mit Name und Material', [(q['name'], q['manufacturing']['material'], q['manufacturing'].get('color')) for q in t.values()][1:], [('Fuß links', 'TPU', '#112233'), ('Fuß rechts', 'TPU', '#112233')])
if netz:
    xs, ys = [q[0] for q in netz['v']], [q[1] for q in netz['v']]
    ist('jedes an seinem Platz', (min(xs), max(xs), min(ys), max(ys)), (25.0, 30.0, 0.0, 5.0))
ist('kein Agent hat etwas zu tun', n, 0)
ist('womit es gezeichnet wurde, liegt dabei', {'modell.json', 'kiste.py'} <= set(dateien))
ist('es gehört zum selben Ordner', (ABLAGE.ordnername(p), U.zu(p), U.pid('Kleine_Kiste')), ('Kleine_Kiste', 'Kleine_Kiste', p))
ist('noch einmal ändert nichts', U.uebernehmen('Kleine_Kiste'), p)
with P.database() as db:
    ist('es ruht: nichts wird von selbst gerechnet', (U.ruht(p, rid), any(q[0] == p for q in S._projekte(db))), (True, False))
time.sleep(.02)
quader(o / 'modell' / 'fuss.stl', 6, 6, 6)
os.utime(o / 'modell' / 'modell.json')
U.uebernehmen('Kleine_Kiste')
with P.database() as db:
    neu = cad.rev(db, p)[0]
ist('ein neuer Stand auf dem Server wird eine neue Fassung', neu > rid and U.ruht(p, neu))
time.sleep(.02)
os.utime(o / 'modell' / 'modell.json')
U.uebernehmen('Kleine_Kiste')
with P.database() as db:
    ist('neu gelesen und nichts anders: keine Fassung dafür', cad.rev(db, p)[0], neu)
with P.database() as db:
    db.execute('BEGIN IMMEDIATE')
    h, doc = cad.rev(db, p)
    selbst = cad.append(db, p, h, doc, 'Alex', 'etwas geändert', set())
os.utime(o / 'modell' / 'modell.json')
U.uebernehmen('Kleine_Kiste')
with P.database() as db:
    ist('hat er weitergebaut, bleibt seins', cad.rev(db, p)[0], selbst)
    ist('und dann rechnet die App wieder von selbst', any(q[0] == p for q in S._projekte(db)))
# Sand in the pot of the house was in the workbench, but the project's image still showed the old drawing
ist('noch ist die Zeichnung das Modell', G.modell('Kleine_Kiste') == o / 'modell' / 'modell.json')
U._nachziehen()
w = G.modell('Kleine_Kiste')
ist('was in der Werkbank gebaut ist, ist das Modell', (w.name, NAS in w.parents, json.loads(w.read_text(encoding='utf-8'))['werkbank']), ('modell.json', False, selbst))
work = Path(tempfile.mkdtemp())
G.formen(w, work)
ist('mit allen Teilen an ihrem Platz', [(q['name'], q['box']) for q in json.loads((work / 'teile.json').read_text(encoding='utf-8'))][0], ('Kasten', [0, 0, 0, 40, 20, 10]))
ist('und steht als Fassung da', [(q['name'], q['an'], q['teile']) for q in G.modelle('Kleine_Kiste')][0], ('Werkbank', True, 3))
ist('es wird nicht noch einmal übernommen', [q for q in U.offen() if q[0] == 'Kleine_Kiste'], [])
t0 = w.stat().st_mtime_ns
U._nachziehen()
ist('einmal je Fassung', w.stat().st_mtime_ns, t0)
with P.database() as db:
    db.execute('BEGIN IMMEDIATE')
    h, doc = cad.rev(db, p)
    selbst = cad.append(db, p, h, dict(doc, parts={k: v for k, v in doc['parts'].items() if k != 'teil-3'}), 'Alex', 'ein Fuß weg', {'teil-3'})
    db.execute("INSERT INTO project_message(project, nonce, text, state, created) VALUES (?, 'x', 'mehr', 'pending', ?)", (p, time.time()))
U._nachziehen()
ist('solange die Werkbank denkt, bleibt es', w.stat().st_mtime_ns, t0)
with P.database() as db:
    db.execute("DELETE FROM project_message WHERE nonce='x'")
    db.commit()
U._nachziehen()
ist('danach zieht es nach', len(json.loads(w.read_text(encoding='utf-8'))['teile']), 2)
import werkstatt_projekt as PT
ist('Zur Werkbank führt zu den Teilen', PT.werkbank('Kleine_Kiste')['url'], '/p/%s/#vibe=modell' % p)
ist('eine Druckdatei hat immer dieselbe Nummer', A.kennung('Projects/x/druck/a.gcode.3mf'), A.kennung('Projects/x/druck/a.gcode.3mf'))
# ---- several versions: the app suggests one, the user picks another
import zipfile


def fcstd(f, n):
    f.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(f, 'w') as z:
        z.writestr('Document.xml', '<Document><Objects>%s</Objects><ObjectData>%s</ObjectData></Document>' % (''.join('<Object name="T%d" type="Part::Feature"/>' % i for i in range(n)), ''.join(
            '<Object name="T%d"><Properties><Property name="Shape"><Part file="T%d.brp"/></Property></Properties></Object>' % (i, i) for i in range(n))))
        for i in range(n):
            z.writestr('T%d.brp' % i, '')


h = NAS / 'Projects' / 'Bit_Halter' / 'druck'
for i, (v, n) in enumerate((('halter-v1', 23), ('halter-v2', 26), ('halter-v3', 18), ('halter-v3u', 4))):
    fcstd(h / v / ('bit_' + v.replace('-', '_') + '.FCStd'), n)
    os.utime(h / v / ('bit_' + v.replace('-', '_') + '.FCStd'), (1.79e9 + i * 1000,) * 2)
ist('das neueste, das nicht nur ein Nachtrag ist', G.modell('Bit_Halter').parent.name, 'halter-v3')
ist('alle vier stehen zur Wahl, das neueste zuerst', [(x['name'].split()[0], x['teile'], x['an']) for x in G.modelle('Bit_Halter')], [('v3u', 4, False), ('v3', 18, True), ('v2', 26, False), ('v1', 23, False)])
G.waehle('Bit_Halter', 'druck/halter-v1/bit_halter_v1.FCStd')
ist('was er wählt, gilt', [G.modell('Bit_Halter').parent.name, [x['name'].split()[0] for x in G.modelle('Bit_Halter') if x['an']]], ['halter-v1', ['v1']])
try:
    G.waehle('Bit_Halter', '../Kleine_Kiste/modell/modell.json')
    raise SystemExit('FEHLER: eine Datei außerhalb der Liste')
except LookupError:
    ist('nur eine aus der Liste', True)
# Case where only the basement was viewed last, and the floors and roof were disabled folders: 149 of 200 bodies were missing from the image and the project
import xml.etree.ElementTree as ET


FORM = '<Property name="Shape"><Part file="x.brp"/></Property>'


def doc_(ordner, aus):
    """ordner: {folder: [what is in it]}, aus: what is switched off -> f(name): does it belong?"""
    alle = [*ordner, *{n for l in ordner.values() for n in l if n not in ordner}, 'frei']
    d = '<Document><Objects>%s</Objects><ObjectData>%s</ObjectData></Document>' % (''.join('<Object type="%s" name="%s"/>' % ('App::DocumentObjectGroup' if n in ordner else 'Part::Feature', n) for n in alle), ''.join(
        '<Object name="%s"><Properties><Property name="Label"><String value="%s"/></Property>%s</Properties></Object>' % (n, n, '<Property name="Group"><LinkList>%s</LinkList></Property>' % ''.join('<Link value="%s"/>' % c for c in ordner[n]) if n in ordner else FORM) for n in alle))
    g = '<Document>%s</Document>' % ''.join('<ViewProvider name="%s"><Properties><Property name="Visibility"><Bool value="%s"/></Property></Properties></ViewProvider>' % (n, 'false' if n in aus else 'true') for n in alle)
    return G._sichtbare(ET.fromstring(d), ET.fromstring(g))


f = doc_(dict(UG=['UG.Wand'], OG=['OG.Bad', 'OG.Dach'], **{'OG.Bad': ['OG.Bad.Wand']}), {'OG', 'OG.Bad', 'OG.Bad.Wand', 'OG.Dach'})
ist('ein ausgeschaltetes Stockwerk gehört zum Haus', all(f(n) for n in ('UG.Wand', 'OG.Bad.Wand', 'OG.Dach')))
f = doc_(dict(Teile=['A', 'Werkzeug']), {'Werkzeug', 'frei'})
ist('ein einzelner ausgeschalteter Körper nicht', (f('A'), f('Werkzeug'), f('frei')) == (True, False, False))
f = doc_({'Testringe': ['T'], 'Schnittansicht': ['S']}, {'Testringe', 'T', 'Schnittansicht', 'S'})
ist('Proben und Schnitte auch nicht', not f('T') and not f('S'))
# Window hook case: assembly, three thicknesses, gap gauge and the printer bed were all in one image
f = doc_({'Montage (Annahme: Spalt 4.2 mm)': ['Haken'], 'Varianten (Laschendicke)': ['t25'], 'Spaltlehre': ['Lehre'], 'Druckplatte (X2D)': ['Bett']}, set())
ist('eine Datei, vier Ansichten: das Zusammengebaute zählt', [f(n) for n in ('Haken', 't25', 'Lehre', 'Bett', 'frei')], [True, False, False, False, True])
f = doc_({'Umgebung_Schema': ['U'], 'Einbau_Variante_A': ['A'], 'Bits_und_Dosen_Ansicht': ['B']}, {'frei'})
ist('der Einbau ist keine Nebenansicht', [f(n) for n in 'UAB'], [True] * 3)
f = doc_({'Variante A': ['A'], 'Variante B': ['B']}, {'frei'})
ist('gibt es nur Varianten, bleiben sie', f('A') and f('B'))
f = doc_({'1 Master + Stem + Lehre': ['M'], '2 Form': ['F']}, {'frei'})
ist('was zuerst dasteht, ist es', f('M') and f('F'))


# The sword sat 109 mm too deep in its sheath: a mesh is stored in the file without its position
def lage(typ, wo, netz, gruppe=''):
    ort_ = '<Property name="Placement"><PropertyPlacement Px="%s" Py="0" Pz="0" Q0="0" Q1="0" Q2="%s" Q3="%s"/></Property>'
    d = '<Document><Objects><Object type="%s" name="K"/>%s</Objects><ObjectData><Object name="K"><Properties>%s</Properties></Object>%s</ObjectData></Document>' % (
        typ, '<Object type="App::Part" name="G"/>' if gruppe else '', ort_ % wo, '<Object name="G"><Properties><Property name="Group"><LinkList><Link value="K"/></LinkList></Property>%s</Properties></Object>' % (ort_ % gruppe) if gruppe else '')
    return G._sichtbare(ET.fromstring(d), None).ort('K', netz)


ist('ein Netz kommt an seinen Platz', [round(r[3], 2) for r in lage('Mesh::Feature', (-109.32, 0, 1), True)], [-109.32, 0, 0])
ist('eine Form hat ihn schon', lage('Part::Feature', (-109.32, 0, 1), False), None)
m = lage('Part::Feature', (5, 0, 1), False, (100, .70710678, .70710678))
ist('eine Baugruppe nimmt ihre Teile mit', [[round(q, 3) for q in r] for r in m], [[0, -1, 0, 100], [1, 0, 0, 0], [0, 0, 1, 0]])
m = lage('Mesh::Feature', (5, 0, 1), True, (100, .70710678, .70710678))
ist('und ein Netz darin beides', [round(r[3], 3) for r in m], [100, 5, 0])
# The sand in the pot of a house and the pot itself had a wood grain
braun = [.85, .75, .55]
ist('der Ordner sagt, woraus es ist', [G._stoff(dict(name='Teil', farbe=braun, ordner=o))['kind'] for o in ('1 Zahnräder (Messing, CNC)', 'Druckteile', 'Keycaps Holz', '2 Holzschrauben', 'Kaufteile (Rohre, Buchsen)')], ['brass', 'plastic', 'wood', 'wood', 'wood'])
gelb, grau = [.86, .68, .3], [.8, .8, .8]
ist('ein Kennzeichen ist keine Eiche', [G._im_ordner(n) for n in ('kennzeichen_text', 'Lenkrad_Speichen', 'Brett Eiche', 'eiche_links', 'Buchsen')], ['', '', 'wood', 'wood', ''])
ist('oder das Teil sagt es selbst', [G._stoff(dict(name=n, farbe=[.95, .55, .15], ordner='Front'))['kind'] for n in ('Messing (v3.10, Carvera)', 'Verstärker-Rahmen v4, Stift Ø2.6', 'Stift 3 mm')], ['brass', 'plastic', 'metal'])
l = [dict(name='Rad', farbe=gelb, ordner='Räder (Messing)'), dict(name='Knopf', farbe=gelb, ordner='Pult'), dict(name='Blech', farbe=grau, ordner='Stahl'), dict(name='Dose', farbe=grau, ordner='')]
ist('eine Farbe, ein Material, aber Grau kann alles sein', (G._wie_die_anderen(l), [G._stoff(t)['kind'] for t in l]), (True, ['brass', 'brass', 'metal', 'plastic']))
ist('eine goldene Scheide ist kein Holz, eine Eiche schon', [G._stoff(dict(name='Teil', farbe=c))['kind'] for c in ([.8, .62, .22], [.74, .56, .35], [.5, .22, .15])], ['plastic', 'wood', 'wood'])
ist('Sand ist Sand, ein Topf kein Brett', [G._stoff(dict(name=n, farbe=braun, stoff=s))['kind'] for n, s in (('Topf.SO.Sand', ''), ('Füllung', 'sand'), ('Topf.SO', ''), ('Boden', 'stein'), ('Brett', ''), ('Sandwichplatte', ''), ('Arm Erde', ''))], ['sand', 'sand', 'plastic', 'plastic', 'wood', 'wood', 'wood'])
print('ALLES GUT')
