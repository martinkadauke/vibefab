"""vibeFab: vibemill's last step for a job folder, in a process of its own (werkstatt_abschluss.py): abschluss_lauf.py <copy of its code> <job folder> <CNC folder>. The result is its last line, "@@" and JSON.

Before that, the places where the height map probes are checked for the lay the order really has: vibemill computes them against the job's zero and ignores how far that lies from anchor 1. For an order
that was moved around on its board (werkstatt_verlegen), a point could lie outside the mill's reach and still be accepted, and one in a cut-out would stop the mill. Points that do not hold are dropped, as
long as enough remain to carry the surface."""
import json
import math
import re
import sys
from pathlib import Path

import werkstatt_worte as W

LUFT, TASTER, GENUG = 5.0, 40.0, 6          # (mm) from a hole's edge · from the middle of the tool setter and its screw · points that carry a surface


def punkte(ziel, bereit):
    from vibemill import verfahrweg
    from vibemill.app import brettcheck
    f = Path(ziel) / 'einrichten.json'
    try:
        d = json.loads(f.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return []
    sagt, g = [], verfahrweg.grenzen()
    for name, e in (d.get('dateien') or {}).items():
        if not isinstance(e, dict):
            continue
        b = e.get('blatt') if isinstance(e.get('blatt'), dict) else e
        voll = dict({k: v for k, v in d.items() if k != 'dateien'}, **b)
        zb, st = voll.get('z_bezug'), voll.get('stock') or []
        if not isinstance(zb, dict) or zb.get('art') not in ('opferplatte', 'oberseite') or len(st) < 2 or voll.get('dreh'):
            continue
        ecke, (vx, vy) = [float(v) for v in (voll.get('stock_ecke') or (0, 0))[:2]], verfahrweg.versatz_aus(voll.get('origin'))
        try:
            lo = bereit.loch_umrisse(voll.get('stock_loecher'))
            pk, _ = brettcheck.punkte_fuer(zb, st, ecke)
        except (ValueError, TypeError):
            continue
        da = len(zb['punkte']) if zb.get('punkte') else len(pk)
        gut = [q for q in pk if g['X'][0] <= q[0] + vx <= g['X'][1] and g['Y'][0] <= q[1] + vy <= g['Y'][1] and not bereit.im_loch(lo, q[0] - ecke[0], q[1] - ecke[1], LUFT)
               and all(math.hypot(q[0] + vx - x, q[1] + vy - y) >= TASTER for x, y in ((279.94, 195.19), (291.15, 205.1)))]
        if len(gut) < da and len(gut) >= GENUG:
            b['z_bezug'] = dict(zb, punkte=gut)
            sagt.append('%s: %d von %d Antastpunkten weggelassen (Loch, Taster oder Verfahrweg)' % (name, da - len(gut), da))
    if sagt:
        f.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding='utf-8')
    return sagt


ABLAUF = ('Öffne in vibeFab den Auftrag. Oben steht, welcher Job als Nächstes kommt und welcher Fräser dafür rein muss.', 'Tipp auf den Job. „Vorher“ sagt Dir der Reihe nach, was Du am Brett tust, „Bereitlegen“, was Du dafür brauchst.',
          'Halt „Starten“ gedrückt. vibeFab fragt nur, was es nicht selbst weiß. Hände raus, dann tastet die Fräse die Höhe an und fräst.', 'Bleib die erste Minute dabei. „Anhalten“ und „Not-Halt“ stehen auf jeder Seite unten.',
          'Ist ein Job fertig, steht der nächste schon da. Solange das Brett liegen bleibt, wird nicht neu angetastet.')


def unsere_seite(alt):
    """the guide describes what the user really uses. vibemill's page leads through Makera Studio and wants the PDF attached to a chat in the Claude app; the user starts everything from vibeFab. The tables,
    the bits and the steps of the order stay as they are"""
    def seite(*a, **k):
        t = alt(*a, **k)
        weg = lambda muster, neu='': re.sub(muster, lambda _: neu, t, flags=re.S)
        t = weg(r' mit vibemill</div>', ' in vibeFab</div>')
        t = weg(r'<tr><th>Durchgehen mit Claude</th>.*?</tr>\s*')
        t = weg(r'<h2>Dateien für Makera Studio</h2>', '<h2>Die Jobs</h2>')
        t = weg(r'<p class=klein>Die Dateien liegen im Ordner <code>makera</code>.*?</p>', '<p class=klein>vibeFab lädt sie selbst auf die Fräse und startet nur geprüfte Dateien.</p>')
        t = weg(r'<h2>Makera Studio: Grundablauf</h2>\s*<ol>.*?</ol>', '<h2>So geht es</h2><ol>%s</ol>' % ''.join('<li>%s</li>' % z for z in ABLAUF))
        t = weg(r'<h2>Claude-Prompt</h2>.*?</pre>\s*')
        # (the jobs as every page calls them, never by a file name)
        name = lambda m: '%s %s' % (m[1], W.haupt(W.umlaute(m[2].replace('_', ' ')).split(' ')[0]).capitalize() + ''.join(' ' + W.haupt(w) for w in W.umlaute(m[2].replace('_', ' ')).split(' ')[1:]))
        t = re.sub(r'<code>(\d+\w?)_([^<]+?)\.nc</code>', name, t)
        t = re.sub(r'(?<=>)\d+\. (\d+\w?)_([^<]+?)\.nc(?=</h\d>)', name, t)
        t = weg(r'<th>SHA-256 \(Anfang\)</th>')
        t = weg(r'<td class=klein>[0-9a-f]{16}</td>(?=</tr>)')
        t = weg(r'<th>Datei</th><th>Inhalt</th><th>Werkzeuge</th>', '<th>Job</th><th>Was</th><th>Fräser</th>')
        t = weg(r'<tr><th>Dateien</th>', '<tr><th>Jobs</th>')
        t = weg(r' \(Schätzung aus dem G-Code, mit 1 min je Werkzeugwechsel\)')
        t = weg(r'<h2>Nach dem Fräsen</h2>\s*<p>.*?</p>', '<h2>Nach dem Fräsen</h2><p>vibeFab macht aus den Bildern der Kamera ein Video und fragt, wie es geworden ist. Was vom Brett übrig ist, bleibt mit seinen Ausschnitten in Deinem Bestand, wenn Du es behalten willst.</p>')
        return t
    return seite


def main(code, ziel, cnc):
    sys.path.insert(0, code)
    sys.dont_write_bytecode = True
    from vibemill import bereit, mappe
    mappe.html_seite = unsere_seite(mappe.html_seite)
    try:
        sagt = punkte(ziel, bereit)
    except Exception as e:          # (then vibemill says what is wrong with them)
        print('punkte: %s: %s' % (type(e).__name__, e), file=sys.stderr)
        sagt = []
    b = bereit.bereit(Path(ziel), cnc=Path(cnc))
    text = lambda k: [str(x) for x in b.get(k) or []]
    print('\n@@' + json.dumps(dict(fehlt=text('fehlt'), gebaut=text('gebaut'), mappen=[str(m.get('pfad') or '') for m in b.get('mappen') or []], hinweise=text('hinweise') + sagt), ensure_ascii=False))


if __name__ == '__main__':
    main(*sys.argv[1:4])
