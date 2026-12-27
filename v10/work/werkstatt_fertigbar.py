"""vibeFab: can it be made like this? The same answer for the project's agent as for the owner. (The agent once planned a part in two positions of the sheet while the page knew of only one, so the chat and "Fertigen" disagreed.)

  sieh(pid, keys)     what "Fertigen" says of these parts, and for milled ones what the mill's planner says once it has really planned them (cam_lauf on the compute server, a quick pass). Nothing is kept of it:
                      the plans shown are made by the server itself as soon as the turn is over
  geaendert(...)      the made parts a turn has touched
  einwand(...)        before a reply goes out: what the agent has to deal with or to say, or '' (project_chat.followup)
  tools(...)          the same for the agent to ask for itself, as often as it likes"""
import asyncio
import concurrent.futures
import copy
import json
import re
import shutil
import sys

import cad_history as cad
import project_rules
import projects as P
import werkstatt_koennen

GEDULD = 6          # parts looked at closely at a time
STUFEN = ('stopp', 'warnung', 'hinweis')
RUNDEN = 5          # so often a turn's design goes back to the agent as long as something of it cannot be made
# What the page only mentions, because the mill is not harmed by it, is still a design the tools cannot make: something stays standing, or is not there. As long as no button of the planner (tun) helps, the agent has to change it
UNMOEGLICH = ('eng', 'rest', 'unter', 'unter_beide', 'kugel_tief', 'gravur_daneben', 'kommt_nicht_hin')


def _plan(db, pid, key):
    """the part as the planner wants it: the current plan if there is one, else the first one is made -> (plan, solid, the positions it is milled in)"""
    import werkstatt_cam as C
    import werkstatt_laser as LASER
    import werkstatt_vibemill as V
    t = C._teil(db, pid, key)
    um, p = t['um'], C._plan(C._lies(pid, key), key)
    lagen = um.get('lagen') or {}
    if lagen.get('fehler'):
        raise ValueError(lagen['fehler'])
    n = len(lagen.get('l') or [])
    if not p or (p.get('lagen_n') or 0) != n or C.vorschlag_alt(C._lies(pid, key)):
        p = dict(name=V.safe(t['name']), material=dict(name=(re.split(r'\s*[,(]', t['material'])[0].strip() or 'Holz')[:40], profil=C._profil(t['material'])), unterlage=C._unterlage(),
                 bretter=[{q: v for q, v in b.items() if q != 'passt'} for b in C.bretter(t['material']) if b['passt'] and not um['selbst']], **({'brett': dict(selbst=True, id='', name=t['name'])} if um['selbst'] else {}))
        if not p['material']['profil']:
            raise ValueError('Material unklar: %s. Holz, Kunststoff, Aluminium oder Messing?' % (t['material'] or 'keins genannt'))
    p.pop('seiten', None)
    p.update({q: um[q] for q in ('spannt', 'gravuren', 'lagen') if um.get(q)}, **({'laser': LASER.fuer_lauf(p)} if p.get('operationen') else {'laser': LASER.werte(p)} if um['gravuren'] else {}))
    mdf = C._mdf(p)
    return dict(p, mdf=mdf) if mdf else p, V.part_stl(db, pid, key)[2], n


def _rechne(plan, stl, name):
    import werkstatt_ablage as ABLAGE
    import werkstatt_cam as C
    work = ABLAGE.arbeit('fertigbar')
    try:
        C._mappe(work, plan, stl)
        return json.loads((C.auf_dem_knecht(work, ['python3', 'cam_lauf.py', 'plan.json', 'aus', 'schau'], name, dict(schritt='', anteil=0, wo=''), ram=7) / 'ergebnis.json').read_text(encoding='utf-8'))
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _funde(e, wo=''):
    if e.get('fehler'):
        return [dict(stufe='stopp', text=wo + e['fehler'])]
    schwer = lambda f: 'stopp' if f['stufe'] != 'stopp' and str(f.get('kenn') or '').split(':')[0] in UNMOEGLICH and not f.get('tun') else f['stufe']
    return [dict({'stufe': schwer(f), 'text': wo + f['text']}, **({'at': f['im_teil']} if f.get('im_teil') else {})) for f in e.get('funde') or [] if f['stufe'] in STUFEN and f.get('kenn') not in ('mdf_karte', 'kein_brett')]


