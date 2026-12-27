"""Degas and cure epoxy in the X2D: shaking epoxy lets bubbles out, the X2D can shake and heat its chamber, which is ideal for curing, as a step in vibeFab.

A normal X2D print file (.gcode.3mf) that prints nothing:
  1 Entgasen   Bett warm (hoechstens 35 °C: duenneres Harz, Blasen steigen), Kammer zu (Lueftung auf Heizen = umwaelzen),
               Druckkopf ruettelt in Stoessen (±1,5 mm, sehr schnell, an seiner Parkstelle) – der Rahmen und das Bett vibrieren mit
  2 Gelieren   Bett lauwarm, Kammer zu, Ruhe (Ruetteln stoert jetzt nur)
  3 Nachhaerten (wahlweise) Kammer 40 °C nach dem Gelieren
  Ende         Heizung aus, Kammer 3 min durchlueften, Signalton. Die Restzeit steht die ganze Zeit am Display (M73).
Safety: NO homing and NO Z movement (the mold stands on the bed), nozzles off, no extruding, temperatures
capped (bed ≤ 40 °C, chamber ≤ 45 °C, total ≤ 24 h). The first run is a dry run WITHOUT resin, with someone at the printer.
Values for CREATIVEPOXY Resin 20: pot life 120 min at 25 °C, +10 °C halves it; working range 15–35 °C;
max. 20 mm per pour; cured through after ~24 h at 23 °C; use up to 85 °C. Pour epoxy only into silicone.

  python3 werkstatt_harz.py --projekt "<Name>" [--entgasen 20] [--gelieren 6] [--nachhaerten 0] [--ohne-ruetteln] [--ziel DIR]
"""
import argparse
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

import werkstatt_ablage as ABLAGE
import werkstatt_drucker as DR

NAS = ABLAGE.NAS
CAD_PY = os.environ.get('BOARD_CAD_PYTHON', '/opt/boardcad/bin/python')
GRENZE = dict(bett=40, kammer=45, stunden=24)


