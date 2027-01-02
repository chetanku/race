"use strict";
// Shared helpers, page switching, and the Race page.
const $ = (id) => document.getElementById(id);
const CHARS_PER_TOKEN = 4.3;                 // only for the live estimate: servers send tokens in bundles, so pieces can't be counted
const READING_WPS = 4;                       // people read about 4 words a second
let S = null;                                // what the server told us (GET /api/state)
let lanes = [], running = false, raceId = null, raceRun = "", judging = false, stopping = false;

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined && text !== null) e.textContent = text;
  return e;
}
function toast(msg, bad) {
  const t = $("toast");
  t.textContent = msg; t.className = "toast show" + (bad ? " bad" : "");
  clearTimeout(toast.timer); toast.timer = setTimeout(() => t.classList.remove("show"), bad ? 6000 : 1600);
}
async function api(path, body) {
  let r;
  try {
    r = await fetch(path, body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  } catch { throw new Error("Can't reach Race. Is it still running?"); }
  if (r.status === 401) { location.reload(); throw new Error("Enter the access code first."); }
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.error || "Something went wrong.");
  return d;
}
// Reads a reply that arrives line by line. The signal stops it early.
async function lines(path, body, on, signal) {
  let r;
  try { r = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), signal }); }
  catch { throw new Error("Can't reach Race. Is it still running?"); }
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || "Something went wrong.");
  const reader = r.body.getReader(), dec = new TextDecoder();
  let buf = "";
  for (;;) {
    let part;
    try { part = await reader.read(); } catch { throw new Error("The connection to Race was lost."); }
    if (part.done) break;
    buf += dec.decode(part.value, { stream: true });
    let k;
    while ((k = buf.indexOf("\n")) >= 0) {
      const ev = JSON.parse(buf.slice(0, k)); buf = buf.slice(k + 1);
      if (ev.t !== "ping") on(ev);
    }
  }
}
const setSwitch = (b, on) => b.setAttribute("aria-checked", on ? "true" : "false");
const isOn = (b) => b.getAttribute("aria-checked") === "true";

// ---- pages: #race, #settings/models, #settings/prompts, ...
function route() {
  let [page, sec] = location.hash.slice(1).split("/");
  if (!["settings", "history"].includes(page) || !S.admin) page = "race";
  document.querySelectorAll("#tabs a").forEach((a) => a.classList.toggle("on", a.dataset.page === page));
  $("page-race").hidden = page !== "race"; $("page-settings").hidden = page !== "settings"; $("page-history").hidden = page !== "history";
  if (page === "history") showHistory(sec);
  if (page === "settings") showSection(["models", "prompts", "judge", "general"].includes(sec) ? sec : "models");
}
async function refresh() {
  S = await api("/api/state");
  document.documentElement.dataset.theme = S.theme; document.title = S.title;
  document.querySelectorAll('#tabs [data-page="settings"], #tabs [data-page="history"]').forEach((a) => { a.hidden = !S.admin; });
  const n = S.lanes.length, st = $("status");
  st.className = "status" + (n ? " ready" : "");
  st.textContent = !S.model_count ? "No models yet" : `${n} ${n === 1 ? "lane" : "lanes"} on` + (S.admin ? (S.settings.general.access === "devices" ? " · other devices allowed" : " · only this computer") : "");
  drawRacePage();
  if (S.admin) drawSettings();
}

// ---- Race page
const fmtS = (s) => (s < 10 ? s.toFixed(2) : s.toFixed(1));
const fmtX = (x) => (x >= 10 ? x.toFixed(0) : x.toFixed(1));
// Who made a model, from its name. The earliest match wins, so "DeepSeek-R1-Distill-Qwen" is DeepSeek's.
const MAKERS = [["Anthropic", /claude/i], ["OpenAI", /gpt|chatgpt|codex|(^|\/)o\d/i], ["Google", /gemini|gemma/i], ["Qwen", /qwen|qwq/i], ["Meta", /llama/i], ["DeepSeek", /deepseek/i],
  ["Mistral", /mi[sx]tral|devstral|magistral|codestral|ministral/i], ["Microsoft", /(^|[\/_-])phi[-\d]/i], ["xAI", /grok/i], ["Moonshot AI", /kimi/i], ["Z.ai", /(^|[\/_-])glm/i], ["MiniMax", /minimax/i], ["NVIDIA", /nemotron/i], ["IBM", /granite/i], ["Cohere", /command-|aya-/i]];
