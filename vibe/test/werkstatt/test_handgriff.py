"""Whole components by hand (werkstatt_handgriff): see the components in a list, select and modify them, with voice and rudimentary tools. In a separate test project in the
copy of the data. A drawn part must lie after the manual action exactly where the drawing code would place it on the next computation."""
import copy
import math
import os
import sys

assert not os.environ['BOARD_WORK_DATA'].startswith('/data/'), 'nur mit einer Kopie der Daten'
sys.path.insert(0, os.environ['VIBE_WORK'])
import cad_history as cad
import projects as P
import werkstatt_handgriff as H
import werkstatt_umfeld as UM

schlecht = 0


def ist(name, ok, *mehr):
    global schlecht
    schlecht += not ok
    print('ok    ' if ok else 'FEHLER', name, *([] if ok else [str(m)[:700] for m in mehr]), flush=True)


def wuerfel(x, y, z, a, b, c):
    v = [[x + a * i, y + b * j, z + c * k] for k in (0, 1) for j in (0, 1) for i in (0, 1)]
    f = [[0, 2, 1], [1, 2, 3], [4, 5, 6], [5, 7, 6], [0, 1, 4], [1, 5, 4], [2, 6, 3], [3, 6, 7], [0, 4, 2], [2, 4, 6], [1, 3, 5], [3, 7, 5]]
    return dict(v=v, f=f, volume=a * b * c)


