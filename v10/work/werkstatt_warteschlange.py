"""vibeFab: everything that still has to be computed, in the order in which it comes. The compute server only ever gets the next piece, so its own queue is nearly always empty: what follows was known to the watchers alone.

  liste()    dict(n: how many pieces, gruppen: [{art: bild | 3d, zweck, titel, was, n, teile: [names]}], min: about how long the pictures take, None when nobody can tell)

Computed in the background and cached for a while: the page asks every few seconds, and going through a thousand jobs takes longer."""
import threading
import time

import werkstatt_drucker as DR
import werkstatt_fraese as F

FRISCH, BENANNT = 25, 400          # (s); only this many are listed by name, but all of them are counted (the count used to stop here too, so the page showed a stale number for hours)
_lock, _merk = threading.Lock(), dict(t=0.0, d=dict(n=0, gruppen=[], min=None), laeuft=False)


def _name(mid, datei, maps):
    """(what it belongs to, what it is) as a person says it"""
    if mid == 'druck':
        import werkstatt_druckbild as DB
        m = DB.ordner(datei)[0]
        return m['titel'] or 'Drucke', m['name']
    if mid == 'bestand':
        import werkstatt_bestand as B
        return 'Bestand', next((B.nenn(x) for x in B.liste() if x['id'] == datei), 'Werkstück')
    m = maps.get(mid) or {}
    j = next((j for j in m.get('jobs') or [] if j.get('datei') == datei), None)
    return str(m.get('titel') or m.get('projekt') or 'Auftrag'), F.voll(j, m) if j else F.jobname(datei)


def _sammle():
    import werkstatt_schaubild as SB
    import werkstatt_zeit as Z
    maps = {m.get('id'): m for m in F._leise('/api/mappen', 45, []) or []}
    roh = [('3d', mid, d) for mid, l in Z.kommt() for d in l] + [('bild', mid, d) for mid, d in SB.kommt()]
    gruppen = []
    for art, mid, datei in roh[:BENANNT]:
        try:
            titel, was = _name(mid, datei, maps)
        except (LookupError, OSError, ValueError, KeyError, TypeError):
            continue
        g = gruppen[-1] if gruppen else None
        if g and (g['art'], g['titel']) == (art, titel):
            g['n'] += 1
            g['teile'].append(was)
        else:
            gruppen.append(dict(art=art, zweck={'3d': '3D-Ablauf', 'bild': 'Blender-Bild'}[art], titel=titel, n=1, teile=[was]))
    for g in gruppen:
        g['was'] = g['teile'][0] if g['n'] == 1 else '%d Jobs' % g['n'] if g['titel'] not in ('Bestand', 'Drucke') else '%d Stück' % g['n']
        g['teile'] = g['teile'][:40]
    import werkstatt_vorschau
    schnell = werkstatt_vorschau.kommt()          # (created by this server itself, a few seconds each: they are looked up here)
    gruppen = [dict(art='film', zweck='Schnellvorschau', titel=n.replace('_', ' '), n=z, teile=[], was='%d Videos' % z if z > 1 else 'Ein Video') for n, z in schnell[:12]] + gruppen
    import werkstatt_x2dvorrat
    alt = werkstatt_x2dvorrat.kommt()
    if alt:
        gruppen.insert(min(len(gruppen), 1 + len(schnell[:12])), dict(art='druck', zweck='Für den %s slicen' % DR.kurz(), titel='Alte Drucke', n=len(alt), teile=alt[:40], was='%d Stück' % len(alt) if len(alt) > 1 else 'Einer'))
    import werkstatt_film
    filme = [x['name'] for x, *_ in werkstatt_film.ohne_film()]
    if filme:
        gruppen.append(dict(art='film', zweck='Zeitraffer', titel='Alte Drucke', n=len(filme), teile=filme[:40], was='%d Filme' % len(filme) if len(filme) > 1 else 'Ein Film'))
    return dict(n=len(roh) + len(alt) + len(filme) + sum(z for _, z in schnell), gruppen=gruppen[:80], min=_dauer(len(roh)) if all(a == 'bild' for a, *_ in roh) else None)          # (how long a 3D run takes hangs on the job: no number is better than a wrong one)


def _dauer(bilder):
    """about how many minutes the pictures still take: as fast as they came in the last hour. None while nobody can tell"""
    if not bilder:
        return None
    try:
        import werkstatt_page as W
        jetzt = time.time()
        e = [(j.get('gestartet') or 0) + (j.get('laufzeit_s') or 0) for j in W._rk('/verlauf?n=200').get('verlauf') or [] if (j.get('etiketten') or {}).get('zweck') in ('Schaubild: Foto', 'Schaubild: Werkstück') and j.get('zustand') == 'fertig']
    except (OSError, ValueError, KeyError, TypeError):
        return None
    e = [t for t in e if jetzt - t < 3600]
    return round(bilder * (jetzt - min(e)) / 60 / len(e)) if len(e) >= 5 else None


def liste():
    def frag():
        try:
            ab = time.time()
            d = _sammle()
            _merk.update(d=d, t=time.time() + min(300, 9 * (time.time() - ab)))          # (looking through all of them may take seconds: a tenth of the time at most)
        except Exception as e:          # (the page of the computers goes on without it)
            print('warteschlange: %s: %s' % (type(e).__name__, str(e)[:200]), flush=True)
            _merk['t'] = time.time()
        finally:
            _merk['laeuft'] = False
    with _lock:
        if not _merk['laeuft'] and time.time() - _merk['t'] > FRISCH:
            _merk['laeuft'] = True
            threading.Thread(target=frag, name='warteschlange', daemon=True).start()
    return _merk['d']
