"""vibeFab: what a material's name says. Everything that depends on it asks here: which way a part is made, with which values the mill cuts it, and what it must not cut at all.

Whatever the name does not say is asked, never guessed: unknown materials used to be taken for wood, and "V2A-Blech" would have got the feed of oak. An answer is kept (werkstoffe.json) and holds for the
same name from then on. Standard library only: the runner on the other computer never needs it, the plan says which values apply."""
import json
import re

ARTEN = dict(holz='Holz', kunststoff='Kunststoff', alu='Aluminium', messing='Messing, Kupfer')          # (what the user can choose from; everything else is no thing for this mill)

# (whole words, or the end of a compound: "Kupferbuche" is a beech, "Speiche" no oak, "Zylinder" no lime)
_HOLZ = (r'\b\w*holz(?!kohle|schraube)\w*|\b(?:stiel|trauben|rot|wei(?:ß|ss)|moor|räucher|kork|stein|sumpf|wild|alt|thermo)?-?eichen?\w*|\b\w*buchen?(?:platte|leiste|dübel|stab|rundstab|multiplex)?\b(?<!buch)|'
         r'\b(?:wal|hasel|schwarz|butter|muskat)?-?nuss(?:baum)?\b|\b\w*ahorn\w*|\b(?:thermo)?-?eschen?\w*|\b\w*birken?\w*|\b\w*kiefern?\w*|\b\w*fichten?\w*|\b(?:wei(?:ß|ss)|rot|edel|nordmann)?-?tannen?\w*|\blärchen?\w*|\blaerchen?\w*|\bdouglasien?\w*|\bkirsch(?:e|en|baum)?\b|\b(?:birn|apfel|pflaumen|oliven?|zwetschgen?)baum\b|'
         r'\bbirnen?\b|\bolive\b|\b\w*linde\b|\blinden\w+|\bpappeln?\w*|\berlen?\b|\bulmen?\b|\brüster\b|\bplatanen?\b|\bkastanien?\b|\brobinien?\w*|\bakazien?\w*|\beiben?\b|\bzirben?\w*|\barven?\b|\bzedern?\w*|\bwacholder\b|\bbuchsbaum\b|\bteak\b|\bmahagoni\b|\bmeranti\b|\bsap(?:el|ell)i\b|\bsipo\b|\bokou?m[eé]\b|'
         r'\bwenge\b|\bzebrano\b|\bpadouk\b|\bpalisander\b|\biroko\b|\bmerbau\b|\bjatoba\b|\bgarapa\b|\bhickory\b|\bpaulowni[ae]\b|\bbalsa\b|\bbambus\w*|\bbamboo\b|\bkork\b|\bcork\b|\bmdf\b|\bhdf\b|\bosb\b|\bmultiplex\w*|\bbirkenmultiplex\b|\bspan-?platte\w*|\btischler-?platte\b|\bsiebdruck-?platte\b|\bfurnier\w*|\bparkett\w*|'
         r'\bwood\w*|\bplywood\b|\bhardwood\b|\boak\b|\bwalnut\b|\bmaple\b|\bbeech\b|\bash\b|\bcherry\b|\bpine\b|\bspruce\b|\bbirch\b|\bpoplar\b|\bmahogany\b|\bcedar\b|\blimewood\b|\bbasswood\b')
_TROPEN = r'mas+[ae]r+andub|tropen|bangkirai|cumar[uú]|\bip[eé]\b|azob[eé]|bongossi|\bgarapa\b|\bjatoba\b|\bmerbau\b|\bwenge\b|\bpalisander\b|\bebenholz\b|\bpadouk\b'
_STAHL = (r'stahl|\bsteel\b|\bst ?-?(?:33|37|44|50|52|60|70)\b|\bs ?-?(?:185|235|275|355|420|460|500|690|700|960)\w*|\bc ?-?(?:10|15|22|35|45|60|75|80)[er]?\b|\bv ?[24] ?a\b|\bva\b|nirosta|inox|\b1\.[0-8]\d{3}\b|\b\d{2}cr(?:mo|ni|v)\w*|\bhss\w*|hartmetall|'
          r'\beisen\b(?!holz)|\b(?:flach|rund|winkel|guss|roh|schmiede)eisen|\biron\b|titan|verzinkt|cortens?')
