"""The web server. The page, the settings and the races.

Who can do what:
  this computer  everything
  other devices  only if turned on in Settings, and only after typing the access code. They can race, not change settings.
"""
import hmac, http.cookies, ipaddress, json, logging, os, pathlib, queue, re, secrets, socket, socketserver, subprocess, sys, threading, time, uuid
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from . import __version__, check, engine, judge, keys, load, providers
from .store import APP, Invalid, clean_general, clean_judge, clean_model, compose, connection, new_code, write_atomic

log = logging.getLogger("llmrace")
WEB = APP / "web"
FILES = {"/": ("index.html", "text/html"), "/index.html": ("index.html", "text/html"), "/app.css": ("app.css", "text/css"),
         "/md.js": ("md.js", "text/javascript"), "/race.js": ("race.js", "text/javascript"),
         "/settings.js": ("settings.js", "text/javascript"), "/history.js": ("history.js", "text/javascript"), "/login.js": ("login.js", "text/javascript")}
MAX_BODY = 3_000_000
KEEP_RACES = 20


def lane_engine(lane):
    # Empty until the server has been asked, "other" if it was asked and we don't recognise it.
    asked = "engine_found" in lane and lane["provider"] == "server"
    return lane.get("engine") or lane.get("engine_found") or ("other" if asked else "")