def programm(entgasen_min=20, gelieren_h=6.0, nachhaerten_h=0.0, ruetteln=True, bett_entgasen=35, bett_gelieren=30,
             kammer_nach=40, stoss_s=30, pause_s=90):
    """-> (G-Code, Minuten gesamt)"""
    bett_entgasen = min(int(bett_entgasen), 35, GRENZE['bett'])
    bett_gelieren = min(int(bett_gelieren), GRENZE['bett'])
    kammer_nach = min(int(kammer_nach), GRENZE['kammer'])
    gesamt = entgasen_min + gelieren_h * 60 + nachhaerten_h * 60 + 3
    if gesamt > GRENZE['stunden'] * 60:
        raise ValueError('Höchstens %d Stunden.' % GRENZE['stunden'])
    g = []
    stand = [0.0]

    def fort(minuten):
        stand[0] += minuten
        p = min(99, int(100 * stand[0] / gesamt))
        g.append('M73 P%d R%d' % (p, max(0, round(gesamt - stand[0]))))

    def warten(minuten, text):
        g.append('; --- %s: %g min' % (text, minuten))
        rest = minuten
        while rest > 0:
            s = min(5.0, rest)
            g.append('G4 S%d' % round(s * 60))
            fort(s)
            rest -= s

    g += ['; HEADER_BLOCK_START', '; BambuStudio 02.08.02.61',
          '; model printing time: %dh %dm; total estimated time: %dh %dm' % (gesamt // 60, gesamt % 60, gesamt // 60, gesamt % 60),
          '; total layer number: 1', '; total filament length [mm] : 0.00', '; total filament volume [cm^3] : 0.00',
          '; total filament weight [g] : 0.00', '; max_z_height: 0.00', '; filament: 1', '; HEADER_BLOCK_END', '',
          '; vibeFab: Epoxid entgasen und aushaerten (werkstatt_harz.py). Druckt nichts, referenziert nicht, faehrt nie in Z.',
          '; EXECUTABLE_BLOCK_START', 'M73 P0 R%d' % round(gesamt),
          'M104 S0 T0', 'M104 S0 T1', 'M106 S0', 'M106 P2 S0', 'M106 P3 S0', 'M106 P10 S0',
          'M960 S5 P1 ; Logo-Lampe an',
          'M145 P1 ; Lueftung auf Heizen: Kammer zu, Luft wird umgewaelzt',
          'M140 S%d ; Bett warm: Harz wird duenner, Blasen steigen' % bett_entgasen,
          'M1006 S1', 'M1006 A60 B10 L50 C60 D10 M50 E60 F10 N50', 'M1006 W']
    # 1 Degas: bursts of short, fast movements of the print head around its park position (relative, no homing)
    g.append('; === 1 Entgasen: %d min ===' % entgasen_min)
    if ruetteln:
        g += ['M204 S10000', 'M220 S100']
        t = 0
        while t < entgasen_min * 60:
            n = int(stoss_s * 40)          # about 40 short moves per second (~20 Hz back and forth)
            g.append('; Ruettelstoss %ds' % stoss_s)
            g.append('G91')
            for i in range(n // 4):
                g += ['G1 X1.5 F30000', 'G1 X-1.5 F30000', 'G1 Y1.5 F30000', 'G1 Y-1.5 F30000']
            g += ['G90', 'M400']
            fort(stoss_s / 60)
            ruhe = min(pause_s, entgasen_min * 60 - t - stoss_s)
            if ruhe > 0:
                g.append('G4 S%d' % ruhe)
                fort(ruhe / 60)
            t += stoss_s + max(0, ruhe)
    else:
        warten(entgasen_min, 'Entgasen ohne Ruetteln (nur Waerme)')
    # 2 Gelieren
    g += ['; === 2 Gelieren: %g h ===' % gelieren_h, 'M140 S%d' % bett_gelieren]
    warten(gelieren_h * 60, 'Gelieren')
    # 3 Nachhaerten
    if nachhaerten_h > 0:
        g += ['; === 3 Nachhaerten: %g h bei %d °C ===' % (nachhaerten_h, kammer_nach), 'M145 P1', 'M141 S%d' % kammer_nach, 'M140 S%d' % kammer_nach]
        warten(nachhaerten_h * 60, 'Nachhaerten')
    # Ende
    g += ['; === Ende ===', 'M140 S0', 'M141 S0', 'M145 P0 ; Lueftung auf Kuehlen', 'M106 P3 S255 ; Kammer 3 min durchlueften', 'G4 S180',
          'M106 P3 S0', 'M73 P100 R0',
          'M1006 S1', 'M1006 A53 B10 L50 C53 D10 M50 E53 F10 N50', 'M1006 A57 B10 L50 C57 D10 M50 E57 F10 N50',
          'M1006 A60 B10 L50 C60 D10 M50 E60 F10 N50', 'M1006 W', 'M400', '; EXECUTABLE_BLOCK_END', '']
    return '\n'.join(g), gesamt


def _bild(text_oben, text_unten):
    """Preview for the display (512 × 512): amber drop and two lines; made with Pillow from the CAD environment"""
    code = r'''
import sys
from PIL import Image, ImageDraw, ImageFont
oben, unten, ziel = sys.argv[1:4]
im = Image.new("RGB", (512, 512), (24, 27, 30)); d = ImageDraw.Draw(im)
d.ellipse((156, 150, 356, 350), fill=(232, 150, 30)); d.polygon([(256, 40), (176, 200), (336, 200)], fill=(232, 150, 30))
d.ellipse((200, 230, 240, 270), fill=(255, 214, 140))
def font(n):
    for f in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"):
        try: return ImageFont.truetype(f, n)
        except OSError: pass
    return ImageFont.load_default()
for y, t, n in ((372, oben, 64), (452, unten, 40)):
    f = font(n); w = d.textlength(t, font=f); d.text(((512 - w) / 2, y), t, fill=(240, 240, 240), font=f)
im.save(ziel)
'''
    with tempfile.TemporaryDirectory() as tmp:
        ziel = os.path.join(tmp, 'b.png')
        subprocess.run([CAD_PY, '-c', code, text_oben, text_unten, ziel], check=True, capture_output=True, timeout=60)
        return open(ziel, 'rb').read()


def _vorlage():
    """a real X2D print file as a shell (structure, configuration); only Metadata/plate_1.* are replaced"""
    v = ABLAGE.werkstatt('harz-vorlage.gcode.3mf')
    if not v.is_file():
        v.parent.mkdir(parents=True, exist_ok=True)
        kandidaten = [f for f in sorted((NAS / 'Projects').glob('*/druck/*.gcode.3mf')) if f.with_name(f.name + '.json').is_file()]          # (with the slicer's word beside it: ours, so for the X2D)
        if not kandidaten:
            raise RuntimeError('Keine X2D-Druckdatei als Vorlage gefunden (erst einmal etwas für den X2D slicen).')
        shutil.copyfile(kandidaten[0], v)
    return v


def datei(ziel_ordner, name, gcode, minuten, oben='HARZ', unten=''):
    """baut die .gcode.3mf: Vorlage, eigener G-Code + md5, eigenes Bild, Zeit in slice_info"""
    roh = gcode.encode()
    bild = _bild(oben, unten or '%dh %02dm' % (minuten // 60, minuten % 60))
    out = Path(ziel_ordner) / name
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(_vorlage()) as zin, zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as zout:
        da = {i.filename for i in zin.infolist()}
        for n in ('Metadata/plate_1.png', 'Metadata/plate_1_small.png'):          # (Bambu CLI creates no preview, but .rels names one)
            if n not in da:
                zout.writestr(n, bild)
        for item in zin.infolist():
            n = item.filename
            if n == 'Metadata/plate_1.gcode':
                zout.writestr(item, roh)
            elif n == 'Metadata/plate_1.gcode.md5':
                zout.writestr(item, hashlib.md5(roh).hexdigest().upper())
            elif re.fullmatch(r'Metadata/(plate_1|plate_1_small|top_1|pick_1|plate_no_light_1)\.png', n):
                zout.writestr(item, bild)
            elif n == 'Metadata/slice_info.config':
                s = zin.read(n).decode('utf-8')
                s = re.sub(r'(key="prediction" value=")\d+', r'\g<1>%d' % (minuten * 60), s)
                s = re.sub(r'(key="weight" value=")[\d.]+', r'\g<1>0.00', s)
                s = re.sub(r'used_m="[\d.]+" used_g="[\d.]+"', 'used_m="0.00" used_g="0.00"', s)
                s = re.sub(r'\s*<object [^>]*/>', '', s)
                zout.writestr(item, s.encode())
            else:
                zout.writestr(item, zin.read(n))
    for p in (out, out.parent):
        try:
            os.chmod(p, 0o666 if p.is_file() else 0o777)
        except OSError:
            pass
    return out


ANLEITUNG = '''🧪 Epoxid im X2D entgasen und aushärten – {name}
1. Probelauf zuerst einmal OHNE Harz, mit Dir am Drucker: Rüttelt er, wird das Bett warm, läuft die Zeit am Display?
2. Bett ganz nach unten fahren (nach einem Druck steht es schon unten). Form höchstens 50 mm hoch.
3. Silikonform auf ein Blech oder eine Silikonmatte stellen, damit kein Harz aufs Bett kommt. Mittig aufs Bett, nicht unter den Druckkopf.
4. Harz mischen ({harz}), langsam und dünn eingießen, Form aufs Bett, Tür zu, Datei starten.
5. {phasen}
6. Danach ist es fest, aber erst nach ~24 h ganz durch (Resin 20); vorsichtig entformen.
Nicht mit Filament-Trocknen im AMS gleichzeitig. Bei dickeren Güssen als 20 mm: in Schichten gießen.'''


def bauen(projekt, ziel_ordner=None, entgasen_min=20, gelieren_h=6.0, nachhaerten_h=0.0, ruetteln=True, nr=None, teil='Harz', harz='Resin 20, 100 : 35 nach Gewicht'):
    """-> dict(datei, anleitung, minuten): the file lies with the project's print files on the NAS"""
    gcode, minuten = programm(entgasen_min, gelieren_h, nachhaerten_h, ruetteln)
    minuten = round(minuten)
    ordner = Path(ziel_ordner) if ziel_ordner else NAS / 'Projects' / ABLAGE.zu_name(projekt) / 'druck'
    if nr is None:
        nrs = [int(m.group(1)) for f in (ordner.glob('*.gcode.3mf') if ordner.is_dir() else []) for m in [re.match(r'(\d\d)-', f.name)] if m]
        nr = max(nrs, default=0) + 1
    try:
        from werkstatt_x2d import x2d_dateiname
        name = x2d_dateiname(nr, teil, 'EPOXID', '%dh' % max(1, round(minuten / 60)), projekt)
    except Exception:
        name = '%02d-%s-EPOXID_%s.gcode.3mf' % (nr, teil, re.sub(r'[^A-Za-z0-9]', '', projekt)[:12])
    f = datei(ordner, name, gcode, minuten, unten='%s · %dh' % ('Rütteln + Wärme' if ruetteln else 'Wärme', round(minuten / 60)))
    phasen = '%d min Entgasen (Bett 35 °C%s), %g h Gelieren (Bett 30 °C)%s, dann 3 min Durchlüften und ein Signalton.' % (
        entgasen_min, ', Rütteln in Stößen' if ruetteln else '', gelieren_h, ', %g h Nachhärten bei 40 °C' % nachhaerten_h if nachhaerten_h else '')
    text = ANLEITUNG.format(name=f.name, harz=harz, phasen=phasen)
    f.with_suffix('').with_suffix('.txt').write_text(text, encoding='utf-8')
    return dict(datei=str(f), name=f.name, minuten=minuten, anleitung=text)


# ---------------------------------------------------------------- the sheet in the workshop (vibe-harz.js): before it, only the agent could make such a file
WAHL = dict(entgasen=(10, 20, 30), gelieren=(4, 6, 8, 12), nach=(0, 2, 4))
SCHRITTE = ('Stell die Silikonform auf ein Blech oder eine Matte, höchstens 50 mm hoch', 'Misch das Harz (%s) und gieß es langsam und dünn ein, höchstens 20 mm je Guss', 'Stell die Form mitten aufs Bett. Es muss ganz unten stehen',
            'Mach die Tür zu und starte die Datei am Drucker', 'Nimm das Teil nach dem Signalton vorsichtig heraus. Ganz durch ist es erst nach 24 Stunden')


def _gewollt(d):
    w = {k: min(l, key=lambda q, k=k: abs(q - float(d.get(k) if str(d.get(k) or '').strip() else dict(entgasen=20, gelieren=6, nach=0)[k]))) for k, l in WAHL.items()}
    return dict(w, ruetteln=str(d.get('ruetteln', '1')).lower() not in ('0', 'false', 'none', ''))


def _wohin(mid):
    """(the project's short name, its folder for print files): of the order at the mill this belongs to, else a place of its own"""
    if mid:
        import brett_loecher as BL
        import werkstatt_opferstueck as OP
        m = next((q for q in OP._mappen() if q.get('id') == mid), None)
        q = re.search(r'/Projects/([^/]+)/', BL.quelle(m) if m else '')
        if q:
            return re.sub(r'[^A-Za-z0-9]', '', q[1].translate(str.maketrans(dict(ä='ae', ö='oe', ü='ue', Ä='Ae', Ö='Oe', Ü='Ue', ß='ss'))))[:12] or 'Harz', NAS / 'Projects' / q[1] / 'druck'
    return 'Harz', NAS / 'Projects' / 'Harz' / 'druck'


def _schon():
    """has such a file run once? The first time goes without resin"""
    try:
        import werkstatt_archiv as A
        return any('EPOXID' in str(x.get('name') or x.get('datei') or '') and x.get('z') in ('fertig', 'gut') for x in A.stand('EPOXID', 0, 10).get('drucke') or [])
    except Exception:
        return False


def geht():
    """the program heats the closed room and shakes with this one printer's own commands: nobody has tried it on another"""
    return DR.kurz() == 'X2D'


def stand(d):
    if not geht():
        raise ValueError('Aushärten im Drucker geht bisher nur mit dem X2D.')
    w, (kurz, _) = _gewollt(d), _wohin(str(d.get('mappe') or ''))
    minuten = round(programm(w['entgasen'], w['gelieren'], w['nach'], w['ruetteln'])[1])
    return dict(w, wahl=WAHL, minuten=minuten, name=_name(kurz, minuten), schritte=[s % 'Resin 20, 100 : 35 nach Gewicht' if '%s' in s else s for s in SCHRITTE], probe=not _schon())


def _name(kurz, minuten):
    from werkstatt_x2d import x2d_dateiname
    return x2d_dateiname(1, 'Harz', 'EPOXID', '%dh' % max(1, round(minuten / 60)), kurz)


def tat(was, d):
    """makes the file and puts it on the printer. Nothing starts by that"""
    if was != 'laden':
        raise ValueError('Das gibt es hier nicht.')
    import werkstatt_x2d_netz as N
    w, (kurz, ordner) = _gewollt(d), _wohin(str(d.get('mappe') or ''))
    ordner.mkdir(parents=True, exist_ok=True)
    r = bauen(kurz, ziel_ordner=ordner, entgasen_min=int(w['entgasen']), gelieren_h=float(w['gelieren']), nachhaerten_h=float(w['nach']), ruetteln=w['ruetteln'], nr=1)
    N.laden(r['datei'], r['name'], kurz)
    return dict(netz=N.kurz(r['name']))


# ---------------------------------------------------------------- das Werkzeug des Projekt-Agenten
BESCHREIBUNG = ('Epoxy casting step on the owner\'s X2D: a print file that prints nothing but degasses (warm bed ≤ 35 °C, short shaking '
                'bursts of the toolhead) and cures (closed warm chamber, optional post-cure 40 °C), with the remaining time on the printer '
                'screen. {"harz": {"teil": "<one short German word>", "entgasen_min": 20, "gelieren_h": 6, "nachhaerten_h": 0, '
                '"ruetteln": true, "name": "<short project name as in the print files, optional>"}}. Use it in the production order when the project casts epoxy (in silicone molds); put its hand steps '
                '(returned "anleitung") into the assembly guide. Max 20 mm per pour (Resin 20). The owner starts it himself.')


def tools(pid, ProjectTool, tracked, output, production=True):
    async def harz(args):
        req = json.loads(args['json'])
        h = req.get('harz') if isinstance(req, dict) else None
        if not isinstance(h, dict):
            raise ValueError('Send {"harz": {...}}.')
        if not production:
            import werkstatt_stufe
            werkstatt_stufe.refuse('The X2D epoxy program')

        def run():
            import projects as P
            import werkstatt_vibemill as V
            with P.database() as db:
                name, ordner = V.project_name(db, pid), ABLAGE.druck(pid, db, anlegen=True)
            kurz = str(h.get('name') or '')
            if not kurz:          # the same short name as the project's print files (…_Name), otherwise the project name
                namen = [m.group(1) for f in (ordner.glob('*.gcode.3mf') if ordner.is_dir() else []) for m in [re.match(r'\d\d-.+_([A-Za-z0-9]+)\.gcode\.3mf$', f.name)] if m]
                kurz = max(set(namen), key=namen.count) if namen else name
            r = bauen(kurz, ziel_ordner=ordner, entgasen_min=int(h.get('entgasen_min') or 20), gelieren_h=float(h.get('gelieren_h') or 6),
                      nachhaerten_h=float(h.get('nachhaerten_h') or 0), ruetteln=h.get('ruetteln', True) is not False,
                      teil=str(h.get('teil') or 'Harz'))
            return dict(r, nasPath='%s/%s' % (ABLAGE.anzeige(ordner), r['name']), summary='X2D-Harzprogramm: %s' % r['name'])
        return tracked('Epoxid-Programm für den X2D', 'script', 'bom', run)
    return [ProjectTool('harz', BESCHREIBUNG, {'json': str}, harz)] if geht() else []


if __name__ == '__main__':
    a = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    a.add_argument('--projekt', required=True)
    a.add_argument('--entgasen', type=int, default=20)
    a.add_argument('--gelieren', type=float, default=6)
    a.add_argument('--nachhaerten', type=float, default=0)
    a.add_argument('--ohne-ruetteln', action='store_true')
    a.add_argument('--teil', default='Harz')
    a.add_argument('--ziel')
    x = a.parse_args()
    r = bauen(x.projekt, x.ziel, x.entgasen, x.gelieren, x.nachhaerten, not x.ohne_ruetteln, teil=x.teil)
    print(json.dumps({k: v for k, v in r.items() if k != 'anleitung'}, ensure_ascii=False))
    print(r['anleitung'])
