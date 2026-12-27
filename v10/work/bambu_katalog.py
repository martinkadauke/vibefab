"""vibeFab: what Bambu Studio itself knows about one of Bambu's printers -> one small JSON file: its bed, its nozzles, its layer heights, its filaments with their temperatures and limits, Bambu's own colours.
Runs where Bambu Studio is installed (the slicer's environment), standard library only:

    python3 bambu_katalog.py "Bambu Lab A1" <output file> [<Bambu Studio's resources folder>]

Inheritance as Bambu Studio resolves it: the parent (inherits), over it the templates (include), over them the profile's own values. Read by the profile's name, never by the file's: "Support For PA/PET" lies in a file
without the slash. Which printers a profile is for says the profile (compatible_printers), not its name: a P1S prints with the X1C's. werkstatt_drucker.py makes and reads the file."""
import datetime
import json
import os
import re
import sys

FASSUNG = 2          # (shape of the file)
EIGEN = ('name', 'type', 'from', 'instantiation', 'setting_id')
GROESSEN = ('0.2', '0.4', '0.6', '0.8')
PLATTE = {'textur': 'textured_plate_temp', 'glatt': 'hot_plate_temp', 'super': 'supertack_plate_temp', 'technik': 'eng_plate_temp', 'kalt': 'cool_plate_temp'}          # (0: this plate does not suit it)
JE_DUESE = ('nozzle_temperature', 'nozzle_temperature_initial_layer', 'filament_flow_ratio', 'filament_max_volumetric_speed')
VON = (' @BBL H2D', ' @BBL P2S', ' @BBL X1C', ' @base')          # (another maker's numbers: as tuned for these printers, the best known first)
LAGE = ('Standard', 'Balanced Quality', 'Optimal', 'High Quality', 'Fine', 'Extra Fine', 'Draft', 'Extra Draft', 'Strength', 'Balanced Strength')          # (several ways to print one layer height: the usual one)


def ordner(o=''):
    for p in (o, os.environ.get('BAMBU_RESOURCES') or '', '/opt/bambu/resources', 'C:/Program Files/Bambu Studio/resources', '/Applications/BambuStudio.app/Contents/Resources'):
        if p and os.path.isdir(os.path.join(p, 'profiles', 'BBL')):
            return p
    raise SystemExit('Bambu Studio ist hier nicht zu finden.')


def lies(*p):
    with open(os.path.join(*p), encoding='utf-8') as f:
        return json.load(f)


def flach(v):
    return v if isinstance(v, list) else [] if v is None else [v]


def z(x):
    """a number as JSON writes it: 260, not 260.0"""
    try:
        f = float(str(x).strip())
    except ValueError:
        return None
    return int(f) if f == int(f) else f


class Profile:
    def __init__(self, res):
        self.res, self.roh, self.fertig = res, {}, {}
        for d, _, l in os.walk(os.path.join(res, 'profiles', 'BBL')):
            for n in l:
                if n.endswith('.json'):
                    j = lies(d, n)
                    if isinstance(j, dict) and j.get('name'):
                        self.roh[j['name']] = j

    def loese(self, n):
        if n not in self.fertig:
            d = self.roh.get(n)
            if d is None:
                raise SystemExit('Profil fehlt: %s' % n)
            r = dict(self.loese(d['inherits'])) if d.get('inherits') else {}
            for i in flach(d.get('include')):
                r.update({k: v for k, v in self.roh.get(i, {}).items() if k not in EIGEN})
            r.update({k: v for k, v in d.items() if k not in ('inherits', 'include')})
            self.fertig[n] = r
        return self.fertig[n]

    def fuer(self, art, maschine):
        """the names of the profiles of a kind one can choose on this machine"""
        return sorted(n for n, d in self.roh.items() if d.get('type') == art and d.get('instantiation') == 'true' and maschine in flach(self.loese(n).get('compatible_printers')))


def eins(r, k):
    return next(iter(flach(r.get(k))), None)


def zahl(r, k):
    return z(eins(r, k) or 0) or 0


def masse(m):
    """the machine's bed: (length, depth, height), the corner nothing may lie in, and what the second nozzle reaches"""
    ecke = lambda l: [tuple(z(v) for v in p.strip().split('x')) for p in l]
    p = ecke(flach(m['printable_area']))
    out = dict(bett=[max(x for x, _ in p), max(y for _, y in p), z(m['printable_height'])])
    aus = ecke(flach(m.get('bed_exclude_area')))
    if len(aus) > 2:
        out['frei'] = [max(x for x, _ in aus), max(y for _, y in aus)]          # (from the left front corner)
    je = [ecke(str(q).split(',')) for q in flach(m.get('extruder_printable_area'))]
    if len(je) > 1:
        hoch = [z(h) for h in flach(m.get('extruder_printable_height'))]
        out['duese2'] = dict(x=[min(x for x, _ in je[1]), max(x for x, _ in je[1])], hoehe=hoch[1] if len(hoch) > 1 else out['bett'][2])
        out['duese1'] = dict(x=[min(x for x, _ in je[0]), max(x for x, _ in je[0])], hoehe=hoch[0] if hoch else out['bett'][2])
    return out