class App:
    """Shared state behind all requests."""

    def __init__(self, store, port):
        self.store, self.port = store, port
        self.races, self.lock = {}, threading.Lock()
        self.sessions, self.tries = set(), {}
        self.server, self.rebind, self.quit = None, False, False

    def general(self):
        return self.store.settings["general"]

    def serve(self):
        """Runs until stopped. Changing who can open the page swaps the listener without a restart."""
        threading.Thread(target=self.lanes, daemon=True).start()  # find out what each server runs
        while not self.quit:
            # Other devices can connect only if the person turns that on.
            host = "0.0.0.0" if self.general()["access"] == "devices" else "127.0.0.1"  # nosec B104
            self.rebind = False
            with self.listen(host) as srv:
                srv.app = self
                self.server = srv
                srv.serve_forever(poll_interval=0.2)
            if not self.rebind:
                break

    def listen(self, host):
        for left in range(20, -1, -1):
            try:
                return Server((host, self.port), Handler)
            except OSError:  # after a swap, Windows can hold on to the port for a moment
                if not self.server or not left:
                    raise
                time.sleep(0.15)

    def restart_listener(self):
        self.rebind = True
        threading.Thread(target=lambda: (time.sleep(0.3), self.server.shutdown()), daemon=True).start()

    def stop(self):
        self.quit = True
        with self.lock:
            for r in self.races.values():
                r["cancel"].stop()
        if self.server:
            threading.Thread(target=self.server.shutdown, daemon=True).start()

    # access code
    def try_code(self, ip, code):
        now = time.time()
        with self.lock:
            recent = [t for t in self.tries.get(ip, []) if now - t < 60]
            if len(recent) >= 5 or sum(len(v) for v in self.tries.values()) > 200:
                raise Refused(429, "Too many tries. Wait a minute.")
            self.tries = {k: v for k, v in self.tries.items() if v and now - v[-1] < 60}
            self.tries[ip] = recent + [now]
        want = self.general()["access_code"]
        tidy = lambda s: re.sub(r"[^A-Z0-9]", "", str(s).upper())
        if not want or not hmac.compare_digest(tidy(code), tidy(want)):
            log.warning("Wrong access code from %s", ip)
            raise Refused(403, "That code isn't right.")
        token = secrets.token_urlsafe(32)
        with self.lock:
            self.tries.pop(ip, None)
            self.sessions.add(token)
        return token

    def lanes(self):
        """The lanes that are on. Asks any server we haven't identified yet what it is, before a clock starts."""
        for url in {L["base_url"] for L in self.store.lanes() if L["provider"] == "server" and not L.get("engine") and "engine_found" not in L}:
            try:
                self.store.found_engine(url, providers.look("server", url, keys.get("server", url), timeout=4.0)[1])
            except Exception as e:
                log.info("Couldn't tell what runs at %s: %s", url, type(e).__name__)
        return self.store.lanes()

    # races
    def new_race(self, d):
        lanes = self.lanes()
        if not lanes:
            raise Invalid("No models are turned on. Add one in Settings.")
        question = d.get("text")
        if not isinstance(question, str) or not question.strip():
            raise Invalid("Type a question first.")
        if len(question) > 200_000:
            raise Invalid("That question is too long.")
        question, saved, g = question.strip(), self.store.prompt(d.get("prompt_id")), self.general()
        attachment = saved["attachment"] if saved else None
        same = bool(saved) and question == saved["text"]
        race = {"id": uuid.uuid4().hex, "at": time.strftime("%Y-%m-%d %H:%M:%S"),
                "prompt_name": saved["name"] if same else "Own question", "prompt": compose(question, attachment),
                "mode": g["mode"], "thinking": g["thinking"], "max_tokens": g["max_tokens"], "lanes": lanes,
                "attachment": attachment, "check": saved["check"] if same else None,
                "cancel": providers.Cancel(), "lock": threading.Lock(), "out": {}, "verdict": None}
        race["folder"] = self.store.new_race(race)
        with self.lock:
            self.races[race["id"]] = race
            for old in list(self.races)[:-KEEP_RACES]:
                self.races.pop(old)["cancel"].stop()
        log.info("Race %s started: %s lane(s), prompt '%s', %s", race["folder"].name, len(lanes), race["prompt_name"], race["mode"])
        return race

    def race(self, rid):
        with self.lock:
            r = self.races.get(rid) if isinstance(rid, str) else None
        if not r:
            raise Refused(404, "That race is gone. Start a new one.")
        return r

    def save_race(self, r):
        """Writes the whole race again after each lane, so a crash never loses finished lanes."""
        with r["lock"]:
            lanes = []
            for n, L in enumerate(r["lanes"], 1):
                o = r["out"].get(L["lane"], {})
                if o.get("answer"):
                    slug = re.sub(r"[^a-z0-9]+", "-", L["name"].lower()).strip("-")[:40] or "lane"
                    write_atomic(r["folder"] / f"answer-{n}-{slug}.md", o["answer"] + "\n")
                lanes.append({"lane": L["lane"], "name": L["name"], "model": L["model"], "provider": L["provider"], "color": L["color"],
                              "server_name": L["server_name"], "max_tokens": L.get("max_tokens"), "thinking_budget": L.get("thinking_budget"), "engine": lane_engine(L),
                              "status": o.get("status", "not run"), "result": o.get("result"), "check": o.get("check"),
                              "error": o.get("error"), "answer": o.get("answer")})
            body = {k: r[k] for k in ("id", "at", "prompt_name", "prompt", "mode", "thinking", "max_tokens", "verdict")} | {"version": __version__,
                    "attachment": (r["attachment"] or {}).get("name")}
            write_atomic(r["folder"] / "race.json", json.dumps({**body, "lanes": lanes}, indent=2, ensure_ascii=False))


class Refused(Exception):
    def __init__(self, status, msg):
        super().__init__(msg)
        self.status = status


class Server(ThreadingHTTPServer):
    daemon_threads = True
    block_on_close = False
    # On Windows, "reuse address" would let another program listen on the same port.
    allow_reuse_address = os.name != "nt"

    def server_bind(self):
        if os.name == "nt":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        # Skips HTTPServer's own version, which looks up this computer's name. That can take many seconds, and we don't use it.
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]

    def handle_error(self, request, client_address):
        e = sys.exc_info()[1]
        if not isinstance(e, (ConnectionError, TimeoutError)):
            log.exception("Request failed")


