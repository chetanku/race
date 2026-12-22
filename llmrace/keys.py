"""API keys. Kept in memory, or in the macOS Keychain if the person ticks "Remember". Never in a file, never sent
back to the browser. A key belongs to one provider + address, so changing an address can't send the old key there."""
import os, pathlib, re, subprocess, threading

SECURITY = "/usr/bin/security"
SERVICE = "llm-race-app"
ENV = {"openai": "OPENAI_API_KEY", "anthropic": "ANTHROPIC_API_KEY"}
_mem, _lock = {}, threading.Lock()


def keychain_available():
    return pathlib.Path(SECURITY).exists() and not os.environ.get("LLM_RACE_NO_KEYCHAIN")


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
    if keychain_available():
        out = subprocess.run([SECURITY, "find-generic-password", "-s", SERVICE, "-a", acc, "-w"],
                             capture_output=True, text=True, timeout=30)
        if out.returncode == 0 and out.stdout.strip():
            with _lock:
                _mem[acc] = out.stdout.strip()
            return _mem[acc]
    return os.environ.get(ENV.get(provider, ""), "") or None


def put(provider, url, key, remember):
    key, acc = check(key), account(provider, url)
    if not key:
        return
    with _lock:
        _mem[acc] = key
    if remember and keychain_available():
        # The command goes in through stdin: on the command line, other programs could see the key.
        cmd = f'add-generic-password -U -s "{SERVICE}" -a "{acc}" -w "{key}"\n'
        subprocess.run([SECURITY, "-i"], input=cmd, capture_output=True, text=True, timeout=30)
        out = subprocess.run([SECURITY, "find-generic-password", "-s", SERVICE, "-a", acc, "-w"],
                             capture_output=True, text=True, timeout=30)
        if out.stdout.strip() != key:
            raise ValueError("The Keychain didn't save the key. It still works until you stop Race.")


def forget(provider, url):
    acc = account(provider, url)
    with _lock:
        _mem.pop(acc, None)
    if keychain_available():
        subprocess.run([SECURITY, "delete-generic-password", "-s", SERVICE, "-a", acc], capture_output=True, timeout=30)


def redact(s):
    """Take keys out of any text before it's logged, saved or shown."""
    s = str(s)
    with _lock:
        known = [k for k in _mem.values() if len(k) >= 6]
    for k in known + [os.environ.get(v, "") for v in ENV.values()]:
        if k:
            s = s.replace(k, "[key]")
    return re.sub(r"\b(sk|pk|key)-[A-Za-z0-9_\-*.]{6,}", "[key]", s)
