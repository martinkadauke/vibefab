"""vibeFab: what the user printed out of Bambu Studio or Bambu Handy, as projects.

The files are all in the print archive already. Those that carry a title of their own (from MakerWorld, mostly in English) are put together here by that title: one project with its plates. Nothing is copied.
  liste()        rows for the page of all projects       blatt(key)    one of them: pictures, plates, films
  alle(key, …)   all its plates in another spool, for the X2D, or onto the X2D
Its German name comes from Claude, once per title (archiv_namen.json); it is found under both."""
import json
import os
import threading
import time

import werkstatt_ablage as ABLAGE
import werkstatt_archiv as A

VOR = 'druck:'
NAMEN = ABLAGE.werkstatt('archiv_namen.json')
_lock, _z = threading.Lock(), {'t': 0.0, 'l': None, 'g': {}}

SYSTEM = """Du gibst 3D-Druck-Projekten kurze deutsche Namen. Du bekommst Titel von MakerWorld, meist englisch und voller Zusätze.
deutsch: wie ein Deutscher das Ding in der Werkstatt nennt, 1 bis 4 Wörter, höchstens 34 Zeichen, ohne Werbung, Maße, Druckernamen und Versionen (außer sie gehören zur Sache). Eigennamen bleiben (Dreamcast, Skadis, Benchy).
such: 2 bis 5 deutsche Wörter, unter denen jemand es suchen würde, klein, mit Leerzeichen getrennt.
teile: stehen unter dem Titel Teile (Dateinamen, oft in anderen Sprachen), dann für jedes in derselben Reihenfolge ein deutscher Name aus 1 bis 3 Wörtern (Kasten, Deckel, Trennwand). Sagt der Dateiname nichts, dann „“. Sonst leer."""
SCHEMA = {'type': 'object', 'additionalProperties': False, 'required': ['namen'], 'properties': {'namen': {'type': 'array', 'items': {'type': 'object', 'additionalProperties': False, 'required': ['nr', 'deutsch', 'such', 'teile'],
          'properties': {'nr': {'type': 'integer'}, 'deutsch': {'type': 'string'}, 'such': {'type': 'string'}, 'teile': {'type': 'array', 'items': {'type': 'string'}}}}}}}


def namen():
    try:
        m = NAMEN.stat().st_mtime_ns
        if _z.get('m') != m:
            _z.update(m=m, n=json.loads(NAMEN.read_text(encoding='utf-8')))
        return _z['n']
    except (OSError, ValueError):
        return {}


def gruppen():
    """{key: {titel, von, l: [archive entries], eigen, ordner}}: every project that has no folder below Projects/. Those with a title of their own, and all others too (werkstatt_heimat)"""
    import werkstatt_heimat
    return werkstatt_heimat.tafel()['gruppen']


def titelgruppen():
    """{key: {titel, von, l: [archive entries, plate by plate]}} of what bears a title of its own, the newest first"""
    e = A._lage['e']
    if _z['l'] is not e:
        g = {}
        for x in e:
            if (x.get('d') or {}).get('titel') and not x['projekt'] and x['name'] != 'Ohne Namen' and not x.get('nur'):
                q = g.setdefault(A.hashlib.sha1(A.schlicht(x['name']).encode()).hexdigest()[:12], dict(titel=x['name'], von=x['d'].get('von') or '', l=[]))
                q['l'].append(x)
        for q in g.values():
            q['l'].sort(key=lambda x: (x['platte'] or 0, -x['laeufe'][0]['t']))
        _z.update(l=e, g=g)
    return _z['g']


def titel(q):
    return (namen().get(q['titel']) or {}).get('deutsch') or q['titel']


def _teile(q):
    """the names of its parts as the files have them, each once"""
    return list(dict.fromkeys(A.lesbar(os.path.basename(t))[0] for x in q['l'] for t in x['d'].get('teile') or []))[:14]


def _teil(q, name):
    return ((namen().get(q['titel']) or {}).get('teile') or {}).get(name) or name


