"""vibeFab: the WORKSHOP page (/werkstatt): everything in the owner's workshop in one place.

  Geräte     light, sockets, fans through Home Assistant                        werkstatt_geraete.py
             Musik: Jellyfin on the workshop's speaker                          werkstatt_musik.py
  Fräse      what runs, what comes next, workpieces, uploads, the card         werkstatt_fraese.py (all of it from vibemill)
             a piece, a job, its start and the controls: werkstatt_fraesjob.py, with vibemill's own checks and questions. What is rare
             (driving by hand, the 3D probe, the laser's corner) opens vibemill's screen in a frame
  Drucker    the printer's state and every sliced plate of every project. A print is started at the printer or in Bambu Studio
  Bestand    the bits (vibemill's stock list) and what lies in the printer's AMS
  Rechnen    the compute server: how full it is, what runs, what ran, the user's PC in or out

Addresses and entities are settings of the owner's server (VIBEMILL_URL, RK_DIENST, geraete.json), never literals here. GET /werkstatt/stand
reads, POST /werkstatt/tat takes one order of a fixed list (project_http has checked the device and the page's token)."""
import json
import os
import re
import subprocess
import threading
import time
import urllib.error
import urllib.request
from html import escape
from pathlib import Path
from urllib.parse import urlparse

import cad_history as cad
import projects as P
import rk_dienst
import rk_hier
import werkstatt_ablage as ABLAGE
import werkstatt_dateien as D
import werkstatt_drucker as DR
import werkstatt_einrichtung as E
import werkstatt_fraese as F
import werkstatt_geraete as G
from werkstatt_merker import Merker
import werkstatt_meldungen as MD
import werkstatt_ruf as RUF
import werkstatt_x2d_netz as NETZ

# the address the owner's browser opens: vibemill's https name when it has one (a page of the builder served over https may only frame
# https), else its address on the home network
VIBEMILL = (os.environ.get('VIBEMILL_PUBLIC_URL') or os.environ.get('VIBEMILL_URL') or '').rstrip('/')
BILDER = ABLAGE.zwischen('bilder')
_fassung = []          # what the pages of this server start look like (fassung)
_malen = threading.Semaphore(2)


def headers():
    """the builder's own page headers, but the frame may show vibemill (and only vibemill)"""
    origin = '{0.scheme}://{0.netloc}'.format(urlparse(VIBEMILL)) if VIBEMILL else "'none'"
    return {'Content-Security-Policy': "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
                                       "frame-src %s; object-src 'none'; frame-ancestors 'self'; base-uri 'none'; form-action 'self'" % origin,
            'X-Frame-Options': 'SAMEORIGIN', 'Referrer-Policy': 'no-referrer', 'X-Content-Type-Options': 'nosniff', 'Cache-Control': 'no-store'}


NAME = (os.environ.get('VIBE_PUBLIC_HOST') or '').strip()          # (the https name: a camera only works there)


def page(app_head='', token=''):
    return ('<!doctype html><html lang="de"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">'
            '<title>Werkstatt · vibeFab</title>%s<link rel="stylesheet" href="/project-assets/workbench8.css">'
            '<link rel="stylesheet" href="/project-assets/vibe-werkstatt.css"><link rel="stylesheet" href="/project-assets/vibe-einstellungen.css"><link rel="stylesheet" href="/project-assets/vibe-musik.css"><link rel="stylesheet" href="/project-assets/vibe-bestand.css"><link rel="stylesheet" href="/project-assets/vibe-archiv.css"><link rel="stylesheet" href="/project-assets/vibe-slicer.css"><link rel="stylesheet" href="/project-assets/vibe-dateien.css"><link rel="stylesheet" href="/project-assets/vibe-zeit.css"><link rel="stylesheet" href="/project-assets/vibe-fraesjob.css"><link rel="stylesheet" href="/project-assets/vibe-handlaser.css"><link rel="stylesheet" href="/project-assets/vibe-opferstueck.css"><link rel="stylesheet" href="/project-assets/vibe-verlegen.css"><link rel="stylesheet" href="/project-assets/vibe-projekt.css"><link rel="stylesheet" href="/project-assets/vibe-tisch.css"><link rel="stylesheet" href="/project-assets/vibe-weg.css"></head><body class="wk" data-mill="%s" data-token="%s" data-name="%s">'
            '<header class="wk-kopf"><a class="wk-zu" href="/projects" aria-label="Zu den Projekten" title="Projekte"></a><b>Werkstatt</b></header>'
            '<main id="wk-leib"></main><nav class="wk-tabs" aria-label="Bereiche"></nav>'
            '<script defer src="/project-assets/vibe-musik.js"></script><script defer src="/project-assets/vibe-zeitraffer.js"></script><script defer src="/project-assets/vibe-sagen.js"></script><script defer src="/project-assets/vibe-stimme.js"></script><script defer src="/project-assets/vibe-archiv.js"></script><script defer src="/project-assets/vibe-griffe.js"></script><script defer src="/project-assets/vibe-slicer.js"></script><script defer src="/project-assets/vibe-spektrum.js"></script><script defer src="/project-assets/vibe-spule.js"></script><script defer src="/project-assets/vibe-bestand.js"></script><script defer src="/project-assets/vibe-laden.js"></script><script defer src="/project-assets/vibe-dateien.js"></script><script defer src="/project-assets/vibe-zeit.js"></script><script defer src="/project-assets/vibe-fraesjob.js"></script><script defer src="/project-assets/vibe-film.js"></script><script defer src="/project-assets/vibe-blatt.js"></script><script defer src="/project-assets/vibe-handlaser.js"></script><script defer src="/project-assets/vibe-opferstueck.js"></script><script defer src="/project-assets/vibe-verlegen.js"></script><script defer src="/project-assets/vibe-harz.js"></script><script defer src="/project-assets/vibe-lagebild.js"></script><script defer src="/project-assets/vibe-spannen.js"></script><script defer src="/project-assets/vibe-aufbau.js"></script><script defer src="/project-assets/vibe-rest.js"></script><script defer src="/project-assets/vibe-skizze.js"></script><script defer src="/project-assets/vibe-tisch.js"></script><script defer src="/project-assets/vibe-weg.js"></script><script defer src="/project-assets/vibe-einkauf.js"></script><script defer src="/project-assets/vibe-projekt.js"></script><script defer src="/project-assets/vibe-werkstatt.js"></script><script defer src="/project-assets/vibe-historie.js"></script><script defer src="/project-assets/vibe-einstellungen.js"></script></body></html>') % (app_head, escape(VIBEMILL, quote=True), escape(token, quote=True), escape(NAME, quote=True))


# ---------------------------------------------------------------- Drucker
def _druck():
    """all plates of all projects, as they were a moment ago (werkstatt_merker): the folders are on the NAS, and nobody waits for them"""
    return _platten()


