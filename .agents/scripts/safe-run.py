#!/usr/bin/env python3
"""safe-run.py — run ONE heavy command under a GLOBAL lock + thermal / memory / timeout guards.

Cross-platform (Linux, macOS, Windows). One global lock (POSIX: flock(2) on /tmp/aix/heavy.lock) so two heavy runs
never overlap, whoever started them.

Usage (from the workspace root; --cwd targets a repo/worktree):
  python3 .agents/scripts/safe-run.py [options] -- <command...>

Options: --cwd DIR · --max-temp C (80) · --timeout S (600) · --min-mem MB (1500) · --interval S (2) · --wait S (0)
         · --status
Verdict (last stdout line): VERDICT=OK EXIT=<n> | TEMP_ABORT <mC> | MEM_ABORT <MB> | TIMEOUT <s>
                            | LOCK_BUSY holder=<id> | BAD_CWD <dir> | INTERRUPTED
Exit codes: 0 ok · 2 bad usage/cwd · 95 interrupted · 96 lock busy · 97 timeout · 98 mem · 99 temp.
Full output goes to <tmp>/aix/safe-run.log AND to stdout.

Platform notes (stdlib only):
  * Lock: fcntl.flock (POSIX) / msvcrt.locking on `<lock>.lck` (Windows). Released by the OS when the process dies.
  * Process cleanup: own process group/session (POSIX) or process tree via `taskkill /T` (Windows); on Linux and macOS
    every process the command started also carries SAFE_RUN_ID and is reaped even after leaving the group.
  * Memory: /proc/meminfo (Linux), vm_stat (macOS), GlobalMemoryStatusEx (Windows).
  * Thermal guard: Linux only (/sys/class/thermal). Elsewhere only the timeout and memory guards apply.
  * CPU cap (half of the cores, SAFE_RUN_CPUS overrides, e.g. 0-1): Linux only (sched_setaffinity).
"""
import os
import random
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time

IS_WIN = os.name == "nt"
IS_MAC = sys.platform == "darwin"
IS_LINUX = sys.platform.startswith("linux")
if IS_WIN:
    import msvcrt
else:
    import fcntl


def cksum(data: bytes) -> int:
    """POSIX `cksum` (so the lock tag equals the one safe-run.sh computes)."""
    crc = 0
    for b in data:
        crc ^= b << 24
        for _ in range(8):
            crc = ((crc << 1) ^ 0x04C11DB7) if crc & 0x80000000 else (crc << 1)
            crc &= 0xFFFFFFFF
    n = len(data)
    while n:
        b = n & 0xFF
        n >>= 8
        crc ^= b << 24
        for _ in range(8):
            crc = ((crc << 1) ^ 0x04C11DB7) if crc & 0x80000000 else (crc << 1)
            crc &= 0xFFFFFFFF
    return (~crc) & 0xFFFFFFFF


def usage_exit():
    print("usage: safe-run.py [--cwd DIR] [--max-temp C] [--timeout S] [--min-mem MB] [--interval S] [--wait S] "
          "[--status] -- <command...>", file=sys.stderr)
    sys.exit(2)


def parse(argv):
    o = dict(cwd="", maxt=80, tmo=600, minmem=1500, interval=2, wait=0, status=False)
    i = 0
    try:
        while i < len(argv):
            a = argv[i]
            if a == "--cwd": o["cwd"] = argv[i + 1]; i += 2
            elif a == "--max-temp": o["maxt"] = int(argv[i + 1]); i += 2
            elif a == "--timeout": o["tmo"] = int(argv[i + 1]); i += 2
            elif a == "--min-mem": o["minmem"] = int(argv[i + 1]); i += 2
            elif a == "--interval": o["interval"] = float(argv[i + 1]); i += 2
            elif a == "--wait": o["wait"] = int(argv[i + 1]); i += 2
            elif a == "--status": o["status"] = True; i += 1
            elif a == "--": i += 1; break
            else: break
    except (IndexError, ValueError):
        usage_exit()
    return o, argv[i:]


# --- lock -------------------------------------------------------------------------------------------------------------
def try_lock(fh):
    try:
        if IS_WIN:
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def unlock(fh):
    try:
        if IS_WIN:
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
    except OSError:
        pass


