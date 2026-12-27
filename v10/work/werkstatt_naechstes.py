"""vibeFab: what comes next in a project, and what has been made of it already. For every project, native or not, jobs that already ran are shown, and a suggestion may be made to slice or precompute the next part in the chain.

  liste(ordner, st, drucke)   -> [dict(was, name, text, knopf, …)]: at most three, what goes on at once first
      was   fraesen  a job lies ready (mappe, datei)          laden   plates are sliced and not on the printer yet (one button for all)
            start    a plate lies on the printer: start it there      drucken  a print file that has never run (archiv)
            slicen   parts of the design that no plate holds yet           rechnet  that is being done right now
  tat(ordner, was)     the two buttons that do something: 'slicen', 'laden'

Fixed rules, no model asked: what is on a machine is no suggestion, what a newer version has replaced neither."""
import time

import projects as P
import werkstatt_dateien as D
import werkstatt_drucker as DR
import werkstatt_projektfilm as PF


def pid(ordner):
    return next((x['pid'] for n, x in D._projekte().items() if PF._gleich(n) == PF._gleich(ordner)), '')


def _dauer(m):
    m = round(m or 0)
    return '%d h %02d min' % divmod(m, 60) if m >= 60 else '%d min' % m if m else ''


def _worte(*l):
    return ' · '.join(x for x in l if x)


def _und(l, n=2):
    return ', '.join(l[:n]) + (' und %d weitere' % (len(l) - n) if len(l) > n else '')


def wege(rows):
    """into the list of projects: every card opens the project's page, whatever it came from and however far it is"""
    from urllib.parse import quote
    je = {x['pid']: n for n, x in D._projekte().items()}
    for r in rows:
        n = je.get(r.get('id'))
        if n and not r.get('url'):
            r['url'] = '/werkstatt#projekt=' + quote(n, safe='')
    return rows


# ---------------------------------------------------------------- what comes next
def _platten(p):
    """of a project made here: its plates as they stand, and the parts without one"""
    import werkstatt_druckfertig as DF
    import werkstatt_selbst as S
    with P.database() as db:
        s = DF.stand(db, p)
    l, out = s['platten'], []
    bereit, liegt, unterwegs = ([q for q in l if q['stufe'] == z] for z in ('bereit', 'geladen', 'wartet'))
    unterwegs += [q for q in l if q['stufe'] == 'laedt']
    if liegt:
        out.append(dict(was='start', name=liegt[0]['name'], text='Liegt auf dem %s, Start am Drucker' % DR.kurz(), schau=liegt[0].get('schau')))
    if unterwegs:
        out.append(dict(was='rechnet', name=unterwegs[0]['name'], text='Geht gerade auf den ' + DR.kurz(), schau=unterwegs[0].get('schau')))
    if bereit:
        out.append(dict(was='laden', name=_und([q['name'] for q in bereit]), text=_worte('Geslict', _dauer(sum(q['minuten'] or 0 for q in bereit)), '%d g' % round(sum(q['gramm'] or 0 for q in bereit))), knopf='Auf den X2D', schau=bereit[0].get('schau')))
    if s['laeuft'] or 'drucken' in S.stand(p)['rechnet']:
        out.append(dict(was='rechnet', name=_und(s['offen']) or 'Druckplatten', text='Wird geslict'))
    elif s['offen']:
        out.append(dict(was='slicen', name=_und(s['offen']), text='Noch nicht geslict', knopf='Slicen'))
    return out


def liste(ordner, st, drucke):
    out = []
    for s in st:
        n = s.get('naechster') or {}
        if s.get('rest') and not s.get('alt') and not s.get('frage') and n.get('datei') and n.get('z') != 'laeuft':
            out.append(dict(was='fraesen', name=n.get('voll') or n.get('name') or '', text=_worte(s.get('teil') if len(st) > 1 else '', _dauer(n.get('min'))), mappe=n.get('mappe') or s['id'], datei=n['datei'], schau=s.get('schau')))
    p = pid(ordner)
    if p:
        try:
            out += _platten(p)
        except Exception as e:          # (its page comes without the suggestion then)
            print('naechstes %s: %s: %s' % (ordner, type(e).__name__, str(e)[:200]), flush=True)
    else:
        out += [dict(was='drucken', name=f['name'], text='Noch nicht gedruckt', archiv=f['archiv'], schau=f.get('schau')) for f in drucke if f['z'] == 'offen' and f.get('archiv')]
    return out[:3]


def tat(ordner, was):
    p = pid(ordner)
    if not p:
        raise LookupError('Dieses Projekt wird hier nicht weitergebaut.')
    if was == 'slicen':
        import werkstatt_selbst as S
        S.anstossen(p)
        time.sleep(.5)
    elif was == 'laden':
        import werkstatt_druckfertig as DF
        with P.database() as db:
            DF.laden(db, p)
    else:
        raise ValueError('Das gibt es hier nicht.')
