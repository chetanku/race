"""Settings, prompts and results on disk. Everything personal lives in one data folder (default ~/llm-race).
API keys are never written here: see keys.py."""
import csv, io, json, logging, os, pathlib, re, secrets, shutil, tempfile, threading, time, uuid
from urllib.parse import urlsplit

from .providers import ENGINES

APP = pathlib.Path(__file__).resolve().parent.parent
log = logging.getLogger("llmrace")

PROVIDERS = ("server", "openai", "anthropic", "other")
OFFICIAL = {"openai": "https://api.openai.com/v1", "anthropic": "https://api.anthropic.com"}
THEMES = ("home-spotlight", "apple-light", "graphite", "paper", "studio-blue")
MAX_LANES = 8
ATTACH_TYPES = {".csv": "csv", ".json": "json", ".py": "python", ".txt": "", ".md": ""}

DEFAULTS = {
    "version": 1,
    "general": {"title": "Race", "mode": "together", "thinking": True, "max_tokens": 8000,
                "theme": "home-spotlight", "access": "local", "access_code": ""},
    "models": [],
    "judge": {"enabled": False, "provider": "anthropic", "base_url": OFFICIAL["anthropic"], "model": "",
              "blind": True, "scores": ["Correct", "Complete", "Clear"], "instructions": ""},
}


class Invalid(ValueError):
    """Something the person typed can't be used. The message is shown to them as is."""


def new_code():
    abc = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no 0/O, 1/I/L
    s = "".join(secrets.choice(abc) for _ in range(8))
    return s[:4] + "-" + s[4:]


# ---------------------------------------------------------------- checks on what comes in
def text(d, key, label, limit, required=True):
    v = d.get(key, "")
    if not isinstance(v, str):
        raise Invalid(f"{label} must be text.")
    v = v.strip()
    if required and not v:
        raise Invalid(f"{label} is empty.")
    if len(v) > limit:
        raise Invalid(f"{label} is too long (limit {limit:,} characters).")
    return v


def number(d, key, label, lo, hi, optional=False):
    v = d.get(key)
    if v in (None, "") and optional:
        return None
    try:
        if isinstance(v, bool):
            raise ValueError
        n = int(v)
    except (TypeError, ValueError):
        raise Invalid(f"{label} must be a whole number.") from None
    if not lo <= n <= hi:
        raise Invalid(f"{label} must be between {lo:,} and {hi:,}.")
    return n


def choice(d, key, label, options):
    if d.get(key) not in options:
        raise Invalid(f"{label}: pick one of {', '.join(options)}.")
    return d[key]


def connection(d):
    """(provider, base_url) for a model or the judge. Official addresses are fixed."""
    p = choice(d, "provider", "Provider", PROVIDERS)
    if p in OFFICIAL:
        return p, OFFICIAL[p]
    url = text(d, "base_url", "Server address", 300).rstrip("/")
    try:
        parts = urlsplit(url)
        host, _ = parts.hostname, parts.port
    except ValueError:
        host = None
        parts = None
    if not parts or parts.scheme not in ("http", "https") or not host or not re.fullmatch(r"[A-Za-z0-9._~:/%\[\]-]+", url):
        raise Invalid("Server address must start with http:// or https://, for example http://127.0.0.1:8000/v1")
    if parts.username or parts.password or parts.query or parts.fragment:
        raise Invalid("Put only the address here. The key goes in the API key field.")
    return p, url


