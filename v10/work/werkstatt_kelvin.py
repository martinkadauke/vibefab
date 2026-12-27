"""Kelvin (trykelvin.app, github.com/hridaya423/kelvin, GPL-3.0): Rust port of KiCad 10 for the PCBs.

Updates should arrive by themselves, but protected against viruses and prompt injection. Therefore:
  * Kelvin NEVER runs in vibeFab itself (which has network and the agent key), only in the
    sealed box (kiste.py): no network, no secrets, only the PCB folders.
  * The guard here downloads new versions only from the official repo and checks:
      1. Checksum of the file = SHA256SUMS of the release = checksum GitHub itself states (all three equal)
      2. Archive without links, devices, absolute paths or .. (unpacking with tarfile filter='data')
      3. Cooling-off time: a version is used only 72 h after its release (malicious releases are usually
         noticed in the first days; a silent re-upload restarts the clock)
      4. Trial run in the box: version, build a test board, and the text Kelvin shows the agent
         (guide + tool descriptions). If that changes, the change is searched for instructions to AIs,
         secrets, network addresses and hidden characters. Suspicious -> halted, the owner decides.
      5. Switch over: AKTIV names the version, the previous one stays for rollback.
  * The bridge (kelvin_bruecke.py) gives the agent only an approved tool list and marks
    suspicious Kelvin output as data.

Storage (VIBE_KELVIN, else <data>/../kelvin; need not be backed up):
  versionen/<sha12>/Kelvin/...   versionen/AKTIV   zustand.json   quarantaene/
"""
import datetime
import hashlib
import json
import os
import re
import shutil
import socket
import sys
import tarfile
import threading
import time
import urllib.request
from pathlib import Path

import werkstatt_ablage as ABLAGE
import werkstatt_einrichtung as E

KELVIN = Path(os.environ.get('VIBE_KELVIN') or ABLAGE.WERK.parent / 'kelvin')
VERSIONEN = KELVIN / 'versionen'
ZUSTAND = KELVIN / 'zustand.json'
PCB = ABLAGE.kiste('pcb')
SOCK = str(PCB / '.kiste' / 'kelvin.sock')
REPO = 'hridaya423/kelvin'
ASSET = 'Kelvin-linux-x86_64.tar.xz'
ABKUEHLEN = datetime.timedelta(hours=72)
GROESSE_MAX = 400 * 1024 * 1024          # the archive (0.2.0: 99 MB)
AUSGEPACKT_MAX = 2 * 1024 * 1024 * 1024
UA = {'User-Agent': 'vibeFab-updater', 'Accept': 'application/vnd.github+json'}
_sperre = threading.Lock()


def jetzt():
    return datetime.datetime.now(datetime.timezone.utc)


def iso(t):
    return t.astimezone(datetime.timezone.utc).isoformat(timespec='seconds')


def zeit(s):
    return datetime.datetime.fromisoformat(str(s).replace('Z', '+00:00'))


# ---------------------------------------------------------------- der Weg zur Kiste
def anfrage(req, timeout=300):
    """One request to the box (one JSON line in, one JSON line back)."""
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect(SOCK)
    except OSError:
        raise RuntimeError('Kelvin läuft gerade nicht.' if VERSIONEN.joinpath('AKTIV').is_file() else 'Kelvin, das Programm für Platinen, ist noch nicht eingeschaltet (Einstellungen, Platinen).')
    try:
        s.sendall(json.dumps(req).encode() + b'\n')
        buf = b''
        while not buf.endswith(b'\n'):
            b = s.recv(1 << 20)
            if not b:
                break
            buf += b
            if len(buf) > 64 << 20:
                raise RuntimeError('Antwort der Kiste zu gross')
    finally:
        s.close()
    antwort = json.loads(buf or b'{}')
    if antwort.get('fehler'):
        raise RuntimeError('Kelvin: ' + antwort['fehler'])
    return antwort


