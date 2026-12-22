# /// script
# requires-python = ">=3.12"
# dependencies = ["anthropic", "openai", "keyring; sys_platform != 'darwin'"]
# ///
"""Race. Start it with ./start.sh (start.bat on Windows), or:  uv run --script race.py
Everything else is set up in the browser, under Settings."""
import argparse, logging, logging.handlers, os, signal, socket, sys, tempfile, threading, webbrowser

from llmrace import __version__, demo, keys, server
from llmrace.store import Store

START = "start.bat" if os.name == "nt" else "./start.sh"


class Redacted(logging.Formatter):
    def format(self, record):
        return keys.redact(super().format(record))


def set_up_log(folder):
    h = logging.handlers.RotatingFileHandler(folder / "llm-race.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    h.setFormatter(Redacted("%(asctime)s %(levelname)s %(message)s"))
    logger = logging.getLogger("llmrace")
    logger.setLevel(logging.INFO)
    logger.addHandler(h)
    logger.propagate = False


def main():
    ap = argparse.ArgumentParser(description="Race AI models against each other in your browser.")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--demo", action="store_true", help="try it with pretend models; nothing is saved")
    ap.add_argument("--no-browser", action="store_true", help="don't open the page by itself")
    ap.add_argument("--version", action="version", version=f"Race {__version__}")
    a = ap.parse_args()
    if not 1 <= a.port <= 65535:
        sys.exit("The port must be between 1 and 65535.")

    temp = tempfile.TemporaryDirectory(prefix="llm-race-demo-") if a.demo else None
    if temp:
        os.environ["LLM_RACE_NO_KEYCHAIN"] = "1"
    try:
        store = Store(temp.name if temp else None)
        set_up_log(store.logs)
    except OSError as e:
        sys.exit(f"Can't use the data folder: {e}. Set LLM_RACE_HOME to a folder you can write to.")

    with socket.socket() as s:
        s.settimeout(1)
        if s.connect_ex(("127.0.0.1", a.port)) == 0:
            sys.exit(f"Port {a.port} is already in use. Is Race already open? Otherwise try: {START} --port {a.port + 1}")

    if a.demo:
        demo.seed(store, demo.start()[1])

    app, url = server.App(store, a.port), f"http://127.0.0.1:{a.port}"
    signal.signal(signal.SIGTERM, lambda *_: app.stop())
    print(f"Race {__version__}{' (demo)' if a.demo else ''} is open at {url}")
    if sys.platform != "darwin":
        print(f"Race for {'Windows' if os.name == 'nt' else 'Linux'} is in beta. Report problems at https://github.com/chetanku/race/issues")
    print(f"Results and settings: {store.home}")
    print("Press Ctrl+C to stop.")
    logging.getLogger("llmrace").info("Started version %s on port %s", __version__, a.port)
    if not a.no_browser:
        threading.Timer(0.6, webbrowser.open, [url]).start()
    try:
        app.serve()
    except KeyboardInterrupt:
        app.stop()
        print("\nStopped.")
    except OSError as e:
        sys.exit(f"Couldn't start on port {a.port}: {e}")
    finally:
        if temp:
            logging.shutdown()
            temp.cleanup()


if __name__ == "__main__":
    main()