def read_holder(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return ""


# --- memory / thermal -------------------------------------------------------------------------------------------------
def free_mem_mb():
    try:
        if IS_LINUX:
            with open("/proc/meminfo") as f:
                for line in f:
                    if line.startswith("MemAvailable"):
                        return int(line.split()[1]) // 1024
        elif IS_MAC:
            out = subprocess.run(["vm_stat"], capture_output=True, text=True, timeout=5).stdout
            page = 4096
            pages = 0
            for line in out.splitlines():
                if "page size of" in line:
                    page = int(line.split("page size of")[1].split()[0])
                elif line.split(":")[0] in ("Pages free", "Pages inactive", "Pages speculative"):
                    pages += int(line.split(":")[1].strip().rstrip("."))
            return pages * page // (1024 * 1024)
        elif IS_WIN:
            import ctypes

            class MS(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("sullAvailExtendedVirtual", ctypes.c_ulonglong)]
            ms = MS()
            ms.dwLength = ctypes.sizeof(MS)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms))
            return int(ms.ullAvailPhys // (1024 * 1024))
    except Exception:
        pass
    return 999999


def thermal_file():
    if not IS_LINUX:
        return None
    import glob
    zones = sorted(glob.glob("/sys/class/thermal/thermal_zone*/"))
    for z in zones:
        try:
            if open(z + "type").read().strip() == "x86_pkg_temp":
                return z + "temp"
        except OSError:
            pass
    for z in zones:
        if os.access(z + "temp", os.R_OK):
            return z + "temp"
    return None


def read_temp(path):
    try:
        return int(open(path).read().strip())
    except (OSError, ValueError):
        return 0


# --- reaper -----------------------------------------------------------------------------------------------------------
def marked_pids(match_exact, tag):
    """PIDs whose environment carries SAFE_RUN_ID=<exact> (match_exact) or SAFE_RUN_ID=<tag>:* (any run of this lock)."""
    pids = []
    me = os.getpid()
    if IS_LINUX:
        for d in os.listdir("/proc"):
            if not d.isdigit() or int(d) == me:
                continue
            try:
                env = open(f"/proc/{d}/environ", "rb").read().split(b"\0")
            except OSError:
                continue
            for item in env:
                if match_exact and item == f"SAFE_RUN_ID={match_exact}".encode():
                    pids.append(int(d)); break
                if not match_exact and item.startswith(f"SAFE_RUN_ID={tag}:".encode()):
                    pids.append(int(d)); break
    elif IS_MAC:
        try:
            out = subprocess.run(["ps", "-Eww", "-axo", "pid=,command="], capture_output=True, text=True, timeout=10).stdout
        except Exception:
            return pids
        needle = f"SAFE_RUN_ID={match_exact}" if match_exact else f"SAFE_RUN_ID={tag}:"
        for line in out.splitlines():
            parts = line.strip().split(None, 1)
            if len(parts) == 2 and parts[0].isdigit() and int(parts[0]) != me and needle in parts[1]:
                pids.append(int(parts[0]))
    return pids


def kill_marked(match_exact, tag):
    n = 0
    for pid in marked_pids(match_exact, tag):
        try:
            os.kill(pid, signal.SIGKILL)
            n += 1
        except OSError:
            pass
    return n


def kill_tree(proc):
    if IS_WIN:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True)
        return
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(proc.pid, sig)
        except OSError:
            return  # group already gone
        if sig == signal.SIGTERM:
            time.sleep(1)


