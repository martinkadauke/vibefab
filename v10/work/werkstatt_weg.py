"""vibeFab: the path a project takes through the workshop, from what lies ready to the finished thing: every step of every machine and of the hands, what waits for what, and what can run side by side. Independent parts of a project, for example one 3D-printed and one milled, can be made at the same time, and a project can have two or more parallel strands depending on how many disciplines it involves.

  stand(name)      -> dict(art, spuren, schritte, dauer, warten, jetzt, zugleich, liest)
      spuren       the lanes there is work in: fraese, x2d, tisch. One mill, one printer, one pair of hands: within a lane things run one after the other, the lanes run side by side
      schritte     [{id, spur, art, name, unter, min, warten_h, z, nach: [ids], t0, t1, t2, weg: is it on the longest chain, geh, schau, ...}] in the order they come
      z            fertig · laeuft · haertet (uhr) · frei (nothing holds it back) · wartet (auf: what for)
      art          'makera': all of it is done at the mill and beside it, one chain. Then the whole piece in 3D says it better (vibe-zeit.js); else 'mehr'

What a step waits for is only ever something real: the job before it on the same board, the parts it takes into the hand, what has to be bought for it, or one of the few reasons a machine waits for another or for the hands (werkstatt_ablauf.py).
A busy lane is not waiting: it only says when a step can come. t0, t1, t2: minutes from now when it begins, when hands or machine are free again, when it is hard or dry, if everything goes on without a break."""
import re
import time

import projects as P
import werkstatt_projekt as PT

SPUREN = ('fraese', 'x2d', 'tisch')
UNKLAR = 30          # (min) for a machine's step nobody has reckoned yet
GUSSZEUG = re.compile(r'harz|gieß|farbpast|pigment', re.I)


def _neu(ident, spur, art, name, **k):
    return dict(dict(id=ident, spur=spur, art=art, name=name, unter='', min=0, warten_h=0, z='offen', nach=[], geh=None, schau=None, teile=[]), **k)


# ---------------------------------------------------------------- an order at the mill
ARTWORT = {'versiegeln': 'versiegeln', 'giessen': 'giessen'}


def _auftrag(mid, teil, fertig):
    """the jobs of an order and what is done by hand between them, one after the other"""
    import werkstatt_fraesjob as FJ
    import werkstatt_hand as H
    out, vor = [], []
    m = FJ.mappe(mid)
    roh = {}
    for j in m.get('jobs') or []:
        if j.get('aus'):
            continue
        wo = j.get('mappe') or m['id']
        if wo not in roh:
            roh[wo] = {x.get('datei'): x for x in FJ._voll(wo).get('dateien') or []}
        r = roh[wo].get(j['datei']) or {}
        z = 'fertig' if fertig else {'fertig': 'fertig', 'laeuft': 'laeuft'}.get(j['z'], 'offen')
        s = _neu('f|%s|%s' % (wo, j['datei']), 'fraese', 'laser' if j.get('laser') else 'fraesen', j['name'], unter=teil, min=j.get('min') or 0, z=z, nach=vor, geh=dict(was='job', mappe=wo, datei=j['datei']), wz=j.get('wz'), mappe=wo, datei=j['datei'])
        if j.get('hand'):
            messen = bool(r.get('messen'))
            s.update(wort=r.get('wartet') or '', spur='fraese' if messen or r.get('ort') == 'Fräse' else 'tisch', art='messen' if messen else ARTWORT.get(r.get('art')) or ('giessen' if any(x.get('rolle') == 'harz' for x in r.get('material') or []) else 'sonst'), min=r.get('dauer_min') or 10, warten_h=r.get('aushaerten_h') or 0,
                     farben=(r.get('guss') or {}).get('farben') or [], mix=H.mischen(r.get('material'), r.get('mischung'), r.get('mischung_nach')))
            u = H.uhr(r.get('erledigt') if isinstance(r.get('erledigt'), dict) else None, r.get('wartet') or '')
            if u and not fertig:
                s.update(uhr=u, z='fertig' if u['fertig'] else 'haertet')
            if r.get('parallel'):          # (done by hand while the mill keeps running)
                out.append(s)
                continue
        out.append(s)
        vor = [s['id']]
    return out


