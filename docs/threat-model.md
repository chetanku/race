# Threat model

Written for Race 1.0, December 2026. Update it when a change adds a new way in, a new place data goes, or a new kind of secret.

## What needs protecting

| What | Where it lives |
|---|---|
| API keys | macOS Keychain, or memory only |
| Questions, attached files and answers | `~/llm-race/results`, as plain files |
| Your other files on the Mac | Everywhere else, and Race should never expose them |
| Settings and the access code | `~/llm-race/settings.json`, readable only by your account |

## Who and what is trusted

- Trusted: the person using the Mac that runs Race, and macOS itself.
- Partly trusted: other devices that have typed the access code. They can start races and use up credit on your keys. They can't see keys, Settings or History.
- Not trusted: other websites, other devices on the network, text and code written by AI models, and replies from model servers.

## Threats and what Race does

| Threat | What Race does |
|---|---|
| Another website uses your browser to control Race | Changes need JSON from the same address. Local access also needs a local host name. |
| A device on your network opens the page | Only this Mac can connect by default. Other devices need the access code, with 5 tries a minute. |
| A model's answer tries to run code in the page | Answers are escaped before they're shown, and the page only runs its own scripts. |
| A model's Python script does harm (Auto-check) | It runs in the macOS sandbox without network access. It can't read your home folder or other drives, write outside a temporary folder or start other programs. It stops after 10 seconds or 1 MB of output. |
| A key leaks through files, logs or the page | Keys are never written to files or sent back to the browser. They're blanked out of logs and error messages. |
| A key is sent to the wrong server | Each key is tied to the address it was saved for. |
| A package is tampered with or has a known flaw | Versions are locked with fingerprints and scanned on every change and every week. |

## Known gaps

- Traffic to other devices is plain HTTP. Someone on the same network could read it, including the access code. Use a network you trust, or put Race behind something like Tailscale Serve.
- Traffic to a model server at an `http://` address isn't encrypted either. That includes its key.
- Any program or user account on the same Mac can open the page while Race is running, with full control.
- Past runs aren't encrypted. Depending on the Mac's folder settings, other accounts on it may be able to read them.
- A model's answer can contain instructions that try to sway the judge. Treat the verdict as an opinion.
- The Auto-check sandbox uses `sandbox-exec`, which Apple has deprecated. If a future macOS removes it, Auto-check stops running scripts.
- A sandboxed script can still read files outside your home folder and drives, such as installed apps.
- Releases aren't signed.
