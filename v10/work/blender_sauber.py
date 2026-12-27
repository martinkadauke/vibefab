"""vibeFab: what Blender leaves behind on a Mac, taken away again. Runs inside Blender before and after every scene (werkstatt_schaubild.blender).
On a Mac the system's Metal keeps a folder "gpuarchiver-..." of about 1 MB for every shader Blender packs, some ninety for one picture, and nobody ever removes them: they once grew to 78 GB and filled the disk, which broke other services on the same computer. They are of no use once the picture is done.
On any other system this does nothing."""
import os
import shutil
import subprocess
import sys
import time

ALT_S = 300          # (packing one takes a second or two. Another Blender may be running there, and a job is not allowed to look which: so nothing that was touched just now. At the busiest that leaves about 1 GB)


def ordner():
    """Blender's own part of the system's cache on this Mac, or ''"""
    try:
        c = os.confstr(65538)          # (_CS_DARWIN_USER_CACHE_DIR; Python has no name for it)
    except (OSError, ValueError):
        c = None
    if not c:
        try:
            c = subprocess.run(['getconf', 'DARWIN_USER_CACHE_DIR'], capture_output=True, text=True, timeout=10).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            c = ''
    return os.path.join(c, 'org.blenderfoundation.blender', 'com.apple.gpuarchiver') if c else ''


def zuletzt(x):
    """when was it last written to: the folder, or what lies right in it"""
    with os.scandir(x.path) as l:
        return max([x.stat(follow_symlinks=False).st_mtime] + [y.stat(follow_symlinks=False).st_mtime for y in l])


def raeume(d, jetzt=None):
    """-> how many went. Only folders named gpuarchiver-..., only directly in d, never through a link"""
    n, grenze = 0, (jetzt or time.time()) - ALT_S
    if not d or os.path.islink(d) or not os.path.isdir(d):
        return 0
    with os.scandir(d) as l:
        for x in l:
            try:
                if x.name.startswith('gpuarchiver-') and x.is_dir(follow_symlinks=False) and zuletzt(x) < grenze:
                    shutil.rmtree(x.path, ignore_errors=True)
                    n += 1
            except OSError:          # (another one was quicker)
                pass
    return n


def los():
    if sys.platform != 'darwin':
        return
    try:
        n = raeume(ordner())
        print('blender_sauber: %d Ordner weggeräumt, frei %.0f GB' % (n, shutil.disk_usage(os.path.expanduser('~')).free / 1e9), flush=True)
    except Exception as e:          # (never a reason to lose a picture)
        print('blender_sauber: %s: %s' % (type(e).__name__, str(e)[:160]), flush=True)


if __name__ == '__main__':
    los()