def _geplant(pid, key, name, text, laeuft):
    """a part that has not been handed to the mill: its jobs as the plan has them, and the pours between them"""
    import werkstatt_cam as C
    import werkstatt_einlage as EIN
    import werkstatt_mischung as MI
    geh = dict(was='url', url='/p/%s/#vibe=fertigen' % pid)
    with P.database() as db:
        f = EIN.folge(db, pid).get(key)
        d = C.liste(db, pid).get(key) or {}
    if not f:
        return [_neu('w|%s|%s' % (pid, key), 'fraese', 'fraesen', name, unter=text, min=d.get('minuten') or 0, geh=geh, teile=[key], z='laeuft' if laeuft else 'offen', plan=laeuft)]
    out, vor, h = [], [], MI.harz()
    alle = C._seiten(pid, dict(teil=key), None, f)
    turm = bool(EIN.tuerme(f, C._jetzt(pid, f)))
    for n, (s, q) in enumerate(zip(f['stufen'], alle), 1):
        i = 'w|%s|%s' % (pid, q['key'])
        out.append(_neu(i, 'fraese', 'fraesen', EIN.kurz(f, n) + (' fräsen' if s['teile'] else ''), unter=name, min=round((q['e'][1].get('minuten') if q['e'] else 0) or 0), geh=geh, nach=vor))
        vor = [i]
        if n == 1 and turm:
            out.append(_neu(i + '~t', 'fraese', 'messen', 'Türme antasten', unter=name, min=5, nach=vor, geh=geh))
            vor = [i + '~t']
        if s['teile']:
            l = EIN.farben(f, s)
            hart = int((h or {}).get('haerten_h') or EIN.HAERTEN)
            r = [MI.rechne(ml, wort, h) for wort, _, ml, _ in l]
            mix = dict(teile=[dict(was=w, name=n_, menge=m, einheit=e) for q_ in r if q_['a'] is not None for w, n_, m, e in (('Harz', h['name'], q_['a'], q_['einheit']), *((('Farbe', q_['farbe'], q_['pigment'], 'g'),) if q_['pigment'] else ()), ('Härter', h['name'], q_['b'], q_['einheit']))],
                       mischung=h['mischung'].replace(':', ' : '), nach='Volumen' if h.get('nach') == 'volumen' else 'Gewicht') if h else None
            out.append(_neu(i + '~v', 'tisch', 'versiegeln', 'Taschen versiegeln', unter=name, min=20, warten_h=MI.KLEBT_H, wort='zieht an', nach=vor, geh=geh))
            out.append(_neu(i + '~g', 'tisch', 'giessen', EIN._und(EIN._namen(f, s['teile'])) + ' gießen', unter=name, min=30, warten_h=hart, nach=[i + '~v'], geh=geh, farben=[x or '#dfe8ea' for _, x, _, _ in l], mix=mix, ml=round(sum(q_['mit'] for q_ in r), 1)))
            vor = [i + '~g']
            if turm:
                out.append(_neu(i + '~n', 'fraese', 'messen', 'Türme nachmessen', unter=name, min=5, nach=vor, geh=geh))
                vor = [i + '~n']
    for s in out:
        s['teile'] = [key]
    out[-1]['teile'] = [key, *(k for s in f['stufen'] for k in s['teile'])]
    if laeuft:
        for s in out:
            s['plan'] = True
    return out


# ---------------------------------------------------------------- everything there is to do
def _bestandteile(pid):
    """{order at the mill: [the components it makes]}"""
    l = (PT._wb.get(pid) or (0, {}))[1].get('teile') or []
    out = {}
    for g in l:
        m = (g.get('vibemill') or {}).get('mappe')
        if m:
            out.setdefault(m, []).extend(g.get('ids') or [g['key']])
        if g.get('mit'):          # (burnt into another part, in the same order: whoever needs it needs that one's jobs)
            out.setdefault('mit|' + g['mit']['teil'], []).extend(g.get('ids') or [g['key']])
    return out