def _bild(x, art=''):
    return '/werkstatt/bild?was=archiv&id=%s&art=%s&v=%s' % (x['id'], art, A._bildname(x['datei'], x['d']))


def _bilder(q):
    foto = next((_bild(x, 'f') for x in q['l'] if x['d'].get('foto')), None)
    render = [b.replace('&klein=1', '') for x in q['l'][:9] for b in [A._render(x)] if b]          # (as all other projects: the picture out of Blender first)
    return render + ([foto] if foto else []) + ([] if len(render) == len(q['l'][:9]) else [_bild(x) for x in q['l'] if x['d'].get('bild')][:9])


def liste():
    if not A._lage['e']:
        A._anstossen(0)
    import werkstatt_ganzbild as GB
    import werkstatt_projekte as PR
    import werkstatt_papierkorb
    weg, out, geloescht = PR._weg(), [], werkstatt_papierkorb.bambu()
    for k, q in gruppen().items():
        if VOR + k in geloescht:
            continue
        t, b = max([q.get('t') or 0, *(r['t'] for x in q['l'] for r in x['laeufe'])]), _bilder(q) or GB._bilder(VOR + k) or _liegt(k, q)
        n = titel(q)
        out.append(dict(id=PR.VOR + VOR + k, name=n, url='/werkstatt#projekt=' + VOR + k, foto=b[0] if b else '', zeichnung=False, zuletzt=t, created=t, revision=1, archived=VOR + k in weg, virtuell=True, bambu=True, laeuft=False,
                        stuecke=0, offen=0, drucke=len(q['l']), frueher=False, such=' '.join([(namen().get(q['titel']) or {}).get('such', ''), q['titel'], *(dict.fromkeys(w for x in q['l'] for w in (x['name'], *(A.lesbar(r['roh'])[0] for r in x['laeufe'])) if w != q['titel']))])[:900]))
    return sorted(out, key=lambda p: -p['zuletzt'])


def _liegt(k, q):
    """nothing printed yet: a picture that lies in its folder"""
    import werkstatt_projekt as WP
    return WP._ersatzbild(VOR + k, WP._dateien(VOR + k)) if q.get('ordner') else []


def zu(ident):
    """the project of its own that a print of the archive is a plate of, or ''"""
    return next((VOR + k for k, q in gruppen().items() if any(x['id'] == ident for x in q['l'])), '')


def platte(ident):
    """what one of its plates is called in a list of recordings, or ''"""
    return next((_nenn(q, x) for q in gruppen().values() for x in q['l'] if x['id'] == ident), '')


def _nenn(q, x):
    if q.get('eigen'):          # (different things in one project: each by its own name)
        return x['name'] + (' · Platte %d' % x['platte'] if x['platte'] else '')
    teile = list(dict.fromkeys(_teil(q, A.lesbar(t)[0]) for t in x['d'].get('teile') or []))
    return ' · '.join(t for t in ('Platte %d' % x['platte'] if x['platte'] else '', ', '.join(teile)[:60] if x['platte'] else '') if t) or titel(q)


def gibt(name):
    """right after a start the archive is still being read: a moment, and it is there"""
    if not A._lage['e']:
        A._anstossen(0)
        ende = time.time() + 12
        while not A._lage['e'] and time.time() < ende and not A._lage.get('fehler'):
            time.sleep(.2)
    return str(name)[len(VOR):] in gruppen()


def finde(name):
    gibt(name)
    q = gruppen().get(str(name)[len(VOR):]) if str(name).startswith(VOR) else None
    if not q:
        raise LookupError('Dieses Projekt gibt es nicht mehr.')
    return q