P.initialize()
with P.database() as db:
    pid = P.create(db, 'Probe Handgriffe')
    db.commit()
    db.execute('BEGIN IMMEDIATE')
    teil = lambda k, n, c: dict(id=k, name=n, policy='source model', features=[], tip=0, frame=copy.deepcopy(cad.IDENTITY), mates=[], moves=[], role='made', manufacturing=dict(material='PLA', color=c))
    r0 = cad.append(db, pid, 0, dict(parts=dict(halter=teil('halter', 'Halter', '#f5547c'), schrift=teil('schrift', 'Schrift', '#ffff00')), working=True), 'Probe', 'Anfang', {'halter', 'schrift'}, dict(halter=wuerfel(0, 0, 0, 40, 20, 10), schrift=wuerfel(5, 5, 0, 10, 4, 1)))
    db.commit()
    kasten = lambda k: [[round(v, 3) for v in q] for q in UM._kasten(UM._netz(db, cad.rev(db, pid)[1]['parts'][k]['mesh'])[0])]
    tu = lambda k, *s: H.tun(db, pid, dict(rev=cad.rev(db, pid)[0], teile=[k] if isinstance(k, str) else k, tun=list(s)))
    a = tu('schrift', dict(was='schieben', x=5, y=0, z=2))
    ist('geschoben', kasten('schrift') == [[10, 5, 2], [20, 9, 3]] and kasten('halter') == [[0, 0, 0], [40, 20, 10]], kasten('schrift'))
    ist('das ist eine Fassung mit Namen', a['message'] == 'Schrift: verschoben' and cad.rev(db, pid)[0] == a['revision'], a)
    tu('halter', dict(was='drehen', achse='z', grad=90))
    ist('gedreht um seine Mitte', kasten('halter') == [[10, -10, 0], [30, 30, 10]], kasten('halter'))
    tu('halter', dict(was='drehen', achse='z', grad=-90), dict(was='groesse', faktor=2))
    ist('zwei Schritte, eine Fassung; größer, und es steht, wo es stand', kasten('halter') == [[-20, -10, 0], [60, 30, 20]], kasten('halter'))
    tu('halter', dict(was='groesse', x=40, y=0, z=0))
    ist('ein Maß genannt: der Rest folgt', kasten('halter') == [[0, 0, 0], [40, 20, 10]], kasten('halter'))
    tu('halter', dict(was='groesse', x=40, y=20, z=5, einzeln=True))
    ist('nur flacher', kasten('halter') == [[0, 0, 0], [40, 20, 5]], kasten('halter'))
    v0 = H._volumen(dict(zip('vf', UM._netz(db, cad.rev(db, pid)[1]['parts']['halter']['mesh']))))
    ist('und das Volumen stimmt', abs(v0 - 4000) < .01, v0)
    tu('schrift', dict(was='spiegeln', achse='x'), dict(was='farbe', farbe='#2F6DE0'), dict(was='name', text='Name unten'))
    p = cad.rev(db, pid)[1]['parts']['schrift']
    v, f = UM._netz(db, p['mesh'])
    s = sum(v[a][0] * (v[b][1] * v[c][2] - v[b][2] * v[c][1]) - v[a][1] * (v[b][0] * v[c][2] - v[b][2] * v[c][0]) + v[a][2] * (v[b][0] * v[c][1] - v[b][1] * v[c][0]) for a, b, c in f)
    ist('gespiegelt schaut die Haut nach außen; Farbe und Name', s > 0 and p['manufacturing']['color'] == '#2f6de0' and p['name'] == 'Name unten', s, p)
    b = tu('schrift', dict(was='kopieren'))
    ist('eine Kopie daneben', b['teile'] == ['schrift-2'] and kasten('schrift-2')[0][0] == 30 and cad.rev(db, pid)[1]['parts']['schrift-2']['name'] == 'Name unten 2', b, kasten('schrift-2'))
    b = tu(['schrift', 'schrift-2'], dict(was='weg'))
    ist('weggenommen', list(cad.rev(db, pid)[1]['parts']) == ['halter'] and b['teile'] == [], b)
    for wort, k, s in (('das letzte Teil bleibt', 'halter', dict(was='weg')), ('Unsinn geht nicht', 'halter', dict(was='sprengen')), ('ohne Maß geschieht nichts', 'halter', dict(was='schieben'))):
        vor = cad.rev(db, pid)[0]
        try:
            tu(k, s)
            ist(wort, False)
        except ValueError:
            ist(wort, cad.rev(db, pid)[0] == vor)
        if db.in_transaction:
            db.rollback()
    # ---- a drawn part, and one attached to it
    rechteck = lambda a, b: dict(type='block', id='f1', args=dict(width=a, depth=b, height=6))
    try:
        cad.commit(db, pid, dict(base=cad.rev(db, pid)[0], component='platte', message='Platte', definition=dict(name='Platte', role='made', features=[rechteck(30, 10)], tip=1, placement=dict(origin=[100, 0, 0], rotation=[0, 0, 30]))), 'Probe')
        cad.commit(db, pid, dict(base=cad.rev(db, pid)[0], component='knopf', message='Knopf', definition=dict(name='Knopf', role='made', features=[rechteck(4, 4)], tip=1, placement=dict(origin=[5, 3, 6], parent='platte'))), 'Probe')
        da = True
    except Exception as e:
        ist('ein gezeichnetes Teil anlegen', False, type(e).__name__, e)
        da = False
    if da:
        def neu_gerechnet(k):
            """the same part, drawn anew by the drawer: a change of its height there and back"""
            for h in (7, 6):
                cad.commit(db, pid, dict(base=cad.rev(db, pid)[0], component=k, message='Höhe', edit=dict(kind='parameter', feature='f1', field='height', value=h)), 'Probe')
            return kasten(k)
        gleich = lambda a, b: all(abs(p - q) < .02 for x, y in zip(a, b) for p, q in zip(x, y))
        tu('platte', dict(was='drehen', achse='z', grad=45), dict(was='schieben', x=10, y=-5, z=3), dict(was='drehen', achse='x', grad=90))
        k1, k2 = kasten('platte'), kasten('knopf')
        ist('gezeichnet: der Zeichner legt es an dieselbe Stelle', gleich(neu_gerechnet('platte'), k1), k1, kasten('platte'))
        ist('was daran hängt, geht mit', gleich(neu_gerechnet('knopf'), k2), k2, kasten('knopf'))
        tu('knopf', dict(was='schieben', x=0, y=0, z=8), dict(was='drehen', achse='y', grad=20))
        k2 = kasten('knopf')
        ist('auch allein bewegt, obwohl es an einem gedrehten hängt', gleich(neu_gerechnet('knopf'), k2), k2, kasten('knopf'))
        for wort, k, s, art in (('größer wird es nur beim Agenten', 'platte', dict(was='groesse', faktor=2), H.Schwer), ('woran etwas hängt, bleibt', 'platte', dict(was='weg'), ValueError)):
            try:
                tu(k, s)
                ist(wort, False)
            except art:
                ist(wort, True)
            if db.in_transaction:
                db.rollback()
    P.archive(db, pid, True)
    db.commit()
    P.delete(db, pid)
print('ALLES GUT' if not schlecht else '%d FEHLER' % schlecht)
sys.exit(bool(schlecht))