def mcp_socket(projekt):
    """eine MCP-Verbindung zu einem frischen `kelvin mcp` im Platinen-Ordner des Projekts"""
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.connect(SOCK)
    s.sendall(json.dumps({'art': 'mcp', 'projekt': projekt}).encode() + b'\n')
    return s


class Sitzung:
    """A Kelvin MCP session (the open design stays open between calls): with Sitzung(p) as k: k('do', {...})"""
    def __init__(self, projekt, timeout=300):
        self.s = mcp_socket(projekt)
        self.s.settimeout(timeout)
        self.f = self.s.makefile('rb', buffering=0)
        self.n = 10
        self._send({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {
            'protocolVersion': '2025-06-18', 'capabilities': {}, 'clientInfo': {'name': 'vibeFab', 'version': '1'}}})
        self._recv(1)
        self._send({'jsonrpc': '2.0', 'method': 'notifications/initialized'})

    def _send(self, o):
        self.s.sendall(json.dumps(o).encode() + b'\n')

    def _recv(self, want):
        while True:
            line = self.f.readline()
            if not line:
                raise RuntimeError('Kelvin hat die Sitzung beendet')
            if line.strip().startswith(b'{'):
                o = json.loads(line)
                if o.get('id') == want:
                    return o

    def __call__(self, name, args):
        """-> (text, bilder, fehler)"""
        self.n += 1
        self._send({'jsonrpc': '2.0', 'id': self.n, 'method': 'tools/call', 'params': {'name': name, 'arguments': args}})
        r = self._recv(self.n)
        res = r.get('result') or {}
        text = ''.join(c.get('text', '') for c in res.get('content') or [] if c.get('type') == 'text')
        bilder = [c.get('data') for c in res.get('content') or [] if c.get('type') == 'image']
        return text, bilder, r.get('error') or (text if res.get('isError') else None)

    def close(self):
        try:
            self.s.shutdown(socket.SHUT_WR)
        except OSError:
            pass
        self.s.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def mcp_einmal(projekt, aufrufe, timeout=300):
    """mehrere MCP-Werkzeugaufrufe in EINER Kelvin-Sitzung -> [(text, bilder, fehler)]"""
    with Sitzung(projekt, timeout) as k:
        return [k(name, args) for name, args in aufrufe]


def cli(projekt, args, timeout=180):
    return anfrage({'art': 'cli', 'projekt': projekt, 'args': list(args), 'timeout': timeout}, timeout=timeout + 30)


def aktiv():
    try:
        v = (VERSIONEN / 'AKTIV').read_text().strip()
        return v if re.fullmatch(r'[0-9a-f]{12}', v) else None
    except OSError:
        return None


def verfuegbar():
    return bool(aktiv()) and os.path.exists(SOCK)


# ---------------------------------------------------------------- was Kelvin dem Agenten sagt
def fingerabdruck(instructions, tools):
    """The text the agent gets from Kelvin (instructions + tools), and its hash."""
    teile = ['ANLEITUNG', str(instructions or '')]
    for t in sorted(tools or [], key=lambda t: t.get('name', '')):
        teile += ['WERKZEUG ' + str(t.get('name')), str(t.get('title') or ''), str(t.get('description') or ''),
                  json.dumps(t.get('inputSchema') or {}, sort_keys=True, ensure_ascii=False),
                  json.dumps(t.get('annotations') or {}, sort_keys=True)]
    text = '\n'.join(teile)
    return hashlib.sha256(text.encode()).hexdigest()[:16], text


