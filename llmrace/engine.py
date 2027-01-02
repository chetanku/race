"""Runs one lane and times it.

The stopwatch is this computer's clock. It starts when the question is sent, on a connection that is already open.
Speed is tokens after the first one, divided by the time from the first token to the last. If the server measures
itself (oMLX does), its numbers are kept next to the stopwatch's, never mixed into them."""
import time

import anthropic
import openai

from . import providers

MIN_TOKENS, MIN_SECONDS = 10, 0.25  # below this, a speed would be noise


class Run:
    def __init__(self, emit, cancel):
        self.emit, self.cancel, self.t0 = emit, cancel, time.perf_counter()
        self.first = self.any_first = self.last = None
        self.thinking = False
        self.text, self.chunks, self.cut, self.server, self.notes = [], 0, "", {}, []

    def now(self):
        return time.perf_counter() - self.t0

    def go(self):
        """The question is being sent now."""
        self.t0 = time.perf_counter()
        self.emit({"t": "go"})

    def mark_any(self):
        self.last = self.now()
        if self.any_first is None:
            self.any_first = self.last
            self.emit({"t": "token", "at": round(self.any_first, 3)})

    def think(self, s=""):
        self.mark_any()
        if not self.thinking and self.first is None:
            self.thinking = True
            self.emit({"t": "thinking", "at": round(self.now(), 3)})
        if s:
            self.emit({"t": "thought", "text": s})

    def delta(self, s):
        if not s:
            return
        self.mark_any()
        if self.first is None:
            self.first = self.now()
            self.emit({"t": "first", "at": round(self.first, 3)})
        self.text.append(s)
        self.chunks += 1
        self.emit({"t": "delta", "text": s})

    def finish(self, tokens, thinking_too, model, note=""):
        """tokens: the server's count, or None. thinking_too: that count covers the thinking we watched go by."""
        total = self.now()
        first = self.first if self.first is not None else total
        any_first = self.any_first if self.any_first is not None else first
        last = self.last if self.last is not None else total
        writing = max(last - first, 0.0)
        window = max(last - any_first, 0.0) if thinking_too else writing
        words = len("".join(self.text).split())
        tps = (tokens - 1) / window if tokens and tokens >= MIN_TOKENS and window >= MIN_SECONDS else None
        wps = (words - 1) / writing if words >= MIN_TOKENS and writing >= MIN_SECONDS else None
        own = self.server.get("server_gen_tps")
        if own and tps and window >= 2 and abs(tps - own) > 0.15 * own:
            self.notes.append(f"our stopwatch measured {tps:.1f} tokens per second")
        if not own and not tps:
            note = "this server sends no token count" if not tokens and wps else ""
        return {"t": "done", "first_word_s": round(first, 3), "first_token_s": round(any_first, 3),
                "total_s": round(total, 3), "writing_s": round(writing, 3), "words": words,
                "words_per_s": round(wps, 2) if wps else None, "tokens": tokens,
                "tokens_per_s": round(tps, 1) if tps else None, "thought_first": self.thinking,
                "model": model, "note": "; ".join(n for n in [note, *self.notes] if n),
                "empty": not "".join(self.text).strip(), "cut": self.cut, **self.server}


def warm(client, cancel):
    """Open the connection before the clock starts, so the handshake isn't counted as thinking time."""
    try:
        client.with_options(timeout=4.0).models.list()
    except Exception:
        pass  # the real request will say what's wrong
    cancel.check()


def open_chat(client, args, extra, go=lambda: None):
    """Start an OpenAI-style stream. Servers differ, so optional extras are dropped one by one if refused.
    go() is called before every try, so a refused one isn't in the measured time."""
    tries = [({"stream_options": {"include_usage": True}}, extra)]
    if extra:
        tries.append(({"stream_options": {"include_usage": True}}, {}))
    tries.append(({}, {}))
    err = None
    for opts, body in tries:
        go()
        try:
            return client.chat.completions.create(**args, **opts, stream=True, extra_body=body or None), body == extra
        except (openai.BadRequestError, openai.UnprocessableEntityError) as e:
            err = err or e
    raise err