def _platten(q):
    """-> (its plates as prints, their time lapses). q: a group, or dict(titel, l, eigen=True) for prints that belong to a project with a folder"""
    platten, filme = [], []
    for x in q['l']:
        d = A.druck(x['id'])
        an = d.get('anders') or {}
        fertig = an.get('z') == 'fertig'
        teile = [_teil(q, A.lesbar(t)[0]) for t in d.get('teile') or []]
        platten.append(dict(id=x['id'], nr=x['platte'], name=('Platte %d' % x['platte'] if x['platte'] else ', '.join(dict.fromkeys(teile))[:60] or q['titel']), teile=', '.join(dict.fromkeys(teile))[:80] if x['platte'] else '',
                            bild=_bild(x, 'n') + '-' + str(an.get('v')) if fertig else _bild(x, 'k') if x['d'].get('bild') else '', min=an.get('minuten') if fertig else d.get('min'), g=an.get('gramm') if fertig else d.get('g'),
                            fil=[dict(farbe=((an.get('spulen') or {}).get(str(f['n'])) or f).get('farbe'), name=((an.get('spulen') or {}).get(str(f['n'])) or {}).get('name') or (f['profil'] + ' ' + (f['farbname'] or '')).strip().replace('Matte', 'matt'), damals=(f['profil'] + ' ' + (f['farbname'] or '')).strip().replace('Matte', 'matt'), g=(an.get('je') or {}).get(str(f['n']), f['g']) if fertig else f['g']) for f in d['filamente']],
                            t=x['laeufe'][0]['t'], z=x['laeufe'][0]['z'], n=len(x['laeufe']), x2d=d.get('x2d') or '', kann=d.get('kann'), anders=an and {k: an.get(k) for k in ('z', 'prozent', 'text', 'fehler')}))
        for r in d['laeufe']:
            z = (r.get('film') or {}).get('zr') or {}
            if z.get('da'):          # (only what can be played; how big it is, and the way to delete it. A size of "null MB" once showed up)
                filme.append(dict(name=x['name'], titel=platten[-1]['name'], ganz=False, src='/werkstatt/filme/datei?druck=%s&n=%d' % (x['id'], r['n']), bild='/werkstatt/filme/datei?druck=%s&n=%d&bild=1' % (x['id'], r['n']), t=r['t'], mb=z.get('mb'), hoch=False, weg=dict(was='druck_weg', id=x['id'], n=r['n'])))
    import werkstatt_dateien as D
    import werkstatt_umfaerben as U
    import werkstatt_zugehoerig as Z
    aus = U.herkunft()
    for r in A._lage['laeufe'] or []:
        if r['z'] == 'fertig' and (r.get('eigen') or {}).get('pfad'):
            i = aus(r['eigen']['pfad'])
            for p in platten:
                if p['id'] == i:
                    p['gedruckt'] = max(p.get('gedruckt') or 0, r['e'] or r['t'])
    laeuft = Z.neu_aus_lauf()
    for x, p in zip(q['l'], platten):
        runs = [r for r in x['laeufe'] if r['z'] in ('fertig', 'geschickt')]          # (what was sent to the printers before the X2D counts as printed: nobody watched them)
        t = max([p.pop('gedruckt', 0) or 0, *((r['e'] or r['t']) for r in runs)])
        an = laeuft == x['id']
        p.update(z='laeuft' if an else 'fertig' if t else 'schlecht' if x['laeufe'] else 'offen', text='Druckt gerade' if an else 'Gedruckt ' + D._tag(t) if t else 'Abgebrochen ' + D._tag(x['laeufe'][0]['t']) if x['laeufe'] else 'Noch nicht gedruckt',
                 stoff=', '.join(dict.fromkeys(f['name'] for f in p['fil'])), name=_nenn(q, x) or p['name'], archiv=x['id'], d=x['datei'] or x['id'], schau=None, form=bool(x.get('form')), fremd=True, platte=x['platte'])
    return platten, filme