def _guesse(pid, key, f):
    """the same for a piece with poured inlays: one quick plan per job, the last one first (it settles the board)"""
    import werkstatt_cam as C
    import werkstatt_einlage as EIN
    profil = C._profil(f['material'])
    grund = dict(name=re.sub(r'\W+', '_', f['name'])[:40], material=dict(name=(re.split(r'\s*[,(]', f['material'])[0].strip() or 'Holz')[:40], profil=profil), unterlage=C._unterlage(), bretter=[{q: v for q, v in b.items() if q != 'passt'} for b in C.bretter(f['material']) if b['passt']])

    alle = EIN.keys(key, f)

    def los(k, da):
        p = dict(copy.deepcopy(grund), **EIN.anfang(f, k, lambda q: da), folge=EIN.fuer_lauf(f, k, lambda q: da if q == alle[-1] else None))
        mdf = C._mdf(p)
        return _rechne(dict(p, mdf=mdf) if mdf else p, EIN.stl(f, k), 'Geht es so? Job %d' % EIN.nummer(k))
    ganz = los(alle[-1], None)
    if ganz.get('fehler'):
        return dict(funde=_funde(ganz), minuten=0)
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        l = [*pool.map(lambda k: los(k, ganz['plan']), alle[:-1]), ganz]
    b = ganz['plan']['brett']
    return dict(funde=[q for i, e in enumerate(l, 1) for q in _funde(e, 'Job %d (%s): ' % (i, EIN.kurz(f, i)))], minuten=round(sum(e.get('minuten') or 0 for e in l)), board='at least %g x %g x %g mm' % (b['L'], b['B'], b['T_min']),
                jobs=[dict(job=i, what=EIN.kurz(f, i), minuten=round(e.get('minuten') or 0), **({'pour_ml': s['ml'], 'pocket_deep': s['tief']} if s['teile'] else {})) for i, (e, s) in enumerate(zip(l, f['stufen']), 1)])


def fraesplan(pid, key):
    """-> {funde, minuten, lagen: [{lage, minuten, naht}]}: one quick plan, every position of it"""
    import werkstatt_einlage as EIN
    with P.database() as db:
        f = EIN.folge(db, pid).get(key)
    if f:
        return _guesse(pid, key, f)
    with P.database() as db:
        plan, stl, n = _plan(db, pid, key)
    ganz = _rechne(copy.deepcopy(plan), stl, 'Geht es so?')
    if ganz.get('fehler') or not n:
        return dict(funde=_funde(ganz), minuten=round(ganz.get('minuten') or 0))
    p = dict({k: v for k, v in plan.items() if k not in ('bretter', 'operationen')}, **{k: v for k, v in ganz['plan'].items() if k != 'lage_nr'})
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        l = list(pool.map(lambda i: _rechne(dict(copy.deepcopy(p), lage_nr=i), stl, 'Geht es so? Lage %d' % i), range(1, n + 1)))
    alle, da = _funde(ganz), {f['text'] for f in _funde(ganz)}
    for i, e in enumerate(l, 1):
        alle += [f for f in _funde(e, 'Lage %d: ' % i) if f['stufe'] == 'stopp' or f['stufe'] == 'warnung' and f['text'][len('Lage 1: '):] not in da and not re.search(r'zu eng', f['text'])]
    return dict(funde=alle, minuten=round(sum(e.get('minuten') or 0 for e in l)), lagen=[dict(lage=i, minuten=round(e.get('minuten') or 0), naht=(e.get('lagen') or {}).get('naht')) for i, e in enumerate(l, 1)])


def _rundum(pid, key, wirklich):
    """a part for the 4th axis: do the bits reach everywhere (seconds), and, before the owner reads anything, does the whole computation go through (a few minutes)"""
    import werkstatt_rund as R
    e = R.geht(pid, key)
    funde = _funde(e)
    if not wirklich or any(f['stufe'] == 'stopp' for f in funde):
        return dict(funde=funde, minuten=0)
    v = R.wirklich(pid, key)
    if v is None:
        raise RuntimeError('rundum nicht gerechnet')
    return dict(funde=funde + [f for f in _funde(v) if f['stufe'] == 'stopp'], minuten=round(v.get('minuten') or 0))


