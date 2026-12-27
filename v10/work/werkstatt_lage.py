"""vibeFab: does the mill know where it stands?

A start reckons from where the mill believes it is. That is wrong after a job broken off with the bit down (the next start went 3 mm higher than told, into the end switch), after a
run home that did not arrive (it counts from nowhere then: 271 / 206 / 3), and when a motor has switched itself off because something held it. Unlocking clears the fault, not the error. So it is
kept here, in a file, until the mill has really been home; so long nothing starts.

  halt_nr(v)      why it stands, as the firmware's number. A run home that a motor broke off only says "homing failed" (2), which unlocking would clear; the motor's own word stands beside it, and a
                  motor that has switched itself off comes back with a restart only
  worte(v)        (why it stands, what the user does about it): the one table of words for the card, the strip, the start page and the phone
  beobachte(s)    every look at the mill passes here          verloren(s)    since when it may be wrong; 0: it knows          satz()    that, said to the user
  abbruch(neu)    a job was broken off by hand. neu: vibemill knows of it too and its own way home is safe then; before that, only switching off and on is"""
import json
import re
import time

import werkstatt_ablage as ABLAGE
import werkstatt_neustart as NEUSTART

MOTOR = re.compile(r'\b([XYZ]) motor alarm', re.I)
LEER = dict(t=0, warum='', achse='', neu=False, faehrt=False, aus=False, mal=0)          # aus: its power was off since (then it has gone home by itself). mal: how often a motor has given up since it was last home
_d = dict(LEER, da=False)


# the machine's own stop reasons: (what happened, what the user does about it, seconds it may stand before the phone rings: a stop by hand is the user's own)
STOPP = {1: ('Die Fräse ist angehalten', 'Sieh nach, dann entsperr sie', 120), 2: ('Der Nullpunkt wurde nicht gefunden', 'Steht etwas im Weg?', 0), 3: ('Das Antasten hat nicht geklappt', 'Sieh Probe und Brett an, dann entsperr sie', 0),
         4: ('Die Kalibrierung hat nicht geklappt', 'Sieh nach, dann entsperr sie', 0), 9: ('Die Spindel ist zu heiß', 'Lass sie abkühlen, dann entsperr sie', 0), 10: ('Sie ist am Rand ihres Wegs', 'Entsperr sie, die Lage bleibt gültig', 0),
         11: ('Die Haube ist offen', 'Mach sie zu, dann entsperr die Fräse', 0), 12: ('Der Taster ist gestört', 'Sieh den Stecker an, dann entsperr sie', 0), 13: ('Not-Aus ist gedrückt', 'Dreh den roten Knopf, bis er herausspringt, dann entsperr sie', 0),
         14: ('Das Netzteil ist zu heiß', 'Lass sie abkühlen, dann entsperr sie', 0), 15: ('Ihr Nullpunkt fehlt', 'Starte die Referenzfahrt', 0), 16: ('Zusammenstoß erkannt', 'Sieh erst nach, dann entsperr sie', 0),
         21: ('Sie ist an den Anschlag gefahren', 'Sieh nach, dann starte sie neu', 0), 22: ('Der Motor X meldet einen Fehler', 'Starte sie neu', 0), 23: ('Der Motor Y meldet einen Fehler', 'Starte sie neu', 0),
         24: ('Der Motor Z meldet einen Fehler', 'Starte sie neu', 0), 25: ('Die Spindel klemmt', 'Sieh nach, dann starte sie neu', 0), 26: ('Die Speicherkarte macht Fehler', 'Starte sie neu', 0),
         41: ('Die Spindel meldet einen Fehler', 'Starte sie neu', 0)}
STOPP.update({n: ('Der Werkzeugwechsel hat nicht geklappt', 'Sieh nach, dann entsperr sie', 0) for n in (5, 6, 7, 8)})


def worte(v):
    g = halt_nr(v)
    if g > 20 and g != int(v.get('halt_grund') or 0):          # (a run home that a motor broke off)
        return 'Motor %s hat abgeschaltet' % 'XYZ'[g - 22], 'Sieh erst nach, was klemmt, dann starte sie neu'
    if g in STOPP:
        return STOPP[g][:2]
    import werkstatt_fraesjob as J          # (one we do not know: vibemill's words, cleaned)
    return J._klar(v.get('halt') or 'Die Fräse steht'), 'Neustart nötig' if g > 20 else J._klar(v.get('halt_handlung')) or 'Sieh nach, dann entsperr sie'


def _datei():
    return ABLAGE.werkstatt('fraese_lage.json')


def lies():
    if not _d['da']:
        _d['da'] = True
        try:
            _d.update({k: x for k, x in json.loads(_datei().read_text(encoding='utf-8')).items() if k in LEER})
        except (OSError, ValueError, AttributeError):
            pass
    return _d