def _alle_platten():
    import werkstatt_slicer as S
    out = []
    with P.database() as db:
        for p in P.projects(db):
            if p.get('archived') or not p.get('revision'):
                continue
            try:
                liste = S.dateien(db, p['id'])
            except (OSError, ValueError, LookupError):
                continue
            if not liste:
                continue
            doc = cad.rev(db, p['id'])[1]
            da = {k for k in (doc.get('parts') or {})}
            for f in liste:
                out.append(dict(f, pid=p['id'], projekt=p['name'], namen=[str((doc['parts'].get(k) or {}).get('name') or k) for k in f['teile']], weg=bool(f['teile']) and not set(f['teile']) & da,
                                neuer=bool(f['rev']) and f['rev'] < p['revision'] and _anders(db, p['id'], f['rev'], p['revision'], doc['parts'], f['teile'])))
    out.sort(key=lambda f: -f['t'])
    return out[:120]


_platten = Merker(_alle_platten, 8)


_gleich = {}


def _anders(db, pid, rev, nun, parts, ids):
    """did one of these parts change its shape since this file was sliced? (a change elsewhere in the project does not make it old)"""
    k = (pid, rev, nun, tuple(ids))
    if k not in _gleich:
        import werkstatt_wege as W
        _gleich[k] = W._geaendert(db, pid, rev, parts, [i for i in ids if i in parts])
    return _gleich[k]


# ---------------------------------------------------------------- Rechnen
def _dienst():
    d = (os.environ.get('RK_DIENST') or '').rstrip('/')
    if d:
        return d
    try:          # (the client's own setting: the one place the address is kept)
        return re.search(r'^STANDARD_DIENST = "([^"]+)"', open('/rk/rk.py', encoding='utf-8').read(), re.M).group(1).rstrip('/')
    except (OSError, AttributeError):
        return ''


def _rk(weg, art='GET', daten=None, token=False):
    if not rk_dienst.knecht():          # (no compute server: this computer answers for itself)
        try:
            return rk_hier.antworte(weg, art)
        except LookupError as e:
            raise ValueError(str(e)) from None
    kopf = {'Content-Type': 'application/json'} if daten is not None else {}
    if token or rk_dienst.knecht() == 'fern':
        kopf['Authorization'] = 'Bearer ' + E.schluessel('rk_token')
    try:
        with urllib.request.urlopen(urllib.request.Request(_dienst() + weg, data=json.dumps(daten).encode() if daten is not None else None, headers=kopf, method=art), timeout=6) as r:
            return json.loads(r.read() or b'null')
    except urllib.error.HTTPError as e:
        try:
            d = json.loads(e.read())
        except ValueError:
            d = {}
        if weg == '/gesund' and d.get('status'):          # (503 with the list of what is wrong)
            return d
        raise ValueError(str(d.get('fehler') or 'Der Rechenserver lehnt ab (%d).' % e.code)[:200])


ZWECK = {'x2d': 'Druckdatei', 'insitu': 'Messwerte an der Fräse', 'cam-rechnen': 'Fräsbahnen', 'cam-analyse': 'Fräsbahnen prüfen', 'Fräsjobs in 3D': '3D-Ablauf', 'Schaubild: Form': 'Form fürs Blender-Bild', 'Schaubild: Foto': 'Blender-Bild',
         'Schaubild: Werkstück': 'Blender-Bild', 'Schaubild: Opferstück': 'Blender-Bild', 'blender': 'Blender-Bild', 'render': 'Blender-Bild'}
ENDE = ('fertig', 'fehlgeschlagen', 'abgebrochen', 'ram_limit', 'zeitlimit')


def _lesbar(j, stuecke=None):
    """what a task is about first, then what is done there"""
    e = j.get('etiketten') or {}
    z, p, m, was = (str(e.get(k) or '') for k in ('zweck', 'projekt', 'mappe', 'job'))
    p = (p or 'Ohne Projekt').replace('vibe-engineer', 'vibeFab').replace('_', ' ')[:60]
    m = m.split('/')[-1]
    titel = str(e.get('titel') or (stuecke or {}).get(m) or m.replace('_', ' ') or p)[:70]
    was = ' '.join([was.split('_')[0], F.jobname(was)] if re.match(r'\d+[a-z]?_', was) else [F.jobname(was)]) if was.endswith('.nc') else was.replace('_', ' ')
    if p == 'Bestand' and was:          # (the board has a name; that it is of the stock comes second)
        titel, was = was[:70], 'Bestand'
        return dict(projekt=p, zweck=(ZWECK.get(z) or z or 'Rechnung')[:80], titel=titel, was=was)
    return dict(projekt=p, zweck=(ZWECK.get(z) or z or 'Rechnung')[:80], titel=titel, was=was[:80] if was not in (p, titel) else '')


def _bilder():
    """how far the photo studio is with everything there is"""
    import werkstatt_schaubild as SB
    return SB.zahl()


def _x2d():
    """how many of the user's old prints are ready for the X2D (werkstatt_x2dvorrat)"""
    import werkstatt_x2dvorrat as XV
    try:
        return XV.zahl()
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _kommt(jobs, st):
    """The queue as the user sees it: first what the compute server has taken in and has no room for yet, then what the watchers will order next."""
    import werkstatt_warteschlange as WS
    d = WS.liste()
    w = [dict(_lesbar(j, st), art='server', n=1, teile=[]) for j in jobs if j.get('zustand') not in (*ENDE, 'laeuft')]
    return dict(n=len(w) + d['n'], gruppen=w + d['gruppen'], min=d['min'])


def _eigen(e):
    """a line of our own book as the page shows it"""
    t = str(e.get('titel') or '')
    return dict(projekt=t.split(' – ')[0] or 'vibeFab', titel=t or 'vibeFab', zweck=str(e.get('zweck') or ''), was=str(e.get('was') or ''))


def _stuecktitel():
    return {str(q.get('id')).split('/')[-1]: str(q.get('titel') or '') for q in F._leise('/api/mappen', 45, []) or []}


