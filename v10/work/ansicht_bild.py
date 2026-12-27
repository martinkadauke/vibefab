"""vibeFab: the user's photo and what is placed into it (werkstatt_ansicht.py). Runs in the CAD environment (PIL):

  ansicht_bild.py sieh <photo>                    -> {b, h: pixels, tx: half the width it sees at distance 1, farbe: its colour as a whole}
  ansicht_bild.py lege <photo> <picture out of Blender, see-through> <where to>"""
import json
import sys

from PIL import Image, ImageOps


def sieh(weg):
    i = ImageOps.exif_transpose(Image.open(weg))
    try:
        mm = float(Image.open(weg).getexif().get_ifd(0x8769).get(0xA405) or 0)          # (as if on 35 mm film; a phone's main camera has about 24 to 26)
    except (TypeError, ValueError, AttributeError):
        mm = 0
    lang = 18 / (mm if 10 < mm < 300 else 25)          # (half of the long side)
    k = i.convert('RGB').resize((1, 1), Image.BOX).getpixel((0, 0))
    return dict(b=i.width, h=i.height, tx=round(lang if i.width >= i.height else lang * i.width / i.height, 4), farbe='#%02x%02x%02x' % k)


def lege(foto, lage, ziel):
    f, l = ImageOps.exif_transpose(Image.open(foto)).convert('RGB'), Image.open(lage).convert('RGBA')
    if f.width < l.width:
        f = f.resize((l.width, round(f.height * l.width / f.width)), Image.LANCZOS)
    l = l.resize(f.size, Image.LANCZOS)
    f.paste(l.convert('RGB'), (0, 0), l.getchannel('A'))
    f.save(ziel, 'JPEG', quality=93)
    return {}


if __name__ == '__main__':
    print(json.dumps(dict(sieh=sieh, lege=lege)[sys.argv[1]](*sys.argv[2:])))
