"""vibeFab: the settings page and the setup of a fresh installation (vibe-einstellungen.js): what stands there and what a tap does. The values themselves are kept by werkstatt_einrichtung.

  stand(h)          everything at once: language, name, Claude, printer, mill, compute server, Home Assistant, films, speech, what is installed, what the search has found
  tat(was, d, h)    one change, in force at once -> stand

Nothing here moves a machine, prints or mills. Keys go in, never out: the page only hears whether there is one (the one exception, mcp(): the owner's own command line for Claude Code, made on request)."""
import json
import os
import re
import secrets
import shutil
import threading
import time
from pathlib import Path

import geraete as TREIBER
import rk_dienst
import rk_hier
import werkstatt_ablage as ABLAGE
import werkstatt_anmeldung as AN
import werkstatt_drucker as DR
import werkstatt_einrichtung as E
import werkstatt_suche as SU

FRAESEN = {'carvera-air': 'Makera Carvera Air'}
ART = {'light': ('licht', 'lightbulb'), 'switch': ('dose', 'power'), 'fan': ('luefter', 'fan'), 'input_boolean': ('schalter', 'power')}
_ha = dict(t=0, wer=None, l=[], fehler='')


# ---------------------------------------------------------------- the parts of the page
def _drucker():
    import werkstatt_x2d_netz as X
    k = X.kurz() if DR.da() and E.wert('drucker', 'adresse') else dict(fehlt='adresse' if DR.da() else 'modell', an=False)
    return dict(modell=DR.name(), kurz=DR.kurz(''), adresse=str(E.wert('drucker', 'adresse') or ''), modelle=[dict(name=n, kurz=v[0]) for n, v in DR.MODELLE.items()], profile=DR.stand(), fehlt=k.get('fehlt') or '', falsch=bool(k.get('falsch')), geprueft=bool(k.get('geprueft')),
                an=bool(k.get('an')))


def _fraese():
    import werkstatt_vibemill as V
    out = dict(modell=E.fraese(), name=FRAESEN.get(E.fraese(), ''), modelle=[dict(id=k, name=n) for k, n in FRAESEN.items()], dienst=False, an=False, text='')
    if V.VIBEMILL:
        try:
            s = V._call('GET', '/api/status', timeout=3) or {}
            v = s.get('verbindung') or {}
            out.update(dienst=True, an=bool((s.get('fraese') or {}).get('ip') or v.get('erreichbar')), adresse=str((s.get('fraese') or {}).get('ip') or ''), text=str(v.get('zustand') or ''))
        except Exception:
            out['text'] = 'Der Fräsdienst startet' if time.time() - os.stat('/proc/self').st_ctime < 120 else 'Der Fräsdienst antwortet nicht'
    return out


def _rechnen():
    art = rk_dienst.knecht()
    out = dict(art=art, adresse=str(E.wert('rechnen', 'adresse') or ''), schluessel=bool(E.schluessel('rk_token')), da=not art, hier=dict(kerne=rk_hier.kerne(), ram=round(rk_hier.speicher())), kann=[u['name'].split('-')[0] for u in rk_hier.umgebungen()])
    if art:
        import werkstatt_page as W
        try:
            k = W._rk('/kontingent').get('kontingent') or {}
            out.update(da=True, dort=dict(kerne=k.get('kerne'), ram=round(float(k.get('ram_gb') or 0))), kann=sorted({u['name'].split('-')[0] for u in W._rk('/umgebungen').get('umgebungen') or []}))
        except (OSError, ValueError, AttributeError):
            out['da'] = False
    return out


def _zuhause():
    import werkstatt_geraete as G
    a, k = str(E.wert('zuhause', 'adresse') or ''), bool(E.schluessel('ha_token'))
    out = dict(adresse=a, schluessel=k, fest=E.fest('ha_token'), da=False, fehler='', geraete=len(G._cfg().get('geraete') or []))
    if a and k:
        try:
            c = G._verbindung(G._cfg(), 3)
            try:
                out['da'] = bool(G._ruf(c, 'GET', '/api/'))
            finally:
                c.close()
        except G.Fern as e:
            out['fehler'] = str(e)
    return out