def sieh(pid, keys=None, genau=True, wirklich=False):
    """-> [{component, name, way, why, blocked: [...], warnings: [...], hints: [...], milling: {...}}] for the made parts among keys. wirklich: a part for the 4th axis is computed to the end"""
    import werkstatt_cam as C
    import werkstatt_gemacht
    import werkstatt_rund
    import werkstatt_wege as W
    schon, out, da = werkstatt_gemacht.je_teil(pid), [], set()
    with P.database() as db:
        rid, doc = cad.rev(db, pid)
        parts = doc.get('parts') or {}
        for k in keys or parts:
            key = parts[k].get('instanceOf') if parts[k].get('instanceOf') in parts else k
            p = parts[key]
            if key in da or not p.get('mesh') or project_rules.role(p) != 'made':
                continue
            da.add(key)
            w, warum, mass, dagegen = W.urteil(db, pid, rid, doc, key)
            if w == 'kaufen':
                continue
            material = str((p.get('manufacturing') or {}).get('material') or p.get('material') or '')
            out.append(dict(component=key, name=str(p.get('name') or key), way=w, why=warum, size=mass, made=key in schon, funde=dagegen,
                            rundum=w == 'fraesen' and werkstatt_rund.gemeint(p), rechnen=genau and w == 'fraesen' and key not in schon and not C._geht_nicht(material) and not any(q['stufe'] == 'stopp' for q in dagegen)))

    def plane(x):
        try:
            r = _rundum(pid, x['component'], wirklich) if x['rundum'] else fraesplan(pid, x['component'])
            x['funde'] = [f for f in x['funde'] if f['stufe'] == 'stopp'] + r.pop('funde')
            x['milling'] = r
        except (ValueError, LookupError) as e:
            x['funde'].append(dict(stufe='stopp', text=str(e)[:300]))
        except Exception as e:          # (the compute server is away: then there is only what the page says at once)
            print('fertigbar %s %s: %s: %s' % (pid, x['component'], type(e).__name__, str(e)[:300]), file=sys.stderr, flush=True)
            x['milling'] = dict(note='The planner itself failed just now. That says nothing about your design: do not change or test anything because of it, and tell @NAME@ that this part could not be checked yet.')
    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        list(pool.map(plane, [x for x in out if x.pop('rechnen')][:GEDULD]))
    for x in out:
        x.pop('rechnen', None)
        x.pop('rundum', None)
        f = x.pop('funde')
        x.update({n: [{k: v for k, v in q.items() if k != 'stufe'} for q in f if q['stufe'] == s] for n, s in (('blocked', 'stopp'), ('warnings', 'warnung'), ('hints', 'hinweis'))})
    return out


def geaendert(pid, von):
    """the made parts whose shape, material or way of making is another one than in that revision; also those that lie in a sheet that was moved"""
    with P.database() as db:
        rid, doc = cad.rev(db, pid)
        if rid == von:
            return []
        try:
            alt = cad.rev(db, pid, von)[1].get('parts') or {}
        except Exception:
            alt = {}
    neu = doc.get('parts') or {}
    gleich = lambda k, *felder: k in alt and k in neu and all(alt[k].get(f) == neu[k].get(f) for f in felder)
    return [k for k, p in neu.items() if p.get('mesh') and project_rules.role(p) == 'made' and (
        not gleich(k, 'features', 'manufacturing', 'role') or any(not gleich(q, 'features', 'placement') for q in (p.get('manufacturing') or {}).get('lagen') or []))]


def einwand(pid, von, mal):
    """what the owner's page would say of the parts this turn has made or changed, as the agent's next message; '' when there is nothing to answer for. After the first time only what really blocks, up to RUNDEN times.
    The agent must not make designs that are impossible with the tools in stock unless the prompt explicitly says so."""
    keys = geaendert(pid, von)
    if not keys or len(keys) > 40:          # (a whole foreign assembly read in: nobody asked for each of its parts)
        return ''
    l = [x for x in sieh(pid, keys, wirklich=True) if not x['made'] and (x['blocked'] or not mal and x['warnings'])]
    if not l:
        return ''
    import werkstatt_falle
    seine = '\n---\n'.join(x[:600] for x in werkstatt_falle.worte(pid))[:4000] or '(only files)'
    return ('Before @NAME@ reads your reply: this is what his page "Fertigen" says about the parts you made or changed in this turn (at: places in the part\'s own frame, mm).\n' + json.dumps(l, ensure_ascii=False) +
            '\n\nYour reply and that page must never contradict each other. Deal with it now: change the design so that it can be made (you know the ways: see the fertigen tool, also for a part longer than the mill reaches). '
            'Everything he has said himself stands here: <<%s>> What is not in there, a size, a thickness, a board, a material, an arrangement, was chosen by you or by the plan: change it until it fits, and never report it to him as a problem or as a decision of his. '
            'Only where his own words ask for exactly this measure, material or tool may something stay that cannot be made: say so in plain words, name them, and propose what comes closest. Otherwise a design that his own tools cannot make is not finished, however good it looks: '
            'make the detail coarser, rounder, shallower or leave it out, look from where a bit comes, and check with the fertigen tool until nothing is blocked. Never buy a tool for it. Never call a part ready that is blocked, and never say that something will only show later. '
            'If a blocked place was already like that before this turn and has nothing to do with what he asked for now, do not change it on your own: name it in one sentence. ' % seine +
            ('This is the last time: whatever is still blocked after it, your reply begins with, in one plain sentence. ' if mal >= RUNDEN - 1 else '') +
            'Then give your complete reply again, short as before; do not mention this check.')