function maker(model, provider) {
  if (provider === "openai") return "OpenAI"; if (provider === "anthropic") return "Anthropic";
  return MAKERS.map(([n, re]) => [n, model.search(re)]).filter((x) => x[1] >= 0).sort((a, b) => a[1] - b[1]).map((x) => x[0])[0] || "Other models";
}
// Is the judge also racing? The same model counts as the same wherever it runs, with or without a date at the end.
const bare = (m) => m.split("/").pop().toLowerCase().replace(/-\d{8}$/, "");
function judgeClash(box, model, link) {
  const same = model ? S.lanes.filter((l) => bare(l.model) === bare(model)) : [], names = [...new Set(same.map((l) => l.name))];
  box.hidden = !same.length; if (!same.length) return;
  box.replaceChildren(el("span", "", `The judge is the same model as ${names.join(" and ")}, so it would be scoring its own answer. Consider changing the judge.`));
  if (link) { const a = el("a", "", "Change judge"); a.href = "#settings/judge"; box.append(a); }
}
const colorOf = (id) => (lanes.find((L) => L.info.lane === id) || { info: {} }).info.color || "";

const isLocal = (provider) => provider === "server";
const ENGINES = { omlx: "oMLX", ollama: "Ollama", vllm: "vLLM", lmstudio: "LM Studio" };
function drawRacePage() {
  $("first").hidden = S.lanes.length > 0; $("track").hidden = !S.lanes.length;
  if (S.model_count && !S.lanes.length) {
    $("first").querySelector("h2").textContent = "Every model is turned off";
    $("first").querySelector(".sub").textContent = "Turn at least one on in Settings, Models.";
    $("first").querySelector(".steps").hidden = true;
  }
  if (!S.admin) { $("first-go").hidden = true; if (!S.lanes.length) $("first").querySelector(".sub").textContent = "Do this on the computer that runs Race."; }
  $("title").textContent = S.title;
  // Thinking is only ours to switch on local models. Cloud models handle it themselves, so without a local one nothing is shown.
  const local = S.lanes.filter((l) => isLocal(l.provider)), beta = [...new Set(local.filter((l) => l.engine && l.engine !== "omlx").map((l) => ENGINES[l.engine] || "this server"))];
  const sw = S.admin && local.length > 0;
  const several = S.lanes.length > 1;
  $("mode-row").hidden = !S.admin || !several; [...$("mode").children].forEach((b) => { b.classList.toggle("on", b.dataset.v === S.mode); b.setAttribute("aria-pressed", String(b.dataset.v === S.mode)); });
  $("mode-text").textContent = S.admin || !several ? "" : S.mode === "one-by-one" ? "Models answer one by one" : "Models answer in parallel"; $("mode-text").hidden = !$("mode-text").textContent;
  $("think-row").hidden = !local.length; const mixed = local.length && local.length < S.lanes.length;
  const only = mixed ? `, only for the open-weight model${local.length > 1 ? "s" : ""} on ${[...new Set(local.map((l) => ENGINES[l.engine] || "your server"))].join(" and ")}` : "";
  $("think-label").textContent = "Thinking" + (sw ? "" : S.thinking ? " on" : " off") + only;
  $("think-note").textContent = beta.length ? `Thinking is in beta on ${beta.join(" and ")}. We're still developing it, so a model may ignore the switch.` : "";
  $("think-note").hidden = !$("think-note").textContent;
  $("think").hidden = !sw; $("think").setAttribute("aria-checked", String(!!S.thinking));
  const sel = $("preset"), keep = sel.value;
  sel.replaceChildren(new Option("Choose a prompt…", ""), ...S.prompts.map((p) => new Option(p.name, p.id)));
  sel.value = S.prompts.some((p) => p.id === keep) ? keep : "";
  showAttached();
  $("judgebtn").hidden = !S.judge.enabled; judgeClash($("same-judge"), S.judge.enabled && S.judge.model, S.admin);
  $("loadbtn").hidden = !S.lanes.some((l) => l.provider === "server" || l.provider === "other");
  // Rebuild the lanes only if they changed, so coming back from Settings doesn't wipe the last race.
  const sig = JSON.stringify(S.lanes);
  if (!running && sig !== drawRacePage.sig) {
    drawRacePage.sig = sig; raceId = null; raceRun = "";
    lanes = S.lanes.map(buildLane);
    $("lanes").replaceChildren(...lanes.map((L) => L.card)); $("board").hidden = true;
  }
  buttons();
}
function showAttached() {
  const p = S.prompts.find((x) => x.id === $("preset").value), box = $("attached");
  box.hidden = !(p && p.file);
  if (p && p.file) box.textContent = `${p.file} is sent along with this question.` + (p.check ? (p.text.trim() === $("question").value.trim() ? " Auto-check is on." : " Auto-check is off, because you changed the question.") : "");
}
function buttons() {
  $("go").textContent = running ? (stopping ? "Stopping…" : "Stop") : "Start race"; $("go").disabled = stopping;
  $("reportbtn").hidden = !S.admin || !raceRun || running || !lanes.some((L) => L.result || L.state === "error"); $("reportbtn").disabled = judging;
  $("judgebtn").disabled = !canJudge(); $("loadbtn").disabled = $("preset").disabled = $("think").disabled = running; [...$("mode").children].forEach((b) => { b.disabled = running; });
}
// The server's name in big letters. Cloud lanes show the company, but only next to a named server.
function serverTag(info, all) {
  const t = info.server_name || (all.some((l) => l.server_name) ? { openai: "OpenAI", anthropic: "Anthropic" }[info.provider] : "");
  return t ? [el("div", "server", t)] : [];
}
// The name without the server at the end, for next to the tag.
const shortName = (info) => { const end = ` · ${info.server_name}`; return info.server_name && info.name.endsWith(end) && info.name.length > end.length ? info.name.slice(0, -end.length) : info.name; };
function buildLane(info, _, all) {
  const card = el("article", "lane"); card.style.setProperty("--c", info.color);
  const head = el("div", "lhead"); head.append(el("span", "dot"), el("h2", "", shortName(info)));
  const metrics = el("div", "metrics"), L = { info, card };
  for (const [key, label] of [["ttft", "First token"], ["first", "Answer started"], ["speed", "Speed"], ["total", "Total"]]) {
    const t = el("div", "tile"); L[key] = el("div", "big " + key); L[key + "U"] = el("div", "u"); t.append(el("div", "k", label), L[key], L[key + "U"]); metrics.append(t);
  }
  const mid = el("div", "mid"); L.status = el("div", "state"); mid.append(L.status);
  L.eng = el("div", "eng"); L.check = el("div", "check"); L.answer = el("div", "answer"); L.note = el("div", "note foot");
  card.append(...serverTag(info, all), head, el("div", "detail", [maker(info.model, info.provider), info.model, ENGINES[info.engine]].filter((x) => x).filter((x) => x !== "Other models").join(" · ")), metrics, L.eng, mid, L.check, L.answer, L.note);
  reset(L); return L;
}
function setState(L, text, live) { L.status.textContent = text; L.status.className = "state" + (live ? " live" : ""); }
function reset(L) {
  Object.assign(L, { start: 0, tokAt: null, toks: 0, firstAt: null, text: "", thought: "", result: null, state: "ready", dirty: false });
  L.check.hidden = true; L.ttft.textContent = L.first.textContent = "0.00"; L.speed.textContent = L.total.textContent = "0.0";
  L.ttftU.textContent = L.firstU.textContent = L.totalU.textContent = "seconds"; L.speedU.textContent = "tokens per second";
  L.answer.className = "answer"; L.answer.textContent = L.note.textContent = L.eng.textContent = "";
  setState(L, "READY");
}
function tick() {
  const now = performance.now();
  for (const L of lanes) {
    if (L.dirty) {                            // at most one redraw per frame, however fast the tokens come
      L.dirty = false;
      const pinned = L.answer.scrollHeight - L.answer.scrollTop - L.answer.clientHeight < 60;
      if (L.text) L.answer.innerHTML = renderMd(L.text.trimStart()); else L.answer.replaceChildren(el("div", "think", L.thought));
      if (pinned) L.answer.scrollTop = L.answer.scrollHeight;
      if (L.after) { L.answer.append(L.after); L.after = null; }
    }
    if (L.state !== "running") continue;
    const t = (now - L.start) / 1000;
    L.total.textContent = t.toFixed(1);
    if (L.tokAt === null) L.ttft.textContent = fmtS(t);
    if (L.firstAt === null) L.first.textContent = fmtS(t);
    const w = L.tokAt === null ? 0 : (now - L.tokAt) / 1000;
    if (w > 0.25) { L.speed.textContent = (L.toks / w).toFixed(1); L.speedU.textContent = "tokens per second (live estimate)"; }
  }
  requestAnimationFrame(tick);
}
function handle(L, ev) {
  if (ev.t === "go") L.start = performance.now();
  else if (ev.t === "token") { L.tokAt = performance.now(); L.ttft.textContent = fmtS(ev.at); }
  else if (ev.t === "thinking") setState(L, "THINKING", true);
  else if (ev.t === "first") { L.firstAt = performance.now(); L.first.textContent = fmtS(ev.at); setState(L, "WRITING", true); }
  else if (ev.t === "thought") { L.toks += ev.text.length / CHARS_PER_TOKEN; L.thought += ev.text; if (!L.text) L.dirty = true; }
  else if (ev.t === "delta") { L.toks += ev.text.length / CHARS_PER_TOKEN; L.text += ev.text; L.dirty = true; }
  else if (ev.t === "done") finish(L, ev);
  else if (ev.t === "checking") { L.check.hidden = false; L.check.className = "check"; L.check.textContent = "Running the code on the attached file…"; }
  else if (ev.t === "check") {
    L.checked = ev; L.check.className = "check" + (ev.ran ? (ev.pass ? " ok" : " bad") : "");
    L.check.textContent = (ev.ran ? (ev.pass ? "✓ " : "✗ ") : "") + "Code check: " + ev.summary;
    if (ev.ran) { const d = el("details"); d.append(el("summary", "", "What the script printed"), el("pre", "", ev.stdout.trim() || ev.error || "(nothing)")); L.check.append(d); }
  } else if (ev.t === "stopped") { L.state = "stopped"; setState(L, "STOPPED"); L.note.textContent = "Stopped before it finished."; }
  else if (ev.t === "error") {
    L.state = "error"; setState(L, "ERROR"); L.dirty = false; L.answer.className = "answer err"; L.answer.textContent = ev.msg;
  }
}
function finish(L, ev) {
  L.result = ev; L.state = "done";
  const own = ev.server_ttft_s !== undefined && ev.server_ttft_s !== null;
  L.ttft.textContent = fmtS(own ? ev.server_ttft_s : ev.first_token_s); if (own) L.ttftU.textContent = "seconds (from the server)";
  const theirs = (v) => v !== undefined && v !== null, ans = theirs(ev.server_answer_s), tot = theirs(ev.server_total_s);
  L.first.textContent = fmtS(ans ? ev.server_answer_s : ev.first_word_s); L.total.textContent = fmtS(tot ? ev.server_total_s : ev.total_s);
  if (ans) L.firstU.textContent = "seconds (from the server)"; else if (own) L.firstU.textContent = "seconds (our stopwatch)";
  if (tot) L.totalU.textContent = "seconds (from the server)"; else if (own) L.totalU.textContent = "seconds (our stopwatch)";
  const th = ev.first_word_s - ev.first_token_s;
  if (ev.thought_first && th > 0.05) L.firstU.textContent = `seconds, after ${fmtS(th)} s of thinking${own ? " (our stopwatch)" : ""}`;
  if (ev.server_gen_tps) { L.speed.textContent = ev.server_gen_tps.toFixed(1); L.speedU.textContent = "tokens per second (from the server)"; }
  else if (ev.tokens_per_s) { L.speed.textContent = ev.tokens_per_s.toFixed(1); L.speedU.textContent = "tokens per second"; }
  else if (ev.words_per_s) { L.speed.textContent = ev.words_per_s.toFixed(1); L.speedU.textContent = "words per second"; }
  else { L.speed.textContent = "–"; L.speedU.textContent = "answer too short to measure"; }
  if (ev.prompt_tokens) L.eng.textContent = `Read ${ev.prompt_tokens} tokens${ev.cached_tokens ? ` (${ev.cached_tokens} from cache)` : ""}${ev.server_prefill_tps ? ` at ${Math.round(ev.server_prefill_tps)} per second` : ""} · wrote ${ev.out_tokens}${ev.thinking_tokens ? `, ${ev.thinking_tokens} of them thinking` : ""}`;
  setState(L, ev.empty ? "NO ANSWER" : ev.cut ? "CUT OFF" : "DONE");
  if (ev.empty || ev.cut) {
    L.after = el("span", "cutnote", (ev.empty ? "No answer came back" : "Answer cut off") + (ev.cut ? `: ${ev.cut}. You can raise the limit in Settings.` : "."));
    L.dirty = true;
  }
  L.note.textContent = [ev.model !== L.info.model ? `answered as ${ev.model}` : "", ev.note].filter(Boolean).join(" · ");
}
async function runLane(L) {
  L.state = "running"; L.start = performance.now(); setState(L, "WAITING");
  try { await lines("/api/run", { race: raceId, lane: L.info.lane }, (ev) => handle(L, ev)); }
  catch (e) { handle(L, { t: "error", msg: e.message }); }
  if (L.state === "running") handle(L, { t: "error", msg: "The answer ended early." });
}
async function race() {
  if (running) {
    stopping = true; buttons();
    try { await api("/api/stop", { race: raceId }); } catch (e) { toast(e.message, true); stopping = false; buttons(); }
    return;
  }
  const text = $("question").value.trim();
  if (!text) { toast("Type a question or choose a prompt first.", true); $("question").focus(); return; }
  let r;
  running = true; stopping = false; buttons();
  try { r = await api("/api/race", { text, prompt_id: $("preset").value }); }
  catch (e) { running = false; buttons(); toast(e.message, true); return; }
  if (r.lanes.join() !== lanes.map((L) => L.info.lane).join()) {       // changed in another window
    running = false; toast("The models changed. Check them and start again."); await refresh(); return;
  }
  raceId = r.race; raceRun = r.run; lanes.forEach(reset); lanes.forEach((L) => { L.checked = null; }); $("board").hidden = true;
  if (r.mode === "one-by-one") { for (const L of lanes) if (!stopping) await runLane(L); }
  else await Promise.all(lanes.map(runLane));
  running = stopping = false; buttons(); scoreboard();
}
function scoreboard() { $("board").hidden = !scoreLines($("lines"), lanes); }
function scoreLines(box, all) {
  const done = all.filter((L) => L.result && !L.result.empty); box.replaceChildren();
  const add = (label, x, ...say) => {
    const row = el("div", "line"), p = el("div", "say");
    for (const s of say) if (typeof s === "string") p.append(s); else { const b = el("b", "", s.info.name); b.style.setProperty("--c", s.info.color); p.append(b); }
    row.append(el("div", "lb", label), el("div", "x1", fmtX(x) + "×"), p); box.append(row);
  };
  const compare = (label, f, low, say, who = done) => {
    const s = [...who].sort((a, b) => (low ? f(a) - f(b) : f(b) - f(a))), best = s[0];
    for (const o of s.slice(1)) { const x = low ? f(o) / Math.max(f(best), 0.001) : f(best) / Math.max(f(o), 0.001); add(label, x, ...(x < 1.05 ? [best, " and ", o, " were about the same."] : [best, ...say(x, best, o)])); }
  };
  // Like with like: the servers' own times only if every lane has one, otherwise the stopwatch for everybody.
  const pick = (theirs, ours) => {
    const has = (L) => L.result[theirs] !== undefined && L.result[theirs] !== null, own = done.every(has);
    return [(L) => L.result[own ? theirs : ours], !own && done.some(has) ? ", by our stopwatch with the network included for both" : ""];
  };
  const [tt, ttNote] = pick("server_ttft_s", "first_token_s"), [an, anNote] = pick("server_answer_s", "first_word_s"), [to, toNote] = pick("server_total_s", "total_s");
  compare("First token", tt, true, (x, a, b) => [` reacted ${fmtX(x)}× sooner than `, b, `: ${fmtS(tt(a))} s against ${fmtS(tt(b))} s${ttNote}.`]);
  compare("Answer started", an, true, (x, a, b) => [` started its answer ${fmtX(x)}× sooner than `, b, `: ${fmtS(an(a))} s against ${fmtS(an(b))} s${anNote}.`]);
  // Tokens are only comparable when the numbers come from the same kind of source; otherwise use words.
  const srv = done.every((L) => L.result.server_gen_tps), same = new Set(done.map((L) => L.info.model)).size === 1 && done.every((L) => L.result.tokens_per_s);
  const sp = (L) => (srv ? L.result.server_gen_tps : same ? L.result.tokens_per_s : L.result.words_per_s), unit = srv || same ? "tokens" : "words";
  compare("Speed", sp, false, (x, a, b) => [` wrote ${fmtX(x)}× more ${unit} per second than `, b, `: ${sp(a).toFixed(1)} against ${sp(b).toFixed(1)}.`], done.filter(sp));
  compare("Finished", to, true, (x, a, b) => [` finished ${fmtX(x)}× sooner than `, b, `: ${fmtS(to(a))} s against ${fmtS(to(b))} s${toNote}.`]);
  if (done.some((L) => L.result.server_gen_tps || L.result.words_per_s)) {
    const wps = (L) => L.result.words_per_s || (L.result.server_gen_tps || 0) * 0.75;  // counted words first, a guess from tokens second
    const slow = done.filter(wps).sort((a, b) => wps(a) - wps(b))[0], x = wps(slow) / READING_WPS;
    if (x >= 1) add("Reading", x, ...(done.length > 1 ? ["Even the slowest here, "] : []), slow, `${done.length > 1 ? "," : ""} writes ${fmtX(x)}× faster than people read (about ${READING_WPS} words a second).`);
    else add("Reading", x, slow, ` writes slower than people read (about ${READING_WPS} words a second).`);
  }
  return done.length > 0;
}

