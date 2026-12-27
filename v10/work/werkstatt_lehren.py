"""vibeFab learns from what went wrong: a failed print goes back to the project that made it; its agent asks itself, unasked, what it had
decided, tells the user the likely reason and the correction, and the lesson stays, so that the same mistake does not come back.

  fehldruck(e)    the end of a print as werkstatt_meldungen says it, once each: a print that failed by itself becomes a turn of its project's agent
  fehllauf(x)     the same for a job on the mill that stopped by a fault, or that the user calls not good
  als_text()      the lessons of all projects, for every plan and every agent
  tools(...)      the agent's tool `lehre`: writes one down
Kept in DATA/werkstatt/lehren.json. What the user stopped personally, an empty spool or an open door teach nothing about the design and stay out."""
import json
import os
import threading
import time
from pathlib import Path

DATEI = Path(os.environ.get('BOARD_WORK_DATA', '/data/werk')) / 'werkstatt' / 'lehren.json'
NICHTS = ('selbst', 'leer', 'geplant', 'tuer', 'weg', 'unbekannt')          # (unbekannt: broken off without a word, most likely by the user)
_lock = threading.Lock()


def _lies():
    try:
        d = json.loads(DATEI.read_text(encoding='utf-8'))
        return d if isinstance(d, list) else []
    except (OSError, ValueError):
        return []


def merke(text, projekt=''):
    text = ' '.join(str(text or '').split())[:320]
    if len(text) < 12:
        raise ValueError('Eine Lehre ist ein ganzer Satz: was passiert ist, wobei, und was beim nächsten Mal anders ist.')
    with _lock:
        l = [x for x in _lies() if x.get('text') != text][-199:] + [dict(t=round(time.time()), text=text, projekt=str(projekt)[:80])]
        DATEI.parent.mkdir(parents=True, exist_ok=True)
        tmp = DATEI.with_suffix('.tmp')
        tmp.write_text(json.dumps(l, ensure_ascii=False, indent=1), encoding='utf-8')
        os.replace(tmp, DATEI)
    return l


def als_text(n=40):
    return '\n'.join('- %s%s' % (x['text'], ' (%s)' % x['projekt'] if x.get('projekt') else '') for x in _lies()[-n:])


def _dauer(s):
    m = max(1, round(s / 60))
    return '%d h %d min' % divmod(m, 60) if m >= 60 else '%d min' % m


def fehldruck(e):
    """-> the project whose agent looks into it, or '' when there is nothing to learn from it"""
    if e.get('erfolg') or not e.get('projekt') or e.get('art') in NICHTS:
        return ''
    import projects as P
    import werkstatt_stufe
    import werkstatt_ablage as ABLAGE
    with P.database() as db:
        wer = ABLAGE.wem(e['projekt'], db)          # (the queue carries the folder's name when the slicer put the file there, the project's own when the page of files did)
        pid = next((p['id'] for p in P.projects(db) if p['id'] == wer and not p.get('archived')), '')
        if not pid:
            return ''
        r = {}
        for ort in (e.get('pfad'), str(ABLAGE.druck(pid, db) / e['datei'])):
            try:
                r = r or json.loads(Path(str(ort) + '.json').read_text(encoding='utf-8'))
            except (OSError, ValueError):
                pass
        lief = _dauer(e['ende'] - e['beginn']) if e.get('beginn') and e.get('ende') else ''
        spulen = ''
        try:
            import werkstatt_x2d_netz as N
            spulen = ', '.join('%s %s%s' % (s['sub_brand'] or s['stoff'], s['farbe'] or '', ' (zuletzt benutzt)' if s['aktiv'] else '') for s in N.spulen() if not s['leer'])
        except Exception:          # (the printer is off: the file's own words are enough)
            pass
        zeilen = ['Ein Druck aus diesem Projekt ist misslungen: %s%s.' % (e['datei'], ', abgebrochen nach ' + lief if lief else ''),
                  'Der Drucker meldet: %s' % (e.get('grund') or 'keinen Grund'),
                  'Teile auf der Platte: %s' % ', '.join(r.get('components') or ['unbekannt']), 'Geslict mit: %s · %s' % (r.get('filament') or 'unbekannt', json.dumps(r.get('einstellungen') or {}, ensure_ascii=False)),
                  'Im Drucker liegt: %s' % (spulen or 'unbekannt'), '',
                  'Geh der Ursache selbst nach, @NAME@ hat nicht gefragt: Sieh Dir an, was Du entschieden hast (Filamentprofil gegenüber der Spule, Temperatur, Haftung und Auflagefläche, Stützen, Ausrichtung, Wandstärke, dünne Stege). '
                  'Sag ihm in höchstens drei kurzen Sätzen den wahrscheinlichsten Grund und was jetzt anders ist. Reicht eine kleine Änderung am Teil, mach sie; liegt es am Slicen, nenn genau die Einstellung, die er umstellen soll. '
                  'Bist Du nicht sicher, sag das und nenn die eine Sache, die er ansehen soll. Halte die Lehre mit dem Werkzeug lehre in einem Satz fest.']
        werkstatt_stufe.send(db, pid, '\n'.join(zeilen), 'cad')
    print('lehren: %s geht an sein Projekt zurück' % e['datei'][:80], flush=True)
    return pid


