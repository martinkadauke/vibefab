"""Names nobody has defined: a forgotten import, a typo. Reads every Python file of the program and runs none.   python3 vibe/test/namen.py"""
import ast
import builtins
import sys
from pathlib import Path

O = Path(__file__).resolve().parents[2]
n = 0
for f in sorted(p for u in ('v10/work', 'v10/vm/vibemill', 'v10/vm/ersatz') for p in (O / u).rglob('*.py') if '.venv' not in p.parts):
    t = ast.parse(f.read_text(encoding='utf-8'))
    da = set(dir(builtins)) | {'__file__', '__name__', '__doc__', '__builtins__', '__path__'}
    if any(isinstance(x, ast.ImportFrom) and any(a.name == '*' for a in x.names) for x in ast.walk(t)):
        continue
    for x in ast.walk(t):
        if isinstance(x, ast.Name) and isinstance(x.ctx, (ast.Store, ast.Del)):
            da.add(x.id)
        elif isinstance(x, (ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef)):
            da.add(x.name)
        elif isinstance(x, (ast.Import, ast.ImportFrom)):
            da |= {(a.asname or a.name).split('.')[0] for a in x.names}
        elif isinstance(x, ast.arg):
            da.add(x.arg)
        elif isinstance(x, ast.ExceptHandler) and x.name:
            da.add(x.name)
        elif isinstance(x, (ast.Global, ast.Nonlocal)):
            da |= set(x.names)
        elif isinstance(x, (ast.MatchAs, ast.MatchStar)) and x.name:
            da.add(x.name)
    fehlt = {}
    for x in ast.walk(t):
        if isinstance(x, ast.Name) and isinstance(x.ctx, ast.Load) and x.id not in da:
            fehlt.setdefault(x.id, x.lineno)
    for k, z in fehlt.items():
        n += 1
        print('%s:%d: %s' % (f.relative_to(O), z, k))
print('names: %s' % ('%d missing' % n if n else 'good'))
sys.exit(bool(n))
