"""vibeFab: starts the sealed box (kiste.py) in this very container: a program of its own, as a user of its own, for whatever is not ours: Kelvin (a program from the net) and the code the agent writes to look into the owner's files.
It used to be a second container without a network. What it could not do there it can not do here either:

  no network       a filter in the kernel (seccomp) refuses every socket that is not a local one, for the box and all it starts, for good
  no keys, no data it is another user (UID): the data folder, the keys and the shared folder are closed to it. It gets three folders: the boards (to write), the files of a project (to read), what comes of them (to write)
  no more rights   no_new_privs: nothing it starts can become more than it is
  no harm          limits for memory, files and processes

Called by docker/start.sh as root, before vibeFab itself starts and gives its own rights away:   python3 kiste_start.py <folder of the three> <uid of the box> <gid both share> <uid of vibeFab>"""
import ctypes
import os
import platform
import resource
import signal
import struct
import sys
import time

PR_SET_NO_NEW_PRIVS, PR_SET_SECCOMP, FILTER = 38, 22, 2
AF_UNIX = 1
ARCH = {'x86_64': (0xC000003E, 41, 53, (425, 426, 427)), 'aarch64': (0xC00000B7, 198, 199, (425, 426, 427))}          # (audit's name of the machine; socket, socketpair; io_uring, which could open one behind the filter's back)


def ohne_netz():
    """socket() only for local ones; everything else is refused with "not permitted" """
    m = platform.machine()
    if m not in ARCH:
        raise SystemExit('kiste: dieser Prozessor (%s) ist nicht vorgesehen' % m)
    arch, sock, paar, ring = ARCH[m]
    ld, jeq, jge, ret = 0x20, 0x15, 0x35, 0x06          # (BPF: load a word, jump if equal, jump if not below, return)
    ja, nein, weg = 0x7FFF0000, 0x00050000 | 1, 0x80000000          # (allow; EPERM; kill the process)
    z = [(ld, 0, 0, 4), (jeq, 1, 0, arch), (ret, 0, 0, weg),          # another machine's call numbers: over
         (ld, 0, 0, 0)]
    if m == 'x86_64':
        z += [(jge, 0, 1, 0x40000000), (ret, 0, 0, weg)]          # (the x32 way in)
    for n in ring:
        z += [(jeq, 0, 1, n), (ret, 0, 0, nein)]
    z += [(jeq, 1, 0, sock), (jeq, 0, 3, paar), (ld, 0, 0, 16), (jeq, 1, 0, AF_UNIX), (ret, 0, 0, nein), (ret, 0, 0, ja)]          # (its first argument: the family)
    roh = b''.join(struct.pack('HBBI', *x) for x in z)
    puffer = ctypes.create_string_buffer(roh, len(roh))

    class Prog(ctypes.Structure):
        _fields_ = [('len', ctypes.c_ushort), ('filter', ctypes.c_void_p)]
    libc = ctypes.CDLL(None, use_errno=True)
    p = Prog(len(z), ctypes.cast(puffer, ctypes.c_void_p))
    if libc.prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) or libc.prctl(PR_SET_SECCOMP, FILTER, ctypes.byref(p), 0, 0):
        raise SystemExit('kiste: der Kern nimmt den Filter nicht an: %s' % os.strerror(ctypes.get_errno()))
    import socket
    for art in (socket.AF_INET, socket.AF_INET6):          # (believed only when seen)
        try:
            socket.socket(art, socket.SOCK_STREAM).close()
        except PermissionError:
            continue
        except OSError:
            continue
        raise SystemExit('kiste: sie hätte ein Netz')
    socket.socket(socket.AF_UNIX, socket.SOCK_STREAM).close()


def ordner(basis, gid, wem):
    """the three folders, for both: they belong to vibeFab, the group they share may write (the owner's files: only read), everybody else sees nothing"""
    for n, recht in (('pcb', 0o2770), ('pcb/.kiste', 0o2770), ('kontext', 0o2750), ('kontext-aus', 0o2770)):
        o = os.path.join(basis, n)
        os.makedirs(o, exist_ok=True)
        s = os.stat(o)
        if (s.st_uid, s.st_gid, s.st_mode & 0o7777) != (wem, gid, recht):
            os.chown(o, wem, gid)
            os.chmod(o, recht)


def verschlossen(basis):
    """believed only when tried: were the owner's projects, keys or files open to it (a drive that knows no rights, say), it would not start at all"""
    oben = os.path.dirname(basis)
    for o in (os.environ.get('BOARD_WORK_DATA') or oben + '/werk', oben + '/heim', oben + '/fraesdienst', os.environ.get('VIBE_NAS') or '/mnt/documents', os.environ.get('VIBE_GEHEIM') or '/geheim'):
        try:
            os.listdir(o)
        except OSError:
            continue
        raise SystemExit('kiste: startet nicht, %s stünde ihr offen (liegt der Ordner auf einem Laufwerk ohne Benutzerrechte?)' % o)


def kind(basis, uid, gid):
    os.setgroups([])
    os.setresgid(gid, gid, gid)
    os.setresuid(uid, uid, uid)
    os.umask(0o007)
    for was, grenze in ((resource.RLIMIT_NPROC, 1024), (resource.RLIMIT_CORE, 0), (resource.RLIMIT_NOFILE, 4096)):
        resource.setrlimit(was, (grenze, grenze))
    os.closerange(3, 256)
    verschlossen(basis)
    ohne_netz()
    heim = '/tmp/kiste-%d' % uid
    os.makedirs(heim, 0o700, exist_ok=True)
    env = {k: v for k, v in os.environ.items() if k in ('TZ', 'LANG', 'PATH', 'BOARD_CAD_PYTHON', 'VIBE_KELVIN_VERSIONEN', 'CAD_WHISPER_MODEL')}
    env.update(HOME=heim, TMPDIR=heim, KISTE=basis, PYTHONUNBUFFERED='1', PYTHONDONTWRITEBYTECODE='1')
    os.chdir('/')
    os.execve(sys.executable, [sys.executable, '-B', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'kiste.py')], env)


def main(basis, uid, gid, wem):
    if os.geteuid() != 0:
        raise SystemExit('kiste: nur beim Start des Containers, als root')
    ordner(basis, gid, wem)
    signal.signal(signal.SIGTERM, lambda *_: os._exit(0))
    schnell = 0
    while True:          # (it is started again when it has died)
        t, pid = time.time(), os.fork()
        if not pid:
            try:
                kind(basis, uid, gid)
            finally:
                os._exit(1)
        os.waitpid(pid, 0)
        schnell = schnell + 1 if time.time() - t < 5 else 0
        if schnell > 5:
            raise SystemExit('kiste: startet nicht')
        time.sleep(1 + 2 * schnell)


if __name__ == '__main__':
    main(os.path.abspath(sys.argv[1]), *map(int, sys.argv[2:5]))
