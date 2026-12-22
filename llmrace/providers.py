"""Talking to model servers: one client per request, clear error messages, model lists, and a Stop that works."""
import re, socket, threading

import anthropic
import openai

from . import keys

LABEL = {"server": "Your server", "openai": "OpenAI", "anthropic": "Anthropic", "other": "Other"}


class Stopped(Exception):
    pass


class Cancel:
    """Stop button. Cuts the network connection, so the model server stops writing too."""

    def __init__(self):
        self.event, self._responses, self._lock = threading.Event(), [], threading.Lock()

    def watch(self, response):
        with self._lock:
            self._responses.append(response)
        if self.event.is_set():
            self.stop()

    def stop(self):
        self.event.set()
        with self._lock:
            responses, self._responses = self._responses, []
        for r in responses:
            try:  # shutdown wakes a read that is waiting in another thread; close alone may not
                r.extensions["network_stream"].get_extra_info("socket").shutdown(socket.SHUT_RDWR)
            except Exception:
                pass

    def check(self):
        if self.event.is_set():
            raise Stopped()


def client(provider, url, key, timeout=900.0):
    # No automatic retries: a silent second try would end up inside the measured time.
    if provider == "anthropic":
        return anthropic.Anthropic(api_key=key or "none", base_url=url, timeout=timeout, max_retries=0)
    return openai.OpenAI(api_key=key or "none", base_url=url, timeout=timeout, max_retries=0)


def explain(e, url=""):
    """One plain sentence about what went wrong. Keys are removed."""
    is_ = lambda name: isinstance(e, (getattr(openai, name), getattr(anthropic, name)))
    detail = getattr(e, "body", None)
    if isinstance(detail, dict):
        inner = detail.get("error", detail)
        detail = inner.get("message") if isinstance(inner, dict) else inner
    detail = str(detail or getattr(e, "message", "") or e).strip()
    detail = re.sub(r"\s+", " ", detail)[:240]
    if is_("APITimeoutError"):
        msg = f"No answer from {url or 'the server'} in time."
    elif is_("APIConnectionError"):
        msg = f"Can't reach {url or 'the server'}. Check the address and that the server is running."
    elif is_("AuthenticationError"):
        msg = "The API key was refused. Check it in Settings."
    elif is_("PermissionDeniedError"):
        msg = f"This key isn't allowed to do that. {detail}"
    elif is_("NotFoundError"):
        msg = f"Not found. Check the model name and server address in Settings. {detail}"
    elif is_("RateLimitError"):
        msg = f"The provider says too many requests, or no credit left. {detail}"
    elif is_("InternalServerError"):
        msg = f"The model server had a problem of its own. {detail}"
    elif is_("APIStatusError"):
        msg = f"The server refused the request. {detail}"
    elif isinstance(e, (RuntimeError, ValueError)):
        msg = str(e)[:300]
    else:
        msg = f"{type(e).__name__}: {detail}"
    return keys.redact(msg)


NOT_CHAT = re.compile(r"embed|whisper|tts|dall-e|moderation|image|audio|realtime|transcribe|sora|rerank", re.I)


def models(provider, url, key, timeout=8.0):
    c = client(provider, url, key, timeout)
    if provider == "anthropic":
        return [m.id for m in c.models.list(limit=100).data]
    ids = sorted({m.id for m in c.models.list().data})
    return [i for i in ids if not NOT_CHAT.search(i)] or ids
