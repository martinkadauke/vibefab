"""vibeFab: where the films are cut. Every step of a film is a command for ffmpeg; all of them travel as one job, with only the pictures that are really to be seen, to whichever computer the compute service chooses: the Mac Studio first, else this server. Measured by the service's session: 154 s here, 7 s there. Does the service not answer,
the very same commands are run right here, as before.

  s = Schnitt(name, title, urgent)
  s.ff([arguments of ffmpeg])                one step; paths as they are here. What an earlier step wrote, a later one may read
  s.laufen(j, where the last one belongs)    -> the film is there. j gets anteil and rechner while it runs; j['weg'] stops it"""
import json
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

import werkstatt_ablage as ABLAGE

UMGEBUNG, HOECHSTENS = 'ffmpeg-9.0', 1_200_000_000          # (bytes that travel at most; the client packs them in memory)
NAMEN = {'server': 'Server', 'pc': 'Laptop', 'mac': 'Mac'}
_nicht = {'t': 0}
# (runs over there; the Mac has Python 3.9)
DORT = '''import json, os, subprocess, sys, time
b = json.load(open('befehle.json', encoding='utf-8'))
os.makedirs('p', exist_ok=True)
ganz, fertig, zuletzt = sum(x['s'] for x in b) or 1, 0.0, 0.0
for n, x in enumerate(b):
    with open('fehler.txt', 'wb') as f:
        p = subprocess.Popen(['ffmpeg', '-y', '-hide_banner', '-loglevel', 'error', '-nostdin', '-nostats', '-progress', 'pipe:1'] + x['a'], stdout=subprocess.PIPE, stderr=f)
        for z in p.stdout:
            if z.startswith(b'out_time_us=') and time.time() - zuletzt > 1:
                try:
                    da = int(z[12:]) / 1e6
                except ValueError:
                    continue
                zuletzt = time.time()
                print(json.dumps({'schritt': 'Schneidet', 'anteil': round(min(.99, (fertig + max(0, min(x['s'], da))) / ganz), 3)}), flush=True)
        r = p.wait()
    if r:
        sys.stderr.write('Schritt %d: ffmpeg %d: %s' % (n, r, open('fehler.txt', 'rb').read()[-600:].decode('utf-8', 'replace')))
        sys.exit(3)
    fertig += x['s']
'''


def _sek(args):
    """how long what this step makes is, as it says itself"""
    for i in range(len(args) - 2, -1, -1):
        if args[i] == '-t':
            return float(args[i + 1])
    return 0.0


