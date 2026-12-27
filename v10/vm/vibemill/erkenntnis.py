# -*- coding: utf-8 -*-
"""Erkenntnis-Eingang ("mitschauen"): jede Claude-Sitzung kann Beobachtungen melden. Nur Standardbibliothek.

Der Eingang wird NIE automatisch zur Regel. Einarbeiten = Regel in regeln/regeln.toml anlegen (meist Stufe notiz),
Beleg nennen, im Eingang status = "eingearbeitet" + regel = "<ID>" setzen (einarbeiten()).
"""
import datetime
import json

from . import pfade


def _lesen():
    if not pfade.EINGANG.exists():
        return []
    return [json.loads(l) for l in pfade.EINGANG.read_text(encoding="utf-8").splitlines() if l.strip()]


def _schreiben(eintraege):
    pfade.EINGANG.parent.mkdir(parents=True, exist_ok=True)
    tmp = pfade.EINGANG.with_suffix(".tmp")
    tmp.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in eintraege), encoding="utf-8", newline="\n")
    tmp.replace(pfade.EINGANG)


def melden(text, beleg="", sitzung="", projekt=""):
    text = (text or "").strip()
    if len(text) < 10:
        raise ValueError("Erkenntnis zu kurz – bitte in einem ganzen Satz: was beobachtet, wobei, warum wichtig")
    eintraege = _lesen()
    heute = datetime.date.today().strftime("%Y%m%d")
    n = 1 + sum(1 for e in eintraege if e["id"].startswith("E%s-" % heute))
    e = {"id": "E%s-%02d" % (heute, n), "zeit": datetime.datetime.now().isoformat(timespec="seconds"),
         "text": text, "beleg": beleg, "sitzung": sitzung, "projekt": projekt, "status": "offen", "regel": ""}
    eintraege.append(e)
    _schreiben(eintraege)
    return e


def offen():
    return [e for e in _lesen() if e.get("status") == "offen"]


def einarbeiten(eid, regel_id, status="eingearbeitet"):
    eintraege = _lesen()
    for e in eintraege:
        if e["id"] == eid:
            e["status"], e["regel"] = status, regel_id
            _schreiben(eintraege)
            return e
    raise KeyError(eid)