def merk(**k):
    lies()
    if any(_d[a] != b for a, b in k.items()):
        _d.update(k)
        try:
            _datei().write_text(json.dumps({a: _d[a] for a in LEER}), encoding='utf-8')
        except OSError as e:
            print('fraese lage: %s' % e, flush=True)


def halt_nr(v):
    g = int(v.get('halt_grund') or 0)
    if v.get('zustand') != 'Alarm' or g > 20:
        return g
    m = next((m for m in (MOTOR.search(str(x)) for x in v.get('fw_fehler') or []) if m), None)          # (vibemill tells the firmware's lines for half an hour: after that the note here says it)
    selbst = str(v.get('motor_alarm') or '').upper()[:1]          # (vibemill from 71533ec on keeps it itself, over its own restarts)
    achse = selbst if selbst and selbst in 'XYZ' else m[1].upper() if m else lies()['achse'] if lies()['warum'] == 'motor' else ''
    return 22 + 'XYZ'.index(achse) if achse else g


def abbruch(neu):
    merk(**dict(LEER, t=time.time(), warum='abbruch', neu=bool(neu)))


def vermisst(um=''):
    """vibemill starts nothing before a run home that looks for the switches: something was broken off, and not by a button here. um: '14:16', when that was"""
    if lies()['t']:
        return
    t, m = time.time(), re.fullmatch(r'(\d\d):(\d\d)', um)
    if m:
        x = time.localtime(t)
        t0 = time.mktime((x.tm_year, x.tm_mon, x.tm_mday, int(m[1]), int(m[2]), 0, 0, 0, -1))
        t = t0 if t0 <= t else t0 - 86400
    merk(**dict(LEER, t=t, warum='abbruch', neu=True))


def beobachte(s):
    v, d = s.get('verbindung') or {}, lies()
    g = halt_nr(v) if v.get('frisch') and v.get('zustand') == 'Alarm' else 0
    if g == 1 and any('during cycle' in str(x) for x in v.get('fw_fehler') or []):          # (stopped in the middle of something, by whomever)
        vermisst()
    if 22 <= g <= 24 and (d['warum'] != 'motor' or d['aus'] or NEUSTART._lies().get('ende', 0) > d['t'] and not NEUSTART.laeuft()):          # (off and on again, and it did not get home either)
        merk(**dict(LEER, t=time.time(), warum='motor', achse='XYZ'[g - 22], mal=d['mal'] + 1))
    elif g == 2 and d['warum'] not in ('motor', 'heim'):
        merk(**dict(LEER, t=time.time(), warum='heim'))
    elif d['t'] and not d['aus'] and (s.get('ha') or {}).get('steckdose_an') is False:
        merk(aus=True)


def verloren(s):
    beobachte(s)
    d, v, n = lies(), s.get('verbindung') or {}, NEUSTART._lies()
    if not d['t']:
        return 0
    z = v.get('zustand') if v.get('frisch') else None
    if z == 'Referenzfahrt':
        merk(faehrt=True)
    elif z == 'Alarm':
        merk(faehrt=False)          # (that one did not arrive either)
    elif z == 'Bereit' and (d['faehrt'] or d['aus']) or n.get('schritt') == 'fertig' and n.get('ende', 0) > d['t'] or d['warum'] == 'abbruch' and ((s.get('lauf') or {}).get('gestartet_um') or 0) > d['t']:
        merk(**LEER)
    elif z == 'Bereit':          # (it went home between two looks: vibemill knows)
        import werkstatt_fraesjob as J
        try:
            h = J._frisch('/api/fraese/home', 1.5, 8) or {}
        except (ValueError, RuntimeError):
            h = {}
        if h.get('schritt') == 'fertig' and not h.get('laeuft') and (h.get('seit') or 0) >= d['t'] or (v.get('seit') or 0) > d['t'] and _zu_hause():
            merk(**LEER)
    return _d['t']


def _zu_hause():
    """does it stand where the run home after switching on ends, a millimetre off every switch? (He pulled the plug by hand, so nobody saw its power go. A run that did not arrive counts upwards from
    nought: 0 / 220 / 0)"""
    import werkstatt_fraesjob as J
    try:
        w = J._frisch('/api/fraese/abfrage', 1.5, 6) or {}
        return all(abs(float(w['maschine_' + a]) + 1) < .05 for a in 'xyz')
    except (ValueError, RuntimeError, KeyError, TypeError):
        return False


def satz():
    d = lies()
    um = time.strftime('%H:%M', time.localtime(d['t']))
    return {'heim': 'Die Referenzfahrt um %s kam nicht an. Die Fräse weiß nicht, wo sie steht.' % um,
            'motor': 'Um %s hat Motor %s abgeschaltet. Die Fräse weiß nicht, wo sie steht.' % (um, d['achse'])}.get(d['warum'], 'Seit dem Abbruch um %s weiß die Fräse nicht sicher, wo sie steht.' % um)
