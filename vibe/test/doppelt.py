"""A name given twice in one file at its top level: the second silently takes the place of the first.   python3 vibe/test/doppelt.py"""
import ast
import sys
from pathlib import Path

O, n = Path(__file__).resolve().parents[2], 0
for f in sorted((O / 'v10/work').glob('werkstatt_*.py')):
    da = {}
    for x in ast.parse(f.read_text(encoding='utf-8')).body:
        l = [x.name] if isinstance(x, (ast.FunctionDef, ast.ClassDef)) else [q.id for z in x.targets for q in ast.walk(z) if isinstance(q, ast.Name) and isinstance(q.ctx, ast.Store)] if isinstance(x, ast.Assign) else []
        for k in l:
            if k in da and k != '_' and not (isinstance(x, ast.Assign) and any(isinstance(q, ast.Name) and q.id == k for q in ast.walk(x.value))):          # (made of itself: meant)
                n += 1
                print('%s:%d: %s stands in line %d already' % (f.relative_to(O), x.lineno, k, da[k]))
            da[k] = x.lineno
print('twice: %s' % (n or 'none'))
sys.exit(bool(n))
