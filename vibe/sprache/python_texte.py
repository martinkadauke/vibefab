"""The texts of the Python side for sammeln.mjs: [[text, 'file:line']] as JSON on stdout. "%s", "%d", "%.1f" and what an f-string puts in become {}. Left out: docstrings, keys, comparisons, patterns, what goes to the log
(print), and what is said to Claude (long texts, and the names those have: SYSTEM, NOTE, BESCHREIBUNG …)."""
import ast
import json
import re
import sys
from pathlib import Path

FORM = re.compile(r'%(?:\(\w+\))?[-+ #0]*(?:\d+|\*)?(?:\.(?:\d+|\*))?[sdfgrxXieEcG]')
ORTE = [*sorted(p for p in Path('v10/work').glob('werkstatt_*.py') if p.name != 'werkstatt_englisch.py'), *sorted(Path('v10/work').glob('cam_*.py')), *map(Path, ('v10/work/project_chat.py', 'v10/work/project_http.py', 'v10/work/project_queue.py', 'v10/work/projects.py', 'v10/work/serve.py', 'v10/work/print_devices.py', 'v10/work/kelvin_bruecke.py', 'v10/work/rk_hier.py',
                                                                                                                                                       'v10/work/rk_fern.py', 'v10/work/werkstoff.py', 'v10/work/cad_batch.py', 'v10/work/feature_schema.py')),
        *sorted(Path('v10/vm/vibemill/app').glob('*.py')), *(Path('v10/vm/vibemill') / f for f in ('bereit.py', 'hochladen.py', 'opferplatte.py', 'verfahrweg.py', 'spannmittel.py', 'pruefer.py', 'fraeser.py', 'post_carvera.py', 'mappe.py', 'extern.py', 'furchen.py', 'hoehe.py'))]
AN_CLAUDE = re.compile(r'SYSTEM|_NOTE$|BESCHREIBUNG|DESCRIPTION|SAGEN|BLICK|^IDEE$|REWRITE|BAUKASTEN|NOCHMAL|HAND$|ENGLISCH|EINLAGE|THEMEN|WOZU|ANLEITUNG_KI|REZEPT|SLICER|VORSCHAU|SKRIPT|SCRIPT|CODE$|MUSTER_|^PY$|SCHEMA|FELDER_TEXT|PROMPT|ERST$|REGELN$')
KEIN = {'print', 'compile', 'search', 'match', 'fullmatch', 'sub', 'findall', 'finditer', 'split', 'get', 'startswith', 'endswith', 'encode', 'decode', 'strftime', 'execute', 'executescript', 'getenv', 'which', 'Request', 'run', 'Popen', 'glob', 'rglob', 'add_argument', 'open', 'is_file', 'joinpath', 'getattr', 'setattr', 'hasattr',
        'pop', 'setdefault', 'send_header', 'frage', 'tracked', 'refuse'}
out = []


def teile(n):
    """a text put together -> its pieces, None for what is put in; or None when it is no text"""
    if isinstance(n, ast.Constant):
        return [n.value] if isinstance(n.value, str) else [None]
    if isinstance(n, ast.JoinedStr):
        return [v.value if isinstance(v, ast.Constant) else None for v in n.values]
    if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add):
        a, b = teile(n.left), teile(n.right)
        return a + b if any(isinstance(x, str) for x in a + b) else [None]
    if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Mod) and isinstance(n.left, (ast.Constant, ast.JoinedStr, ast.BinOp)):
        a = teile(n.left)
        return [FORM.sub('{}', x).replace('%%', '%') if isinstance(x, str) else None for x in a]
    return [None]


def nimm(l, wo):
    t = ''.join('{}' if x is None else x for x in l)
    t = re.sub(r'\{\d+(?::[^{}]*)?\}', '{}', t)
    if len(t) > 420 or re.search(r'\\[dwsbSW]|\(\?[:=!<]|\bSELECT\b|\bimport\b|^\s*[<{]', t.replace('{}', '')):
        return
    t = re.sub(r'(?:\{\}\s*){2,}', lambda m: '{} ' if m[0].endswith(' ') else '{}', FORM.sub('{}', t).replace('%%', '%') if '%' in t and FORM.search(t) else t)
    if len(re.findall(r'\b(?:the|of|is|in|with)\b', t)) > 2 and not re.search(r'[äöüß]|\b(?:der|die|das|und|ist|nicht)\b', t):          # (English already: what the agent reads)
        return
    out.append([t, wo])


def geh(n, wo, doc):
    if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        if n.body and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant):
            doc.add(id(n.body[0].value))
    if id(n) in doc:
        return
    if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and AN_CLAUDE.search(t.id) for t in n.targets):
        return
    z = '%s:%d' % (wo, getattr(n, 'lineno', 0))
    if isinstance(n, ast.Call):
        f = n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, 'id', '')
        geh(n.func, wo, doc)
        for a in [*n.args, *(k.value for k in n.keywords if k.arg not in ('key', 'sep', 'end', 'encoding', 'name_', 'cls'))]:
            if f in KEIN and not (f == 'get' and n.args and a is not n.args[0]):
                if not isinstance(a, (ast.Constant, ast.JoinedStr, ast.BinOp)) or f == 'tracked' and isinstance(a, ast.Constant):
                    geh(a, wo, doc)
            else:
                geh(a, wo, doc)
        return
    if isinstance(n, ast.Compare):
        for x in (n.left, *n.comparators):
            if not isinstance(x, ast.Constant):
                geh(x, wo, doc)
        return
    if isinstance(n, ast.Dict):
        for v in n.values:
            geh(v, wo, doc)
        return
    if isinstance(n, ast.Subscript):
        geh(n.value, wo, doc)
        if not isinstance(n.slice, ast.Constant):
            geh(n.slice, wo, doc)
        return
    l = teile(n) if isinstance(n, (ast.Constant, ast.JoinedStr, ast.BinOp)) else [None]
    if any(isinstance(x, str) for x in l):
        nimm(l, z)
        for x in ast.iter_child_nodes(n):          # (what is put in may be a text itself: a choice, a word)
            if not isinstance(x, (ast.Constant, ast.operator)):
                drin(x, wo, doc)
        return
    for x in ast.iter_child_nodes(n):
        geh(x, wo, doc)


def drin(n, wo, doc):
    if isinstance(n, (ast.BinOp, ast.JoinedStr)) and any(isinstance(x, str) for x in teile(n)):
        for x in ast.iter_child_nodes(n):
            if not isinstance(x, (ast.Constant, ast.operator)):
                drin(x, wo, doc)
    else:
        geh(n, wo, doc)


for p in ORTE:
    if p.is_file():
        geh(ast.parse(p.read_text(encoding='utf-8')), p.name, set())
for f, felder in (('fraeser.toml', ('name', 'erkennung', 'dose', 'typ')), ('spannmittel.toml', ('name', 'art'))):          # (the catalogue: it is read on the page as well)
    for n, z in enumerate((Path('v10/vm/daten') / f).read_text(encoding='utf-8').splitlines(), 1):
        m = re.fullmatch(r'(\w+) = "((?:[^"\\]|\\.)*)"\s*(?:#.*)?', z)
        if m and m[1] in felder:
            nimm([m[2].replace('\\"', '"')], '%s:%d' % (f, n))
json.dump(out, sys.stdout, ensure_ascii=False)
