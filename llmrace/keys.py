"""API keys. Kept in memory, or in the system's own password store if the person ticks "Remember": the Keychain on a Mac,
Credential Manager on Windows, the Secret Service keyring on Linux. Never in a file, never sent back to the browser.
A key belongs to one provider + address, so changing an address can't send the old key there."""
import functools, logging, os, pathlib, re, subprocess, sys, threading

log = logging.getLogger("llmrace")

SECURITY = "/usr/bin/security"
SERVICE = "llm-race-app"
ENV = {"openai": "OPENAI_API_KEY", "anthropic": "ANTHROPIC_API_KEY"}
_mem, _lock = {}, threading.Lock()


class Keychain:
    name = "Keychain"

    def get(self, acc):
        out = subprocess.run([SECURITY, "find-generic-password", "-s", SERVICE, "-a", acc, "-w"],
                             capture_output=True, text=True, timeout=30)
        return out.stdout.strip() if out.returncode == 0 else None

    def put(self, acc, key):
        # The command goes in through stdin: on the command line, other programs could see the key.
        cmd = f'add-generic-password -U -s "{SERVICE}" -a "{acc}" -w "{key}"\n'
        subprocess.run([SECURITY, "-i"], input=cmd, capture_output=True, text=True, timeout=30)

    def forget(self, acc):
        subprocess.run([SECURITY, "delete-generic-password", "-s", SERVICE, "-a", acc], capture_output=True, timeout=30)


class Keyring:
    """Windows and Linux, through the keyring package. If the store fails or the person refuses to unlock it, it's left
    alone until Race restarts, so the page doesn't keep asking."""

    def __init__(self, name, backend):
        self.name, self.backend, self.broken, self.lock = name, backend, False, threading.Lock()

    def _do(self, fn, *args):
        with self.lock:
            if self.broken:
                return None
            try:
                return fn(SERVICE, *args)
            except Exception as e:
                self.broken = True
                log.warning("%s can't be used (%s). Keys are kept only until Race stops.", self.name, type(e).__name__)
                return None

    def get(self, acc):
        return self._do(self.backend.get_password, acc)

    def put(self, acc, key):
        self._do(self.backend.set_password, acc, key)

    def forget(self, acc):
        if self.get(acc) is not None:
            self._do(self.backend.delete_password, acc)


@functools.lru_cache(1)
def _find_store():
    # The backend is named, never left to keyring to pick: some of the others keep passwords in a plain file.
    try:
        if sys.platform == "darwin":
            return Keychain() if pathlib.Path(SECURITY).exists() else None
        if sys.platform == "win32":
            from keyring.backends.Windows import WinVaultKeyring as backend
            name = "Credential Manager"
        else:
            from keyring.backends.SecretService import Keyring as backend
            name = "system keyring"
        backend.priority  # raises if this computer doesn't have it
        return Keyring(name, backend())
    except Exception as e:
        log.info("No password store on this computer (%s). Keys are kept only until Race stops.", type(e).__name__)
        return None


def key_store():
    """The password store, or None if there isn't one we can use."""
    if os.environ.get("LLM_RACE_NO_KEYCHAIN"):
        return None
    s = _find_store()
    return None if s is None or getattr(s, "broken", False) else s


def account(provider, url):
    return f"{provider} {url}"


def check(key):
    if not isinstance(key or "", str):
        raise ValueError("The key must be text.")
    key = (key or "").strip()
    if len(key) > 500 or not re.fullmatch(r"[\x21-\x7e]*", key) or re.search(r"[\"'\\]", key):
        raise ValueError("That doesn't look like an API key. Copy it again, without spaces or quotes.")
    return key


def get(provider, url):
    acc = account(provider, url)
    with _lock:
        if acc in _mem:
            return _mem[acc]
    saved = (s := key_store()) and s.get(acc)
    if saved:
        with _lock:
            _mem[acc] = saved
        return saved
    return os.environ.get(ENV.get(provider, ""), "") or None


def put(provider, url, key, remember):
    key, acc = check(key), account(provider, url)
    if not key:
        return
    with _lock:
        _mem[acc] = key
    if remember and (s := key_store()):
        s.put(acc, key)
        if s.get(acc) != key:
            raise ValueError(f"The {s.name} didn't save the key. It still works until you stop Race.")


def forget(provider, url):
    acc = account(provider, url)
    with _lock:
        _mem.pop(acc, None)
    if s := key_store():
        s.forget(acc)


def redact(s):
    """Take keys out of any text before it's logged, saved or shown."""
    s = str(s)
    with _lock:
        known = [k for k in _mem.values() if len(k) >= 6]
    for k in known + [os.environ.get(v, "") for v in ENV.values()]:
        if k:
            s = s.replace(k, "[key]")
    return re.sub(r"\b(sk|pk|key)-[A-Za-z0-9_\-*.]{6,}", "[key]", s)