def _adressen(h):
    """under which addresses this server is known to the one who asks: from there the search knows which network is the user's"""
    host = (h.headers.get('Host') or '').rsplit(':', 1)[0].strip('[]') if h else ''
    return [str(E.wert('drucker', 'adresse') or ''), host, h.client_address[0] if h else '']


def stand(h=None):
    import werkstatt_page as W
    import werkstatt_diktat as DI
    import werkstatt_sprache as SPR
    return dict(erste=E.neu(), fertig=bool(E.wert('erste', 'fertig')), person=dict(name=str(E.wert('person', 'name') or ''), land=str(E.wert('person', 'land') or '')), ansicht=dict(sprache=E.sprache(), sprachen=E.SPRACHEN), claude=AN.stand(), drucker=_drucker(), fraese=_fraese(),
                rechnen=_rechnen(), zuhause=_zuhause(), filme=dict(adresse=str(E.wert('filme', 'adresse') or '')), diktat=dict(adresse=str(E.wert('diktat', 'adresse') or ''), da=SPR.gesund() if SPR.stt() else False, holt=DI.holstand(), hier=DI.da() or bool(shutil.which('whisper-cli') and os.path.isfile(os.environ.get('CAD_WHISPER_MODEL', '')))),
                programme=dict(bambu=bool(rk_hier._bambu()) or 'bambu' in _kann_dort(), blender=bool(rk_hier._blender()) or 'blender' in _kann_dort()), dosen=dosen(), rollen=ROLLEN, kelvin=kelvin(), ablage=dict(pfad=str(ABLAGE.NAS), da=ABLAGE.nas_da()), suche=SU.stand(), fassung=W.fassung()[:7])


def _kann_dort():
    try:
        return _rechnen()['kann'] if rk_dienst.knecht() else ()
    except Exception:
        return ()


# ---------------------------------------------------------------- what a tap does
def fraese_an(modell):
    """the engine at the mill lives in this container: a folder for its data, a stock of its own that starts empty (catalogue, clamps and rules are the ones that come with the program), and it is started by its watcher"""
    f = ABLAGE.werkstatt('fraesdienst.json')
    alt = json.loads(f.read_text(encoding='utf-8')) if f.is_file() else {}
    if not modell:
        if alt:
            f.write_text(json.dumps(dict(alt, an=False), indent=1), encoding='utf-8')
        return
    if modell not in FRAESEN:
        raise ValueError('Diese Fräse kenne ich noch nicht.')
    if alt.get('daten') or os.environ.get('VIBEMILL_URL'):          # (it was here before, or it runs somewhere else)
        if alt and not alt.get('an'):
            f.write_text(json.dumps(dict(alt, an=True), indent=1), encoding='utf-8')
        return
    daten, vm = ABLAGE.WERK.parent / 'fraesdienst', Path(__file__).resolve().parents[1] / 'vm'
    stamm = daten / 'stamm'
    for u in ('daten', 'regeln'):
        if not (stamm / u).is_dir():
            shutil.copytree(vm / u, stamm / u)
    leer = stamm / 'daten' / 'bestand.toml'
    leer.write_text('# Welche Fräser da sind. vibeFab führt diese Liste (Bestand, Fräser).\n', encoding='utf-8')
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(dict(an=True, daten=str(daten), stamm=str(stamm), nur_hier=True), indent=1), encoding='utf-8')
    os.environ['VIBEMILL_STAMM'] = str(stamm)          # (from now on also for what this server starts itself)