def quelle(name):
    """the project as werkstatt_projekt wants it: every plate is a print like any other. fremd: made for another printer, or never cut anew here"""
    import werkstatt_projekte as PR
    q = finde(name)
    platten, filme = _platten(q)
    n = titel(q)
    import werkstatt_projektfilm as PF
    import werkstatt_film as FI
    alles, eigen = PF._sammeln().get(name) or {}, {x['id'] for x in q['l']}
    for x, i in alles.get('drucke') or []:          # (printed anew from here)
        r = x['laeufe'][i]
        w = FI._druckziel(r['film']) if r.get('film') else None
        if x['id'] not in eigen and w and w.is_file():
            filme.append(dict(name=x['name'], titel=x['name'] + (', abgebrochen' if r['z'] == 'abbruch' else ''), ganz=False, src='/werkstatt/filme/datei?druck=%s&n=%d' % (x['id'], i), bild='/werkstatt/filme/datei?druck=%s&n=%d&bild=1' % (x['id'], i), t=r['t'], mb=round(w.stat().st_size / 1e6, 1), hoch=False, weg=dict(was='druck_weg', id=x['id'], n=i)))
    filme = [f for f in PR._filme(name, dict(mappen=[])) if f['ganz']] + sorted(filme, key=lambda f: -f['t'])
    ganz = PR._ganze(name)          # (built on in the workbench: that is what it looks like now)
    import werkstatt_uebernehmen as UE
    return dict(name=name, titel=n, bilder=(ganz + (_bilder(q) or _liegt(name[len(VOR):], q)))[:16], stuecke=[], drucke=platten, filme=filme[:16], gerechnet=PR._gerechnet(name), aufnahmen=len(PF.quellen(alles)) if alles else 0, archiviert=name in PR._weg(), liest=False, form=False,
                modelle=[], nimmt='', modellteile=UE.teile(name), geraete=[], system=None, herkunft=' · '.join(w for w in ('Bambu Studio' if q['l'] else 'Deine Ablage', q['titel'] if n != q['titel'] else '', 'von ' + q['von'] if q['von'] else '') if w))


def blatt_fil(x):
    return [(f['profil'] + ' ' + (f['farbname'] or '')).strip().replace('Matte', 'matt') for f in (A._filament(x['d'], q, x['laeufe'][0]['roh']) for q in x['d'].get('fil') or [])]


# ---------------------------------------------------------------- the German names
def _taufen():
    import werkstatt_ki as KI
    da = namen()
    g = {q['titel']: q for q in gruppen().values()}
    neu = [t for t in g if t not in da or 'teile' not in da[t]][:30]
    if not neu:
        return 0
    r = KI.frage(SYSTEM, 'Die Titel:\n' + '\n'.join('%d. %s%s' % (i, t, ''.join('\n   - ' + n for n in _teile(g[t])) if len(g[t]['l']) > 1 or len(_teile(g[t])) > 1 else '') for i, t in enumerate(neu)), SCHEMA, aufwand='low', zeit=180)
    with _lock:
        da = dict(namen())
        for e in (r or {}).get('namen') or []:
            if isinstance(e.get('nr'), int) and 0 <= e['nr'] < len(neu) and str(e.get('deutsch') or '').strip():
                da[neu[e['nr']]] = dict(deutsch=str(e['deutsch']).strip()[:40], such=str(e.get('such') or '')[:120],
                                             teile={a: str(b).strip()[:32] for a, b in zip(_teile(g[neu[e['nr']]]), e.get('teile') or []) if str(b).strip()})
        tmp = NAMEN.with_suffix('.tmp')
        tmp.write_text(json.dumps(da, ensure_ascii=False, indent=1), encoding='utf-8')
        os.replace(tmp, NAMEN)
    print('bambu: %d Namen' % len(neu), flush=True)
    return len(neu)


def waechter():
    def runde():
        time.sleep(200)
        while True:
            n = 0
            try:
                n = _taufen()
            except Exception as e:
                print('bambu: %s: %s' % (type(e).__name__, str(e)[:200]), flush=True)
            time.sleep(20 if n else 3600)
    threading.Thread(target=runde, name='bambu', daemon=True).start()
