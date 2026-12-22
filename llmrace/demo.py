"""A pretend model server for `--demo` and the tests. Two models answer canned text at different speeds and a third one
judges. Nothing leaves this computer and no key is needed."""
import json, re, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

GOOD = '''Here is the script:

```python
import csv, sys
from collections import defaultdict

people, kinds = defaultdict(float), defaultdict(float)
with open(sys.argv[1], newline="") as f:
    for row in csv.DictReader(f):
        try:
            amount = float(row["amount"])
        except (TypeError, ValueError):
            continue
        people[row["person"]] += amount
        kinds[row["category"]] += amount

for title, totals in (("Per person", people), ("Per category", kinds)):
    print(title)
    for name, total in sorted(totals.items(), key=lambda x: -x[1]):
        print(f"  {name}: {total:.2f}")
```

Rows without a valid amount are skipped.'''
BAD = GOOD.replace("sorted(totals.items(), key=lambda x: -x[1])", "sorted(totals.items())")
PLAIN = ("This is the **demo**, so the answer is canned. A real model would answer your question here.\n\n"
         "- The timings above are really measured\n- The models are pretend\n\nAdd your own model in Settings to run a real race.")


def verdict(body):
    user = body["messages"][-1]["content"]
    letters = sorted(set(re.findall(r"^--- Answer ([A-H])", user, flags=re.M)))
    fmt = body.get("response_format") or {}
    sch = fmt.get("json_schema", {}).get("schema") or json.loads(body["messages"][0]["content"].split("Schema:\n", 1)[1])
    n = [k for k in sch["properties"]["answers"]["items"]["properties"] if k.startswith("score_")]
    best = next((L for L in letters if f"Answer {L}: 7/7 numbers right\n" in user), letters[0])
    rows = [{"label": L, **{k: 9 if L == best else 6 for k in n}, "overall": 9 if L == best else 6,
             "strengths": "Easy to follow.", "problems": "none" if L == best else "Less complete."} for L in letters]
    return json.dumps({"answers": rows, "winner": best, "verdict": f"Answer {best} is the stronger one (demo verdict).",
                       "why_winner": [f"Answer {best} does what was asked.", "The other one leaves something out."]})


class Fake(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, obj):
        data = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def ok_key(self):
        want = self.server.key
        if want and self.headers.get("Authorization") != f"Bearer {want}":
            self.send(401, {"error": {"message": f"Incorrect API key: {self.headers.get('Authorization', '')[7:]}"}})
            return False
        return True

    def do_GET(self):
        if self.path == "/" and self.server.signed == "library":
            self.send_response(200)
            self.end_headers()
            return self.wfile.write(b"Ollama is running")
        if self.path != "/v1/models":
            return self.send(404, {"error": {"message": "not found"}})
        if self.ok_key():
            self.send(200, {"object": "list", "data": [{"id": m, "object": "model", "created": 0, "owned_by": self.server.signed}
                                                       for m in ("demo-quick", "demo-thinker", "demo-judge")]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.seen.append(body)
        if not self.ok_key():
            return
        model, user = body["model"], body["messages"][-1]["content"]
        if model not in ("demo-quick", "demo-thinker", "demo-judge"):
            return self.send(404, {"error": {"message": f"model {model} not found"}})
        if self.server.strict and set(body) & {"enable_thinking", "thinking_budget", "reasoning_effort", "chat_template_kwargs", "stream_options", "response_format"}:
            return self.send(400, {"error": {"message": "unknown field"}})
        pace = self.server.pace
        off = {"ollama": body.get("reasoning_effort") == "none", "library": body.get("reasoning_effort") == "none",
               "vllm": (body.get("chat_template_kwargs") or {}).get("enable_thinking") is False, "stubborn": False}  # each engine only knows its own way
        think = model == "demo-thinker" and not off.get(self.server.signed, body.get("enable_thinking") is False)
        answer = verdict(body) if model == "demo-judge" else (GOOD if model == "demo-quick" else BAD) if "expenses.csv" in user else PLAIN
        parts = re.findall(r"\S+\s*|\s+", answer)
        limit = body.get("max_tokens", 9999)
        cut, parts = len(parts) > limit, parts[:limit]
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()

        def ev(delta, finish=None, **more):
            c = {"id": "x", "object": "chat.completion.chunk", "created": 0, "model": model,
                 "choices": [{"index": 0, "delta": delta, "finish_reason": finish}], **more}
            self.wfile.write(f"data: {json.dumps(c)}\n\n".encode())
            self.wfile.flush()

        try:
            time.sleep(0.15 * pace)
            thoughts = "Let me think about what is being asked before I answer. ".split(" ") * 3 if think else []
            for w in thoughts:
                ev({"reasoning_content": w + " "})
                time.sleep(0.03 * pace)
            t = time.perf_counter()
            for w in parts:
                ev({"content": w})
                time.sleep((0.02 if model == "demo-quick" else 0.035) * pace)
            ev({}, "length" if cut else "stop")
            if "stream_options" in body:
                n = len(parts) + len(thoughts)
                u = {"prompt_tokens": len(user) // 4, "completion_tokens": n, "total_tokens": n + len(user) // 4,
                     "completion_tokens_details": {"reasoning_tokens": len(thoughts)}}
                self.wfile.write(("data: " + json.dumps({"id": "x", "object": "chat.completion.chunk", "created": 0, "model": model,
                                                         "choices": [], "usage": u}) + "\n\n").encode())
            self.wfile.write(b"data: [DONE]\n\n")
        except ConnectionError:
            self.server.dropped += 1


def start(key=None, pace=1.0, strict=False, signed="omlx"):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
    srv.daemon_threads = True
    srv.key, srv.pace, srv.strict, srv.seen, srv.dropped, srv.signed = key, pace, strict, [], 0, signed
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}/v1"


def seed(store, url):
    store.settings["general"]["title"] = "Race demo"
    base = {"provider": "server", "base_url": url}
    store.put_model({**base, "name": "Quick", "model": "demo-quick", "color": "#ff5a1f"})
    store.put_model({**base, "name": "Thinker", "model": "demo-thinker", "color": "#0071e3"})
    store.settings["judge"].update(base, enabled=True, model="demo-judge")
    store.save()