_NEIN = (
    (r'\bfr-?4\b|platinen?(?:material|basis)?\b|leiterplatte|kupferkaschiert|kupfer-?kaschiert|\bpcb\b', 'Eine Leiterplatte fräst die Carvera über „Platine“, nicht über diese Planung.'),
    (r'\bcfk\b|\bgfk\b|carbon(?!at)|kohlefaser|kohlenstofffaser|glasfaser|\baramid|kevlar', 'CFK und GFK fräse ich nicht: Der Staub ist gefährlich.'),
    (r'magnesium', 'Magnesium fräse ich nicht: Die Späne können brennen.'),
    (r'\bblei\b|\blead\b|asbest|eternit|beryll|\bcube\w*', '{0} fräse ich nicht: Der Staub ist giftig.'),
    (r'\balu(?:minium)?-?bronze|\bcual|neusilber|\bnickel|\bchrom\w*|wolfram|tungsten|\bzink\b|\bzamak\b|\bzinn\b|\b\w*silber\b|\bsilver\b|\b\w*gold\b|\bplatin\b', 'Für {0} habe ich keine Schnittwerte. Aluminium und Messing gehen.'),
    (r'\b\w*glas\b|\bglass\b|keramik|\bceramic|porzellan|granit|marmor|schiefer|speckstein|\b\w*stein\b|\bstone\b|beton|\bfliesen?\b|\bziegel\b', '{0} kann die Carvera nicht fräsen.'),
    (r'gummi|\brubber\b|silikon|\bsilicone\b|\btp[ue]\b|\bleder\b|\bleather\b|\bfilz\b|\bfelt\b|schaumstoff|\b\w*karton\b|\bpappe\b|\bpapier\b|\bstoff\b|\btextil', '{0} ist zu weich zum Fräsen.'))
_ALU = r'\balu(?!t)\w*|\b\w+alu\b|\w*alumin\w*|\bduralumin\w*|\bdural\b|\bal ?(?:mg|si|cu|zn)\w*|\ben ?-?aw\b|\baw ?-?\d{4}\w*|\b(?:2007|2011|2017|2024|5005|5052|5083|5754|6005|6012|6026|6060|6061|6063|6082|7020|7022|7075)\b|\b3\.\d{4}\b|\bdibond\b'
_MESSING = r'messing|\bbrass\b|\bcu(?:zn|sn|pb)\w*|\bcw ?-?\d{3} ?[a-z]\b|\bms ?-?(?:58|60|63|90)\b|kupfer|\bcopper\b|\be-?cu\b|\bcu-?etp\b|bronze|rotguss|tombak'
_KUNST = (r'kunststoff|\bplastik\b|\bplastic\b|acryl|plexi|organisches glas|\bpmma\b|\bpom\b|delrin|\b(?:hd|ld|uhmw)?-?pe\b(?!-?seil)|\bpe-?(?:hd|ld|uhmw|x)\b|\bpp\b|\bpvc\b|forex|polycarbonat|makrolon|lexan|\bpc\b|\bpctg\b|\bptfe\b|teflon|\bpeek\b|\bpei\b|ultem|polystyrol|\bh?ips\b|\bps\b|hartschaum|styrodur|styropor|\b[xe]ps\b|'
          r'\bpetg?\b|\bpla\b|\babs\b|\basa\b|\bpa ?-?(?:6|66|12|gf|cf)?\b|nylon|polyamid|corian|mineralwerkstoff|solid surface|\bepoxid\w*|\bepoxy\b|\w*harz\b|\bresin\b|\bpolyurethan\b|\bpu-?(?:block|platte|hartschaum)\b|\bureol\b|\bmodellbau-?platte\b|\bmaschinenwachs\b')