def run_openai(lane, client, prompt, max_tokens, thinking, r):
    args = {"model": lane["model"], "messages": [{"role": "user", "content": prompt}],
            "max_completion_tokens" if lane["provider"] == "openai" else "max_tokens": max_tokens}
    extra, note = providers.thinking_args(lane, thinking)
    if note:
        r.notes.append(note)
    stream, kept = open_chat(client, args, extra, r.go)
    r.cancel.watch(stream.response)
    if not kept:
        r.notes.append("this server refused the thinking settings, so they were left out")

    usage, model, thoughts, finish = None, lane["model"], 0, None
    for chunk in stream:
        r.cancel.check()
        usage = getattr(chunk, "usage", None) or usage
        model = getattr(chunk, "model", None) or model
        if not chunk.choices:
            continue
        ch = chunk.choices[0]
        finish = ch.finish_reason or finish
        d = ch.delta
        if d is None:
            continue
        more = getattr(d, "model_extra", None) or {}
        thought = more.get("reasoning_content") or more.get("reasoning")
        if isinstance(thought, str) and thought:
            thoughts += 1
            r.think(thought)
        r.delta(d.content)
    r.cancel.check()  # a cut connection can look like a normal end

    if finish == "length":
        r.cut = f"stopped at the {max_tokens:,}-token limit" + (" while still thinking" if not r.text else "")
    elif finish is None and not r.text:
        raise RuntimeError("The server closed the connection without an answer.")

    # Some servers (oMLX) measure themselves and send it along. Their stream can arrive in bursts, so their own
    # number is the true writing speed.
    ux = (getattr(usage, "model_extra", None) or {}) if usage else {}
    det = getattr(usage, "completion_tokens_details", None) if usage else None
    hidden = (getattr(det, "reasoning_tokens", None) if det else None) or 0
    own = ux.get("generation_tokens_per_second")
    if isinstance(own, (int, float)) and own > 0:
        r.server = {"server_gen_tps": round(own, 1), "server_ttft_s": ux.get("time_to_first_token"),
                    "server_prefill_tps": ux.get("prompt_tokens_per_second"), "server_total_s": ux.get("total_time")}
        if not thoughts and not hidden:  # oMLX's first visible token counts thinking, so it only marks the answer without it
            r.server["server_answer_s"] = ux.get("time_to_first_visible_token")
    tokens = getattr(usage, "completion_tokens", None) or None
    if usage:
        r.server |= {"out_tokens": tokens, "thinking_tokens": hidden, "prompt_tokens": usage.prompt_tokens,
                     "cached_tokens": getattr(getattr(usage, "prompt_tokens_details", None), "cached_tokens", None) or 0}
    if lane["provider"] == "server" and not thinking and (thoughts or hidden or "".join(r.text[:20]).lstrip().startswith("<think>")):
        r.notes.append("thinking is off, but this model thought anyway")
    if thoughts:  # we saw the thinking arrive, so count and time all of it
        return r.finish(tokens, True, model, "speed includes the thinking")
    if tokens and hidden:  # thinking we never saw: count and time only the answer
        return r.finish(max(tokens - hidden, 0), False, model, "speed counts only the answer, not the thinking")
    return r.finish(tokens, False, model)


def run_anthropic(lane, client, prompt, max_tokens, thinking, r):
    # No fallback model here on purpose: a benchmark has to time the model that was picked.
    r.go()
    with client.messages.stream(model=lane["model"], max_tokens=max_tokens,
                                messages=[{"role": "user", "content": prompt}]) as stream:
        r.cancel.watch(stream.response)
        for ev in stream:
            r.cancel.check()
            if ev.type == "content_block_start" and ev.content_block.type == "thinking":
                r.think()
            elif ev.type == "content_block_delta" and ev.delta.type == "text_delta":
                r.delta(ev.delta.text)
        r.cancel.check()
        msg = stream.get_final_message()
    if msg.stop_reason == "refusal":
        raise RuntimeError("Claude declined to answer this question.")
    if msg.stop_reason == "max_tokens":
        r.cut = f"stopped at the {max_tokens:,}-token limit" + (" while still thinking" if not r.text else "")
    det = getattr(msg.usage, "output_tokens_details", None)
    hidden = getattr(det, "thinking_tokens", None) if det else None
    r.server = {"out_tokens": msg.usage.output_tokens, "thinking_tokens": hidden or 0, "prompt_tokens": msg.usage.input_tokens
                + (msg.usage.cache_read_input_tokens or 0) + (msg.usage.cache_creation_input_tokens or 0),
                "cached_tokens": msg.usage.cache_read_input_tokens or 0}
    if hidden:
        return r.finish(max(msg.usage.output_tokens - hidden, 0), False, msg.model, "speed counts only the answer, not the thinking")
    return r.finish(msg.usage.output_tokens, r.thinking, msg.model, "speed includes the thinking" if r.thinking else "")


def run_lane(lane, key, prompt, max_tokens, thinking, emit, cancel):
    """Returns (timings, answer). Raises Stopped, or an error that providers.explain() can describe."""
    c = providers.client(lane["provider"], lane["base_url"], key)
    r = Run(emit, cancel)
    fn = run_anthropic if lane["provider"] == "anthropic" else run_openai
    try:
        warm(c, cancel)
        done = fn(lane, c, prompt, max_tokens, thinking, r)
    except Exception:
        cancel.check()  # an error caused by our own Stop is a stop, not a failure
        raise
    finally:
        c.close()
    return done, "".join(r.text)