def _knecht():
    if rk_dienst.knecht() and not _dienst():
        return dict(da=False)
    try:
        g, k, jobs, v = _rk('/gesund'), _rk('/kontingent'), _rk('/jobs').get('jobs') or [], _rk('/verlauf?n=600').get('verlauf') or []
    except (OSError, ValueError):
        return dict(da=False)
    soll, ist, jetzt = k.get('kontingent') or {}, k.get('benutzt') or {}, time.time()
    import werkstatt_rechenfehler as RF
    import werkstatt_schaubild as SB
    kurz, st = [], _stuecktitel()
    for j in jobs:
        w, kaputt = RF.wer(j), j.get('zustand') in ('fehlgeschlagen', 'ram_limit', 'zeitlimit')
        kurz.append(dict(_lesbar(j, st), n=1, k=(w, (j.get('etiketten') or {}).get('zweck')) if w else json.dumps(j.get('etiketten'), sort_keys=True), art=w[0] if w else '', wieder=bool(kaputt and RF.geht(j)), id=j.get('id'), z=j.get('zustand'), wo=j.get('rechner') or '', gpu=bool(j.get('gpu')), t=j.get('beendet') or j.get('gestartet') or j.get('angelegt'), start=j.get('gestartet'), dauer=j.get('laufzeit_s'),
                         grund=RF.warum(j, _rk)['satz'] if kaputt else '',
                         eigen=(j.get('etiketten') or {}).get('quelle') == 'vibefab'))
    import werkstatt_rechenbuch as RB          # (what does not go through the compute server: models, the fitting after probing, Claude)
    eigen, vorbei = RB.laeuft(), RB.liste(jetzt - 86400)
    kurz += [dict(_eigen(e), n=1, k=(e['zweck'], e.get('projekt'), e.get('titel'), e.get('was')), art='', wieder=False, id='', z=e.get('z') or 'laeuft', wo=e['wo'], gpu=e['gpu'], t=e.get('ende') or e['start'], start=e['start'], dauer=round(e['ende'] - e['start'], 1) if e.get('ende') else None, grund=RF.grund('', e['fehler'])['satz'] if e.get('fehler') else '', eigen=False)
             for e in eigen + vorbei]
    for mid, datei, e in SB.wartend()[:12]:          # (What the user has just ordered again appears at once, not only when a computer takes it.)
        kurz.append(dict(_lesbar(dict(etiketten=e), st), n=1, k=(('bild', mid, datei), 'Schaubild: Form'), art='bild', wieder=False, id='', z='wartet', wo='', gpu=False, t=jetzt, start=None, dauer=None, grund='', eigen=False))
    kurz.sort(key=lambda j: (j['z'] in ENDE, -(j['t'] or 0)))
    kurz = RF.sichten(kurz)
    eins = []
    for j in kurz:          # (the same thing done again right after: one line with how often)
        w = eins[-1] if eins else None
        if w and j['z'] == 'fertig' and all(w[q] == j[q] for q in ('z', 'titel', 'zweck', 'was', 'wo', 'gpu')):
            w.update(n=w['n'] + 1, dauer=(w['dauer'] or 0) + (j['dauer'] or 0))
        else:
            eins.append(j)
    kurz = eins
    band = [dict(p=_lesbar(j)['projekt'], z=_lesbar(j)['zweck'], wo=j.get('rechner') or 'server', g=bool(j.get('gpu')), w=j.get('angelegt'), a=j.get('gestartet'), e=(j.get('gestartet') or 0) + (j.get('laufzeit_s') or 0)) for j in v
            if j.get('gestartet') and jetzt - (j['gestartet'] + (j.get('laufzeit_s') or 0)) < 86400]
    band += [dict(p=_lesbar(j)['projekt'], z=_lesbar(j)['zweck'], wo=j.get('rechner') or 'server', g=bool(j.get('gpu')), w=j.get('angelegt'), a=j['gestartet'], e=None) for j in jobs if j.get('zustand') == 'laeuft' and j.get('gestartet')]
    band += [dict(p=_eigen(e)['projekt'], z=e['zweck'], wo='server', g=False, w=None, a=e['start'], e=e.get('ende')) for e in eigen + vorbei if e['wo'] != 'claude']
    gb, rechner = lambda x: round(float(x or 0), 1), _rechner(g.get('pc_erlaubt'))
    for r in rechner:
        if r['id'] == 'server':
            n = [dict(_eigen(e), id='', gpu=e['gpu'], start=e['start'], eigen=False) for e in eigen if e['wo'] == 'server']
            r['jobs'] += n
            r['kerne'][0] = round(r['kerne'][0] + len(n), 1)          # (one core each; the service counts only its own)
    denkt = [dict(_eigen(e), id='', gpu=False, start=e['start'], eigen=False) for e in eigen if e['wo'] == 'claude']
    if denkt and rechner:
        rechner.append(dict(id='claude', name='Claude', da=True, bereit=True, grund='', schalter=None, kerne=None, ram=None, karte=None, jobs=denkt))
    return dict(da=True, ok=g.get('status') == 'ok', probleme=[str(p)[:200] for p in g.get('probleme') or []][:4] + _knapp(g, k, rechner), laufen=ist.get('jobs') or 0, warten=k.get('warteschlange') or 0,
                last=[dict(name='Prozessor', ist=ist.get('kerne') or 0, max=soll.get('kerne') or 1, einheit='Kerne'), dict(name='Speicher', ist=gb(ist.get('ram_gb')), max=gb(soll.get('ram_gb')), einheit='GB'),
                      *([dict(name='Grafikkarte', ist=ist.get('gpu_jobs') or 0, max=soll.get('gpu_jobs') or 1, einheit='')] if g.get('gpu') else [])],
                pc=g.get('pc_erlaubt'), jobs=kurz[:40], band=band[-400:], rechner=rechner, bilder=_bilder(), x2d=_x2d(), kommt=_kommt(jobs, st))


def _knapp(g, k, rechner):
    """What the service notes beside its problems is meant for whoever runs it. The user only needs to know this: a job waits, and no other computer has room either."""
    hin = [str(h) for h in g.get('hinweise') or []]
    frei = any(r['da'] and r['bereit'] and r['schalter'] is not False and r['kerne'][0] < r['kerne'][1] and r['ram'][0] < .9 * r['ram'][1] for r in rechner if r['kerne'] and r['id'] != 'server')
    speicher = [h for h in hin if 'RAM_GB' in h or 'Speicher' in h]
    return (['Ein Job wartet, bis wieder Speicher frei ist'] if speicher and (k.get('warteschlange') or 0) and not frei else []) + [h[:200] for h in hin if h not in speicher][:2]


def _grad():
    """how hot this server's processor is, as its own sensor says it; None where there is none"""
    for h in Path('/sys/class/hwmon').glob('hwmon*'):
        try:
            if (h / 'name').read_text().strip() in ('coretemp', 'k10temp', 'zenpower'):
                return round(int((h / 'temp1_input').read_text()) / 1000)
        except (OSError, ValueError):
            continue
    return None


def _haertet():
    import werkstatt_hand as H
    try:
        return H.laeuft()[:4]
    except (OSError, ValueError, KeyError, LookupError, RuntimeError, TypeError) as e:
        print('tisch: %s: %s' % (type(e).__name__, str(e)[:160]), flush=True)
        return []


