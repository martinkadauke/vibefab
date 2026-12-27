# -*- coding: utf-8 -*-
"""vibemill on the command line (same functions as the MCP server). Examples:
    uv run vibemill status
    uv run vibemill regeln --pruefen
    uv run vibemill analysiere teil.step --brett 18.32 --plan 1.5
    uv run vibemill pruefe job.nc job.pruefung.json
    uv run vibemill gegenprobe job.nc job.pruefung.json
    uv run vibemill erkenntnis "Makera Studio ... (what, when, why)" --beleg "Log ..." --sitzung "..."
"""
import argparse
import json
import sys

from . import erkenntnis, regeln, werkzeuge


def _bit(text):
    """'1=spiral_o_3175x25' oder 'T1=…' → ('1', 'spiral_o_3175x25')."""
    t, sep, fid = text.partition("=")
    t = t.strip().upper().lstrip("T")
    if not sep or not t.isdigit():
        raise argparse.ArgumentTypeError("„%s“: erwartet T-Nummer=Katalog-ID, z. B. 1=spiral_o_3175x25" % text)
    return t, fid.strip()


def main(argv=None):
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(prog="vibemill")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    p = sub.add_parser("regeln")
    p.add_argument("--pruefen", action="store_true")
    p.add_argument("--bereich", default="")
    p.add_argument("--stufe", default="")
    p = sub.add_parser("analysiere")
    p.add_argument("datei")
    p.add_argument("--oben", default="auto")
    p.add_argument("--masstab", type=float, default=1.0)
    p.add_argument("--brett", type=float, default=None)
    p.add_argument("--plan", type=float, default=0.0)
    p.add_argument("--json", action="store_true")
    for name in ("pruefe", "gegenprobe"):
        p = sub.add_parser(name)
        p.add_argument("nc")
        p.add_argument("vorgabe")
    p = sub.add_parser("bits", help="Fräser-Bestand anzeigen")
    p.add_argument("--status", default="")
    p.add_argument("--passend", nargs=2, type=float, metavar=("BREITE", "TIEFE"))
    p.add_argument("--werkstoff", default="holz")
    p.add_argument("--mit-bestellt", action="store_true")
    p.add_argument("--kaufen", action="store_true", help="auch vorgeschlagene (noch nicht gekaufte) Fräser zeigen")
    p = sub.add_parser("bit", help="Fräser im Bestand ändern oder anlegen")
    p.add_argument("fraeser")
    p.add_argument("--herkunft")
    p.add_argument("--anzahl", type=int)
    p.add_argument("--status", choices=["bestand", "bestellt", "vorgeschlagen"])
    p.add_argument("--kragen", choices=["ja", "nein", "unbekannt"])
    p.add_argument("--zustand", choices=["neu", "benutzt", "stumpf", "gebrochen"])
    p.add_argument("--bestaetigt", action="store_true", default=None)
    p.add_argument("--ort")
    p.add_argument("--notiz")
    p = sub.add_parser("studio", help="Studio-Melder: einmal Makera-Studio-Protokoll lesen und ans Fräsarchiv melden")
    p.add_argument("--ohne-mappe", action="store_true", help="keine Mappe bauen, nur melden")
    p = sub.add_parser("bereit", help="Job-Ordner prüfen und die vollständige Mappe bauen: Abschluss jeder Planung "
                                      "(Skill /fraesjob). Exit 0 = BEREIT, 1 = es fehlt etwas")
    p.add_argument("ordner", help="Job-Ordner mit den .nc, EINRICHTEN.md und Bildern")
    p.add_argument("--bit", action="append", default=[], type=_bit, metavar="T=ID",
                   help="z. B. 1=spiral_o_3175x25 (mehrfach; leer wie '2=' löscht). Bleibt in mappe.json")
    for feld in ("name", "titel", "material", "beschreibung"):
        p.add_argument("--" + feld, default=None, help="bleibt in mappe.json; leer ('') löscht")
    p.add_argument("--nur-pruefen", action="store_true", help="nichts schreiben, nur sagen, was fehlt")
    p.add_argument("--ersetzen", action="store_true", help="eine fremde Mappe gleichen Namens in _bereit ersetzen")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("hochladen", help="die .nc eines BEREITen Job-Ordners in die Upload-Warteschlange der App "
                                         "einreihen (geladen wird nachts ab 23 Uhr oder auf „Frei“, je "
                                         "Datei ein Eintrag, neue Fassung ersetzt). --jetzt: der nächste Job, lädt "
                                         "sobald die Fräse steht, und wartet. Startet nie. Exit 0 = eingereiht/drauf")
    p.add_argument("ordner", help="Job-Ordner, für den `vibemill bereit` BEREIT gesagt hat")
    p.add_argument("--jetzt", action="store_true",
                   help="der nächste Job, auf den jemand wartet: vorn einreihen, laden sobald die Fräse steht, warten")
    p.add_argument("--datei", action="append", default=[], metavar="NAME", help="nur diese .nc (mehrfach möglich)")
    p.add_argument("--von", default="", help="Name der Sitzung (steht in der Warteschlange)")
    p.add_argument("--direkt", action="store_true", help="ohne Warteschlange sofort (nur auf Wunsch des Nutzers)")
    p.add_argument("--probe", action="store_true", help="nichts senden: prüfen, Ziel zeigen, Rundruf lesen")
    p.add_argument("--warten", type=float, default=0, metavar="MIN",
                   help="--jetzt: so lange auf den Bericht warten (mindestens 15); --direkt: fräst die Maschine, alle "
                        "2 min neu versuchen, höchstens MIN Minuten")
    p.add_argument("--json", action="store_true")
    sub.add_parser("spannmittel", help="Passstifte, Schrauben, Trägerplatte anzeigen")
    p = sub.add_parser("platz", help="Rechenplatz auf diesem PC (Regel R01): zeigen | lauf … -- <befehl> | verlauf. "
                                     "Schwere Rechnungen leihen Speicher, Kerne, Geräte auf einmal, nach Rang")
    p.add_argument("aktion", nargs="?", default="zeigen", choices=["zeigen", "lauf", "verlauf", "gesund"])
    p.add_argument("--gb", type=float, default=0, help="Zusagespeicher in GB (Spitze; `platz verlauf` zeigt frühere)")
    p.add_argument("--kerne", type=int, default=0)
    p.add_argument("--geraet", action="append", default=[], choices=["carvera", "x2d"])
    p.add_argument("--rang", type=int, default=3, choices=[1, 2, 3, 4],
                   help="1 jemand wartet an der Maschine · 2 Job vorbereiten · 3 Gegenprobe/Serie · 4 Hintergrund")
    p.add_argument("--zweck", default="", help="z. B. 'Gegenprobe Shelly-Rahmen v2 Fall 7' (auch Filter für verlauf)")
    p.add_argument("--wer", default="", help="Name der Sitzung")
    p.add_argument("--warten", type=float, default=120, metavar="MIN", help="höchstens so lange auf den Platz warten")
    p.add_argument("--json", action="store_true", help="nach allen Optionen: -- <befehl …> (für lauf)")
    p = sub.add_parser("mappe", help="fräsfertige Mappe (PDF, Prompt, .nc, auftrag.json) nach CNC/_bereit legen")
    p.add_argument("nc", nargs="+", help="Ordner mit .nc oder einzelne .nc")
    p.add_argument("--name", required=True, help="Ordnername, z. B. Wind_Waker_Mastersword")
    p.add_argument("--anleitung", help="Einrichtanleitung (Markdown)")
    p.add_argument("--titel")
    p.add_argument("--material", default="")
    p.add_argument("--beschreibung", default="")
    p.add_argument("--bit", action="append", default=[], metavar="T=ID", help="z. B. 1=spiral_o_3175x25 (mehrfach)")
    p.add_argument("--ziel", help="Elternordner statt CNC/_bereit (zum Ausprobieren)")
    p.add_argument("--ersetzen", action="store_true")
    p = sub.add_parser("erkenntnis")
    p.add_argument("text")
    p.add_argument("--beleg", default="")
    p.add_argument("--sitzung", default="")
    p.add_argument("--projekt", default="")
    argv = list(sys.argv[1:] if argv is None else argv)
    befehl = []
    if argv[:1] == ["platz"] and "--" in argv:  # everything after -- is the command, including its options
        i = argv.index("--")
        argv, befehl = argv[:i], argv[i + 1:]
    a = ap.parse_args(argv)
    a.befehl = befehl

    if a.cmd == "status":
        print(json.dumps(werkzeuge.status(), ensure_ascii=False, indent=1))
    elif a.cmd == "regeln":
        if a.pruefen:
            probleme = regeln.pruefen()
            for pr in probleme:
                print("PROBLEM", pr)
            u = regeln.uebersicht()
            print("Regeln: %d  %s  noch zu reifen: %d" % (u["regeln"], u["je_stufe"], len(u["noch_zu_reifen"])))
            print("REGELWERK:", "OK" if not probleme else "FEHLER %d" % len(probleme))
            return 1 if probleme else 0
        for r in werkzeuge.regel_liste(a.bereich, a.stufe):
            print("%s  %-9s -> %-9s %s" % (r["id"], r["stufe"], r["ziel"], r["titel"]))
    elif a.cmd == "analysiere":
        e = werkzeuge.analysiere(a.datei, a.oben, a.masstab, a.brett, a.plan)
        if a.json:
            print(json.dumps(e, ensure_ascii=False, indent=1))
        else:
            print("Lage: oben = %s, Maße %s, Stufen %s" % (e["oben"], e["masse"], [x["z"] for x in e["ebenen"]]))
            for b in e["befunde"]:
                print("  [%s] %-8s %s" % (b["regel"], b["art"], b["text"]))
            print(e["zusammenfassung"])
    elif a.cmd in ("pruefe", "gegenprobe"):
        r = (werkzeuge.pruefe_gcode if a.cmd == "pruefe" else werkzeuge.gegenprobe)(a.nc, a.vorgabe)
        print("\n".join(r["bericht"]))
        if r["stderr"].strip():
            print(r["stderr"], file=sys.stderr)
        return 0 if r["ok"] else 1
    elif a.cmd == "bits":
        if a.passend:
            for e in werkzeuge.bit_passend(a.passend[0], a.passend[1], a.werkstoff, a.mit_bestellt, a.kaufen):
                print("%-6s %-58s Ø%-5g × %-4g %-10s %s" % ("PASST" if e["passt"] else "-", e["name"][:58], e["d"], e["l"],
                                                           e["status"], "" if e["werte_fuer_werkstoff"] else
                                                           "(keine Werte für %s)" % a.werkstoff))
        else:
            for e in werkzeuge.bits(a.status):
                print("%-13s %2d× %-58s Ø%-5g × %-4g Kragen %-9s %-8s %s" % (
                    e["status"], e["anzahl"], e["name"][:58], e["d"], e["l"], e["kragen"], e["zustand"],
                    "bestätigt" if e["bestaetigt"] else "unbestätigt"))
            from . import fraeser as _f
            for pr in _f.pruefen():
                print("PROBLEM", pr)
    elif a.cmd == "bit":
        b = werkzeuge.bit_setzen(a.fraeser, a.herkunft, anzahl=a.anzahl, status=a.status, kragen=a.kragen,
                                 zustand=a.zustand, bestaetigt=a.bestaetigt, ort=a.ort, notiz=a.notiz)
        print(json.dumps(b, ensure_ascii=False))
    elif a.cmd == "spannmittel":
        r = werkzeuge.spannmittel()
        for s in r["spannmittel"]:
            print("%-9s %2d× %-46s %s%s" % (s["status"], s["anzahl"], s["name"], "bestätigt" if s["bestaetigt"]
                                             else "unbestätigt", ("  – offen: " + s["offen"]) if s.get("offen") else ""))
        for pr in r["probleme"]:
            print("PROBLEM", pr)
    elif a.cmd == "studio":
        from . import studio
        evs = studio.melden(bauen=not a.ohne_mappe)
        for e in evs:
            print(json.dumps(e, ensure_ascii=False))
        print("%d Ereignis(se) gemeldet" % len(evs))
    elif a.cmd == "bereit":
        from . import bereit
        vorgabe = {k: getattr(a, k) for k in ("name", "titel", "material", "beschreibung") if getattr(a, k) is not None}
        if a.bit:
            vorgabe["bits"] = dict(a.bit)
        r = werkzeuge.bereit(a.ordner, vorgabe, a.nur_pruefen, a.ersetzen)
        print(json.dumps(r, ensure_ascii=False, indent=1) if a.json else bereit.bericht(r))
        return 0 if r["bereit"] else 1
    elif a.cmd == "hochladen":
        from . import hochladen
        if a.probe:
            r = hochladen.hochladen(a.ordner, trocken=True)
        elif a.direkt and a.warten:
            r = hochladen.hochladen_wartend(a.ordner, a.warten, melden=lambda t: print(t, flush=True),
                                            nur=a.datei or None)
        elif a.direkt:
            r = hochladen.hochladen(a.ordner, nur=a.datei or None)
        else:
            r = hochladen.einreihen(a.ordner, jetzt=a.jetzt, dateien=a.datei or None, von=a.von, warten_min=a.warten)
        print(json.dumps(r, ensure_ascii=False, indent=1) if a.json else hochladen.bericht(r))
        return 0 if r["ok"] else 1
    elif a.cmd == "platz":
        from . import platz
        if a.aktion == "lauf":
            try:
                return platz.lauf(a.befehl, a.gb, a.kerne, a.geraet, a.rang, a.zweck, a.wer, a.warten,
                                  melden=lambda t: print("[platz] " + t, file=sys.stderr, flush=True))
            except platz.Fehler as ex:
                print("[platz] " + str(ex), file=sys.stderr)
                return 75                                  # like the compute server client: slot not obtained
        if a.aktion == "gesund":                           # same shape as the compute server's GET :8095/gesund
            print(json.dumps(platz.gesund(), ensure_ascii=False, indent=1))
            return 0
        if a.aktion == "verlauf":
            v = platz.verlauf(a.zweck)
            if a.json:
                print(json.dumps(v, ensure_ascii=False, indent=1))
            for e in [] if a.json else v:
                print("%s  Rang %d  %-40s %7.0f s  Spitze %s GB (geliehen %s)  Exit %s"
                      % (e["zeit"][:16], e["rang"], e["zweck"][:40], e["dauer_s"], e["spitze_gb"], e["gb"], e["exit"]))
            return 0
        z = platz.zeigen()
        print(json.dumps(z, ensure_ascii=False, indent=1) if a.json else platz.bericht(z))
    elif a.cmd == "mappe":
        bits = dict(x.split("=", 1) for x in a.bit)
        r = werkzeuge.mappe(a.nc, a.name, a.anleitung, a.titel, a.material, a.beschreibung, bits, a.ziel, a.ersetzen)
        print(json.dumps(r, ensure_ascii=False, indent=1))
    elif a.cmd == "erkenntnis":
        print(json.dumps(erkenntnis.melden(a.text, a.beleg, a.sitzung, a.projekt), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
