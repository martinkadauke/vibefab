"""the still parts of a project's film (werkstatt_projektfilm.py): the title over the project's own photo, for every recording a strip with its name and its figures that lies over the pictures, and the last picture with the figures of all.
    python3 projektfilm_karte.py < {w, h, titel, unter, foto, aus, fakten: [lines], texte: [[title, sentence] …], namen: [[name, line, line] …]}     -> aus/titel.png, aus/ende.png (only with a photo), aus/n000.png …
Runs in the CAD environment (it has Pillow)."""
import json
import math
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

FONTS = Path(__file__).resolve().parents[2] / 'v7' / 'study' / 'fonts'
BLAU, ORANGE = (47, 109, 224), (232, 134, 42)


def schrift(name, g):
    for f in (FONTS / name, Path('/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf')):
        try:
            return ImageFont.truetype(str(f), g)
        except OSError:
            continue
    return ImageFont.load_default(g)


def fuellen(i, w, h):
    f = max(w / i.width, h / i.height)
    i = i.resize((max(w, round(i.width * f)), max(h, round(i.height * f))), Image.LANCZOS)
    x, y = (i.width - w) // 2, (i.height - h) // 2
    return i.crop((x, y, x + w, y + h))


def naeher(i):
    """a wide picture for a tall film: the empty floor left and right of the thing is cut away, so that it is not a toy in the middle. Where the thing is, its edges say: the studio round it has none. A picture that is
    full of things to its borders stays whole"""
    k = i.convert('L').resize((240, max(1, round(240 * i.height / i.width)))).filter(ImageFilter.GaussianBlur(1)).filter(ImageFilter.FIND_EDGES)
    b, h = k.size
    p = k.load()
    spalte = [sum(max(0, p[x, y] - 9) for y in range(3, h - 3)) if 2 < x < b - 3 else 0 for x in range(b)]
    grenze = max(spalte) * .05
    da = [x for x, v in enumerate(spalte) if v > grenze]
    if not da or not max(spalte):
        return i
    l, r = da[0] / b - .07, (da[-1] + 1) / b + .07
    if r - l < .46:
        m = (l + r) / 2
        l, r = m - .23, m + .23
    l, r = max(0, l), min(1, r)
    return i.crop((round(l * i.width), 0, round(r * i.width), i.height)) if r - l < .92 else i