def _rechner(pc):
    """Every computer that computes for the user: what it is doing right now, on the processor or on the graphics card."""
    try:
        liste = _rk('/rechner').get('rechner') or []
    except (OSError, ValueError, AttributeError):          # (an older service: the page shows the sum as before)
        return []
    out, st = [], _stuecktitel()
    for r in liste:
        k, m, c = r.get('kerne') or {}, r.get('ram_gb') or {}, r.get('karte') or {}
        t = dict(r.get('temp') or {})          # (Show CPU and GPU temperature, very small, for every computer that helps compute, next to the load bars.)
        if r.get('name') == 'server' and t.get('cpu') is None:
            t['cpu'] = _grad()
        out.append(dict(id=str(r.get('name') or ''), name={'server': 'Server', 'pc': 'Laptop'}.get(r.get('name')) or str(r.get('anzeige') or r.get('name'))[:40], da=bool(r.get('erreichbar')),
                        temp={n: round(float(t[n])) for n in ('cpu', 'gpu') if isinstance(t.get(n), (int, float))}, bereit=bool(r.get('bereit')), grund=str(r.get('grund') or '')[:140], schalter=bool(pc) if r.get('name') == 'pc' else bool(r.get('erlaubt')) if r.get('name') == 'mac' else None, turbo=bool(r['turbo']) if isinstance(r.get('turbo'), bool) else None,
                        kerne=[round(float(k.get('belegt') or 0), 1), round(float(k.get('gesamt') or 0))], ram=[round(float(m.get('belegt') or 0), 1), round(float(m.get('gesamt') or 0))],
                        karte=dict(name=re.sub(r'^NVIDIA (GeForce )?|Laptop GPU|\s\d+GB$', '', str(c.get('name') or '')).strip(), belegt=bool(c.get('belegt')), nutzbar=bool(c.get('nutzbar'))) if c.get('name') else None,
                        jobs=[dict(_lesbar(j, st), id=j.get('id'), gpu=bool(j.get('gpu')), start=j.get('gestartet'), eigen=(j.get('etiketten') or {}).get('quelle') == 'vibefab')
                              for j in r.get('jobs') or []]))
    return out


def fassung():
    """a short mark of the pages' files: an app left open on the phone sees by it that there is something newer (vibe-tools.js)"""
    if not _fassung:
        import hashlib
        h = hashlib.sha1()
        for f in sorted((Path(__file__).parents[1] / 'page').iterdir()):
            if f.suffix in ('.js', '.css', '.html'):
                h.update(f.read_bytes())
        _fassung.append(h.hexdigest()[:12])
    return _fassung[0]