def _maschinen(name, b, pid):
    """out of the page's own list of parts, so that both can never say two things"""
    drucke = {('d|' + (f.get('archiv') or f['d'])): f for f in PT.roh(name)['drucke']}
    platten = {}
    if pid:
        import werkstatt_druckfertig as DF
        with P.database() as db:
            u = DF.stand(db, pid)
        platten = {a['datei']: a for a in u['platten']}
    else:
        u = dict(offen=[])
    wessen = _bestandteile(pid) if pid else {}
    fertig_heisst = {t['name'] for t in b['teile'] if t['z'] == 'fertig'}
    out = []
    for t in b['teile']:
        if t['z'] in ('alt', 'datei') and not (t['z'] == 'alt' and t['id'].startswith('f|') and t['text'].startswith('Gefräst')):
            continue
        art, rest = t['id'].split('|', 1)
        if art == 'f':
            try:
                l = _auftrag(rest, t['name'], t['z'] == 'fertig')
            except (LookupError, KeyError, OSError, ValueError, RuntimeError) as e:
                print('weg %s: %s: %s' % (rest, type(e).__name__, str(e)[:160]), flush=True)
                continue
            for s in l:
                s.update(schau=t.get('schau'), teil=t['name'], teile=wessen.get(rest) or [])
            out += l
        elif art == 'w':
            p, key = rest.split('|', 1)
            l = _geplant(p, key, t['name'], t['text'], t['z'] == 'laeuft')
            l[-1]['teile'] = [*l[-1]['teile'], *wessen.get('mit|' + key, ())]
            for s in l:
                s.update(teil=t['name'], modell=t.get('modell') or '', **(dict(nein=t['text']) if t['z'] == 'schlecht' else {}))
            out += l
        elif art == 'd':
            if t['z'] == 'schlecht' and t['name'] in fertig_heisst:
                continue
            f = drucke.get(t['id']) or {}
            a = platten.get(str(f.get('d') or '').rsplit('/', 1)[-1]) or {}
            out.append(_neu(t['id'], 'x2d', 'druck', t['name'], unter=t.get('mehr') or '', min=round(f.get('min') or a.get('minuten') or 0), z=dict(fertig='fertig', laeuft='laeuft').get(t['z'], 'offen'), geh=t.get('geh'), schau=t.get('schau'), bild=t.get('bild') or '', teile=list(a.get('teile') or [])))
    if u['offen']:
        out.append(_neu('d?|' + pid, 'x2d', 'druck', u['offen'][0] if len(u['offen']) == 1 else '%d Teile drucken' % len(u['offen']), unter='Noch nicht geslict', teile=list(u.get('offene') or []), geh=dict(was='url', url='/p/%s/#vibe=fertigen' % pid)))
    return out


def _bretter(pid):
    """the circuit boards of its design"""
    import werkstatt_platine as PL
    out = []
    for b in PL.uebersicht(pid):
        fraest = b.get('art') == 'fraesen'
        out.append(_neu('b|%s|%s' % (pid, b['name']), 'fraese' if fraest else 'tisch', 'platine', '%s %s' % (b['sagt'], 'fräsen' if fraest else 'bestellen'), unter='%s Bauteile' % b.get('teile'), min=0, geh=dict(was='url', url='/p/%s/#vibe=platine' % pid), brett=dict(pid=pid, name=b['name'])))
    import werkstatt_plan as PL
    v = PL._load(pid)['versionen']
    if not out and any(t.get('weg') == 'platine' for b in (v[-1]['plan'].get('baugruppen') if v else None) or [] for t in b.get('teile') or []):          # (planned, and nobody has drawn it yet)
        out.append(_neu('b?|' + pid, 'tisch', 'platine', 'Platine entwerfen', geh=dict(was='url', url='/p/%s/#vibe=platine' % pid)))
    return out


