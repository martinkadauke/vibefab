"""vibeFab in English: the dictionary can be read, says something for every hole, and leaves names alone (page and push use the same rules: en.js, werkstatt_englisch.py)"""
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, os.environ.get('VIBE_WORK') or str(Path(__file__).resolve().parents[3] / 'v10' / 'work'))
import werkstatt_englisch as E

SEITE = Path(E.DATEI).parent


def test_woerterbuch():
    d = E.woerterbuch()
    assert len(d) > 5000
    for de, en in d.items():
        assert sorted(map(int, re.findall(r'\{(\d+)\}', en))) == list(range(1, de.count('{}') + 1)), de


SAETZE = ('Fuß hinten rechts', '0,3 g PLA orange · 25. Dez.', 'gedruckt am 3. März 2026', 'Bambu Lab X2D, der Zugangscode fehlt', '3 von 7', 'Der Zugangscode fehlt.', 'Liegt nicht auf der Fräse', 'Giraffe ist außerhalb von Haus', 'heute 0,18 kWh', 'Kappe Q, Kappe W')


def test_namen_bleiben():
    u = E.uebersetze
    assert u('Fuß hinten rechts') == 'Fuß hinten rechts'
    assert u('3 von 7') == '3 of 7'
    assert u('Bambu Lab X2D, der Zugangscode fehlt') == 'Bambu Lab X2D, the access code is missing'
    assert u('Der Zugangscode fehlt.') == 'The access code is missing.'
    assert u('Leuchtturm aus Alu') == 'Leuchtturm aus Alu'


def test_seite_und_push_gleich():
    if not shutil.which('node'):
        return          # (the container has none; the page's side is checked in the browser as well)
    skript = ("const fs=require('fs'),vm=require('vm');const leer=new Proxy(function(){},{get:(t,k)=>k===Symbol.toPrimitive?()=>'':leer,apply:()=>leer});"
              "const w={VIBE_EN:null,alert(){},confirm(){},prompt(){}};const c={window:w,CanvasRenderingContext2D:function(){},document:{documentElement:{nodeType:9},title:'',createTreeWalker:()=>({nextNode:()=>null})},MutationObserver:function(){this.observe=()=>{}},WeakMap,Map,Set};"
              "c.CanvasRenderingContext2D.prototype={fillText(){},strokeText(){},measureText(){}};vm.createContext(c);"
              "vm.runInContext(fs.readFileSync(process.argv[1],'utf8')+';'+fs.readFileSync(process.argv[2],'utf8'),c);console.log(JSON.stringify(JSON.parse(process.argv[3]).map(x=>w.VibeEn.t(x))))")
    r = subprocess.run(['node', '-e', skript, str(SEITE / 'vibe-en.js'), str(SEITE / 'en.js'), json.dumps(SAETZE)], capture_output=True, text=True, encoding='utf-8')
    assert r.returncode == 0, r.stderr[-400:]
    assert json.loads(r.stdout) == [E.uebersetze(s) for s in SAETZE]


if __name__ == '__main__':
    test_woerterbuch()
    test_namen_bleiben()
    test_seite_und_push_gleich()
    print('ALLES GUT')
