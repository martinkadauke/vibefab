"""The simple "One part" path (werkstatt_teil), measured with the real Claude on typical requests: how long, how often it works on the first attempt, how it looks. Not a test that runs every time.
pytest.sh bank_teil.py REAL     Images and times are afterwards in /tmp/bank_teil in the container. WAS=2,5 only these"""
import base64
import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

assert not os.environ['BOARD_WORK_DATA'].startswith('/data/'), 'nur mit einer Kopie der Daten'
sys.path.insert(0, os.environ['VIBE_WORK'])
import cad_history as cad
import projects as P
import werkstatt_ki as KI
import werkstatt_mcp as M
import werkstatt_teil as T

AUS = Path('/tmp/bank_teil')
AUS.mkdir(exist_ok=True)
FOTOS = sorted(Path('/tmp/bank_fotos').glob('*.jpg'))
WUENSCHE = [
    ('Übertopf für pflanze, stabil, wasserdicht. Mit relativ breiten Riffelmuster, aber schräg wie bei Zimtstangenn. Oben vielleicht eine Bogenkante', True),
    ('Haken für ein Handtuch, zum Einhängen an eine Duschstange mit 25 mm Durchmesser', False),
    ('Kabelhalter für meine Tischkante, Platte ist 18 mm dick, soll drei Kabel mit 5 mm halten, klemmt einfach drauf', False),
    ('Runde Dose mit Schraubdeckel, innen 60 mm breit und 40 hoch', False),
    ('Schild „Werkstatt“, 150 x 45 mm, mit zwei Löchern zum Anschrauben', False),
    ('Halter für fünf Schraubendreher zum Anschrauben an die Wand, Klingen sind 6 mm dick', False),
    ('Vase, 20 cm hoch, mit gedrehten Rillen, bauchig', False),
    ('Adapter für den Staubsauger, der Schlauch hat innen 35 mm, das Gerät außen 44 mm', False),
    ('Untersetzer mit Wabenmuster, 9 cm', False),
    ('Ständer fürs Handy, schräg, mit Loch für das Ladekabel', False),
]


def eins(n):
    text, foto = WUENSCHE[n]
    t0 = time.time()
    with P.database() as db:
        pid = P.create(db)
        P.entry(db, pid, P.uid(), 'note', text)
        db.commit()
        bilder = [('image/jpeg', f.read_bytes()) for f in FOTOS] if foto else []
        T._anhang = lambda db, pid, mid, neu, alt=T._anhang: ('', bild_je[pid]) if pid in bild_je else alt(db, pid, mid, neu)
        bild_je[pid] = bilder
        import werkstatt_stufe
        T._merke(pid, an=True)
        mid = db.execute("INSERT INTO project_message(project,text,nonce,provider,state,created) VALUES(?,?,?,?,'pending',?)", (pid, text, P.uid(), 'claude', time.time())).lastrowid
        db.commit()
    try:
        r = T.antwort(pid, mid)
    except Exception as e:
        r = 'FEHLER %s: %s' % (type(e).__name__, str(e)[:300])
    dauer = time.time() - t0
    with P.database() as db:
        revs = [(x[0], x[1]) for x in db.execute('SELECT id, message FROM cad_revision WHERE project=? ORDER BY id', (pid,))]
        kopf, doc = cad.rev(db, pid)
        name = db.execute('SELECT name FROM project WHERE id=?', (pid,)).fetchone()[0]
    out = dict(n=n, dauer=round(dauer), zeiten=T._lies(pid).get('zeiten'), name=name, antwort=r, versionen=len(revs), regler=[])
    if kopf:
        for k, p in doc['parts'].items():
            out['regler'] += M._regler(p)
            (AUS / ('%d-%s.py' % (n, k))).write_text(p['features'][0]['source'], encoding='utf-8')
        try:
            b = next(c for c in M._werk('project_render.py', [pid, 'render'], dict(view='views'), 120)['content'] if c.get('type') == 'image')
            (AUS / ('%d.png' % n)).write_bytes(base64.b64decode(b['data']))
        except Exception as e:
            out['bild'] = str(e)[:200]
    print(json.dumps(out, ensure_ascii=False), flush=True)
    return out


bild_je = {}
wahl = [int(x) for x in re.findall(r'\d+', os.environ.get('WAS', ''))] or list(range(len(WUENSCHE)))
if Path('/tmp/bank_was').is_file():
    wahl = [int(x) for x in re.findall(r'\d+', Path('/tmp/bank_was').read_text())] or wahl
with ThreadPoolExecutor(3) as x:
    alle = list(x.map(eins, wahl))
print('MITTEL %d s, im ersten Anlauf gebaut %d von %d' % (sum(a['dauer'] for a in alle) / len(alle), sum(1 for a in alle if not str(a['antwort']).startswith('FEHLER') and a['zeiten'] and len(a['zeiten']) <= 3), len(alle)))
