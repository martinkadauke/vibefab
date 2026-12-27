# -*- coding: utf-8 -*-
"""Mill-ready folder for the milling archive (FRAESARCHIV.md). [A14] [A15]

From the .nc files of a job and its setup instructions (Markdown) a folder is created:
    <name> - Anleitung.pdf   Complete instructions: material, bits (label + can color), files, Makera Studio, steps, prompt
    Claude-Prompt.txt        the prompt with which Claude guides the user step by step in the Claude app
    makera/*.nc              the files for Makera Studio (copied byte for byte, SHA-256 in auftrag.json)
    auftrag.json             machine-readable; Home Assistant and n8n read names, files and run times from it
The folder is placed in the server's CNC/_bereit/<name> share. Home Assistant then detects the milling run, n8n asks via Telegram, and successful runs end up in the archive with folder and video.

The PDF is printed from an HTML page by Microsoft Edge without a window. vibemill invents nothing here: bits come from the catalog (the T-number → catalog ID mapping is given, never guessed), run times from the G-code, Studio steps and safety from the rule set, the steps from the job's instructions.
"""
import datetime
import hashlib
import html
import json
import math
import os
import re
import shutil
import stat
import subprocess
import tempfile
import time
from pathlib import Path

import markdown

from . import extern as ext_mod, fraeser, pfade, regeln

EILGANG = 3000.0                      # mm/min, like the checker
WECHSEL_MIN = 1.0                     # Roughly added per (manual) tool change
NAME_OK = re.compile(r"^[A-Za-z0-9ÄÖÜäöüß_-]{2,60}$")
FARBEN = {"gelb": "#f2c200", "grün": "#3fae49", "orange": "#f07b22", "rot": "#d33", "blau": "#2a6fd6"}
# Manual steps in Makera Studio, each with the rules it comes from (regeln.toml)
STUDIO_SCHRITTE = [
    ("Datei an die Maschine schicken (Send to Machine). Dann File Storage → gcodes → Datei anklicken → Select. "
     "Nicht per Doppelklick vom PC starten, sonst tut die Maschine beim Run nichts.", ["S05"]),
    ("Machining Wizard: Set Stock mit den Maßen aus der Anleitung.", ["S05"]),
    ("Set Origin: Anchor1, Versatz X 0 / Y 0 (Studio schlägt 3 / 3 vor), Apply Settings, dann Auto-Scan. "
     "Kontrolle: das grüne Rechteck (Toolpath Area) liegt auf dem Brett und berührt den L-Winkel nicht.", ["S04", "A07"]),
    ("Auto Probe (Taster) AN, „Relative to Path Origin“ 5 / 5. Nie „Recommended“ drücken. Der rote Punkt muss knapp "
     "innen in der linken unteren Ecke des grünen Rechtecks liegen.", ["S10", "S07", "S02"]),
    ("Assist Options: Auto Workpiece Leveling AUS.", ["S08"]),
    ("Run. Die erste Minute mit der Hand am Stopp zusehen. Läuft nach einem abgebrochenen Start Scan und Antasten "
     "doppelt, ist das harmlos.", ["A07", "S09"]),
]


# ------------------------------------------------------------------------------------------- G-Code lesen
def _woerter(zeile):
    zeile = re.sub(r"\(.*?\)", "", zeile).split(";")[0].upper()
    return {m.group(1): float(m.group(2)) for m in re.finditer(r"([A-Z])\s*([-+]?\d*\.?\d+)", zeile)} | \
        {"_G": [float(g) for g in re.findall(r"G\s*(\d+\.?\d*)", zeile)]}