// ---- results window
let onClose = null;
function openModal() { $("modal").hidden = false; $("mclose").focus(); }
function closeModal() { $("modal").hidden = true; if (onClose) onClose(); onClose = null; }
const canJudge = () => !running && !judging && !!raceId && S.judge.enabled && lanes.filter((L) => L.result && !L.result.empty).length >= 2;
async function runJudge() {
  if (!canJudge()) return;
  const box = $("mbody"); judging = true; buttons();
  box.replaceChildren(el("div", "vhead", "The judge is reading…"), el("div", "vtext", `${S.judge.model} is comparing the answers.`)); openModal();
  try {
    await lines("/api/judge", { race: raceId }, (ev) => {
      if (ev.t === "verdict") drawVerdict(box, ev, lanes);
      if (ev.t === "error") box.replaceChildren(el("div", "vhead", "The judge didn't work"), el("div", "vtext", ev.msg));
    });
  } catch (e) { box.replaceChildren(el("div", "vhead", "The judge didn't work"), el("div", "vtext", e.message)); }
  judging = false; buttons();
}
function table(heads, rows) {
  const w = el("div", "scroll"), t = el("table", "v"), h = el("tr"); h.append(...heads.map((x) => (typeof x === "string" ? el("th", "", x) : x)));
  t.append(h, ...rows.map((r) => { const tr = el("tr"); tr.append(...r); return tr; })); w.append(t); return w;
}
// The script's numbers next to the right ones.
function drawChecks(box, all) {
  const ran = all.filter((L) => L.checked && L.checked.ran);
  if (!ran.length) return false;
  const who = (L) => { const e = el("th", "who", L.info.name); e.style.setProperty("--c", L.info.color); return e; };
    const rows = [];
    ran[0].checked.groups.forEach((g, gi) => {
      g.rows.forEach((row, ri) => rows.push([el("td", "", `${g.title}: ${row.name}`), el("td", "n", row.want.toFixed(2)),
        ...ran.map((L) => { const r = L.checked.groups[gi].rows[ri]; return el("td", r.ok ? "ok" : "bad", (r.ok ? "✓ " : "✗ ") + (r.got === null ? "missing" : r.got.toFixed(2))); })]));
      if (g.ordered) rows.push([el("td", "", `${g.title}: right order`), el("td", "", "yes"), ...ran.map((L) => { const ok = L.checked.groups[gi].order_ok; return el("td", ok ? "ok" : "bad", ok ? "✓ yes" : "✗ no"); })]);
    });
    box.append(el("div", "vsub", `Code check on ${ran[0].checked.file}`), table(["", "Right answer", ...ran.map(who)], rows));
  return true;
}
function drawVerdict(box, d, all) {
  const colorOf = (id) => (all.find((L) => L.info.lane === id) || { info: {} }).info.color || "";
  box.replaceChildren();
  const head = el("div", "vhead");
  if (d.winner_lane) { const b = el("b", "", d.winner_lane); b.style.setProperty("--c", colorOf(d.winner_lane_id)); head.append("Winner: ", b); } else head.append("It's a tie");
  box.append(head, el("div", "vtext", d.verdict));
  if (d.why.length) { const ul = el("ul", "why"); ul.append(...d.why.map((w) => el("li", "", w))); box.append(el("div", "vsub", d.winner_lane ? "Why it wins" : "What each does better"), ul); }
  const who = (id, name, tag) => { const e = el(tag, "who", name); e.style.setProperty("--c", colorOf(id)); return e; };
  if (drawChecks(box, all)) box.append(el("div", "vsub", "The judge's scores"));
  const n = (v) => el("td", "n", v === null ? "–" : `${v}/10`);
  box.append(table(["Model", ...d.score_names, "Overall", "Did well", "Fell short"],
    d.answers.map((a) => [who(a.lane_id, a.lane, "td"), ...a.scores.map(n), n(a.overall), el("td", "", a.strengths), el("td", "", a.problems)])));
  box.append(el("p", "note", [`Judged ${d.blind ? "blind " : ""}by ${d.judge_model} in ${d.took_s} s${d.own_instructions ? ", with your own instructions" : ""}`, d.tokens_in ? `${d.tokens_in} tokens in, ${d.tokens_out} out` : "", "quality only, not speed"].filter(Boolean).join(" · ")));
  if (d.judged_itself) box.append(el("p", "note bad", "This judge is also one of the racers, so it may like its own answer. Another model is a fairer judge."));
}