def katalog(modell, res=''):
    res = ordner(res)
    P, m4 = Profile(res), modell + ' 0.4 nozzle'
    if m4 not in P.roh:
        raise SystemExit('Diesen Drucker kennt Bambu Studio hier nicht: %s' % modell)
    m = P.loese(m4)
    kennung = next((n[:-5] for n in sorted(os.listdir(os.path.join(res, 'printers'))) if n.endswith('.json') and n != 'filaments_blacklist.json' and
                    next(iter(lies(res, 'printers', n).values()), {}).get('display_name') == modell), '')          # (how it calls itself on the network: N6, N2S, C12 …)
    # which value of a list belongs to which nozzle: the lists name their kinds. A second nozzle fed through a tube has values of its own (the X2D), two alike share theirs (the H2D)
    arten = lambda r: flach(r.get('filament_extruder_variant')) or ['Direct Drive Standard']

    def je(r):
        a = arten(r)
        rechts = next((i for i, x in enumerate(a) if x.startswith('Bowden')), 0)
        return 'L' * (rechts or len(a)) + 'R' * (len(a) - rechts if rechts else 0)

    def paar(r, k):
        l, j = [z(v) for v in flach(r.get(k))], je(r)
        return [l[0], l[j.index('R')] if 'R' in j and len(l) == len(j) else l[0]]

    # Bambu's list of what does not suit an AMS: the rules for this printer, a standard nozzle and an AMS without the track switch
    regeln = [q for q in lies(res, 'printers', 'filaments_blacklist.json')['blacklist'] if q.get('slot') == 'ams' and not q.get('has_filament_switch') and (not q.get('model_id') or kennung in q['model_id'])
              and (not q.get('nozzle_flows') or 'Standard' in q['nozzle_flows'])]

    def ams(name, r):
        typ, h = eins(r, 'filament_type'), eins(r, 'filament_vendor')
        l = [q for q in regeln if (not q.get('type') or q['type'] == typ) and (not q.get('types') or typ in q['types']) and (not q.get('vendor') or q['vendor'] == h) and (not q.get('name') or q['name'] == name)
             and (not q.get('name_suffix') or name.endswith(q['name_suffix'])) and (not q.get('type_suffix') or typ.endswith(q['type_suffix']))]
        return 'nein' if any(q.get('action') == 'prohibition' for q in l) else 'vorsicht' if l else 'ja'

    def fakten(n):
        r, name = P.loese(n), n.split(' @')[0]
        h, t, st = eins(r, 'filament_vendor'), [z(v) for v in flach(r.get('filament_dev_ams_drying_temperature'))], [z(v) for v in flach(r.get('filament_dev_ams_drying_time'))]
        bett = {k: zahl(r, s) for k, s in PLATTE.items()}
        erste = {k: zahl(r, s + '_initial_layer') for k, s in PLATTE.items() if zahl(r, s + '_initial_layer') != bett[k]}
        rechts = ('gut', 'nein', 'kritisch', 'warnung')[(int(zahl(r, 'filament_extruder_compatibility')) >> 3 & 7) % 4] if int(zahl(r, 'filament_printable')) & 2 else 'nein'          # (three bits for each nozzle, the right one is the second)
        out = dict(sorte=re.sub(r'^(Bambu|Generic|eSUN|SUNLU|Overture) ', '', name), hersteller='' if h == 'Generic' else h, typ=eins(r, 'filament_type'), id=r.get('filament_id'), duese1=paar(r, 'nozzle_temperature_initial_layer'),
                   duese=paar(r, 'nozzle_temperature'), bereich=[zahl(r, 'nozzle_temperature_range_low'), zahl(r, 'nozzle_temperature_range_high')], bett=bett)
        if erste:
            out['bett1'] = erste
        out.update(dichte=zahl(r, 'filament_density'), fluss=paar(r, 'filament_flow_ratio'), tempo=paar(r, 'filament_max_volumetric_speed'))
        if t and st and t[0] and st[0] and t[0] > 0 and st[0] > 0:          # (AMS 2 Pro, AMS HT; whether the AMS 2 Pro gets hot enough)
            out.update(trocknen=[t[0], st[0]], trocknen_ht=[t[1] if len(t) > 1 else t[0], st[1] if len(st) > 1 else st[0]], ams_reicht='0' in flach(r.get('filament_dev_ams_drying_ams_limitations')))
        out.update(rechts=rechts, gehaertet=zahl(r, 'required_nozzle_HRC') >= 40, ams=ams(name, r))
        if zahl(r, 'filament_is_support'):
            out['stuetze'] = True
        if zahl(r, 'chamber_temperatures'):
            out['bauraum'] = zahl(r, 'chamber_temperatures')
        return out

    # the nozzle sizes a filament goes through, and the name of its profile for each
    da, namen = [mm for mm in GROESSEN if '%s %s nozzle' % (modell, mm) in P.roh], {}
    for mm in da:
        for n in P.fuer('filament', '%s %s nozzle' % (modell, mm)):
            namen.setdefault(n.split(' @')[0], {})[mm] = n
    geschwister = lambda s: (s, re.sub(r'^Generic ', 'Bambu ', s), re.sub(r'^Bambu ', 'Generic ', s))
    profile, stamm = {}, {}
    for s, je_mm in sorted(namen.items(), key=lambda q: q[1].get('0.4', '')):
        if '0.4' in je_mm:
            n = je_mm['0.4']
            f = fakten(n)
            profile[n] = dict(f, groessen=[mm for mm in da if any(mm in namen.get(g, {}) for g in geschwister(s))])
            if je(P.loese(n)) != 'LLLRRR':
                profile[n]['je'] = je(P.loese(n))
            stamm[s] = n
    if len(profile) < 20:
        raise SystemExit('Nur %d Profile für %s: falscher Ordner?' % (len(profile), modell))

    # everything else Bambu knows by a number (eSUN, SUNLU, Polymaker …), as tuned for its other printers: their numbers go over this printer's Generic profile
    schon, andere = {p['id'] for p in profile.values()}, {}
    for n in sorted(P.roh):
        if n.startswith('fdm_'):
            continue
        i = P.loese(n).get('filament_id')
        if not i or i in schon or i in andere:
            continue
        name = n.split(' @')[0]
        von = next((name + e for e in VON if name + e in P.roh), n)
        andere[i] = {k: v for k, v in dict(fakten(von), von=(von.split(' @') + [''])[1]).items() if k not in ('id', 'rechts', 'bauraum')}          # (which nozzle and how warm the room: that is another printer's)

    # Bambu's own colours, by the number of the filament: [German name, "#rrggbb" or ["#…", "#…"], the English name on the label where it differs]
    farben = {}
    for f in lies(res, 'profiles', 'BBL', 'filament', 'filaments_color_codes.json')['data']:
        hex_ = ['klar' if len(c) == 9 and c.endswith('00') else c[:7].upper() for c in f['fila_color']]
        de, en = ((f['fila_color_name'].get(l) or '').strip() for l in ('de', 'en'))
        farben.setdefault(f['fila_id'], []).append([de or en, hex_ if len(hex_) > 1 else hex_[0], *([en] if de and en and de != en else [])])

    lagen = {}
    for mm in da:
        l = {}
        for n in P.fuer('process', '%s %s nozzle' % (modell, mm)):
            r, art = P.loese(n), re.sub(r'^[\d.]+mm ', '', n.split(' @')[0])
            l.setdefault('%.2f' % z(eins(r, 'layer_height')), []).append((LAGE.index(art) if art in LAGE else 99, n))
        lagen[mm] = {h: min(x)[1] for h, x in sorted(l.items())}
    b = masse(m)
    kiste = lies(res, 'printers', kennung + '.json') if kennung else {}
    geraet = next(iter(kiste.values()), {}).get('print') or {}
    return dict(form=FASSUNG, quelle='Bambu Studio, resources/profiles/BBL', fassung=lies(res, 'profiles', 'BBL.json')['version'], drucker=m4, modell=modell, kennung=kennung, gebaut=datetime.date.today().isoformat(),
                je=je(P.loese(next(iter(profile)))), duese_ab_werk=','.join(dict.fromkeys(flach(P.roh[m4].get('nozzle_type')))), duesen=2 if 'duese2' in b else 1, **b, groessen=da,
                bauraum=bool(geraet.get('support_chamber_temp_edit') or geraet.get('support_chamber')), lagen=lagen, stamm=stamm, profile=profile, andere=andere, farben=farben)


if __name__ == '__main__':
    d = katalog(sys.argv[1], sys.argv[3] if len(sys.argv) > 3 else '')
    os.makedirs(os.path.dirname(os.path.abspath(sys.argv[2])), exist_ok=True)
    with open(sys.argv[2], 'w', encoding='utf-8') as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    print(d['modell'], d['fassung'], '·', len(d['profile']), 'Profile,', len(d['andere']), 'andere,', sum(map(len, d['farben'].values())), 'Farben, Bett', d['bett'], 'Düsen', d['duesen'])