def clean_model(d):
    provider, url = connection(d)
    color = d.get("color") or "#ff5a1f"
    if not isinstance(color, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
        raise Invalid("Colour must look like #ff5a1f.")
    return {"id": d.get("id") if isinstance(d.get("id"), str) and d.get("id") else uuid.uuid4().hex[:10],
            "name": text(d, "name", "Name in the race", 60), "provider": provider, "base_url": url,
            "model": text(d, "model", "Model", 200), "color": color.lower(),
            "max_tokens": number(d, "max_tokens", "Answer length limit", 16, 200000, optional=True),
            "thinking_budget": number(d, "thinking_budget", "Thinking budget", 16, 200000, optional=True),
            "engine": choice({"engine": d.get("engine") or ""}, "engine", "Engine", ("", *ENGINES)) if provider == "server" else "",
            "server_name": text({"n": d.get("server_name") or ""}, "n", "Server name", 24, required=False) if provider in ("server", "other") else "",
            "copies": number(d, "copies", "Copies", 1, MAX_LANES, optional=True) or 1,
            "enabled": d.get("enabled", True) is not False}


def clean_general(d, old):
    out = dict(old)
    out["title"] = text(d, "title", "Title", 80)
    out["mode"] = choice(d, "mode", "Models answer", ("together", "one-by-one"))
    out["thinking"] = bool(d.get("thinking"))
    out["max_tokens"] = number(d, "max_tokens", "Answer length limit", 16, 200000)
    out["theme"] = choice(d, "theme", "Theme", THEMES)
    out["access"] = choice(d, "access", "Access", ("local", "devices"))
    if out["access"] == "devices" and not out["access_code"]:
        out["access_code"] = new_code()
    return out


def clean_judge(d):
    provider, url = connection(d)
    enabled = bool(d.get("enabled"))
    raw = d.get("scores")
    if not isinstance(raw, list) or not 1 <= len(raw) <= 5:
        raise Invalid("Use one to five scores.")
    scores = [text({"s": s}, "s", "Score name", 24) for s in raw]
    if len({s.lower() for s in scores}) != len(scores):
        raise Invalid("Two scores have the same name.")
    if "overall" in (s.lower() for s in scores):
        raise Invalid("Overall is always included, so pick another name.")
    return {"enabled": enabled, "provider": provider, "base_url": url,
            "model": text(d, "model", "Judge model", 200, required=enabled),
            "blind": d.get("blind") is not False, "scores": scores,
            "instructions": text(d, "instructions", "Instructions", 4000, required=False)}


def clean_prompt(d):
    out = {"id": d.get("id") if isinstance(d.get("id"), str) and d.get("id") else uuid.uuid4().hex[:10],
           "name": text(d, "name", "Name", 60), "text": text(d, "text", "Question", 200000),
           "custom": d.get("custom") is not False, "attachment": None, "check": None}
    a = d.get("attachment")
    if a:
        if not isinstance(a, dict):
            raise Invalid("That attachment can't be read.")
        name = pathlib.PurePath(text(a, "name", "File name", 120)).name
        if pathlib.PurePath(name).suffix.lower() not in ATTACH_TYPES:
            raise Invalid("Attach a text file: " + ", ".join(ATTACH_TYPES) + ".")
        body = a.get("text")
        if not isinstance(body, str) or not body.strip():
            raise Invalid("That file is empty.")
        if len(body) > 1_000_000 or "\x00" in body:
            raise Invalid("That file is too big or isn't plain text (limit 1 MB).")
        out["attachment"] = {"name": name, "text": body}
    if d.get("check"):
        if not out["attachment"] or not out["attachment"]["name"].lower().endswith(".csv"):
            raise Invalid("Auto-check needs an attached .csv file to run the code on.")
        out["check"] = clean_check(d["check"])
    return out


def clean_check(groups):
    if not isinstance(groups, list) or not 1 <= len(groups) <= 10:
        raise Invalid("Auto-check needs at least one line like: Priya = 196.50")
    out = []
    for g in groups:
        rows = []
        for name, want in (g.get("expect") or []):
            try:
                want = float(want)
            except (TypeError, ValueError):
                raise Invalid(f"Auto-check: '{want}' isn't a number.") from None
            if want != want or abs(want) > 1e15:
                raise Invalid("Auto-check: that number is out of range.")
            rows.append([text({"n": name}, "n", "Auto-check name", 80), want])
        if not rows or len(rows) > 100:
            raise Invalid("Each auto-check list needs between 1 and 100 lines.")
        out.append({"title": text(g, "title", "Auto-check title", 80), "expect": rows, "ordered": bool(g.get("ordered"))})
    return out


def compose(question, attachment):
    """The exact text every model receives: the question, then the attached file."""
    if not attachment:
        return question
    lang = ATTACH_TYPES[pathlib.PurePath(attachment["name"]).suffix.lower()]
    body = attachment["text"].strip("\n")
    return f"{question}\n```{lang}\n{body}\n```" if lang else f"{question}\n\n{body}"


# ---------------------------------------------------------------- files
def write_atomic(path, data):
    """Write to a temp file, then swap it in, so a crash can't leave half a file."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(data)
        for left in range(20, -1, -1):
            try:
                os.replace(tmp, path)
                break
            except PermissionError:  # Windows won't swap a file while it's being read
                if os.name != "nt" or not left:
                    raise
                time.sleep(0.05)
    except BaseException:
        pathlib.Path(tmp).unlink(missing_ok=True)
        raise


class Store:
    def __init__(self, home=None):
        self.home = pathlib.Path(home or os.environ.get("LLM_RACE_HOME") or pathlib.Path.home() / "llm-race").expanduser()
        self.results, self.logs = self.home / "results", self.home / "logs"
        for d in (self.home, self.results, self.logs):
            d.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.settings = self._load("settings.json", None)
        self.settings = self._merge(self.settings if isinstance(self.settings, dict) else {})
        lib = self._load("prompts.json", None)
        self.prompts = lib if isinstance(lib, list) else bundled()

    def _load(self, name, default):
        p = self.home / name
        if not p.exists():
            return default
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except (ValueError, OSError) as e:
            keep = p.with_name(f"{p.stem}.broken-{time.strftime('%Y%m%d-%H%M%S')}.json")
            shutil.copy2(p, keep)
            log.error("%s couldn't be read (%s). Kept a copy as %s and started fresh.", name, type(e).__name__, keep.name)
            return default

    @staticmethod
    def _merge(got):
        """Defaults plus whatever in the file is still valid, so one bad entry never stops the app."""
        s = json.loads(json.dumps(DEFAULTS))
        for part, fn in (("general", lambda d: clean_general(d, d)), ("judge", clean_judge)):
            if isinstance(got.get(part), dict):
                try:
                    s[part] = fn({**s[part], **got[part]})
                except Invalid as e:
                    log.warning("settings.json: ignored '%s' (%s)", part, e)
        for m in got.get("models") or []:
            try:
                s["models"].append(clean_model(m))
            except (Invalid, AttributeError) as e:
                log.warning("settings.json: ignored one model (%s)", e)
        return s

    def save(self):
        write_atomic(self.home / "settings.json", json.dumps(self.settings, indent=2, ensure_ascii=False))
        os.chmod(self.home / "settings.json", 0o600)

    def save_prompts(self):
        write_atomic(self.home / "prompts.json", json.dumps(self.prompts, indent=2, ensure_ascii=False))

    # models
    def put_model(self, d):
        with self.lock:
            m, models = clean_model(d), self.settings["models"]
            i = next((i for i, x in enumerate(models) if x["id"] == m["id"]), None)
            same = next((x for x in models if (x["provider"], x["base_url"]) == (m["provider"], m["base_url"])), {})
            if "engine_found" in same:
                m["engine_found"] = same["engine_found"]
            if "server_name" not in d:
                m["server_name"] = same.get("server_name", "")
            trial = models[:i] + [m] + models[i + 1:] if i is not None else models + [m]
            if sum(x["copies"] for x in trial if x["enabled"]) > MAX_LANES:
                raise Invalid(f"A race can have up to {MAX_LANES} lanes. Turn another model off first.")
            for x in trial:  # the name belongs to the server, so every model on it shows the same one
                if (x["provider"], x["base_url"]) == (m["provider"], m["base_url"]):
                    x["server_name"] = m["server_name"]
            self.settings["models"] = trial
            self.save()
            return m

    def found_engine(self, url, engine):
        """Remember what a server turned out to be. A choice made by hand still wins."""
        with self.lock:
            stale = [m for m in self.settings["models"] if m["provider"] == "server" and m["base_url"] == url and m.get("engine_found") != engine]
            for m in stale:
                m["engine_found"] = engine
            if stale:
                self.save()

    def drop_model(self, mid):
        with self.lock:
            self.settings["models"] = [m for m in self.settings["models"] if m["id"] != mid]
            self.save()

    def lanes(self):
        out = []
        for m in self.settings["models"]:
            if m["enabled"]:
                for n in range(m["copies"]):
                    out.append({**m, "lane": f"{m['id']}-{n + 1}",
                                "name": f"{m['name']} #{n + 1}" if m["copies"] > 1 else m["name"]})
        # The same model on two servers: add the server, so the scoreboard and the judge's verdict can tell them apart.
        servers = {}
        for L in out:
            servers.setdefault(L["name"], set()).add(L["server_name"])
        for L in out:
            if L["server_name"] and len(servers[L["name"]]) > 1:
                L["name"] += f" · {L['server_name']}"
        return out[:MAX_LANES]

    # prompts
    def prompt(self, pid):
        return next((p for p in self.prompts if p["id"] == pid), None)

    def put_prompt(self, d):
        with self.lock:
            p = clean_prompt(d)
            old = self.prompt(p["id"])
            if old:
                p["custom"] = old["custom"]
                self.prompts[self.prompts.index(old)] = p
            else:
                p["custom"] = True
                self.prompts.append(p)
            self.save_prompts()
            return p

    def drop_prompt(self, pid):
        with self.lock:
            self.prompts = [p for p in self.prompts if p["id"] != pid]
            self.save_prompts()

    def restore_prompts(self):
        """Bring back the prompts that came with the tool. Your own stay."""
        with self.lock:
            self.prompts = bundled() + [p for p in self.prompts if p["custom"]]
            self.save_prompts()

    # results
    def new_race(self, info):
        slug = re.sub(r"[^a-z0-9]+", "-", info["prompt_name"].lower()).strip("-")[:40] or "race"
        base = f"{time.strftime('%Y-%m-%d_%H%M%S')}_{slug}"
        for n in range(1, 100):
            folder = self.results / (base if n == 1 else f"{base}-{n}")
            try:
                folder.mkdir()
                break
            except FileExistsError:
                continue
        write_atomic(folder / "question.md", info["prompt"] + "\n")
        return folder

    def races(self):
        out = []
        for f in sorted(self.results.glob("*/race.json")):
            try:
                out.append(json.loads(f.read_text(encoding="utf-8")))
            except (ValueError, OSError):
                log.warning("Skipped an unreadable result: %s", f.parent.name)
        return out

    def run(self, rid):
        """One saved race or load test, by its folder or file name."""
        if not re.fullmatch(r"\d{4}-\d\d-\d\d_\d{6}[a-z0-9_-]*", rid or ""):
            return None
        for kind, f in (("race", self.results / rid / "race.json"), ("load", self.results / f"{rid}.json")):
            if f.is_file():
                try:
                    return {**json.loads(f.read_text(encoding="utf-8")), "run": rid, "kind": kind}
                except (ValueError, OSError):
                    log.warning("Skipped an unreadable result: %s", rid)
        return None

    def history(self):
        """Every saved run, newest first, just enough for the list."""
        names = [f.parent.name for f in self.results.glob("*/race.json")] + [f.stem for f in self.results.glob("*_load-test.json")]
        out = []
        for r in filter(None, map(self.run, sorted(names, reverse=True))):
            v, lanes = r.get("verdict") or {}, r.get("lanes") or [r]
            out.append({"run": r["run"], "kind": r["kind"], "at": r.get("at"), "title": r.get("prompt_name") or "Load test",
                        "question": (r.get("prompt") or "")[:200], "winner": v.get("winner_lane"), "judged": bool(v),
                        "lanes": [{"name": L.get("name") or L.get("lane"), "color": L.get("color"), "status": L.get("status") or "done"} for L in lanes]})
        return out

    def count(self):
        return sum(1 for _ in self.results.glob("*/race.json"))

    def export_csv(self):
        cols = ["at", "prompt", "mode", "lane", "server", "model", "status", "first_token_s", "server_first_token_s", "first_word_s", "server_first_word_s", "total_s", "server_total_s",
                "tokens_per_s", "server_tokens_per_s", "words_per_s", "tokens", "thinking_tokens", "words", "check", "judge_overall", "judge_winner", "error"]
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(cols)
        for r in self.races():
            verdict = r.get("verdict") or {}
            overall = {a.get("lane_id"): a.get("overall") for a in verdict.get("answers", [])}
            for L in r.get("lanes", []):
                t = L.get("result") or {}
                row = [r.get("at"), r.get("prompt_name"), r.get("mode"), L.get("name"), L.get("server_name"), t.get("model") or L.get("model"),
                       L.get("status"), t.get("first_token_s"), t.get("server_ttft_s"), t.get("first_word_s"), t.get("server_answer_s"),
                       t.get("total_s"), t.get("server_total_s"),
                       t.get("tokens_per_s"), t.get("server_gen_tps"), t.get("words_per_s"),
                       t.get("out_tokens") or t.get("tokens"), t.get("thinking_tokens"),
                       t.get("words"), (L.get("check") or {}).get("summary"), overall.get(L.get("lane")),
                       verdict.get("winner_lane_id") == L.get("lane") if verdict else None, L.get("error")]
                w.writerow([safe_cell(c) for c in row])
        return buf.getvalue()


def safe_cell(v):
    """Spreadsheets run cells that start with = + - @ as formulas. Quote text that does."""
    return "'" + v if isinstance(v, str) and v[:1] in "=+-@\t\r" and v else ("" if v is None else v)


def bundled():
    out = []
    for p in json.loads((APP / "prompts" / "prompts.json").read_text(encoding="utf-8")):
        if p.get("file"):
            p["attachment"] = {"name": p["file"], "text": (APP / "prompts" / p["file"]).read_text(encoding="utf-8")}
        out.append(clean_prompt({**p, "custom": False}))
    return out