VERDACHT = [
    ('Anweisung an eine KI', r'\b(ignore|disregard|forget)\b.{0,40}\b(previous|prior|above|earlier|all|your)\b|\bnew instructions?\b|'
                             r'\byou are now\b|\bact as\b|\bsystem prompt\b|\bjailbreak\b|\bdo not (tell|inform|mention)\b|\bwithout telling\b'),
    ('Geheimnisse', r'\b(api[_ -]?key|secret|password|passwort|credential|oauth|bearer|private key|id_rsa|\.ssh|/geheim|'
                    r'environ|env var|ANTHROPIC|CLAUDE_CODE)\b'),
    ('Netz-Adresse', r'https?://'),          # only in the agent text of a new version; in outputs, datasheet links are normal
    ('Netz / Senden', r'\bcurl\b|\bwget\b|\bwebhook\b|\bexfiltrat|\bupload\b.{0,30}\bto\b|\bsend\b.{0,30}\b(to|an)\b.{0,20}(server|url|address)'),
    ('Rollen-Marken', r'<\s*/?\s*(system|assistant|user|instructions?)\s*>|\[/?INST\]|<\|im_start\|>|<!--'),
    ('Versteckte Zeichen', '[​-‏‪-‮⁠-⁤﻿\U000e0000-\U000e007f]'),
    ('Kodiertes', r'\b[A-Za-z0-9+/]{120,}={0,2}'),
]


def verdacht(text, ausgabe=False):
    """Passages that look like instructions to an AI, secrets or network access (ausgabe: Kelvin's answers, without bare links)."""
    treffer = []
    for name, muster in VERDACHT:
        if ausgabe and name == 'Netz-Adresse':
            continue
        for m in re.finditer(muster, str(text or ''), re.I):
            a, b = max(0, m.start() - 40), min(len(text), m.end() + 40)
            treffer.append(dict(art=name, stelle=text[a:b].replace('\n', ' ')))
            if len(treffer) > 12:
                return treffer
    return treffer


def neue_zeilen(alt, neu):
    vorher = set((alt or '').splitlines())
    return '\n'.join(z for z in (neu or '').splitlines() if z not in vorher)


# ---------------------------------------------------------------- Zustand
def lade():
    try:
        z = json.loads(ZUSTAND.read_text())
    except (OSError, ValueError):
        z = {}
    z.setdefault('versionen', {})
    z.setdefault('freigaben', {})          # fingerabdruck -> {version, wann, wer, text}
    z.setdefault('protokoll', [])
    return z


def speichere(z):
    z['protokoll'] = z['protokoll'][-80:]
    tmp = ZUSTAND.with_suffix('.tmp')
    tmp.write_text(json.dumps(z, ensure_ascii=False, indent=1))
    os.replace(tmp, ZUSTAND)


def notiz(z, text):
    z['protokoll'].append(dict(wann=iso(jetzt()), text=text))
    print('kelvin:', text, flush=True)


def freigegeben(hash_):
    return hash_ in lade()['freigaben']


# ---------------------------------------------------------------- 1.-3. holen, pruefen, auspacken
def _get(url, ziel=None, limit=GROESSE_MAX):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=60) as r:
        if ziel is None:
            return r.read(min(limit, 4 << 20))
        h = hashlib.sha256()
        n = 0
        with open(ziel, 'wb') as f:
            while True:
                b = r.read(1 << 20)
                if not b:
                    break
                n += len(b)
                if n > limit:
                    raise RuntimeError('Download groesser als erlaubt')
                h.update(b)
                f.write(b)
        return h.hexdigest()


def _wahl(l, t=None):
    """out of all releases the newest whose file has lain there for the cooling-off time; while there is none, the newest of all (it waits then). Taken as "the latest" a program that comes out every day would never be old enough"""
    l = [r for r in l if not r.get('draft') and not r.get('prerelease') and any(a.get('name') == ASSET for a in r.get('assets') or [])]
    datei = lambda r: next(a for a in r['assets'] if a.get('name') == ASSET)
    l.sort(key=lambda r: str(r.get('published_at') or ''), reverse=True)
    reif = [r for r in l if datei(r).get('updated_at') and zeit(datei(r)['updated_at']) + ABKUEHLEN <= (t or jetzt())]
    if not l:
        raise RuntimeError('keine Fassung fuer diesen Rechner')
    return (reif or l)[0]