# ---------------------------------------------------------------- the page's two addresses
def stand(was, q=None, h=None):
    out = dict(jetzt=time.time())
    if was == 'einstellungen':
        import werkstatt_einstellungen as EI
        import werkstatt_kanaele
        out.update(einstellungen=EI.stand(h), kanaele=werkstatt_kanaele.stand())
    elif was == 'historie':
        import werkstatt_historie
        out['historie'] = werkstatt_historie.stand()
        return out
    if was == 'zeitraffer':
        out.update(F.jetzt_kurz(bool((q or {}).get('neu'))))
    elif was == 'einkauf':          # (a project's shopping list over its page: vibe-einkauf.js)
        import werkstatt_einkauf as EK
        out['einkauf'] = EK.antwort(((q or {}).get('pid') or [''])[0], ((q or {}).get('sub') or [''])[0], False, {}, q)
    elif was == 'hand':          # (A step done by hand: vibe-tisch.js)
        import werkstatt_hand as H
        out['hand'] = H.stand(((q or {}).get('ident') or [''])[0])
    elif was == 'weg':          # (the way of a project through the workshop: vibe-weg.js)
        import werkstatt_weg as WG
        out['weg'] = WG.stand(((q or {}).get('name') or [''])[0])
    elif was == 'schau':
        import werkstatt_schaubild as B
        eins = lambda k: ((q or {}).get(k) or [''])[0]
        import werkstatt_projekte as PJ
        out['schau'] = dict(B.stand(eins('mappe'), eins('datei')), projekt=PJ.wo(eins('mappe'), eins('datei')))
    elif was == 'projekt':          # (a whole project, also one that was not made here: vibe-projekt.js)
        import werkstatt_projekt as PT
        out['projekt'] = PT.blatt(((q or {}).get('name') or [''])[0])
    elif was == 'projektdateien':          # (what lies in its folder: one kind, or one folder)
        import werkstatt_projekt as PT
        out['dateien'] = PT.dateiliste(*(((q or {}).get(k) or [''])[0] for k in ('name', 'art', 'ordner')))
    elif was == 'grund':          # (why a calculation did not work out)
        import werkstatt_rechenfehler as RF
        try:
            j = next((j for j in _rk('/jobs').get('jobs') or [] if j.get('id') == ((q or {}).get('id') or [''])[0]), None)
        except (OSError, ValueError):
            j = None
        out['grund'] = RF.warum(j, _rk) if j else None
    elif was == 'heimatwahl':          # (the projects a print can be put to)
        import werkstatt_heimat
        out['wahl'] = werkstatt_heimat.auswahl()
    elif was == 'fassung':
        out['fassung'] = fassung()
    elif was == 'mass':          # (vibe-tools.js: how big a phone's page really is; for whoever looks after the pages)
        print('mass: %s' % re.sub(r'[^\w .,:;/()\[\]{}"+-]', '', ((q or {}).get('d') or [''])[0])[:700], flush=True)
    elif was == 'opferloecher':          # (every pin hole of a sacrificial piece with its name and place)
        import werkstatt_opferstueck as OP
        out['loecher'] = OP.lochliste(((q or {}).get('id') or [''])[0])
    elif was == 'panne':          # (vibe-netz.js: a mistake in the program of a page)
        import werkstatt_pannen as PN
        PN.merke(((q or {}).get('d') or [''])[0], fassung())
    elif was == 'pannen':
        import werkstatt_pannen as PN
        out['pannen'] = PN.liste()
    elif was == 'musik':
        import werkstatt_musik as M
        out['musik'] = M.stand()
    elif was == 'bibliothek':
        import werkstatt_musik as M
        eins = lambda k: ((q or {}).get(k) or [''])[0]
        out.update(M.bibliothek(eins('liste'), eins('id'), eins('suche').strip()))
    elif was == 'fraese':
        out.update(fraese=F.stand(), dateien=D.kurz('fraese'), laden=D.laedt('fraese'), meldungen=MD.offen())
    elif was == 'dateien':          # (what lies on the mill's card or the printer's stick)
        eins = lambda k: ((q or {}).get(k) or [''])[0]
        out.update(dazu=D.dazu(eins('maschine'))) if eins('dazu') else out.update(dateien=D.stand(eins('maschine'), bool(eins('auf')), eins('sig')))
    elif was == 'anleitung':          # (its pages: datei('anleitung') with n)
        out['anleitung'] = F.heft(((q or {}).get('mappe') or [''])[0])
    elif was == 'zeitachse':          # (VibeZeit.karte: a job at the mill in 3D, through its whole time)
        import werkstatt_zeit
        eins = lambda k: ((q or {}).get(k) or [''])[0]
        out['zeit'] = werkstatt_zeit.stand(eins('mappe'), eins('datei'))
    elif was == 'ganzstueck':          # (VibeZeit.ganz: all jobs of a piece, one after the other)
        import werkstatt_zeit
        out['ganz'] = werkstatt_zeit.ganz(*(((q or {}).get(k) or [''])[0] for k in ('mappe', 'projekt')))
    elif was in ('fraesmappe', 'fraesjob', 'fraesplan', 'fraeslauf', 'fraesfassungen', 'fraesfassung', 'fraesprogramm'):          # (vibe-fraesjob.js)
        if was in ('fraesmappe', 'fraesjob'):
            import werkstatt_projekte as PJ
            out['projekt'] = PJ.wo(((q or {}).get('mappe') or [''])[0])
        import werkstatt_fraesjob as J
        out.update(J.stand(was, q or {}))
        if was == 'fraeslauf':
            out['laden'] = D.laedt('fraese')
            l = out.get('lauf') or {}
            if l.get('z') == 'fertig' and (l.get('job') or {}).get('mappe'):          # (A job is over and the user looks at it: from here on the whole of it is shown.)
                import werkstatt_projekte as PJ
                out['projekt'] = PJ.wo(l['job']['mappe'])
    elif was == 'fraesregeln':
        import werkstatt_fahren as FA
        out['regeln'] = FA.regeln()
    elif was in ('fraesfahren', 'fraestuerme'):
        import werkstatt_fahren as FA
        import werkstatt_fraesjob as J
        eins = lambda k: ((q or {}).get(k) or [''])[0]
        out.update(dict(fahren=FA.stand(eins('messen'))) if was == 'fraesfahren' else dict(turm=FA.turm(eins('mappe'), eins('datei')), fahren=FA.stand()), lauf=J._nebenher())
    elif was == 'handlaser':          # (vibe-handlaser.js)
        import werkstatt_handlaser as HL
        out.update(HL.stand(q or {}))
    elif was == 'stuecke':
        out['stuecke'] = F.stuecke()
    elif was == 'blatt':          # (vibe-blatt.js: a sheet to hand on)
        import werkstatt_blatt
        out.update(blatt=werkstatt_blatt.stand(dict({k: v[0][:400] for k, v in (q or {}).items() if k != 'was'}, was=((q or {}).get('blatt') or [''])[0])))
        if 'da' in (q or {}):          # (The user has seen it: the note that it is there is gone.)
            MD.gesehen('bild|' + '|'.join((q.get(k) or [''])[0] for k in ('art', 'id', 'datei')))
    elif was == 'filme':          # (vibe-film.js)
        import werkstatt_film as FI
        mid, projekt = (((q or {}).get(k) or [''])[0] for k in ('mappe', 'projekt'))
        if projekt:          # (one film of everything that belongs to it: vibe-projektfilm.js)
            import werkstatt_projektfilm as PF
            if 'titelbilder' in (q or {}):
                out['titelbilder'] = list(PF.titelbilder(PF._finde(projekt)[0]))
            elif 'suche' in (q or {}):
                out['treffer'] = PF.suche(projekt, q['suche'][0])
            else:
                out['projektfilm'] = dict(rechnet=FI._laufend('projekt|' + projekt)) if (q or {}).get('nur') else PF.stand(projekt)
                if 'da' in (q or {}) and not q.get('nur') and not (out['projektfilm'].get('titelbild') or {}).get('z') == 'laeuft':
                    MD.gesehen('film|projekt|' + out['projektfilm']['projekt'], 'bild|titel|' + out['projektfilm']['projekt'])
        elif mid:
            out['filme'] = FI.kurz(mid) if (q or {}).get('nur') else FI.stand(mid)
            if 'da' in (q or {}) and not q.get('nur'):
                MD.gesehen('film|' + mid)
        else:
            import werkstatt_projektfilm as PF
            out.update(stuecke=FI.alle(), projekte=PF.projekte())
    elif was == 'druck':
        import werkstatt_kamera as KM
        import werkstatt_trocknen as TR
        dr = MD.drucker()
        if dr:
            dr = dict(dr, alle=NETZ.im_drucker(dr))
        import werkstatt_verbrauch
        out.update(druck=_druck(), drucker=dr, welches=werkstatt_verbrauch.fragen(), netz=NETZ.kurz(), dateien=D.kurz('drucker'), laden=D.laedt('drucker'), meldungen=MD.offen(), live=KM.bereit(), trocknen=TR.stand(dr) if DR.kammer() else None)          # (an open printer dries nothing)
    elif was == 'spulen':          # (vibe-spule.js wahl: one of the user's spools by a tap)
        import werkstatt_slicer as SL
        import werkstatt_bestand as S
        out['spulen'] = [dict({k: x.get(k) for k in ('id', 'name', 'stoff', 'farbe', 'farbname', 'rest_g', 'voll_g', 'hersteller', 'sorte')}, fach=dict(S.FAECHER).get(x.get('fach') or '', '') if x.get('fach') else '', chip=bool(x.get('tag')))
                         for x in SL._alle_spulen() if x.get('stoff') and x.get('menge') != 0 and (x.get('rest_g') is None or x['rest_g'] > 0)]
    elif was == 'x2d':          # (vibe-laden.js outside a project)
        out['netz'] = NETZ.kurz(((q or {}).get('datei') or [''])[0])
    elif was == 'harz':          # (vibe-harz.js: epoxy in the printer)
        import werkstatt_harz as HZ
        out['harz'] = HZ.stand({k: v[0] for k, v in (q or {}).items()})
    elif was == 'push':
        import werkstatt_push as PU
        out['push'] = PU.stand()
    elif was == 'bestand':
        import werkstatt_bestand as S
        d = MD.drucker()
        import werkstatt_verbrauch
        out.update(bestand=S.stand(), faecher=NETZ.im_drucker(d), verbrauch=werkstatt_verbrauch.kurz())
    elif was in ('archiv', 'archivdruck'):
        import werkstatt_archiv as A
        eins = lambda k: ((q or {}).get(k) or [''])[0]
        if was == 'archiv':
            out['archiv'] = A.stand(eins('suche')[:80], *(int(eins(k)) if eins(k).isdigit() else s for k, s in (('ab', 0), ('n', 40))), art=eins('art'))
        else:
            out['druck'] = A.druck(eins('id'))
    elif was == 'rolle':
        import werkstatt_verbrauch
        out['rolle'] = werkstatt_verbrauch.rolle(((q or {}).get('id') or [''])[0])
    elif was == 'filament':          # (the form of a spool: makers, product lines, colours, and what the chosen one needs)
        import werkstatt_filamentdb as FD
        out.update(FD.auswahl(*(((q or {}).get(k) or [''])[0][:120] for k in ('hersteller', 'sorte', 'stoff', 'farbe', 'name'))))
    elif was in ('lauf', 'ding'):
        import werkstatt_bestand as S
        import werkstatt_werkstueck as WS
        eins = ((q or {}).get('id') or [''])[0]
        out[was] = S.lauf(eins) if was == 'lauf' else WS.ding(eins)
    elif was == 'aufbau':          # (vibe-aufbau.js: what an order is made of and what it lies on)
        import werkstatt_aufbau as AU
        out['aufbau'] = AU.stand(((q or {}).get('mappe') or [''])[0])
    elif was == 'verlegen':          # (vibe-verlegen.js: another place for an order in its board)
        import werkstatt_verlegen as VL
        eins = lambda k: ((q or {}).get(k) or [''])[0]
        out['verlegen'] = VL.stand(eins('mappe'), [int(eins('x')), int(eins('y'))] if re.fullmatch(r'-?\d{1,4},-?\d{1,4}', eins('x') + ',' + eins('y')) else None)
    elif was in ('opfer', 'opferstueck'):          # (vibe-opferstueck.js)
        import werkstatt_opferstueck as OP
        if was == 'opfer':
            out.update(opfer=OP.stand())
        else:          # (measuring and the way to stop everything are on its page too)
            import werkstatt_fahren as FA
            import werkstatt_fraesjob as J
            s = OP.ding(((q or {}).get('id') or [''])[0], ((q or {}).get('fuer') or [''])[0])
            out.update(stueck=s, lauf=J._nebenher() if F.V.VIBEMILL else None, fahren=FA.stand() if s['aktiv'] and F.V.VIBEMILL else None)
    elif was == 'rechnen':
        out['knecht'] = _knecht()
    elif was == 'werkbankvorab':          # (The user looks at a project nobody has drawn as a whole: its parts are put together meanwhile.)
        import werkstatt_projekte as PJ
        import werkstatt_zusammenbau
        n = ((q or {}).get('name') or [''])[0]
        if PJ._gibt(n):
            werkstatt_zusammenbau.vorab(n)
    elif was == 'drei':          # (vibe-drei.js)
        import werkstatt_drei
        out['drei'] = werkstatt_drei.stand(q or {})
    elif was == 'leiste':          # (the bar on every page, vibe-leiste.js. seit: held open until something is different, werkstatt_ruf.py)
        seit = ((q or {}).get('seit') or [''])[0]
        out.update(RUF.warte(seit[:40]) if seit else RUF.stand())
    elif was == 'kurz':          # (the start page: one line each, and never slower than the page itself)
        d = MD.drucker()
        out.update(fraese=F.kurz(), drucker={k: d.get(k) for k in ('z', 'text', 'prozent', 'rest_min', 'um', 'name', 'sagt', 'titel', 'schau')} if d else None, meldungen=MD.offen(), tisch=_haertet())
    else:
        import werkstatt_kamera as KM
        g = G.stand()
        import werkstatt_kanaele
        out.update(geraete=g, kanaele=werkstatt_kanaele.stand(), kameras=dict(F.kameras(), drucker=KM.bereit() and bool((g.get('drucker') or {}).get('an'))))          # (the feeds there are, small under their machine)
    return out