def lies_nc(pfad):
    """Tools, tool labels, header comment, estimated run time and SHA-256 of an .nc."""
    pfad = Path(pfad)
    roh = pfad.read_bytes()
    text = roh.decode("utf-8", errors="replace")
    kopf, werkzeuge, labels = [], [], {}
    pos = [0.0, 0.0, 0.0]
    modus, f, absolut, zeit = 0, 0.0, True, 0.0
    im_kopf = True
    for zeile in text.splitlines():
        s = zeile.strip()
        if im_kopf and s.startswith("(") and s.endswith(")"):
            kopf.append(s[1:-1].strip())
            continue
        if s:
            im_kopf = False
        m = re.match(r"^\(=+\s*T(\d+)\s+(.*?)\s*=+\)$", s)
        if m:
            labels.setdefault(int(m.group(1)), m.group(2))
            continue
        if not s or s.startswith("("):
            continue
        w = _woerter(s)
        m6 = re.search(r"\bT\s*(\d+)\s*M0?6\b", s.upper())
        if m6:
            werkzeuge.append(int(m6.group(1)))
        for g in w["_G"]:
            if g in (0, 1, 2, 3):
                modus = int(g)
            elif g == 90:
                absolut = True
            elif g == 91:
                absolut = False
            elif g == 4 and "P" in w:
                zeit += w["P"] / 60.0          # [M15] P in Sekunden
        if "F" in w:
            f = w["F"]
        if not any(k in w for k in "XYZ"):
            continue
        neu = list(pos)
        for i, k in enumerate("XYZ"):
            if k in w:
                neu[i] = w[k] if absolut else pos[i] + w[k]
        if modus == 0:
            zeit += math.dist(pos, neu) / EILGANG
        elif modus == 1:
            zeit += math.dist(pos, neu) / max(f, 1.0)
        else:
            cx, cy = pos[0] + w.get("I", 0.0), pos[1] + w.get("J", 0.0)
            r = math.hypot(pos[0] - cx, pos[1] - cy)
            a0 = math.atan2(pos[1] - cy, pos[0] - cx)
            a1 = math.atan2(neu[1] - cy, neu[0] - cx)
            d = (a1 - a0) % (2 * math.pi) if modus == 3 else (a0 - a1) % (2 * math.pi)
            if d < 1e-9:
                d = 2 * math.pi
            zeit += math.hypot(r * d, neu[2] - pos[2]) / max(f, 1.0)
        pos = neu
    return {"datei": pfad.name, "bytes": len(roh), "sha256": hashlib.sha256(roh).hexdigest(),
            "werkzeuge": werkzeuge, "beschriftung": {str(k): v for k, v in sorted(labels.items())},
            "kopf": kopf, "laufzeit_min": round(zeit + WECHSEL_MIN * len(werkzeuge), 1),
            "werkzeugwechsel": len(werkzeuge)}