class Handler(BaseHTTPRequestHandler):
    server_version, sys_version, timeout = "LLMRace", "", 120

    def log_message(self, *a):
        pass

    @property
    def app(self):
        return self.server.app

    # ---- replies
    def reply(self, code, body, ctype="application/json", extra=()):
        data = body if isinstance(body, bytes) else (json.dumps(body) if ctype == "application/json" else body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.common()
        for k, v in extra:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def common(self):
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                         "img-src 'self' data:; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")

    # ---- who is asking
    def is_local(self):
        """True only for a browser on this computer. A proxy such as `tailscale serve` also connects from 127.0.0.1, but it
        shows another host name, so it counts as another device."""
        try:
            if not ipaddress.ip_address(self.client_address[0]).is_loopback:
                return False
            host = urlsplit("//" + self.headers.get("Host", "")).hostname
        except ValueError:
            return False
        return host in ("localhost", "127.0.0.1", "::1") and not self.headers.get("X-Forwarded-For")

    def signed_in(self):
        try:
            c = http.cookies.SimpleCookie(self.headers.get("Cookie", "")).get("llmrace")
        except http.cookies.CookieError:
            return False
        with self.app.lock:
            return bool(c) and c.value in self.app.sessions

    def gate(self, admin=False):
        if self.is_local():
            return
        if self.app.general()["access"] != "devices":
            raise Refused(403, "Race is set to this computer only. Turn on 'My other devices' in Settings on the computer that runs Race.")
        if not self.signed_in():
            raise Refused(401, "Enter the access code first.")
        if admin:
            raise Refused(403, "Settings can only be changed on the computer that runs Race.")

    def body(self):
        if self.headers.get("Content-Type", "").split(";")[0].strip() != "application/json":
            raise Refused(415, "Send JSON.")
        origin = self.headers.get("Origin")
        if origin and urlsplit(origin).netloc != self.headers.get("Host"):
            raise Refused(403, "That request came from another website.")
        try:
            n = int(self.headers.get("Content-Length", ""))
        except ValueError:
            raise Refused(411, "Missing length.") from None
        if not 0 <= n <= MAX_BODY:
            raise Refused(413, "That's too big (limit 3 MB).")
        try:
            d = json.loads(self.rfile.read(n) or b"{}")
        except (ValueError, RecursionError):
            raise Refused(400, "That request isn't valid JSON.") from None
        if not isinstance(d, dict):
            raise Refused(400, "That request isn't valid.")
        return d

    # ---- routes
    def do_GET(self):
        self.handle_safely(self.get)

    def do_POST(self):
        self.handle_safely(self.post)

    def handle_safely(self, fn):
        self.streaming = False
        try:
            fn(urlsplit(self.path).path)
        except (ConnectionError, TimeoutError):
            pass
        except Refused as e:
            self.reply(e.status, {"error": str(e)})
        except (Invalid, ValueError) as e:
            self.reply(400, {"error": keys.redact(e)})
        except Exception:
            log.exception("%s %s failed", self.command, urlsplit(self.path).path)
            if not self.streaming:
                self.reply(500, {"error": "Something went wrong in Race. Details are in the log file."})

    def get(self, path):
        if path in FILES:
            name, ctype = FILES[path]
            if path in ("/", "/index.html") and not self.is_local():
                if self.app.general()["access"] != "devices":
                    self.gate()
                if not self.signed_in():
                    name = "login.html"
            return self.reply(200, (WEB / name).read_bytes(), ctype)
        if path == "/api/state":
            self.gate()
            return self.reply(200, self.state())
        if path == "/api/status":
            self.gate(admin=True)
            return self.reply(200, self.status())
        if path == "/api/history":
            self.gate(admin=True)
            return self.reply(200, {"runs": self.app.store.history()})
        if path.startswith("/api/history/"):
            self.gate(admin=True)
            run = self.app.store.run(path.rsplit("/", 1)[1])
            if not run:
                raise Refused(404, "That run isn't in your results folder any more.")
            return self.reply(200, run)
        if path in ("/api/export.csv", "/api/export.json"):
            self.gate(admin=True)
            stamp = time.strftime("%Y-%m-%d")
            if path.endswith("csv"):
                data, ctype = "\ufeff" + self.app.store.export_csv(), "text/csv"
            else:
                data, ctype = json.dumps(self.app.store.races(), indent=2, ensure_ascii=False), "text/plain"
            ext = path.rsplit(".", 1)[1]
            return self.reply(200, data, ctype, [("Content-Disposition", f'attachment; filename="race-{stamp}.{ext}"')])
        raise Refused(404, "Not found.")

    def post(self, path):
        if path == "/api/login":
            if self.app.general()["access"] != "devices":
                self.gate()
            token = self.app.try_code(self.client_address[0], self.body().get("code", ""))
            return self.reply(200, {"ok": True}, extra=[("Set-Cookie", f"llmrace={token}; HttpOnly; SameSite=Strict; Path=/; Max-Age=2592000")])
        racing = {"/api/race": self.post_race, "/api/run": self.post_run, "/api/stop": self.post_stop,
                  "/api/judge": self.post_judge, "/api/load": self.post_load}
        admin = {"/api/connect": self.post_connect, "/api/models/save": self.post_model, "/api/models/delete": self.post_model_delete,
                 "/api/models/toggle": self.post_model_toggle, "/api/keys/forget": self.post_forget,
                 "/api/prompts/save": self.post_prompt, "/api/prompts/delete": self.post_prompt_delete,
                 "/api/prompts/restore": self.post_prompt_restore, "/api/judge/save": self.post_judge_save,
                 "/api/general/save": self.post_general, "/api/access/new-code": self.post_new_code,
                 "/api/results/open": self.post_open}
        fn = racing.get(path) or admin.get(path)
        if not fn:
            raise Refused(404, "Not found.")
        self.gate(admin=path in admin)
        fn(self.body())

    # ---- what the page needs to know
    def state(self):
        s, local = self.app.store, self.is_local()
        g, j = s.settings["general"], s.settings["judge"]
        out = {"version": __version__, "admin": local, "title": g["title"], "theme": g["theme"], "mode": g["mode"],
               "thinking": g["thinking"],
               "lanes": [{k: L[k] for k in ("lane", "id", "name", "model", "color", "provider", "server_name")} | {"engine": lane_engine(L)} for L in s.lanes()],
               "model_count": len(s.settings["models"]),
               "prompts": [{"id": p["id"], "name": p["name"], "text": p["text"], "file": (p["attachment"] or {}).get("name"),
                            "check": bool(p["check"])} for p in s.prompts],
               "judge": {"enabled": j["enabled"], "model": j["model"]}}
        if local:
            has = lambda c: bool(keys.get(c["provider"], c["base_url"]))
            home = str(s.results).replace(str(pathlib.Path.home()), "~", 1)
            conns = [{"provider": p, "base_url": u, "has_key": bool(keys.get(p, u))} for p, u in self.connections()]
            out["settings"] = {"connections": conns, "general": g, "judge": {**j, "has_key": has(j)}, "judge_rules": judge.RULES, "key_store": (ks := keys.key_store()) and ks.name,
                               "models": [{**m, "has_key": has(m)} for m in s.settings["models"]], "prompts": s.prompts,
                               "results": home, "races": s.count(), "can_check": check.available(), "port": self.app.port}
        return out

    def connections(self):
        """Every place we can already reach: used by a model or the judge, or a cloud service with a saved key."""
        s = self.app.store.settings
        used = [(c["provider"], c["base_url"]) for c in [*s["models"], *([s["judge"]] if s["judge"]["model"] else [])]]
        cloud = [connection({"provider": p, "base_url": ""}) for p in ("openai", "anthropic")]
        return list(dict.fromkeys(used + [c for c in cloud if keys.get(*c)]))

    def status(self):
        """Is each model reachable right now, and what else is there? One question per server, all at the same time."""
        models, conns, engines = self.app.store.settings["models"], self.connections(), {}

        def probe(c):
            key = keys.get(*c)
            if not key and c[0] in ("openai", "anthropic"):
                return "key", None
            try:
                names, eng = providers.look(*c, key, timeout=6.0)
                if c[0] == "server":
                    self.app.store.found_engine(c[1], eng)
                engines[c] = eng
                return "ok", names
            except Exception as e:
                kind = "key" if getattr(e, "status_code", 0) in (401, 403) else "down"
                return kind, providers.explain(e, c[1])

        with ThreadPoolExecutor(8) as ex:
            res = dict(zip(conns, ex.map(probe, conns)))
        out = {}
        for m in models:
            kind, info = res[(m["provider"], m["base_url"])]
            if kind == "ok" and info and m["model"] not in info and m["provider"] in ("server", "other"):
                kind, info = "missing", "This server doesn't list that model any more."
            out[m["id"]] = {"status": kind, "detail": info if isinstance(info, str) else ""}
        found = [{"provider": p, "base_url": u, "engine": engines.get((p, u), ""), "models": info if kind == "ok" else [],
                  "error": "" if kind == "ok" else info or "It needs an API key."} for (p, u), (kind, info) in res.items()]
        return {"models": out, "found": found}

    # ---- settings
    def post_connect(self, d):
        provider, url = connection(d)
        key = keys.check(d.get("key") or "") or keys.get(provider, url)
        try:
            found, eng = providers.look(provider, url, key)
        except Exception as e:
            log.info("Connection test to %s failed: %s", url, type(e).__name__)
            msg = providers.explain(e, url)
            if getattr(e, "status_code", 0) == 404 and provider in ("server", "other") and not url.endswith("/v1"):
                msg = "Nothing there. Most servers need /v1 at the end of the address."
            raise Refused(400, msg) from None
        if provider == "server":
            self.app.store.found_engine(url, eng)
        self.reply(200, {"models": found, "engine": eng})

    def save_key(self, d, provider, url):
        if d.get("key"):
            keys.put(provider, url, d["key"], bool(d.get("remember")))

    def post_model(self, d):
        m = d.get("model") if isinstance(d.get("model"), dict) else {}
        ok = clean_model(m)
        if "server_name" not in m:
            del ok["server_name"]  # not given: keep the name this server already has
        keys.check(d.get("key"))
        saved = self.app.store.put_model(ok)
        self.save_key(d, saved["provider"], saved["base_url"])
        self.reply(200, {"id": saved["id"]})

    def post_model_toggle(self, d):
        m = next((m for m in self.app.store.settings["models"] if m["id"] == d.get("id")), None)
        if not m:
            raise Invalid("That model is gone. Reload the page.")
        self.app.store.put_model({**m, "enabled": bool(d.get("enabled"))})
        self.reply(200, {"ok": True})

    def post_model_delete(self, d):
        self.app.store.drop_model(d.get("id"))
        self.reply(200, {"ok": True})

    def post_forget(self, d):
        keys.forget(*connection(d))
        self.reply(200, {"ok": True})

    def post_prompt(self, d):
        self.reply(200, {"id": self.app.store.put_prompt(d)["id"]})

    def post_prompt_delete(self, d):
        self.app.store.drop_prompt(d.get("id"))
        self.reply(200, {"ok": True})

    def post_prompt_restore(self, d):
        self.app.store.restore_prompts()
        self.reply(200, {"ok": True})

    def post_judge_save(self, d):
        j = clean_judge(d.get("judge") if isinstance(d.get("judge"), dict) else {})
        if j["instructions"] == judge.RULES:
            j["instructions"] = ""  # the original text, so later improvements to it still arrive
        keys.check(d.get("key"))
        with self.app.store.lock:
            self.app.store.settings["judge"] = j
            self.app.store.save()
        self.save_key(d, j["provider"], j["base_url"])
        self.reply(200, {"ok": True})

    def post_general(self, d):
        s = self.app.store
        with s.lock:
            before = s.settings["general"]
            s.settings["general"] = clean_general({**before, **d, "access_code": before["access_code"]}, before)
            s.save()
        changed = before["access"] != s.settings["general"]["access"]
        self.reply(200, {"ok": True})
        if changed:
            with self.app.lock:
                self.app.sessions.clear()
            self.app.restart_listener()

    def post_new_code(self, d):
        s = self.app.store
        with s.lock:
            s.settings["general"]["access_code"] = new_code()
            s.save()
        with self.app.lock:
            self.app.sessions.clear()  # devices with the old code have to sign in again
        self.reply(200, {"code": s.settings["general"]["access_code"]})

    def post_open(self, d):
        folder = str(self.app.store.results)
        try:
            if sys.platform == "win32":
                os.startfile(folder)  # nosec B606
            else:
                subprocess.run(["/usr/bin/open" if sys.platform == "darwin" else "xdg-open", folder], check=True, timeout=10)
        except (OSError, subprocess.SubprocessError):
            raise Invalid(f"Open this folder yourself: {folder}") from None
        self.reply(200, {"ok": True})

    # ---- racing
    def post_race(self, d):
        r = self.app.new_race(d)
        self.reply(200, {"race": r["id"], "run": r["folder"].name, "lanes": [L["lane"] for L in r["lanes"]], "mode": r["mode"]})

    def stream(self, work, cancel):
        """Runs work(emit) in the background and sends its events as lines of JSON. If the browser goes away, the work is
        stopped. Returns once the work is finished or stopped."""
        q, end = queue.Queue(), object()

        def go():
            try:
                work(q.put)
            except providers.Stopped:
                q.put({"t": "stopped"})
            except Exception:
                log.exception("Background work failed")
                q.put({"t": "error", "msg": "Something went wrong in Race. Details are in the log file."})
            finally:
                q.put(end)

        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.common()
        self.end_headers()
        self.streaming = True
        threading.Thread(target=go, daemon=True).start()
        stopped_at = None
        try:
            while True:
                try:
                    ev = q.get(timeout=1)
                except queue.Empty:
                    if cancel.event.is_set():
                        stopped_at = stopped_at or time.time()
                        if time.time() - stopped_at > 3:  # the server isn't answering; let go of the page anyway
                            self.wfile.write(b'{"t": "stopped"}\n')
                            return
                    ev = {"t": "ping"}  # also notices a closed tab
                if ev is end:
                    return
                self.wfile.write((json.dumps(ev) + "\n").encode())
        except (ConnectionError, TimeoutError):
            cancel.stop()

    def post_run(self, d):
        r = self.app.race(d.get("race"))
        lane = next((L for L in r["lanes"] if L["lane"] == d.get("lane")), None)
        if not lane:
            raise Invalid("That lane isn't in this race.")
        with r["lock"]:
            if lane["lane"] in r["out"]:
                raise Invalid("That lane already ran.")
            r["out"][lane["lane"]] = {"status": "running"}

        def work(emit):
            out = r["out"][lane["lane"]]
            try:
                r["cancel"].check()
                key = keys.get(lane["provider"], lane["base_url"])
                if not key and lane["provider"] in ("openai", "anthropic"):
                    raise RuntimeError("This model needs an API key. Add it in Settings, Models.")
                done, answer = engine.run_lane(lane, key, r["prompt"], lane["max_tokens"] or r["max_tokens"], r["thinking"], emit, r["cancel"])
                out.update(status="no answer" if done["empty"] else "cut off" if done["cut"] else "done",
                           result={k: v for k, v in done.items() if k != "t"}, answer=answer)
                self.app.save_race(r)
                emit(done)
                if r["check"] and answer.strip():
                    emit({"t": "checking"})
                    out["check"] = check.run_check(answer, r["attachment"], r["check"])
                    emit({"t": "check", **out["check"]})
                log.info("%s: %s finished in %ss", r["folder"].name, lane["name"], done["total_s"])
            except providers.Stopped:
                out["status"] = "stopped"
                raise
            except Exception as e:
                msg = providers.explain(e, lane["base_url"])
                out.update(status="error", error=msg)
                log.warning("%s: %s failed: %s", r["folder"].name, lane["name"], msg)
                emit({"t": "error", "msg": msg})
            finally:
                self.app.save_race(r)

        self.stream(work, r["cancel"])

    def post_stop(self, d):
        r = self.app.race(d.get("race"))
        r["cancel"].stop()
        log.info("%s stopped", r["folder"].name)
        self.reply(200, {"ok": True})

    def post_judge(self, d):
        r, cfg = self.app.race(d.get("race")), self.app.store.settings["judge"]
        if not cfg["enabled"] or not cfg["model"]:
            raise Invalid("Set up a judge in Settings first.")
        answers = [{**L, "text": o["answer"], "check": o.get("check")} for L in r["lanes"]
                   if (o := r["out"].get(L["lane"], {})).get("status") in ("done", "cut off") and o.get("answer", "").strip()]
        if len(answers) < 2:
            raise Invalid("The judge needs at least two finished answers.")
        key = keys.get(cfg["provider"], cfg["base_url"])
        if not key and cfg["provider"] in ("openai", "anthropic"):
            raise Invalid("The judge needs an API key. Add it in Settings, Judge.")
        cancel, t0 = providers.Cancel(), time.perf_counter()

        def work(emit):
            try:
                v = judge.run(cfg, key, r["prompt"], answers, cancel)
            except providers.Stopped:
                raise
            except Exception as e:
                msg = providers.explain(e, cfg["base_url"])
                log.warning("Judge failed: %s", msg)
                return emit({"t": "error", "msg": msg})
            v["instructions"] = cfg.get("instructions") or ""
            v["took_s"] = round(time.perf_counter() - t0, 1)
            r["verdict"] = v
            self.app.save_race(r)
            log.info("%s judged by %s in %ss", r["folder"].name, v["judge_model"], v["took_s"])
            emit({"t": "verdict", **v})

        self.stream(work, cancel)

    def post_load(self, d):
        lane = next((L for L in self.app.lanes() if L["lane"] == d.get("lane")), None)
        if not lane or lane["provider"] not in ("server", "other"):
            raise Invalid("The load test is for your own servers.")
        levels = d.get("levels")
        if not isinstance(levels, list) or not 1 <= len(levels) <= 6 or not all(type(x) is int and 1 <= x <= 16 for x in levels):
            raise Invalid("Pick between 1 and 16 people.")
        cancel = providers.Cancel()

        def work(emit):
            try:
                rows = load.run(lane, keys.get(lane["provider"], lane["base_url"]), levels, 200, emit, cancel)
            except providers.Stopped:
                raise
            except Exception as e:
                return emit({"t": "error", "msg": providers.explain(e, lane["base_url"])})
            stamp = time.strftime("%Y-%m-%d_%H%M%S")
            write_atomic(self.app.store.results / f"{stamp}_load-test.json",
                         json.dumps({"at": stamp, "lane": lane["name"], "model": lane["model"], "provider": lane["provider"], "engine": lane_engine(lane),
                                     "server_name": lane["server_name"], "color": lane["color"], "version": __version__, "levels": rows}, indent=2))
            emit({"t": "done", "run": f"{stamp}_load-test"})

        self.stream(work, cancel)