def tat(d, h=None):
    try:
        if str(d.get('bereich') or '') == 'einstellungen':
            import werkstatt_einstellungen as EI
            r = EI.tat(str(d.get('was') or ''), d, h)
            return dict(r if 'angebot' in r or 'mcp' in r else dict(einstellungen=r), jetzt=time.time())
        if d.get('bereich') == 'historie':
            import werkstatt_historie
            return dict(historie=werkstatt_historie.tat(d), jetzt=time.time())
        return _tat(d)
    finally:
        RUF.wach()          # (what it did to a machine is on every page at once)


def _tat(d):
    """one order: {bereich, was, …}; what each area takes stands in its own module"""
    bereich, was = str(d.get('bereich') or ''), str(d.get('was') or '')
    if bereich == 'musik':
        import werkstatt_musik as M
        return dict(jetzt=time.time(), musik=M.tat(was, d))
    if bereich == 'kanaele':          # (the three switches: announcement, yellow light, push)
        import werkstatt_kanaele as KA
        return dict(KA.tat(was, d), jetzt=time.time())
    if bereich == 'bestand':
        import werkstatt_bestand as S
        return S.tat(was, d)
    if bereich == 'einkauf':
        import werkstatt_einkauf as EK
        return dict(einkauf=EK.antwort(str(d.get('pid') or ''), was, True, d.get('d')), jetzt=time.time())
    if bereich == 'hand':          # (The user's own steps: done, hard enough, filmed)
        import werkstatt_hand as H
        return dict(H.tat(was, d), jetzt=time.time())
    if bereich == 'opfer':
        import werkstatt_opferstueck as OP
        return dict(OP.tat(was, d), jetzt=time.time())
    if bereich == 'aufbau':
        import werkstatt_aufbau as AU
        return dict(AU.tat(was, d), jetzt=time.time())
    if bereich == 'harz':
        import werkstatt_harz as HZ
        return dict(HZ.tat(was, d), jetzt=time.time())
    if bereich == 'verlegen':
        import werkstatt_verlegen as VL
        return dict(VL.tat(was, d), jetzt=time.time())
    if bereich == 'stifte':          # (the pins stand beside an order's holes: the card on its page)
        import werkstatt_stifte as SF
        return dict(SF.tat(was, d), jetzt=time.time())
    if bereich == 'rest':          # (the board that is left over: vibe-rest.js)
        import werkstatt_rest as RE
        return dict(RE.tat(was, d), jetzt=time.time())
    if bereich == 'dateien':
        return dict(jetzt=time.time(), dateien=D.tat(was, d))
    if bereich == 'projekt':          # (vibe-projekt.js)
        import werkstatt_projekt as PT
        import werkstatt_projekte as PJ
        if was == 'drucken':          # (one order for all its prints that were made for another printer)
            return dict(PT.drucken(str(d.get('name') or ''), str(d.get('tun') or ''), d), jetzt=time.time())
        if was == 'werkbank':          # (nobody has drawn it as a whole: its model is put together out of what was made)
            import werkstatt_zusammenbau
            return dict(jetzt=time.time(), werkbank=werkstatt_zusammenbau.hin(str(d.get('name') or '')))
        if was == 'modell':          # (another version of its model: werkstatt_uebernehmen.nimm)
            import werkstatt_uebernehmen
            werkstatt_uebernehmen.nimm(str(d.get('name') or ''), str(d.get('datei') or ''))
            return dict(jetzt=time.time(), projekt=PT.blatt(str(d.get('name') or '')))
        if was in ('slicen', 'laden'):          # (what comes next in it: werkstatt_naechstes.py)
            import werkstatt_naechstes
            werkstatt_naechstes.tat(str(d.get('name') or ''), was)
            return dict(jetzt=time.time(), projekt=PT.blatt(str(d.get('name') or '')))
        if was != 'archiv':
            raise ValueError('Das gibt es hier nicht.')
        return dict(PJ.archiv(str(d.get('name') or ''), bool(d.get('an'))), jetzt=time.time())
    if bereich == 'blatt':          # (A view the user has turned, as a photo: werkstatt_ansicht.py)
        import werkstatt_blatt
        return dict(jetzt=time.time(), blatt=werkstatt_blatt.tat(was, d))
    if bereich == 'verbrauch':
        import werkstatt_verbrauch
        return werkstatt_verbrauch.tat(was, d)
    if bereich == 'archiv':
        import werkstatt_archiv
        return werkstatt_archiv.tat(was, d)
    if bereich == 'geraete':
        return dict(jetzt=time.time(), geraete=G.tat(d))
    if bereich == 'fraese':
        r = F.tat(was, d)
        return dict(jetzt=time.time(), bits=r) if isinstance(r, list) else dict(jetzt=time.time(), fraese=r)
    if bereich == 'film':
        import werkstatt_film as FI
        return dict(FI.tat(was, d), jetzt=time.time())
    if bereich == 'fraesjob':
        import werkstatt_fraesjob as J
        return dict(J.tat(was, d), jetzt=time.time())
    if bereich == 'fahren':          # (moving by hand, the fourth axis, measuring)
        import werkstatt_fahren as FA
        return dict(FA.tat(was, d), jetzt=time.time())
    if bereich == 'handlaser':
        import werkstatt_handlaser as HL
        return dict(HL.tat(was, d), jetzt=time.time())
    if bereich == 'meldungen':
        return dict(jetzt=time.time(), meldungen=MD.tat(was, d))
    if bereich == 'drucker':
        return dict(jetzt=time.time(), netz=NETZ.tat(was, d))
    if bereich == 'push':
        import werkstatt_push as PU
        return dict(jetzt=time.time(), push=PU.tat(was, d))
    if bereich == 'rechnen':
        try:
            if was == 'turbo':          # (A turbo mode the user can switch on when the laptop is guaranteed not to be used for anything else. The service then keeps hardly any memory free there.)
                _rk('/kontingent', 'PUT', {'%s_TURBO' % ('MAC' if d.get('wer') == 'mac' else 'PC'): 'ja' if d.get('an') else 'nein'})
            elif was == 'pc':          # (The user's PC as a second computer: the service only keeps the switch, whoever places a job reads it.)
                _rk('/kontingent', 'PUT', {'%s_ERLAUBT' % ('MAC' if d.get('wer') == 'mac' else 'PC'): 'ja' if d.get('an') else 'nein'})
            elif was == 'nochmal':
                import werkstatt_rechenfehler as RF
                ids = [str(i) for i in d.get('ids') or []][:40]
                l = [j for j in _rk('/jobs').get('jobs') or [] if j.get('id') in ids]
                if not l:
                    raise ValueError('Diese Rechnung ist schon weg.')
                for j in reversed(l):
                    RF.nochmal(j)
            elif was == 'ab':
                j = next((j for j in _rk('/jobs').get('jobs') or [] if j.get('id') == d.get('id')), None)
                if not j or (j.get('etiketten') or {}).get('quelle') != 'vibefab':
                    raise ValueError('Diese Rechnung gehört nicht zu vibeFab.')
                _rk('/jobs/' + j['id'], 'DELETE', token=True)
            else:
                raise ValueError('Das gibt es hier nicht.')
        except OSError as e:
            raise ValueError('Der Rechenserver antwortet nicht.') from e
        return dict(jetzt=time.time(), knecht=_knecht())
    raise ValueError('Das gibt es hier nicht.')


