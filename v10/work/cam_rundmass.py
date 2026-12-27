"""vibeFab: what fits on the 4th axis of the Carvera Air. One place for these numbers: cam_rund.py computes with them on the compute server, and whoever plans, judges or explains on this one (werkstatt_plan, werkstatt_wege, werkstatt_mcp)
reads them here. The planner once had a sentence of its own, a fixed length in metal. That was how far the edge of one bit reached in cam_rund, not what the mill can do, and a part came out too high.
Needs nothing but Python."""
import math

VORN = 2.0          # (mm) of the bar in front of the part
RINGS = 1.5          # of the bar round the part at least: it never sits quite true
SCHLAG = .5          # so far the bar may stand out further than measured: it runs out of true, or is thicker somewhere. On a board the probe finds the top, here nothing does
STANGEN = dict(holz=(), kunststoff=(8, 10, 12, 15, 20, 25, 30, 35, 40, 50), alu=(6, 8, 10, 12, 15, 16, 18, 20, 25, 30, 35, 40, 45, 50), messing=(6, 8, 10, 12, 14, 15, 16, 18, 20, 25, 30, 35, 40, 50))          # what one can buy, square or round (wood is sawn by the user)
NASE = 11.5          # the bit's middle keeps so far from the jaws (spindle nose, tried on two jobs)
BACKEN = 10.0          # so deep it sits in the chuck at best (the sword's 21 mm tenon did). The files do not mind: X0 is the free end
BACKEN_DICK = (45.0, 4.5)          # but a block this wide only so deep, up to the step of the jaws (50 mm)
UNTER = 1.0          # so far under the axis each side clears
HOCH = 4.5          # so far over the bar's highest edge it turns
HOCH_KNAPP = 3.5          # and at least so far: a block turned 4.6 mm under the bit
HOCH_MAX = 40.0          # a job turned at 40: nothing higher has been tried
FUTTER = (6.0, 50.5)          # what the chuck takes, across
STANGE = 50.0          # and what one buys for it: a block sold as 50 measures a tenth or two more
FREI = 185.0          # the module has about 200 mm of room in front of its chuck
RILLE = 5.7          # between part and chuck: the neck, as wide as the bit and a little
RILLE_DICK = 11.1          # beside a thick stump the spindle's nose has to fit in as well


def ecke(b, rund):
    """from the axis to the bar's outermost edge, with what it may stand out"""
    d = b + 2 * SCHLAG
    return d / 2 if rund else math.hypot(d, d) / 2


def dreht(b, rund):
    """the height it turns at, or None: too thick"""
    e = ecke(b, rund)
    return None if e + HOCH_KNAPP > HOCH_MAX or b > FUTTER[1] + .01 else round(min(e + HOCH, HOCH_MAX), 1)


def griff(b):
    return BACKEN_DICK[1] if b >= BACKEN_DICK[0] else BACKEN


def dick(b):
    """the thickest part out of a bar this thick"""
    return b - 2 * RINGS


def lang(l, b):
    """the longest part out of a bar this long"""
    return min(l - griff(b), FREI) - VORN - NASE - (RILLE_DICK if b > 47 else RILLE) + 1.6


DICK_MAX = dick(STANGE)
LANG_MAX = 160.0