def _kauf(pid):
    """what is not there yet: {key: name}"""
    import werkstatt_einkauf as EK
    d = EK._load(pid)
    return {t['key']: t for t in EK.teile(pid) if not t.get('bestand') and t['key'] not in (d.get('haken') or [])}


def _verknuepft(pid, l):
    """the manual steps and what they take into the hand; what is missing for them; and the few reasons for a machine to wait"""
    import werkstatt_ablauf as AL
    import werkstatt_hand as H
    letzte, erste = {}, {}          # (which steps give a part, which ones begin with it: every plate it lies on; of the jobs at the mill the last one, the first one)
    for s in l:
        for t in s['teile']:
            if s['spur'] == 'x2d':
                letzte.setdefault(t, []).append(s['id'])
                erste.setdefault(t, []).append(s)
            else:
                letzte[t] = [n for n in letzte.get(t, ()) if n.startswith('d')] + [s['id']]
                if s['z'] != 'fertig' and all(q['spur'] == 'x2d' for q in erste.get(t, ())):
                    erste.setdefault(t, []).append(s)
    bretter = _bretter(pid)
    hand, kauf, fertig = AL.schritte(pid), _kauf(pid), H.erledigt(pid)
    brauchen = {}
    je, bereitet = {q['k']: q['braucht'] for q in hand}, {}          # ({part: the manual steps that come before it is made})
    for z in AL.zuerst(pid):
        offen_ = [z['vorher']] if z['grund'] == 'vorbereitet' else []
        while offen_:
            k = offen_.pop()
            if k in je and k not in bereitet.setdefault(z['teil'], set()):
                bereitet[z['teil']].add(k)
                offen_ += je[k]
    out = []
    for q in hand:
        i, e = 'p|%s|%s' % (pid, q['k']), fertig.get(q['k'])
        nach = []
        for b in q['braucht']:
            if b in letzte:
                nach += letzte[b]
            elif any(x['k'] == b for x in hand):
                nach.append('p|%s|%s' % (pid, b))
            elif b in kauf:
                brauchen.setdefault(b, []).append(i)
        for t in q['teile']:          # (what it works on has to be there, unless that part is only made ready by it)
            if t in letzte and q['k'] not in bereitet.get(t, ()):
                nach += letzte[t]
        if q['art'] == 'loeten':
            nach += [b['id'] for b in bretter]
        u = H.uhr(e, q.get('wartet') or '')
        out.append(_neu(i, 'tisch', q['art'], q['titel'], min=q['dauer_min'], warten_h=q['warten_h'], wort=q.get('wartet') or '', nach=list(dict.fromkeys(nach)), geh=dict(was='hand', ident=i), teile=[], z='haertet' if u and not u['fertig'] else 'fertig' if e else 'offen', nimmt=q['teile'],
                        mix=H.mischen(q.get('material'), q.get('mischung'), q.get('mischung_nach')), **(dict(uhr=u) if u else {})))
    # what is bought is no step of the way: it says at the step what is still missing there
    for t in kauf.values():
        if str(t['name']).startswith('Brett für '):
            s = next((s for s in l if s['spur'] == 'fraese' and s['z'] != 'fertig' and s.get('teil') == t['name'][10:]), None)
        elif GUSSZEUG.search('%s %s' % (t['name'], t.get('material') or '')):          # (for the pours between the mill jobs; the resin itself is not one of them while it is in stock: werkstatt_einkauf.teile)
            s = next((s for s in l if s['art'] == 'versiegeln' and s['z'] != 'fertig'), None)
        else:
            s = None
        if s:
            brauchen[t['key']] = [s['id']]
    alle = {s['id']: s for s in [*l, *bretter, *out]}
    for k, wer in brauchen.items():
        for w in dict.fromkeys(wer):
            if k in kauf and w in alle and alle[w]['z'] == 'offen':
                alle[w].setdefault('fehlt', []).append(kauf[k]['name'])
    h_ids = {q['k']: 'p|%s|%s' % (pid, q['k']) for q in hand}
    for z in AL.zuerst(pid):
        for s in erste.get(z['teil'], ()):
            if s['z'] not in ('fertig', 'laeuft'):
                mehr = [v for v in ([h_ids[z['vorher']]] if z['vorher'] in h_ids else letzte.get(z['vorher'], ())) if v != s['id'] and v not in s['nach']]
                if mehr:
                    s.update(nach=[*s['nach'], *mehr], grund=dict(text=AL.GRUND[z['grund']], warum=z['warum'], von=mehr))
    return [*l, *bretter, *out]