KLEIN = ("import sys,io;from PIL import Image;i=Image.open(io.BytesIO(sys.stdin.buffer.read())).convert('RGBA');h=Image.new('RGBA',i.size,'white');h.alpha_composite(i);h=h.convert('RGB');"
         "h.thumbnail((560,560));h.save(sys.stdout.buffer,'JPEG',quality=84)")
# The drawn pieces have no background of their own (vibemill's pictures, the plates of the print files): cut to the piece and left like that, it stands whole on any card, by day and by night.
FREI = ("import sys,io;from PIL import Image,ImageChops;i=Image.open(io.BytesIO(sys.stdin.buffer.read())).convert('RGBA');w,h=i.size;e={i.getpixel(p) for p in ((0,0),(w-1,0),(0,h-1),(w-1,h-1))}\n"
        # (Our plates used to be drawn on one flat grey: that color goes.)
        "if len(e)==1 and list(e)[0][3]==255: d=ImageChops.difference(i.convert('RGB'),Image.new('RGB',i.size,list(e)[0][:3])).split();i.putalpha(ImageChops.lighter(ImageChops.lighter(d[0],d[1]),d[2]).point(lambda x:255*(x>2)))\n"
        "i=i.crop(i.getchannel('A').point(lambda x:255*(x>9)).getbbox() or (0,0,*i.size));"
        "i.thumbnail((int(sys.argv[1]),)*2);i.save(sys.stdout.buffer,'WEBP',quality=86)")


def _klein(schluessel, roh, frei=''):
    """a small copy of a big picture, made once (the phone shows forty of them). frei: without a background ('gross': sharp enough for the whole width)"""
    import hashlib
    art, endung, anfang, tun = ('image/webp', '.webp', b'RIFF', FREI) if frei else ('image/jpeg', '.jpg', b'\xff\xd8', KLEIN)
    f = BILDER / (hashlib.sha256((schluessel + ('|gross' if frei == 'gross' else '')).encode()).hexdigest()[:24] + endung)
    if f.is_file():
        return art, f.read_bytes()
    typ, b = roh()
    with _malen:
        r = subprocess.run([os.environ.get('BOARD_CAD_PYTHON') or 'python3', '-I', '-c', tun, '1400' if frei == 'gross' else '560'], input=b, capture_output=True, timeout=40)
    if r.returncode or not r.stdout.startswith(anfang):
        return typ, b
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_bytes(r.stdout)
    return art, r.stdout


