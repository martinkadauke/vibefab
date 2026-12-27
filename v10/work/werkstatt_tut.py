"""vibeFab: what the mill is doing at this moment. The one place that says it, for its own page, the start page, the strip and the notices.

Earlier each of them looked for itself and fell back on the last job. While the empty sacrificial board was touched off, the page showed the last job's name, its picture, and its bar at the end. So one rule holds here, for what is known and just as well for what nobody has thought of yet:

  A job is named only while the mill works on it, when it is the one that is being measured for or started, or when it has just ended and the mill stands still. Everything else has a name of its own.

  tut(s)      s: vibemill's state -> None: what counts is the job (or nothing goes on). Else dict(art, name, text, symbol, steht, prozent, rest_min, um, klein): what it does instead
  wort(art)   the words for who holds the line to the mill
test_tut.py goes through every kind the milling service knows, and one it does not; no version gets onto the server without it (vibe/deploy/auf_stand.sh)."""
import time

AKTIV = ('gestartet', 'laeuft', 'pause')          # a job has the mill
STILL = (None, '', 'Bereit', 'Alarm')          # what the mill says of itself when it does not move
# who holds the line: its name, the words while it goes on, its sign
NAMEN = {'hoehenkarte': ('Opferplatte abtasten', 'Tastet die Opferplatte ab', 'scan-line'), 'brettcheck': ('Brett messen', 'Misst das Brett', 'scan-line'), 'messen': ('Türme antasten', 'Tastet die Türme an', 'crosshair'),
         'heim': ('Zum Nullpunkt', 'Fährt nach Hause', 'house'), 'start': ('Datei prüfen', 'Prüft die Datei auf der Karte', 'play'), 'hochladen': ('Datei laden', 'Lädt eine Datei', 'upload'),
         'gedreht': ('Datei laden', 'Lädt die angepasste Datei', 'upload'), 'karte': ('Speicherkarte', 'Liest die Speicherkarte', 'refresh-cw')}
STEHT = ('hochladen', 'gedreht', 'karte')          # the mill itself stands meanwhile: what it did last still counts
SONST = ('Fräse arbeitet', 'Arbeitet', 'fraese')
NACHLAUF = 8          # (s) after a job's end it still moves out of the way, without anybody having asked for it
_bewegt, _takt = {'seit': 0.0}, {}


def wort(art):
    return NAMEN.get(art, SONST)[1] if art else ''


def _fortschritt(i, n, beginn):
    """how long a thing with steps still takes, from its own pace"""
    t = time.time()
    if not i or not n:
        return {}
    if _takt.get('beginn') != beginn:
        _takt.update(beginn=beginn, t=t, i=i)
    out = dict(prozent=max(0, min(100, round(100 * i / n))))
    if i - _takt['i'] >= 3 and t > _takt['t']:
        rest = (n - i) * (t - _takt['t']) / (i - _takt['i'])
        out.update(rest_min=max(1, round(rest / 60)), um=time.strftime('%H:%M', time.localtime(t + rest)))
    return out


def _platte():
    """the sacrificial board that lies on the mill is touched off: how far"""
    import werkstatt_fraesjob as J
    import werkstatt_opferstueck as OP
    out = {}
    try:
        nr = (OP.aktiv() or {}).get('nr')
        if nr:
            out.update(name=nr + ' abtasten', text='Tastet %s ab' % nr)
    except (OSError, ValueError, KeyError, TypeError, LookupError):
        pass
    try:
        x = (J._frisch('/api/opferplatte', 2, 8) or {}).get('lauf') or {}
    except (ValueError, RuntimeError, OSError):
        return out
    i, n = int(x.get('i') or 0), int(x.get('n') or 0)
    if x.get('laeuft') and i:
        out.update(_fortschritt(i, n, x.get('beginn')), klein='Punkt %d von %d' % (i, n))
    elif x.get('laeuft') and n:
        out['klein'] = '%d Punkte' % n
    return out


MEHR = {'hoehenkarte': _platte}


def tut(s, heim=False):
    """heim: vibeFab itself sends it home at this moment"""
    l, v = s.get('lauf') or {}, s.get('verbindung') or {}
    if l.get('status') in AKTIV:
        _bewegt['seit'] = 0.0
        return None
    art = 'heim' if heim else (v.get('belegt') or {}).get('art')
    if not art or art in STEHT:
        if not v.get('auftrag_laeuft') and v.get('zustand') in STILL:
            _bewegt['seit'] = 0.0
            return None
        # it moves, and nobody has said what for: for a moment the end of its job, then a thing of its own
        t = time.time()
        _bewegt['seit'] = _bewegt['seit'] or t
        if t - _bewegt['seit'] < NACHLAUF:
            return None
        art = 'bewegt'
    name, text, symbol = NAMEN.get(art, SONST)
    out = dict(art=art, name=name, text=text, symbol=symbol, klein='', prozent=None, rest_min=None, um=None)
    if art in MEHR:
        out.update(MEHR[art]())
    return out