DESCRIPTION = '''Whether the made parts of this project can be made on @NAMES@ machines, exactly as his page "Fertigen" shows it; milled parts are really planned for it (his bits, his spoil board, tabs, collisions), which takes up to a minute. {"pruefen": ["<component>", ...]} or {} for all. Allowed in every turn; use it after you have made or changed a part that is milled, before you tell him it works.
What the milling planner does by itself, so you neither draw nor describe it: which bits, the order, the channel around the part, the tabs that hold it, how deep it goes into the spoil board. What it needs from the design:
- From above only, 2.5D and slopes. The mill reaches 280 x 195 mm; a part that is cut free needs some 18 mm around it (the bit, the tabs), so in one position its outline may be at most about 255 x 170 mm. Wood up to about 30 mm, brass and aluminium at most 11 mm deep.
- ALL ROUND on the 4th axis (the tool tells in seconds every place none of his bits gets to, with its coordinates; ask again after every change until nothing is blocked), as if turned, for whatever is round or shaped from every side (chess pieces, handles, knobs, columns, shafts, figures): @RUNDUM@ A flat end that points to the chuck gets sawn off and filed.
- Every inner corner stays as round as the bit. A hole or slot needs a little more than the bit's width: 3.4 mm or more for the 3.175 bit, 1.2 mm or more for the 1 mm one, and that one only reaches 2 mm deep.
- Grooves and countersinks whose sides stand at exactly 45 degrees are cut with the 90 degree bit down to a narrow floor (a fold line in a sheet, the seat of a screw head).
- INLAYS OF POURED RESIN in wood (a crest, letters, a picture in several colours): draw only the finished piece. The wood is one part with its pockets; every colour is one part of its own (manufacturing: process "gegossen", material "Epoxidharz mit … Farbpaste") that fills its pocket, lies flush in the top and ends there level. Letters or spots of a colour that do not touch are parts of their own, named "Einlage Weiß: M", "Einlage Weiß: 9" ...: one colour is always one pour, however many parts and however close together. A colour may lie inside another one: then it goes 1.5 to 3 mm deep and the one below stays at least 1.5 mm thick under it. The planner sees by itself that this takes several jobs with a pour between them and makes all of them: which colour comes when (every colour its own day; when he has named an order set manufacturing.guss of the cast parts to 1, 2 ..., all of a colour the same), flat again after every pour, the pockets, the cut-out at the end, three towers in the waste that the 3D probe measures again after every pour, the height touched off on the raw rim of the board each time. So never draw the board as it looks in between, no towers or marks to find the place again (they are the planner's, also when he asks for them), no thin webs or helper bodies, no holes in the waste. Lines at least 1.2 mm wide, better 2.4.
- A part that is LONGER than the mill reaches is milled in several positions of one sheet. Draw the sheet (or board) as a reference component once per position, each on the spoil board OP1 from his stock (that may be drawn once per position too), pushed or turned flat by 180 degrees in between, with the screws, pins and clamps of that position; put the part inside the sheet in one of them; and set manufacturing.lagen of the part (alone: the rest of its specification stays) to the IDs of those sheet components in the order they are milled, e.g. {"lagen": ["blech-pos1", "blech-pos2"]}. The planner then splits the work by itself, puts the seam where the least is to be seen, makes one order per position, each with its own zero, and says how far the sheet has to be moved if a position does not reach. Clamps, screws and pins must stand clear of what is milled in their position. The sheet is only where the tape, screws and pins hold it: draw it as the full sheet both times. Turning it by 180 degrees needs room beside the bed on one side only, pushing it needs room on both. Do not cut the part in two for that.'''


def tools(pid, ProjectTool, tracked, output):
    async def fertigen(args):
        r = json.loads(args['json'] or '{}')
        keys = r.get('pruefen') if isinstance(r, dict) else None
        if keys is not None and (not isinstance(keys, list) or not all(isinstance(k, str) for k in keys)):
            raise ValueError('{"pruefen": ["<component>", ...]} or {}.')
        with P.database() as db:
            rid, doc = cad.rev(db, pid)
        fehlt = [k for k in keys or [] if k not in (doc.get('parts') or {})]
        if fehlt:
            raise ValueError('Unknown components: %s.' % ', '.join(fehlt))
        return await asyncio.to_thread(tracked, 'Prüft, ob es sich fertigen lässt', 'check', 'manufacturing', lambda: dict(revision=rid, parts=sieh(pid, keys)), keys or [], rid)
    return [ProjectTool('fertigen', DESCRIPTION.replace('@RUNDUM@', werkstatt_koennen.fraese(kurz=True)), {'json': str}, fertigen)]