# what the mill stops for that says something about the plan; a door, a button, a probe that finds nothing do not
STEHT = {9: 'Die Spindel wurde zu heiß', 10: 'Der Weg ging über den Rand der Fräse', 16: 'Zusammenstoß', 21: 'Die Achse fuhr an den Anschlag', 22: 'Motorfehler X', 23: 'Motorfehler Y', 24: 'Motorfehler Z', 25: 'Die Spindel klemmte', 41: 'Spindelfehler'}
_gefragt = {}


def fehllauf(x):
    """x: {mappe, datei, projekt, name, titel, halt (the firmware's number), grund, bruch (T, how much shorter), stelle, prozent, lief (s), schlecht (the user's verdict)}
    -> the project whose agent looks into it, or '': not one of vibeFab's projects (those have a session of their own), or nothing to learn from it"""
    if not x.get('projekt') or str(x.get('mappe')).startswith('hand/') or not (x.get('halt') in STEHT or x.get('bruch') or x.get('schlecht')):
        return ''
    import projects as P
    import werkstatt_ablage as ABLAGE
    import werkstatt_stufe
    with P.database() as db:
        wer = ABLAGE.wem(x['projekt'], db)
        if not any(p['id'] == wer and not p.get('archived') for p in P.projects(db)):
            return ''
        marke = '%s|%s|%s' % (x.get('mappe'), x.get('datei'), 'schlecht' if x.get('schlecht') else 'steht')
        if time.time() - _gefragt.get(marke, 0) < 6 * 3600:          # (it stops again at the same job while its agent still thinks about the first time)
            return ''
        _gefragt[marke] = time.time()
        was = '@NAME@ ist mit einem Fräsjob aus diesem Projekt nicht zufrieden' if x.get('schlecht') else 'Ein Fräsjob aus diesem Projekt ist stehen geblieben'
        zeilen = ['%s: %s (%s), Datei %s in %s.' % (was, x.get('name') or x.get('datei'), x.get('titel') or '', x.get('datei'), x.get('mappe')),
                  'Der Fräser %s ist %s mm kürzer als am Anfang, wahrscheinlich gebrochen.' % tuple(x['bruch']) if x.get('bruch') else '' if x.get('schlecht') else 'Die Fräse meldet: %s.' % (x.get('grund') or STEHT.get(x.get('halt')) or 'keinen Grund'),
                  ' '.join(t for t in ('Stelle: %s.' % x['stelle'] if x.get('stelle') else '', 'Bei %d %% des Jobs.' % x['prozent'] if x.get('prozent') is not None else '', 'Gelaufen: %s.' % _dauer(x['lief']) if x.get('lief') else '') if t), '',
                  'Geh der Ursache selbst nach, @NAME@ hat nicht gefragt: Sieh Dir an, was geplant war (Fräser, Zustellung, Vorschub, Tiefe auf einmal, Eilgänge und Eintauchen an dieser Stelle, Haltestege, Aufspannung, Platz für Halter und Spindel). '
                  'Sag ihm in höchstens drei kurzen Sätzen den wahrscheinlichsten Grund, was jetzt anders ist und ob das Werkstück noch zu retten ist. Muss der Fräsplan geändert werden, nenn genau, was. An der Fräse selbst änderst und startest Du nichts. '
                  'Bist Du nicht sicher, sag das und nenn die eine Sache, die er ansehen soll. Halte die Lehre mit dem Werkzeug lehre in einem Satz fest.']
        werkstatt_stufe.send(db, wer, '\n'.join(z for i, z in enumerate(zeilen) if z or i == 3), 'cad')
    print('lehren: %s geht an sein Projekt zurück' % str(x.get('datei'))[:80], flush=True)
    return wer


DESCRIPTION = ('Write down one lesson for every project of this workshop, after something went wrong or a try showed how it really is (a failed print, a fit that was too tight, a board that cupped): '
               '{"lehre": "<one German sentence: what happened, with which material or size, what to do differently>"}. Only what was seen, never a guess. {"lesen": true} lists what was learned so far.')


def tools(pid, ProjectTool, tracked, output):
    async def lehre(args):
        r = json.loads(args['json'])
        if not isinstance(r, dict):
            raise ValueError('Send a JSON object.')
        if r.get('lehre'):
            import projects as P
            with P.database() as db:
                name = P.project(db, pid)['name']
            merke(r['lehre'], name)
            return output(dict(ok=True))
        return output(dict(lehren=als_text() or 'Nothing learned yet.'))
    return [ProjectTool('lehre', DESCRIPTION, {'json': str}, lehre)]
