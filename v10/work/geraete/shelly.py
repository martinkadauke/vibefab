"""Shelly sockets and relays, over their own HTTP interface in the home network (no cloud). Generation 1 (Plug S, 1PM …) and everything since (Plus, Pro, Gen3, Gen4), which speak differently. The pattern for other makers:
docs/ADD_A_DEVICE.md. Their documentation: shelly-api-docs.shelly.cloud."""
from geraete import Fehler, frag

NAME = 'Shelly'
PORTS = (80,)


def _wer(ip):
    z, d = frag(ip, '/shelly')
    return d if z == 200 and isinstance(d, dict) and 'mac' in d and ('gen' in d or 'type' in d) else None


def erkenne(ip, port):
    d = _wer(ip)
    if not d:
        return None
    neu = int(d.get('gen') or 1) > 1
    if neu:
        z, s = frag(ip, '/rpc/Shelly.GetStatus')
        kanaele = len([k for k in s if k.startswith('switch:')]) if z == 200 and isinstance(s, dict) else 0
    else:
        z, s = frag(ip, '/status')
        kanaele = len(s.get('relays') or []) if z == 200 and isinstance(s, dict) else int(d.get('num_outputs') or 0)          # (a bulb has an output, but no relay)
    return dict(name=str(d.get('name') or d.get('app') or d.get('type') or 'Shelly')[:40], modell=str(d.get('app') or d.get('type') or '')[:40], kanaele=kanaele) if kanaele else None          # (one without a relay: a thermometer, a button)


def _neu(g):
    d = _wer(g['adresse'])
    if not d:
        raise Fehler('Hier antwortet kein Shelly mehr')
    if d.get('auth_en') or d.get('auth'):
        raise Fehler('Dieser Shelly verlangt ein Passwort')
    return int(d.get('gen') or 1) > 1


def stand(g):
    k = int(g.get('kanal') or 0)
    if _neu(g):
        z, d = frag(g['adresse'], '/rpc/Switch.GetStatus?id=%d' % k)
        if z != 200 or not isinstance(d, dict):
            raise Fehler('Antwortet nicht richtig')
        return dict(an=bool(d.get('output')), leistung=d.get('apower'), heute=None)
    z, d = frag(g['adresse'], '/status')
    if z != 200 or not isinstance(d, dict) or len(d.get('relays') or []) <= k:
        raise Fehler('Antwortet nicht richtig')
    m = d.get('meters') or []
    return dict(an=bool(d['relays'][k].get('ison')), leistung=m[k].get('power') if len(m) > k else None, heute=None)


def schalte(g, an):
    k = int(g.get('kanal') or 0)
    z, d = frag(g['adresse'], '/rpc/Switch.Set?id=%d&on=%s' % (k, 'true' if an else 'false') if _neu(g) else '/relay/%d?turn=%s' % (k, 'on' if an else 'off'), zeit=5)
    if z != 200:
        raise Fehler('Der Shelly hat nicht geschaltet')
