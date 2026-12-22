"""Load test: several people asking one model at the same moment."""
import secrets, time
from concurrent.futures import ThreadPoolExecutor

from . import providers
from .engine import open_chat, warm

TOPICS = ["tea", "bicycles", "rain", "libraries", "bread", "trains", "gardens", "the moon", "rivers", "chess", "honey",
          "lighthouses", "kites", "maps", "owls", "snow"]


def one(lane, client, n, max_tokens, cancel, tag):
    """One person's request. The tag comes first and is never reused, so nothing comes from the server's cache."""
    cancel.check()
    args = {"model": lane["model"], "max_tokens": max_tokens,
            "messages": [{"role": "user", "content": f"({tag}-{n}) Write one short paragraph about {TOPICS[n % len(TOPICS)]}."}]}
    t, first, last, usage, chunks = {}, None, None, None, 0
    stream, _ = open_chat(client, args, providers.thinking_args(lane, False)[0], lambda: t.update(start=time.perf_counter()))
    t0 = t["start"]
    cancel.watch(stream.response)
    for ch in stream:
        cancel.check()
        usage = getattr(ch, "usage", None) or usage
        if ch.choices and ch.choices[0].delta:
            d = ch.choices[0].delta
            more = getattr(d, "model_extra", None) or {}
            if d.content or more.get("reasoning_content") or more.get("reasoning"):
                chunks += 1
                last = time.perf_counter() - t0
                first = first if first is not None else last
    cancel.check()
    end = time.perf_counter() - t0
    tokens = getattr(usage, "completion_tokens", None)
    return {"ttft": first if first is not None else end, "last": last if last is not None else end, "tokens": tokens or chunks,
            "counted": bool(tokens)}


def run(lane, key, levels, max_tokens, emit, cancel):
    c = providers.client(lane["provider"], lane["base_url"], key)
    rows = []
    try:
        tag = secrets.token_hex(3)
        one(lane, c, 99, 16, cancel, tag)  # warm-up, so the first step doesn't pay for loading the model
        for users in levels:
            res, errs = [], []
            with ThreadPoolExecutor(users) as ex:
                list(ex.map(lambda _: warm(c, cancel), range(users)))  # one open connection each, before the clock starts
                t0 = time.perf_counter()
                for f in [ex.submit(one, lane, c, n, max_tokens, cancel, f"{tag}{users}") for n in range(users)]:
                    try:
                        res.append(f.result())
                    except Exception as e:
                        errs.append(providers.explain(e, lane["base_url"]))
            cancel.check()
            wall = time.perf_counter() - t0
            row = {"users": users, "errors": len(errs)}
            if res:
                toks = sum(r["tokens"] for r in res)
                each = [(r["tokens"] - 1) / (r["last"] - r["ttft"]) for r in res if r["tokens"] >= 10 and r["last"] - r["ttft"] >= 0.25]
                row |= {"total_tps": round(toks / wall, 1), "each_tps": round(sum(each) / len(each), 1) if each else None,
                        "counted": all(r["counted"] for r in res),
                        "ttft_avg": round(sum(r["ttft"] for r in res) / len(res), 2),
                        "ttft_max": round(max(r["ttft"] for r in res), 2), "wall_s": round(wall, 1), "tokens": toks}
            else:
                row["error"] = errs[0]
            rows.append(row)
            emit({"t": "level", **row})
    except Exception:
        cancel.check()
        raise
    finally:
        c.close()
    return rows