def ha_angebot(neu=False):
    """what there is to switch in the user's Home Assistant: [{entitaet, name, raum, an}]"""
    import werkstatt_geraete as G
    c = G._verbindung(G._cfg(), 8)
    try:
        alle = G._ruf(c, 'GET', '/api/states') or []
    finally:
        c.close()
    mein = {g.get('entitaet'): g for g in G._cfg().get('geraete') or []}
    l = [dict(entitaet=s['entity_id'], name=str((s.get('attributes') or {}).get('friendly_name') or s['entity_id'])[:60], art=s['entity_id'].split('.')[0], an=s['entity_id'] in mein, rolle=(mein.get(s['entity_id']) or {}).get('id') if (mein.get(s['entity_id']) or {}).get('id') in ('drucker', 'fraese') else '')
         for s in alle if s.get('entity_id', '').split('.')[0] in ART and not (s.get('attributes') or {}).get('entity_category')]
    return sorted(l, key=lambda x: (not x['an'], x['name'].casefold()))[:400]


def ha_waehle(entitaet, an, rolle=''):
    """a tile on the dashboard for it, or none any more. rolle: this socket is the printer's or the mill's power"""
    import werkstatt_geraete as G
    art = str(entitaet).split('.')[0]
    if art not in ART or not re.fullmatch(r'[a-z_]+\.[a-z0-9_]{1,120}', str(entitaet)) or rolle not in ('', 'drucker', 'fraese'):
        raise ValueError('Das lässt sich nicht schalten.')
    cfg = json.loads(json.dumps(G._cfg()))
    l = [g for g in cfg.get('geraete') or [] if g.get('entitaet') != entitaet and not (rolle and g.get('id') == rolle)]
    if entitaet in (cfg.get('nie') or []):
        raise ValueError('Dieses Gerät ist gesperrt.')
    if an:
        name = next((x['name'] for x in ha_angebot() if x['entitaet'] == entitaet), entitaet)
        a, s = ('strom', {'drucker': '3d-druck', 'fraese': 'fraese'}[rolle]) if rolle else ART[art]
        g = dict(id=rolle or re.sub(r'[^a-z0-9]+', '-', entitaet.split('.')[1])[:40], name=name, symbol=s, art=a, entitaet=entitaet, gruppe=rolle or 'raum')
        if rolle:
            g.update(frage='%s ausschalten?' % name, frage_arbeitet='Da läuft gerade etwas. Trotzdem ausschalten?')
        l.append(g)
    cfg.update(geraete=l, gruppen=dict(dict(drucker='Drucker', fraese='Fräse', raum='Raum'), **(cfg.get('gruppen') or {})))
    G.DATEI.parent.mkdir(parents=True, exist_ok=True)
    tmp = G.DATEI.with_suffix('.tmp')
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=1), encoding='utf-8')
    tmp.replace(G.DATEI)
    G._merk.update(t=0, ids=None)


ROLLEN = {'': 'Etwas anderes', 'staubsauger': 'Staubsauger', 'fraese': 'Strom der Fräse', 'drucker': 'Strom vom Drucker', 'licht': 'Licht'}
SYMBOL = {'staubsauger': 'sauger', 'fraese': 'fraese', 'drucker': '3d-druck', 'licht': 'lightbulb'}


def dosen():
    """the sockets with a driver of their own: [{id, name, adresse, treiber, rolle}]"""
    import werkstatt_geraete as G
    return [dict(id=g['id'], name=g.get('name') or g['id'], adresse=g.get('adresse') or '', kanal=g.get('kanal') or 0, marke=TREIBER.alle()[g['weg']].NAME, rolle=g['id'] if g['id'] in ROLLEN else '') for g in G._cfg().get('geraete') or [] if TREIBER.kennt(g)]