class Schnitt:
    def __init__(self, name, titel, eilig=True):
        self.name, self.titel, self.eilig = name, titel, eilig
        self.o = ABLAGE.arbeit('schnitt')
        self.hier, self.dort, self.da, self.gross = [], [], {}, 0

    def _ein(self, pfad):
        """a file from here gets a name over there; it is linked, not copied: the client reads it when it packs"""
        pfad = str(pfad)
        if pfad not in self.da:
            f = Path(pfad)
            z = f.name if f.parent == self.o else 'ein/%05d%s' % (len(self.da), f.suffix.lower())
            if f.parent != self.o:
                (self.o / 'ein').mkdir(exist_ok=True)
                os.symlink(f, self.o / z)
            self.gross += f.stat().st_size
            self.da[pfad] = z
        return self.da[pfad]

    def _liste(self, pfad):
        """a list of pictures or pieces, one after the other: the same with the names over there"""
        z = 'l%03d.txt' % len(self.da)
        t = Path(pfad).read_text(encoding='utf-8')
        self.da[str(pfad)] = z
        (self.o / z).write_text(re.sub(r"^file '(.*)'$", lambda m: "file '%s'" % self._ein(m[1].replace("'\\''", "'")), t, flags=re.M), encoding='utf-8', newline='\n')
        return z

    def ff(self, args, sek=0):
        args = [str(a) for a in args]
        self.hier.append(args)
        neu = []
        for n, a in enumerate(args):
            if n == len(args) - 1:
                z = 'p/%03d%s' % (len(self.dort), Path(a).suffix)
                self.da[a] = z
                neu.append(z)
            elif os.path.isabs(a):
                neu.append(self.da.get(a) or (self._liste(a) if a.endswith('.txt') else self._ein(a)))
            else:          # (ffmpeg 9 would keep the full range of a photo; this makes it as bright as the 5.1 here does)
                neu.append(re.sub(r'(?<!out_range=tv,)format=yuv420p', 'scale=out_range=tv,format=yuv420p', a) if '=' in a else a)
        self.dort.append(dict(a=neu, s=sek or _sek(args)))

    def laufen(self, j, ziel):
        try:
            if self.gross <= HOECHSTENS and time.time() - _nicht['t'] > 600 and self._auswaerts(j, Path(ziel)):
                return
            if j.get('weg'):
                raise ValueError('Abgebrochen.')
            j['rechner'] = 'Server'
            ganz, fertig = sum(x['s'] for x in self.dort) or 1, 0
            for a, x in zip(self.hier, self.dort):
                if j.get('weg'):
                    raise ValueError('Abgebrochen.')
                _hier(a, j, fertig, x['s'], ganz)
                fertig += x['s']
        finally:
            shutil.rmtree(self.o, ignore_errors=True)

    def _auswaerts(self, j, ziel):
        import werkstatt_cam as C
        letzt = self.dort[-1]['a'][-1]
        (self.o / 'befehle.json').write_text(json.dumps(self.dort, ensure_ascii=False), encoding='utf-8')
        (self.o / 'film.py').write_text(DORT, encoding='utf-8', newline='\n')
        etikett = [x for k, v in (('projekt', self.name[:60] or 'Film'), ('titel', self.titel[:70] or 'Film'), ('job', 'Film'), ('zweck', 'Film'), ('quelle', 'vibefab')) for x in ('--etikett', '%s=%s' % (k, v))]
        c, a = C._rk(['lauf', '--nicht-warten', '--json', '--umgebung', UMGEBUNG, '--wandern', '--ram', '2', '--kerne', '4', '--rang', '1' if self.eilig else '4', '--zeit', '60', '--dateien', '.', '--ergebnis', letzt, *etikett, '--', 'python3', 'film.py'], cwd=self.o, zeit=900)
        jid, t0 = a.get('id'), time.time()
        if c or not jid:
            _nicht['t'] = time.time()
            print('schnitt: der Rechenknecht nimmt ihn nicht (%s): %s' % (c, str(a)[:200]), flush=True)
            return False
        wie, stumm, vor, seit = dict(anteil=0.0), 0, -1, time.time()
        while a.get('zustand') not in C.ENDE:
            if j.get('weg'):
                C._rk(['abbrechen', jid], zeit=60)
                raise ValueError('Abgebrochen.')
            time.sleep(1.5)
            q = C._rk(['zustand', jid, '--json'], zeit=60)[1]
            stumm = 0 if q else stumm + 1
            if stumm > 40 or time.time() - t0 > 3600:
                C._rk(['abbrechen', jid], zeit=60)
                return False
            a = q or a
            C._wie_weit(wie, a)
            if wie['anteil'] != vor or a.get('zustand') == 'wartet':
                vor, seit = wie['anteil'], time.time()
            elif time.time() - seit > 150:          # (it stands still: then here. A film the user waits for must come)
                print('schnitt: bei %.0f %% stehen geblieben' % (100 * vor), flush=True)
                C._rk(['abbrechen', jid], zeit=60)
                return False
            j.update(anteil=round(min(.99, wie['anteil']), 3), rechner=NAMEN.get(a.get('rechner'), '') if a.get('zustand') != 'wartet' else '')
        if a['zustand'] != 'fertig':
            print('schnitt: %s: %s' % (a['zustand'], ' '.join(str(a.get('stderr') or '').split())[-500:]), flush=True)
            return False
        C._rk(['holen', jid, '--nach', str(self.o), '--json'], zeit=600)
        f = self.o / letzt
        if not f.is_file() or f.stat().st_size < 1000:
            return False
        ziel.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(f, ziel)
        print('schnitt: %s auf %s, %d Dateien, %.0f MB, %.0f s' % (self.titel, NAMEN.get(a.get('rechner'), a.get('rechner')), len(self.da), self.gross / 1e6, time.time() - t0), flush=True)
        return True


def _hier(args, j, fertig, sek, ganz):
    import werkstatt_film as FI
    import tempfile
    with tempfile.TemporaryFile() as fehler:
        p = subprocess.Popen(FI._leise(['ffmpeg', '-y', '-hide_banner', '-loglevel', 'error', '-nostdin', '-nostats', '-progress', 'pipe:1', *args]), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=fehler)
        for z in p.stdout:
            if z.startswith(b'out_time_us=') and z[12:].strip().isdigit():
                j['anteil'] = round(min(.99, (fertig + min(sek, int(z[12:]) / 1e6)) / ganz), 3)
            if j.get('weg'):
                p.kill()
        r = p.wait()
        if r:
            fehler.seek(0)
            raise RuntimeError('ffmpeg %d: %s' % (r, fehler.read()[-400:].decode('utf-8', 'replace')))


# ---- a builder may write its steps down instead of running them (werkstatt_projektfilm._ff)
_tl = threading.local()


def offen():
    return getattr(_tl, 's', None)


class sammeln:
    def __init__(self, s):
        self.s = s

    def __enter__(self):
        _tl.s = self.s
        return self.s

    def __exit__(self, *a):
        _tl.s = None
