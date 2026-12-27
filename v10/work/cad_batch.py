"""One revision per design step: a project agent saves every component a step changes in ONE revision.

  {base, message, changes: [ {component, definition} | {component, edit} | {removeComponents: [...]} | {adjustments: [...]} ]}

Each change goes through cad_history.commit (the same validation, kernel rebuild and dependants as a single edit), in order. First all of it
is done on a sketch of the project in memory, without any lock: that takes the minutes. Then the same again inside one write transaction,
where every shape is only looked up: that takes a moment. (Holding the lock through every rebuild once blocked all projects with "database is locked" for a long time.) In that transaction the intermediate revisions are then folded into a single one (its parent: the head the step started from,
its changed set: the union). A failing change rolls the whole step back and names the change. Conflict handling: a stale base is
rebased onto the head when the revisions saved since then touched none of the step's components; otherwise the step is refused
with the components and the revisions that changed them, so the agent reads only those again."""
import json
import sqlite3
import time

import cad_history as cad
import projects as P

MAX_CHANGES = 60


def touched(change):
    keys = set()
    if isinstance(change.get('component'), str):
        keys.add(change['component'])
    if isinstance(change.get('removeComponents'), list):
        keys.update(k for k in change['removeComponents'] if isinstance(k, str))
    for axis in change.get('adjustments') or []:
        if isinstance(axis, dict):
            keys.update(k for k in axis.get('roots') or [] if isinstance(k, str))
    return keys


def _skizze(db, pid, payload):
    """the project's newest revisions in memory: enough for a step to be tried on"""
    m = sqlite3.connect(':memory:')
    m.row_factory = sqlite3.Row
    for name in ('project', 'cad_revision', 'cad_asset', 'cad_source', 'cad_undo_move'):
        m.execute(db.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone()[0])
    head = db.execute('SELECT max(id) FROM cad_revision WHERE project=?', (pid,)).fetchone()[0] or 0
    base = payload.get('base') if isinstance(payload, dict) else None
    ab = min(head, base) if type(base) is int and base >= 0 else head
    for name, wo, was in (('project', 'id=?', (pid,)), ('cad_revision', 'project=? AND id>=?', (pid, ab)), ('cad_source', 'project=?', (pid,))):
        zeilen = db.execute('SELECT * FROM %s WHERE %s' % (name, wo), was).fetchall()
        if zeilen:
            m.executemany('INSERT INTO %s VALUES(%s)' % (name, ','.join('?' * len(zeilen[0]))), [tuple(z) for z in zeilen])
    m.commit()
    return m


def commit_batch(db, pid, payload, actor):
    """-> {revision, components, steps, rebased}. The long part, the rebuild, before the lock is asked for"""
    if db.in_transaction or getattr(cad.VORAB, 'neu', None) is not None:          # (the caller has written already: then it all belongs together)
        return _batch(db, pid, payload, actor)
    gebaut = dict(getattr(cad.VORAB, 'd', None) or {})
    vorher = getattr(cad.VORAB, 'd', None)
    cad.VORAB.d = cad.VORAB.neu = gebaut
    try:
        try:
            m = _skizze(db, pid, payload)
            try:
                _batch(m, pid, payload, actor)          # (what is wrong with the step is said here already, and nobody has waited for it)
            finally:
                m.close()
        except sqlite3.OperationalError as exc:          # (a table the sketch does not have: then as before)
            print('cad_batch: %s' % exc, flush=True)
        return _batch(db, pid, payload, actor)
    finally:
        cad.VORAB.d, cad.VORAB.neu = vorher, None


def _batch(db, pid, payload, actor):
    if not isinstance(payload, dict) or set(payload) - {'base', 'message', 'changes'}:
        raise ValueError('design_step: {base, message, changes: [...]} (each change as for edit, without base and message).')
    changes = payload.get('changes')
    if not isinstance(changes, list) or not 1 <= len(changes) <= MAX_CHANGES:
        raise ValueError(f'changes: 1 to {MAX_CHANGES} component changes.')
    for i, change in enumerate(changes, 1):
        if not isinstance(change, dict) or {'base', 'message', 'restore'} & set(change):
            raise ValueError(f'change {i}: an edit without base, message or restore (one step saves one revision).')
    message = P.clean(payload.get('message'), 180, 'a change description')
    keys = set().union(*(touched(c) for c in changes))
    if not db.in_transaction:
        db.execute('BEGIN IMMEDIATE')
    head = db.execute('SELECT max(id) FROM cad_revision WHERE project=?', (pid,)).fetchone()[0] or 0
    base = payload.get('base')
    rebased = None
    if base != head:
        if type(base) is not int or base < 0 or base > head:
            raise P.Conflict(f'base: the revision you read (the head is r{head}).')
        since = [dict(id=r['id'], message=r['message'], changed=set(json.loads(r['changed'])))
                 for r in db.execute('SELECT id,message,changed FROM cad_revision WHERE project=? AND id>? ORDER BY id', (pid, base))]
        clash = [(r['id'], r['message'], sorted(keys & r['changed'])) for r in since if keys & r['changed']]
        if clash:
            raise P.Conflict('Conflict: since r%d, ' % base + '; '.join('r%d (%s) changed %s' % (rid, msg[:60], ', '.join(k[:40] for k in ks[:6]))
                                                                        for rid, msg, ks in clash[:6]) +
                             '. Read those components again with component and resend the step on base r%d.' % head)
        rebased = dict(base=base, onto=head, revisions=[r['id'] for r in since])
    start = db.execute('SELECT max(id) FROM cad_revision').fetchone()[0] or 0
    current = head
    for i, change in enumerate(changes, 1):
        label = change.get('component') or ('remove ' + ', '.join(change.get('removeComponents') or [])[:60] if change.get('removeComponents') else 'adjustments')
        try:
            current = cad.commit(db, pid, dict(change, base=current, message=message), actor)
        except P.Conflict as exc:
            raise P.Conflict(f'change {i} ({label}): {exc}') from exc
        except KeyError as exc:
            raise ValueError(f'change {i} ({label}): the field {exc} is missing (edit.kind, definition.features[].type, a mate\'s part...). '
                             'Compare it with editExample from design.') from exc
        except (ValueError, LookupError, TypeError) as exc:
            raise ValueError(f'change {i} ({label}): {exc}') from exc
    rows = db.execute('SELECT id,changed FROM cad_revision WHERE project=? AND id>? ORDER BY id', (pid, start)).fetchall()
    changed = sorted(set().union(*(set(json.loads(r['changed'])) for r in rows)))
    if len(rows) > 1:
        snapshot = db.execute('SELECT snapshot FROM cad_revision WHERE id=?', (rows[-1]['id'],)).fetchone()[0]
        db.execute('DELETE FROM cad_revision WHERE project=? AND id>?', (pid, start))
        current = db.execute('INSERT INTO cad_revision(project,parent,actor,message,created,snapshot,changed) VALUES(?,?,?,?,?,?,?)',
                             (pid, head or None, P.clean(actor, 80, 'an author'), message, time.time(), snapshot, json.dumps(changed))).lastrowid
    return dict(revision=current, components=changed, steps=len(changes), rebased=rebased)