# --- main -------------------------------------------------------------------------------------------------------------
def main():
    o, cmd = parse(sys.argv[1:])
    base = "/tmp/aix" if not IS_WIN else os.path.join(tempfile.gettempdir(), "aix")
    lock = os.environ.get("SAFE_RUN_LOCK", os.path.join(base, "heavy.lock"))
    os.makedirs(base, exist_ok=True)
    os.makedirs(os.path.dirname(lock), exist_ok=True)
    lockfile = lock + ".lck" if IS_WIN else lock  # Windows locks a byte, so the holder text lives in `lock`

    if o["status"]:
        with open(lockfile, "a+") as fh:
            if try_lock(fh):
                unlock(fh)
                print("LOCK free")
            else:
                print("LOCK busy — holder: " + read_holder(lock))
        return 0
    if not cmd:
        usage_exit()

    lh = open(lockfile, "a+")
    deadline = time.time() + o["wait"]
    while not try_lock(lh):
        if time.time() >= deadline:
            print("VERDICT=LOCK_BUSY holder=" + read_holder(lock))
            return 96
        time.sleep(0.5)

    runid = f"{os.environ.get('AIX_RUN_PID', os.getpid())}-{int(time.time())}-{random.randint(0, 32767)}"
    tag = str(cksum(lock.encode()))
    mark = f"{tag}:{runid}"
    with open(lock, "w") as f:
        f.write(f"{runid} pid={os.getpid()} at={time.strftime('%Y-%m-%dT%H:%M:%S')}\n")

    log_path = os.environ.get("SAFE_RUN_LOG", os.path.join(base, "safe-run.log"))
    state = {"proc": None, "reaped": 0}

    def reap():
        p = state["proc"]
        if p is not None:
            kill_tree(p)
        state["reaped"] = kill_marked(mark, tag)
        if state["reaped"] > 0:
            with open(log_path, "a") as lg:
                lg.write(f"{time.strftime('%H:%M:%S')} REAPED {state['reaped']} leftover process(es)\n")

    def finish(code):
        reap()
        unlock(lh)
        sys.stdout.flush()
        return code

    def on_signal(signum, frame):
        reap()
        print("VERDICT=INTERRUPTED")
        sys.stdout.flush()
        os._exit(95)

    for s in ("SIGINT", "SIGTERM", "SIGHUP"):
        if hasattr(signal, s):
            signal.signal(getattr(signal, s), on_signal)

    stale = kill_marked("", tag)
    open(log_path, "w").close()
    if stale > 0:
        line = f"{time.strftime('%H:%M:%S')} REAPED_STALE {stale} orphan(s) from an earlier run"
        print(line)
        with open(log_path, "a") as lg:
            lg.write(line + "\n")

    if o["cwd"] and not os.path.isdir(o["cwd"]):
        print(f"VERDICT=BAD_CWD {o['cwd']}")
        unlock(lh)
        return 2

    ncpu = os.cpu_count() or 2
    half = max(ncpu // 2, 1)
    cpus_spec = os.environ.get("SAFE_RUN_CPUS", f"0-{half - 1}")
    cpu_set = None
    if IS_LINUX:
        cpu_set = set()
        for part in cpus_spec.split(","):
            if "-" in part:
                a, b = part.split("-")
                cpu_set.update(range(int(a), int(b) + 1))
            elif part.strip():
                cpu_set.add(int(part))
        with open(log_path, "a") as lg:
            lg.write(f"{time.strftime('%H:%M:%S')} CPU cap: cores {cpus_spec} of {ncpu}\n")

    env = dict(os.environ, SAFE_RUN_ID=mark)
    argv = list(cmd)
    if IS_WIN:
        argv[0] = shutil.which(argv[0], path=env.get("PATH")) or argv[0]
        kw = dict(creationflags=0x00000200 | 0x00004000)  # NEW_PROCESS_GROUP | BELOW_NORMAL_PRIORITY_CLASS
    else:
        def pre():
            os.setsid()
            try:
                os.nice(10)
            except OSError:
                pass
            if cpu_set:
                try:
                    os.sched_setaffinity(0, cpu_set)
                except (AttributeError, OSError):
                    pass
        kw = dict(preexec_fn=pre)
    try:
        proc = subprocess.Popen(argv, cwd=o["cwd"] or None, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, **kw)
    except OSError as e:
        print(f"safe-run: cannot start {argv[0]}: {e}")
        print("VERDICT=OK EXIT=127")
        return finish(0)
    state["proc"] = proc

    def pump():
        with open(log_path, "ab") as lg:
            for chunk in iter(lambda: proc.stdout.read1(65536), b""):
                lg.write(chunk); lg.flush()
                sys.stdout.buffer.write(chunk); sys.stdout.buffer.flush()
    t = threading.Thread(target=pump, daemon=True)
    t.start()

    tz = thermal_file()
    maxt_mc = o["maxt"] * 1000
    over = 0
    start = time.time()
    while True:
        try:
            proc.wait(timeout=o["interval"])
            break
        except subprocess.TimeoutExpired:
            pass
        if tz:
            temp = read_temp(tz)
            if temp >= maxt_mc:
                over += 1
                with open(log_path, "a") as lg:
                    lg.write(f"{time.strftime('%H:%M:%S')} TEMP {temp}mC (ceiling {maxt_mc}) sample {over}\n")
                if over >= 2:
                    reap(); proc.wait(); t.join(2)
                    print(f"VERDICT=TEMP_ABORT {temp}mC")
                    return finish(99)
            else:
                over = 0
        mem = free_mem_mb()
        if mem < o["minmem"]:
            reap(); proc.wait(); t.join(2)
            print(f"VERDICT=MEM_ABORT {mem}MB")
            return finish(98)
        if time.time() - start >= o["tmo"]:
            reap(); proc.wait(); t.join(2)
            print(f"VERDICT=TIMEOUT {o['tmo']}s")
            return finish(97)

    t.join(5)
    rc = proc.returncode
    if rc < 0:
        rc = 128 - rc  # shell convention: killed by signal N -> 128+N
    reap()
    if state["reaped"] > 0:
        print(f"REAPED {state['reaped']} leftover process(es) after the command ended")
    if rc in (134, 137, 139):
        print(f"NOTE: EXIT={rc} = the command was killed/aborted (137 = SIGKILL, usually the kernel OOM killer; "
              "134 = abort, e.g. JS heap OOM). It FAILED.")
    print(f"VERDICT=OK EXIT={rc}")
    unlock(lh)
    return 0


if __name__ == "__main__":
    sys.exit(main())