# ---------------------------------------------------------------- when what can come
def _jetzt(l):
    """what runs has only its rest before it"""
    import werkstatt_fraese as F
    import werkstatt_meldungen as MD
    if any(s['z'] == 'laeuft' and s['spur'] == 'fraese' for s in l):
        f = F.kurz() or {}
        for s in l:
            if s['z'] == 'laeuft' and s['spur'] == 'fraese' and f.get('rest_min') is not None:
                s['min'] = max(1, round(f['rest_min']))
    if any(s['z'] == 'laeuft' and s['spur'] == 'x2d' for s in l):
        d = MD.drucker() or {}
        for s in l:
            if s['z'] == 'laeuft' and s['spur'] == 'x2d' and d.get('rest_min') is not None:
                s['min'] = max(1, round(d['rest_min']))


def ordnen(l, jetzt=None):
    """puts them into time: one thing at once in every lane, what has the longest way behind it first; then goes back from the end along what really held it up -> (steps in their order, minutes until all is done)"""
    jetzt = jetzt or time.time()
    da = {s['id']: s for s in l}
    offen = []
    for s in l:
        s['nach'] = [n for n in dict.fromkeys(s['nach']) if n in da]
        s['weg'] = False
        if s['z'] == 'fertig':
            s.update(t0=0, t1=0, t2=0)
            continue
        s['etwa'] = not s['min'] and s['art'] != 'platine' and s['spur'] != 'tisch'
        s['_d'] = s['min'] or (UNKLAR if s['spur'] != 'tisch' else 5)
        s['_w'] = 60 * (s['warten_h'] or 0)
        if s['z'] == 'haertet':
            s['_d'], s['_w'] = 0, max(0.0, (s['uhr']['bis'] - jetzt) / 60)
        offen.append(s)
    danach = {}
    for s in offen:
        for n in s['nach']:
            danach.setdefault(n, []).append(s)
    rest = {}

    def lang(s, tief=0):          # (how long is the way from here to the end)
        if s['id'] not in rest:
            rest[s['id']] = 0          # (a circle cannot come out of what this is built of; it would end here)
            rest[s['id']] = s['_d'] + s['_w'] + max((lang(q, tief + 1) for q in danach.get(s['id'], ())), default=0)
        return rest[s['id']]
    for s in offen:
        lang(s)
    frei, wann, reihe, warten = dict.fromkeys(SPUREN, (0.0, None)), {s['id']: 0.0 for s in l if s['z'] == 'fertig'}, [], list(offen)
    while warten:
        kann = [s for s in warten if all(n in wann for n in s['nach'])] or warten[:1]
        beginn = lambda s: max([0.0, *([frei[s['spur']][0]] if s['_d'] else []), *(wann.get(n, 0.0) for n in s['nach'])]) if s['z'] not in ('laeuft', 'haertet') else 0.0
        s = min(kann, key=lambda s: (s['z'] not in ('laeuft', 'haertet'), round(beginn(s), 3), -rest[s['id']]))
        t = beginn(s)
        s['_von'] = next((n for n in s['nach'] if t and abs(wann.get(n, -1) - t) < .01), None) or (frei[s['spur']][1] if t and s['_d'] else None)
        s.update(t0=round(t, 1), t1=round(t + s['_d'], 1), t2=round(t + s['_d'] + s['_w'], 1))
        if s['_d']:
            frei[s['spur']] = (t + s['_d'], s['id'])
        wann[s['id']] = t + s['_d'] + s['_w']
        reihe.append(s)
        warten.remove(s)
    ende = max(offen, key=lambda s: s['t2'], default=None)
    n = 0
    while ende and n < 500:
        ende['weg'], ende, n = True, da.get(ende['_von']) if ende['_von'] else None, n + 1
    # what can be begun now, and what the others wait for
    for s in offen:
        if s['z'] == 'offen':
            auf = [da[n] for n in s['nach'] if da[n]['z'] != 'fertig']
            s['z'] = 'wartet' if auf or s.get('fehlt') else 'frei'
            if auf:
                s['auf'] = max(auf, key=lambda q: q['t2'])['name']
    vor = {}

    def davor(i):          # (everything a step has behind it)
        if i not in vor:
            vor[i] = set()
            vor[i] = {q for n in da[i]['nach'] for q in (n, *davor(n))}
        return vor[i]
    for s in l:          # (for the picture: a line only to what stands directly before it)
        s['linie'] = [n for n in s['nach'] if not any(n in davor(m) for m in s['nach'] if m != n)]
    for s in l:
        for k in ('_d', '_w', '_von'):
            s.pop(k, None)
    return [s for s in l if s['z'] == 'fertig'] + reihe, round(max((s['t2'] for s in offen), default=0))