def einpassen(i, w, h, mitte=.42):
    if h > w and i.width > i.height:
        i = naeher(i)
    """the photo as it is, nothing cut off: in a film that stands upright a lying one keeps its width, and its backdrop goes on above and below"""
    if abs(math.log((i.width / i.height) / (w / h))) < .22:
        return fuellen(i, w, h)
    f = min(w / i.width, h / i.height) * 1.12          # (a little of the backdrop at its sides may go)
    b = i.resize((round(i.width * f), round(i.height * f)), Image.LANCZOS)
    x, y = (w - b.width) // 2, round((h - b.height) * (mitte if h > w else .5))
    grund = Image.new('RGB', (w, h))
    oben, unten = (b.crop((0, q, b.width, q + 6)).resize((w, 1), Image.BOX) for q in (0, b.height - 6))          # (its own first and last rows, drawn out)
    grund.paste(oben.resize((w, max(1, y + b.height // 2))), (0, 0))
    grund.paste(unten.resize((w, max(1, h - y - b.height // 2))), (0, y + b.height // 2))
    if h <= w:
        grund = fuellen(i, w, h)
    grund = grund.filter(ImageFilter.GaussianBlur(min(w, h) / 14))
    r = max(2, round(min(b.size) * .14))
    m = Image.new('L', b.size, 0)
    m.paste(255, (r if b.width < w else 0, r, b.width - (r if b.width < w else 0), b.height - r))
    grund.paste(b, (x, y), m.filter(ImageFilter.GaussianBlur(r / 2.2)))
    return grund


def umbruch(z, text, f, breit, hoechstens=3):
    zeilen, jetzt = [], ''
    for wort in text.split():
        t = (jetzt + ' ' + wort).strip()
        if z.textlength(t, font=f) <= breit or not jetzt:
            jetzt = t
        else:
            zeilen.append(jetzt)
            jetzt = wort
    zeilen.append(jetzt)
    if len(zeilen) > hoechstens:
        zeilen = zeilen[:hoechstens]
        zeilen[-1] += ' …'
    return zeilen


def titel(d, w, h, foto):
    e = min(w, h)
    if foto:
        i = ImageEnhance.Brightness(einpassen(foto, w, h)).enhance(.9)          # (the product is what is to be seen: sharp and nearly as bright as it is)
        v = Image.new('L', (1, h))          # (darker towards the bottom, where the words stand)
        v.putdata([int(225 * max(0, (y / h - .5) / .5) ** 1.3) for y in range(h)])
        i = Image.composite(Image.new('RGB', (w, h), (10, 12, 16)), i, v.resize((w, h)))
    else:
        i = Image.new('RGB', (w, h), (17, 20, 26))
    z, rand = ImageDraw.Draw(i), round(e * .075)
    g = round(e * .115)
    while True:
        f = schrift('Gabarito-800.ttf', g)
        l = umbruch(z, d['titel'], f, w - 2 * rand)
        if g < e * .06 or len(l) <= 2 and all(z.textlength(q, font=f) <= w - 2 * rand for q in l):
            break
        g = round(g * .9)
    kg = round(e * .058)
    while kg > e * .036 and z.textlength(d.get('unter') or '', font=schrift('Roboto-500.ttf', kg)) > w - 2 * rand:
        kg -= 2
    k = schrift('Roboto-500.ttf', kg)
    y = h - rand - kg - round(e * .035) - round(len(l) * g * 1.08) if foto else round(h / 2 - len(l) * g * .6)
    z.rounded_rectangle((rand, y - round(e * .035), rand + round(e * .11), y - round(e * .035) + max(4, round(e * .009))), radius=6, fill=ORANGE)
    for q in l:
        z.text((rand, y), q, font=f, fill='white')
        y += round(g * 1.08)
    z.text((rand, y + round(e * .02)), d.get('unter') or '', font=k, fill=(214, 220, 230))
    return i


def zahlen(w, h, foto, fakten):
    """the last picture: the thing itself, and what it took"""
    i, e = einpassen(foto, w, h, .3), min(w, h)
    if not fakten:
        return i
    rand, g = round(e * .075), round(e * .062)
    z = ImageDraw.Draw(i)
    while g > e * .036 and any(z.textlength(t, font=schrift('Gabarito-800.ttf', g)) > w - 2 * rand for t in fakten):
        g -= 2
    f, hoch = schrift('Gabarito-800.ttf', g), round(g * 1.42)
    y = h - rand - hoch * len(fakten)
    v = Image.new('L', (1, h))
    ab = max(0, y - round(e * .28))
    v.putdata([int(235 * min(1, max(0, (q - ab) / max(1, (h - ab) * .55))) ** 1.1) for q in range(h)])
    i = Image.composite(Image.new('RGB', (w, h), (10, 12, 16)), i, v.resize((w, h)))
    z = ImageDraw.Draw(i)
    z.rounded_rectangle((rand, y - round(e * .035), rand + round(e * .11), y - round(e * .035) + max(4, round(e * .009))), radius=6, fill=ORANGE)
    for t in fakten:
        z.text((rand, y), t, font=f, fill='white')
        y += hoch
    return i


def name(w, h, gross, *klein):
    """the strip of a recording: its name, below it up to two lines"""
    klein = [str(k) for k in klein if k][:2]
    e = min(w, h)
    i = Image.new('RGBA', (w, h), (0, 0, 0, 0))
    z, f, k = ImageDraw.Draw(i), schrift('Gabarito-800.ttf', round(e * .05)), schrift('Roboto-500.ttf', round(e * .031))
    rand, innen = round(e * .045), round(e * .028)
    while gross and z.textlength(gross, font=f) > w - 2 * rand - 2 * innen - 12:
        gross = gross[:-2].rstrip() + '…' if not gross.endswith('…') else gross[:-2].rstrip() + '…'
    for n in range(len(klein)):
        while z.textlength(klein[n], font=k) > w - 2 * rand - 2 * innen - 12:
            klein[n] = klein[n].rstrip('…')[:-1].rstrip() + '…'
    breit = max(z.textlength(t, font=q) for t, q in ((gross, f), *((t, k) for t in klein)))
    hoch = round(e * .05 * 1.12) + round(e * .031 * 1.35) * len(klein)
    x, y = rand, h - rand - hoch - 2 * innen
    z.rounded_rectangle((x, y, x + breit + 2 * innen + round(e * .012), y + hoch + 2 * innen), radius=round(e * .022), fill=(12, 15, 20, 176))
    z.rounded_rectangle((x, y + innen, x + max(4, round(e * .007)), y + innen + hoch), radius=3, fill=(*BLAU, 255))
    z.text((x + innen + round(e * .008), y + innen - round(e * .006)), gross, font=f, fill='white')
    for n, t in enumerate(klein):
        z.text((x + innen + round(e * .008), y + innen + round(e * .05 * 1.12) + n * round(e * .031 * 1.35)), t, font=k, fill=(206, 212, 222, 255))
    return i


def text(w, h, ueber, satz):
    """a line that explains: what step this is, and one sentence; as small as it can be, it is laid into the lower right corner (where it hides least)"""
    e = min(w, h)
    k, f = schrift('Gabarito-800.ttf', round(e * .032)), schrift('Roboto-500.ttf', round(e * .043))
    breit, innen = min(w - 2 * round(e * .045), round(e * (.91 if h > w else .8))), round(e * .032)
    z = ImageDraw.Draw(Image.new('RGBA', (8, 8)))
    l = umbruch(z, satz, f, breit - 2 * innen, 5)
    b = round(max([z.textlength(q, font=f) for q in l] + [z.textlength(ueber.upper(), font=k)])) + 2 * innen
    kopf, zeile = round(e * .032 * 1.6) if ueber else 0, round(e * .043 * 1.34)
    i = Image.new('RGBA', (b, 2 * innen + kopf + zeile * len(l)), (0, 0, 0, 0))
    z = ImageDraw.Draw(i)
    z.rounded_rectangle((0, 0, i.width - 1, i.height - 1), radius=round(e * .026), fill=(12, 15, 20, 196))
    if ueber:
        z.text((innen, innen - round(e * .004)), ueber.upper(), font=k, fill=(*ORANGE, 255))
    for n, q in enumerate(l):
        z.text((innen, innen + kopf + n * zeile), q, font=f, fill='white')
    return i


def main():
    d = json.load(sys.stdin)
    w, h, aus, foto = int(d['w']), int(d['h']), Path(d['aus']), None
    if d.get('foto'):
        try:
            foto = Image.open(d['foto']).convert('RGB')
        except OSError:
            pass
    titel(d, w, h, foto).save(aus / 'titel.png')
    for n, f in enumerate((d.get('fotos') or [])[1:], 1):          # (more of them, one after the other)
        titel(d, w, h, Image.open(f).convert('RGB')).save(aus / ('titel%d.png' % n))
    if foto:
        zahlen(w, h, foto, [str(t) for t in d.get('fakten') or []][:5]).save(aus / 'ende.png')
    wo = dict(texte=[], namen=[])
    for n, (ueber, satz) in enumerate(d.get('texte') or []):
        i = text(w, h, str(ueber or ''), str(satz))
        i.save(aus / ('t%03d.png' % n))
        wo['texte'].append(i.size)
    for n, (gross, *klein) in enumerate(d['namen']):
        i = name(w, h, str(gross), *klein)
        i.save(aus / ('n%03d.png' % n))
        wo['namen'].append(i.getbbox() or (0, h, 0, h))
    print(json.dumps(wo))          # (how big they came out: werkstatt_projektfilm lays them so that none hides another)


if __name__ == '__main__':
    main()