def dose_setze(d):
    """a socket on the dashboard, or none any more. In the role of a machine or the vac it takes the place that was kept for it"""
    import werkstatt_geraete as G
    treiber, ip, kanal, rolle = str(d.get('treiber') or ''), str(d.get('adresse') or ''), int(d.get('kanal') or 0), str(d.get('rolle') or '')
    if treiber not in TREIBER.alle() or not SU._privat(ip) or rolle not in ROLLEN or not 0 <= kanal < 16:
        raise ValueError('Dieses Gerät kenne ich nicht.')
    cfg = json.loads(json.dumps(G._cfg()))
    selbst = lambda g: g.get('weg') == treiber and g.get('adresse') == ip and (g.get('kanal') or 0) == kanal
    alt = next((g for g in cfg.get('geraete') or [] if g.get('id') == (rolle or None)), None)
    if d.get('an') and alt and (alt.get('entitaet') or alt.get('weg')) and not selbst(alt):
        raise ValueError('%s ist schon vergeben: %s.' % (ROLLEN[rolle], alt.get('name') or rolle))
    if ip in (cfg.get('nie') or []):
        raise ValueError('Dieses Gerät ist gesperrt.')
    l = [g for g in cfg.get('geraete') or [] if not selbst(g)]
    if d.get('an'):
        name = ' '.join(str(d.get('name') or '').split())[:40] or (ROLLEN[rolle] if rolle else TREIBER.alle()[treiber].NAME)
        ident = rolle or 'dose-%s-%d' % (ip.replace('.', '-'), kanal)
        g = dict(alt or {}, id=ident, name=(alt or {}).get('name') or name, symbol=(alt or {}).get('symbol') or SYMBOL.get(rolle, 'plug'), art='strom' if rolle in ('fraese', 'drucker') else 'dose', gruppe=(alt or {}).get('gruppe') or {'staubsauger': 'fraese'}.get(rolle, rolle if rolle in ('fraese', 'drucker') else 'raum'), weg=treiber, adresse=ip,
                 kanal=kanal)
        g.pop('entitaet', None)
        if rolle in ('fraese', 'drucker'):
            g.setdefault('frage', '%s ausschalten?' % g['name'])
        l = [g if q is alt or q.get('id') == ident else q for q in l] if any(q.get('id') == ident for q in l) else [*l, g]
    cfg.update(geraete=l, gruppen=dict(dict(drucker='Drucker', fraese='Fräse', raum='Raum'), **(cfg.get('gruppen') or {})))
    G.DATEI.parent.mkdir(parents=True, exist_ok=True)
    tmp = G.DATEI.with_suffix('.tmp')
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=1), encoding='utf-8')
    tmp.replace(G.DATEI)
    G._merk.update(t=0, ids=None)


def kelvin():
    import werkstatt_kelvin as K
    s = K.status()
    o = next((x for x in s['offen'] if x['status'] == 'angehalten'), None) or next(iter(s['offen']), None)
    return dict(an=K.an(), aktiv=(s['aktiv'] or {}).get('tag') or '', kiste=s['kiste'], laeuft=_kelvin['laeuft'], frei_ab=(o or {}).get('frei_ab') if o and o['status'] == 'wartet' and not s['aktiv'] else '', fehler=_kelvin['fehler'] or s.get('fehler') or '')


_kelvin = dict(laeuft=False, fehler='')


def kelvin_an(an):
    """switched on by the owner: fetched, checked, tried out in the box, and in use, in the background. What its watcher would stop for (a text for the agent that sounds like an order) it stops for here as well"""
    import werkstatt_kelvin as K
    E.setze('kelvin', dict(an=bool(an)))
    if not an or _kelvin['laeuft']:
        return

    def los():
        _kelvin.update(laeuft=True, fehler='')
        try:
            K.KELVIN.mkdir(parents=True, exist_ok=True)
            K.pruefen()
            K.weiter()
            for v, e in list(K.lade()['versionen'].items()):
                if not K.aktiv() and e.get('status') == 'angehalten' and not e.get('verdacht'):
                    K.freigeben(v, wer='Einstellungen')
        except Exception as e:
            _kelvin['fehler'] = str(e)[:160]
            print('kelvin: %s: %s' % (type(e).__name__, str(e)[:200]), flush=True)
        finally:
            _kelvin['laeuft'] = False
    threading.Thread(target=los, daemon=True, name='kelvin-holen').start()