def stand(name):
    import werkstatt_ablauf as AL
    b = PT.blatt(name)
    pid = PT.werkbank(name).get('pid') or ''
    nativ = bool(pid) and not b['geraete']
    l = _maschinen(name, b, pid if nativ else '')
    liest = False
    if nativ:
        try:
            liest = AL.anstossen(pid)
            l = _verknuepft(pid, l)
        except (LookupError, KeyError, ValueError, OSError, RuntimeError) as e:
            print('weg %s: %s: %s' % (name, type(e).__name__, str(e)[:200]), flush=True)
    _jetzt(l)
    l, dauer = ordnen(l)
    vorlaeufig = liest or nativ and not AL.stand(pid)['da'] and AL.lage(pid)[0] is not None          # (what has to be done by hand before a machine may begin is not known, or no longer: then nothing is said to be possible now)
    if vorlaeufig:
        for s in l:
            if s['z'] == 'frei':
                s['z'] = 'offen'
    offen = [s for s in l if s['z'] != 'fertig']
    spuren = [q for q in SPUREN if any(s['spur'] == q for s in (offen or l))]
    maschinen = {q for q in ('fraese', 'x2d') if any(s['spur'] == q for s in l)}
    stuecke = list(dict.fromkeys(s['mappe'] for s in l if s.get('mappe')))
    if nativ and not stuecke and maschinen == {'fraese'}:          # (not handed to the mill yet: the whole of it can be looked at in 3D as soon as it is checked)
        import werkstatt_cam as C
        with P.database() as db:
            stuecke = [k for k in dict.fromkeys(s['id'].split('|')[2].split('~')[0] for s in l if s['id'].startswith('w|')) for k in [C.plan_kennung(db, pid, k)] if k]
        import werkstatt_zeit
        for k in stuecke:
            werkstatt_zeit.vorab(k)
    fehlt = [t['name'] for t in _kauf(pid).values()] if nativ and offen else []          # (all that is still open on the list, so that both always say the same; which step waits for what is stored with the step)
    return dict(name=name, titel=b['titel'], fehlt=dict(namen=fehlt, pid=pid, url='/p/%s/#vibe=kaufen' % pid) if fehlt else None, art='makera' if maschinen == {'fraese'} else 'mehr', spuren=spuren, schritte=l, dauer=dauer, warten=round(60 * sum(s['warten_h'] or 0 for s in offen if s['weg'])), fertig=len(l) - len(offen), gesamt=len(l),
                jetzt=[s['id'] for s in offen if s['z'] in ('laeuft', 'haertet', 'frei')], zugleich=len({s['spur'] for s in offen if s['z'] in ('laeuft', 'frei')}), stuecke=stuecke, liest=liest, vorlaeufig=vorlaeufig)