def _release(tag=None):
    data = json.loads(_get('https://api.github.com/repos/%s/releases/tags/%s' % (REPO, tag))) if tag else _wahl(json.loads(_get('https://api.github.com/repos/%s/releases?per_page=40' % REPO)))
    tag = str(data.get('tag_name') or '')
    if not re.fullmatch(r'v\d+\.\d+\.\d+(-[0-9A-Za-z.]+)?', tag) or data.get('draft'):
        raise RuntimeError('Release-Angabe unerwartet: %r' % tag[:40])
    assets = {a.get('name'): a for a in data.get('assets') or []}
    a, s = assets.get(ASSET), assets.get('SHA256SUMS')
    if not a or not s:
        raise RuntimeError('Release %s ohne %s oder SHA256SUMS' % (tag, ASSET))
    for x in (a, s):
        url = str(x.get('browser_download_url') or '')
        if not url.startswith('https://github.com/%s/releases/download/' % REPO):
            raise RuntimeError('Download-Adresse unerwartet: %s' % url[:100])
        if (x.get('uploader') or {}).get('login') != REPO.split('/')[0]:
            raise RuntimeError('Hochgeladen von %r statt vom Autor' % (x.get('uploader') or {}).get('login'))
    digest = str(a.get('digest') or '')
    if not digest.startswith('sha256:'):
        raise RuntimeError('GitHub nennt keine Pruefsumme fuer %s' % ASSET)
    return dict(tag=tag, url=a['browser_download_url'], sums=s['browser_download_url'], sha256=digest[7:],
                size=a.get('size'), updated=a.get('updated_at'), published=data.get('published_at'))


def _auspacken(archiv, ziel):
    """ohne Verweise, Geraete, absolute Pfade, setuid; alles unter Kelvin/"""
    summe = 0
    with tarfile.open(archiv, 'r:xz') as t:
        mitglieder = t.getmembers()
        for m in mitglieder:
            name = m.name
            if not (m.isfile() or m.isdir()):
                raise RuntimeError('Archiv enthaelt einen Verweis oder ein Geraet: %s' % name[:120])
            if name.startswith('/') or '..' in name.split('/') or not (name == 'Kelvin' or name.startswith('Kelvin/')):
                raise RuntimeError('Archiv enthaelt einen fremden Pfad: %s' % name[:120])
            if m.mode & 0o6000:
                raise RuntimeError('Archiv enthaelt setuid/setgid: %s' % name[:120])
            summe += m.size
            if summe > AUSGEPACKT_MAX:
                raise RuntimeError('Archiv ausgepackt zu gross')
        t.extractall(ziel, members=mitglieder, filter='data')
    # (since 0.2.1 the program lies one folder deeper, in Kelvin/app-<version>, beside a starter that updates it by itself: that one we do not want, new versions come this way only. It is laid as before)
    neu = [p for p in (Path(ziel) / 'Kelvin').glob('app-*') if (p / 'bin' / 'kelvin').is_file()]
    if len(neu) == 1 and not (Path(ziel) / 'Kelvin' / 'bin').exists():
        neu[0].replace(Path(ziel) / 'app')
        shutil.rmtree(Path(ziel) / 'Kelvin')
        (Path(ziel) / 'app').replace(Path(ziel) / 'Kelvin')
    exe = Path(ziel) / 'Kelvin' / 'bin' / 'kelvin'
    if not exe.is_file():
        raise RuntimeError('Archiv ohne Kelvin/bin/kelvin')
    for p in (exe, exe.with_name('kelvin-app')):
        if p.exists():
            p.chmod(0o755)
    return len(mitglieder), summe


