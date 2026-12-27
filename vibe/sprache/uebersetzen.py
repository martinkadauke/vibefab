"""Translates texte.json in a folder into en.json, with Claude (the program the agent comes with); a text whose gaps do not come back complete is asked again. For vibe/sprache/nachziehen.sh:  python3 uebersetzen.py <folder>"""
import json, os, re, subprocess, sys, glob, time
from concurrent.futures import ThreadPoolExecutor
cli = sorted(glob.glob('/opt/agent/lib/python3*/site-packages/claude_agent_sdk/_bundled/claude'))[-1]
O = sys.argv[1] if len(sys.argv) > 1 else '/tmp/uebersetzen'
texte = json.load(open(O + '/texte.json', encoding='utf-8'))
try: da = json.load(open(O + '/en.json', encoding='utf-8'))
except OSError: da = {}
def num(t):
    n = [0]
    def r(m): n[0] += 1; return '{%d}' % n[0]
    return re.sub(r'\{\}', r, t), n[0]
offen = [x for x in texte if x['t'] not in da]
SYSTEM = '''You translate the user interface of vibeFab, a workshop app (AI CAD, 3D printing on Bambu Lab printers, CNC milling and laser on a Makera Carvera Air, inventory, PCB) from German into natural, short US English, as a good native product writer would put it.
Rules:
- Each item has nr, de and wo (source file, a hint about the context). Answer every nr exactly once.
- {1}, {2} … are values filled in at run time (a number, a name, another phrase). Keep every one exactly once; you may reorder them. Think about what they are ("vor {1} h" = "{1} h ago").
- Keep the length: labels stay labels (1 to 3 words), buttons are verbs, sentences stay as short. Sentence case, not Title Case. Leading or trailing spaces, punctuation and fragments stay fragments (", noch {1}" = ", {1} left").
- Address the reader as "you". No exclamation marks unless there. Use the same kind of quotes “ ”. Numbers with a decimal comma become a decimal point.
- Do not translate names, file names, codes (T1, G54, Z0, M321), units, product names, or things that are already English.
- If an item is not a text for people (code, an internal key), return it unchanged.
Glossary (always the same): Fräse = mill; fräsen = to mill; Fräser = bit; Fräsbahn = toolpath; Fräsplan = milling plan; Werkstück = workpiece; Rohling = blank; Brett = board; Opferplatte/Opferstück = spoilboard; Bett = bed; Mappe = job folder; Auftrag = job; Job = job; Bestand = inventory; Fach = slot; Spule = spool; Druckplatte/Platte (3D print) = plate;
Druckdatei = print file; slicen = slice; Haftrand/Rand (3D print) = brim; Stützen = supports; Füllung = infill; Wände = walls; Naht = seam; Düse = nozzle; antasten = probe; Taster/3D-Probe = 3D probe; Höhenkarte = height map; Nullpunkt = origin; Haltestege/Stege = tabs; Anschlag/L-Winkel = L-bracket; Passstift/Stift = dowel pin; Spannen/Aufspannen = clamp/clamping;
Schruppen = roughing; Schlichten = finishing; Freischneiden = cutting out; Planen/Planfräsen = facing; Gravur = engraving; Tasche = pocket; Bohrung = hole; Fase = chamfer; Rundung = fillet; Dose = box; Einkauf = shopping list; Teileliste/Stückliste = parts list; Druckarchiv = print archive; Zeitraffer = time-lapse; Rechnen (tab) = Compute; Rechenserver = compute server;
Werkstatt = workshop; Fertigen = make; Bauteil/Teil = part; Entwurf = design; Fassung/Version = version; Papierkorb = trash; Laser = laser; Gießen = casting; Harz = resin; aushärten = cure; Unterlage = base; Kleinteile = small parts; Einstellungen = settings; Fräsdienst = mill service; Gegenprobe = cross-check; Prüfer = checker; Lauf = run; Rundruf = broadcast.'''
SCHEMA = {'type': 'object', 'additionalProperties': False, 'required': ['l'], 'properties': {'l': {'type': 'array', 'items': {'type': 'object', 'additionalProperties': False, 'required': ['nr', 'en'], 'properties': {'nr': {'type': 'integer'}, 'en': {'type': 'string'}}}}}}
def runde(p, versuch=0):
    ein = [dict(nr=i, de=num(x['t'])[0], wo=x['wo'][0].split(':')[0]) for i, x in enumerate(p)]
    try:
        r = subprocess.run([cli, '-p', '--model', 'claude-sonnet-5-5', '--effort', 'low', '--tools', '', '--setting-sources', '', '--no-session-persistence', '--system-prompt', SYSTEM, '--json-schema', json.dumps(SCHEMA), '--output-format', 'json'], input=json.dumps(ein, ensure_ascii=False), capture_output=True, text=True, timeout=400, cwd=O)
        d = json.loads(r.stdout); d = d.get('structured_output') or json.loads(d['result'])
        l = {int(x['nr']): x['en'] for x in d['l']}
    except Exception as e:
        print('!', type(e).__name__, str(e)[:120], flush=True); l = {}
    gut, rest = {}, []
    for i, x in enumerate(p):
        n = num(x['t'])[1]; en = l.get(i)
        if en is None or sorted(re.findall(r'\{(\d+)\}', en)) != [str(k + 1) for k in range(n)]: rest.append(x)
        else: gut[x['t']] = en
    if rest and versuch < 2: gut.update(runde(rest, versuch + 1))
    return gut
G = int(os.environ.get('GROESSE', '60')); pakete = [offen[i:i + G] for i in range(0, len(offen), G)][:int(os.environ.get('HOECHSTENS', '9999'))]
print(len(texte), 'Texte,', len(offen), 'offen,', len(pakete), 'Pakete', flush=True); t = time.time()
with ThreadPoolExecutor(8) as pool:
    for i, g in enumerate(pool.map(runde, pakete)):
        da.update(g); json.dump(da, open(O + '/en.neu', 'w', encoding='utf-8'), ensure_ascii=False, indent=0, sort_keys=True); os.replace(O + '/en.neu', O + '/en.json')
        if i % 10 == 9: print(i + 1, 'Pakete', len(da), 'da', round(time.time() - t), 's', flush=True)
print('fertig', len(da), 'fehlen', len([x for x in texte if x['t'] not in da]), round(time.time() - t), 's')
