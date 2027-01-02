# Race

Is a model running on your own computer good enough, or do you still need Claude or GPT? Race lets you find out with your own questions.

Pick up to 8 models, local or cloud, and ask them all the same thing. Their answers appear side by side as they're written, so you can see which model is faster and read which answer is better.

Race runs on a Mac, with Windows and Linux in [beta](#windows-and-linux-beta). It doesn't need an account. I made it to compare the models in my [home AI server guide](https://github.com/chetanku/home-ai-server-guide).

## Features

### Racing

- Race up to 8 models at once, or run one on its own.
- Have them answer in parallel, or one by one when they share a computer.
- Run copies of the same model against each other.
- Watch the answers arrive live, and stop a race at any time.
- Turn thinking on or off for your local models.

### Timing

- See the time to first token, when the answer started, tokens per second and total time for every model.
- Get oMLX's own numbers for first token, answer started, speed and total. Other models are timed with a stopwatch.
- Compare models on a scoreboard that only uses numbers measured the same way.
- Run a load test with up to 16 questions at once, to see how a model copes with several people.

### Judging

- Ask another AI to score the answers and pick a winner. By default it isn't told which model wrote which.
- Choose what it scores, and rewrite its instructions.
- Get a warning if the judge is also in the race.
- Run each model's Python script in a sandbox and check its numbers against the right answers (Mac only for now).

### Models and prompts

- Connect to oMLX, LM Studio, Ollama, vLLM, OpenAI, Anthropic, or anything else with an OpenAI-compatible address. [Good to know](#good-to-know) says which ones have been tested.
- Enter each key once, then tick the models you want from a list grouped by maker.
- Give each model its own name, colour, answer length limit and thinking budget.
- Name your servers, so each lane shows in big letters which computer it runs on.
- Start with five ready-made prompts, or write your own and attach a text or CSV file.

### Results

- Find every finished race and load test in History, with the answers, timings and verdict.
- Download a run as one HTML report that opens in any browser.
- Export all your races as CSV or JSON.

### Privacy and setup

- Your questions go only to the models you add, including the judge.
- API keys stay in your system's own password store, or only in memory if you prefer.
- Only your computer can open Race, unless you let your phone in with an access code.
- Do all the setup on the Settings page, and pick from five looks.
- Try it without any models or keys in demo mode.

## Start it

You need a Mac, or a Windows or Linux computer to try the beta.

1. Install [uv](https://docs.astral.sh/uv/getting-started/installation/). Race uses it to run.
2. Open the [latest release](https://github.com/chetanku/race/releases/latest). Under Assets, download "Source code (zip)" and double-click it to unzip it.
3. Start Race.

**Mac, or Linux (beta):** open Terminal, type `cd ` with a space after it, drag the unzipped folder into the window and press Return. Then run:

```bash
./start.sh
```

**Windows (beta):** open the unzipped folder and double-click `start.bat`. Windows may ask if you trust it, because it came from the internet.

If you use Git, you can do this instead of step 2:

```bash
git clone https://github.com/chetanku/race.git
```

The first start downloads a few Python packages. Then your browser opens and the page walks you to Settings.

To look around without any models, run the demo. It uses pretend models and needs no keys:

```bash
./start.sh --demo
```

On Windows, open a terminal in the folder and run `.\start.bat --demo`.

Press Control-C in that window to stop Race. If port 8765 is taken, add `--port 8770`.

### Windows and Linux (beta)

Race was built and used on a Mac. On Windows and Linux it passes the automatic tests, but nobody has used it there with real models yet. If something breaks, [open an issue](https://github.com/chetanku/race/issues).

oMLX only runs on Macs with Apple silicon. On Windows or Linux, use Ollama, LM Studio or vLLM for models on your own computer. Race can also connect to a model server on another computer, so a Windows PC can race models that run in oMLX on your Mac.

## Set it up

Everything is on the Settings page. There are no config files to edit.

1. **Models.** Choose where the model runs, type the server address (most end in `/v1`) or paste a key, press Test connection, and tick the models you want. You can run one model on its own or race up to 8 at once. Models are grouped by who makes them. You enter each key once: the judge and the models share it, so everything that key can reach is listed here, ready to add.
2. **Prompts.** Five are ready. You can change them, add your own, and attach a text or CSV file.
3. **Judge.** Optional. Any model you can connect to can be the judge, using the same saved keys. Pick one that isn't in the race, or it scores its own answer. The page warns you if they match. You can change what it scores and rewrite its instructions.

If two models run on the same computer, choose "One by one" on the Race page. Otherwise they slow each other down and the times mean little.

## Read the results

| On screen | What it means |
|---|---|
| First token | How long until the model produced anything, thinking included |
| Answer started | How long until the first word of the actual answer |
| Speed | Tokens per second, from the first token to the last |
| Total | From sending the question to the end of the answer |

If your server measures itself, as oMLX does, all four numbers are the server's own and say "from the server". They leave out the network and any time spent loading the model. With Thinking on, oMLX doesn't say when the answer itself began, so Answer started comes from our stopwatch and says so. While an answer is being written, the clocks on the page are our stopwatch. They switch to the server's numbers when it finishes. The full report in History keeps both.

Everything else is timed with a stopwatch on the computer running Race. That includes the network, which is a real part of the wait for a cloud model. For the cleanest numbers, run Race on the same computer as your models.

The scoreboard compares like with like. If any model has no server time of its own, all of them are compared by stopwatch.

A few more things that matter when you compare:

- Speed includes thinking when the thinking is visible. OpenAI hides it, so there only the answer is counted.
- Thinking is on by default. See [Thinking](#thinking) for how to turn it off.
- The moving speed during a race is an estimate. The final number replaces it.
- Very short answers show no speed, because there is too little to measure.
- The first race after starting a server can be slow while it loads the model. Run it twice and use the second.
- Asking the same question again can be faster, because the server remembers it. The card shows how many tokens came from cache.

### Thinking

The switch on the Race page turns thinking on or off for your local models. Off is usually faster. Cloud models such as Claude and GPT handle thinking themselves, so Race sends them no thinking setting, and the switch is hidden when only cloud models are racing.

Each engine turns thinking off in its own way. Race detects the engine when it connects, and you can correct it under Engine when you edit a model.

| Engine | What Race sends when thinking is off | Status |
|---|---|---|
| oMLX | `enable_thinking: false` | Works, tested on a real server |
| Ollama | `reasoning_effort: "none"` | Beta |
| vLLM | `chat_template_kwargs` with `enable_thinking: false` and `thinking: false` | Beta |
| LM Studio | `reasoning_effort: "none"` | Beta |
| Something else | `enable_thinking: false`, on its own and in `chat_template_kwargs` | Beta |

Beta means it follows the engine's documentation where there is one, but hasn't been tested on a real server yet. We're still developing it. Some models can't turn thinking off at all. If a model thinks anyway, its card says so.

**Load test** sends the same model 1, 2, 4 or more questions at once, to show how it copes when several people use it.

**Auto-check** runs each model's Python script on the attached CSV file and compares the numbers it prints with the right answers you typed in. This works only on a Mac for now, because the script runs in the macOS sandbox. On Windows and Linux the script is never run, and the card says so. It can't use the network, open your files or start other programs, and it is stopped after 10 seconds.

Shortcuts on the race page: `J` judge, `L` load test, `H` hides the controls for filming, `Esc` closes a window.

## Your keys and data

- Keys are kept in the Keychain on a Mac, Credential Manager on Windows, or the system keyring on Linux. Untick "Remember" to keep a key only until you stop Race. A Linux computer without a keyring, such as most servers, always works that way. Keys are never written to the settings, results or log files.
- Each key is tied to the address you saved it for and is not sent anywhere else.
- Questions and answers go only to the models you add. The judge also gets the question and all the answers.
- Settings, results and logs are in `~/llm-race`. To remove them, delete that folder. To remove a key, open the model in Settings and press "Remove saved key".

## Past runs and reports

Every race and load test is saved on your computer as soon as it finishes. Nothing is uploaded.

- **History** lists them all. Click one to see the question, every answer with its code, the timings, the code check and the verdict.
- **Download report** saves one run as a single HTML file. It opens in any browser without Race. To get a PDF, open it and print to PDF.
- General has CSV and JSON export for all races at once.

A report holds the full question, any attached file and all the answers, so read it before you share it. It leaves out your server address and keys.

The files are in `~/llm-race/results`, one folder per race. To remove a run, delete its folder.

## Use it from your phone

By default only the computer running Race can open the page. In General, choose "My other devices" to allow others. Each one has to type the access code once. Other devices can start races but can't see History or Settings.

The connection is plain HTTP, so do this only on a network you trust, or put it behind something like Tailscale Serve. Don't put it on the open internet.

## When something goes wrong

| Message | Try this |
|---|---|
| Can't reach the server | Check that the model server is running and the address is right |
| Nothing there | Add `/v1` to the end of the address |
| Needs key | Open the model in Settings and paste the key again |
| Answer cut off | Raise the answer length limit in General |

The log is `~/llm-race/logs/llm-race.log`. Keys are blanked out in it.

## Good to know

- Auto-check needs a Mac.
- Windows and Linux are in [beta](#windows-and-linux-beta).
- Race has been tested with real oMLX and Anthropic models. OpenAI and other cloud services haven't been tested with a real key yet.
- Claude Opus 5.6 needs an Anthropic organisation with 30-day data retention. If yours keeps no data, pick another Claude model.
- A judge is one AI's opinion. Try a second judge if the result matters.

## Security

Race is made for one person on their own computer. The [threat model](docs/threat-model.md) says what it protects and what it doesn't. To report a problem, see [SECURITY.md](SECURITY.md).

You don't need `requirements.txt` to run Race. It lists the locked packages for vulnerability scanners.

## Tests

```bash
uv run --script tests/test_app.py
```

They use pretend models, so they need no keys.

## Licence

[MIT](LICENSE). You can use, change and share it for free.