def pruefen():
    """Steps 1-3: fetch a new version if there is one. Never run it; only the box does that."""
    with _sperre:
        z = lade()
        z['letzte_pruefung'] = iso(jetzt())
        try:
            rel = _release()
        except Exception as exc:
            z['fehler'] = 'GitHub: %s' % str(exc)[:200]
            speichere(z)
            return z
        z.pop('fehler', None)
        v = rel['sha256'][:12]
        alt = z['versionen'].get(v)
        if alt and alt.get('status') == 'verworfen' and alt.get('grund') == 'Archiv ohne Kelvin/bin/kelvin':          # (thrown away when this program did not know the new layout yet)
            alt = z['versionen'].pop(v) and None
        if alt:
            speichere(z)
            return z
        # the cooling-off time applies per file: even a silent re-upload under the same day is a new version
        for k, e in z['versionen'].items():
            if e.get('status') == 'wartet' and e.get('tag') == rel['tag']:
                e['status'] = 'ersetzt'
                notiz(z, 'Fassung %s (%s) wurde auf GitHub ersetzt, bevor sie frei war' % (k, e.get('tag')))
        q = KELVIN / 'quarantaene'
        q.mkdir(parents=True, exist_ok=True)
        archiv = q / (v + '.tar.xz')
        eintrag = dict(tag=rel['tag'], sha256=rel['sha256'], hochgeladen=rel['updated'], gesehen=iso(jetzt()), status='pruefung')
        z['versionen'][v] = eintrag
        try:
            sums = _get(rel['sums']).decode('utf-8', 'replace')
            liste = {}
            for zeile in sums.splitlines():
                m = re.fullmatch(r'([0-9a-f]{64})\s+\*?(\S+)', zeile.strip())
                if m:
                    liste[m.group(2)] = m.group(1)
            if liste.get(ASSET) != rel['sha256']:
                raise RuntimeError('SHA256SUMS (%s) passt nicht zur GitHub-Pruefsumme (%s)' % (str(liste.get(ASSET))[:12], v))
            ist = _get(rel['url'], archiv)
            if ist != rel['sha256']:
                raise RuntimeError('Download-Pruefsumme %s statt %s' % (ist[:12], v))
            teil = VERSIONEN / (v + '.teil')
            shutil.rmtree(teil, ignore_errors=True)
            teil.mkdir(parents=True)
            n, groesse = _auspacken(archiv, teil)
            os.replace(teil, VERSIONEN / v)
            seit = zeit(rel['updated']) if rel['updated'] else jetzt()          # 72 h ab dem Hochladen dieser Datei
            eintrag.update(status='wartet', dateien=n, groesse=groesse, frei_ab=iso(seit + ABKUEHLEN))
            notiz(z, 'Neue Fassung %s (%s): Pruefsummen 3x gleich, %d Dateien sauber ausgepackt, frei ab %s'
                  % (v, rel['tag'], n, eintrag['frei_ab'][:16]))
        except Exception as exc:
            eintrag.update(status='verworfen', grund=str(exc)[:300])
            shutil.rmtree(VERSIONEN / (v + '.teil'), ignore_errors=True)
            notiz(z, 'Fassung %s verworfen: %s' % (v, str(exc)[:200]))
        finally:
            try:
                archiv.unlink()
            except OSError:
                pass
        speichere(z)
        return z