# (says little: only when nothing else is known)
_BRETT = r'\bbrett\w*|\bbohlen?\b|\bbalken\b|\bkantel\b|\bdielen?\b'
_GLAS = r'plexi|acrylglas|organisches glas|\bpmma\b'
# (a second thing is only named beside the first: "Eiche mit Messingeinlage" is oak)
_TEILE = re.compile(r'\s*(?:[(),;/+|]|\s-\s|\s–\s|\bmit\b|\bohne\b|\bfür\b|\bfuer\b|\bauf\b|\bzum\b|\bzur\b|\bwie\b|\boder\b|\bund\b|\bstatt\b|\bwith\b|\bfor\b|\bor\b)\s*', re.I)


def _hat(muster, text):
    return re.search(muster, text, re.I)


FILAMENT = re.compile(r'(?<![a-zäöü])(?:pla|petg|pctg|abs|asa|filament)(?![a-zäöü])', re.I)          # (what it is made to look like is no material: "Wood PLA Teak", "PLA Silk Kupfer")


def _art(s):
    if FILAMENT.search(s):
        return 'kunststoff', ''
    if _hat(_TROPEN, s):
        return 'tropenholz', ''
    if _hat(_HOLZ, s) and not _hat(r'holz-?kunststoff|\bwpc\b', s):
        return 'holz', ''
    if _hat(_GLAS, s):
        return 'kunststoff', ''
    for muster, satz in _NEIN:
        if _hat(muster, s):
            return 'nein', satz.format(s.strip() or 'Das')
    if _hat(_STAHL, s):
        return 'nein', 'Stahl und Titan schafft die Carvera nicht. Aluminium oder Messing geht, sonst lass es fertigen.'
    for art, muster in (('alu', _ALU), ('messing', _MESSING), ('kunststoff', _KUNST)):
        if _hat(muster, s):
            return art, ''
    return ('holz', '') if _hat(_BRETT, s) else ('', '')


def name(material):
    """the words an answer is kept under: "Zebrastoff 12 mm (Rest)" and "zebrastoff" are the same thing"""
    s = next((q for q in _TEILE.split(str(material or '')) if q and q.strip()), '')
    return re.sub(r'\s+', ' ', re.sub(r'\b\d+(?:[.,]\d+)?\s*(?:mm|cm)?\b(?![.\w])', ' ', s)).strip().lower()[:60]


def art(material, gelernt=None):
    """-> (holz | tropenholz | alu | messing | kunststoff | nein | '' for unknown, for nein the sentence that says why)"""
    text = str(material or '')
    for s in [q for q in _TEILE.split(text) if q and q.strip()] or [text]:
        a, satz = _art(s)
        if a:
            return a, satz
    a = (gelernt or {}).get(name(text)) if name(text) else ''
    if a == 'nein':
        return 'nein', '%s kann die Carvera nicht fräsen.' % (text.split(' (')[0].strip()[:40] or 'Das')
    return (a, '') if a in ARTEN else ('', '')


# ---------------------------------------------------------------- what the user has answered
def _datei():
    import werkstatt_ablage as ABLAGE
    return ABLAGE.werkstatt('werkstoffe.json')


def gelernt():
    try:
        d = json.loads(_datei().read_text(encoding='utf-8'))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def merke(material, a):
    if a not in ARTEN and a != 'nein':
        raise ValueError('Das ist keine der Möglichkeiten.')
    n = name(material)
    if not n:
        raise ValueError('Trag erst beim Teil ein, woraus es wird.')
    d = gelernt()
    d[n] = a
    p = _datei()
    p.parent.mkdir(parents=True, exist_ok=True)
    neu = p.with_suffix('.neu')
    neu.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding='utf-8')
    neu.replace(p)


def frage(material):
    """the question for a name that says nothing -> dict(text, antworten=[[word, label]]), or None"""
    if art(material, gelernt())[0]:
        return None
    m = str(material or '').split(' (')[0].strip()
    if not name(material):
        return dict(text='Woraus soll es werden?', antworten=[], leer=True)
    return dict(text='Was für ein Material ist „%s“?' % m[:40], antworten=[*([k, v] for k, v in ARTEN.items()), ['nein', 'Etwas anderes']])