def mcp(h):
    """the owner's own Claude Code and Claude Desktop as a way into vibeFab -> the lines to copy there"""
    if not E.schluessel('mcp_token'):
        E.setze_schluessel('mcp_token', secrets.token_hex(32))
    host = os.environ.get('VIBE_PUBLIC_HOST') or ''
    url = ('https://' + host if host else 'http://' + (h.headers.get('Host') or 'localhost:8765')) + '/mcp'
    kopf = 'Authorization: Bearer ' + E.schluessel('mcp_token')
    return dict(url=url, code='claude mcp add --transport http --scope user vibefab %s --header "%s"' % (url, kopf),
                desktop=json.dumps(dict(mcpServers=dict(vibefab=dict(command='npx', args=['-y', 'mcp-remote', url, *([] if host else ['--allow-http']), '--header', kopf]))), indent=2))


def tat(was, d, h=None):
    if was == 'sprache':
        E.setze('ansicht', dict(sprache=d.get('wert')))
    elif was == 'person':
        E.setze('person', {k: d[k] for k in ('name', 'land') if k in d})
    elif was == 'suche':
        SU.starte(_adressen(h), str(d.get('netz') or ''))
    elif was == 'drucker':
        import werkstatt_x2d_netz as X
        m = d.get('modell')
        if m and m not in DR.MODELLE:
            raise ValueError('Diesen Drucker kenne ich noch nicht.')
        vorher = str(E.wert('drucker', 'adresse') or '')
        E.setze('drucker', {k: d[k] for k in ('modell', 'adresse') if k in d})
        if DR.da() and not DR.bereit():
            DR.hole_leise()
        if 'adresse' in d and d['adresse'] != vorher:
            X._gesagt.clear()
        X._wach.set()
    elif was == 'drucker_code':
        import werkstatt_x2d_netz as X
        X.einrichten(d.get('code'))
    elif was == 'fraese':
        m = str(d.get('modell') or '')
        if m and m not in FRAESEN:
            raise ValueError('Diese Fräse kenne ich noch nicht.')
        E.setze('fraese', dict(modell=m))
        fraese_an(m)
    elif was == 'rechnen':
        if 'schluessel' in d:
            E.setze_schluessel('rk_token', d['schluessel'])
        if 'adresse' in d:
            E.setze('rechnen', dict(adresse=d['adresse']))
        (rk_hier.ORT / '.angebot.json').unlink(missing_ok=True)
    elif was == 'zuhause':
        if 'schluessel' in d:
            E.setze_schluessel('ha_token', d['schluessel'])
        if 'adresse' in d:
            E.setze('zuhause', dict(adresse=d['adresse']))
    elif was == 'ha_angebot':
        return dict(angebot=ha_angebot())
    elif was == 'ha_geraet':
        ha_waehle(d.get('entitaet'), bool(d.get('an')), str(d.get('rolle') or ''))
        return dict(angebot=ha_angebot())
    elif was == 'dose':
        dose_setze(d)
    elif was == 'kelvin':
        kelvin_an(d.get('an') is True)
    elif was == 'sprache_holen':
        import werkstatt_diktat as DI
        DI.holen()
    elif was in ('filme', 'diktat'):
        E.setze(was, dict(adresse=d.get('adresse')))
    elif was == 'mcp':
        return dict(mcp=mcp(h))
    elif was == 'claude':
        t = d.get('tun')
        if t == 'start':
            AN.starte()
        elif t == 'code':
            AN.code(d.get('code'))
        elif t == 'abbrechen':
            AN.abbrechen()
        elif t == 'schluessel':
            AN.api(d.get('schluessel'))
        elif t == 'ab':
            AN.ab()
        elif t == 'pruefen':
            AN.pruefe()
        else:
            raise ValueError('Das gibt es hier nicht.')
    elif was == 'fertig':
        E.setze('erste', dict(fertig='ja'))
    else:
        raise ValueError('Das gibt es hier nicht.')
    return stand(h)


def waechter():
    """after a start: the printer's profiles, if they are missing"""
    threading.Thread(target=DR.waechter, daemon=True).start()