// ---- load test
function loadTable(rows, color) {
  const max = Math.max(1, ...rows.map((r) => r.total_tps || 0));
  return table(["People", "All together, tokens per second", "", "Each person", "Average wait", "Longest wait"], rows.map((r) => {
    if (r.error) { const td = el("td", "bad", r.error); td.colSpan = 5; return [el("td", "n", r.users), td]; }
    const m = el("div", "meter"), bar = el("td"); m.style.width = `${(100 * r.total_tps) / max}%`; m.style.setProperty("--c", color); bar.style.width = "25%"; bar.append(m);
    return [el("td", "n", r.users), el("td", "n", r.total_tps.toFixed(1) + (r.errors ? ` (${r.errors} failed)` : "")), bar, el("td", "n", r.each_tps ? r.each_tps.toFixed(1) : "–"), el("td", "n", fmtS(r.ttft_avg) + " s"), el("td", "n", fmtS(r.ttft_max) + " s")];
  }));
}
function loadPanel() {
  if (running) return;
  const box = $("mbody"), row = el("div", "lrow"), who = el("select"), many = el("select"), go = el("button", "btn primary", "Start load test"), out = el("div");
  S.lanes.filter((l) => l.provider === "server" || l.provider === "other").forEach((l) => who.append(new Option(l.name, l.lane)));
  for (const s of ["1,2,4,8", "1,2,4", "1,2,4,8,16"]) many.append(new Option(s.replaceAll(",", ", ") + " people", s));
  row.append(who, many, go);
  box.replaceChildren(el("div", "vhead", "Load test"), el("div", "vtext", "Several people ask one model at the same moment. See how fast it stays for each of them."), row, out);
  let stopped = false, ctl = null;
  onClose = () => { stopped = true; if (ctl) ctl(); };
  go.onclick = async () => {
    const levels = many.value.split(",").map(Number), color = colorOf(who.value), note = el("p", "note", "Warming up the model…"), rows = [], holder = el("div");
    running = true; buttons(); go.disabled = who.disabled = many.disabled = true; out.replaceChildren(holder, note);
    const draw = () => holder.replaceChildren(loadTable(rows, color));
    const abort = new AbortController(); ctl = () => abort.abort();
    try {
      await lines("/api/load", { lane: who.value, levels }, (ev) => {
        if (ev.t === "level") { rows.push(ev); draw(); const nx = levels[rows.length]; note.textContent = nx ? `Now ${nx} people…` : "Finishing…"; }
        if (ev.t === "error") { note.textContent = ev.msg; note.className = "note bad"; }
        if (ev.t === "done") note.textContent = "Done. Saved with your results." + (rows.some((r) => r.counted === false) ? " This server sends no token counts, so these speeds are estimates." : "");
      }, abort.signal);
    } catch (e) { if (!stopped) { note.textContent = e.message; note.className = "note bad"; } }
    running = false; go.disabled = who.disabled = many.disabled = false; ctl = null; buttons();
  };
  openModal();
}
$("go").onclick = race; $("judgebtn").onclick = runJudge; $("loadbtn").onclick = loadPanel; $("reportbtn").onclick = () => downloadReport(raceRun); $("mclose").onclick = closeModal;
$("modal").onclick = (e) => { if (e.target === $("modal")) closeModal(); };
$("preset").onchange = () => { const p = S.prompts.find((x) => x.id === $("preset").value); $("question").value = p ? p.text : ""; showAttached(); };
$("question").oninput = showAttached;
$("judgebtn").title = "Shortcut: J"; $("loadbtn").title = "Shortcut: L"; $("go").title = "Press H to hide the controls while filming";
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") { if (!$("modal").hidden) closeModal(); else if (document.body.classList.contains("open")) closeDrawer(); return; }
  if (e.metaKey || e.ctrlKey || e.altKey || /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName) || $("page-race").hidden || !$("modal").hidden) return;
  const k = e.key.toLowerCase();
  if (k === "h") document.body.classList.toggle("clean"); else if (k === "j") runJudge(); else if (k === "l" && !$("loadbtn").hidden) loadPanel();
});
window.addEventListener("beforeunload", (e) => { if (running) e.preventDefault(); });
