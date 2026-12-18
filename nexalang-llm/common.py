"""Shared helpers: compile NexaLang programs with nexac, run them, report.

Set these to match your nexac usage (see nexalang/NEXALANG.md):
  NEXAC_BUILD      compile command, {src} = source, {out} = output binary
                   default: "nexac build {src} -o {out}"  (matches nexac's real CLI)
  NEXAC_RUN        run command for the compiled program, default: "{out}"
  NEXAC_TIMEOUT    seconds for each step (default 20)
  NEXAC_MEM_MB     memory cap for the generated program (default 1024)
  NEXAC_FSIZE_MB   max size any file the program writes (default 64)
  NEXAC_NPROC      max processes the program may spawn (default 64)
  NEXAC_MAX_OUTPUT bytes of stdout/stderr kept (default 262144)

SECURITY: this compiles and RUNS model-generated programs, so run the whole
pipeline inside a container or VM (Colab/Kaggle VMs count). On top of that,
verify() hardens every run:
  * Scrubbed environment -- the child sees only PATH/HOME/TMPDIR/LANG, never
    host secrets. It never sees ANTHROPIC_API_KEY, so generated code can't read
    the key from its environment and exfiltrate it.
  * Resource limits (CPU, address space, file size, process count) so a program
    can't fork-bomb, exhaust memory, or fill the disk within the timeout.
  * stdout/stderr go to size-capped files, so a flood of output can't balloon
    this process's memory.
  * Its own process group, killed as a whole on timeout, so no child lingers.
It does NOT block network/filesystem access -- that's what the VM is for.
"""
import os
import re
import resource
import shlex
import signal
import subprocess
import tempfile

BUILD = os.environ.get("NEXAC_BUILD", "nexac build {src} -o {out}")
RUN = os.environ.get("NEXAC_RUN", "{out}")
TIMEOUT = int(os.environ.get("NEXAC_TIMEOUT", "20"))
MEM_BYTES = int(os.environ.get("NEXAC_MEM_MB", "1024")) * 1024 * 1024
FSIZE_BYTES = int(os.environ.get("NEXAC_FSIZE_MB", "64")) * 1024 * 1024
NPROC = int(os.environ.get("NEXAC_NPROC", "64"))
MAX_OUTPUT = int(os.environ.get("NEXAC_MAX_OUTPUT", str(256 * 1024)))

SYSTEM = ("You are an expert in NexaLang, the programming language of NexaOS. "
          "Reply with one complete, compilable .nx program in a ```nx code block.")


def extract_code(text):
    m = re.findall(r"```(?:nx|nexa|nexalang)?\s*\n(.*?)```", text, re.S)
    return m[0].strip() if m else text.strip()


def _child_env(home):
    """Only what a build/run legitimately needs -- no host secrets pass through."""
    return {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),  # needed to find nexac/cc
        "HOME": home,
        "TMPDIR": home,
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
    }


def _limits(strict):
    """A preexec_fn: new process group plus rlimits. The compile step (trusted
    toolchain) gets looser limits than the run step (the generated program)."""
    def apply():
        os.setsid()

        def lim(res, soft, hard=None):
            try:
                resource.setrlimit(res, (soft, soft if hard is None else hard))
            except (ValueError, OSError):
                pass

        lim(resource.RLIMIT_FSIZE, FSIZE_BYTES)
        if strict:
            lim(resource.RLIMIT_CPU, TIMEOUT, TIMEOUT + 2)
            lim(resource.RLIMIT_AS, MEM_BYTES)
            lim(resource.RLIMIT_NPROC, NPROC)
        else:
            lim(resource.RLIMIT_CPU, TIMEOUT * 3, TIMEOUT * 3 + 2)
    return apply


def _kill_group(p):
    try:
        os.killpg(os.getpgid(p.pid), signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        p.kill()
    try:
        p.wait(timeout=5)
    except Exception:
        pass


def _read_capped(path):
    try:
        with open(path, "rb") as f:
            data = f.read(MAX_OUTPUT + 1)
    except OSError:
        return ""
    if len(data) > MAX_OUTPUT:
        data = data[:MAX_OUTPUT] + b"\n...[output truncated]"
    return data.decode(errors="replace")


def verify(code, expected=None):
    """Returns {"status": ok|compile_error|runtime_error|timeout|wrong_output, "error", "stdout"}."""
    with tempfile.TemporaryDirectory() as d:
        src, out = os.path.join(d, "main.nx"), os.path.join(d, "main.bin")
        with open(src, "w") as f:
            f.write(code)
        env = _child_env(d)
        try:
            b = subprocess.run(shlex.split(BUILD.format(src=src, out=out)), capture_output=True,
                               text=True, timeout=TIMEOUT * 3, cwd=d, env=env,
                               stdin=subprocess.DEVNULL, preexec_fn=_limits(False))
        except subprocess.TimeoutExpired:
            return {"status": "timeout", "error": "compile timeout", "stdout": ""}
        except Exception as e:
            return {"status": "compile_error", "error": str(e), "stdout": ""}
        if b.returncode != 0:
            return {"status": "compile_error", "error": (b.stderr or b.stdout)[-1500:], "stdout": ""}
        of, ef = os.path.join(d, "stdout.txt"), os.path.join(d, "stderr.txt")
        try:
            with open(of, "wb") as so, open(ef, "wb") as se:
                p = subprocess.Popen(shlex.split(RUN.format(src=src, out=out)), cwd=d, env=env,
                                     stdin=subprocess.DEVNULL, stdout=so, stderr=se,
                                     preexec_fn=_limits(True))
                try:
                    rc = p.wait(timeout=TIMEOUT)
                except subprocess.TimeoutExpired:
                    _kill_group(p)
                    return {"status": "timeout", "error": "run timeout", "stdout": _read_capped(of)}
        except Exception as e:
            return {"status": "runtime_error", "error": str(e), "stdout": ""}
        stdout, stderr = _read_capped(of), _read_capped(ef)
        if rc != 0:
            return {"status": "runtime_error", "error": stderr[-1500:], "stdout": stdout}
        if expected is not None and stdout.strip() != expected.strip():
            return {"status": "wrong_output", "error": f"expected:\n{expected}\n\ngot:\n{stdout}", "stdout": stdout}
        return {"status": "ok", "error": "", "stdout": stdout}