def _dauer(minuten):
    m = int(round(minuten))
    return "%d min" % m if m < 60 else "%d h %02d min" % (m // 60, m % 60)


# ------------------------------------------------------------------------------------------- Bits
def bits_zuordnen(dateien, zuordnung):
    """T-number → catalog entry. Without a mapping the label from the .nc is kept (never guessed)."""
    kat = fraeser.katalog()
    best = {}
    for b in fraeser.bestand():
        best.setdefault(b["fraeser"], b)
    alle_t = sorted({t for d in dateien for t in d["werkzeuge"]})
    out = []
    for t in alle_t:
        label = next((d["beschriftung"].get(str(t)) for d in dateien if str(t) in d["beschriftung"]), "")
        fid = zuordnung.get(t) or zuordnung.get(str(t))
        e = {"t": t, "beschriftung": label, "fraeser": fid, "in": [d["datei"] for d in dateien if t in d["werkzeuge"]]}
        if fid:
            if fid not in kat:
                raise KeyError("T%d: Fräser %s steht nicht im Katalog daten/fraeser.toml" % (t, fid))
            k = kat[fid]
            b = best.get(fid)
            e.update(name=k["name"], d=k["d"], l=k["l"], etikett=k.get("etikett", ""), dose=k.get("dose", ""),
                     erkennung=k.get("erkennung", ""),
                     bestand=(b["status"] if b else "nicht eingetragen"),
                     anzahl=(b["anzahl"] if b else 0), bestaetigt=bool(b and b["bestaetigt"]))
        out.append(e)
    return out


# ------------------------------------------------------------------------------------------- Prompt
def _extern_kurz(e):
    teile = [("am Tisch" if e.get("ort") == "Tisch" else "an der Fräse") + (", Brett abnehmen" if e.get("abnehmen") else "")]
    if e.get("aushaerten_h"):
        teile.append("danach %g h aushärten" % e["aushaerten_h"])
    return "externer Job „%s“ (%s, kein Fräsen)" % (e.get("titel", ""), ", ".join(teile))


def _ablauf(dateien, extern):
    """.nc und externe Jobs zusammen in Dateinamen-Reihenfolge: [(art, eintrag)]."""
    alle = [("nc", d) for d in dateien] + [("extern", e) for e in extern or []]
    return sorted(alle, key=lambda x: ext_mod.reihe(x[1]["datei"]))


def prompt_text(titel, dateien, bits, extern=None):
    """[A15] The prompt for the Claude app: Claude guides ONLY from the attached PDF, step by step."""
    liste = "\n".join("- %s (etwa %s)" % (d["datei"], _dauer(d["laufzeit_min"])) if art == "nc"
                      else "- %s: %s" % (d["datei"], _extern_kurz(d)) for art, d in _ablauf(dateien, extern))
    if extern:
        liste += ("\n\nBei einem externen Job nennst du Material, Mengen und Mischung genau wie in der PDF (Abschnitt "
                  "„Am Tisch“), führst mich durch seine Schritte und sagst mir, ab wann ich weiterfräsen darf.")
    wz = "\n".join("- T%d: %s%s" % (b["t"], b.get("name") or b["beschriftung"] or "?",
                                     (" – %s Dose, Etikett „%s“" % (b["dose"], b["etikett"])) if b.get("dose") else "")
                   for b in bits)
    return f"""Du bist mein Fräs-Begleiter für meine Makera Carvera Air. Im Anhang ist die Anleitung „{titel}“ als PDF.
Ich stehe an der Maschine und habe wenig Fräs-Erfahrung. Führe mich ruhig und genau durch diesen Auftrag.

Die Dateien:
{liste}

Die Fräser:
{wz}

So führst du mich:
1. Lies zuerst die ganze PDF. Sag mir dann in drei Sätzen, was heute passiert, wie lange es dauert und was ich bereitlegen muss.
2. Gib mir immer nur EINEN Schritt und warte auf mein „ok“, bevor du den nächsten nennst. Halte die Reihenfolge der PDF ein.
3. Verlangt die Anleitung einen Messwert (Dicke, Breite, Überstand des Fräsers), frag mich nach der Zahl und vergleiche sie mit dem Fenster in der PDF. Erinnere mich daran, dass der Messschieber auf mm steht. Liegt der Wert außerhalb: STOPP. Sag mir, dass die Dateien mit dem neuen Maß neu gerechnet werden müssen (das macht Claude Code am PC mit vibemill), und führe mich nicht weiter.
4. Beim Werkzeugwechsel nennst du den Fräser mit Dosenfarbe und Etikett-Aufdruck, damit ich ihn nicht verwechsle, und erinnerst mich an den Kragen.
5. In Makera Studio folgst du dem Abschnitt „Makera Studio“ der PDF: Datei über File Storage → gcodes → Select starten, nicht per Doppelklick. Bei „Auto Probe“ nie „Recommended“ drücken.
6. Ändere nie Werte, Dateien oder die Reihenfolge, und erfinde keine Schritte. Steht etwas nicht in der PDF, sag das ehrlich und rate nicht.
7. Sicherheit geht vor: Haube zu, Hände weg vom laufenden Fräser. Bei Rattern, Brandgeruch oder einem losen Teil sagst du mir sofort: Pause oder Not-Aus, erst dann reden wir.
8. Während ein Lauf dauert, sag mir, was ich sehen sollte und wann ich wieder gebraucht werde (Werkzeugwechsel, Ende).
9. Ist der letzte Lauf fertig, erinnere mich an die Telegram-Nachricht der Fräse: gut oder schlecht, Sterne und ein Satz, was auffiel.

Fang mit Punkt 1 an.
"""


# ------------------------------------------------------------------------------------------- HTML / PDF
CSS = """
@page { size: A4; margin: 16mm 15mm 18mm 15mm; }
body { font-family: 'Segoe UI', Arial, sans-serif; font-size: 10.5pt; color: #1d1d1f; line-height: 1.45; }
h1 { font-size: 22pt; margin: 0 0 2mm 0; } h2 { font-size: 14pt; border-bottom: 1.5px solid #333; padding-bottom: 1mm;
 margin-top: 7mm; break-after: avoid; } h3 { font-size: 11.5pt; margin-top: 5mm; break-after: avoid; }
.unter { color: #555; margin-bottom: 5mm; }
table { border-collapse: collapse; width: 100%; margin: 2mm 0 3mm 0; break-inside: avoid; }
th, td { border: 1px solid #bbb; padding: 1.4mm 2mm; text-align: left; vertical-align: top; font-size: 9.5pt; }
th { background: #f0f0f2; }
.dose { display: inline-block; width: 9pt; height: 9pt; border-radius: 2pt; border: 1px solid #555; vertical-align: -1pt;
 margin-right: 3pt; }
.kasten { border: 1px solid #999; border-radius: 3mm; padding: 3mm 4mm; background: #fafafa; break-inside: avoid; }
.warn { border-left: 4px solid #d33; padding: 1mm 3mm; background: #fff4f4; break-inside: avoid; }
pre.prompt { white-space: pre-wrap; font-family: Consolas, monospace; font-size: 8.8pt; background: #f6f6f8; border: 1px solid #ccc;
 padding: 3mm; border-radius: 2mm; }
code { font-family: Consolas, monospace; font-size: 9pt; background: #f2f2f2; padding: 0 2px; }
img { max-width: 100%; max-height: 120mm; break-inside: avoid; }
.seite { break-before: page; }
.klein { font-size: 8.5pt; color: #555; }
.anleitung h1 { font-size: 15pt; } .anleitung h2 { font-size: 12.5pt; border-bottom: 1px solid #999; }
.anleitung h3 { font-size: 11pt; }
tr.ext-zeile td { background: #fff7e6; }
.extern { border-left: 4px solid #f07b22; padding: 0 0 1mm 4mm; margin-bottom: 5mm; }
"""


def _md_einruecken(md_text):
    """Python-Markdown requires 4 spaces for sublists, our instructions indent by 2–3: double them."""
    out, im_code = [], False
    for z in md_text.splitlines():
        if z.lstrip().startswith("```"):
            im_code = not im_code
        if not im_code and z.startswith(" ") and z.strip():
            n = len(z) - len(z.lstrip(" "))
            z = " " * (2 * n) + z.lstrip(" ")
        out.append(z)
    return "\n".join(out)


def _md_zu_html(md_text, basis):
    h = markdown.markdown(_md_einruecken(md_text), extensions=["tables", "fenced_code", "sane_lists"])

    def bild(m):
        src = m.group(2)
        if re.match(r"^[a-z]+:", src):
            return m.group(0)
        p = (basis / html.unescape(src)).resolve()
        return m.group(1) + p.as_uri() + m.group(3)
    return re.sub(r'(<img[^>]*src=")([^"]+)(")', bild, h)


def _extern_html(x, e):
    """An external job for the PDF: header, material, mix, steps."""
    fakten = ["📍 " + ("am Tisch" if x.get("ort") == "Tisch" else "an der Fräse")]
    if x.get("abnehmen"):
        fakten.append("Brett vorher von der Fräse nehmen")
    if x.get("dauer_min"):
        fakten.append("Arbeit etwa %s" % _dauer(x["dauer_min"]))
    if x.get("topfzeit_min"):
        fakten.append("Topfzeit %s" % _dauer(x["topfzeit_min"]))
    fakten.append("aushärten %g h, erst dann weiterfräsen" % x["aushaerten_h"] if x.get("aushaerten_h")
                  else "keine Wartezeit")
    mat = "".join("<tr><td>%s</td><td style='text-align:right'><b>%s %s</b></td><td class=klein>%s</td></tr>"
                  % (e(m.get("name", "")), e(("%g" % m.get("menge", 0)).replace(".", ",")), e(m.get("einheit", "")),
                     e(m.get("hinweis", ""))) for m in x.get("material", []))
    mischung = ("<p><b>Mischung %s nach %s</b> (Harz : Härter)</p>" % (e(x["mischung"]), e(x.get("mischung_nach", "")))
                if x.get("mischung") else "")
    return (f"<div class=extern><h3>{e(x['datei'])} · {e(x.get('titel', ''))}</h3><p>{e(' · '.join(fakten))}</p>"
            + (f"<table><tr><th>Material</th><th>Menge</th><th>Hinweis</th></tr>{mat}</table>" if mat else "")
            + mischung + f"<div class=anleitung>{x.get('html', '')}</div></div>")


def html_seite(titel, name, material, beschreibung, dateien, bits, anleitung_html, prompt, erstellt, extern=None):
    e = html.escape
    gesamt = sum(d["laufzeit_min"] for d in dateien)
    zeilen_d = "".join(
        ("<tr><td><code>%s</code></td><td>%s</td><td>%s</td><td>%s</td><td class=klein>%s</td></tr>"
         % (e(d["datei"]), e(" · ".join(d["kopf"][:1])), " ".join("T%d" % t for t in d["werkzeuge"]) or "–",
            _dauer(d["laufzeit_min"]), d["sha256"][:16])) if art == "nc" else
        ("<tr class=ext-zeile><td><code>%s</code></td><td>%s</td><td>–</td><td>%s</td><td class=klein>%s</td></tr>"
         % (e(d["datei"]), e(_extern_kurz(d)), ("⏳ %g h" % d["aushaerten_h"]) if d.get("aushaerten_h") else "–",
            d["sha256"][:16])) for art, d in _ablauf(dateien, extern))
    n_ext = len(extern or [])
    am_tisch = ("<div class=seite></div><h2>Am Tisch (externe Jobs)</h2>"
                + "".join(_extern_html(x, e) for x in extern)) if extern else ""
    zeilen_b = []
    for b in bits:
        if b.get("name"):
            farbe = FARBEN.get(b["dose"], "#fff")
            dose = ("<span class=dose style='background:%s'></span>%s" % (farbe, e(b["dose"]))) if b["dose"] else "–"
            hinweis = "" if b["bestaetigt"] else " <b>(nicht bestätigt)</b>"
            if b["bestand"] != "bestand":
                hinweis = " <b>(%s)</b>" % e(b["bestand"])
            zeilen_b.append("<tr><td><b>T%d</b></td><td>%s<br><span class=klein>Ø %g × %g mm Schneide</span></td>"
                            "<td>%s</td><td>„%s“</td><td>%s%s</td></tr>"
                            % (b["t"], e(b["name"]), b["d"], b["l"], dose, e(b["etikett"]), e(", ".join(b["in"])), hinweis))
        else:
            zeilen_b.append("<tr><td><b>T%d</b></td><td>%s</td><td>–</td><td>–</td><td>%s <b>(nicht im Katalog "
                            "zugeordnet)</b></td></tr>" % (b["t"], e(b["beschriftung"] or "?"), e(", ".join(b["in"]))))
    alle = regeln.nach_id()
    studio = ["<li>%s <span class=klein>[%s]</span></li>" % (e(text), ", ".join(r for r in ids if r in alle))
              for text, ids in STUDIO_SCHRITTE]
    sicher = alle.get("A10")
    sicher_html = ""
    if sicher:
        punkte = [p.strip(" -;/").rstrip(";") for p in sicher["text"].split("\n")]
        punkte = [p for p in punkte if p and not p.startswith("Inhalt") and "Laser" not in p and "Metall" not in p]
        sicher_html = "<ul>%s</ul>" % "".join("<li>%s</li>" % e(p) for p in punkte)
    return f"""<!doctype html><html lang=de><head><meta charset=utf-8><title>{e(titel)}</title><style>{CSS}</style></head><body>
<h1>{e(titel)}</h1>
<div class=unter>Fräsfertige Mappe <b>{e(name)}</b> · Makera Carvera Air · erstellt {e(erstellt)} mit vibemill</div>
{('<p>' + e(beschreibung) + '</p>') if beschreibung else ''}
<div class=kasten><b>Auf einen Blick</b>
<table><tr><th>Material</th><td>{e(material) or '–'}</td></tr>
<tr><th>Dateien</th><td>{len(dateien)} · zusammen etwa {_dauer(gesamt)} (Schätzung aus dem G-Code, mit 1 min je Werkzeugwechsel){f" · dazu {n_ext} externe{'r' if n_ext == 1 else ''} Job{'' if n_ext == 1 else 's'} am Tisch" if n_ext else ""}</td></tr>
<tr><th>Fräser</th><td>{', '.join('T%d' % b['t'] for b in bits)}</td></tr>
<tr><th>Durchgehen mit Claude</th><td>Diese PDF in der Claude-App anhängen und den Prompt aus „Claude-Prompt.txt“ (auch am Ende dieser PDF) einfügen.</td></tr>
</table></div>

<h2>Fräser</h2>
<table><tr><th>Abfrage</th><th>Fräser</th><th>Dose</th><th>Etikett</th><th>gebraucht in</th></tr>{''.join(zeilen_b)}</table>
<p class=klein>Jeder Fräser braucht einen Kragen. Beim Wechsel fragt die Maschine nach der Nummer (T…). Etikett und Dosenfarbe
stammen von deinem Dosenfoto vom 07.11.2026.</p>

<h2>{"Ablauf: Dateien und externe Jobs" if extern else "Dateien für Makera Studio"}</h2>
<table><tr><th>Datei</th><th>Inhalt</th><th>Werkzeuge</th><th>Dauer</th><th>SHA-256 (Anfang)</th></tr>{zeilen_d}</table>
<p class=klein>Die Dateien liegen im Ordner <code>makera</code> neben dieser PDF. Fräse nur Dateien, deren Prüfsumme hier steht.</p>

<h2>Makera Studio: Grundablauf</h2>
<ol>{''.join(studio)}</ol>
<p class=klein>Was die Anleitung unten für diesen Auftrag sagt, geht vor.</p>

<h2>Sicherheit</h2>{sicher_html}

<div class=seite></div>
<h2>Schritt für Schritt</h2>
<div class=anleitung>{anleitung_html}</div>
{am_tisch}
<div class=seite></div>
<h2>Claude-Prompt</h2>
<p>In der Claude-App: diese PDF anhängen, dann den Text einfügen (er liegt auch als <code>Claude-Prompt.txt</code> im Ordner).</p>
<pre class=prompt>{e(prompt)}</pre>

<h2>Nach dem Fräsen</h2>
<p>Home Assistant merkt, wann die Fräse arbeitet, und die CarveraCam nimmt auf. Etwa 20 Minuten nach dem Ende schickt der
Telegram-Bot der Fräse ein Bild: Auftrag wählen, gut oder schlecht, 1–5 Sterne, dazu ein Satz oder eine Sprachnachricht.
Geglückte Läufe landen samt dieser Mappe und Video in <code>Documents\\CNC\\Jahr\\Monat\\{e(name)}</code>, schlechte in
<code>_fehlgeschlagen</code>. Dein Kommentar geht an vibemill und wird dort zur Regel.</p>
</body></html>"""


def drucke_pdf(html_datei, pdf_datei):
    if not pfade.EDGE.exists():
        raise FileNotFoundError("Microsoft Edge nicht gefunden: %s (VIBEMILL_EDGE setzen)" % pfade.EDGE)
    pdf_datei = Path(pdf_datei)
    # On Linux (container of the vibemill app) VIBEMILL_EDGE is a Chromium; as root it only runs without the sandbox
    extra = ["--no-sandbox"] if os.name != "nt" else []
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as profil:
        r = subprocess.run([str(pfade.EDGE), "--headless=new", "--disable-gpu", "--no-first-run"] + extra +
                           ["--user-data-dir=" + profil, "--no-pdf-header-footer", "--allow-file-access-from-files",
                            "--print-to-pdf=" + str(pdf_datei), Path(html_datei).resolve().as_uri()],
                           capture_output=True, text=True, timeout=180, stdin=subprocess.DEVNULL)   # [F13]
        # msedge.exe returns immediately and hands off to its own process: wait for the finished file
        groesse, ruhig = -1, 0
        for _ in range(240):
            time.sleep(0.5)
            g = pdf_datei.stat().st_size if pdf_datei.exists() else -1
            ruhig = ruhig + 1 if g == groesse and g > 0 else 0
            groesse = g
            if ruhig >= 4:
                break
        time.sleep(2)                                         # Edge releases the profile
    if not pdf_datei.exists() or pdf_datei.stat().st_size < 2000:
        raise RuntimeError("Edge hat keine PDF geschrieben (Code %s): %s" % (r.returncode, (r.stdout + r.stderr)[-800:]))


# ------------------------------------------------------------------------------------------- Mappe
def rechte_wie_eltern(ordner, posix=None):
    """The folder gets the permissions of the folder above it. tempfile creates the temporary folder with 0700 and copytree keeps that (everything the container built was drwx------; the PC could neither read nor sign it, and it could not be opened in the file explorer). On Windows: nothing to do."""
    if not (os.name != "nt" if posix is None else posix):
        return
    try:
        os.chmod(ordner, stat.S_IMODE(os.stat(Path(ordner).parent).st_mode))
    except OSError:
        pass


def hinein(quelle, ziel):
    """Copies everything from quelle to ziel, even if the folder already exists and was created by another user (from the PC: uid 1000, the service is 99). copytree sets permissions and time of the target folder at the end, which only its owner may do; "Operation not permitted" left the job at "fehler" and it never reached the card. Therefore folders stay as they are, each file is written anew next to the old one and then replaces it. The file's time is kept."""
    quelle, ziel = Path(quelle), Path(ziel)
    ziel.mkdir(parents=True, exist_ok=True)
    for q in sorted(quelle.rglob("*")):
        z = ziel / q.relative_to(quelle)
        if q.is_dir():
            z.mkdir(exist_ok=True)
            continue
        tmp = z.with_name(".neu-%d-%s" % (os.getpid(), z.name))
        try:
            shutil.copy2(q, tmp)
            os.replace(tmp, z)
        finally:
            tmp.unlink(missing_ok=True)


def erstellen(nc, name, anleitung=None, titel=None, material="", beschreibung="", bits=None, ziel=None,
              ersetzen=False, erstellt=None, bilder=None, quelle="", automatisch=False, zusatz=None, extern=None):
    """Builds the folder. nc: folder or list of .nc. ziel: parent folder (default CNC/_bereit). bilder: image files that go to bilder/ (clamping, simulation …). quelle: source folder for auftrag.json. automatisch: built by the Studio reporter (studio.py), not by hand. zusatz: further fields for auftrag.json (bereit.py: 'eingaben' = fingerprint of all inputs, used to detect an outdated folder). extern: files NN_EXTERN_<kurz>.md (extern.py), go to extern/ and into auftrag.json under 'extern'.
    Returns a dict with paths, files, bits and warnings."""
    if not NAME_OK.match(name):
        raise ValueError("Name '%s': nur Buchstaben, Ziffern, _ und -, 2..60 Zeichen (er wird Ordnername)" % name)
    pfade_nc = []
    for p in ([nc] if isinstance(nc, (str, Path)) else nc):
        p = Path(p)
        pfade_nc += sorted(p.glob("*.nc")) if p.is_dir() else [p]
    if not pfade_nc:
        raise FileNotFoundError("keine .nc-Dateien in %s" % nc)
    dateien = [lies_nc(p) for p in pfade_nc]
    warnungen = []
    for p, d in zip(pfade_nc, dateien):
        if re.search(r"\bM0?6[ \t]*T\d", p.read_text(errors="replace").upper()):
            raise ValueError("%s: Werkzeugwechsel als 'M6 T<n>' – Makera Studio liest das als leer [S01]" % d["datei"])
    zuordnung = {int(k): v for k, v in (bits or {}).items()}
    bitliste = bits_zuordnen(dateien, zuordnung)
    for b in bitliste:
        if not b.get("name"):
            warnungen.append("T%d (%s) ist keinem Katalog-Fräser zugeordnet" % (b["t"], b["beschriftung"] or "?"))
        elif b["bestand"] != "bestand":
            warnungen.append("T%d %s: im Bestand '%s'" % (b["t"], b["fraeser"], b["bestand"]))
    titel = titel or name.replace("_", " ")
    erstellt = erstellt or datetime.datetime.now().strftime("%d.%m.%Y %H:%M")
    if anleitung:
        anleitung = Path(anleitung)
        anl_html = _md_zu_html(anleitung.read_text(encoding="utf-8"), anleitung.parent)
    else:
        anl_html = "<p class=warn>Für diesen Auftrag liegt noch keine Einrichtanleitung bei.</p>"
        warnungen.append("keine Anleitung angegeben")
    ext = []
    for p in extern or []:
        x = ext_mod.lesen(p)
        if x["probleme"]:
            raise ValueError("%s: %s" % (x["datei"], "; ".join(x["probleme"])))
        x["html"] = _md_zu_html(x["schritte"], Path(p).parent)
        ext.append(x)
    prompt = prompt_text(titel, dateien, bitliste, ext)
    eltern = Path(ziel) if ziel else pfade.CNC / "_bereit"
    ordner = eltern / name
    if ordner.exists() and not ersetzen:
        raise FileExistsError("%s gibt es schon. Neu erzeugen mit ersetzen=True (alte .nc werden entfernt) [A04]" % ordner)
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        (tmp / "makera").mkdir()
        for p in pfade_nc:
            shutil.copy2(p, tmp / "makera" / p.name)
        for b in bilder or []:
            (tmp / "bilder").mkdir(exist_ok=True)
            shutil.copy2(b, tmp / "bilder" / Path(b).name)
        for p in extern or []:
            (tmp / "extern").mkdir(exist_ok=True)
            shutil.copy2(p, tmp / "extern" / Path(p).name)
        (tmp / "Claude-Prompt.txt").write_text(prompt, encoding="utf-8", newline="\r\n")
        seite = tmp / "anleitung.html"
        seite.write_text(html_seite(titel, name, material, beschreibung, dateien, bitliste, anl_html, prompt, erstellt,
                                    ext), encoding="utf-8")
        pdf_name = "%s - Anleitung.pdf" % name
        drucke_pdf(seite, tmp / pdf_name)
        seite.unlink()
        auftrag = {"name": name, "titel": titel, "erstellt": erstellt, "material": material,
                   "beschreibung": beschreibung, "dateien": dateien, "bits": bitliste,
                   "laufzeit_min": round(sum(d["laufzeit_min"] for d in dateien), 1),
                   "anleitung_quelle": pfade.anzeige(anleitung) if anleitung else "", "pdf": pdf_name, "vibemill": "0.3",
                   "quelle": pfade.anzeige(quelle) if quelle else "", "automatisch": bool(automatisch)} | dict(zusatz or {})
        if ext:
            auftrag["extern"] = [ext_mod.fuer_auftrag({k: v for k, v in x.items() if k != "html"}) for x in ext]
        (tmp / "auftrag.json").write_text(json.dumps(auftrag, ensure_ascii=False, indent=1), encoding="utf-8")
        eltern.mkdir(parents=True, exist_ok=True)
        if ordner.exists():
            for alt in (ordner / "makera").glob("*.nc"):
                alt.unlink()                                  # [A04] do not leave an outdated file behind
            for alt in (ordner / "extern").glob("*.md"):
                alt.unlink()
        hinein(tmp, ordner)
    rechte_wie_eltern(ordner)
    for d in dateien:                                         # gegenlesen: kopiert = Quelle
        if hashlib.sha256((ordner / "makera" / d["datei"]).read_bytes()).hexdigest() != d["sha256"]:
            raise RuntimeError("Kopie von %s weicht ab" % d["datei"])
    return {"ordner": str(ordner), "pdf": str(ordner / pdf_name), "prompt": str(ordner / "Claude-Prompt.txt"),
            "dateien": [{k: d[k] for k in ("datei", "laufzeit_min", "werkzeuge", "sha256")} for d in dateien],
            "bits": [{k: b.get(k) for k in ("t", "fraeser", "dose", "bestand")} for b in bitliste],
            "laufzeit_min": auftrag["laufzeit_min"], "warnungen": warnungen}
