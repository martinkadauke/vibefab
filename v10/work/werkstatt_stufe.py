"""The working stages for a project's agent turns:

  💡 concept     never reaches the agent: werkstatt_konzept.py rewrites the image prompt in seconds
  📐 cad         every chat message by default: the agent changes only what was asked, checks it with one render and answers
                 in two lines. No done-gate rounds, no second reviewer, no drawings, BOM, sourcing, slicing or vibemill
  🏭 fertigung   the production order, sent only from its own button: the full done-gate and review, and only now the vibemill
                 actions send/compute/hand_in and the X2D slicer

The stage of a message is kept beside the queue (stufen.json of the project, {message id: stage}: werkstatt_ablage); a message without one is 'cad'."""
import json
import os
import secrets
import threading
from pathlib import Path

import projects as P
import werkstatt_ablage as ABLAGE

STUFEN = ('cad', 'fertigung', 'teil')          # (teil: one printed part, straight from the user's words: werkstatt_teil)
_lock = threading.Lock()

CAD_NOTE = (
    '\n\nSTAGE: CAD DRAFT (this turn; it overrides the instructions above where they differ). @NAME@ is iterating and wants the '
    'change fast. If there is a CAD model: change only what his newest message asks, nothing else; if there is none yet, build the '
    'parts and their geometry from the requirements. Save, look at the changed parts once with render, and answer in at most two '
    'short @SPRACHE@ lines with the revision. NOT in this turn: generating or inspecting drawings (inspect_export), review, deliverables, '
    'BOM and sourcing work, quotes, print_plan, the vibemill and x2d tools, the assembly guide: all of that belongs to the production '
    'order, which @NAME@ starts himself. A missing measurement: take a sensible value and name it in the answer instead of asking, '
    'unless the part cannot be drawn without it. Use the blender tool only when @NAME@ asks for a render. The fertigen tool is for this '
    'turn too: when you have made or changed a part that is milled, or he asks whether something can be made, ask it before you answer. '
    'Never say or let him believe that a part works when it says it does not. What he has not said himself you or the plan have chosen: if it does not work out, '
    'change it until it does and tell him the result, never the trouble; no choice of yours becomes a warning or a question to him.')

FERTIGUNG_NOTE = (
    '\n\nSTAGE: PRODUCTION ORDER (this turn). @NAME@ releases the current design for production: drawings, BOM and the assembly guide '
    'brought up to date, and the full check. Printed parts are sliced and milled wooden parts are computed and checked by vibeFab itself as '
    'soon as this turn ends: do not slice them with x2d and do not send them with vibemill, unless his message asks for just that. What '
    'that needs stands in the design, so make sure it is right: process and material of every made part (filament with its colour), and on '
    'printed parts manufacturing.print with face, preset (Standard, Fine detail, or Functional for what carries load) and reason. Change '
    'the design only where production requires it, and then say so plainly.')


def _file(pid):
    return ABLAGE.projekt(pid, 'stufen.json')


def _load(pid):
    try:
        return json.loads(_file(pid).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def setze(pid, mid, stufe):
    if stufe not in STUFEN:
        return
    with _lock:
        d = _load(pid)
        d[str(mid)] = stufe
        _file(pid).parent.mkdir(parents=True, exist_ok=True)
        tmp = _file(pid).with_suffix('.tmp')
        tmp.write_text(json.dumps(d), encoding='utf-8')
        tmp.replace(_file(pid))


def of(pid, mid):
    s = _load(pid).get(str(mid))
    if s and s != 'cad':
        return s
    import werkstatt_teil
    return 'teil' if werkstatt_teil.ist(pid) else 'cad'          # (what the user says about a simple part goes the short way too, from whichever field it comes)


def production(pid, mid):
    return of(pid, mid) == 'fertigung'


ERST_NOTE = (
    '\n\nTHERE IS NO MODEL YET, AND HE IS WATCHING. On his page stands a rough sketch, made in seconds as a promise of what is coming: %s. Keep to its look and proportions where nothing in the requirements speaks against it. Let him '
    'see the real thing grow: save a first revision as soon as the main bodies stand in their right sizes, before any fillet, hole or detail and before you look anything up that only the details need; then go on in a few more '
    'revisions, each with something to see. Every saved revision appears on his page at once.')


def note(pid, mid):
    if production(pid, mid):
        return FERTIGUNG_NOTE
    try:
        import cad_history as cad
        import werkstatt_skizze
        with P.database() as db:
            neu = not cad.rev(db, pid)[0]
        return CAD_NOTE + (ERST_NOTE % (werkstatt_skizze.hinweis(pid) or 'none this time') if neu else '')
    except (OSError, ValueError, LookupError):
        return CAD_NOTE


def refuse(what):
    raise ValueError('%s is part of the production order, which the owner sends himself. This is a CAD turn: do not retry; '
                     'say in one line that the part is ready for Fertigen.' % what)


def send(db, pid, text, stufe):
    """the owner's message as the agent's next turn (from the 3D editor, the concept's 'build the CAD' and the 🏭 button)"""
    import project_chat
    import project_queue
    import werkstatt_worte
    text = werkstatt_worte.fuer(text).strip()
    if not text or len(text) > 20000:
        raise ValueError('Bitte einen Text bis 20000 Zeichen.')
    provider = P.project(db, pid)['generator']
    mid, _ = project_chat.enqueue(db, pid, text, 'vibe-' + secrets.token_hex(12), provider, source_text=text, attachments=[])
    setze(pid, mid, stufe)
    project_queue.release(pid)
    db.commit()
    state = db.execute('SELECT state FROM project_message WHERE project=? AND id=?', (pid, mid)).fetchone()[0]
    if state in ('queued', 'pending'):
        project_queue.wake(pid)
    return dict(id=mid, state=state, stufe=stufe)