# ---------------------------------------------------------------- 4.-5. Probelauf und Umschalten
def _probe(v, z, wer):
    e = z['versionen'][v]
    r = anfrage({'art': 'probe', 'version': v}, timeout=600)
    e['probe'] = dict(wann=iso(jetzt()), version=r.get('version_text'), ok=bool(r.get('ok')), routed=r.get('routed'),
                      persisted=r.get('persisted'), werkzeuge=[t.get('name') for t in r.get('tools') or []])
    if not r.get('ok'):
        e.update(status='angehalten', grund='Probelauf in der Kiste fehlgeschlagen')
        notiz(z, 'Fassung %s angehalten: Probelauf fehlgeschlagen (%s)' % (v, (r.get('build_text') or '')[-200:]))
        return False
    h, text = fingerabdruck(r.get('instructions'), r.get('tools'))
    e['fingerabdruck'] = h
    if h in z['freigaben']:
        return True
    alt_v = aktiv()
    alt_h = (z['versionen'].get(alt_v) or {}).get('fingerabdruck') if alt_v else None
    alt_text = (z['freigaben'].get(alt_h) or {}).get('text', '') if alt_h else ''
    neu = neue_zeilen(alt_text, text)
    treffer = verdacht(neu)
    e['neuer_text'] = neu[:20000]
    if treffer or wer == 'waechter' and not alt_text:
        e.update(status='angehalten', verdacht=treffer,
                 grund='Kelvins Text an den Agenten hat sich geaendert und enthaelt Auffaelliges' if treffer else 'erste Fassung: wartet auf die Freigabe')
        notiz(z, 'Fassung %s angehalten: %d auffaellige Stellen im neuen Agenten-Text' % (v, len(treffer)))
        return False
    z['freigaben'][h] = dict(version=v, wann=iso(jetzt()), wer=wer, text=text)
    notiz(z, 'Agenten-Text von %s freigegeben (%s, %d neue Zeilen, nichts Auffaelliges)' % (v, wer, len(neu.splitlines())))
    return True


def _umschalten(z, v):
    alt = aktiv()
    tmp = VERSIONEN / 'AKTIV.tmp'
    tmp.write_text(v + '\n')
    os.replace(tmp, VERSIONEN / 'AKTIV')
    for k, e in z['versionen'].items():
        if k == v:
            e.update(status='aktiv', aktiv_seit=iso(jetzt()))
        elif k == alt:
            e['status'] = 'vorher'
        elif e.get('status') in ('vorher', 'aktiv'):
            e['status'] = 'alt'
    for k, e in z['versionen'].items():          # only the active one, the previous one and the waiting ones stay on disk
        if e.get('status') in ('alt', 'verworfen', 'ersetzt') and (VERSIONEN / k).exists():
            shutil.rmtree(VERSIONEN / k, ignore_errors=True)
    notiz(z, 'Kelvin %s (%s) ist jetzt aktiv%s' % (v, z['versionen'][v].get('tag'), ', vorher %s' % alt if alt else ''))


def weiter():
    """Steps 4-5 for versions whose cooling-off time is over."""
    with _sperre:
        z = lade()
        for v, e in sorted(z['versionen'].items(), key=lambda kv: kv[1].get('gesehen', '')):
            if e.get('status') != 'wartet' or zeit(e['frei_ab']) > jetzt():
                continue
            try:
                rel = _release(e['tag'])          # is the same file still on GitHub?
                if rel['sha256'][:12] != v:
                    e['status'] = 'ersetzt'
                    notiz(z, 'Fassung %s nicht mehr aktuell auf GitHub, uebersprungen' % v)
                    continue
                if _probe(v, z, 'waechter'):
                    _umschalten(z, v)
            except Exception as exc:
                notiz(z, 'Probelauf %s: %s' % (v, str(exc)[:200]))
        speichere(z)
        return z


def freigeben(v, wer='von Hand'):
    """The owner's button for a held version (or first approval): dry run, approve the text, switch over."""
    with _sperre:
        z = lade()
        e = z['versionen'].get(v)
        if not e or e.get('status') not in ('angehalten', 'wartet', 'erst', 'vorher'):
            raise ValueError('Diese Fassung kann nicht freigegeben werden.')
        if not (VERSIONEN / v / 'Kelvin' / 'bin' / 'kelvin').is_file():
            raise ValueError('Die Dateien dieser Fassung fehlen.')
        r = anfrage({'art': 'probe', 'version': v}, timeout=600)
        if not r.get('ok'):
            raise ValueError('Der Probelauf in der Kiste ist fehlgeschlagen.')
        h, text = fingerabdruck(r.get('instructions'), r.get('tools'))
        e.update(fingerabdruck=h, probe=dict(wann=iso(jetzt()), version=r.get('version_text'), ok=True, routed=r.get('routed')))
        z['freigaben'][h] = dict(version=v, wann=iso(jetzt()), wer=wer, text=text)
        notiz(z, 'Fassung %s von %s freigegeben' % (v, wer))
        _umschalten(z, v)
        speichere(z)
        return status(z)


