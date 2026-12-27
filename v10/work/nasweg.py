"""vibeFab: a folder as it was written down once -> where it lies below the shared folder today. An order remembers the folder it was made in under the name it had on the computer that made it: \\\\server\\share\\Projects\\…
on Windows, /mnt/documents/Projects/… in the container, another path in a job on the compute server. Everything that looks into such a folder asks here (also on the compute server: no other module of ours is needed)"""
import os
import re

ORT = re.compile(r'(?:^|/)((?:Projects|CNC)/.+)$')          # (the two folders all of them lie in)


def rest(q):
    """'Projects/Shelf/fraesen/side-v2', '' when it lies somewhere else"""
    t = str(q or '').replace('\\', '/').rstrip('/')
    if not t or '..' in t.split('/'):
        return ''
    for w in (os.environ.get('VIBE_NAS'), os.environ.get('VIBEMILL_NAS'), '/mnt/documents'):
        if w and t.startswith(w.replace('\\', '/').rstrip('/') + '/'):
            return t[len(w.replace('\\', '/').rstrip('/')) + 1:]
    fern = t.startswith('//')
    if fern:
        t = t.strip('/').split('/', 1)[-1]          # (without the computer's name: it could be called anything)
    m = ORT.search(t)
    return m[1] if m else t.split('/', 1)[-1] if fern and '/' in t else ''
