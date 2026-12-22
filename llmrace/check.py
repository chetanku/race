"""Auto-check for coding prompts: run each model's Python script on the attached CSV and compare what it prints with
the right numbers. The script was written by an AI, so it runs locked down: no network, no reading your files,
no writing outside a temp folder, no starting other programs, 10 seconds, 1 MB of output.
That lock is a macOS feature. On other systems the script is never run."""
import hashlib, os, pathlib, re, signal, subprocess, sys, tempfile, threading

SANDBOX = "/usr/bin/sandbox-exec"
NUM = re.compile(r"-?\d[\d,]*(?:\.\d+)?")
LIMIT_S, LIMIT_OUT = 10, 1_000_000


def available():
    return pathlib.Path(SANDBOX).exists()


def extract_code(answer):
    blocks = re.findall(r"```(?:python|py|python3)?[ \t]*\n(.*?)```", answer, flags=re.S | re.I)
    return max(blocks, key=len) if blocks else None


def profile(folder):
    q = lambda p: '"' + str(p).replace("\\", "\\\\").replace('"', '\\"') + '"'
    exe = os.path.realpath(sys.executable)
    # Homebrew's Python starts a second copy of itself from inside its own folder, so that one is allowed as well.
    exes = [exe, os.path.join(os.path.realpath(sys.base_prefix), "Resources/Python.app/Contents/MacOS/Python")]
    py = sorted({os.path.realpath(sys.base_prefix), os.path.realpath(sys.prefix), os.path.dirname(exe)})
    # Later rules win. Personal places are closed first, then Python itself and the temp folder are opened again.
    return "\n".join([
        "(version 1)", "(allow default)", "(deny network*)", "(deny appleevent-send)", "(deny file-write*)",
        "(deny process-exec*)", *(f"(allow process-exec* (literal {q(p)}))" for p in exes),
        '(deny file-read* (subpath "/Users") (subpath "/Volumes") (subpath "/private/var") (subpath "/private/tmp"))',
        '(allow file-read-metadata)',
        *(f"(allow file-read* (subpath {q(p)}))" for p in py),
        f"(allow file-read* file-write* (subpath {q(folder)}))",
        '(allow file-write* (literal "/dev/null"))'])


def run_sandboxed(code, folder, name, body):
    folder = folder.resolve()
    (folder / name).write_text(body, encoding="utf-8")
    (folder / "main.py").write_text(code, encoding="utf-8")
    exe = os.path.realpath(sys.executable)
    p = subprocess.Popen([SANDBOX, "-p", profile(folder), exe, "-I", "-B", "main.py", str(folder / name)],
                         cwd=folder, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         env={"PATH": "/usr/bin:/bin", "HOME": str(folder), "TMPDIR": str(folder), "LANG": "en_US.UTF-8"},
                         start_new_session=True)
    out, why = {"o": b"", "e": b""}, []

    def kill(reason):
        why.append(reason)
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            p.kill()

    def read(pipe, k):
        while chunk := pipe.read1(65536):
            out[k] += chunk
            if len(out[k]) > LIMIT_OUT:
                kill("printed too much")
                break

    readers = [threading.Thread(target=read, args=a, daemon=True) for a in ((p.stdout, "o"), (p.stderr, "e"))]
    for t in readers:
        t.start()
    try:
        p.wait(LIMIT_S)
    except subprocess.TimeoutExpired:
        kill(f"took longer than {LIMIT_S} s")
        p.wait()
    for t in readers:
        t.join(2)
    p.stdout.close(), p.stderr.close()
    err = out["e"].decode(errors="replace").strip()
    error = why[0] if why else (err.splitlines()[-1][:200] if p.returncode and err else
                                f"stopped with code {p.returncode}" if p.returncode else "")
    return out["o"].decode(errors="replace")[:20000], error.replace(str(folder), "")


def compare(stdout, groups):
    lines, out = stdout.splitlines(), []
    for g in groups:
        rows, idx = [], []
        for name, want in g["expect"]:
            got = at = None
            for i, line in enumerate(lines):
                if not re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", line, flags=re.I):
                    continue
                nums = [float(n.replace(",", "")) for n in NUM.findall(line)]
                if not nums:
                    continue
                best = min(nums, key=lambda n: abs(n - want))
                if got is None or abs(best - want) < abs(got - want):
                    got, at = best, i
            ok = got is not None and abs(got - want) < 0.005
            rows.append({"name": name, "want": want, "got": got, "ok": ok})
            idx.append(at if ok else None)
        found = [i for i in idx if i is not None]
        in_order = len(found) == len(idx) and all(a < b for a, b in zip(found, found[1:]))
        out.append({"title": g["title"], "rows": rows, "ordered": g["ordered"], "order_ok": in_order or not g["ordered"]})
    return out


def run_check(answer, attachment, groups):
    sha = hashlib.sha256(attachment["text"].encode()).hexdigest()[:12]
    base = {"ran": False, "pass": False, "file": attachment["name"], "sha": sha, "groups": [], "stdout": "", "error": ""}
    code = extract_code(answer)
    if not code:
        return {**base, "summary": "no Python code in the answer"}
    if not available():
        return {**base, "summary": "not run. For safety, this works only on a Mac for now"}
    with tempfile.TemporaryDirectory(prefix="llm-race-check-") as tmp:
        stdout, error = run_sandboxed(code, pathlib.Path(tmp), attachment["name"], attachment["text"])
    res = compare(stdout, groups)
    right, total = sum(r["ok"] for g in res for r in g["rows"]), sum(len(g["rows"]) for g in res)
    order = all(g["order_ok"] for g in res)
    summary = f"{right}/{total} numbers right" + ("" if order else ", wrong order") + (f" · {error[:80]}" if error else "")
    return {**base, "ran": True, "pass": right == total and order and not error, "summary": summary,
            "groups": res, "stdout": stdout[:4000], "error": error}