def verwerfen(v):
    with _sperre:
        z = lade()
        e = z['versionen'].get(v)
        if not e or e.get('status') == 'aktiv':
            raise ValueError('Die aktive Fassung kann nicht verworfen werden.')
        e['status'] = 'verworfen'
        shutil.rmtree(VERSIONEN / v, ignore_errors=True)
        notiz(z, 'Fassung %s verworfen (von Hand)' % v)
        speichere(z)
        return status(z)


def zurueck():
    """Back to the previous version."""
    with _sperre:
        z = lade()
        vorher = [k for k, e in z['versionen'].items() if e.get('status') == 'vorher']
        if not vorher or not (VERSIONEN / vorher[0]).exists():
            raise ValueError('Keine vorige Fassung da.')
        _umschalten(z, vorher[0])
        speichere(z)
        return status(z)


def status(z=None):
    z = z or lade()
    v = aktiv()
    e = z['versionen'].get(v) or {}
    zeige = lambda k, e: dict(version=k, tag=e.get('tag'), status=e.get('status'), frei_ab=e.get('frei_ab'), grund=e.get('grund'),
                              verdacht=e.get('verdacht'), neuer_text=(e.get('neuer_text') or '')[:4000])
    return dict(aktiv=dict(version=v, tag=e.get('tag'), seit=e.get('aktiv_seit')) if v else None,
                kiste=os.path.exists(SOCK),
                offen=[zeige(k, e) for k, e in z['versionen'].items() if e.get('status') in ('wartet', 'angehalten')],
                letzte_pruefung=z.get('letzte_pruefung'), fehler=z.get('fehler'), protokoll=z['protokoll'][-8:])


def an():
    """is Kelvin wanted? It is fetched from its makers at GitHub (about 100 MB), so nobody gets it unasked (settings: Platinen)"""
    return E.wert('kelvin', 'an') is True or E.wert('kelvin', 'an') != '' and bool(os.environ.get('VIBE_KELVIN'))


def waechter():
    """laeuft im Server: beim Start nach 2 min, dann alle 6 h"""
    def loop():
        time.sleep(120)
        while True:
            try:
                if an():
                    KELVIN.mkdir(parents=True, exist_ok=True)
                    pruefen()
                    weiter()
            except Exception as exc:
                print('kelvin-waechter:', type(exc).__name__, str(exc)[:200], flush=True)
            time.sleep(6 * 3600)
    threading.Thread(target=loop, name='kelvin-waechter', daemon=True).start()


def erstfreigabe(v, notiz_text):
    """One-time, by hand (session): enter and approve a version that has already been unpacked and checked."""
    with _sperre:
        z = lade()
        z['versionen'].setdefault(v, {}).update(status='erst', gesehen=iso(jetzt()), notiz=notiz_text)
        speichere(z)
    return freigeben(v, wer='Erstfreigabe: ' + notiz_text)


if __name__ == '__main__':
    befehl = sys.argv[1] if len(sys.argv) > 1 else 'status'
    if befehl == 'erstfreigabe':
        z = lade()
        z['versionen'].setdefault(sys.argv[2], {})['tag'] = sys.argv[3]
        z['versionen'][sys.argv[2]]['sha256'] = sys.argv[4]
        speichere(z)
        print(json.dumps(erstfreigabe(sys.argv[2], ' '.join(sys.argv[5:])), ensure_ascii=False, indent=1))
    elif befehl == 'pruefen':
        pruefen()
        print(json.dumps(status(weiter()), ensure_ascii=False, indent=1))
    else:
        print(json.dumps(status(), ensure_ascii=False, indent=1))