def datei(was, q):
    """GET /werkstatt/bild?was=… -> (type, bytes, how long the browser may keep it)"""
    eins = lambda k: (q.get(k) or [''])[0]
    if was == 'fraese':
        return (*F.kamera(), 'no-store')
    if was == 'druckdatei':          # (the plate's picture out of a print file on the server)
        d, roh = eins('d'), lambda: D.bild(eins('d'))
        return (*(roh() if eins('gross') else _klein('druckdatei|%s|%s' % (d, eins('v')), roh, eins('frei'))), 'private, max-age=86400')
    if was == 'zweite':          # (the iPad's pictures are big: the card gets a smaller copy, the whole screen the original)
        typ, b = F.zweites_bild(eins('mappe'))
        if not eins('gross'):
            r = subprocess.run([os.environ.get('BOARD_CAD_PYTHON') or 'python3', '-I', '-c', "import sys,io;from PIL import Image,ImageOps;i=Image.open(io.BytesIO(sys.stdin.buffer.read()));i.draft('RGB',(1000,1000));i=ImageOps.exif_transpose(i);i.thumbnail((1000,1000));i.save(sys.stdout.buffer,'JPEG',quality=80)"],
                               input=b, capture_output=True, timeout=20)
            b = r.stdout if not r.returncode and r.stdout.startswith(b'\xff\xd8') else b
        return typ, b, 'no-store'
    if was in ('drucker', 'druck'):
        return (*G.bild(was), 'no-store')
    if was == 'schau':
        import werkstatt_schaubild as B
        return (*B.bild(eins('mappe'), eins('datei'), eins('n') or 0, bool(eins('klein'))), 'private, max-age=600')
    if was == 'musik':
        import werkstatt_musik as M
        return (*M.bild(eins('id')), 'private, max-age=86400')
    if was == 'titelbild':          # (werkstatt_titelbild.py)
        import werkstatt_titelbild
        return (*werkstatt_titelbild.datei(eins('p'), eins('k')), 'private, max-age=31536000, immutable')
    if was == 'archivkorb':
        import werkstatt_archivkorb
        return (*werkstatt_archivkorb.bild(eins('k')), 'private, max-age=86400')
    if was == 'papierkorb':
        import werkstatt_papierkorb
        return (*werkstatt_papierkorb.bild(eins('k')), 'private, max-age=86400')
    if was == 'ansicht':          # (A picture the user has had made: werkstatt_ansicht.liste)
        import werkstatt_ansicht
        f = werkstatt_ansicht.finde(eins('k'))
        if not f:
            raise LookupError('Dieses Bild gibt es nicht mehr.')
        roh = lambda: ('image/jpeg', f.read_bytes())
        return (*(_klein('ansicht|' + f.stem, roh) if eins('klein') else roh()), 'private, max-age=31536000, immutable')
    if was == 'drei':          # (a shape to turn with a finger: werkstatt_drei.py)
        import werkstatt_drei
        return (*werkstatt_drei.datei(eins('k')), 'private, max-age=31536000, immutable')
    if was == 'titelkarte':          # (how the title of a project's film will look)
        import werkstatt_projektfilm
        return (*werkstatt_projektfilm.titelkarte(eins('projekt'), int(eins('nr')) if eins('nr').isdigit() else 0), 'private, max-age=3600')
    if was == 'ganz':          # (the finished whole: werkstatt_ganzbild)
        import werkstatt_ganzbild as PJ
        holen = lambda: PJ.bild(eins('p'), eins('n') or 0)
        return (*(_klein('ganz|%s|%s|%s' % (eins('p'), eins('n'), eins('v')), holen, 'gross' if not eins('klein') else '1')), 'private, max-age=604800')
    if was == 'modellbild':          # (a version of its model, as its session has drawn it)
        import werkstatt_ganzbild
        q = werkstatt_ganzbild.modellbild(eins('p'), eins('datei'))
        return (*_klein('modell|%s|%s' % (q, q.stat().st_mtime_ns), lambda: ('image/png', q.read_bytes()), ''), 'private, max-age=86400')
    if was == 'projekt':          # (a drawing of a whole project; v in the address is the file's time)
        import werkstatt_projekte as PJ
        holen = lambda: PJ.bild(eins('p'), eins('n') or 0)
        return (*(_klein('projekt|%s|%s|%s' % (eins('p'), eins('n'), eins('v')), holen, 'gross' if not eins('klein') else '1')), 'private, max-age=604800')
    if was == 'zeitachse':          # (VibeZeit.karte; v in the address is the mark of its content)
        import werkstatt_zeit
        return 'application/octet-stream', werkstatt_zeit.daten(eins('mappe'), eins('datei')), 'private, max-age=31536000, immutable'
    if was == 'projektdatei':          # (a file out of a project's folder)
        import werkstatt_projekt as PT
        roh = (lambda: PT.vorschau(eins('p'), eins('d'))) if eins('bild') else lambda: PT.datei(eins('p'), eins('d'))
        return (*(_klein('projektdatei|%s|%s%s' % (eins('p'), eins('d'), '|bild' if eins('bild') else ''), roh) if eins('klein') and not eins('d').lower().endswith('.svg') else roh()), 'private, max-age=600')
    if was == 'stueck':
        m, n = eins('mappe'), eins('name')
        if m == 'druck':          # (the plate's picture out of the print file, asked for in the same words: werkstatt_druckbild)
            return (*(D.bild(n) if eins('gross') else _klein('druckdatei|%s|%s' % (n, eins('v')), lambda: D.bild(n), eins('frei'))), 'private, max-age=86400')
        if eins('gross'):
            return (*F.bild(m, n), 'private, max-age=600')
        return (*_klein('%s|%s|%s' % (m, n, eins('v')), lambda: F.bild(m, n), eins('frei')), 'private, max-age=86400')
    if was == 'archiv':          # (v in the address is the mark of its content)
        import werkstatt_archiv as A
        return (*A.bild(eins('id'), eins('art')), 'private, max-age=31536000, immutable')
    if was == 'aufbau':          # (vibemill's drawing of how the board lies)
        import werkstatt_fraesjob as J
        return (*J.aufbau(eins('mappe'), eins('name')), 'private, max-age=600')
    if was == 'handbild':          # (A time lapse of the user's own work: the newest picture of a step, or one of a recording)
        import werkstatt_hand as H
        if eins('ident'):
            return (*H.letztes(eins('ident')), 'no-store')
        w = H.bildweg(eins('p'), eins('s'))
        return (*_klein('hand|' + w.name, lambda: ('image/jpeg', w.read_bytes())), 'private, max-age=86400')
    if was == 'ipadbild':          # (vibe-film.js: what the iPad saw during this job)
        import werkstatt_film as FI
        n, roh = FI.ipadbild(eins('mappe'), eins('job'))
        return (*_klein('ipad|' + n, roh), 'private, max-age=86400')
    if was == 'anleitung' and eins('n'):
        return (*F.heftseite(eins('v'), eins('n') if eins('n').isdigit() else 0), 'private, max-age=31536000, immutable')
    if was == 'anleitung':
        return (*F.pdf(eins('mappe')), 'private, max-age=300')
    if was == 'ding':          # (a photo of something in the stock: its name never changes its content)
        import werkstatt_bestand as S
        return (*S.bild(eins('id'), bool(eins('klein'))), 'private, max-age=31536000, immutable')
    if was == 'werkstueck':
        import werkstatt_werkstueck as WS
        return (*WS.datei(eins('id'), eins('n')), 'private, max-age=86400' if eins('v') else 'no-store')
    raise LookupError('Dieses Bild gibt es nicht.')
